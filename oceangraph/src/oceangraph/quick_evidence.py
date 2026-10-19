from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Sequence

from .retrieval import stable_document_id


QUICK_EVIDENCE_SCHEMA_VERSION = "1.0"
QUICK_EVIDENCE_SKILL_ID = "ocean-quick-evidence"
QUICK_EVIDENCE_FILE = "quick-evidence.json"
QUICK_EVIDENCE_REPORT_FILE = "report-quick-evidence.md"
QUICK_EVIDENCE_STATUSES = {
    "success",
    "partial_completion",
    "insufficient_evidence",
    "internal_error",
}
SOURCE_MODES = {"auto", "papers", "events", "combined"}

_EVENT_TERMS = (
    "event",
    "incident",
    "news",
    "发生了什么",
    "事件",
    "新闻",
    "通报",
    "调查",
)
_ENGLISH_STOPWORDS = {
    "about",
    "and",
    "evidence",
    "find",
    "for",
    "from",
    "into",
    "marine",
    "ocean",
    "papers",
    "quick",
    "search",
    "that",
    "the",
    "this",
    "with",
}


class QuickEvidenceError(ValueError):
    pass


def select_source_mode(query: str, preference: str = "auto") -> str:
    preference = str(preference or "auto").strip().lower()
    if preference not in SOURCE_MODES:
        raise QuickEvidenceError(
            "source preference must be one of: auto, papers, events, combined."
        )
    if preference != "auto":
        return preference
    normalized = " ".join(str(query or "").casefold().split())
    return "events" if any(term in normalized for term in _EVENT_TERMS) else "papers"


def build_quick_evidence(
    run_dir: Path,
    *,
    requested_top_k: int = 5,
    source_mode: str | None = None,
) -> Dict[str, Any]:
    run_dir = Path(run_dir)
    if not 3 <= int(requested_top_k) <= 5:
        raise QuickEvidenceError("quick-evidence top_k must be between 3 and 5.")
    output_path = run_dir / QUICK_EVIDENCE_FILE
    report_path = run_dir / QUICK_EVIDENCE_REPORT_FILE
    if output_path.exists() or report_path.exists():
        raise QuickEvidenceError(
            f"Refusing to overwrite existing quick-evidence artifacts in {run_dir}"
        )

    metadata = _read_json_object(run_dir / "metadata.json")
    request = _read_json_object(run_dir / "request.json")
    evidence = _read_json_object(run_dir / "evidence.json")
    items = evidence.get("items", [])
    if not isinstance(items, list):
        raise QuickEvidenceError("evidence.json items must be an array.")
    query = str(metadata.get("query") or request.get("body", {}).get("query") or "").strip()
    if not query:
        raise QuickEvidenceError("The source run does not contain a query.")
    inferred_mode = _source_mode_from_metadata(metadata)
    selected_mode = source_mode or inferred_mode
    if selected_mode not in {"papers", "events", "combined"}:
        raise QuickEvidenceError(f"Invalid source mode: {selected_mode!r}")

    grouped = _group_documents(items)
    selected_groups = grouped[:requested_top_k]
    cards = [
        _build_card(group, query=query, index=index)
        for index, group in enumerate(selected_groups, start=1)
    ]
    result_status = _result_status(metadata, cards)
    quality = _quality_summary(items, grouped, cards, requested_top_k)
    synthesis = _deterministic_synthesis(
        query=query,
        cards=cards,
        item_count=len(items),
        document_count=len(grouped),
        quality=quality,
    )
    body = request.get("body") if isinstance(request.get("body"), Mapping) else {}
    constraints = {
        key: deepcopy(body[key])
        for key in ("time_range", "start_date", "end_date", "region", "types")
        if body.get(key) not in (None, "", [])
    }
    result = {
        "schema_version": QUICK_EVIDENCE_SCHEMA_VERSION,
        "skill_id": QUICK_EVIDENCE_SKILL_ID,
        "status": result_status,
        "query": {
            "text": query,
            "constraints": constraints,
            "source_mode": selected_mode,
            "requested_top_k": requested_top_k,
        },
        "source_run": {
            "run_id": str(metadata.get("run_id") or run_dir.name),
            "path": str(run_dir.resolve()),
            "status": str(metadata.get("status") or "unknown"),
            "artifacts": ["metadata.json", "request.json", "evidence.json"],
        },
        "counts": {
            "returned_items": len(items),
            "returned_documents": len(grouped),
            "selected_documents": len(cards),
        },
        "evidence": cards,
        "quality": quality,
        "synthesis": synthesis,
        "next_skills": _next_skills(selected_mode, cards),
    }
    validate_quick_evidence(result)
    _write_json_new(output_path, result)
    report_path.write_text(render_quick_evidence_report(result), encoding="utf-8")
    _record_artifacts(run_dir, metadata)
    return result


