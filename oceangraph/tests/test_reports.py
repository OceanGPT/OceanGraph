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
    assert "Research Question" in report
    assert "Evidence-Based Takeaways" in report
    assert "Marine heatwave mechanisms" in report
    assert "does not call an LLM" in report


def test_event_empty_report_contains_guidance():
    metadata = {
        "run_id": "run-empty-event",
        "command": "report event",
        "query": "recent coral bleaching",
        "source": "news_wiki",
        "status": "success",
    }

    report = render_workflow_report(
        report_type="event",
        metadata=metadata,
        evidence={"items": []},
    )

    assert "Event Snapshot" in report
    assert "Empty Result Guidance" in report
    assert "Try removing or broadening `--time-range`" in report


def test_concept_report_separates_scientific_and_public_evidence():
    metadata = {
        "run_id": "run-concept",
        "command": "report concept",
        "query": "ocean acidification",
        "source": "combined",
        "status": "success",
    }
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "paper_wiki",
                "type": "paper_section",
                "title": "Carbonate chemistry and calcification",
                "summary": "Ocean acidification changes carbonate chemistry and calcification.",
                "score": 0.8,
                "url": "",
                "graph_path": [],
                "raw": {},
            },
            {
                "rank": 2,
                "source": "news_wiki",
                "type": "news_event",
                "title": "Public signal about reef impacts",
                "summary": "A public report describes reef impacts.",
                "score": 0.7,
                "url": "https://example.test",
                "graph_path": [],
                "raw": {},
            },
        ]
    }

    report = render_workflow_report(report_type="concept", metadata=metadata, evidence=evidence)

    assert "Working Definition" in report
    assert "Scientific Evidence" in report
    assert "Recent Events / Public Signals" in report
    assert "Evidence To Cite" in report


def test_paper_news_report_contains_alignment_sections():
    metadata = {
        "run_id": "run-paper-news",
        "command": "report paper-news",
        "query": "marine heatwave coral bleaching",
        "source": "combined",
        "status": "success",
    }
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "paper_wiki",
                "type": "paper_section",
                "title": "Thermal stress mechanisms in coral bleaching",
                "summary": "Marine heatwave thermal stress can trigger bleaching.",
                "score": 0.9,
                "url": "",
                "graph_path": [],
                "raw": {},
            },
            {
                "rank": 2,
                "source": "news_wiki",
                "type": "news_event",
                "title": "Marine heatwave bleaching event",
                "summary": "A marine heatwave caused thermal stress and bleaching.",
                "score": 0.7,
                "url": "",
                "graph_path": [],
                "raw": {},
            },
        ]
    }

    report = render_workflow_report(report_type="paper-news", metadata=metadata, evidence=evidence)

    assert "Paper Mechanisms" in report
    assert "News Events" in report
    assert "Possible Alignments" in report
    assert "Shared terms" in report


def test_trend_report_extracts_year_like_timeline_signals():
    metadata = {
        "run_id": "run-trend",
        "command": "report trend",
        "query": "coral bleaching trends",
        "source": "combined",
        "status": "success",
    }
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "paper_wiki",
                "type": "paper_section",
                "title": "Bleaching trends from 1985 to 2012",
                "summary": "Long-run warming evidence covers 1985 and 2012.",
                "score": 0.9,
                "url": "",
                "graph_path": [],
                "raw": {},
            },
            {
                "rank": 2,
                "source": "news_wiki",
                "type": "news_event",
                "title": "Fourth global bleaching event in 2024",
                "summary": "Recent reports mention 2023 and 2024 bleaching.",
                "score": 0.7,
                "url": "",
                "graph_path": [],
                "raw": {},
            },
        ]
    }

    report = render_workflow_report(report_type="trend", metadata=metadata, evidence=evidence)

    assert "Timeline Signals" in report
    assert "**1985**" in report
    assert "**2024**" in report
    assert "Interpretation Cautions" in report
