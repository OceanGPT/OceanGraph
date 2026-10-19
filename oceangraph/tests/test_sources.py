import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from oceangraph import cli
from oceangraph.artifacts import read_json
from oceangraph.evidence import NEWS_SOURCE, PAPER_SOURCE
from oceangraph.sources import (
    EVENT_SEARCH,
    PAPER_SEARCH,
    EvidenceSourceRegistry,
    FixtureEvidenceSource,
    HostedOceanGraphSource,
    SearchRequest,
)


FIXTURE_DIR = Path(__file__).parent / "fixtures" / "regression"


def _fixture(name):
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


class StubClient:
    def __init__(self, *, paper=None, news=None, status_code=200, error=None, request_id=None):
        self.paper = paper
        self.news = news
        self.status_code = status_code
        self.error = error
        self.request_id = request_id
        self.calls = []

    def search_papers(self, query, top_k, extra_body=None):
        self.calls.append((PAPER_SEARCH, query, top_k, extra_body))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(status_code=self.status_code, data=self.paper, request_id=self.request_id)

    def search_events(self, query, top_k, extra_body=None):
        self.calls.append((EVENT_SEARCH, query, top_k, extra_body))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(status_code=self.status_code, data=self.news, request_id=self.request_id)

    def health(self):
        if self.error is not None:
            raise self.error
        return SimpleNamespace(status_code=self.status_code, data={"status": "ok"}, request_id=self.request_id)


def test_hosted_source_normalizes_paper_response_and_records_provenance():
    raw = _fixture("paper_success.json")
    client = StubClient(paper=raw)
    source = HostedOceanGraphSource(client)

    result = source.search(
        SearchRequest(
            query="marine heatwaves",
            kind=PAPER_SEARCH,
            top_k=2,
            filters={"start_date": "2020-01-01"},
        )
    )

    assert result.ok
    assert result.provider == "hosted"
    assert result.logical_source == PAPER_SOURCE
    assert result.raw_response == raw
    assert client.calls == [
        (PAPER_SEARCH, "marine heatwaves", 2, {"start_date": "2020-01-01"})
    ]
    assert result.evidence["schema_version"] == "2.0"
    first = result.evidence["items"][0]
    assert first["provenance"]["provider"] == "hosted"
    assert first["provenance"]["source_version"] == "v1"
    assert first["provenance"]["raw_id"] == "https://openalex.org/W-FIXTURE-001#results"
    assert first["provenance"]["raw_locator"] == "evidence[0]"


def test_hosted_source_turns_http_failure_into_structured_error():
    source = HostedOceanGraphSource(
        StubClient(paper={"error": "busy"}, status_code=503, request_id="provider-503")
    )

    result = source.search(SearchRequest(query="coral", kind=PAPER_SEARCH))

    assert not result.ok
    assert result.http_status == 503
    assert result.error.code == "http_503"
    assert result.error.message == "HTTP 503"
    assert result.error.retryable is True
    assert result.provider_request_id == "provider-503"
    assert result.error.details == {
        "provider_request_id": "provider-503",
        "provider_request_id_status": "provided",
    }
    assert result.evidence == {"schema_version": "2.0", "items": []}


def test_hosted_source_classifies_timeout_without_raising():
    source = HostedOceanGraphSource(
        StubClient(error=requests.Timeout("fixture timeout"))
    )

    result = source.search(SearchRequest(query="coral", kind=EVENT_SEARCH))

    assert not result.ok
    assert result.http_status is None
    assert result.error.code == "timeout"
    assert result.error.retryable is True
    assert result.raw_response == {"error": "fixture timeout"}


def test_hosted_source_declares_fetch_by_id_unavailable():
    source = HostedOceanGraphSource(StubClient())

    result = source.fetch("paper-1")

    assert result.error.code == "capability_unavailable"
    assert source.capabilities().fetch_by_id is False
    assert source.capabilities().requires_api_key is True


