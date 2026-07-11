from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


LITERATURE_EVIDENCE_PACK_VERSION = "1.0"
LITERATURE_SYNTHESIS_SCHEMA_VERSION = "1.0"
EVENT_EVIDENCE_PACK_VERSION = "1.0"
EVENT_SYNTHESIS_SCHEMA_VERSION = "1.0"
CONCEPT_EVIDENCE_PACK_VERSION = "1.0"
CONCEPT_SYNTHESIS_SCHEMA_VERSION = "1.0"
TREND_EVIDENCE_PACK_VERSION = "1.0"
TREND_SYNTHESIS_SCHEMA_VERSION = "1.0"


def build_literature_evidence_pack(
    *,
    metadata: Dict[str, Any],
    evidence: Dict[str, Any],
    max_items: int = 12,
    max_summary_chars: Optional[int] = None,
) -> Dict[str, Any]:
    items = [
        item
        for item in evidence.get("items", [])
        if item.get("source") == "paper_wiki" or str(item.get("type", "")).startswith("paper")
    ]
    packed_items = [
        _pack_literature_item(index=index, item=item, max_summary_chars=max_summary_chars)
        for index, item in enumerate(items[:max_items], start=1)
    ]
    return {
        "schema_version": LITERATURE_EVIDENCE_PACK_VERSION,
        "report_type": "literature",
        "query": str(metadata.get("query") or ""),
        "source_run": {
            "run_id": metadata.get("run_id", ""),
            "command": metadata.get("command", ""),
            "source": metadata.get("source", ""),
            "status": metadata.get("status", ""),
        },
        "evidence_policy": {
            "allowed_evidence_ids": [item["evidence_id"] for item in packed_items],
            "instruction": (
                "Only make claims supported by the provided evidence items. "
                "Every core finding must cite one or more evidence_id values."
            ),
        },
        "coverage": {
            "paper_evidence_items": len(items),
            "packed_items": len(packed_items),
            "source_mix": _format_counts(_count_by(evidence.get("items", []), "source")),
            "type_mix": _format_counts(_count_by(items, "type")),
            "publication_years": _publication_years(items),
            "recurring_terms": _keywords(items, limit=12),
        },
        "items": packed_items,
    }


def build_literature_synthesis_messages(evidence_pack: Dict[str, Any]) -> List[Dict[str, str]]:
    schema = literature_synthesis_schema()
    return [
        {
            "role": "system",
            "content": (
                "You are an evidence-grounded literature synthesis assistant. "
                "Return strict JSON only. Do not cite evidence that is not present. "
                "Do not invent authors, venues, dates, methods, or conclusions."
            ),
        },
        {
            "role": "user",
            "content": (
                "Create a concise literature synthesis from this evidence pack.\n\n"
                "For agreements, differences, and tensions, return at least one concise sentence in each list. "
                "If no direct tension is visible, say that no direct contradiction is identifiable from the provided evidence. "
                "Do not leave these lists empty unless there are no evidence items. "
                "For next_steps, write practical follow-up searches or reading actions for a CLI user, "
                "such as broadening top-k, searching related species, searching mechanisms, or checking original papers. "
                "Do not phrase next_steps primarily as new research proposals unless the evidence directly calls for that.\n\n"
                "Required JSON schema:\n"
                f"{json.dumps(schema, ensure_ascii=False, indent=2)}\n\n"
                "Evidence pack:\n"
                f"{json.dumps(evidence_pack, ensure_ascii=False, indent=2)}"
            ),
        },
    ]


def literature_synthesis_schema() -> Dict[str, Any]:
    return {
        "schema_version": LITERATURE_SYNTHESIS_SCHEMA_VERSION,
        "report_type": "literature",
        "executive_summary": ["string"],
        "core_findings": [
            {
                "finding": "string",
                "supporting_evidence_ids": ["E1"],
                "caveat": "string",
            }
        ],
        "agreements_differences_tensions": {
            "agreements": ["string"],
            "differences": ["string"],
            "tensions": ["string"],
        },
        "limitations": ["string"],
        "next_steps": ["string"],
    }


def normalize_literature_synthesis(
    data: Any,
    *,
    allowed_evidence_ids: Sequence[str],
) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Literature synthesis must be a JSON object.")
    allowed = set(allowed_evidence_ids)
    normalized = {
        "schema_version": str(data.get("schema_version") or LITERATURE_SYNTHESIS_SCHEMA_VERSION),
        "report_type": "literature",
        "executive_summary": _string_list(data.get("executive_summary")),
        "core_findings": _normalize_findings(data.get("core_findings"), allowed),
        "agreements_differences_tensions": _normalize_adt(data.get("agreements_differences_tensions")),
        "limitations": _string_list(data.get("limitations")),
        "next_steps": _string_list(data.get("next_steps")),
    }
    return normalized


