import json
from pathlib import Path

import pytest
import requests

from oceangraph import cli
from oceangraph.artifacts import read_json
from oceangraph.client import OceanGraphClient, OceanGraphClientError
from oceangraph.config import load_config
from oceangraph.evidence import NEWS_SOURCE, PAPER_SOURCE
from oceangraph.sources import (
    PAPER_SEARCH,
    EvidenceSourceRegistry,
    FixtureEvidenceSource,
    build_packaged_fixture_source,
)


FIXTURE_DIR = Path(__file__).parent / "fixtures" / "regression"


def _deny_http(*args, **kwargs):
    raise AssertionError("offline workflow attempted an HTTP request")


def _clear_runtime_env(monkeypatch):
    for name in (
        "OCEANGRAPH_SOURCE",
        "OCEANGRAPH_NETWORK_POLICY",
        "OCEANGRAPH_API_KEY",
        "OCEANGRAPH_LLM_BASE_URL",
        "OCEANGRAPH_LLM_API_KEY",
        "OCEANGRAPH_LLM_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


def test_packaged_fixture_source_is_local_and_covers_both_search_kinds():
    source = build_packaged_fixture_source()

    capabilities = source.capabilities()

    assert source.name == "local-fixture"
    assert capabilities.local is True
    assert capabilities.requires_api_key is False
    assert capabilities.search_kinds == ("papers", "events")
    result = source.search(
        cli.SearchRequest(query="coral", kind=PAPER_SEARCH, top_k=1)
    )
    assert result.provenance["citable"] is False
    assert result.provenance["purpose"] == "software-demonstration"


def test_offline_config_lists_only_local_sources_and_capabilities(
    monkeypatch, capsys
):
    _clear_runtime_env(monkeypatch)
    monkeypatch.setattr(requests.sessions.Session, "request", _deny_http)

    code = cli.main(["--offline", "config"])

    output = capsys.readouterr().out
    assert code == 0
    assert "OCEANGRAPH_NETWORK_POLICY: offline" in output
    assert "OCEANGRAPH_AVAILABLE_SOURCES: local-fixture" in output
    assert "search=papers,events; fetch=no; local=yes" in output
    assert "hosted" not in output.split("OCEANGRAPH_AVAILABLE_SOURCES:", 1)[1]


def test_offline_combined_search_succeeds_without_key_or_http(
    tmp_path, monkeypatch
):
    _clear_runtime_env(monkeypatch)
    monkeypatch.setattr(requests.sessions.Session, "request", _deny_http)

    code = cli.main(
        [
            "--offline",
            "--runs-dir",
            str(tmp_path),
            "search-evidence",
            "--query",
            "marine heat stress",
            "--top-k",
            "1",
        ]
    )

    assert code == 0
    run_dir = next(tmp_path.iterdir())
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")
    assert metadata["network_policy"] == "offline"
    assert metadata["base_url"] == "local://local-fixture"
    assert metadata["status"] == "success"
    assert metadata["source_provenance"][PAPER_SOURCE]["provider"] == "local-fixture"
    assert metadata["source_provenance"][NEWS_SOURCE]["snapshot"] == "packaged-demo-v1"
    assert {item["source"] for item in evidence["items"]} == {
        PAPER_SOURCE,
        NEWS_SOURCE,
    }
    assert all(item["provenance"]["provider"] == "local-fixture" for item in evidence["items"])


def test_offline_report_disables_configured_llm_and_generates_report(
    tmp_path, monkeypatch, capsys
):
    _clear_runtime_env(monkeypatch)
    monkeypatch.setenv("OCEANGRAPH_LLM_BASE_URL", "https://llm.invalid/v1")
    monkeypatch.setenv("OCEANGRAPH_LLM_API_KEY", "configured-but-disabled")
    monkeypatch.setenv("OCEANGRAPH_LLM_MODEL", "offline-test-model")
    monkeypatch.setattr(requests.sessions.Session, "request", _deny_http)

    code = cli.main(
        [
            "--offline",
            "--runs-dir",
            str(tmp_path),
            "report",
            "literature",
            "--query",
            "coral bleaching",
            "--top-k",
            "1",
        ]
    )

    assert code == 0
    run_dir = next(tmp_path.iterdir())
    assert (run_dir / "report-literature.md").exists()
    assert not (run_dir / "llm-request.json").exists()
    assert "LLM disabled by offline policy" in capsys.readouterr().out


def test_offline_explicit_hosted_source_is_rejected_without_http(
    tmp_path, monkeypatch, capsys
):
    _clear_runtime_env(monkeypatch)
    monkeypatch.setattr(requests.sessions.Session, "request", _deny_http)

    code = cli.main(
        [
            "--offline",
            "--source",
            "hosted",
            "--runs-dir",
            str(tmp_path),
            "search-papers",
            "--query",
            "coral",
        ]
    )

    assert code == 5
    assert "Available sources: local-fixture" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_offline_auth_is_blocked_before_http(monkeypatch, capsys):
    _clear_runtime_env(monkeypatch)
    monkeypatch.setattr(requests.sessions.Session, "request", _deny_http)

    code = cli.main(["--offline", "--api-key", "unused", "auth", "status"])

    assert code == 2
    assert "Network access is disabled" in capsys.readouterr().err


def test_client_offline_guard_precedes_session_request(monkeypatch):
    monkeypatch.setattr(requests.sessions.Session, "request", _deny_http)
    client = OceanGraphClient(load_config(env={}, offline=True))

    with pytest.raises(OceanGraphClientError, match="Network access is disabled"):
        client.health()


def test_missing_local_capability_records_structured_error_without_fallback(
    tmp_path, monkeypatch
):
    _clear_runtime_env(monkeypatch)
    paper_fixture = json.loads(
        (FIXTURE_DIR / "paper_success.json").read_text(encoding="utf-8")
    )
    registry = EvidenceSourceRegistry()
    registry.register(
        FixtureEvidenceSource(
            {PAPER_SEARCH: paper_fixture},
            name="local-fixture",
            snapshot="paper-only-v1",
        )
    )
    monkeypatch.setattr(cli, "_build_source_registry", lambda config: registry)
    monkeypatch.setattr(requests.sessions.Session, "request", _deny_http)

    code = cli.main(
        [
            "--offline",
            "--runs-dir",
            str(tmp_path),
            "search-evidence",
            "--query",
            "coral",
        ]
    )

    assert code == 1
    run_dir = next(tmp_path.iterdir())
    metadata = read_json(run_dir / "metadata.json")
    assert metadata["status"] == "partial"
    assert metadata["network_policy"] == "offline"
    assert metadata["source_errors"][NEWS_SOURCE]["code"] == "capability_unavailable"
    assert PAPER_SOURCE not in metadata["source_errors"]
