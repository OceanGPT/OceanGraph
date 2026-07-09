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


def test_event_report_surfaces_structured_news_metadata():
    metadata = {
        "run_id": "run-event",
        "command": "report event",
        "query": "marine heatwave",
        "source": "news_wiki",
        "status": "success",
    }
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "news_wiki",
                "type": "news_event",
                "title": "Marine heatwave bleaching",
                "summary": "A marine heatwave affected reefs.",
                "score": 0.7,
                "url": "",
                "news": {
                    "publisher": "Example News",
                    "event_id": "evt-123",
                    "event_date": {
                        "value": "2026-05-31",
                        "provenance": "raw.event_date",
                    },
                    "published_at": {
                        "value": "2026-06-01",
                        "provenance": "raw.published_at",
                    },
                },
                "graph_path": [],
                "raw": {},
            }
        ]
    }

    report = render_workflow_report(report_type="event", metadata=metadata, evidence=evidence)

    assert "Event date: 2026-05-31" in report
    assert "News published at: 2026-06-01" in report
    assert "News/source publisher: Example News" in report
    assert "Event/article id: `evt-123`" in report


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

    response = {
        "wiki_context": (
            "Ocean acidification is the ongoing decrease in seawater pH caused by uptake of carbon dioxide.\n"
            "Semantic relations:\n"
            "- Ocean acidification --affects--> Calcification: Lower pH changes carbonate availability."
        )
    }

    report = render_workflow_report(report_type="concept", metadata=metadata, evidence=evidence, response=response)

    assert "Working Definition" in report
    assert "Wiki-context definition" in report
    assert "ongoing decrease in seawater pH" in report
    assert "Related Knowledge-Graph Entities" in report
    assert "`Ocean acidification` --`affects`--> `Calcification`" in report
    assert "Evidence-Linked Terms" in report
    assert "Core Mechanisms" not in report
    assert "Scientific Evidence" in report
    assert "Recent Events / Public Signals" in report
    assert "Evidence To Cite" in report


def test_paper_news_report_uses_structured_keywords_for_alignment():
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
                "keywords": ["thermal anomaly", "reef risk"],
                "graph_path": [],
                "raw": {},
            },
            {
                "rank": 2,
                "source": "news_wiki",
                "type": "news_event",
                "title": "Marine heatwave bleaching event",
                "summary": "A public event report describes reef conditions.",
                "score": 0.7,
                "url": "",
                "keywords": ["thermal anomaly", "reef risk"],
                "graph_path": [],
                "raw": {},
            },
        ]
    }

    report = render_workflow_report(report_type="paper-news", metadata=metadata, evidence=evidence)

    assert "Paper Evidence" in report
    assert "News / Event Evidence" in report
    assert "Possible Shared-Term Alignments" in report
    assert "Shared terms" in report
    assert "`thermal anomaly`" in report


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
                "paper": {
                    "study_period": {
                        "start_year": 1985,
                        "end_year": 2012,
                        "provenance": "text_inferred",
                    }
                },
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
    assert "How to Read Time Sources" in report
    assert "`text_inferred`" in report
    assert "`raw.paper.year`" in report
    assert "not event time" in report
    assert "**1985-2012**" in report
    assert "**2024**" in report
    assert "Interpretation Cautions" in report


def test_trend_report_prefers_structured_year_and_date_fields():
    metadata = {
        "run_id": "run-trend-structured",
        "command": "report trend",
        "query": "reef trend",
        "source": "combined",
        "status": "success",
    }
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "paper_wiki",
                "type": "paper_section",
                "title": "Long-run reef evidence",
                "summary": "The title and summary intentionally omit years.",
                "score": 0.9,
                "url": "",
                "paper": {
                    "publication": {
                        "year": 1998,
                        "provenance": "raw.paper.year",
                    },
                    "study_period": {
                        "start_year": 1985,
                        "end_year": 1997,
                        "provenance": "raw.study fields",
                    },
                },
                "graph_path": [],
                "raw": {},
            },
            {
                "rank": 2,
                "source": "news_wiki",
                "type": "news_event",
                "title": "Recent reef signal",
                "summary": "The title and summary intentionally omit dates.",
                "score": 0.7,
                "url": "",
                "news": {
                    "event_date": {
                        "value": "2026-05-18",
                        "provenance": "raw.event_date",
                    },
                    "published_at": {
                        "value": "2026-05-20",
                        "provenance": "raw.published_at",
                    },
                },
                "graph_path": [],
                "raw": {},
            },
        ]
    }

    report = render_workflow_report(report_type="trend", metadata=metadata, evidence=evidence)

    assert "### Study Periods" in report
    assert "**1985-1997**: Long-run reef evidence (raw.study fields)" in report
    assert "### Paper Publication Timeline" in report
    assert "**1998**: Long-run reef evidence (raw.paper.year)" in report
    assert "### Event Dates" in report
    assert "**2026-05-18**: Recent reef signal (raw.event_date)" in report
    assert "### News Publication Timeline" in report
    assert "**2026-05-20**: Recent reef signal (raw.published_at)" in report
    assert "   - metadata:" in report
    assert "     - source: `paper_wiki`" in report
    assert "     - type: `paper_section`" in report
    assert "     - score: `0.9`" in report
    assert "     - publication_year: `1998` (raw.paper.year)" in report
    assert "     - study_period: `1985-1997` (raw.study fields)" in report
    assert "raw_id:" not in report
