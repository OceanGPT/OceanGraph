from __future__ import annotations

import argparse
import sys
import time
from typing import Any, Callable, Dict, List, Optional

import requests

from .artifacts import find_run_dir, list_runs, read_json, rebuild_report, save_run_artifacts
from .client import OceanGraphClient, OceanGraphClientError
from .config import load_config
from .evidence import NEWS_SOURCE, PAPER_SOURCE, merge_evidence, normalize_evidence


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except OceanGraphClientError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except requests.RequestException as exc:
        print(f"HTTP error: {exc}", file=sys.stderr)
        return 3
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="oceangraph",
        description="Command-line client for the hosted OceanGraph API.",
    )
    parser.add_argument("--base-url", help="Override OCEANGRAPH_API_BASE_URL.")
    parser.add_argument("--api-key", help="Override OCEANGRAPH_API_KEY.")
    parser.add_argument("--runs-dir", help="Override OCEANGRAPH_RUNS_DIR.")
    parser.add_argument("--timeout", type=int, help="Override OCEANGRAPH_TIMEOUT in seconds.")

    subparsers = parser.add_subparsers(dest="command_name")

    health = subparsers.add_parser("health", help="Check the OceanGraph API health endpoint.")
    health.set_defaults(func=cmd_health)

    config = subparsers.add_parser("config", help="Show local OceanGraph CLI configuration.")
    config.set_defaults(func=cmd_config)

    _add_search_parser(
        subparsers,
        "search-papers",
        "Search paper/wiki/section evidence.",
        cmd_search_papers,
    )
    _add_search_parser(
        subparsers,
        "search-events",
        "Search news/wiki event evidence.",
        cmd_search_events,
    )
    _add_search_parser(
        subparsers,
        "search-evidence",
        "Search both paper/wiki and news/wiki evidence.",
        cmd_search_evidence,
    )

    _add_search_parser(subparsers, "papers", "Alias for search-papers.", cmd_search_papers)
    _add_search_parser(subparsers, "events", "Alias for search-events.", cmd_search_events)
    _add_search_parser(subparsers, "evidence", "Alias for search-evidence.", cmd_search_evidence)
    _add_search_parser(subparsers, "search", "Alias for search-papers.", cmd_search_papers)
    _add_search_parser(subparsers, "news-search", "Alias for search-events.", cmd_search_events)
    _add_search_parser(subparsers, "search-all", "Alias for search-evidence.", cmd_search_evidence)

    run = subparsers.add_parser("run", help="Inspect saved OceanGraph runs.")
    run_subparsers = run.add_subparsers(dest="run_command")
    run_list = run_subparsers.add_parser("list", help="List saved runs.")
    run_list.set_defaults(func=cmd_run_list)
    run_show = run_subparsers.add_parser("show", help="Show a saved run summary.")
    run_show.add_argument("run_id")
    run_show.set_defaults(func=cmd_run_show)
    run_report = run_subparsers.add_parser("report", help="Regenerate summary.md for a saved run.")
    run_report.add_argument("run_id")
    run_report.set_defaults(func=cmd_run_report)
    return parser


def _add_search_parser(
    subparsers: argparse._SubParsersAction,
    name: str,
    help_text: str,
    func: Callable[[argparse.Namespace], int],
) -> None:
    command = subparsers.add_parser(name, help=help_text)
    command.add_argument("--query", required=True, help="Search query.")
    command.add_argument("--top-k", type=int, default=5, help="Number of requested results.")
    command.set_defaults(func=func)


def _config_from_args(args: argparse.Namespace):
    return load_config(
        api_base_url=args.base_url,
        api_key=args.api_key,
        runs_dir=args.runs_dir,
        timeout=args.timeout,
    )


