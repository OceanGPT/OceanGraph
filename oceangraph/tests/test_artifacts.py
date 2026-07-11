import json
from types import SimpleNamespace

import pytest

from oceangraph.config import load_config
from oceangraph.artifacts import (
    build_workflow_report,
    read_json,
    rebuild_report,
    save_literature_synthesis_artifacts,
    save_run_artifacts,
)


def _paper_run(tmp_path):
    return save_run_artifacts(
        runs_dir=tmp_path,
        command="search-papers",
        query="coral reefs",
        source="paper_wiki",
        endpoint="/v1/search",
        base_url="http://example.test",
        request_body={"query": "coral reefs", "top_k": 1},
        response={"results": []},
        evidence={
            "schema_version": "2.0",
            "items": [
                {
                    "rank": 1,
                    "source": "paper_wiki",
                    "type": "paper_section",
                    "title": "Paper title - Section title",
                    "summary": "Evidence summary.",
                    "score": 0.9,
                    "url": "https://example.test/paper",
                    "keywords": ["coral reefs", "calcification"],
                    "paper": {
                        "paper_id": "P1",
                        "section_id": "S1",
                        "publication": {"year": 2020, "provenance": "raw.paper.year"},
                    },
                    "raw": {
                        "paper": {"title": "Paper title"},
                        "section": {"title": "Section title"},
                    },
                }
            ],
        },
        duration_seconds=0.1,
        status="success",
        http_status=200,
    )


def _event_run(tmp_path):
    long_summary = "A marine heatwave affected reefs and caused bleaching risk in 2026. " * 40
    return save_run_artifacts(
        runs_dir=tmp_path,
        command="search-events",
        query="coral bleaching",
        source="news_wiki",
        endpoint="/v1/search/news",
        base_url="http://example.test",
        request_body={"query": "coral bleaching", "top_k": 1},
        response={"news": []},
        evidence={
            "schema_version": "2.0",
            "items": [
                {
                    "rank": 1,
                    "source": "news_wiki",
                    "type": "news_article",
                    "title": "Marine heatwave bleaching",
                    "summary": long_summary,
                    "score": 0.7,
                    "url": "https://example.test/a",
                    "keywords": ["marine heatwave", "coral bleaching"],
                    "news": {
                        "publisher": "Example News",
                        "event_id": "evt-123",
                        "article_id": "article-1",
                        "event_date": {
                            "value": "2026-05-31",
                            "provenance": "raw.event_date",
                        },
                        "published_at": {
                            "value": "2026-06-01",
                            "provenance": "raw.published_at",
                        },
                    },
                    "raw": {},
                }
            ],
        },
        duration_seconds=0.1,
        status="success",
        http_status=200,
    )


def _concept_run(tmp_path):
    return save_run_artifacts(
        runs_dir=tmp_path,
        command="report concept",
        query="ocean acidification",
        source="combined",
        endpoint="/v1/search + /v1/search/news",
        base_url="http://example.test",
        request_body={"query": "ocean acidification", "top_k": 2},
        response={
            "wiki_context": (
                "Ocean acidification is the decrease in seawater pH. "
                "Semantic relations:\n"
                "- Ocean acidification --affects--> Calcification: lower pH changes carbonate availability."
            )
        },
        evidence={
            "schema_version": "2.0",
            "items": [
                {
                    "rank": 1,
                    "source": "paper_wiki",
                    "type": "paper_section",
                    "title": "Carbonate chemistry paper",
                    "summary": "Paper evidence links acidification to carbonate chemistry and calcification.",
                    "score": 0.8,
                    "url": "https://example.test/paper",
                    "keywords": ["carbonate chemistry", "calcification"],
                    "paper": {
                        "publication": {"year": 2024, "provenance": "raw.paper.year"},
                    },
                    "raw": {
                        "paper": {"title": "Carbonate chemistry paper"},
                        "section": {"title": "Calcification section"},
                    },
                },
                {
                    "rank": 2,
                    "source": "news_wiki",
                    "type": "news_article",
                    "title": "Public reef signal",
                    "summary": "News evidence describes public concern about reef impacts.",
                    "score": 0.6,
                    "url": "https://example.test/news",
                    "keywords": ["reef impacts"],
                    "news": {
                        "publisher": "Example News",
                        "article_id": "article-1",
                        "published_at": {"value": "2026-06-01", "provenance": "raw.date"},
                    },
                },
            ],
        },
        duration_seconds=0.1,
        status="success",
        http_status=200,
    )