def build_event_evidence_pack(
    *,
    metadata: Dict[str, Any],
    evidence: Dict[str, Any],
    max_items: int = 12,
    max_summary_chars: Optional[int] = None,
) -> Dict[str, Any]:
    items = [
        item
        for item in evidence.get("items", [])
        if item.get("source") == "news_wiki" or str(item.get("type", "")).startswith("news")
    ]
    packed_items = [
        _pack_event_item(index=index, item=item, max_summary_chars=max_summary_chars)
        for index, item in enumerate(items[:max_items], start=1)
    ]
    return {
        "schema_version": EVENT_EVIDENCE_PACK_VERSION,
        "report_type": "event",
        "query": str(metadata.get("query") or ""),
        "source_run": {
            "run_id": metadata.get("run_id", ""),
            "command": metadata.get("command", ""),
            "source": metadata.get("source", ""),
            "status": metadata.get("status", ""),
        },
        "evidence_policy": {
            "allowed_evidence_ids": [item["evidence_id"] for item in packed_items],
            "instruction": (
                "Only make event claims supported by the provided news/wiki evidence items. "
                "Every key finding and reported impact must cite one or more evidence_id values. "
                "Do not treat news publication time as event occurrence time."
            ),
        },
        "coverage": {
            "news_evidence_items": len(items),
            "packed_items": len(packed_items),
            "source_mix": _format_counts(_count_by(evidence.get("items", []), "source")),
            "type_mix": _format_counts(_count_by(items, "type")),
            "event_ids": sorted({item["event_id"] for item in packed_items if item.get("event_id")}),
            "publishers": _format_counts(_count_by(packed_items, "publisher")),
            "news_published_at": sorted(
                {item["news_published_at"] for item in packed_items if item.get("news_published_at")}
            ),
            "event_dates": sorted({item["event_date"] for item in packed_items if item.get("event_date")}),
            "recurring_terms": _keywords(items, limit=12),
        },
        "items": packed_items,
    }


def build_event_synthesis_messages(evidence_pack: Dict[str, Any]) -> List[Dict[str, str]]:
    schema = event_synthesis_schema()
    return [
        {
            "role": "system",
            "content": (
                "You are an evidence-grounded event analysis assistant. "
                "Return strict JSON only. Do not cite evidence that is not present. "
                "Do not invent dates, locations, organizations, impacts, causal claims, or severity."
            ),
        },
        {
            "role": "user",
            "content": (
                "Create a concise event analysis synthesis from this evidence pack.\n\n"
                "Use article evidence IDs such as E1. Use only the evidence IDs that directly support each detail; "
                "do not attach all evidence IDs to a finding when only one article supports a specific number, location, "
                "organization, or impact. "
                "Use conservative attribution language such as 'reported as linked to', 'described as associated with', "
                "or 'the sources report' unless the provided evidence explicitly supports a stronger causal statement. "
                "Avoid the phrase 'driven by' in executive summaries, findings, and agreements; prefer 'reported as linked to' "
                "or 'associated with' for climate, El Niño, heat, or causal factors. "
                "For uncertainties, include at least one concise statement when event dates, locations, "
                "causality, or severity are not explicit in the evidence. "
                "For follow_up_questions, return practical follow-up searches or reading actions for a CLI user, "
                "not broad research-project proposals. Start each item with an action verb such as Search, Compare, "
                "Check, or Look for. Do not mention today's date or the current year unless that date appears in the evidence; "
                "use phrases like latest update or current status instead. "
                "Do not treat news_published_at as event_date.\n\n"
                "Required JSON schema:\n"
                f"{json.dumps(schema, ensure_ascii=False, indent=2)}\n\n"
                "Evidence pack:\n"
                f"{json.dumps(evidence_pack, ensure_ascii=False, indent=2)}"
            ),
        },
    ]


def event_synthesis_schema() -> Dict[str, Any]:
    return {
        "schema_version": EVENT_SYNTHESIS_SCHEMA_VERSION,
        "report_type": "event",
        "executive_summary": ["string"],
        "key_event_findings": [
            {
                "finding": "string",
                "supporting_evidence_ids": ["E1"],
                "caveat": "string",
            }
        ],
        "reported_impacts": [
            {
                "impact": "string",
                "supporting_evidence_ids": ["E1"],
                "caveat": "string",
            }
        ],
        "agreements_differences_uncertainties": {
            "agreements": ["string"],
            "differences": ["string"],
            "uncertainties": ["string"],
        },
        "follow_up_questions": ["string"],
    }


