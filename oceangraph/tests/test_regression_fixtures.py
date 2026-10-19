import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from oceangraph import cli
from oceangraph.artifacts import build_workflow_report, read_json, save_run_artifacts
from oceangraph.evidence import NEWS_SOURCE, PAPER_SOURCE, merge_evidence, normalize_evidence
from oceangraph.reports import render_workflow_report


FIXTURE_DIR = Path(__file__).parent / "fixtures" / "regression"
GOLDEN_DIR = Path(__file__).parent / "golden" / "regression"


def _load_fixture(name):
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


class FixtureClient:
    def __init__(
        self,
        *,
        paper=None,
        news=None,
        paper_status=200,
        news_status=200,
        paper_error=None,
        news_error=None,
    ):
        self.paper = paper
        self.news = news
        self.paper_status = paper_status
        self.news_status = news_status
        self.paper_error = paper_error
        self.news_error = news_error

    def search_papers(self, query, top_k, extra_body=None):
        if self.paper_error is not None:
            raise self.paper_error
        return SimpleNamespace(status_code=self.paper_status, data=self.paper)

    def search_events(self, query, top_k, extra_body=None):
        if self.news_error is not None:
            raise self.news_error
        return SimpleNamespace(status_code=self.news_status, data=self.news)


def _run_search(tmp_path, monkeypatch, command, client, *, query="fixture query"):
    monkeypatch.setattr(cli, "OceanGraphClient", lambda config: client)
    code = cli.main(
        [
            "--api-key",
            "og_test_fixture_only",
            "--base-url",
            "https://example.test",
            "--runs-dir",
            str(tmp_path),
            command,
            "--query",
            query,
            "--top-k",
            "2",
        ]
    )
    run_dirs = [path for path in tmp_path.iterdir() if path.is_dir()]
    assert len(run_dirs) == 1
    return code, run_dirs[0]


def _assert_base_artifact_contract(run_dir):
    expected = {
        "request.json",
        "response.json",
        "evidence.json",
        "summary.md",
        "metadata.json",
    }
    assert expected.issubset({path.name for path in run_dir.iterdir()})
    metadata = read_json(run_dir / "metadata.json")
    assert metadata["artifact_contract_version"] == "1.0"
    assert metadata["evidence_schema_version"] == "2.0"
    for name in expected:
        assert name in metadata["artifact_files"]
    serialized = "\n".join(
        path.read_text(encoding="utf-8")
        for path in run_dir.iterdir()
        if path.is_file()
    )
    assert "og_test_fixture_only" not in serialized


def _report_inputs():
    paper_response = _load_fixture("paper_success.json")
    news_response = _load_fixture("news_success.json")
    paper_evidence = normalize_evidence(paper_response, PAPER_SOURCE)
    news_evidence = normalize_evidence(news_response, NEWS_SOURCE)
    combined_evidence = merge_evidence(paper_evidence, news_evidence)
    combined_response = {
        PAPER_SOURCE: paper_response,
        NEWS_SOURCE: news_response,
    }
    return {
        "literature": {
            "metadata": {
                "run_id": "fixture-literature-run",
                "command": "report literature",
                "query": "marine heatwave impacts on coral bleaching",
                "source": PAPER_SOURCE,
                "status": "success",
                "created_at": "2026-10-09T00:00:00Z",
            },
            "evidence": paper_evidence,
            "response": paper_response,
        },
        "event": {
            "metadata": {
                "run_id": "fixture-event-run",
                "command": "report event",
                "query": "marine heatwave reef reports",
                "source": NEWS_SOURCE,
                "status": "success",
                "created_at": "2026-10-09T00:00:00Z",
            },
            "evidence": news_evidence,
            "response": news_response,
        },
        "concept": {
            "metadata": {
                "run_id": "fixture-concept-run",
                "command": "report concept",
                "query": "marine heatwave",
                "source": "combined",
                "status": "success",
                "created_at": "2026-10-09T00:00:00Z",
            },
            "evidence": combined_evidence,
            "response": combined_response,
        },
        "trend": {
            "metadata": {
                "run_id": "fixture-trend-run",
                "command": "report trend",
                "query": "marine heatwave and coral bleaching trend",
                "source": "combined",
                "status": "success",
                "created_at": "2026-10-09T00:00:00Z",
            },
            "evidence": combined_evidence,
            "response": combined_response,
        },
    }


def test_paper_search_fixture_preserves_current_artifact_contract(tmp_path, monkeypatch):
    response = _load_fixture("paper_success.json")
    code, run_dir = _run_search(
        tmp_path,
        monkeypatch,
        "search-papers",
        FixtureClient(paper=response),
        query=response["query"],
    )

    assert code == 0
    _assert_base_artifact_contract(run_dir)
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")
    assert metadata["status"] == "success"
    assert metadata["evidence_counts_by_source"] == {PAPER_SOURCE: 2}
    assert [item["paper"]["paper_id"] for item in evidence["items"]] == [
        "https://openalex.org/W-FIXTURE-001",
        "https://openalex.org/W-FIXTURE-002",
    ]
    assert evidence["items"][0]["paper"]["publication"]["year"] == 2023
    assert evidence["items"][0]["keywords"] == [
        "marine heatwave",
        "coral bleaching",
        "heating rate",
    ]


