from oceangraph.reports import render_summary, render_workflow_report


def test_report_contains_query_and_evidence_title():
    metadata = {
        "command": "search-events",
        "query": "marine heatwaves",
        "source": "news_wiki",
        "status": "success",
        "endpoint": "/v1/search/news",
        "created_at": "2026-07-04T00:00:00Z",
        "duration_seconds": 1.2,
        "artifact_files": ["request.json", "response.json"],
    }
    request = {"method": "POST", "endpoint": "/v1/search/news"}
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "news_wiki",
                "type": "news_event",
                "title": "Coral bleaching event",
                "summary": "A heatwave affected coral reefs.",
                "score": 0.5,
                "url": "",
                "graph_path": [],
                "raw": {},
            }
        ]
    }

    summary = render_summary(metadata=metadata, request=request, evidence=evidence)

    assert "marine heatwaves" in summary
    assert "Coral bleaching event" in summary


def test_workflow_report_contains_table_and_caveats():
    metadata = {
        "run_id": "run-1",
        "command": "search-evidence",
        "query": "marine heatwaves",
        "source": "combined",
        "status": "success",
    }
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "paper_wiki",
                "type": "paper_section",
                "title": "Marine heatwave mechanisms",
                "summary": "Heat stress can affect coral reefs.",
                "score": 0.8,
                "url": "",
                "graph_path": [],
                "raw": {},
            }
        ]
    }

    report = render_workflow_report(
        report_type="literature",
        metadata=metadata,
        evidence=evidence,
    )

    assert "OceanGraph Literature Evidence Report" in report
    assert "Marine heatwave mechanisms" in report
    assert "does not call the OceanGraph API again" in report