def normalize_event_synthesis(
    data: Any,
    *,
    allowed_evidence_ids: Sequence[str],
) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Event synthesis must be a JSON object.")
    allowed = set(allowed_evidence_ids)
    return {
        "schema_version": str(data.get("schema_version") or EVENT_SYNTHESIS_SCHEMA_VERSION),
        "report_type": "event",
        "executive_summary": _string_list(data.get("executive_summary")),
        "key_event_findings": _normalize_grounded_statements(
            data.get("key_event_findings"),
            allowed,
            text_key="finding",
        ),
        "reported_impacts": _normalize_grounded_statements(
            data.get("reported_impacts"),
            allowed,
            text_key="impact",
        ),
        "agreements_differences_uncertainties": _normalize_event_adu(
            data.get("agreements_differences_uncertainties")
        ),
        "follow_up_questions": _string_list(data.get("follow_up_questions")),
    }


def build_concept_evidence_pack(
    *,
    metadata: Dict[str, Any],
    evidence: Dict[str, Any],
    response: Any = None,
    max_items: int = 12,
    max_summary_chars: Optional[int] = None,
) -> Dict[str, Any]:
    all_items = evidence.get("items", [])
    packed_items = []
    paper_index = 0
    news_index = 0
    other_index = 0
    for item in all_items[:max_items]:
        source = str(item.get("source") or "")
        item_type = str(item.get("type") or "")
        if source == "paper_wiki" or item_type.startswith("paper"):
            paper_index += 1
            evidence_id = f"P{paper_index}"
        elif source == "news_wiki" or item_type.startswith("news"):
            news_index += 1
            evidence_id = f"N{news_index}"
        else:
            other_index += 1
            evidence_id = f"E{other_index}"
        packed_items.append(
            _pack_concept_item(
                evidence_id=evidence_id,
                index=paper_index + news_index + other_index,
                item=item,
                max_summary_chars=max_summary_chars,
            )
        )
    wiki_context = _extract_wiki_context(response)
    return {
        "schema_version": CONCEPT_EVIDENCE_PACK_VERSION,
        "report_type": "concept",
        "query": str(metadata.get("query") or ""),
        "source_run": {
            "run_id": metadata.get("run_id", ""),
            "command": metadata.get("command", ""),
            "source": metadata.get("source", ""),
            "status": metadata.get("status", ""),
        },
        "evidence_policy": {
            "allowed_evidence_ids": [item["evidence_id"] for item in packed_items],
            "instruction": (
                "Only explain the concept using the provided wiki_context and evidence items. "
                "Every evidence-based explanation must cite one or more evidence_id values. "
                "Knowledge-graph relations may be explained only when relation text is present in wiki_context."
            ),
        },
        "coverage": {
            "normalized_evidence_items": len(all_items),
            "packed_items": len(packed_items),
            "paper_evidence_items": sum(1 for item in all_items if item.get("source") == "paper_wiki"),
            "news_evidence_items": sum(1 for item in all_items if item.get("source") == "news_wiki"),
            "source_mix": _format_counts(_count_by(all_items, "source")),
            "type_mix": _format_counts(_count_by(all_items, "type")),
            "key_terms": _keywords(all_items, limit=12),
            "wiki_context_available": bool(wiki_context),
        },
        "wiki_context": wiki_context,
        "items": packed_items,
    }


def build_concept_synthesis_messages(evidence_pack: Dict[str, Any]) -> List[Dict[str, str]]:
    schema = concept_synthesis_schema()
    return [
        {
            "role": "system",
            "content": (
                "You are an evidence-grounded concept explanation assistant. "
                "Return strict JSON only. Do not cite evidence that is not present. "
                "Do not invent definitions, entities, graph relations, dates, sources, mechanisms, or impacts."
            ),
        },
        {
            "role": "user",
            "content": (
                "Create a concise concept brief synthesis from this evidence pack.\n\n"
                "Explain the concept for a CLI user who wants definition, related entities, scientific evidence, "
                "and recent public signals. Use conservative language. "
                "For working_definition, ground the definition in wiki_context when available; otherwise say the definition "
                "is inferred from retrieved evidence. "
                "For related_entities, include only entities or relations supported by wiki_context or evidence keywords, "
                "and explain why each is related. "
                "For scientific_evidence, use paper/wiki evidence IDs such as P1. "
                "For public_signals, use news/wiki evidence IDs such as N1. "
                "Every scientific_evidence and public_signals item must cite direct supporting_evidence_ids. "
                "Do not treat news evidence as a definition of the concept. "
                "Do not claim the related_entities list is a complete knowledge-graph neighborhood.\n\n"
                "Required JSON schema:\n"
                f"{json.dumps(schema, ensure_ascii=False, indent=2)}\n\n"
                "Evidence pack:\n"
                f"{json.dumps(evidence_pack, ensure_ascii=False, indent=2)}"
            ),
        },
    ]


