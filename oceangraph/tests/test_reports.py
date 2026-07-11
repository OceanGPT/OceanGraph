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


def test_summary_makes_paper_section_granularity_explicit():
    metadata = {
        "command": "search-papers",
        "query": "ocean acidification and coral calcification",
        "source": "paper_wiki",
        "status": "success",
        "endpoint": "/v1/search",
        "created_at": "2026-07-09T00:00:00Z",
        "duration_seconds": 1.0,
        "artifact_files": ["request.json", "response.json", "evidence.json"],
    }
    request = {"method": "POST", "endpoint": "/v1/search"}
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "paper_wiki",
                "type": "paper_section",
                "title": "Paper title - Calcification over pCO2",
                "summary": "This section describes reduced calcification.",
                "score": 0.5,
                "url": "https://openalex.org/W1",
                "paper": {
                    "paper_id": "https://openalex.org/W1",
                    "section_id": "https://openalex.org/W1#0011",
                },
                "raw": {
                    "paper": {"title": "Paper title"},
                    "section": {"title": "Calcification over pCO2"},
                },
            }
        ]
    }

    summary = render_summary(metadata=metadata, request=request, evidence=evidence)

    assert "**[PAPER] Paper: Paper title**" in summary
    assert "matched section: **Calcification over pCO2**" in summary
    assert "evidence granularity: `paper_section`" in summary
    assert "paper_id: `https://openalex.org/W1`" in summary
    assert "section_id: `https://openalex.org/W1#0011`" in summary
    assert "section evidence: This section describes reduced calcification." in summary


def test_summary_marks_news_source_prominently():
    metadata = {
        "command": "search-events",
        "query": "coral bleaching",
        "source": "news_wiki",
        "status": "success",
        "endpoint": "/v1/search/news",
        "created_at": "2026-07-09T00:00:00Z",
        "duration_seconds": 1.0,
        "artifact_files": [],
    }
    request = {"method": "POST", "endpoint": "/v1/search/news"}
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "news_wiki",
                "type": "news_article",
                "title": "Coral bleaching update",
                "summary": "A news article describes reef impacts.",
                "score": 0.8,
                "url": "https://example.test/news",
                "raw": {},
            }
        ]
    }

    summary = render_summary(metadata=metadata, request=request, evidence=evidence)

    assert "**[NEWS] Coral bleaching update**" in summary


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

    assert "# Literature Report: marine heatwaves?" in report
    assert "## Run Context" not in report
    assert "Executive Summary" in report
    assert "Research Question" in report
    assert "Evidence Coverage" in report
    assert "Core Findings" in report
    assert "Key Papers and Evidence Sections" in report
    assert "Mechanisms, Variables, and Measurements" in report
    assert "Agreements, Differences, and Tensions" in report
    assert "Suggested Reading Order" not in report
    assert "Source Links / Citation Candidates" not in report
    assert "Evidence Index" in report
    assert "Marine heatwave mechanisms" in report
    assert "Synthesis artifact: not generated" in report


def test_literature_report_uses_cleaner_paper_cards_and_follow_up_searches():
    metadata = {
        "run_id": "run-lit-clean",
        "command": "report literature",
        "query": "How does acidification affect calcification?",
        "source": "paper_wiki",
        "status": "success",
    }
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "paper_wiki",
                "type": "paper_section",
                "title": "Paper title - Section title",
                "summary": (
                    "Paper title Section title This section describes calcification under high pCO2. "
                    "ocean acidification, calcification"
                ),
                "score": 0.359173,
                "url": "https://example.test/paper",
                "keywords": ["ocean acidification", "calcification"],
                "paper": {"publication": {"year": 2020, "provenance": "raw.paper.year"}},
                "raw": {
                    "paper": {"title": "Paper title"},
                    "section": {"title": "Section title"},
                },
            }
        ]
    }
    synthesis = {
        "next_steps": [
            "Search for empirical measurements of calcifying fluid chemistry.",
            "Increase `--top-k` for broader coverage.",
        ]
    }

    report = render_workflow_report(
        report_type="literature",
        metadata=metadata,
        evidence=evidence,
        synthesis=synthesis,
    )

    assert "Main evidence-linked terms" in report
    assert "Main recurring terms" not in report
    assert "Matched section" not in report
    assert "- Section title: Section title" in report
    assert "- Evidence summary: This section describes calcification under high pCO2" in report
    assert "Paper title Section title This section" not in report
    assert "- Keywords: `ocean acidification`, `calcification`" in report
    assert "- Evidence ID: `E1`" not in report
    assert "- Evidence type: `paper_section`" not in report
    assert "### Suggested Follow-up Searches" in report
    assert "### Suggested Next Steps" not in report
    assert "| E1 | Paper title | Section title | 2020 | 0.36 | https://example.test/paper |" in report
    assert "score=0.359173" not in report
    assert "Source links are not formatted citations; verify bibliographic metadata before citing." in report


