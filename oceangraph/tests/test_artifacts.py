from oceangraph.artifacts import build_workflow_report, save_run_artifacts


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
        evidence={"items": []},
        duration_seconds=0.1,
        status="success",
        http_status=200,
    )

    assert (run_dir / "request.json").exists()
    assert (run_dir / "response.json").exists()
    assert (run_dir / "evidence.json").exists()
    assert (run_dir / "summary.md").exists()
    assert (run_dir / "metadata.json").exists()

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