def concept_synthesis_schema() -> Dict[str, Any]:
    return {
        "schema_version": CONCEPT_SYNTHESIS_SCHEMA_VERSION,
        "report_type": "concept",
        "working_definition": "string",
        "definition_caveat": "string",
        "related_entities": [
            {
                "entity": "string",
                "relationship": "string",
                "supporting_evidence_ids": ["P1"],
                "source_note": "string",
            }
        ],
        "scientific_evidence": [
            {
                "explanation": "string",
                "supporting_evidence_ids": ["P1"],
                "caveat": "string",
            }
        ],
        "public_signals": [
            {
                "signal": "string",
                "supporting_evidence_ids": ["N1"],
                "caveat": "string",
            }
        ],
        "limitations": ["string"],
        "follow_up_searches": ["string"],
    }


def normalize_concept_synthesis(
    data: Any,
    *,
    allowed_evidence_ids: Sequence[str],
) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Concept synthesis must be a JSON object.")
    allowed = set(allowed_evidence_ids)
    return {
        "schema_version": str(data.get("schema_version") or CONCEPT_SYNTHESIS_SCHEMA_VERSION),
        "report_type": "concept",
        "working_definition": str(data.get("working_definition") or "").strip(),
        "definition_caveat": str(data.get("definition_caveat") or "").strip(),
        "related_entities": _normalize_related_entities(data.get("related_entities"), allowed),
        "scientific_evidence": _normalize_grounded_statements(
            data.get("scientific_evidence"),
            allowed,
            text_key="explanation",
        ),
        "public_signals": _normalize_grounded_statements(
            data.get("public_signals"),
            allowed,
            text_key="signal",
        ),
        "limitations": _string_list(data.get("limitations")),
        "follow_up_searches": _string_list(data.get("follow_up_searches")),
    }


def build_trend_evidence_pack(
    *,
    metadata: Dict[str, Any],
    evidence: Dict[str, Any],
    max_items: int = 12,
    max_summary_chars: Optional[int] = None,
) -> Dict[str, Any]:
    all_items = evidence.get("items", [])
    packed_items = []
    paper_index = 0
    news_index = 0
    other_index = 0
    for item in all_items[:max_items]:
        source = str(item.get("source") or "")
        item_type = str(item.get("type") or "")
        if source == "paper_wiki" or item_type.startswith("paper"):
            paper_index += 1
            evidence_id = f"P{paper_index}"
        elif source == "news_wiki" or item_type.startswith("news"):
            news_index += 1
            evidence_id = f"N{news_index}"
        else:
            other_index += 1
            evidence_id = f"E{other_index}"
        packed_items.append(
            _pack_trend_item(
                evidence_id=evidence_id,
                index=paper_index + news_index + other_index,
                item=item,
                max_summary_chars=max_summary_chars,
            )
        )
    return {
        "schema_version": TREND_EVIDENCE_PACK_VERSION,
        "report_type": "trend",
        "query": str(metadata.get("query") or ""),
        "source_run": {
            "run_id": metadata.get("run_id", ""),
            "command": metadata.get("command", ""),
            "source": metadata.get("source", ""),
            "status": metadata.get("status", ""),
        },
        "evidence_policy": {
            "allowed_evidence_ids": [item["evidence_id"] for item in packed_items],
            "instruction": (
                "Only make trend-reading claims supported by the provided evidence items. "
                "Every direction, long-term signal, and recent signal must cite one or more evidence_id values. "
                "Do not estimate statistical rates, frequencies, significance, or long-term event counts unless explicit in evidence. "
                "Treat news_published_at as publication time, not event occurrence time."
            ),
        },
        "coverage": {
            "normalized_evidence_items": len(all_items),
            "packed_items": len(packed_items),
            "paper_evidence_items": sum(1 for item in all_items if item.get("source") == "paper_wiki"),
            "news_evidence_items": sum(1 for item in all_items if item.get("source") == "news_wiki"),
            "source_mix": _format_counts(_count_by(all_items, "source")),
            "type_mix": _format_counts(_count_by(all_items, "type")),
            "publication_years": sorted(
                {item["publication_year"] for item in packed_items if item.get("publication_year")}
            ),
            "study_periods": sorted({item["study_period"] for item in packed_items if item.get("study_period")}),
            "event_dates": sorted({item["event_date"] for item in packed_items if item.get("event_date")}),
            "news_published_at": sorted(
                {item["news_published_at"] for item in packed_items if item.get("news_published_at")}
            ),
            "key_terms": _keywords(all_items, limit=12),
        },
        "items": packed_items,
    }


