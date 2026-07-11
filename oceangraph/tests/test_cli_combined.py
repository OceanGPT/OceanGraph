from types import SimpleNamespace

import requests

from oceangraph import cli
from oceangraph.artifacts import read_json


def _run_combined(tmp_path, monkeypatch, fake_client):
    monkeypatch.setattr(cli, "OceanGraphClient", lambda config: fake_client)
    code = cli.main(
        [
            "--api-key",
            "og_test_not_secret",
            "--runs-dir",
            str(tmp_path),
            "search-evidence",
            "--query",
            "marine heatwaves",
            "--top-k",
            "1",
        ]
    )
    run_dir = next(tmp_path.iterdir())
    return code, run_dir


def test_combined_search_preserves_paper_evidence_when_news_http_fails(
    tmp_path,
    monkeypatch,
):
    class FakeClient:
        def search_papers(self, query, top_k, extra_body=None):
            return SimpleNamespace(
                status_code=200,
                data={"results": [{"title": "Paper evidence", "score": 0.4}]},
            )

        def search_events(self, query, top_k, extra_body=None):
            return SimpleNamespace(status_code=503, data={"error": "news unavailable"})

    code, run_dir = _run_combined(tmp_path, monkeypatch, FakeClient())
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")

    assert code == 1
    assert metadata["status"] == "partial"
    assert metadata["http_status"] == {"news_wiki": 503, "paper_wiki": 200}
    assert metadata["errors_by_source"] == {"news_wiki": "HTTP 503"}
    assert [item["title"] for item in evidence["items"]] == ["Paper evidence"]


def test_combined_search_continues_to_news_after_paper_network_error(
    tmp_path,
    monkeypatch,
):
    class FakeClient:
        def search_papers(self, query, top_k, extra_body=None):
            raise requests.Timeout("paper timeout")

        def search_events(self, query, top_k, extra_body=None):
            return SimpleNamespace(
                status_code=200,
                data={
                    "news": [
                        {
                            "id": "news_1",
                            "title": "News evidence",
                            "url": "https://example.test/news",
                            "date": "2026-07-09",
                            "score": 0.9,
                        }
                    ]
                },
            )

    code, run_dir = _run_combined(tmp_path, monkeypatch, FakeClient())
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")
    response = read_json(run_dir / "response.json")

    assert code == 1
    assert metadata["status"] == "partial"
    assert metadata["http_status"] == {"news_wiki": 200, "paper_wiki": None}
    assert metadata["errors_by_source"] == {"paper_wiki": "paper timeout"}
    assert [item["title"] for item in evidence["items"]] == ["News evidence"]
    assert response["paper_wiki"] == {"error": "paper timeout"}


def test_combined_search_records_error_when_both_sources_fail(
    tmp_path,
    monkeypatch,
):
    class FakeClient:
        def search_papers(self, query, top_k, extra_body=None):
            return SimpleNamespace(status_code=500, data={"error": "paper unavailable"})

        def search_events(self, query, top_k, extra_body=None):
            raise requests.ConnectionError("news connection failed")

    code, run_dir = _run_combined(tmp_path, monkeypatch, FakeClient())
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")

    assert code == 1
    assert metadata["status"] == "error"
    assert metadata["http_status"] == {"news_wiki": None, "paper_wiki": 500}
    assert metadata["errors_by_source"] == {
        "news_wiki": "news connection failed",
        "paper_wiki": "HTTP 500",
    }
    assert evidence["items"] == []