def validate_quick_evidence(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise QuickEvidenceError("Quick-evidence result must be an object.")
    required = {
        "schema_version",
        "skill_id",
        "status",
        "query",
        "source_run",
        "counts",
        "evidence",
        "quality",
        "synthesis",
        "next_skills",
    }
    missing = sorted(required - set(value))
    if missing:
        raise QuickEvidenceError(f"Quick-evidence result is missing: {', '.join(missing)}")
    if value["schema_version"] != QUICK_EVIDENCE_SCHEMA_VERSION:
        raise QuickEvidenceError("Unsupported quick-evidence schema version.")
    if value["skill_id"] != QUICK_EVIDENCE_SKILL_ID:
        raise QuickEvidenceError("Invalid quick-evidence skill ID.")
    if value["status"] not in QUICK_EVIDENCE_STATUSES:
        raise QuickEvidenceError("Invalid quick-evidence status.")
    if not isinstance(value["evidence"], list):
        raise QuickEvidenceError("Quick-evidence evidence must be an array.")
    identifiers = []
    for card in value["evidence"]:
        if not isinstance(card, Mapping):
            raise QuickEvidenceError("Each quick-evidence card must be an object.")
        for key in (
            "evidence_id",
            "document_id",
            "source",
            "title",
            "score",
            "match_snippets",
            "match_reason",
            "url",
            "raw_ids",
            "section_count",
        ):
            if key not in card:
                raise QuickEvidenceError(f"Evidence card is missing {key}.")
        identifiers.append(card["evidence_id"])
    if len(identifiers) != len(set(identifiers)):
        raise QuickEvidenceError("Quick-evidence IDs must be unique.")
    counts = value.get("counts", {})
    if counts.get("selected_documents") != len(value["evidence"]):
        raise QuickEvidenceError("Selected-document count does not match evidence cards.")
    if counts.get("returned_documents", -1) < counts.get("selected_documents", 0):
        raise QuickEvidenceError("Returned-document count is smaller than selected count.")
    if counts.get("returned_items", -1) < counts.get("returned_documents", 0):
        raise QuickEvidenceError("Returned-item count is smaller than document count.")
    sentences = value.get("synthesis", {}).get("sentences", [])
    if not isinstance(sentences, list) or not 3 <= len(sentences) <= 5:
        raise QuickEvidenceError("Quick-evidence synthesis must contain 3 to 5 sentences.")


def render_quick_evidence_report(result: Mapping[str, Any]) -> str:
    validate_quick_evidence(result)
    query = result["query"]
    source_run = result["source_run"]
    counts = result["counts"]
    quality = result["quality"]
    lines = [
        "# Ocean Quick Evidence",
        "",
        f"- Query: {query['text']}",
        f"- Status: {result['status']}",
        f"- Source mode: {query['source_mode']}",
        f"- Source run: {source_run['run_id']}",
        f"- Evidence items/documents/selected: {counts['returned_items']}/{counts['returned_documents']}/{counts['selected_documents']}",
        "",
        "## Evidence table",
        "",
        "| ID | Title | Time | Source | Sections | Match |",
        "|---|---|---|---|---:|---|",
    ]
    for card in result["evidence"]:
        time_value = card.get("time") or "not available"
        lines.append(
            "| {id} | {title} | {time} | {source} | {sections} | {reason} |".format(
                id=_md(card["evidence_id"]),
                title=_md(card["title"]),
                time=_md(time_value),
                source=_md(card["source"]),
                sections=card["section_count"],
                reason=_md(card["match_reason"]),
            )
        )
    if not result["evidence"]:
        lines.append("| — | No evidence documents were selected. | — | — | 0 | — |")

    lines.extend(["", "## Evidence details", ""])
    for card in result["evidence"]:
        lines.extend(
            [
                f"### {card['evidence_id']} — {card['title']}",
                "",
                f"- Document ID: `{card['document_id']}`",
                f"- Publisher: {card.get('publisher') or 'not available'}",
                f"- URL: {card['url'] or 'not available'}",
                f"- Raw IDs: `{json.dumps(card['raw_ids'], ensure_ascii=False, sort_keys=True)}`",
                "- Matched sections:",
            ]
        )
        for snippet in card["match_snippets"]:
            lines.append(f"  - {snippet}")

    lines.extend(["", "## Deterministic synthesis", ""])
    lines.extend(f"- {sentence}" for sentence in result["synthesis"]["sentences"])
    lines.extend(["", "## What this can answer", ""])
    lines.extend(f"- {item}" for item in result["synthesis"]["can_answer"])
    lines.extend(["", "## What this cannot answer", ""])
    lines.extend(f"- {item}" for item in result["synthesis"]["cannot_answer"])
    lines.extend(
        [
            "",
            "## Quality checks",
            "",
            f"- Overconcentrated sections: {'yes' if quality['overconcentrated'] else 'no'}",
            f"- Fewer documents than requested: {'yes' if quality['fewer_than_requested'] else 'no'}",
            f"- Non-citable evidence present: {'yes' if quality['non_citable_evidence'] else 'no'}",
            f"- Missing metadata cards: {len(quality['missing_metadata'])}",
            "",
            "## Suggested next Skills",
            "",
        ]
    )
    lines.extend(f"- `{skill_id}`" for skill_id in result["next_skills"])
    lines.extend(
        [
            "",
            "## Provenance and boundary",
            "",
            "This deliverable was derived deterministically from the saved normalized evidence artifact. It is a single-round evidence screen, not a systematic review, causal analysis, or corpus-wide completeness claim.",
            "",
        ]
    )
    return "\n".join(lines)


def _group_documents(items: Sequence[Any]) -> List[List[Mapping[str, Any]]]:
    grouped: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)
    for item in items:
        if isinstance(item, Mapping):
            grouped[stable_document_id(item)].append(item)
    groups = list(grouped.values())
    for group in groups:
        group.sort(key=lambda item: (-_score(item), _rank(item)))
    groups.sort(
        key=lambda group: (
            -_score(group[0]),
            _rank(group[0]),
            stable_document_id(group[0]),
        )
    )
    return groups


