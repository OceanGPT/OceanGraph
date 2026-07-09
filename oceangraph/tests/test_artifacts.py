import json

import pytest

from oceangraph.artifacts import build_workflow_report, read_json, rebuild_report, save_run_artifacts


def test_save_run_artifacts_creates_contract_files(tmp_path):
    run_dir = save_run_artifacts(
        runs_dir=tmp_path,
        command="search-papers",
        query="coral reefs",
        source="paper_wiki",
        endpoint="/v1/search",
        base_url="http://example.test",
        request_body={"query": "coral reefs", "top_k": 1},
        response={"results": []},
        evidence={"schema_version": "2.0", "items": []},
        duration_seconds=0.1,
        status="success",
        http_status=200,
    )

    assert (run_dir / "request.json").exists()
    assert (run_dir / "response.json").exists()
    assert (run_dir / "evidence.json").exists()
    assert (run_dir / "summary.md").exists()
    assert (run_dir / "metadata.json").exists()
    metadata = read_json(run_dir / "metadata.json")
    assert metadata["artifact_contract_version"] == "1.0"
    assert metadata["evidence_schema_version"] == "2.0"
    assert metadata["evidence_count"] == 0
    assert metadata["evidence_counts_by_source"] == {}
    assert metadata["invocation"] == {"kind": "command", "name": "search-papers"}

    request_text = (run_dir / "request.json").read_text(encoding="utf-8")
    assert "Authorization" not in request_text
    assert "og_live_" not in request_text


def test_build_workflow_report_creates_report_file(tmp_path):
    run_dir = save_run_artifacts(
        runs_dir=tmp_path,
        command="search-events",
        query="coral bleaching",
        source="news_wiki",
        endpoint="/v1/search/news",
        base_url="http://example.test",
        request_body={"query": "coral bleaching", "top_k": 1},
        response={"results": []},
        evidence={
            "schema_version": "2.0",
            "items": [
                {
                    "rank": 1,
                    "source": "news_wiki",
                    "type": "news_event",
                    "title": "Bleaching event",
                    "summary": "",
                    "score": 0.0,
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

    report_path = build_workflow_report(run_dir, "event")

    assert report_path.name == "report-event.md"
    assert "Bleaching event" in report_path.read_text(encoding="utf-8")
    metadata = read_json(run_dir / "metadata.json")
    assert "report-event.md" in metadata["artifact_files"]
    assert metadata["derived_artifacts"][0]["report_type"] == "event"
    assert metadata["derived_artifacts"][0]["mode"] == "deterministic"
    assert metadata["evidence_count"] == 1
    assert metadata["evidence_counts_by_source"] == {"news_wiki": 1}
    assert "report-event.md" in (run_dir / "summary.md").read_text(encoding="utf-8")


def test_rebuild_report_upgrades_old_metadata(tmp_path):
    run_dir = save_run_artifacts(
        runs_dir=tmp_path,
        command="search-papers",
        query="coral reefs",
        source="paper_wiki",
        endpoint="/v1/search",
        base_url="http://example.test",
        request_body={"query": "coral reefs", "top_k": 1},
        response={"results": []},
        evidence={"schema_version": "2.0", "items": [{"source": "paper_wiki", "title": "Evidence"}]},
        duration_seconds=0.1,
        status="success",
        http_status=200,
    )
    metadata = read_json(run_dir / "metadata.json")
    metadata.pop("artifact_contract_version")
    metadata.pop("evidence_count")
    metadata.pop("evidence_counts_by_source")
    (run_dir / "metadata.json").write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )

    rebuild_report(run_dir)

    upgraded = read_json(run_dir / "metadata.json")
    assert upgraded["artifact_contract_version"] == "1.0"
    assert upgraded["evidence_count"] == 1
    assert upgraded["summary_generated_at"]
    assert upgraded["invocation"]["name"] == "search-papers"


def test_workflow_report_rejects_legacy_evidence_schema(tmp_path):
    run_dir = save_run_artifacts(
        runs_dir=tmp_path,
        command="search-papers",
        query="legacy",
        source="paper_wiki",
        endpoint="/v1/search",
        base_url="http://example.test",
        request_body={"query": "legacy", "top_k": 1},
        response={"results": []},
        evidence={"items": []},
        duration_seconds=0.1,
        status="success",
        http_status=200,
    )

    with pytest.raises(ValueError, match="Run a new query"):
        build_workflow_report(run_dir, "literature")