def _trend_run(tmp_path):
    return save_run_artifacts(
        runs_dir=tmp_path,
        command="report trend",
        query="coral bleaching trend",
        source="combined",
        endpoint="/v1/search + /v1/search/news",
        base_url="http://example.test",
        request_body={"query": "coral bleaching trend", "top_k": 2},
        response={"paper_wiki": {}, "news_wiki": {}},
        evidence={
            "schema_version": "2.0",
            "items": [
                {
                    "rank": 1,
                    "source": "paper_wiki",
                    "type": "paper_section",
                    "title": "Long-term bleaching heat stress",
                    "summary": "Paper evidence describes increasing bleaching-level heat stress from 1985 to 2012.",
                    "score": 0.8,
                    "url": "https://example.test/paper",
                    "keywords": ["heat stress", "bleaching"],
                    "paper": {
                        "publication": {"year": 2022, "provenance": "raw.paper.year"},
                        "study_period": {
                            "start_year": 1985,
                            "end_year": 2012,
                            "provenance": "text_inferred",
                        },
                    },
                    "raw": {
                        "paper": {"title": "Long-term bleaching heat stress"},
                        "section": {"title": "Bleaching heat stress section"},
                    },
                },
                {
                    "rank": 2,
                    "source": "news_wiki",
                    "type": "news_article",
                    "title": "Recent global bleaching article",
                    "summary": "News evidence reports large-scale bleaching signals in 2024.",
                    "score": 0.6,
                    "url": "https://example.test/news",
                    "keywords": ["global bleaching", "marine heatwave"],
                    "news": {
                        "publisher": "Example News",
                        "article_id": "article-1",
                        "published_at": {"value": "2024-04-15", "provenance": "raw.date"},
                    },
                    "raw": {},
                },
            ],
        },
        duration_seconds=0.1,
        status="success",
        http_status=200,
    )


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


def test_save_literature_synthesis_artifacts_redacts_auth_header(tmp_path):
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
    fake_key = "test-llm-key-1234567890"

    save_literature_synthesis_artifacts(
        run_dir,
        llm_request={
            "url": "https://llm.example.test/v1/chat/completions",
            "headers": {"Authorization": f"Bearer {fake_key}"},
            "json": {"model": "test-model"},
        },
        llm_response={"choices": []},
        synthesis={"executive_summary": []},
        model="test-model",
        status="success",
    )

    assert (run_dir / "llm-request.json").exists()
    assert (run_dir / "llm-response.json").exists()
    assert (run_dir / "synthesis.json").exists()
    assert fake_key not in (run_dir / "llm-request.json").read_text(encoding="utf-8")
    assert read_json(run_dir / "llm-request.json")["headers"]["Authorization"] == "[redacted]"
    metadata = read_json(run_dir / "metadata.json")
    assert "llm-request.json" in metadata["artifact_files"]
    synthesis_artifact = [
        item for item in metadata["derived_artifacts"] if item["kind"] == "synthesis"
    ][0]
    assert synthesis_artifact["report_type"] == "literature"
    assert synthesis_artifact["model"] == "test-model"


