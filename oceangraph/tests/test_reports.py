from oceangraph.reports import render_summary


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