def _build_card(
    group: Sequence[Mapping[str, Any]], *, query: str, index: int
) -> Dict[str, Any]:
    representative = group[0]
    paper = _mapping(representative.get("paper"))
    news = _mapping(representative.get("news"))
    raw = _mapping(representative.get("raw"))
    raw_paper = _mapping(raw.get("paper"))
    title = str(
        raw_paper.get("title")
        or representative.get("title")
        or f"Evidence document {index}"
    )
    time_value = _time_value(representative)
    publisher = str(paper.get("publisher") or news.get("publisher") or "")
    section_ids = _unique(
        str(_mapping(item.get("paper")).get("section_id") or "") for item in group
    )
    raw_ids = {
        key: value
        for key, value in {
            "paper_id": paper.get("paper_id"),
            "section_ids": section_ids,
            "article_id": news.get("article_id"),
            "event_id": news.get("event_id"),
        }.items()
        if value not in (None, "", [])
    }
    snippets = _unique(_compact(str(item.get("summary") or "")) for item in group)
    snippets = snippets[:3]
    matched_terms = _matched_terms(query, group)
    if matched_terms:
        match_reason = "Shared query/evidence terms: " + ", ".join(matched_terms[:5])
    else:
        match_reason = f"Selected by source relevance score {_score(representative):.3f}."
    provenance = _mapping(representative.get("provenance"))
    return {
        "evidence_id": f"QE{index}",
        "document_id": stable_document_id(representative),
        "source": str(representative.get("source") or "unknown"),
        "title": title,
        "time": time_value,
        "publisher": publisher,
        "score": _score(representative),
        "match_snippets": snippets,
        "match_reason": match_reason,
        "url": _url_value(representative.get("url")),
        "raw_ids": raw_ids,
        "section_count": len(group),
        "provenance": {
            key: deepcopy(provenance[key])
            for key in (
                "provider",
                "logical_source",
                "source_version",
                "snapshot",
                "retrieved_at",
                "citable",
                "purpose",
            )
            if key in provenance
        },
    }


