from __future__ import annotations

import argparse
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

from .artifacts import build_workflow_report, find_run_dir, list_runs, read_json, rebuild_report, save_run_artifacts
from .client import OceanGraphClient, OceanGraphClientError
from .config import load_config
from .evidence import NEWS_SOURCE, PAPER_SOURCE, merge_evidence, normalize_evidence


def print(*values: Any, sep: str = " ", end: str = "\n", file: Any = None, flush: bool = False) -> None:
    stream = file or sys.stdout
    text = sep.join(str(value) for value in values) + end
    try:
        stream.write(text)
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "utf-8"
        safe_text = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
        stream.write(safe_text)
    if flush:
        stream.flush()


@dataclass
class SearchRunResult:
    status: str
    evidence: Dict[str, Any]
    run_dir: Path
    exit_code: int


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
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 5


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="oceangraph",
        description="Command-line client for the hosted OceanGraph API.",
    )
    parser.add_argument("--base-url", help="Override OCEANGRAPH_API_BASE_URL.")
    parser.add_argument("--api-key", help="Override OCEANGRAPH_API_KEY.")
    parser.add_argument("--runs-dir", help="Override OCEANGRAPH_RUNS_DIR.")
    parser.add_argument("--timeout", type=int, help="Override OCEANGRAPH_TIMEOUT in seconds.")
    parser.add_argument("--llm-base-url", help="Override OCEANGRAPH_LLM_BASE_URL.")
    parser.add_argument("--llm-api-key", help="Override OCEANGRAPH_LLM_API_KEY.")
    parser.add_argument("--llm-model", help="Override OCEANGRAPH_LLM_MODEL.")
    parser.add_argument("--llm-timeout", type=int, help="Override OCEANGRAPH_LLM_TIMEOUT in seconds.")

    subparsers = parser.add_subparsers(dest="command_name")

    health = subparsers.add_parser("health", help="Check the OceanGraph API health endpoint.")
    health.set_defaults(func=cmd_health)

    config = subparsers.add_parser("config", help="Show local OceanGraph CLI configuration.")
    config.set_defaults(func=cmd_config)

    auth = subparsers.add_parser("auth", help="Inspect authenticated OceanGraph API access.")
    auth_subparsers = auth.add_subparsers(dest="auth_command")
    auth_status = auth_subparsers.add_parser("status", help="Validate the configured API token.")
    auth_status.set_defaults(func=cmd_auth_status)
    auth_usage = auth_subparsers.add_parser("usage", help="Show usage for the configured API token.")
    auth_usage.set_defaults(func=cmd_auth_usage)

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

    report = subparsers.add_parser("report", help="Generate reports from saved run artifacts or a new query.")
    report_subparsers = report.add_subparsers(dest="report_type")
    for report_type in ("literature", "event", "concept", "paper-news", "trend"):
        report_command = report_subparsers.add_parser(
            report_type,
            help=f"Generate a {report_type} report from a saved run or a new query.",
        )
        if report_type in {"concept", "trend"}:
            report_command.set_defaults(run_id=None)
            report_command.add_argument(
                "--query",
                required=True,
                help=(
                    "Concept to search and explain. A saved run id is not accepted."
                    if report_type == "concept"
                    else "Trend question to investigate. A saved run id is not accepted."
                ),
            )
        else:
            report_command.add_argument("run_id", nargs="?", help="Saved run id. If omitted, use --query.")
            report_command.add_argument("--query", help="Run the matching search first, then generate the report.")
        report_command.add_argument("--top-k", type=int, default=5, help="Number of requested results when using --query.")
        report_command.add_argument("--time-range", help="Optional user intent, for example: week, month, year.")
        report_command.add_argument("--start-date", help="Optional start date intent, for example: 2026-01-01.")
        report_command.add_argument("--end-date", help="Optional end date intent, for example: 2026-03-31.")
        report_command.add_argument("--types", help="Optional comma-separated evidence type intent.")
        report_command.add_argument(
            "--llm-max-items",
            type=int,
            default=12,
            help="Maximum paper evidence items packed for LLM synthesis when available.",
        )
        report_command.set_defaults(func=cmd_report)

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
    command.add_argument("--time-range", help="Optional user intent, for example: week, month, year.")
    command.add_argument("--start-date", help="Optional start date intent, for example: 2026-01-01.")
    command.add_argument("--end-date", help="Optional end date intent, for example: 2026-03-31.")
    command.add_argument("--types", help="Optional comma-separated evidence type intent.")
    command.set_defaults(func=func)


