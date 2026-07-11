import pytest

from oceangraph.synthesis import (
    build_concept_evidence_pack,
    build_concept_synthesis_messages,
    build_event_evidence_pack,
    build_event_synthesis_messages,
    build_literature_evidence_pack,
    build_literature_synthesis_messages,
    build_trend_evidence_pack,
    build_trend_synthesis_messages,
    extract_json_object,
    normalize_concept_synthesis,
    normalize_event_synthesis,
    normalize_literature_synthesis,
    normalize_trend_synthesis,
)


def _evidence():
    return {
        "items": [
            {
                "rank": 1,
                "source": "paper_wiki",
                "type": "paper_section",
                "title": "Paper A - Section A",
                "summary": "A" * 1200,
                "score": 0.9,
                "url": "https://example.test/a",
                "keywords": ["ocean acidification", "calcification"],
                "paper": {
                    "paper_id": "P1",
                    "section_id": "S1",
                    "publication": {"year": 2020, "provenance": "raw.paper.year"},
                },
                "raw": {
                    "paper": {"title": "Paper A"},
                    "section": {"title": "Section A"},
                },
            },
            {
                "rank": 2,
                "source": "news_wiki",
                "type": "news_article",
                "title": "News item",
                "summary": "News should not be packed for literature synthesis.",
                "score": 0.5,
            },
        ]
    }


def test_build_literature_evidence_pack_keeps_only_paper_items_without_default_truncation():
    pack = build_literature_evidence_pack(
        metadata={"run_id": "run-1", "query": "How does acidification affect calcification?"},
        evidence=_evidence(),
    )

    assert pack["schema_version"] == "1.0"
    assert pack["query"] == "How does acidification affect calcification?"
    assert pack["evidence_policy"]["allowed_evidence_ids"] == ["E1"]
    assert len(pack["items"]) == 1
    assert pack["items"][0]["evidence_id"] == "E1"
    assert pack["items"][0]["paper_title"] == "Paper A"
    assert pack["items"][0]["section_title"] == "Section A"
    assert len(pack["items"][0]["summary"]) == 1200
    assert pack["items"][0]["paper_id"] == "P1"
    assert pack["items"][0]["section_id"] == "S1"


def test_build_literature_evidence_pack_can_truncate_when_explicitly_requested():
    pack = build_literature_evidence_pack(
        metadata={"run_id": "run-1", "query": "How does acidification affect calcification?"},
        evidence=_evidence(),
        max_summary_chars=80,
    )

    assert len(pack["items"][0]["summary"]) <= 80


def test_literature_synthesis_messages_include_schema_and_evidence_ids():
    pack = build_literature_evidence_pack(
        metadata={"query": "coral calcification"},
        evidence=_evidence(),
    )

    messages = build_literature_synthesis_messages(pack)

    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"
    assert "strict JSON" in messages[0]["content"]
    assert "supporting_evidence_ids" in messages[1]["content"]
    assert "practical follow-up searches or reading actions" in messages[1]["content"]
    assert "E1" in messages[1]["content"]


def test_normalize_literature_synthesis_drops_unsupported_evidence_ids():
    normalized = normalize_literature_synthesis(
        {
            "executive_summary": ["summary"],
            "core_findings": [
                {"finding": "supported", "supporting_evidence_ids": ["E1"], "caveat": "limited"},
                {"finding": "unsupported", "supporting_evidence_ids": ["E99"], "caveat": ""},
            ],
            "agreements_differences_tensions": {
                "agreements": ["agree"],
                "differences": ["diff"],
                "tensions": ["tension"],
            },
            "limitations": "limited evidence",
            "next_steps": ["read papers"],
        },
        allowed_evidence_ids=["E1"],
    )

    assert normalized["executive_summary"] == ["summary"]
    assert len(normalized["core_findings"]) == 1
    assert normalized["core_findings"][0]["supporting_evidence_ids"] == ["E1"]
    assert normalized["limitations"] == ["limited evidence"]
    assert normalized["next_steps"] == ["read papers"]


def test_extract_json_object_accepts_markdown_wrapped_json():
    data = extract_json_object('```json\n{"executive_summary": ["ok"]}\n```')

    assert data == {"executive_summary": ["ok"]}