def test_literature_workflow_report_includes_llm_synthesis(tmp_path, monkeypatch):
    run_dir = _paper_run(tmp_path)
    fake_key = "test-llm-key-1234567890"
    config = load_config(
        env={
            "OCEANGRAPH_LLM_BASE_URL": "https://llm.example.test/v1",
            "OCEANGRAPH_LLM_API_KEY": fake_key,
            "OCEANGRAPH_LLM_MODEL": "test-model",
        }
    )

    class FakeClient:
        def __init__(self, config):
            self.config = config

        def chat_completion(self, messages, *, response_format=None):
            return type(
                "Response",
                (),
                {
                    "status_code": 200,
                    "data": {
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {
                                            "executive_summary": ["LLM summary"],
                                            "core_findings": [
                                                {
                                                    "finding": "LLM grounded finding",
                                                    "supporting_evidence_ids": ["E1"],
                                                    "caveat": "limited run",
                                                }
                                            ],
                                            "agreements_differences_tensions": {
                                                "agreements": ["agreement"],
                                                "differences": ["difference"],
                                                "tensions": ["tension"],
                                            },
                                            "limitations": ["limitation"],
                                            "next_steps": ["next step"],
                                        }
                                    )
                                }
                            }
                        ]
                    },
                },
            )()

    monkeypatch.setattr("oceangraph.artifacts.OpenAICompatibleLLMClient", FakeClient)

    report_path = build_workflow_report(run_dir, "literature", config=config)
    report = report_path.read_text(encoding="utf-8")

    assert "## LLM Synthesis" not in report
    assert "## Executive Summary" in report
    assert "## Core Findings" in report
    assert "LLM grounded finding" in report
    assert "Supporting evidence: `E1`" in report
    assert "## Agreements, Differences, and Tensions" in report
    assert "No LLM agreements were returned" not in report
    assert (run_dir / "synthesis.json").exists()
    assert (run_dir / "llm-request.json").exists()
    assert fake_key not in (run_dir / "llm-request.json").read_text(encoding="utf-8")
    metadata = read_json(run_dir / "metadata.json")
    assert any(item.get("kind") == "synthesis" and item.get("status") == "success" for item in metadata["derived_artifacts"])


def test_literature_workflow_report_falls_back_when_llm_fails(tmp_path, monkeypatch):
    run_dir = _paper_run(tmp_path)
    config = load_config(
        env={
            "OCEANGRAPH_LLM_API_KEY": "test-llm-key-1234567890",
            "OCEANGRAPH_LLM_MODEL": "test-model",
        }
    )

    class FailingClient:
        def __init__(self, config):
            self.config = config

        def chat_completion(self, messages, *, response_format=None):
            raise RuntimeError("LLM unavailable")

    monkeypatch.setattr("oceangraph.artifacts.OpenAICompatibleLLMClient", FailingClient)

    report_path = build_workflow_report(run_dir, "literature", config=config)
    report = report_path.read_text(encoding="utf-8")

    assert "Synthesis artifact: attempted but unavailable (LLM unavailable)" in report
    assert "Evidence Coverage" in report
    metadata = read_json(run_dir / "metadata.json")
    assert any(item.get("kind") == "synthesis" and item.get("status") == "error" for item in metadata["derived_artifacts"])


def test_literature_workflow_report_surfaces_llm_provider_error_code(tmp_path, monkeypatch):
    run_dir = _paper_run(tmp_path)
    config = load_config(
        env={
            "OCEANGRAPH_LLM_API_KEY": "test-llm-key-1234567890",
            "OCEANGRAPH_LLM_MODEL": "test-model",
        }
    )

    class QuotaClient:
        def __init__(self, config):
            self.config = config

        def chat_completion(self, messages, *, response_format=None):
            return SimpleNamespace(
                status_code=403,
                data={
                    "error": {
                        "code": "insufficient_user_quota",
                        "message": "quota exhausted (request id: abc123)",
                    }
                },
            )

    monkeypatch.setattr("oceangraph.artifacts.OpenAICompatibleLLMClient", QuotaClient)

    report_path = build_workflow_report(run_dir, "literature", config=config)
    report = report_path.read_text(encoding="utf-8")

    assert "LLM HTTP 403: insufficient_user_quota - quota exhausted" in report
    assert "request id" not in report