def test_literature_report_does_not_double_question_mark():
    metadata = {
        "run_id": "run-lit-question",
        "command": "report literature",
        "query": "How does acidification affect calcification?",
        "source": "paper_wiki",
        "status": "success",
    }

    report = render_workflow_report(
        report_type="literature",
        metadata=metadata,
        evidence={"items": []},
    )

    assert "calcification??" not in report
    assert "How does acidification affect calcification?" in report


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

    assert "# Event Report: recent coral bleaching" in report
    assert "Executive Summary" in report
    assert "Event Coverage" in report
    assert "Event Clusters" in report
    assert "Empty Result Guidance" in report
    assert "Try removing or broadening `--time-range`" in report


def test_event_report_surfaces_structured_news_metadata_and_event_clusters():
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
                "type": "news_article",
                "title": "Marine heatwave bleaching",
                "summary": "A marine heatwave affected reefs and caused bleaching risk in 2026.",
                "score": 0.7,
                "url": "https://example.test/a",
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
                "graph_path": [],
                "raw": {},
                "keywords": ["marine heatwave", "coral bleaching"],
            },
            {
                "rank": 2,
                "source": "news_wiki",
                "type": "news_article",
                "title": "Bleaching response update",
                "summary": "Officials describe reef monitoring after the bleaching event.",
                "score": 0.6,
                "url": "https://example.test/b",
                "news": {
                    "publisher": "Second Source",
                    "event_id": "evt-123",
                    "published_at": {
                        "value": "2026-06-02",
                        "provenance": "raw.published_at",
                    },
                },
                "graph_path": [],
                "raw": {},
                "keywords": ["coral bleaching", "reef monitoring"],
            },
        ]
    }

    report = render_workflow_report(report_type="event", metadata=metadata, evidence=evidence)

    assert "# Event Report: marine heatwave" in report
    assert "## Event Coverage" in report
    assert "Event clusters with `event_id`: 1" in report
    assert "Publishers: Example News, Second Source" in report
    assert "Related concepts" not in report
    assert "Source mix" not in report
    assert "Evidence type mix" not in report
    assert "## Event Clusters" in report
    assert "### Event Cluster `evt-123`" in report
    assert "Articles: `E1`, `E2`" in report
    assert "Article publication window: 2026-06-01 to 2026-06-02" in report
    assert "Cluster summary" not in report
    assert "## Timeline and Time Semantics" in report
    assert "- Event date: 2026-05-31 (`E1`)" in report
    assert "  - `E1`: 2026-06-01 (raw.published_at)" in report
    assert "### E1. Marine heatwave bleaching" in report
    assert "Publisher: Example News" in report
    assert "Event cluster: `evt-123`" in report
    assert "Published at: 2026-06-01 (raw.published_at)" in report
    assert "Article evidence: A marine heatwave affected reefs" in report
    assert "Relevance score" not in report
    assert "Article ID:" not in report
    assert "Source IDs: article=`article-1`" in report
    assert "Locations, Entities, and Related Concepts" not in report
    assert "## Suggested Follow-up Searches" in report
    assert "## Follow-up Questions" not in report
    assert "## Evidence Index" in report
    assert "| Evidence ID | Article | Publisher | Published At | Score | Source Link |" in report
    assert "| E1 | Marine heatwave bleaching | Example News | 2026-06-01 | 0.70 | https://example.test/a |" in report
    assert "Event ID |" not in report
    assert "`news_published_at` is article publication time and is not treated as `event_date`" in report