def _quality_summary(
    items: Sequence[Any],
    groups: Sequence[Sequence[Mapping[str, Any]]],
    cards: Sequence[Mapping[str, Any]],
    requested_top_k: int,
) -> Dict[str, Any]:
    maximum_sections = max((len(group) for group in groups), default=0)
    overconcentrated = len(items) >= 3 and maximum_sections / len(items) > 0.5
    missing_metadata = []
    for card in cards:
        missing = [
            field
            for field in ("time", "publisher", "url")
            if not card.get(field)
        ]
        if not card.get("raw_ids"):
            missing.append("raw_ids")
        if not card.get("match_snippets"):
            missing.append("match_snippets")
        if missing:
            missing_metadata.append(
                {"evidence_id": card["evidence_id"], "fields": missing}
            )
    non_citable = any(
        _mapping(card.get("provenance")).get("citable") is False for card in cards
    )
    return {
        "overconcentrated": overconcentrated,
        "maximum_sections_per_document": maximum_sections,
        "fewer_than_requested": len(cards) < requested_top_k,
        "missing_metadata": missing_metadata,
        "non_citable_evidence": non_citable,
    }


def _deterministic_synthesis(
    *,
    query: str,
    cards: Sequence[Mapping[str, Any]],
    item_count: int,
    document_count: int,
    quality: Mapping[str, Any],
) -> Dict[str, Any]:
    sentences = [
        f"The single-round search returned {item_count} evidence item(s), grouped into {document_count} source document(s)."
    ]
    if cards:
        sentences.append(
            f"The highest-ranked returned document is “{cards[0]['title']}” with source score {cards[0]['score']:.3f}."
        )
    else:
        sentences.append("No source document was available for an evidence card.")
    if quality["overconcentrated"]:
        sentences.append(
            "The returned sections are concentrated in one document, so section count must not be interpreted as document count."
        )
    else:
        sentences.append(
            "No single document contributed more than half of three or more returned evidence items."
        )
    if quality["non_citable_evidence"]:
        sentences.append(
            "At least one selected record is marked non-citable and is suitable only for software validation."
        )
    sentences.append(
        "This screen identifies the strongest returned records for the query but does not establish corpus-wide coverage, consensus, or causality."
    )
    return {
        "sentences": sentences[:5],
        "can_answer": [
            f"Which returned documents and sections most directly match “{query}”.",
            "Which identifiers, URLs, dates, publishers, and source provenance were preserved in the returned evidence.",
        ],
        "cannot_answer": [
            "Whether the returned set is complete or representative of the full literature or news corpus.",
            "Whether the evidence establishes scientific consensus, causal effects, or a long-term trend.",
        ],
    }


def _result_status(metadata: Mapping[str, Any], cards: Sequence[Mapping[str, Any]]) -> str:
    source_status = str(metadata.get("status") or "unknown")
    if source_status == "partial":
        return "partial_completion"
    if source_status == "error":
        return "internal_error"
    if not cards:
        return "insufficient_evidence"
    return "success"


def _source_mode_from_metadata(metadata: Mapping[str, Any]) -> str:
    source = str(metadata.get("source") or "")
    if source == "paper_wiki":
        return "papers"
    if source == "news_wiki":
        return "events"
    if source == "combined":
        return "combined"
    raise QuickEvidenceError(f"Cannot infer source mode from run source: {source!r}")


