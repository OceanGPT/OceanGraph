from oceangraph.evidence import NEWS_SOURCE, PAPER_SOURCE, merge_evidence, normalize_evidence


def test_normalize_evidence_from_results_list():
    response = {
        "results": [
            {
                "paper_title": "Upper-ocean stratification",
                "abstract": "Salinity changes density structure.",
                "score": "0.91",
                "url": "https://example.test/paper",
            }
        ]
    }

    evidence = normalize_evidence(response, PAPER_SOURCE)

    assert evidence["schema_version"] == "2.0"
    assert evidence["items"][0]["rank"] == 1
    assert evidence["items"][0]["source"] == PAPER_SOURCE
    assert evidence["items"][0]["title"] == "Upper-ocean stratification"
    assert evidence["items"][0]["score"] == 0.91
    assert evidence["items"][0]["raw"] == response["results"][0]


def test_normalize_evidence_keeps_raw_when_shape_is_unknown():
    response = {"unexpected": {"nested": True}}

    evidence = normalize_evidence(response, NEWS_SOURCE)

    assert evidence["items"][0]["source"] == NEWS_SOURCE
    assert evidence["items"][0]["title"] == "Evidence item 1"
    assert evidence["items"][0]["raw"] == response


def test_normalize_evidence_handles_plain_list_items():
    evidence = normalize_evidence(["plain evidence text"], PAPER_SOURCE)

    assert evidence["items"][0]["summary"] == "plain evidence text"
    assert evidence["items"][0]["raw"] == "plain evidence text"


def test_normalize_evidence_extracts_nested_paper_section_fields():
    response = {
        "evidence": [
            {
                "paper": {
                    "id": "https://openalex.org/W1",
                    "title": "Ocean Acidification and Coral Reefs",
                    "year": 2024,
                    "venue": "Ocean Science",
                },
                "section": {
                    "id": "https://openalex.org/W1#0001",
                    "title": "Impacts on Calcification",
                    "summary": "Lower carbonate availability weakens calcification.",
                    "keywords": ["carbonate chemistry", "calcification"],
                },
                "score": 0.42,
                "type": "paper_section",
            }
        ]
    }

    evidence = normalize_evidence(response, PAPER_SOURCE)
    item = evidence["items"][0]

    assert item["title"] == "Ocean Acidification and Coral Reefs - Impacts on Calcification"
    assert item["summary"] == "Lower carbonate availability weakens calcification."
    assert item["url"] == "https://openalex.org/W1"
    assert item["paper"]["publication"] == {
        "year": 2024,
        "provenance": "raw.paper.year",
    }
    assert "study_period" not in item["paper"]
    assert item["paper"]["publisher"] == "Ocean Science"
    assert item["keywords"] == ["carbonate chemistry", "calcification"]
    assert item["paper"]["paper_id"] == "https://openalex.org/W1"
    assert item["paper"]["section_id"] == "https://openalex.org/W1#0001"
    assert "news" not in item


def test_normalize_evidence_extracts_news_metadata_fields():
    response = {
        "news": [
            {
                "event_id": "evt-123",
                "event_title": "Marine heatwave bleaching",
                "description": "A marine heatwave affected reefs.",
                "published_at": "2026-06-01",
                "news_source": "Example News",
                "keywords": "marine heatwave, bleaching",
            }
        ]
    }

    evidence = normalize_evidence(response, NEWS_SOURCE)
    item = evidence["items"][0]

    assert item["news"]["event_id"] == "evt-123"
    assert "article_id" not in item["news"]
    assert "event_date" not in item["news"]
    assert item["news"]["published_at"] == {
        "value": "2026-06-01",
        "provenance": "raw.published_at",
    }
    assert item["news"]["publisher"] == "Example News"
    assert item["keywords"] == ["marine heatwave", "bleaching"]
    assert "paper" not in item
    assert item["url"] == ""
    assert item["graph_path"] == []
    assert item["type"] == "news_event"


def test_normalize_evidence_distinguishes_news_article_from_its_event():
    response = {
        "news": [
            {
                "id": "news_f5dc095f41a6b23a",
                "event_id": "event_c58b4e3b8ceecc47",
                "event_name": "Global coral bleaching event",
                "title": "Ocean heat is driving mass coral bleaching",
                "summary": "More than half of reef areas experienced bleaching heat stress.",
                "date": "2024-04-15T17:45:00",
                "news_source": "cnn.com",
                "url": "https://example.test/news/coral-bleaching",
            }
        ]
    }

    item = normalize_evidence(response, NEWS_SOURCE)["items"][0]

    assert item["type"] == "news_article"
    assert item["news"]["article_id"] == "news_f5dc095f41a6b23a"
    assert item["news"]["event_id"] == "event_c58b4e3b8ceecc47"


def test_normalize_evidence_keeps_event_only_item_as_news_event():
    response = {
        "events": [
            {
                "id": "event_c58b4e3b8ceecc47",
                "event_name": "Global coral bleaching event",
                "event_summary": "Multiple articles describe the same bleaching event.",
            }
        ]
    }

    item = normalize_evidence(response, NEWS_SOURCE)["items"][0]

    assert item["type"] == "news_event"
    assert "article_id" not in item["news"]


def test_merge_evidence_sorts_cross_source_items_by_score():
    paper = {
        "schema_version": "2.0",
        "items": [
            {"rank": 1, "source": PAPER_SOURCE, "title": "Paper", "score": 0.3},
        ],
    }
    news = {
        "schema_version": "2.0",
        "items": [
            {"rank": 1, "source": NEWS_SOURCE, "title": "News", "score": 0.8},
        ],
    }

    merged = merge_evidence(paper, news)

    assert [item["title"] for item in merged["items"]] == ["News", "Paper"]
    assert [item["rank"] for item in merged["items"]] == [1, 2]


def test_normalize_evidence_separates_study_publication_event_and_news_times():
    paper = normalize_evidence(
        {
            "results": [
                {
                    "paper": {
                        "title": "Reef observations from 1985-2012",
                        "year": 2016,
                    },
                    "section": {
                        "summary": "The study analyzes observations from 1985 to 2012.",
                    },
                }
            ]
        },
        PAPER_SOURCE,
    )["items"][0]
    news = normalize_evidence(
        {
            "news": [
                {
                    "title": "Bleaching update",
                    "date": "2026-06-10T08:00:00",
                    "event_date": "2026-06-08",
                }
            ]
        },
        NEWS_SOURCE,
    )["items"][0]

    assert paper["paper"]["publication"]["year"] == 2016
    assert paper["paper"]["study_period"] == {
        "start_year": 1985,
        "end_year": 2012,
        "provenance": "text_inferred",
    }
    assert news["news"]["event_date"]["value"] == "2026-06-08"
    assert news["news"]["published_at"]["value"] == "2026-06-10T08:00:00"