def build_trend_synthesis_messages(evidence_pack: Dict[str, Any]) -> List[Dict[str, str]]:
    schema = trend_synthesis_schema()
    return [
        {
            "role": "system",
            "content": (
                "You are an evidence-grounded trend reading assistant. "
                "Return strict JSON only. Do not cite evidence that is not present. "
                "Do not invent datasets, dates, rates, statistical trends, locations, impacts, or causal claims."
            ),
        },
        {
            "role": "user",
            "content": (
                "Create a concise trend synthesis from this evidence pack for a CLI report.\n\n"
                "Focus only on four assisted areas: direction-of-change assessment, long-term research signals, "
                "recent event signals, and evidence gaps with suggested searches. "
                "Use paper evidence IDs such as P1 for long-term research signals and news evidence IDs such as N1 "
                "for recent event signals. Every direction_assessments, long_term_research_signals, and "
                "recent_event_signals item must cite direct supporting_evidence_ids. "
                "Separate time scales clearly: paper evidence can support long-term research discussion; news evidence "
                "can support recent public/event signals but is not a long-term trend dataset by itself. "
                "Use cautious labels such as 'suggests', 'is consistent with', or 'is useful for discussing'. "
                "Do not claim formal statistical trend estimation, rates, significance, or event frequency counts unless "
                "the evidence explicitly provides them. "
                "Do not treat news_published_at as event_date. "
                "For evidence_strength, use one of: insufficient, weak, moderate, strong; explain why briefly. "
                "For suggested_searches, write practical CLI follow-up searches starting with Search, Compare, Check, "
                "or Look for.\n\n"
                "Required JSON schema:\n"
                f"{json.dumps(schema, ensure_ascii=False, indent=2)}\n\n"
                "Evidence pack:\n"
                f"{json.dumps(evidence_pack, ensure_ascii=False, indent=2)}"
            ),
        },
    ]


def trend_synthesis_schema() -> Dict[str, Any]:
    return {
        "schema_version": TREND_SYNTHESIS_SCHEMA_VERSION,
        "report_type": "trend",
        "long_term_research_overview": "string",
        "long_term_research_signals": [
            {
                "signal": "string",
                "supporting_evidence_ids": ["P1"],
                "caveat": "string",
            }
        ],
        "recent_event_overview": "string",
        "recent_event_signals": [
            {
                "signal": "string",
                "supporting_evidence_ids": ["N1"],
                "caveat": "string",
            }
        ],
        "direction_assessments": [
            {
                "dimension": "frequency | intensity | duration | spatial_extent | mechanism | projection | mixed | other",
                "assessment": "string",
                "supporting_evidence_ids": ["P1", "N1"],
                "caveat": "string",
            }
        ],
        "evidence_strength": {
            "level": "insufficient | weak | moderate | strong",
            "rationale": "string",
        },
        "evidence_gaps": ["string"],
        "suggested_searches": ["string"],
    }


def normalize_trend_synthesis(
    data: Any,
    *,
    allowed_evidence_ids: Sequence[str],
) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Trend synthesis must be a JSON object.")
    allowed = set(allowed_evidence_ids)
    return {
        "schema_version": str(data.get("schema_version") or TREND_SYNTHESIS_SCHEMA_VERSION),
        "report_type": "trend",
        "long_term_research_overview": str(data.get("long_term_research_overview") or "").strip(),
        "long_term_research_signals": _normalize_grounded_statements(
            data.get("long_term_research_signals"),
            allowed,
            text_key="signal",
        ),
        "recent_event_overview": str(data.get("recent_event_overview") or "").strip(),
        "recent_event_signals": _normalize_grounded_statements(
            data.get("recent_event_signals"),
            allowed,
            text_key="signal",
        ),
        "direction_assessments": _normalize_trend_direction_assessments(
            data.get("direction_assessments"),
            allowed,
        ),
        "evidence_strength": _normalize_evidence_strength(data.get("evidence_strength")),
        "evidence_gaps": _string_list(data.get("evidence_gaps")),
        "suggested_searches": _string_list(data.get("suggested_searches")),
    }