def test_fixture_source_is_local_and_supports_search_and_fetch():
    source = FixtureEvidenceSource(
        {
            PAPER_SEARCH: _fixture("paper_success.json"),
            EVENT_SEARCH: _fixture("news_success.json"),
        },
        documents={"paper-1": {"title": "Fixture full document"}},
        snapshot="regression-2026-10-09",
    )

    paper = source.search(SearchRequest(query="coral", kind=PAPER_SEARCH, top_k=2))
    document = source.fetch("paper-1")

    assert paper.ok
    assert paper.http_status is None
    assert paper.provenance["snapshot"] == "regression-2026-10-09"
    assert paper.evidence["items"][0]["provenance"]["provider"] == "fixture"
    assert document.ok
    assert document.raw_response == {"title": "Fixture full document"}
    capabilities = source.capabilities()
    assert capabilities.local is True
    assert capabilities.requires_api_key is False
    assert capabilities.fetch_by_id is True
    assert capabilities.search_kinds == (PAPER_SEARCH, EVENT_SEARCH)


def test_fixture_source_honors_top_k():
    source = FixtureEvidenceSource(
        {PAPER_SEARCH: _fixture("paper_success.json")}
    )

    result = source.search(
        SearchRequest(query="coral", kind=PAPER_SEARCH, top_k=1)
    )

    assert result.ok
    assert len(result.evidence["items"]) == 1
    assert result.evidence["items"][0]["rank"] == 1


def test_fixture_source_returns_capability_error_for_missing_search_kind():
    source = FixtureEvidenceSource({PAPER_SEARCH: _fixture("paper_success.json")})

    result = source.search(SearchRequest(query="coral", kind=EVENT_SEARCH))

    assert not result.ok
    assert result.error.code == "capability_unavailable"
    assert source.capabilities().search_kinds == (PAPER_SEARCH,)


def test_source_registry_rejects_duplicates_and_lists_available_sources():
    registry = EvidenceSourceRegistry()
    source = FixtureEvidenceSource({PAPER_SEARCH: _fixture("paper_success.json")})
    registry.register(source)

    with pytest.raises(ValueError, match="already registered"):
        registry.register(source)
    with pytest.raises(ValueError, match="Available sources: fixture"):
        registry.get("missing")

    assert registry.names() == ("fixture",)
    assert registry.get("fixture") is source


def test_cli_consumes_fixture_source_without_api_key(tmp_path, monkeypatch):
    registry = EvidenceSourceRegistry()
    registry.register(
        FixtureEvidenceSource(
            {PAPER_SEARCH: _fixture("paper_success.json")},
            name="local-fixture",
            snapshot="cli-regression-snapshot",
        )
    )
    monkeypatch.setattr(cli, "_build_source_registry", lambda config: registry)

    code = cli.main(
        [
            "--source",
            "local-fixture",
            "--runs-dir",
            str(tmp_path),
            "search-papers",
            "--query",
            "marine heatwaves",
            "--top-k",
            "2",
        ]
    )

    assert code == 0
    run_dir = next(tmp_path.iterdir())
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")
    assert metadata["source_provenance"][PAPER_SOURCE]["provider"] == "local-fixture"
    assert metadata["source_provenance"][PAPER_SOURCE]["snapshot"] == "cli-regression-snapshot"
    assert evidence["items"][0]["provenance"]["provider"] == "local-fixture"
    assert evidence["items"][0]["provenance"]["raw_locator"] == "evidence[0]"


def test_cli_health_uses_selected_local_source_without_network(monkeypatch, capsys):
    registry = EvidenceSourceRegistry()
    registry.register(
        FixtureEvidenceSource(
            {PAPER_SEARCH: _fixture("paper_success.json")},
            name="local-fixture",
        )
    )
    monkeypatch.setattr(cli, "_build_source_registry", lambda config: registry)

    code = cli.main(["--source", "local-fixture", "health"])

    assert code == 0
    output = capsys.readouterr().out
    assert "Evidence source: local-fixture" in output
    assert "Source health: ok" in output


def test_hosted_health_connection_error_keeps_existing_exit_code(monkeypatch, capsys):
    registry = EvidenceSourceRegistry()
    registry.register(
        HostedOceanGraphSource(
            StubClient(error=requests.ConnectionError("fixture connection failed"))
        )
    )
    monkeypatch.setattr(cli, "_build_source_registry", lambda config: registry)

    code = cli.main(["health"])

    assert code == 3
    assert "HTTP error: fixture connection failed" in capsys.readouterr().err


def test_cli_rejects_unknown_source_before_search(tmp_path, capsys):
    code = cli.main(
        [
            "--source",
            "missing",
            "--runs-dir",
            str(tmp_path),
            "search-papers",
            "--query",
            "coral",
        ]
    )

    assert code == 5
    assert "Unknown evidence source: missing" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