def test_event_workflow_report_includes_llm_synthesis_and_keeps_full_summary(tmp_path, monkeypatch):
    run_dir = _event_run(tmp_path)
    fake_key = "test-llm-key-event-1234567890"
    config = load_config(
        env={
            "OCEANGRAPH_LLM_BASE_URL": "https://llm.example.test/v1",
            "OCEANGRAPH_LLM_API_KEY": fake_key,
            "OCEANGRAPH_LLM_MODEL": "test-model",
        }
    )

    class FakeClient:
        def __init__(self, config):
            self.config = config

        def chat_completion(self, messages, *, response_format=None):
            assert "marine heatwave" in messages[1]["content"]
            return SimpleNamespace(
                status_code=200,
                data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "executive_summary": ["Event LLM summary"],
                                        "key_event_findings": [
                                            {
                                                "finding": "LLM grounded event finding",
                                                "supporting_evidence_ids": ["E1"],
                                                "caveat": "single retrieved article",
                                            }
                                        ],
                                        "reported_impacts": [
                                            {
                                                "impact": "LLM grounded impact",
                                                "supporting_evidence_ids": ["E1"],
                                                "caveat": "impact wording follows article evidence",
                                            }
                                        ],
                                        "agreements_differences_uncertainties": {
                                            "agreements": ["agreement"],
                                            "differences": ["difference"],
                                            "uncertainties": ["uncertainty"],
                                        },
                                        "follow_up_questions": ["follow up"],
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr("oceangraph.artifacts.OpenAICompatibleLLMClient", FakeClient)

    report_path = build_workflow_report(run_dir, "event", config=config)
    report = report_path.read_text(encoding="utf-8")

    assert "## LLM Synthesis" not in report
    assert "## Key Event Findings" in report
    assert "LLM grounded event finding" in report
    assert "Supporting evidence: `E1`" in report
    assert "LLM grounded impact" in report
    assert "A marine heatwave affected reefs and caused bleaching risk in 2026. " * 20 in report
    assert (run_dir / "synthesis-event.json").exists()
    assert (run_dir / "llm-request-event.json").exists()
    assert (run_dir / "llm-response-event.json").exists()
    assert fake_key not in (run_dir / "llm-request-event.json").read_text(encoding="utf-8")
    assert read_json(run_dir / "llm-request-event.json")["headers"]["Authorization"] == "[redacted]"
    metadata = read_json(run_dir / "metadata.json")
    assert any(
        item.get("kind") == "synthesis"
        and item.get("report_type") == "event"
        and item.get("status") == "success"
        for item in metadata["derived_artifacts"]
    )


def test_event_workflow_report_falls_back_when_llm_fails(tmp_path, monkeypatch):
    run_dir = _event_run(tmp_path)
    config = load_config(
        env={
            "OCEANGRAPH_LLM_API_KEY": "test-llm-key-event-1234567890",
            "OCEANGRAPH_LLM_MODEL": "test-model",
        }
    )

    class FailingClient:
        def __init__(self, config):
            self.config = config

        def chat_completion(self, messages, *, response_format=None):
            raise RuntimeError("event LLM unavailable")

    monkeypatch.setattr("oceangraph.artifacts.OpenAICompatibleLLMClient", FailingClient)

    report_path = build_workflow_report(run_dir, "event", config=config)
    report = report_path.read_text(encoding="utf-8")

    assert "Synthesis artifact: attempted but unavailable (event LLM unavailable)" in report
    assert "## Event Coverage" in report
    assert (run_dir / "synthesis-event.json").exists()
    metadata = read_json(run_dir / "metadata.json")
    assert any(
        item.get("kind") == "synthesis"
        and item.get("report_type") == "event"
        and item.get("status") == "error"
        for item in metadata["derived_artifacts"]
    )


def test_concept_workflow_report_includes_llm_explanation(tmp_path, monkeypatch):
    run_dir = _concept_run(tmp_path)
    fake_key = "test-llm-key-concept-1234567890"
    config = load_config(
        env={
            "OCEANGRAPH_LLM_BASE_URL": "https://llm.example.test/v1",
            "OCEANGRAPH_LLM_API_KEY": fake_key,
            "OCEANGRAPH_LLM_MODEL": "test-model",
        }
    )

    class FakeClient:
        def __init__(self, config):
            self.config = config

        def chat_completion(self, messages, *, response_format=None):
            assert "ocean acidification" in messages[1]["content"]
            assert "P1" in messages[1]["content"]
            assert "N1" in messages[1]["content"]
            return SimpleNamespace(
                status_code=200,
                data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "working_definition": "LLM grounded concept definition.",
                                        "definition_caveat": "Definition follows saved evidence.",
                                        "related_entities": [
                                            {
                                                "entity": "Calcification",
                                                "relationship": "Explained as affected by acidification.",
                                                "supporting_evidence_ids": ["P1"],
                                                "source_note": "wiki relation and paper evidence",
                                            }
                                        ],
                                        "scientific_evidence": [
                                            {
                                                "explanation": "LLM explains paper evidence.",
                                                "supporting_evidence_ids": ["P1"],
                                                "caveat": "single paper item",
                                            }
                                        ],
                                        "public_signals": [
                                            {
                                                "signal": "LLM explains public signal.",
                                                "supporting_evidence_ids": ["N1"],
                                                "caveat": "single news item",
                                            }
                                        ],
                                        "limitations": ["limited concept evidence"],
                                        "follow_up_searches": ["Search carbonate chemistry mechanisms"],
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr("oceangraph.artifacts.OpenAICompatibleLLMClient", FakeClient)

    report_path = build_workflow_report(run_dir, "concept", config=config)
    report = report_path.read_text(encoding="utf-8")

    assert "## LLM Synthesis" not in report
    assert "LLM grounded concept definition." in report
    assert "Caveat: Definition follows saved evidence." in report
    assert "Related Entities Explained" in report
    assert "Calcification" in report
    assert "LLM explains paper evidence." in report
    assert "Supporting evidence: `P1`" in report
    assert "LLM explains public signal." in report
    assert "Supporting evidence: `N1`" in report
    assert "Search carbonate chemistry mechanisms" in report
    assert (run_dir / "synthesis-concept.json").exists()
    assert (run_dir / "llm-request-concept.json").exists()
    assert (run_dir / "llm-response-concept.json").exists()
    assert fake_key not in (run_dir / "llm-request-concept.json").read_text(encoding="utf-8")
    assert read_json(run_dir / "llm-request-concept.json")["headers"]["Authorization"] == "[redacted]"
    metadata = read_json(run_dir / "metadata.json")
    assert any(
        item.get("kind") == "synthesis"
        and item.get("report_type") == "concept"
        and item.get("status") == "success"
        for item in metadata["derived_artifacts"]
    )


def test_concept_workflow_report_falls_back_when_llm_fails(tmp_path, monkeypatch):
    run_dir = _concept_run(tmp_path)
    config = load_config(
        env={
            "OCEANGRAPH_LLM_API_KEY": "test-llm-key-concept-1234567890",
            "OCEANGRAPH_LLM_MODEL": "test-model",
        }
    )

    class FailingClient:
        def __init__(self, config):
            self.config = config

        def chat_completion(self, messages, *, response_format=None):
            raise RuntimeError("concept LLM unavailable")

    monkeypatch.setattr("oceangraph.artifacts.OpenAICompatibleLLMClient", FailingClient)

    report_path = build_workflow_report(run_dir, "concept", config=config)
    report = report_path.read_text(encoding="utf-8")

    assert "Synthesis artifact: attempted but unavailable (concept LLM unavailable)" in report
    assert "## Working Definition" in report
    assert (run_dir / "synthesis-concept.json").exists()
    metadata = read_json(run_dir / "metadata.json")
    assert any(
        item.get("kind") == "synthesis"
        and item.get("report_type") == "concept"
        and item.get("status") == "error"
        for item in metadata["derived_artifacts"]
    )


def test_trend_workflow_report_includes_llm_assisted_sections(tmp_path, monkeypatch):
    run_dir = _trend_run(tmp_path)
    fake_key = "test-llm-key-trend-1234567890"
    config = load_config(
        env={
            "OCEANGRAPH_LLM_BASE_URL": "https://llm.example.test/v1",
            "OCEANGRAPH_LLM_API_KEY": fake_key,
            "OCEANGRAPH_LLM_MODEL": "test-model",
        }
    )

    class FakeClient:
        def __init__(self, config):
            self.config = config

        def chat_completion(self, messages, *, response_format=None):
            assert "direction-of-change assessment" in messages[1]["content"]
            assert "P1" in messages[1]["content"]
            assert "N1" in messages[1]["content"]
            return SimpleNamespace(
                status_code=200,
                data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "long_term_research_overview": "Paper evidence suggests a long-term heat-stress signal.",
                                        "long_term_research_signals": [
                                            {
                                                "signal": "P1 describes increasing bleaching-level heat stress across a multi-decade period.",
                                                "supporting_evidence_ids": ["P1"],
                                                "caveat": "single paper item",
                                            }
                                        ],
                                        "recent_event_overview": "News evidence points to recent public reporting rather than a trend dataset.",
                                        "recent_event_signals": [
                                            {
                                                "signal": "N1 reports large-scale bleaching signals in 2024.",
                                                "supporting_evidence_ids": ["N1"],
                                                "caveat": "news signal only",
                                            }
                                        ],
                                        "direction_assessments": [
                                            {
                                                "dimension": "intensity",
                                                "assessment": "P1 and N1 are consistent with discussing intensification signals, but not formal rates.",
                                                "supporting_evidence_ids": ["P1", "N1"],
                                                "caveat": "not a statistical estimate",
                                            }
                                        ],
                                        "evidence_strength": {
                                            "level": "moderate",
                                            "rationale": "paper and news evidence both exist but are limited.",
                                        },
                                        "evidence_gaps": ["Annual bleaching frequency data are missing."],
                                        "suggested_searches": ["Search annual coral bleaching frequency datasets"],
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr("oceangraph.artifacts.OpenAICompatibleLLMClient", FakeClient)

    report_path = build_workflow_report(run_dir, "trend", config=config)
    report = report_path.read_text(encoding="utf-8")

    assert "## LLM Synthesis" not in report
    assert "Paper evidence suggests a long-term heat-stress signal." in report
    assert "P1 describes increasing bleaching-level heat stress" in report
    assert "N1 reports large-scale bleaching signals in 2024." in report
    assert "Signals related to intensity" in report
    assert "P1 and N1 are consistent with discussing intensification signals" in report
    assert "Annual bleaching frequency data are missing." in report
    assert "Search annual coral bleaching frequency datasets" in report
    assert "Paper Evidence Cards" in report
    assert "News Evidence Cards" in report
    assert "Synthesis artifact: generated with the configured LLM and stored in `synthesis-trend.json`." in report
    assert (run_dir / "synthesis-trend.json").exists()
    assert (run_dir / "llm-request-trend.json").exists()
    assert (run_dir / "llm-response-trend.json").exists()
    assert fake_key not in (run_dir / "llm-request-trend.json").read_text(encoding="utf-8")
    assert read_json(run_dir / "llm-request-trend.json")["headers"]["Authorization"] == "[redacted]"
    metadata = read_json(run_dir / "metadata.json")
    assert any(
        item.get("kind") == "synthesis"
        and item.get("report_type") == "trend"
        and item.get("status") == "success"
        for item in metadata["derived_artifacts"]
    )