def extract_json_object(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    text = str(value or "").strip()
    if not text:
        raise ValueError("LLM response content is empty.")
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise ValueError("LLM response did not contain a JSON object.")
    data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("LLM response JSON is not an object.")
    return data


def _pack_literature_item(
    index: int,
    item: Dict[str, Any],
    max_summary_chars: Optional[int],
) -> Dict[str, Any]:
    publication_year, publication_provenance = _publication_year(item)
    study_period, study_period_provenance = _study_period(item)
    return {
        "evidence_id": f"E{index}",
        "rank": item.get("rank", index),
        "source": item.get("source", ""),
        "type": item.get("type", ""),
        "score": item.get("score", ""),
        "title": str(item.get("title") or ""),
        "paper_title": _paper_title(item),
        "section_title": _section_title(item),
        "summary": _compact(item.get("summary"), max_summary_chars),
        "publication_year": publication_year,
        "publication_year_provenance": publication_provenance,
        "study_period": study_period,
        "study_period_provenance": study_period_provenance,
        "keywords": _keywords_for_item(item)[:12],
        "url": item.get("url", ""),
        "paper_id": _path_value(item, ("paper", "paper_id")) or "",
        "section_id": _path_value(item, ("paper", "section_id")) or "",
    }


def _pack_event_item(
    index: int,
    item: Dict[str, Any],
    max_summary_chars: Optional[int],
) -> Dict[str, Any]:
    event_date, event_date_provenance = _event_date(item)
    published_at, published_at_provenance = _news_published_at(item)
    return {
        "evidence_id": f"E{index}",
        "rank": item.get("rank", index),
        "source": item.get("source", ""),
        "type": item.get("type", ""),
        "score": item.get("score", ""),
        "title": str(item.get("title") or ""),
        "summary": _compact(item.get("summary"), max_summary_chars),
        "publisher": str(_path_value(item, ("news", "publisher")) or ""),
        "event_id": str(_path_value(item, ("news", "event_id")) or ""),
        "article_id": str(_path_value(item, ("news", "article_id")) or ""),
        "event_date": event_date,
        "event_date_provenance": event_date_provenance,
        "news_published_at": published_at,
        "news_published_at_provenance": published_at_provenance,
        "keywords": _keywords_for_item(item)[:12],
        "url": item.get("url", ""),
    }


def _pack_concept_item(
    evidence_id: str,
    index: int,
    item: Dict[str, Any],
    max_summary_chars: Optional[int],
) -> Dict[str, Any]:
    publication_year, publication_provenance = _publication_year(item)
    study_period, study_period_provenance = _study_period(item)
    event_date, event_date_provenance = _event_date(item)
    published_at, published_at_provenance = _news_published_at(item)
    return {
        "evidence_id": evidence_id,
        "rank": item.get("rank", index),
        "source": item.get("source", ""),
        "type": item.get("type", ""),
        "score": item.get("score", ""),
        "title": str(item.get("title") or ""),
        "summary": _compact(item.get("summary"), max_summary_chars),
        "paper_title": _paper_title(item),
        "section_title": _section_title(item),
        "publication_year": publication_year,
        "publication_year_provenance": publication_provenance,
        "study_period": study_period,
        "study_period_provenance": study_period_provenance,
        "publisher": str(_path_value(item, ("news", "publisher")) or ""),
        "event_id": str(_path_value(item, ("news", "event_id")) or ""),
        "event_date": event_date,
        "event_date_provenance": event_date_provenance,
        "news_published_at": published_at,
        "news_published_at_provenance": published_at_provenance,
        "keywords": _keywords_for_item(item)[:12],
        "url": item.get("url", ""),
    }


def _pack_trend_item(
    evidence_id: str,
    index: int,
    item: Dict[str, Any],
    max_summary_chars: Optional[int],
) -> Dict[str, Any]:
    publication_year, publication_provenance = _publication_year(item)
    study_period, study_period_provenance = _study_period(item)
    event_date, event_date_provenance = _event_date(item)
    published_at, published_at_provenance = _news_published_at(item)
    return {
        "evidence_id": evidence_id,
        "rank": item.get("rank", index),
        "source": item.get("source", ""),
        "type": item.get("type", ""),
        "score": item.get("score", ""),
        "title": str(item.get("title") or ""),
        "summary": _compact(item.get("summary"), max_summary_chars),
        "paper_title": _paper_title(item),
        "section_title": _section_title(item),
        "publication_year": publication_year,
        "publication_year_provenance": publication_provenance,
        "study_period": study_period,
        "study_period_provenance": study_period_provenance,
        "publisher": str(_path_value(item, ("news", "publisher")) or ""),
        "event_id": str(_path_value(item, ("news", "event_id")) or ""),
        "event_date": event_date,
        "event_date_provenance": event_date_provenance,
        "news_published_at": published_at,
        "news_published_at_provenance": published_at_provenance,
        "signal_type": _trend_signal_type(item),
        "keywords": _keywords_for_item(item)[:12],
        "url": item.get("url", ""),
    }


def _normalize_findings(value: Any, allowed: set[str]) -> List[Dict[str, Any]]:
    findings = []
    if not isinstance(value, list):
        return findings
    for item in value:
        if not isinstance(item, dict):
            continue
        ids = [evidence_id for evidence_id in _string_list(item.get("supporting_evidence_ids")) if evidence_id in allowed]
        if not ids:
            continue
        findings.append(
            {
                "finding": str(item.get("finding") or "").strip(),
                "supporting_evidence_ids": ids,
                "caveat": str(item.get("caveat") or "").strip(),
            }
        )
    return findings


def _normalize_grounded_statements(
    value: Any,
    allowed: set[str],
    *,
    text_key: str,
) -> List[Dict[str, Any]]:
    statements = []
    if not isinstance(value, list):
        return statements
    for item in value:
        if not isinstance(item, dict):
            continue
        ids = [evidence_id for evidence_id in _string_list(item.get("supporting_evidence_ids")) if evidence_id in allowed]
        text = str(item.get(text_key) or "").strip()
        if not ids or not text:
            continue
        statements.append(
            {
                text_key: text,
                "supporting_evidence_ids": ids,
                "caveat": str(item.get("caveat") or "").strip(),
            }
        )
    return statements


def _normalize_adt(value: Any) -> Dict[str, List[str]]:
    if not isinstance(value, dict):
        value = {}
    return {
        "agreements": _string_list(value.get("agreements")),
        "differences": _string_list(value.get("differences")),
        "tensions": _string_list(value.get("tensions")),
    }


def _normalize_event_adu(value: Any) -> Dict[str, List[str]]:
    if not isinstance(value, dict):
        value = {}
    return {
        "agreements": _string_list(value.get("agreements")),
        "differences": _string_list(value.get("differences")),
        "uncertainties": _string_list(value.get("uncertainties")),
    }


def _normalize_related_entities(value: Any, allowed: set[str]) -> List[Dict[str, Any]]:
    entities = []
    if not isinstance(value, list):
        return entities
    for item in value:
        if not isinstance(item, dict):
            continue
        entity = str(item.get("entity") or "").strip()
        relationship = str(item.get("relationship") or "").strip()
        ids = [evidence_id for evidence_id in _string_list(item.get("supporting_evidence_ids")) if evidence_id in allowed]
        if not entity or not relationship:
            continue
        entities.append(
            {
                "entity": entity,
                "relationship": relationship,
                "supporting_evidence_ids": ids,
                "source_note": str(item.get("source_note") or "").strip(),
            }
        )
    return entities


def _normalize_trend_direction_assessments(value: Any, allowed: set[str]) -> List[Dict[str, Any]]:
    assessments = []
    if not isinstance(value, list):
        return assessments
    valid_dimensions = {
        "frequency",
        "intensity",
        "duration",
        "spatial_extent",
        "mechanism",
        "projection",
        "mixed",
        "other",
    }
    for item in value:
        if not isinstance(item, dict):
            continue
        assessment = str(item.get("assessment") or "").strip()
        ids = [evidence_id for evidence_id in _string_list(item.get("supporting_evidence_ids")) if evidence_id in allowed]
        if not assessment or not ids:
            continue
        dimension = str(item.get("dimension") or "other").strip().lower().replace(" ", "_")
        if dimension not in valid_dimensions:
            dimension = "other"
        assessments.append(
            {
                "dimension": dimension,
                "assessment": assessment,
                "supporting_evidence_ids": ids,
                "caveat": str(item.get("caveat") or "").strip(),
            }
        )
    return assessments


def _normalize_evidence_strength(value: Any) -> Dict[str, str]:
    if not isinstance(value, dict):
        return {"level": "", "rationale": ""}
    level = str(value.get("level") or "").strip().lower()
    if level not in {"insufficient", "weak", "moderate", "strong"}:
        level = ""
    return {
        "level": level,
        "rationale": str(value.get("rationale") or "").strip(),
    }


def _string_list(value: Any) -> List[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item or "").strip()]