def test_normalize_literature_synthesis_rejects_non_object():
    with pytest.raises(ValueError):
        normalize_literature_synthesis(["not", "object"], allowed_evidence_ids=[])


def test_build_event_evidence_pack_keeps_full_summary_and_structured_time_fields():
    long_summary = "Bleaching impact sentence. " * 80
    pack = build_event_evidence_pack(
        metadata={"run_id": "run-event", "query": "coral bleaching event"},
        evidence={
            "items": [
                {
                    "rank": 1,
                    "source": "news_wiki",
                    "type": "news_article",
                    "title": "Bleaching event article",
                    "summary": long_summary,
                    "score": 0.8,
                    "url": "https://example.test/news",
                    "keywords": ["coral bleaching", "marine heatwave"],
                    "news": {
                        "publisher": "Example News",
                        "event_id": "evt-1",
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
                },
                {
                    "rank": 2,
                    "source": "paper_wiki",
                    "type": "paper_section",
                    "title": "Paper evidence",
                    "summary": "Paper evidence should not be packed for event synthesis.",
                },
            ]
        },
    )

    assert pack["schema_version"] == "1.0"
    assert pack["report_type"] == "event"
    assert pack["evidence_policy"]["allowed_evidence_ids"] == ["E1"]
    assert len(pack["items"]) == 1
    assert pack["items"][0]["summary"] == long_summary.strip()
    assert pack["items"][0]["publisher"] == "Example News"
    assert pack["items"][0]["event_id"] == "evt-1"
    assert pack["items"][0]["event_date"] == "2026-05-31"
    assert pack["items"][0]["news_published_at"] == "2026-06-01"
    assert pack["coverage"]["event_ids"] == ["evt-1"]


def test_event_synthesis_messages_warn_against_publication_time_as_event_date():
    pack = build_event_evidence_pack(
        metadata={"query": "coral bleaching event"},
        evidence={
            "items": [
                {
                    "rank": 1,
                    "source": "news_wiki",
                    "type": "news_article",
                    "title": "News item",
                    "summary": "A news article describes a bleaching event.",
                }
            ]
        },
    )

    messages = build_event_synthesis_messages(pack)

    assert messages[0]["role"] == "system"
    assert "strict JSON" in messages[0]["content"]
    assert "reported_impacts" in messages[1]["content"]
    assert "Do not treat news_published_at as event_date" in messages[1]["content"]
    assert "reported as linked to" in messages[1]["content"]
    assert "Avoid the phrase 'driven by'" in messages[1]["content"]
    assert "do not attach all evidence IDs" in messages[1]["content"]
    assert "practical follow-up searches or reading actions" in messages[1]["content"]
    assert "Do not mention today's date or the current year" in messages[1]["content"]
    assert "E1" in messages[1]["content"]


def test_normalize_event_synthesis_keeps_only_grounded_event_statements():
    normalized = normalize_event_synthesis(
        {
            "executive_summary": ["summary"],
            "key_event_findings": [
                {
                    "finding": "supported event finding",
                    "supporting_evidence_ids": ["E1"],
                    "caveat": "single article",
                },
                {
                    "finding": "unsupported event finding",
                    "supporting_evidence_ids": ["E99"],
                    "caveat": "",
                },
            ],
            "reported_impacts": [
                {
                    "impact": "supported impact",
                    "supporting_evidence_ids": ["E1"],
                    "caveat": "",
                }
            ],
            "agreements_differences_uncertainties": {
                "agreements": ["agreement"],
                "differences": ["difference"],
                "uncertainties": ["uncertainty"],
            },
            "follow_up_questions": ["open source article"],
        },
        allowed_evidence_ids=["E1"],
    )

    assert normalized["executive_summary"] == ["summary"]
    assert len(normalized["key_event_findings"]) == 1
    assert normalized["key_event_findings"][0]["supporting_evidence_ids"] == ["E1"]
    assert normalized["reported_impacts"][0]["impact"] == "supported impact"
    assert normalized["agreements_differences_uncertainties"]["uncertainties"] == ["uncertainty"]
    assert normalized["follow_up_questions"] == ["open source article"]


def test_build_concept_evidence_pack_uses_report_friendly_ids_and_wiki_context():
    pack = build_concept_evidence_pack(
        metadata={"run_id": "run-concept", "query": "ocean acidification"},
        response={"wiki_context": "Ocean acidification relates to carbonate chemistry."},
        evidence={
            "items": [
                {
                    "rank": 1,
                    "source": "paper_wiki",
                    "type": "paper_section",
                    "title": "Paper concept evidence",
                    "summary": "Paper summary",
                    "keywords": ["carbonate chemistry"],
                },
                {
                    "rank": 2,
                    "source": "news_wiki",
                    "type": "news_article",
                    "title": "News concept signal",
                    "summary": "News summary",
                    "keywords": ["reef impacts"],
                },
            ]
        },
    )

    assert pack["report_type"] == "concept"
    assert pack["wiki_context"] == "Ocean acidification relates to carbonate chemistry."
    assert pack["evidence_policy"]["allowed_evidence_ids"] == ["P1", "N1"]
    assert pack["coverage"]["paper_evidence_items"] == 1
    assert pack["coverage"]["news_evidence_items"] == 1
    assert pack["items"][0]["evidence_id"] == "P1"
    assert pack["items"][1]["evidence_id"] == "N1"


def test_build_concept_evidence_pack_reads_combined_paper_wiki_context():
    pack = build_concept_evidence_pack(
        metadata={"run_id": "run-concept", "query": "ocean acidification"},
        response={
            "paper_wiki": {
                "wiki_context": "Definition: ocean acidification from combined paper response."
            },
            "news_wiki": {},
        },
        evidence={"items": []},
    )

    assert pack["coverage"]["wiki_context_available"] is True
    assert "combined paper response" in pack["wiki_context"]


def test_concept_synthesis_messages_warn_against_unsupported_concept_claims():
    pack = build_concept_evidence_pack(
        metadata={"query": "ocean acidification"},
        evidence=_evidence(),
        response={"wiki_context": "Definition text."},
    )

    messages = build_concept_synthesis_messages(pack)

    assert messages[0]["role"] == "system"
    assert "strict JSON" in messages[0]["content"]
    assert "working_definition" in messages[1]["content"]
    assert '"supporting_evidence_ids": [\n        "P1"\n      ]' in messages[1]["content"]
    assert '"supporting_evidence_ids": [\n        "N1"\n      ]' in messages[1]["content"]
    assert "Do not treat news evidence as a definition" in messages[1]["content"]
    assert "complete knowledge-graph neighborhood" in messages[1]["content"]
    assert "P1" in messages[1]["content"]
    assert "N1" in messages[1]["content"]


def test_normalize_concept_synthesis_keeps_only_supported_grounded_items():
    normalized = normalize_concept_synthesis(
        {
            "working_definition": "A supported definition.",
            "definition_caveat": "limited evidence",
            "related_entities": [
                {
                    "entity": "Carbonate chemistry",
                    "relationship": "explains the chemical mechanism",
                    "supporting_evidence_ids": ["P1"],
                    "source_note": "paper keyword",
                },
                {
                    "entity": "Unsupported",
                    "relationship": "unsupported relation",
                    "supporting_evidence_ids": ["P99"],
                },
            ],
            "scientific_evidence": [
                {
                    "explanation": "Paper-backed explanation",
                    "supporting_evidence_ids": ["P1", "P99"],
                    "caveat": "one item",
                }
            ],
            "public_signals": [
                {
                    "signal": "News-backed signal",
                    "supporting_evidence_ids": ["N1"],
                    "caveat": "",
                },
                {
                    "signal": "Unsupported signal",
                    "supporting_evidence_ids": ["N99"],
                    "caveat": "",
                },
            ],
            "limitations": ["limited"],
            "follow_up_searches": ["Search mechanisms"],
        },
        allowed_evidence_ids=["P1", "N1"],
    )

    assert normalized["working_definition"] == "A supported definition."
    assert normalized["related_entities"][0]["supporting_evidence_ids"] == ["P1"]
    assert len(normalized["scientific_evidence"]) == 1
    assert normalized["scientific_evidence"][0]["supporting_evidence_ids"] == ["P1"]
    assert len(normalized["public_signals"]) == 1
    assert normalized["public_signals"][0]["supporting_evidence_ids"] == ["N1"]
    assert normalized["follow_up_searches"] == ["Search mechanisms"]


def test_build_trend_evidence_pack_uses_paper_news_ids_and_time_fields():
    pack = build_trend_evidence_pack(
        metadata={"run_id": "run-trend", "query": "coral bleaching trend"},
        evidence={
            "items": [
                {
                    "rank": 1,
                    "source": "paper_wiki",
                    "type": "paper_section",
                    "title": "Long-term heat stress",
                    "summary": "Increasing bleaching-level heat stress from 1985 to 2012.",
                    "keywords": ["heat stress", "bleaching"],
                    "paper": {
                        "publication": {"year": 2022, "provenance": "raw.paper.year"},
                        "study_period": {
                            "start_year": 1985,
                            "end_year": 2012,
                            "provenance": "text_inferred",
                        },
                    },
                    "raw": {"paper": {"title": "Long-term heat stress"}},
                },
                {
                    "rank": 2,
                    "source": "news_wiki",
                    "type": "news_article",
                    "title": "Recent bleaching event",
                    "summary": "Recent large-scale bleaching was reported in 2024.",
                    "keywords": ["coral bleaching"],
                    "news": {
                        "published_at": {"value": "2024-04-15", "provenance": "raw.date"},
                    },
                },
            ]
        },
    )

    assert pack["report_type"] == "trend"
    assert pack["evidence_policy"]["allowed_evidence_ids"] == ["P1", "N1"]
    assert pack["items"][0]["evidence_id"] == "P1"
    assert pack["items"][0]["study_period"] == "1985-2012"
    assert pack["items"][0]["publication_year"] == 2022
    assert pack["items"][1]["evidence_id"] == "N1"
    assert pack["items"][1]["news_published_at"] == "2024-04-15"


def test_trend_synthesis_messages_warn_against_statistical_trend_claims():
    pack = build_trend_evidence_pack(
        metadata={"query": "coral bleaching trend"},
        evidence=_evidence(),
    )

    messages = build_trend_synthesis_messages(pack)

    assert messages[0]["role"] == "system"
    assert "strict JSON" in messages[0]["content"]
    assert "direction-of-change assessment" in messages[1]["content"]
    assert "Do not claim formal statistical trend estimation" in messages[1]["content"]
    assert "news_published_at as event_date" in messages[1]["content"]
    assert "suggested_searches" in messages[1]["content"]
    assert "P1" in messages[1]["content"]
    assert "N1" in messages[1]["content"]


def test_normalize_trend_synthesis_keeps_only_supported_ids():
    normalized = normalize_trend_synthesis(
        {
            "long_term_research_overview": "Paper evidence overview.",
            "long_term_research_signals": [
                {"signal": "supported paper signal", "supporting_evidence_ids": ["P1"], "caveat": "limited"},
                {"signal": "unsupported paper signal", "supporting_evidence_ids": ["P99"], "caveat": ""},
            ],
            "recent_event_overview": "News evidence overview.",
            "recent_event_signals": [
                {"signal": "supported news signal", "supporting_evidence_ids": ["N1"], "caveat": "news only"}
            ],
            "direction_assessments": [
                {
                    "dimension": "intensity",
                    "assessment": "supported direction",
                    "supporting_evidence_ids": ["P1", "N1", "N99"],
                    "caveat": "not statistical",
                },
                {
                    "dimension": "frequency",
                    "assessment": "unsupported direction",
                    "supporting_evidence_ids": ["E99"],
                },
            ],
            "evidence_strength": {"level": "moderate", "rationale": "multiple evidence types"},
            "evidence_gaps": ["missing annual counts"],
            "suggested_searches": ["Search annual bleaching frequency datasets"],
        },
        allowed_evidence_ids=["P1", "N1"],
    )

    assert normalized["long_term_research_overview"] == "Paper evidence overview."
    assert len(normalized["long_term_research_signals"]) == 1
    assert normalized["long_term_research_signals"][0]["supporting_evidence_ids"] == ["P1"]
    assert normalized["recent_event_signals"][0]["supporting_evidence_ids"] == ["N1"]
    assert len(normalized["direction_assessments"]) == 1
    assert normalized["direction_assessments"][0]["supporting_evidence_ids"] == ["P1", "N1"]
    assert normalized["evidence_strength"]["level"] == "moderate"
    assert normalized["suggested_searches"] == ["Search annual bleaching frequency datasets"]
