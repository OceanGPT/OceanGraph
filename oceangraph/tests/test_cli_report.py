from argparse import Namespace
import json

import pytest

from oceangraph import cli
from oceangraph.artifacts import read_json, save_run_artifacts


def _sample_run(tmp_path, *, query="saved query"):
    return save_run_artifacts(
        runs_dir=tmp_path,
        command="search-papers",
        query=query,
        source="paper_wiki",
        endpoint="/v1/search",
        base_url="http://example.test",
        request_body={"query": query, "top_k": 1},
        response={"results": []},
        evidence={
            "schema_version": "2.0",
            "items": [
                {
                    "rank": 1,
                    "source": "paper_wiki",
                    "type": "paper_section",
                    "title": "Saved paper evidence",
                    "summary": "Evidence from a saved run.",
                    "score": 0.9,
                    "url": "",
                    "graph_path": [],
                    "raw": {},
                }
            ]
        },
        duration_seconds=0.1,
        status="success",
        http_status=200,
    )


def test_report_from_run_id_keeps_existing_workflow(tmp_path, capsys):
    run_dir = _sample_run(tmp_path)

    code = cli.main(["--runs-dir", str(tmp_path), "report", "literature", run_dir.name])

    assert code == 0
    assert (run_dir / "report-literature.md").exists()
    metadata = read_json(run_dir / "metadata.json")
    assert "report-literature.md" in metadata["artifact_files"]
    assert "Generated:" in capsys.readouterr().out


def test_report_prints_llm_synthesis_error_and_passes_max_items(tmp_path, monkeypatch, capsys):
    run_dir = _sample_run(tmp_path)
    seen = {}

    def fake_build_workflow_report(run_dir_arg, report_type, *, config=None, llm_max_items=12):
        seen["llm_max_items"] = llm_max_items
        metadata_path = run_dir_arg / "metadata.json"
        metadata = read_json(metadata_path)
        metadata["derived_artifacts"] = [
            {
                "kind": "synthesis",
                "report_type": "literature",
                "status": "error",
                "error": "LLM HTTP 403: insufficient_user_quota - 用户额度不足",
            }
        ]
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        report_path = run_dir_arg / "report-literature.md"
        report_path.write_text("# report\n", encoding="utf-8")
        return report_path

    monkeypatch.setattr(cli, "build_workflow_report", fake_build_workflow_report)

    code = cli.main([
        "--runs-dir",
        str(tmp_path),
        "report",
        "literature",
        run_dir.name,
        "--llm-max-items",
        "3",
    ])

    out = capsys.readouterr().out
    assert code == 0
    assert seen["llm_max_items"] == 3
    assert "Synthesis: unavailable (insufficient_user_quota - 用户额度不足)" in out


def test_event_report_prints_llm_synthesis_error(tmp_path, monkeypatch, capsys):
    run_dir = _sample_run(tmp_path)

    def fake_build_workflow_report(run_dir_arg, report_type, *, config=None, llm_max_items=12):
        metadata_path = run_dir_arg / "metadata.json"
        metadata = read_json(metadata_path)
        metadata["derived_artifacts"] = [
            {
                "kind": "synthesis",
                "report_type": "event",
                "status": "error",
                "error": "LLM HTTP 403: insufficient_user_quota - 用户额度不足",
            }
        ]
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        report_path = run_dir_arg / "report-event.md"
        report_path.write_text("# report\n", encoding="utf-8")
        return report_path

    monkeypatch.setattr(cli, "build_workflow_report", fake_build_workflow_report)

    code = cli.main(["--runs-dir", str(tmp_path), "report", "event", run_dir.name])

    out = capsys.readouterr().out
    assert code == 0
    assert "Synthesis: unavailable (insufficient_user_quota - 用户额度不足)" in out


def test_run_show_marks_evidence_source(tmp_path, capsys):
    run_dir = _sample_run(tmp_path)

    code = cli.main(["--runs-dir", str(tmp_path), "run", "show", run_dir.name])

    assert code == 0
    assert "[PAPER] Saved paper evidence" in capsys.readouterr().out


def test_report_from_query_runs_search_then_generates_report(tmp_path, monkeypatch):
    created_run = _sample_run(tmp_path, query="new query")

    def fake_execute_report_search(args: Namespace):
        return cli.SearchRunResult(
            status="success",
            evidence={"items": []},
            run_dir=created_run,
            exit_code=0,
        )

    monkeypatch.setattr(cli, "_execute_report_search", fake_execute_report_search)

    code = cli.main(["--runs-dir", str(tmp_path), "report", "literature", "--query", "new query"])

    assert code == 0
    assert (created_run / "report-literature.md").exists()


def test_report_run_id_and_query_defaults_to_run_id_non_interactive(tmp_path, monkeypatch):
    saved_run = _sample_run(tmp_path, query="saved query")
    query_run = _sample_run(tmp_path, query="query should not be used")

    def fail_if_query_mode(args: Namespace):
        raise AssertionError("--query mode should not run when run_id is present in non-interactive mode")

    monkeypatch.setattr(cli, "_execute_report_search", fail_if_query_mode)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: False)

    code = cli.main([
        "--runs-dir",
        str(tmp_path),
        "report",
        "event",
        saved_run.name,
        "--query",
        "ignored query",
    ])

    assert code == 0
    assert (saved_run / "report-event.md").exists()
    assert not (query_run / "report-event.md").exists()


def test_concept_report_requires_query_and_rejects_run_id():
    parser = cli.build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(["report", "concept", "saved-run-id"])

    args = parser.parse_args(["report", "concept", "--query", "ocean acidification"])
    assert args.run_id is None
    assert args.query == "ocean acidification"


def test_trend_report_requires_query_and_rejects_run_id():
    parser = cli.build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(["report", "trend", "saved-run-id"])

    args = parser.parse_args(["report", "trend", "--query", "coral bleaching since 1980"])
    assert args.run_id is None
    assert args.query == "coral bleaching since 1980"