def _config_from_args(args: argparse.Namespace):
    return load_config(
        api_base_url=args.base_url,
        api_key=args.api_key,
        runs_dir=args.runs_dir,
        timeout=args.timeout,
        llm_base_url=args.llm_base_url,
        llm_api_key=args.llm_api_key,
        llm_model=args.llm_model,
        llm_timeout=args.llm_timeout,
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
    print(f"OCEANGRAPH_LLM_BASE_URL: {config.llm_base_url}")
    print(f"OCEANGRAPH_LLM_API_KEY configured: {'yes' if config.has_llm_api_key else 'no'}")
    print(f"OCEANGRAPH_LLM_API_KEY masked: {config.masked_llm_api_key or '(empty)'}")
    print(f"OCEANGRAPH_LLM_MODEL: {config.llm_model}")
    print(f"OCEANGRAPH_LLM_TIMEOUT: {config.llm_timeout}")
    return 0


def cmd_auth_status(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    response = OceanGraphClient(config).auth_status()
    print(f"Auth status: {'ok' if 200 <= response.status_code < 300 else 'error'}")
    print(f"HTTP status: {response.status_code}")
    _print_compact_json(response.data)
    return 0 if 200 <= response.status_code < 300 else 1


def cmd_auth_usage(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    response = OceanGraphClient(config).auth_usage()
    print(f"Usage status: {'ok' if 200 <= response.status_code < 300 else 'error'}")
    print(f"HTTP status: {response.status_code}")
    _print_compact_json(response.data)
    return 0 if 200 <= response.status_code < 300 else 1


def cmd_search_papers(args: argparse.Namespace) -> int:
    result = _execute_single_search(
        args,
        command="search-papers",
        endpoint="/v1/search",
        source=PAPER_SOURCE,
        search_call=lambda client, body: client.search_papers(args.query, args.top_k, extra_body=body),
    )
    _print_search_result(result.status, result.evidence, result.run_dir)
    return result.exit_code


def cmd_search_events(args: argparse.Namespace) -> int:
    result = _execute_single_search(
        args,
        command="search-events",
        endpoint="/v1/search/news",
        source=NEWS_SOURCE,
        search_call=lambda client, body: client.search_events(args.query, args.top_k, extra_body=body),
    )
    _print_search_result(result.status, result.evidence, result.run_dir)
    return result.exit_code


def cmd_search_evidence(args: argparse.Namespace) -> int:
    result = _execute_combined_search(args)
    _print_search_result(result.status, result.evidence, result.run_dir)
    return result.exit_code


def _execute_combined_search(args: argparse.Namespace, *, command: str = "search-evidence") -> SearchRunResult:
    config = _config_from_args(args)
    client = OceanGraphClient(config)
    if not config.has_api_key:
        raise OceanGraphClientError("OCEANGRAPH_API_KEY is required for search commands.")
    started = time.perf_counter()
    response_data: Dict[str, Any] = {}
    http_status: Dict[str, Any] = {}
    errors_by_source: Dict[str, str] = {}
    durations_by_source: Dict[str, float] = {}
    evidence_sets: List[Dict[str, Any]] = []
    extra_body = _search_extra_body(args)
    searches = (
        (
            PAPER_SOURCE,
            lambda: client.search_papers(args.query, args.top_k, extra_body=extra_body),
        ),
        (
            NEWS_SOURCE,
            lambda: client.search_events(args.query, args.top_k, extra_body=extra_body),
        ),
    )
    for source, search in searches:
        source_started = time.perf_counter()
        try:
            response = search()
            response_data[source] = response.data
            http_status[source] = response.status_code
            if 200 <= response.status_code < 300:
                evidence_sets.append(normalize_evidence(response.data, source))
            else:
                errors_by_source[source] = f"HTTP {response.status_code}"
        except requests.RequestException as exc:
            response_data[source] = {"error": str(exc)}
            http_status[source] = None
            errors_by_source[source] = str(exc)
        finally:
            durations_by_source[source] = round(time.perf_counter() - source_started, 3)

    successful_sources = len(searches) - len(errors_by_source)
    if successful_sources == len(searches):
        status = "success"
    elif successful_sources:
        status = "partial"
    else:
        status = "error"
    error = "; ".join(
        f"{source}: {message}" for source, message in errors_by_source.items()
    )
    evidence = merge_evidence(*evidence_sets)
    duration = time.perf_counter() - started

    run_dir = save_run_artifacts(
        runs_dir=config.runs_dir,
        command=command,
        query=args.query,
        source="combined",
        endpoint="/v1/search + /v1/search/news",
        base_url=config.api_base_url,
        request_body=_search_request_body(args),
        response=response_data,
        evidence=evidence,
        duration_seconds=duration,
        status=status,
        http_status=http_status,
        error=error,
        errors_by_source=errors_by_source,
        durations_by_source=durations_by_source,
        invocation=_invocation_from_args(args, command),
    )
    return SearchRunResult(
        status=status,
        evidence=evidence,
        run_dir=run_dir,
        exit_code=0 if status == "success" else 1,
    )


def _execute_single_search(
    args: argparse.Namespace,
    *,
    command: str,
    endpoint: str,
    source: str,
    search_call: Callable[[OceanGraphClient, Dict[str, Any]], Any],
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
    request_body = _search_request_body(args)
    extra_body = _search_extra_body(args)
    try:
        response = search_call(client, extra_body)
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
        request_body=request_body,
        response=response_data,
        evidence=evidence,
        duration_seconds=duration,
        status=status,
        http_status=http_status,
        error=error,
        invocation=_invocation_from_args(args, command),
    )
    return SearchRunResult(
        status=status,
        evidence=evidence,
        run_dir=run_dir,
        exit_code=0 if status == "success" else 1,
    )


def _print_search_result(status: str, evidence: Dict[str, Any], run_dir) -> None:
    items = evidence.get("items", [])
    source_counts: Dict[str, int] = {}
    for item in items:
        source = str(item.get("source") or "unknown")
        source_counts[source] = source_counts.get(source, 0) + 1
    print(f"Status: {status}")
    print(f"Evidence items: {len(items)}")
    if source_counts:
        print("By source: " + ", ".join(f"{source}={count}" for source, count in sorted(source_counts.items())))
    for item in items[:5]:
        print(
            f"- [{item.get('rank')}] {_source_badge(item.get('source'))} "
            f"{item.get('title')} ({item.get('source')})"
        )
    print(f"Run ID: {Path(run_dir).name}")
    print(f"Run directory: {run_dir}")


def _source_badge(source: Any) -> str:
    if source == PAPER_SOURCE:
        return "[PAPER]"
    if source == NEWS_SOURCE:
        return "[NEWS]"
    return "[EVIDENCE]"


def cmd_run_list(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    runs = list_runs(config.runs_dir)
    if not runs:
        print(f"No runs found in {config.runs_dir}")
        return 0
    for run in runs:
        print(
            f"{run.get('run_id')}  {run.get('created_at')}  "
            f"{run.get('status')}  evidence={run.get('evidence_count', '?')}  "
            f"{run.get('command')}  {run.get('query')}"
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
    source_counts: Dict[str, int] = {}
    for item in evidence.get("items", []):
        source = str(item.get("source") or "unknown")
        source_counts[source] = source_counts.get(source, 0) + 1
    if source_counts:
        print("evidence_by_source: " + ", ".join(
            f"{source}={count}" for source, count in sorted(source_counts.items())
        ))
    for item in evidence.get("items", [])[:5]:
        print(
            f"- [{item.get('rank')}] {_source_badge(item.get('source'))} "
            f"{item.get('title')} ({item.get('source')})"
        )
    reports = [
        artifact.get("file")
        for artifact in metadata.get("derived_artifacts", [])
        if artifact.get("kind") == "report" and artifact.get("file")
    ]
    reports.extend(
        path.name
        for path in sorted(run_dir.glob("report-*.md"))
        if path.name not in reports
    )
    print(f"reports: {', '.join(reports) if reports else '(none)'}")
    print(f"run_dir: {run_dir}")
    return 0


def cmd_run_report(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    run_dir = find_run_dir(config.runs_dir, args.run_id)
    report_path = rebuild_report(run_dir)
    print(f"Regenerated: {report_path}")
    print("API request: no")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    if args.run_id and args.query and _report_should_use_run_id():
        print("Both run_id and --query were provided; using run_id and ignoring --query.")
    elif args.run_id and args.query:
        args.run_id = None

    if args.run_id:
        run_dir = find_run_dir(config.runs_dir, args.run_id)
        report_path = build_workflow_report(
            run_dir,
            args.report_type,
            config=config,
            llm_max_items=args.llm_max_items,
        )
        print("Input mode: saved run (no API request)")
        _print_report_synthesis_status(run_dir, args.report_type)
        print(f"Generated: {report_path}")
        return 0

    if not args.query:
        print("Error: provide either run_id or --query.", file=sys.stderr)
        return 2

    result = _execute_report_search(args)
    _print_search_result(result.status, result.evidence, result.run_dir)
    run_dir = result.run_dir
    report_path = build_workflow_report(
        run_dir,
        args.report_type,
        config=config,
        llm_max_items=args.llm_max_items,
    )
    print("Input mode: query (search run created)")
    _print_report_synthesis_status(run_dir, args.report_type)
    print(f"Generated: {report_path}")
    return result.exit_code


def _print_report_synthesis_status(run_dir: Path, report_type: str) -> None:
    if report_type not in {"literature", "event", "concept", "trend"}:
        return
    try:
        metadata = read_json(run_dir / "metadata.json")
    except (FileNotFoundError, ValueError):
        print("Synthesis: deterministic")
        return
    artifacts = [
        artifact
        for artifact in metadata.get("derived_artifacts", [])
        if artifact.get("kind") == "synthesis" and artifact.get("report_type") == report_type
    ]
    if not artifacts:
        print("Synthesis: deterministic (LLM not configured)")
        return
    artifact = artifacts[-1]
    if artifact.get("status") == "success":
        model = artifact.get("model") or "configured model"
        print(f"Synthesis: LLM-assisted ({model})")
        return
    error = _terminal_synthesis_error(artifact.get("error", "unavailable"))
    print(f"Synthesis: unavailable ({error})")


def _terminal_synthesis_error(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value or "unavailable")).strip()
    text = re.sub(r"^LLM HTTP \d+:\s*", "", text)
    return text or "unavailable"


def _report_should_use_run_id() -> bool:
    if not sys.stdin.isatty():
        print("Both run_id and --query were provided; defaulting to run_id in non-interactive mode.")
        return True
    answer = input("Both run_id and --query were provided. Use run_id and ignore --query? [yes/no] ").strip().lower()
    return answer in {"y", "yes"}


def _execute_report_search(args: argparse.Namespace) -> SearchRunResult:
    report_type = str(args.report_type)
    if report_type == "literature":
        return _execute_single_search(
            args,
            command="report literature",
            endpoint="/v1/search",
            source=PAPER_SOURCE,
            search_call=lambda client, body: client.search_papers(args.query, args.top_k, extra_body=body),
        )
    if report_type == "event":
        return _execute_single_search(
            args,
            command="report event",
            endpoint="/v1/search/news",
            source=NEWS_SOURCE,
            search_call=lambda client, body: client.search_events(args.query, args.top_k, extra_body=body),
        )
    return _execute_combined_search_for_report(args)


def _execute_combined_search_for_report(args: argparse.Namespace) -> SearchRunResult:
    return _execute_combined_search(args, command=f"report {args.report_type}")


def _search_request_body(args: argparse.Namespace) -> Dict[str, Any]:
    body = {"query": args.query, "top_k": args.top_k}
    body.update(_search_extra_body(args))
    return body


def _search_extra_body(args: argparse.Namespace) -> Dict[str, Any]:
    body: Dict[str, Any] = {}
    for attr, key in (
        ("time_range", "time_range"),
        ("start_date", "start_date"),
        ("end_date", "end_date"),
    ):
        value = getattr(args, attr, None)
        if value:
            body[key] = value
    if getattr(args, "types", None):
        body["types"] = [
            item.strip()
            for item in str(args.types).split(",")
            if item.strip()
        ]
    return body


def _invocation_from_args(args: argparse.Namespace, command: str) -> Dict[str, str]:
    if command.startswith("report "):
        return {
            "kind": "report",
            "name": command.removeprefix("report "),
        }
    return {"kind": "command", "name": command}


def _print_compact_json(data: Any) -> None:
    data = _redact_sensitive_values(data)
    if isinstance(data, dict):
        for key, value in data.items():
            print(f"{key}: {value}")
    else:
        print(data)


def _redact_sensitive_values(data: Any) -> Any:
    if isinstance(data, dict):
        sanitized: Dict[str, Any] = {}
        for key, value in data.items():
            lowered = str(key).lower()
            safe_metadata_keys = {"tokentype", "token_type"}
            if (
                lowered not in safe_metadata_keys
                and any(term in lowered for term in ("token", "key", "secret", "authorization"))
            ):
                sanitized[key] = "[redacted]"
            else:
                sanitized[key] = _redact_sensitive_values(value)
        return sanitized
    if isinstance(data, list):
        return [_redact_sensitive_values(item) for item in data]
    return data


if __name__ == "__main__":
    raise SystemExit(main())