def _next_skills(source_mode: str, cards: Sequence[Mapping[str, Any]]) -> List[str]:
    if not cards:
        return []
    if source_mode == "events":
        return ["ocean-event-investigator", "ocean-claim-verifier"]
    if source_mode == "combined":
        return ["ocean-literature-review", "ocean-event-investigator", "ocean-claim-verifier"]
    return ["ocean-literature-review", "ocean-claim-verifier"]


def _matched_terms(query: str, group: Sequence[Mapping[str, Any]]) -> List[str]:
    normalized_query = query.casefold()
    text = " ".join(
        str(value)
        for item in group
        for value in (
            item.get("title") or "",
            item.get("summary") or "",
            " ".join(str(keyword) for keyword in item.get("keywords", [])),
        )
    ).casefold()
    candidates = [
        token
        for token in re.findall(r"[a-z0-9][a-z0-9-]{2,}", normalized_query)
        if token not in _ENGLISH_STOPWORDS
    ]
    cjk = "".join(re.findall(r"[\u4e00-\u9fff]", normalized_query))
    candidates.extend(cjk[index : index + 2] for index in range(max(0, len(cjk) - 1)))
    for item in group:
        for keyword in item.get("keywords", []):
            candidate = str(keyword).casefold().strip()
            if candidate and (candidate in normalized_query or normalized_query in candidate):
                candidates.append(candidate)
    return _unique(term for term in candidates if term and term in text)[:5]


def _time_value(item: Mapping[str, Any]) -> Any:
    paper = _mapping(item.get("paper"))
    publication = _mapping(paper.get("publication"))
    if publication.get("year") not in (None, ""):
        return publication["year"]
    news = _mapping(item.get("news"))
    event_date = _mapping(news.get("event_date"))
    published_at = _mapping(news.get("published_at"))
    return event_date.get("value") or published_at.get("value") or ""


def _record_artifacts(run_dir: Path, metadata: Dict[str, Any]) -> None:
    derived = [
        item
        for item in metadata.get("derived_artifacts", [])
        if not (
            item.get("kind") == "skill-deliverable"
            and item.get("skill_id") == QUICK_EVIDENCE_SKILL_ID
        )
    ]
    derived.append(
        {
            "kind": "skill-deliverable",
            "skill_id": QUICK_EVIDENCE_SKILL_ID,
            "mode": "deterministic",
            "files": [QUICK_EVIDENCE_FILE, QUICK_EVIDENCE_REPORT_FILE],
            "inputs": ["metadata.json", "request.json", "evidence.json"],
        }
    )
    metadata["derived_artifacts"] = derived
    metadata["updated_at"] = _utc_now_iso()
    metadata["artifact_files"] = sorted(
        path.name for path in run_dir.iterdir() if path.is_file()
    )
    _write_json_replace(run_dir / "metadata.json", metadata)


def _read_json_object(path: Path) -> Dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise QuickEvidenceError(f"Expected JSON object: {path}")
    return value


def _write_json_new(path: Path, value: Mapping[str, Any]) -> None:
    if path.exists():
        raise QuickEvidenceError(f"Refusing to overwrite existing file: {path}")
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_json_replace(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _score(item: Mapping[str, Any]) -> float:
    try:
        return float(item.get("score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _rank(item: Mapping[str, Any]) -> int:
    try:
        return int(item.get("rank") or 10**9)
    except (TypeError, ValueError):
        return 10**9


def _compact(value: str, limit: int = 400) -> str:
    value = " ".join(value.split())
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def _url_value(value: Any) -> str:
    value = str(value or "").strip()
    if value.startswith(("http://", "https://")):
        return value
    if value.lower().startswith("doi:"):
        return "https://doi.org/" + value[4:].strip()
    if value.startswith("10.") and "/" in value:
        return "https://doi.org/" + value
    return ""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def _unique(values: Iterable[str]) -> List[str]:
    result: List[str] = []
    seen = set()
    for value in values:
        value = str(value or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _md(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")