def _paper_title(item: Dict[str, Any]) -> str:
    return str(_path_value(item.get("raw"), ("paper", "title")) or item.get("title") or "").strip()


def _section_title(item: Dict[str, Any]) -> str:
    return str(
        _path_value(item.get("raw"), ("section", "title"))
        or _path_value(item, ("paper", "section_title"))
        or ""
    ).strip()


def _publication_year(item: Dict[str, Any]) -> Tuple[Any, str]:
    publication = _path_value(item, ("paper", "publication"))
    if isinstance(publication, dict):
        return _clean_year(publication.get("year")), str(publication.get("provenance") or "")
    return None, ""


def _publication_years(items: Iterable[Dict[str, Any]]) -> List[int]:
    years = sorted({year for item in items if (year := _publication_year(item)[0])})
    return years


def _study_period(item: Dict[str, Any]) -> Tuple[str, str]:
    period = _path_value(item, ("paper", "study_period"))
    if not isinstance(period, dict):
        return "", ""
    start = _clean_year(period.get("start_year"))
    end = _clean_year(period.get("end_year"))
    if not (start or end):
        return "", str(period.get("provenance") or "")
    first = start or end
    last = end or start
    return (str(first) if first == last else f"{first}-{last}"), str(period.get("provenance") or "")


def _event_date(item: Dict[str, Any]) -> Tuple[str, str]:
    event_date = _path_value(item, ("news", "event_date"))
    if not isinstance(event_date, dict):
        return "", ""
    return str(event_date.get("value") or ""), str(event_date.get("provenance") or "")