def cmd_health(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    response = OceanGraphClient(config).health()
    status = "ok" if 200 <= response.status_code < 300 else f"error ({response.status_code})"
    print(f"OceanGraph API: {status}")
    print(f"Base URL: {config.api_base_url}")
    print(f"Authenticated endpoints: {'token configured' if config.has_api_key else 'token missing'}")
    return 0 if 200 <= response.status_code < 300 else 1


def cmd_config(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    print(f"OCEANGRAPH_API_BASE_URL: {config.api_base_url}")
    print(f"OCEANGRAPH_API_KEY configured: {'yes' if config.has_api_key else 'no'}")
    print(f"OCEANGRAPH_API_KEY masked: {config.masked_api_key or '(empty)'}")
    print(f"OCEANGRAPH_RUNS_DIR: {config.runs_dir}")
    print(f"OCEANGRAPH_TIMEOUT: {config.timeout}")
    return 0


def cmd_search_papers(args: argparse.Namespace) -> int:
    return _run_single_search(
        args,
        command="search-papers",
        endpoint="/v1/search",
        source=PAPER_SOURCE,
        search_call=lambda client: client.search_papers(args.query, args.top_k),
    )


def cmd_search_events(args: argparse.Namespace) -> int:
    return _run_single_search(
        args,
        command="search-events",
        endpoint="/v1/search/news",
        source=NEWS_SOURCE,
        search_call=lambda client: client.search_events(args.query, args.top_k),
    )


def cmd_search_evidence(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    client = OceanGraphClient(config)
    if not config.has_api_key:
        raise OceanGraphClientError("OCEANGRAPH_API_KEY is required for search commands.")
    started = time.perf_counter()
    response_data: Dict[str, Any] = {}
    http_status: Dict[str, int] = {}
    status = "success"
    error = ""
    try:
        papers = client.search_papers(args.query, args.top_k)
        events = client.search_events(args.query, args.top_k)
        response_data = {
            PAPER_SOURCE: papers.data,
            NEWS_SOURCE: events.data,
        }
        http_status = {
            PAPER_SOURCE: papers.status_code,
            NEWS_SOURCE: events.status_code,
        }
        paper_evidence = normalize_evidence(papers.data, PAPER_SOURCE)
        event_evidence = normalize_evidence(events.data, NEWS_SOURCE)
        evidence = merge_evidence(paper_evidence, event_evidence)
        if not all(200 <= code < 300 for code in http_status.values()):
            status = "error"
    except requests.RequestException as exc:
        status = "error"
        error = str(exc)
        evidence = {"items": []}
        response_data = {"error": error}
    finally:
        duration = time.perf_counter() - started

    run_dir = save_run_artifacts(
        runs_dir=config.runs_dir,
        command="search-evidence",
        query=args.query,
        source="combined",
        endpoint="/v1/search + /v1/search/news",
        base_url=config.api_base_url,
        request_body={"query": args.query, "top_k": args.top_k},
        response=response_data,
        evidence=evidence,
        duration_seconds=duration,
        status=status,
        http_status=http_status,
        error=error,
    )
    _print_search_result(status, evidence, run_dir)
    return 0 if status == "success" else 1


def _run_single_search(
    args: argparse.Namespace,
    *,
    command: str,
    endpoint: str,
    source: str,
    search_call: Callable[[OceanGraphClient], Any],
) -> int:
    config = _config_from_args(args)
    client = OceanGraphClient(config)
    if not config.has_api_key:
        raise OceanGraphClientError("OCEANGRAPH_API_KEY is required for search commands.")
    started = time.perf_counter()
    response_data: Any
    http_status: Any = None
    status = "success"
    error = ""
    try:
        response = search_call(client)
        response_data = response.data
        http_status = response.status_code
        if not 200 <= response.status_code < 300:
            status = "error"
            error = f"HTTP {response.status_code}"
    except requests.RequestException as exc:
        response_data = {"error": str(exc)}
        status = "error"
        error = str(exc)
    duration = time.perf_counter() - started
    evidence = normalize_evidence(response_data, source) if status == "success" else {"items": []}
    run_dir = save_run_artifacts(
        runs_dir=config.runs_dir,
        command=command,
        query=args.query,
        source=source,
        endpoint=endpoint,
        base_url=config.api_base_url,
        request_body={"query": args.query, "top_k": args.top_k},
        response=response_data,
        evidence=evidence,
        duration_seconds=duration,
        status=status,
        http_status=http_status,
        error=error,
    )
    _print_search_result(status, evidence, run_dir)
    return 0 if status == "success" else 1


def _print_search_result(status: str, evidence: Dict[str, List[Dict[str, Any]]], run_dir) -> None:
    items = evidence.get("items", [])
    print(f"Status: {status}")
    print(f"Evidence items: {len(items)}")
    for item in items[:5]:
        print(f"- [{item.get('rank')}] {item.get('title')} ({item.get('source')})")
    print(f"Run directory: {run_dir}")


def cmd_run_list(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    runs = list_runs(config.runs_dir)
    if not runs:
        print(f"No runs found in {config.runs_dir}")
        return 0
    for run in runs:
        print(
            f"{run.get('run_id')}  {run.get('created_at')}  "
            f"{run.get('status')}  {run.get('command')}  {run.get('query')}"
        )
    return 0


def cmd_run_show(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    run_dir = find_run_dir(config.runs_dir, args.run_id)
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")
    request = read_json(run_dir / "request.json")
    print(f"run_id: {metadata.get('run_id')}")
    print(f"command: {metadata.get('command')}")
    print(f"query: {metadata.get('query')}")
    print(f"source: {metadata.get('source')}")
    print(f"status: {metadata.get('status')}")
    print(f"created_at: {metadata.get('created_at')}")
    print(f"endpoint: {request.get('endpoint')}")
    print(f"evidence_count: {len(evidence.get('items', []))}")
    for item in evidence.get("items", [])[:5]:
        print(f"- [{item.get('rank')}] {item.get('title')} ({item.get('source')})")
    print(f"run_dir: {run_dir}")
    return 0


def cmd_run_report(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    run_dir = find_run_dir(config.runs_dir, args.run_id)
    report_path = rebuild_report(run_dir)
    print(f"Regenerated: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