def test_event_report_does_not_truncate_article_summaries():
    metadata = {
        "run_id": "run-event-long-summary",
        "command": "report event",
        "query": "coral bleaching",
        "source": "news_wiki",
        "status": "success",
    }
    long_summary = "Full event article sentence about coral bleaching impacts. " * 80
    evidence = {
        "items": [
            {
                "rank": 1,
                "source": "news_wiki",
                "type": "news_article",
                "title": "Long event article",
                "summary": long_summary,
                "score": 0.7,
                "url": "https://example.test/news",
                "news": {
                    "publisher": "Example News",
                    "event_id": "evt-long",
                    "published_at": {"value": "2026-06-01", "provenance": "raw.published_at"},
                },
                "keywords": ["coral bleaching"],
                "raw": {},
            }
        ]
    }

    report = render_workflow_report(report_type="event", metadata=metadata, evidence=evidence)

    assert long_summary.strip() in report
    assert "..." not in report.split("Article evidence:", 1)[1].split("\n", 1)[0]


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
                "keywords": ["carbonate chemistry", "calcification", "seawater pH"],
                "paper": {
                    "paper_id": "paper-1",
                    "section_id": "section-1",
                    "publication": {"year": 2024, "provenance": "raw.paper.year"},
                },
                "graph_path": [],
                "raw": {
                    "paper": {"title": "Carbonate chemistry and calcification"},
                    "section": {"title": "Concept section"},
                },
            },
            {
                "rank": 2,
                "source": "news_wiki",
                "type": "news_article",
                "title": "Public signal about reef impacts",
                "summary": "A public report describes reef impacts.",
                "score": 0.7,
                "url": "https://example.test",
                "keywords": ["reef impacts", "planetary boundary"],
                "news": {
                    "publisher": "Example News",
                    "article_id": "article-1",
                    "published_at": {"value": "2026-06-01", "provenance": "raw.date"},
                },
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

    assert "# Concept Brief: ocean acidification" in report
    assert "Concept Snapshot" in report
    assert "Concept query: `ocean acidification`" in report
    assert "Evidence coverage: 1 paper-section item(s), 1 news/wiki article item(s), 2 total normalized item(s)." in report
    assert "Working Definition" in report
    assert "ongoing decrease in seawater pH" in report
    assert "Origin: returned evidence from saved `wiki_context`" in report
    assert "Related Entities and Knowledge-Graph Relations" in report
    assert "Explicit Knowledge-Graph Relations" in report
    assert "| Ocean acidification | affects | Calcification |" in report
    assert "Evidence-Linked Concept Map" not in report
    assert "Mechanisms / Processes" not in report
    assert "Related Knowledge-Graph Entities" not in report
    assert "Evidence-Linked Terms" not in report
    assert "Core Mechanisms" not in report
    assert "Scientific Evidence" in report
    assert "### P1. Carbonate chemistry and calcification" in report
    assert "Section title: Concept section" in report
    assert "Evidence summary: Ocean acidification changes carbonate chemistry and calcification." in report
    assert "Source IDs: paper=`paper-1`; section=`section-1`" not in report
    assert "Recent Events and Public Signals" in report
    assert "### N1. Public signal about reef impacts" in report
    assert "Publisher: Example News" in report
    assert "Published at: 2026-06-01 (raw.date)" in report
    assert "Event cluster:" not in report
    assert "Source IDs: article=" not in report
    assert "Follow-up Search Paths" in report
    assert "Source Index" in report
    assert "These are not formatted citations" in report
    assert "| P1 | paper section | paper_wiki | 2024 | Carbonate chemistry and calcification | 0.80 |  |" in report
    assert "| N1 | news article | news_wiki | 2026-06-01 | Public signal about reef impacts | 0.70 | https://example.test |" in report
    assert "Evidence To Cite" not in report
    assert "Evidence Table" not in report
    assert "Provenance and Caveats" in report
    assert "Synthesis artifact: not generated; report uses deterministic concept evidence organization." in report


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

    assert "Trend Snapshot" in report
    assert "Time Semantics and Timeline" in report
    assert "Long-Term Research Signals" in report
    assert "Recent Event Signals" in report
    assert "Direction-of-Change Assessment" in report
    assert "Evidence Gaps and Suggested Searches" in report
    assert "Evidence Index" in report
    assert "Provenance and Caveats" in report
    assert "`text_inferred`" in report
    assert "`raw.paper.year`" in report
    assert "not event time" in report
    assert "**1985-2012**" in report
    assert "**2024**" in report
    assert "not a statistical trend model" in report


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
    assert "### P1. Long-run reef evidence" in report
    assert "Study period: 1985-1997 (raw.study fields)" in report
    assert "Publication year: 1998 (raw.paper.year)" in report
    assert "| P1 | paper section | study_period=1985-1997 (raw.study fields); publication_year=1998 | Long-run reef evidence | 0.90 |  |" in report
    assert "raw_id:" not in report