def test_news_search_fixture_preserves_current_time_and_source_semantics(tmp_path, monkeypatch):
    response = _load_fixture("news_success.json")
    code, run_dir = _run_search(
        tmp_path,
        monkeypatch,
        "search-events",
        FixtureClient(news=response),
        query=response["query"],
    )

    assert code == 0
    _assert_base_artifact_contract(run_dir)
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")
    assert metadata["evidence_counts_by_source"] == {NEWS_SOURCE: 2}
    first = evidence["items"][0]
    assert first["news"]["publisher"] == "Fixture Ocean News"
    assert first["news"]["published_at"] == {
        "value": "2026-06-01T09:00:00Z",
        "provenance": "raw.date (assumed news publication time)",
    }
    assert "event_date" not in first["news"]


def test_combined_search_fixture_merges_and_reranks_both_sources(tmp_path, monkeypatch):
    paper = _load_fixture("paper_success.json")
    news = _load_fixture("news_success.json")
    code, run_dir = _run_search(
        tmp_path,
        monkeypatch,
        "search-evidence",
        FixtureClient(paper=paper, news=news),
        query=paper["query"],
    )

    assert code == 0
    _assert_base_artifact_contract(run_dir)
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")
    assert metadata["status"] == "success"
    assert metadata["http_status"] == {NEWS_SOURCE: 200, PAPER_SOURCE: 200}
    assert metadata["evidence_counts_by_source"] == {
        NEWS_SOURCE: 2,
        PAPER_SOURCE: 2,
    }
    assert [item["score"] for item in evidence["items"]] == [0.91, 0.83, 0.74, 0.62]
    assert [item["rank"] for item in evidence["items"]] == [1, 2, 3, 4]


def test_empty_search_fixture_remains_a_successful_zero_result_run(tmp_path, monkeypatch):
    response = _load_fixture("empty_paper.json")
    code, run_dir = _run_search(
        tmp_path,
        monkeypatch,
        "search-papers",
        FixtureClient(paper=response),
        query=response["query"],
    )

    assert code == 0
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")
    assert metadata["status"] == "success"
    assert metadata["evidence_count"] == 0
    assert evidence == {"schema_version": "2.0", "items": []}


@pytest.mark.parametrize("status_code", [401, 429, 503])
def test_single_search_http_error_fixtures_are_saved_for_audit(
    tmp_path,
    monkeypatch,
    status_code,
):
    response = _load_fixture("http_errors.json")[str(status_code)]
    code, run_dir = _run_search(
        tmp_path,
        monkeypatch,
        "search-papers",
        FixtureClient(paper=response, paper_status=status_code),
    )

    assert code == 1
    metadata = read_json(run_dir / "metadata.json")
    assert metadata["status"] == "error"
    assert metadata["http_status"] == status_code
    assert metadata["error"] == f"HTTP {status_code}"
    assert read_json(run_dir / "response.json") == response
    assert read_json(run_dir / "evidence.json")["items"] == []


def test_single_search_timeout_is_saved_for_audit(tmp_path, monkeypatch):
    code, run_dir = _run_search(
        tmp_path,
        monkeypatch,
        "search-papers",
        FixtureClient(paper_error=requests.Timeout("fixture paper timeout")),
    )

    assert code == 1
    metadata = read_json(run_dir / "metadata.json")
    assert metadata["status"] == "error"
    assert metadata["http_status"] is None
    assert metadata["error"] == "fixture paper timeout"
    assert read_json(run_dir / "response.json") == {"error": "fixture paper timeout"}


def test_legacy_fixture_is_rejected_by_current_workflow_report(tmp_path):
    legacy_evidence = _load_fixture("legacy_evidence_v1.json")
    run_dir = save_run_artifacts(
        runs_dir=tmp_path,
        command="search-papers",
        query="legacy fixture",
        source=PAPER_SOURCE,
        endpoint="/v1/search",
        base_url="https://example.test",
        request_body={"query": "legacy fixture", "top_k": 1},
        response={"evidence": []},
        evidence=legacy_evidence,
        duration_seconds=0.0,
        status="success",
        http_status=200,
    )

    with pytest.raises(ValueError, match="Run a new query"):
        build_workflow_report(run_dir, "literature")


@pytest.mark.parametrize("report_type", ["literature", "event", "concept", "trend"])
def test_deterministic_report_matches_regression_golden(report_type):
    inputs = _report_inputs()[report_type]
    actual = render_workflow_report(report_type=report_type, **inputs)
    expected = (GOLDEN_DIR / f"report-{report_type}.md").read_text(encoding="utf-8")

    assert actual == expected