def _news_published_at(item: Dict[str, Any]) -> Tuple[str, str]:
    published_at = _path_value(item, ("news", "published_at"))
    if not isinstance(published_at, dict):
        return "", ""
    return str(published_at.get("value") or ""), str(published_at.get("provenance") or "")


def _keywords(items: Iterable[Dict[str, Any]], *, limit: int) -> List[str]:
    counts = Counter(
        keyword.lower()
        for item in items
        for keyword in _keywords_for_item(item)
        if len(keyword.strip()) >= 3
    )
    return [term for term, _ in counts.most_common(limit)]


def _keywords_for_item(item: Dict[str, Any]) -> List[str]:
    keywords = []
    seen = set()
    values = item.get("keywords")
    if values is None:
        values = []
    if isinstance(values, str):
        values = re.split(r"[,;|]+", values)
    if not isinstance(values, list):
        values = [values]
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        keywords.append(text)
    return keywords


def _trend_signal_type(item: Dict[str, Any]) -> str:
    text = " ".join(str(part or "") for part in (item.get("title"), item.get("summary"), " ".join(_keywords_for_item(item)))).lower()
    if any(word in text for word in ("frequency", "frequent", "recurring", "annual")):
        return "frequency signal"
    if any(word in text for word in ("intensity", "severe", "severity", "threshold", "breach")):
        return "intensity or threshold signal"
    if any(word in text for word in ("duration", "prolonged", "lasting")):
        return "duration signal"
    if any(word in text for word in ("global", "regional", "basin", "extent", "widespread")):
        return "spatial extent signal"
    if any(word in text for word in ("mechanism", "driver", "co2", "warming", "heat", "temperature")):
        return "mechanism or driver signal"
    if any(word in text for word in ("project", "future", "scenario", "forecast")):
        return "projection signal"
    return "trend-related evidence"


def _count_by(items: Iterable[Dict[str, Any]], key: str) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for item in items:
        value = str(item.get(key) or "unknown")
        counts[value] = counts.get(value, 0) + 1
    return counts


def _format_counts(counts: Dict[str, int]) -> str:
    if not counts:
        return "none"
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))


def _compact(value: Any, limit: Optional[int]) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if limit is None:
        return text
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def _clean_year(value: Any) -> Any:
    if value is None:
        return None
    match = re.search(r"\b(?:18|19|20)\d{2}\b", str(value))
    if not match:
        return None
    return int(match.group(0))


def _path_value(value: Any, path: Tuple[str, ...]) -> Any:
    current = value
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _extract_wiki_context(response: Any) -> str:
    if not isinstance(response, dict):
        return ""
    values: List[str] = []
    for key in ("wiki_context", "wikiContext"):
        value = response.get(key)
        if isinstance(value, str) and value.strip():
            values.append(value.strip())
    for key in ("paper", "papers", "news", "paper_wiki", "news_wiki"):
        nested = response.get(key)
        if isinstance(nested, dict):
            for nested_key in ("wiki_context", "wikiContext"):
                value = nested.get(nested_key)
                if isinstance(value, str) and value.strip():
                    values.append(value.strip())
    return "\n\n".join(dict.fromkeys(values))
