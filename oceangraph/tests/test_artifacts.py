from oceangraph.artifacts import save_run_artifacts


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

