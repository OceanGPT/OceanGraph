from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Sequence


PAPER_SOURCE = "paper_wiki"
NEWS_SOURCE = "news_wiki"
EVIDENCE_SCHEMA_VERSION = "2.0"


def normalize_evidence(response: Any, source: str) -> Dict[str, Any]:
    candidates = list(_candidate_items(response))
    items = [
        _normalize_item(item, rank=index + 1, source=source)
        for index, item in enumerate(candidates)
    ]
    return {"schema_version": EVIDENCE_SCHEMA_VERSION, "items": items}


def merge_evidence(*evidence_sets: Dict[str, Any]) -> Dict[str, Any]:
    merged: List[Dict[str, Any]] = []
    for evidence in evidence_sets:
        for item in evidence.get("items", []):
            merged.append(dict(item))
    merged.sort(key=_evidence_score, reverse=True)
    for index, item in enumerate(merged, start=1):
        item["rank"] = index
    return {"schema_version": EVIDENCE_SCHEMA_VERSION, "items": merged}


def _evidence_score(item: Dict[str, Any]) -> float:
    try:
        return float(item.get("score", 0.0))
    except (TypeError, ValueError):
        return 0.0


def _candidate_items(value: Any) -> Iterable[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in (
            "evidence",
            "items",
            "results",
            "data",
            "hits",
            "documents",
            "papers",
            "sections",
            "events",
            "news",
        ):
            nested = value.get(key)
            if isinstance(nested, list):
                return nested
            if isinstance(nested, dict):
                nested_items = list(_candidate_items(nested))
                if nested_items:
                    return nested_items
        return [value]
    return [value]


def _normalize_item(item: Any, *, rank: int, source: str) -> Dict[str, Any]:
    raw = item
    if not isinstance(item, dict):
        normalized = {
            "rank": rank,
            "source": source,
            "type": _fallback_type(source),
            "title": f"Evidence item {rank}",
            "summary": str(item) if item is not None else "",
            "score": 0.0,
            "url": "",
            "keywords": [],
            "graph_path": [],
            "raw": raw,
        }
        return normalized

    title = _title_for_item(item, rank)
    summary = _first_text(
        item,
        "summary",
        "abstract",
        "text",
        "content",
        "snippet",
        "description",
        "evidence",
    ) or _nested_text(item, ("section", "summary"), ("entity", "description"))
    score = _first_number(item, "score", "similarity", "relevance", "rank_score") or 0.0
    url = _first_text(item, "url", "link", "source_url", "doi_url") or _nested_text(
        item,
        ("paper", "doi"),
        ("paper", "id"),
        ("section", "id"),
        ("entity", "id"),
    )
    graph_path = item.get("graph_path") or item.get("path") or item.get("paths") or []
    if not isinstance(graph_path, list):
        graph_path = [graph_path]
    publication_year, publication_source = _publication_year_for_item(item, source)
    study_start_year, study_end_year, study_source = _study_period_for_item(item, source)
    event_date, event_date_source = _event_date_for_item(item, source)
    news_published_at, news_date_source = _news_published_at_for_item(item, source)
    publisher = _publisher_for_item(item)
    paper_id = (
        _first_text(item, "paper_id", "raw_id", "id")
        or _nested_text(item, ("paper", "id"))
    )
    section_id = _first_text(item, "section_id") or _nested_text(item, ("section", "id"))
    event_id = _first_text(item, "event_id") or _nested_text(item, ("event", "id"))
    if not event_id and _first_text(item, "id").lower().startswith("event_"):
        event_id = _first_text(item, "id")
    article_id = _first_text(item, "article_id", "news_id", "raw_id") or _nested_text(
        item,
        ("article", "id"),
    )
    if not article_id and _looks_like_news_article(item):
        article_id = _first_text(item, "id")
    keywords = _keywords_for_item(item)
    normalized: Dict[str, Any] = {
        "rank": rank,
        "source": source,
        "type": _infer_type(item, source),
        "title": str(title),
        "summary": str(summary or ""),
        "score": float(score),
        "url": str(url or ""),
        "keywords": keywords,
        "graph_path": graph_path,
        "raw": raw,
    }

    if source == PAPER_SOURCE:
        paper: Dict[str, Any] = {}
        if paper_id:
            paper["paper_id"] = paper_id
        if section_id:
            paper["section_id"] = section_id
        if publisher:
            paper["publisher"] = publisher
        if publication_year:
            paper["publication"] = {
                "year": publication_year,
                "provenance": publication_source,
            }
        if study_start_year or study_end_year:
            study_period: Dict[str, Any] = {"provenance": study_source}
            if study_start_year:
                study_period["start_year"] = study_start_year
            if study_end_year:
                study_period["end_year"] = study_end_year
            paper["study_period"] = study_period
        if paper:
            normalized["paper"] = paper

    if source == NEWS_SOURCE:
        news: Dict[str, Any] = {}
        if article_id:
            news["article_id"] = article_id
        if event_id:
            news["event_id"] = event_id
        if publisher:
            news["publisher"] = publisher
        if event_date:
            news["event_date"] = {
                "value": event_date,
                "provenance": event_date_source,
            }
        if news_published_at:
            news["published_at"] = {
                "value": news_published_at,
                "provenance": news_date_source,
            }
        if news:
            normalized["news"] = news

    return normalized


def _first_text(item: Dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = item.get(key)
        if value is None:
            continue
        if isinstance(value, (str, int, float)) and str(value).strip():
            return str(value).strip()
    return ""


def _nested_text(item: Dict[str, Any], *paths: tuple[str, str]) -> str:
    for parent, child in paths:
        nested = item.get(parent)
        if not isinstance(nested, dict):
            continue
        value = nested.get(child)
        if value is None:
            continue
        if isinstance(value, (str, int, float)) and str(value).strip():
            return str(value).strip()
    return ""


def _nested_value(item: Dict[str, Any], path: Sequence[str]) -> Any:
    current: Any = item
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _title_for_item(item: Dict[str, Any], rank: int) -> str:
    direct = _first_text(
        item,
        "title",
        "name",
        "paper_title",
        "event_title",
        "section_title",
        "heading",
        "label",
    )
    if direct:
        return direct
    paper_title = _nested_text(item, ("paper", "title"))
    section_title = _nested_text(item, ("section", "title"), ("entity", "name"))
    if paper_title and section_title:
        return f"{paper_title} - {section_title}"
    return section_title or paper_title or f"Evidence item {rank}"


def _first_number(item: Dict[str, Any], *keys: str) -> float:
    for key in keys:
        value = item.get(key)
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return 0.0


def _publication_year_for_item(item: Dict[str, Any], source: str) -> tuple[Any, str]:
    paths = (
        ("publication_year",),
        ("published_year",),
        ("paper", "publication_year"),
        ("paper", "published_year"),
        ("paper", "year"),
    )
    if source == PAPER_SOURCE:
        paths = paths + (("year",),)
    for path in paths:
        year = _clean_year(_nested_value(item, path))
        if year is not None:
            return year, "raw." + ".".join(path)
    return None, ""


def _study_period_for_item(item: Dict[str, Any], source: str) -> tuple[Any, Any, str]:
    if source != PAPER_SOURCE:
        return None, None, ""
    start_paths = (
        ("study_start_year",),
        ("research_start_year",),
        ("paper", "study_start_year"),
        ("paper", "research_start_year"),
        ("section", "study_start_year"),
    )
    end_paths = (
        ("study_end_year",),
        ("research_end_year",),
        ("paper", "study_end_year"),
        ("paper", "research_end_year"),
        ("section", "study_end_year"),
    )
    start, start_path = _first_year_at_paths(item, start_paths)
    end, end_path = _first_year_at_paths(item, end_paths)
    if start is not None or end is not None:
        sources = [path for path in (start_path, end_path) if path]
        return start, end, "raw." + "+raw.".join(sources)

    text = " ".join(
        value
        for value in (
            _title_for_item(item, 0),
            _first_text(item, "summary", "abstract", "text", "content", "description"),
            _nested_text(item, ("section", "summary"), ("entity", "description")),
        )
        if value
    )
    period = _extract_year_range(text)
    if period:
        return period[0], period[1], "text_inferred"
    return None, None, ""


def _event_date_for_item(item: Dict[str, Any], source: str) -> tuple[str, str]:
    if source != NEWS_SOURCE:
        return "", ""
    paths = (
        ("event_date",),
        ("event_start_date",),
        ("occurred_at",),
        ("occurrence_date",),
        ("event", "event_date"),
        ("event", "date"),
        ("event", "start_date"),
        ("event", "occurred_at"),
    )
    value, path = _first_time_at_paths(item, paths)
    return (value, "raw." + path) if value else ("", "")


def _news_published_at_for_item(item: Dict[str, Any], source: str) -> tuple[str, str]:
    if source != NEWS_SOURCE:
        return "", ""
    paths = (
        ("news_published_at",),
        ("published_at",),
        ("published_date",),
        ("publication_date",),
        ("article", "published_at"),
        ("article", "publication_date"),
        ("article", "date"),
        ("date",),
    )
    value, path = _first_time_at_paths(item, paths)
    if not value:
        return "", ""
    source_label = "raw." + path
    if path == "date":
        source_label += " (assumed news publication time)"
    return value, source_label


def _first_year_at_paths(
    item: Dict[str, Any],
    paths: Sequence[Sequence[str]],
) -> tuple[Any, str]:
    for path in paths:
        year = _clean_year(_nested_value(item, path))
        if year is not None:
            return year, ".".join(path)
    return None, ""


def _first_time_at_paths(
    item: Dict[str, Any],
    paths: Sequence[Sequence[str]],
) -> tuple[str, str]:
    for path in paths:
        value = _nested_value(item, path)
        if isinstance(value, (str, int, float)) and str(value).strip():
            return str(value).strip(), ".".join(path)
    return "", ""


def _extract_year_range(text: str) -> Any:
    match = re.search(
        r"\b((?:18|19|20)\d{2})\s*(?:-|–|—|to|through)\s*((?:18|19|20)?\d{2})\b",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    start = int(match.group(1))
    end_text = match.group(2)
    if len(end_text) == 2:
        end = (start // 100) * 100 + int(end_text)
    else:
        end = int(end_text)
    if end < start or end - start > 200:
        return None
    return start, end


def _publisher_for_item(item: Dict[str, Any]) -> str:
    direct = _first_text(
        item,
        "publisher",
        "news_source",
        "source_name",
        "journal",
        "venue",
        "provider",
        "outlet",
    )
    if direct:
        return direct
    for path in (
        ("paper", "publisher"),
        ("paper", "journal"),
        ("paper", "venue"),
        ("source", "name"),
        ("article", "source"),
        ("article", "publisher"),
        ("event", "source"),
    ):
        value = _nested_value(item, path)
        if isinstance(value, dict):
            value = value.get("name") or value.get("title")
        if isinstance(value, (str, int, float)) and str(value).strip():
            return str(value).strip()
    return ""


def _keywords_for_item(item: Dict[str, Any]) -> List[str]:
    values = [
        item.get("keywords"),
        item.get("concepts"),
        item.get("tags"),
        _nested_value(item, ("section", "keywords")),
        _nested_value(item, ("paper", "keywords")),
        _nested_value(item, ("event", "keywords")),
        _nested_value(item, ("entity", "keywords")),
    ]
    keywords: List[str] = []
    seen = set()
    for value in values:
        for keyword in _normalize_keywords(value):
            key = keyword.lower()
            if key in seen:
                continue
            seen.add(key)
            keywords.append(keyword)
    return keywords


def _normalize_keywords(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, dict):
        value = value.get("name") or value.get("label") or value.get("title") or value.get("keyword") or value.get("term")
    if isinstance(value, (list, tuple, set)):
        keywords: List[str] = []
        for item in value:
            keywords.extend(_normalize_keywords(item))
        return keywords
    if isinstance(value, (str, int, float)):
        text = str(value).strip()
        if not text:
            return []
        parts = re.split(r"[,;|]+", text)
        if len(parts) == 1:
            return [text]
        return [part.strip() for part in parts if part.strip()]
    return []


def _clean_year(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    match = re.search(r"\b(?:18|19|20)\d{2}\b", text)
    if not match:
        return None
    return int(match.group(0))


def _infer_type(item: Dict[str, Any], source: str) -> str:
    explicit = _first_text(item, "type", "node_type", "category", "label")
    if explicit:
        return explicit
    if source == NEWS_SOURCE:
        if _looks_like_news_article(item):
            return "news_article"
        return "news_event"
    title_like = " ".join(str(item.get(key, "")) for key in item.keys()).lower()
    if "section" in title_like:
        return "paper_section"
    if "paper" in title_like:
        return "paper"
    return _fallback_type(source)


def _looks_like_news_article(item: Dict[str, Any]) -> bool:
    if _first_text(item, "article_id", "news_id", "raw_id"):
        return True
    if isinstance(item.get("article"), dict):
        return True
    item_id = _first_text(item, "id").lower()
    if item_id.startswith(("news_", "article_")):
        return True
    url = _first_text(item, "url", "link", "source_url")
    article_context = _first_text(
        item,
        "news_source",
        "publisher",
        "outlet",
        "published_at",
        "published_date",
        "publication_date",
        "date",
    )
    return bool(url and article_context)


def _fallback_type(source: str) -> str:
    if source == NEWS_SOURCE:
        return "news_event"
    if source == PAPER_SOURCE:
        return "paper_section"
    return "kg_fact"
