from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Tuple


def render_summary(
    *,
    metadata: Dict[str, Any],
    request: Dict[str, Any],
    evidence: Dict[str, Any],
) -> str:
    items = evidence.get("items", [])
    lines = [
        "# OceanGraph Run Summary",
        "",
        f"- command: `{metadata.get('command', '')}`",
        f"- query: {metadata.get('query', '')}",
        f"- source: {metadata.get('source', '')}",
        f"- status: {metadata.get('status', '')}",
        f"- endpoint: `{metadata.get('endpoint', '')}`",
        f"- created_at: {metadata.get('created_at', '')}",
        f"- duration_seconds: {metadata.get('duration_seconds', '')}",
        "",
        "## Top Evidence Items",
        "",
    ]
    if not items:
        lines.append("No normalized evidence items were found.")
    else:
        for item in items[:10]:
            lines.extend(_render_item(item))
    lines.extend(
        [
            "",
            "## Artifact Files",
            "",
        ]
    )
    for artifact in metadata.get("artifact_files", []):
        lines.append(f"- `{artifact}`")
    lines.extend(
        [
            "",
            "## Request",
            "",
            f"- method: `{request.get('method', '')}`",
            f"- endpoint: `{request.get('endpoint', '')}`",
        ]
    )
    return "\n".join(lines) + "\n"


def render_workflow_report(
    *,
    report_type: str,
    metadata: Dict[str, Any],
    evidence: Dict[str, Any],
    response: Any = None,
    synthesis: Any = None,
    synthesis_error: str = "",
) -> str:
    items = evidence.get("items", [])
    if report_type == "literature":
        lines = _render_literature_report(
            metadata,
            items,
            synthesis=synthesis,
            synthesis_error=synthesis_error,
        )
    elif report_type == "event":
        lines = _render_event_report(
            metadata,
            items,
            synthesis=synthesis,
            synthesis_error=synthesis_error,
        )
    elif report_type == "concept":
        lines = _render_concept_report(
            metadata,
            items,
            response=response,
            synthesis=synthesis,
            synthesis_error=synthesis_error,
        )
    elif report_type == "paper-news":
        lines = _render_paper_news_report(metadata, items)
    elif report_type == "trend":
        lines = _render_trend_report(
            metadata,
            items,
            synthesis=synthesis,
            synthesis_error=synthesis_error,
        )
    else:
        lines = _render_generic_workflow_report(report_type, metadata, items)
    return "\n".join(lines) + "\n"


def _render_literature_report(
    metadata: Dict[str, Any],
    items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
    synthesis_error: str = "",
) -> List[str]:
    paper_items = _paper_items(items) or items
    has_synthesis = isinstance(synthesis, dict) and bool(synthesis)
    lines = _literature_report_header(metadata)
    lines.extend(
        [
            "## Executive Summary",
            "",
        ]
    )
    lines.extend(_literature_executive_summary(metadata, paper_items, items, synthesis=synthesis))
    lines.extend(
        [
            "",
            "## Research Question",
            "",
            f"- Original query: {_question_text(metadata.get('query', ''))}",
            "- Report focus: paper/wiki evidence, with evidence sections shown when available.",
            "- Report boundary: findings are grounded in the saved run artifacts, not a full-corpus literature review.",
            "",
        ]
    )
    lines.extend(["## Evidence Coverage", ""])
    lines.extend(_literature_coverage_lines(paper_items, items))
    lines.extend(["", "## Core Findings", ""])
    lines.extend(_literature_core_finding_lines(paper_items, synthesis=synthesis))
    lines.extend(["", "## Key Papers and Evidence Sections", ""])
    lines.extend(_literature_key_paper_lines(paper_items))
    lines.extend(
        [
            "",
            "## Mechanisms, Variables, and Measurements",
            "",
        ]
    )
    lines.extend(_literature_term_category_lines(paper_items))
    lines.extend(["", "## Agreements, Differences, and Tensions", ""])
    lines.extend(_literature_agreement_lines(paper_items, synthesis=synthesis))
    lines.extend(["", "## Limitations and Evidence Gaps", ""])
    lines.extend(_literature_limitation_lines(paper_items, items, synthesis=synthesis))
    lines.extend(_literature_evidence_table_section(paper_items))
    lines.extend(
        _literature_provenance_and_caveats(
            metadata,
            has_synthesis=has_synthesis,
            synthesis_error=synthesis_error,
        )
    )
    return lines


def _render_event_report(
    metadata: Dict[str, Any],
    items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
    synthesis_error: str = "",
) -> List[str]:
    news_items = _news_items(items) or items
    has_synthesis = isinstance(synthesis, dict) and bool(synthesis)
    lines = _event_report_header(metadata)
    lines.extend(["## Executive Summary", ""])
    lines.extend(_event_executive_summary_lines(metadata, news_items, items, synthesis=synthesis))
    lines.extend(["", "## Event Question", ""])
    lines.extend(_event_question_lines(metadata))
    lines.extend(["", "## Event Coverage", ""])
    lines.extend(_event_coverage_lines(news_items, items))
    lines.extend(["", "## Event Clusters", ""])
    lines.extend(_event_cluster_lines(news_items))
    lines.extend(["", "## Key Event Findings", ""])
    lines.extend(_event_finding_lines(news_items, synthesis=synthesis))
    lines.extend(["", "## Timeline and Time Semantics", ""])
    lines.extend(_event_timeline_lines(news_items))
    lines.extend(["", "## Source Articles", ""])
    lines.extend(_event_article_lines(news_items))
    lines.extend(["", "## Reported Impacts", ""])
    lines.extend(_event_impact_lines(news_items, synthesis=synthesis))
    lines.extend(["", "## Agreements, Differences, and Uncertainties", ""])
    lines.extend(_event_agreement_lines(news_items, synthesis=synthesis))
    lines.extend(["", "## Suggested Follow-up Searches", ""])
    lines.extend(_event_follow_up_lines(news_items, synthesis=synthesis))
    if not items:
        lines.extend(_empty_event_guidance())
    lines.extend(_event_evidence_table_section(news_items))
    lines.extend(
        _event_provenance_and_caveats(
            metadata,
            has_synthesis=has_synthesis,
            synthesis_error=synthesis_error,
        )
    )
    return lines


def _event_report_header(metadata: Dict[str, Any]) -> List[str]:
    query = _plain_query_text(metadata.get("query", ""))
    title = f"Event Report: {query}" if query else "Event Report"
    return [f"# {title}", ""]


def _event_executive_summary_lines(
    metadata: Dict[str, Any],
    news_items: List[Dict[str, Any]],
    all_items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    executive = synthesis.get("executive_summary") if isinstance(synthesis, dict) else []
    if executive:
        lines = [f"- {item}" for item in executive]
        lines.append(f"- Evidence base: {len(news_items)} news/wiki article item(s) out of {len(all_items)} total normalized item(s).")
        return lines
    if not news_items:
        return [
            f"- Topic: {_plain_query_text(metadata.get('query', ''))}" if metadata.get("query") else "- Topic: not recorded in metadata.",
            "- No news/wiki event evidence was normalized for this run.",
        ]
    event_ids = sorted({event_id for item in news_items if (event_id := _item_event_id(item))})
    publishers = _count_publishers(news_items)
    terms = _event_terms(news_items, limit=5)
    lines = [
        f"- Topic: {_plain_query_text(metadata.get('query', ''))}" if metadata.get("query") else "- Topic: not recorded in metadata.",
        f"- Evidence available: {len(news_items)} news/wiki article item(s) out of {len(all_items)} total normalized item(s).",
        f"- Event clusters: {len(event_ids) if event_ids else 'not available from saved event_id fields'}.",
        f"- Publisher mix: {_format_counts(publishers) if publishers else 'not available'}.",
    ]
    if terms:
        lines.append("- Recurring event-linked terms: " + ", ".join(f"`{term}`" for term in terms) + ".")
    else:
        lines.append("- Recurring event-linked terms: none extracted from saved evidence.")
    lines.append("- Coverage note: treat this as source-backed event reading notes; verify original articles before public use.")
    return lines


def _event_question_lines(metadata: Dict[str, Any]) -> List[str]:
    lines = [
        f"- Original query: {_plain_query_text(metadata.get('query', ''))}",
        "- Report focus: news/wiki event evidence and source articles.",
        "- Boundary: this is not a statistical trend report and does not verify causal claims beyond saved evidence.",
    ]
    invocation = metadata.get("invocation")
    parameters = invocation.get("parameters") if isinstance(invocation, dict) else {}
    if isinstance(parameters, dict):
        for key in ("time_range", "start_date", "end_date", "types"):
            value = parameters.get(key)
            if value:
                lines.append(f"- {key}: `{value}`")
    return lines


def _event_coverage_lines(
    news_items: List[Dict[str, Any]],
    all_items: List[Dict[str, Any]],
) -> List[str]:
    event_ids = sorted({event_id for item in news_items if (event_id := _item_event_id(item))})
    event_dates = sorted({date for item in news_items if (date := _item_event_date(item)[0])})
    published_at = sorted({date for item in news_items if (date := _item_news_published_at(item)[0])})
    lines = [
        f"- News article items: {len(news_items)}",
        f"- Event clusters with `event_id`: {len(event_ids) if event_ids else 'not available'}",
        f"- Publishers: {_format_names(_count_publishers(news_items)) if news_items else 'not available'}",
        f"- Event date: {', '.join(event_dates) if event_dates else 'not available'}",
        f"- Article publication dates: {_format_date_list(published_at) if published_at else 'not available'}",
    ]
    non_news_count = len(all_items) - len(news_items)
    if non_news_count > 0:
        lines.append(f"- Non-news evidence items not used as event body: {non_news_count}")
    return lines


def _event_cluster_lines(items: List[Dict[str, Any]]) -> List[str]:
    if not items:
        return ["No news/wiki event evidence is available for clustering."]
    clusters, unclustered = _event_clusters(items)
    lines: List[str] = []
    if not clusters:
        lines.append("No stable `event_id` was found; this report is organized by source articles.")
    for event_id, cluster_items in clusters:
        lines.append(f"### Event Cluster `{event_id}`")
        lines.append("")
        lines.append("- Articles: " + ", ".join(f"`{_event_evidence_id(items, item)}`" for item in cluster_items))
        publishers = _count_publishers(cluster_items)
        if publishers:
            lines.append(f"- Publishers: {_format_names(publishers)}")
        event_dates = sorted({date for item in cluster_items if (date := _item_event_date(item)[0])})
        published = sorted({date for item in cluster_items if (date := _item_news_published_at(item)[0])})
        lines.append(f"- Event date: {', '.join(event_dates) if event_dates else 'not explicitly available'}")
        lines.append(f"- Article publication window: {_format_time_window(published) if published else 'not available'}")
        lines.append("")
    if unclustered:
        lines.append("### Articles Without Stable Event ID")
        lines.append("")
        for item in unclustered[:10]:
            lines.append(f"- `{_event_evidence_id(items, item)}`: {item.get('title') or 'Untitled article evidence'}")
    return lines


def _event_finding_lines(
    items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    findings = synthesis.get("key_event_findings") if isinstance(synthesis, dict) else []
    if findings:
        lines: List[str] = []
        for index, finding in enumerate(findings, start=1):
            statement = str(finding.get("finding") or "").strip()
            if not statement:
                continue
            evidence_ids = ", ".join(f"`{item}`" for item in finding.get("supporting_evidence_ids", []))
            lines.append(f"### Finding {index}. {statement}")
            lines.append("")
            lines.append(f"- Supporting evidence: {evidence_ids or 'not specified'}")
            if finding.get("caveat"):
                lines.append(f"- Caveat: {finding.get('caveat')}")
            lines.append("")
        if lines:
            return lines
    if not items:
        return ["No event evidence is available for finding signals."]
    shared_terms = _shared_terms(items, min_count=2, limit=6)
    lines: List[str] = []
    if shared_terms:
        lines.append("These are deterministic evidence signals, not LLM-generated event conclusions.")
        lines.append("")
        for index, term in enumerate(shared_terms, start=1):
            linked = [item for item in items if term in _item_keyword_set(item)]
            lines.append(f"### Finding Signal {index}. `{term}` recurs across saved event evidence")
            lines.append("")
            lines.append("- Supporting evidence: " + ", ".join(f"`{_event_evidence_id(items, item)}`" for item in linked[:6]))
            lines.append("- Caveat: recurrence in retrieved articles is a reading signal, not proof of event causality or severity.")
            lines.append("")
    else:
        lines.append("No repeated structured keyword appears across multiple event evidence items. Read the source article cards directly.")
    return lines


def _event_timeline_lines(items: List[Dict[str, Any]]) -> List[str]:
    lines: List[str] = []
    event_dates: List[Tuple[str, Dict[str, Any], str]] = []
    publication_dates: List[Tuple[str, Dict[str, Any], str]] = []
    contextual_mentions: List[Tuple[str, Dict[str, Any]]] = []
    for item in items:
        used_years = set()
        event_date, event_source = _item_event_date(item)
        if event_date:
            event_dates.append((event_date, item, event_source or "structured"))
            used_years.update(_extract_years(event_date))
        published_at, published_source = _item_news_published_at(item)
        if published_at:
            publication_dates.append((published_at, item, published_source or "structured"))
            used_years.update(_extract_years(published_at))
        text = " ".join(str(part) for part in (item.get("title"), item.get("summary")) if part)
        for mention in _extract_contextual_time_mentions(text):
            if any(year not in used_years for year in _extract_years(mention)):
                contextual_mentions.append((mention, item))
    if event_dates:
        event_values = ", ".join(f"{date} (`{_event_evidence_id(items, item)}`)" for date, item, _ in event_dates)
        lines.append(f"- Event date: {event_values}")
    else:
        lines.append("- Event date: not available in normalized evidence.")
    if publication_dates:
        lines.append("- Article publication times:")
        for date, item, source in publication_dates:
            lines.append(f"  - `{_event_evidence_id(items, item)}`: {date} ({source})")
    else:
        lines.append("- Article publication times: not available.")
    if contextual_mentions:
        lines.append("- Contextual time mentions:")
        for mention, item in _unique_contextual_mentions(contextual_mentions):
            lines.append(f"  - `{_event_evidence_id(items, item)}` mentions {mention}.")
    else:
        lines.append("- Contextual time mentions: none extracted from article titles or summaries.")
    lines.append("- Caveat: article publication time is not event occurrence time.")
    return lines


def _event_article_lines(items: List[Dict[str, Any]]) -> List[str]:
    if not items:
        return ["No news/wiki source articles are available."]
    lines: List[str] = []
    for index, item in enumerate(items[:12], start=1):
        evidence_id = f"E{index}"
        lines.append(f"### {evidence_id}. {item.get('title') or 'Untitled article evidence'}")
        lines.append("")
        publisher = _item_publisher(item)
        if publisher:
            lines.append(f"- Publisher: {publisher}")
        event_id = _item_event_id(item)
        if event_id:
            lines.append(f"- Event cluster: `{event_id}`")
        event_date, event_source = _item_event_date(item)
        if event_date:
            lines.append(f"- Event date: {event_date} ({event_source or 'structured'})")
        published_at, published_source = _item_news_published_at(item)
        if published_at:
            lines.append(f"- Published at: {published_at} ({published_source or 'structured'})")
        keywords = _item_keywords(item)
        if keywords:
            lines.append("- Related terms: " + ", ".join(f"`{keyword}`" for keyword in keywords[:8]))
        if item.get("summary"):
            lines.append(f"- Article evidence: {_full_text(item.get('summary'))}")
        if item.get("url"):
            lines.append(f"- URL: {item.get('url')}")
        article_id = _item_raw_id(item)
        if article_id:
            lines.append(f"- Source IDs: article=`{article_id}`")
        lines.append("")
    return lines


def _event_impact_lines(
    items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    impacts = synthesis.get("reported_impacts") if isinstance(synthesis, dict) else []
    if impacts:
        lines: List[str] = []
        for impact in impacts:
            text = str(impact.get("impact") or "").strip()
            if not text:
                continue
            evidence_ids = ", ".join(f"`{item}`" for item in impact.get("supporting_evidence_ids", []))
            lines.append(f"- {text}")
            lines.append(f"  - Supporting evidence: {evidence_ids or 'not specified'}")
            if impact.get("caveat"):
                lines.append(f"  - Caveat: {impact.get('caveat')}")
        if lines:
            return lines
    if not items:
        return ["No reported impact statements are available because no event evidence was normalized."]
    impact_words = ("impact", "affect", "damage", "risk", "loss", "bleaching", "mortality", "warming", "heatwave", "decline", "stress", "closure")
    lines = []
    for item in items[:10]:
        text = _summary_text(item)
        if any(word in text.lower() for word in impact_words):
            lines.append(f"- `{_event_evidence_id(items, item)}` **{item.get('title') or 'Evidence item'}**: {_full_text(text)}")
    return lines or ["No clear impact sentence was extracted; inspect `response.json` and source articles for full event context."]


def _event_agreement_lines(
    items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    if not items:
        return ["No event evidence is available for agreement, difference, or uncertainty signals."]
    adu = synthesis.get("agreements_differences_uncertainties") if isinstance(synthesis, dict) else {}
    shared = _shared_terms(items, min_count=2, limit=8)
    lines: List[str] = ["### Agreements", ""]
    agreements = adu.get("agreements") if isinstance(adu, dict) else []
    if agreements:
        lines.extend(f"- {value}" for value in agreements)
    elif shared:
        lines.append("- Repeated terms across source articles include " + ", ".join(f"`{term}`" for term in shared) + ".")
    else:
        lines.append("- No structured keyword is repeated across multiple source articles.")
    lines.extend(["", "### Differences", ""])
    differences = adu.get("differences") if isinstance(adu, dict) else []
    if differences:
        lines.extend(f"- {value}" for value in differences)
    else:
        _event_difference_fallback_lines(items, lines)
    lines.extend(["", "### Uncertainties", ""])
    uncertainties = adu.get("uncertainties") if isinstance(adu, dict) else []
    if uncertainties:
        lines.extend(f"- {value}" for value in uncertainties)
    else:
        _event_uncertainty_fallback_lines(items, lines)
    return lines


def _event_difference_fallback_lines(items: List[Dict[str, Any]], lines: List[str]) -> None:
    event_ids = sorted({event_id for item in items if (event_id := _item_event_id(item))})
    if len(event_ids) > 1:
        lines.append(f"- The saved evidence contains multiple event clusters: {', '.join(f'`{event_id}`' for event_id in event_ids)}.")
    else:
        lines.append("- No substantive difference between article claims was identified from the saved evidence.")


def _event_uncertainty_fallback_lines(items: List[Dict[str, Any]], lines: List[str]) -> None:
    if not any(_item_event_date(item)[0] for item in items):
        lines.append("- Explicit event dates are missing from normalized evidence.")
    if any(not item.get("url") for item in items):
        lines.append("- Some article evidence items do not have a URL.")
    lines.append("- The report does not infer causality, affected area, or severity unless saved article evidence states it.")


def _event_follow_up_lines(
    items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    follow_up = synthesis.get("follow_up_questions") if isinstance(synthesis, dict) else []
    if follow_up:
        return [f"- {item}" for item in follow_up]
    lines = [
        "- Search for updated reporting on the event status and recovery signals.",
        "- Search for comparisons with previous related events.",
        "- Search for management responses, conservation actions, and affected locations.",
    ]
    if not any(_item_event_date(item)[0] for item in items):
        lines.append("- Search original articles or event-detail APIs for explicit event occurrence dates.")
    if not any(_item_event_id(item) for item in items):
        lines.append("- Re-run or inspect `response.json` if event clustering is important; no stable `event_id` was normalized.")
    lines.append("- Compare with paper evidence using `report paper-news` only as a reading bridge, not as proof of causal alignment.")
    return lines


def _event_evidence_table_section(items: List[Dict[str, Any]]) -> List[str]:
    lines = [
        "",
        "## Evidence Index",
        "",
        "Compact index for scanning and downstream agents. Full article summaries are in `Source Articles` above.",
        "",
        "| Evidence ID | Article | Publisher | Published At | Score | Source Link |",
        "|---|---|---|---|---:|---|",
    ]
    if not items:
        lines.append("| - | No news/wiki evidence | - | - | - | - |")
        return lines
    for index, item in enumerate(items[:20], start=1):
        published_at, _ = _item_news_published_at(item)
        lines.append(
            "| {evidence_id} | {title} | {publisher} | {published_at} | {score} | {url} |".format(
                evidence_id=f"E{index}",
                title=_escape_table(item.get("title", "")),
                publisher=_escape_table(_item_publisher(item)),
                published_at=_escape_table(published_at),
                score=_format_score(item.get("score")),
                url=_escape_table(item.get("url", "")),
            )
        )
    return lines


def _event_provenance_and_caveats(
    metadata: Dict[str, Any],
    *,
    has_synthesis: bool = False,
    synthesis_error: str = "",
) -> List[str]:
    synthesis_line = (
        "- Synthesis artifact: generated with the configured LLM and stored in `synthesis-event.json`."
        if has_synthesis
        else "- Synthesis artifact: not generated; report uses deterministic event evidence organization."
    )
    if synthesis_error:
        synthesis_line = f"- Synthesis artifact: attempted but unavailable ({synthesis_error})."
    return [
        "",
        "## Provenance and Caveats",
        "",
        f"- Run ID: `{metadata.get('run_id', '')}`",
        "- Generated from saved local artifacts: `metadata.json`, `evidence.json`, and `response.json` when available.",
        f"- Generation mode: {'LLM-assisted synthesis plus deterministic event metadata organization' if has_synthesis else 'deterministic event evidence organization'}.",
        synthesis_line,
        "- The report does not call the OceanGraph API again unless the report command was started with `--query`.",
        "- A news article is evidence about an event; it is not identical to the event itself.",
        "- `news_published_at` is article publication time and is not treated as `event_date`.",
        "- Search scores are backend relevance signals, not source credibility or event severity.",
        "- Verify original articles before formal citation, public communication, or operational use.",
    ]


def _event_clusters(items: List[Dict[str, Any]]) -> Tuple[List[Tuple[str, List[Dict[str, Any]]]], List[Dict[str, Any]]]:
    clusters_by_id: Dict[str, List[Dict[str, Any]]] = {}
    unclustered: List[Dict[str, Any]] = []
    for item in items:
        event_id = _item_event_id(item)
        if event_id:
            clusters_by_id.setdefault(event_id, []).append(item)
        else:
            unclustered.append(item)
    clusters = sorted(
        clusters_by_id.items(),
        key=lambda row: (-len(row[1]), row[0]),
    )
    return clusters, unclustered


def _event_evidence_id(items: List[Dict[str, Any]], item: Dict[str, Any]) -> str:
    for index, candidate in enumerate(items, start=1):
        if candidate is item:
            return f"E{index}"
    rank = item.get("rank")
    return f"E{rank}" if rank not in (None, "") else "E?"


def _count_publishers(items: List[Dict[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for item in items:
        publisher = _item_publisher(item)
        if publisher:
            counts[publisher] = counts.get(publisher, 0) + 1
    return counts


def _cluster_summary(items: List[Dict[str, Any]]) -> str:
    summaries = [str(item.get("summary") or "").strip() for item in items if item.get("summary")]
    if summaries:
        return summaries[0]
    titles = [str(item.get("title") or "").strip() for item in items if item.get("title")]
    return "; ".join(titles[:3])


def _shared_terms(
    items: List[Dict[str, Any]],
    *,
    min_count: int,
    limit: int,
) -> List[str]:
    counts = Counter(
        term
        for item in items
        for term in _item_keyword_set(item)
        if len(term.strip()) >= 3 and term not in _event_generic_terms()
    )
    return [term for term, count in counts.most_common(limit) if count >= min_count]


def _event_terms(items: List[Dict[str, Any]], *, limit: int) -> List[str]:
    terms = [term for term in _keywords(items, limit=limit * 3) if term not in _event_generic_terms()]
    return terms[:limit]


def _event_generic_terms() -> set[str]:
    return {
        "article",
        "articles",
        "event",
        "events",
        "news",
        "recent",
        "report",
        "reported",
        "reports",
        "say",
        "says",
        "scientist",
        "scientists",
        "source",
        "sources",
        "world",
    }


def _event_timeline_group(
    heading: str,
    signals: List[Tuple[str, Dict[str, Any], str]],
    empty: str,
    all_items: List[Dict[str, Any]],
) -> List[str]:
    lines = [f"### {heading}", ""]
    if not signals:
        lines.extend([empty, ""])
        return lines
    seen = set()
    for value, item, basis in sorted(signals, key=lambda row: row[0])[:12]:
        key = (value, item.get("title"))
        if key in seen:
            continue
        seen.add(key)
        lines.append(
            f"- **{value}**: `{_event_evidence_id(all_items, item)}` "
            f"{item.get('title') or 'Untitled article evidence'} ({basis})"
        )
    lines.append("")
    return lines


def _event_contextual_year_lines(
    contextual_years: List[Tuple[str, Dict[str, Any]]],
    all_items: List[Dict[str, Any]],
) -> List[str]:
    lines = ["### Contextual Years Mentioned", ""]
    if not contextual_years:
        lines.extend(["No additional year mentions were extracted from titles or summaries.", ""])
        return lines
    seen = set()
    for year, item in sorted(contextual_years, key=lambda row: row[0])[:12]:
        key = (year, item.get("title"))
        if key in seen:
            continue
        seen.add(key)
        lines.append(
            f"- **{year}**: `{_event_evidence_id(all_items, item)}` "
            f"{item.get('title') or 'Untitled article evidence'} (text mention)"
        )
    lines.append("")
    return lines


def _render_concept_report(
    metadata: Dict[str, Any],
    items: List[Dict[str, Any]],
    *,
    response: Any = None,
    synthesis: Any = None,
    synthesis_error: str = "",
) -> List[str]:
    paper_items = _paper_items(items)
    news_items = _news_items(items)
    has_synthesis = isinstance(synthesis, dict) and bool(synthesis)
    lines = _concept_report_header(metadata)
    lines.extend(["## Concept Snapshot", ""])
    lines.extend(
        _concept_snapshot_lines(
            metadata,
            items,
            paper_items,
            news_items,
            response=response,
            synthesis=synthesis,
        )
    )
    lines.extend(["", "## Working Definition", ""])
    lines.extend(_concept_definition_lines(metadata, items, response=response, synthesis=synthesis))
    lines.extend(["", "## Related Entities and Knowledge-Graph Relations", ""])
    lines.extend(_concept_relation_lines(response=response, synthesis=synthesis))
    lines.extend(["", "## Scientific Evidence", ""])
    lines.extend(_concept_paper_lines(paper_items, synthesis=synthesis))
    lines.extend(["", "## Recent Events and Public Signals", ""])
    lines.extend(_concept_news_lines(news_items, synthesis=synthesis))
    lines.extend(["", "## Follow-up Search Paths", ""])
    lines.extend(_concept_follow_up_lines(metadata, items, paper_items, news_items, response=response, synthesis=synthesis))
    lines.extend(_concept_source_index_section(paper_items, news_items))
    lines.extend(
        _concept_provenance_and_caveats(
            metadata,
            response=response,
            has_synthesis=has_synthesis,
            synthesis_error=synthesis_error,
        )
    )
    return lines


def _render_paper_news_report(metadata: Dict[str, Any], items: List[Dict[str, Any]]) -> List[str]:
    paper_items = _paper_items(items)
    news_items = _news_items(items)
    lines = _report_header("paper-news", metadata, items)
    lines.extend(
        [
            "## Research/News Bridge",
            "",
            "This report keeps paper/wiki evidence and news/wiki evidence visible as separate pools, then suggests weak alignments through shared terms. It does not claim causal links unless the saved evidence states them.",
            "",
            "## Paper Evidence",
            "",
        ]
    )
    lines.extend(_evidence_cards(paper_items, empty="No paper/wiki evidence items are available."))
    lines.extend(["", "## News / Event Evidence", ""])
    lines.extend(_evidence_cards(news_items, empty="No news/wiki evidence items are available."))
    lines.extend(["", "## Possible Shared-Term Alignments", ""])
    lines.extend(_alignment_lines(paper_items, news_items))
    lines.extend(["", "## Gaps", ""])
    if not paper_items:
        lines.append("- News/event evidence is present without matching paper/wiki mechanism evidence in this run.")
    if not news_items:
        lines.append("- Paper/wiki mechanism evidence is present without matching news/event evidence in this run.")
    if paper_items and news_items:
        lines.append("- Treat alignments as prompts for reading, not as verified causal mappings.")
        lines.append("- Inspect `response.json` before citing any alignment as a finding.")
    lines.extend(_evidence_table_section(items))
    lines.extend(_caveats(report_kind="paper-news alignment material"))
    return lines


def _concept_report_header(metadata: Dict[str, Any]) -> List[str]:
    concept = _plain_query_text(metadata.get("query", ""))
    title = f"Concept Brief: {concept}" if concept else "Concept Brief"
    return [f"# {title}", ""]


def _concept_snapshot_lines(
    metadata: Dict[str, Any],
    items: List[Dict[str, Any]],
    paper_items: List[Dict[str, Any]],
    news_items: List[Dict[str, Any]],
    *,
    response: Any = None,
    synthesis: Any = None,
) -> List[str]:
    terms = _keywords(items, limit=6)
    relation_count = len(_extract_related_relations(response))
    definition = _wiki_context_definition(response)
    synthesis_available = isinstance(synthesis, dict) and bool(synthesis)
    lines = [
        f"- Concept query: `{_plain_query_text(metadata.get('query', ''))}`",
        "- Input mode: explicit `--query`; saved run ids are not accepted for concept reports.",
        "- Scope: paper/wiki evidence plus news/wiki public signals.",
        f"- Evidence coverage: {len(paper_items)} paper-section item(s), {len(news_items)} news/wiki article item(s), {len(items)} total normalized item(s).",
        f"- Wiki-context definition: {'available' if definition else 'not available'}",
        f"- Explicit KG relations: {relation_count if relation_count else 'not available'}",
        f"- Explanation mode: {'LLM-assisted concept explanation plus deterministic evidence organization' if synthesis_available else 'deterministic evidence organization'}",
    ]
    if terms:
        lines.append("- Main evidence-linked terms: " + ", ".join(f"`{term}`" for term in terms) + ".")
    else:
        lines.append("- Main evidence-linked terms: not available from normalized evidence.")
    lines.append("- Boundary: this is a source-backed concept brief, not a complete encyclopedia entry.")
    return lines


def _concept_definition_lines(
    metadata: Dict[str, Any],
    items: List[Dict[str, Any]],
    *,
    response: Any = None,
    synthesis: Any = None,
) -> List[str]:
    if isinstance(synthesis, dict):
        definition = str(synthesis.get("working_definition") or "").strip()
        if definition:
            lines = [
                "_Origin: LLM-assisted interpretation grounded in saved `wiki_context` and OceanGraph evidence._",
                "",
                _full_text(definition),
            ]
            caveat = str(synthesis.get("definition_caveat") or "").strip()
            if caveat:
                lines.extend(["", f"Caveat: {caveat}"])
            return lines
    wiki_definition = _wiki_context_definition(response)
    if wiki_definition:
        return [
            "_Origin: returned evidence from saved `wiki_context`._",
            "",
            _full_text(wiki_definition),
        ]
    terms = _keywords(items, limit=5)
    if terms:
        return [
            "No explicit `wiki_context` definition was found. Use this as a source-backed concept brief: "
            f"`{metadata.get('query', '')}` is linked in the saved evidence with "
            + ", ".join(f"`{term}`" for term in terms)
            + ".",
            "",
            "Source: normalized evidence keywords and fallback term extraction.",
        ]
    return [
        f"No explicit definition was found for `{metadata.get('query', '')}` in the saved response.",
        "",
        "Source: no `wiki_context` definition or stable evidence terms were available.",
    ]


def _concept_relation_lines(*, response: Any = None, synthesis: Any = None) -> List[str]:
    lines: List[str] = [
        "This section explains related entities only when they are supported by saved `wiki_context` or evidence items. It is not a complete knowledge-graph neighborhood.",
        "",
    ]
    related = synthesis.get("related_entities") if isinstance(synthesis, dict) else []
    if related:
        lines.extend(["### Related Entities Explained", "", "_Origin: LLM-assisted interpretation grounded in saved evidence._", ""])
        for item in related:
            entity = str(item.get("entity") or "").strip()
            relationship = str(item.get("relationship") or "").strip()
            if not entity or not relationship:
                continue
            lines.append(f"- **{entity}**: {relationship}")
            evidence_ids = ", ".join(f"`{value}`" for value in item.get("supporting_evidence_ids", []))
            if evidence_ids:
                lines.append(f"  - Supporting evidence: {evidence_ids}")
            if item.get("source_note"):
                lines.append(f"  - Source note: {item.get('source_note')}")
        lines.append("")
    lines.extend(["### Explicit Knowledge-Graph Relations", "", "_Origin: returned evidence from saved `wiki_context`; verify before formal use._", ""])
    relations = _extract_related_relations(response)
    if relations:
        lines.extend(
            [
                "| Source | Relation | Target |",
                "|---|---|---|",
            ]
        )
        for source, relation, target in relations[:12]:
            lines.append(f"| {_escape_table(source)} | {_escape_table(relation)} | {_escape_table(target)} |")
    else:
        lines.append("No explicit knowledge-graph relation text was found in saved `wiki_context`.")
    return lines


def _concept_term_categories(items: List[Dict[str, Any]]) -> Dict[str, List[Tuple[str, int]]]:
    categories: Dict[str, List[Tuple[str, int]]] = {
        "Mechanisms / Processes": [],
        "Environmental Drivers": [],
        "Organisms / Systems": [],
        "Measurements / Responses": [],
        "Outcomes / Risks": [],
        "Other Terms": [],
    }
    seen = set()
    for term in _keywords(items, limit=50):
        key = term.lower()
        if key in seen:
            continue
        seen.add(key)
        support = sum(1 for item in items if key in {keyword.lower() for keyword in _item_keywords(item)})
        categories[_concept_term_category(term)].append((term, support))
    return categories


def _concept_term_category(term: str) -> str:
    lowered = term.lower()
    if any(word in lowered for word in ("carbonate", "calcification", "buffer", "chemistry", "photosynthesis", "diffusion", "ventilation", "oxidation", "saturation")):
        return "Mechanisms / Processes"
    if any(word in lowered for word in ("co2", "pco2", "ph", "temperature", "warming", "heat", "salinity", "oxygen", "hypoxia", "acidification")):
        return "Environmental Drivers"
    if any(word in lowered for word in ("coral", "reef", "mollusk", "mollusc", "fish", "plankton", "ecosystem", "biodiversity", "organism", "species")):
        return "Organisms / Systems"
    if any(word in lowered for word in ("rate", "metric", "measurement", "indicator", "response", "height", "density", "cover", "concentration")):
        return "Measurements / Responses"
    if any(word in lowered for word in ("risk", "loss", "degradation", "mortality", "collapse", "threat", "impact", "damage", "boundary")):
        return "Outcomes / Risks"
    return "Other Terms"


def _concept_paper_lines(items: List[Dict[str, Any]], *, synthesis: Any = None) -> List[str]:
    if not items:
        return ["No paper/wiki evidence items are available for this concept."]
    lines: List[str] = [
        "Paper items are shown as source-backed scientific evidence. Scores are backend relevance signals, not paper quality.",
        "",
    ]
    scientific = synthesis.get("scientific_evidence") if isinstance(synthesis, dict) else []
    if scientific:
        lines.extend(["### Scientific Evidence Explained", "", "_Origin: LLM-assisted interpretation grounded in paper evidence IDs._", ""])
        for item in scientific:
            text = str(item.get("explanation") or "").strip()
            if not text:
                continue
            lines.append(f"- {text}")
            evidence_ids = ", ".join(f"`{value}`" for value in item.get("supporting_evidence_ids", []))
            if evidence_ids:
                lines.append(f"  - Supporting evidence: {evidence_ids}")
            if item.get("caveat"):
                lines.append(f"  - Caveat: {item.get('caveat')}")
        lines.extend(["", "### Paper Evidence Cards", "", "_Origin: normalized OceanGraph paper/wiki evidence._", ""])
    for index, item in enumerate(items[:10], start=1):
        evidence_id = f"P{index}"
        paper_title = _paper_display_title(item) or item.get("title") or "Untitled paper evidence"
        section_title = _section_display_title(item)
        year, year_source = _item_publication_year(item)
        keywords = _item_keywords(item)
        lines.append(f"### {evidence_id}. {paper_title}")
        lines.append("")
        if year:
            lines.append(f"- Year: {year} ({year_source or 'structured'})")
        if section_title:
            lines.append(f"- Section title: {section_title}")
        if item.get("summary"):
            lines.append(f"- Evidence summary: {_clean_literature_summary(item, item.get('summary'))}")
        if keywords:
            lines.append("- Keywords: " + ", ".join(f"`{keyword}`" for keyword in keywords[:8]))
        if item.get("url"):
            lines.append(f"- URL: {item.get('url')}")
        lines.append("")
    return lines


def _concept_news_lines(items: List[Dict[str, Any]], *, synthesis: Any = None) -> List[str]:
    if not items:
        return ["No news/wiki public signal items are available for this concept."]
    lines: List[str] = [
        "News items are public signals about the concept; they are not used as the concept definition.",
        "",
    ]
    public_signals = synthesis.get("public_signals") if isinstance(synthesis, dict) else []
    if public_signals:
        lines.extend(["### Public Signals Explained", "", "_Origin: LLM-assisted interpretation grounded in news evidence IDs._", ""])
        for item in public_signals:
            text = str(item.get("signal") or "").strip()
            if not text:
                continue
            lines.append(f"- {text}")
            evidence_ids = ", ".join(f"`{value}`" for value in item.get("supporting_evidence_ids", []))
            if evidence_ids:
                lines.append(f"  - Supporting evidence: {evidence_ids}")
            if item.get("caveat"):
                lines.append(f"  - Caveat: {item.get('caveat')}")
        lines.extend(["", "### News Evidence Cards", "", "_Origin: normalized OceanGraph news/wiki evidence._", ""])
    for index, item in enumerate(items[:10], start=1):
        evidence_id = f"N{index}"
        lines.append(f"### {evidence_id}. {item.get('title') or 'Untitled article evidence'}")
        lines.append("")
        publisher = _item_publisher(item)
        if publisher:
            lines.append(f"- Publisher: {publisher}")
        published_at, published_source = _item_news_published_at(item)
        if published_at:
            lines.append(f"- Published at: {published_at} ({published_source or 'structured'})")
        if item.get("summary"):
            lines.append(f"- Article evidence: {_full_text(item.get('summary'))}")
        if item.get("url"):
            lines.append(f"- URL: {item.get('url')}")
        lines.append("")
    return lines


def _concept_follow_up_lines(
    metadata: Dict[str, Any],
    items: List[Dict[str, Any]],
    paper_items: List[Dict[str, Any]],
    news_items: List[Dict[str, Any]],
    *,
    response: Any = None,
    synthesis: Any = None,
) -> List[str]:
    follow_ups = synthesis.get("follow_up_searches") if isinstance(synthesis, dict) else []
    if follow_ups:
        return [f"- {item}" for item in follow_ups]
    categories = _concept_term_categories(items)
    lines: List[str] = []
    mechanism_terms = [term for term, _ in categories.get("Mechanisms / Processes", [])[:4]]
    driver_terms = [term for term, _ in categories.get("Environmental Drivers", [])[:4]]
    outcome_terms = [term for term, _ in categories.get("Outcomes / Risks", [])[:4]]
    if mechanism_terms:
        lines.append("### To understand mechanisms")
        lines.extend(f"- Search `{term}`" for term in mechanism_terms)
        lines.append("")
    if driver_terms:
        lines.append("### To understand drivers and conditions")
        lines.extend(f"- Search `{term}`" for term in driver_terms)
        lines.append("")
    if outcome_terms:
        lines.append("### To understand impacts and risks")
        lines.extend(f"- Search `{term}`" for term in outcome_terms)
        lines.append("")
    concept = _plain_query_text(metadata.get("query", ""))
    if not paper_items:
        lines.append(f"- Search papers for `{concept}` to add scientific evidence.")
    if not news_items:
        lines.append(f"- Search events for `{concept}` to add recent public signals.")
    if not _extract_related_relations(response):
        lines.append("- Inspect `response.json` or rerun after KG/wiki relation fields improve if explicit entity relations are important.")
    if not lines:
        lines.append("- Increase `--top-k` for broader concept coverage.")
        lines.append(f"- Search `{concept} mechanisms` and `{concept} impacts` as narrower follow-up paths.")
    return lines


def _concept_source_index_section(paper_items: List[Dict[str, Any]], news_items: List[Dict[str, Any]]) -> List[str]:
    lines = [
        "",
        "## Source Index",
        "",
        "These are not formatted citations. Verify bibliographic metadata before formal citation.",
        "",
        "| Evidence ID | Kind | Source | Year / Published At | Title | Score | Link |",
        "|---|---|---|---|---|---:|---|",
    ]
    if not paper_items and not news_items:
        lines.append("| - | - | - | - | No evidence items available | - | - |")
        return lines
    for index, item in enumerate(paper_items[:20], start=1):
        year, _ = _item_publication_year(item)
        lines.append(
            "| {evidence_id} | paper section | {source} | {time} | {title} | {score} | {url} |".format(
                evidence_id=f"P{index}",
                source=_escape_table(item.get("source", "")),
                time=_escape_table(year or ""),
                title=_escape_table(_paper_display_title(item) or item.get("title", "")),
                score=_format_score(item.get("score")),
                url=_escape_table(item.get("url", "")),
            )
        )
    for index, item in enumerate(news_items[:20], start=1):
        published_at, _ = _item_news_published_at(item)
        lines.append(
            "| {evidence_id} | news article | {source} | {time} | {title} | {score} | {url} |".format(
                evidence_id=f"N{index}",
                source=_escape_table(item.get("source", "")),
                time=_escape_table(published_at),
                title=_escape_table(item.get("title", "")),
                score=_format_score(item.get("score")),
                url=_escape_table(item.get("url", "")),
            )
        )
    return lines


def _concept_provenance_and_caveats(
    metadata: Dict[str, Any],
    *,
    response: Any = None,
    has_synthesis: bool = False,
    synthesis_error: str = "",
) -> List[str]:
    definition_available = bool(_wiki_context_definition(response))
    relations_available = bool(_extract_related_relations(response))
    synthesis_line = (
        "- Synthesis artifact: generated with the configured LLM and stored in `synthesis-concept.json`."
        if has_synthesis
        else "- Synthesis artifact: not generated; report uses deterministic concept evidence organization."
    )
    if synthesis_error:
        synthesis_line = f"- Synthesis artifact: attempted but unavailable ({synthesis_error})."
    return [
        "",
        "## Provenance and Caveats",
        "",
        f"- Run ID: `{metadata.get('run_id', '')}`",
        "- Generated from saved local artifacts: `metadata.json`, `evidence.json`, and `response.json` when available.",
        "- The command starts from an explicit `--query` concept; saved run ids are not accepted for concept reports.",
        f"- Generation mode: {'LLM-assisted concept explanation plus deterministic evidence organization' if has_synthesis else 'deterministic concept evidence organization'}.",
        synthesis_line,
        f"- Working definition source: {'`wiki_context`' if definition_available else 'fallback from normalized evidence terms or unavailable'}.",
        f"- KG relation source: {'explicit relation text in `wiki_context`' if relations_available else 'not available in saved `wiki_context`'}.",
        "- Evidence-linked terms come from normalized keywords and lightweight fallback extraction; they may include noisy or broad terms.",
        "- News articles are public signals about the concept, not concept definitions.",
        "- Search scores are backend relevance signals, not source credibility, concept importance, or scientific quality.",
        "- LLM-assisted explanation, when available, is grounded in saved evidence and is not an independent fact source.",
        "- Treat this as a source-backed concept brief, not a final encyclopedia entry.",
    ]


def _render_trend_report(
    metadata: Dict[str, Any],
    items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
    synthesis_error: str = "",
) -> List[str]:
    paper_items = _paper_items(items)
    news_items = _news_items(items)
    has_synthesis = isinstance(synthesis, dict) and bool(synthesis)
    lines = _trend_report_header(metadata)
    lines.extend(["## 1. Trend Snapshot", ""])
    lines.extend(_trend_snapshot_lines(metadata, items, paper_items, news_items, synthesis=synthesis))
    lines.extend(["", "## 2. Time Semantics and Timeline", ""])
    lines.extend(_trend_time_semantics_lines())
    lines.extend(_timeline_lines(items))
    lines.extend(["", "## 3. Long-Term Research Signals", ""])
    lines.extend(_trend_research_signal_lines(paper_items, synthesis=synthesis))
    lines.extend(["", "## 4. Recent Event Signals", ""])
    lines.extend(_trend_recent_signal_lines(news_items, synthesis=synthesis))
    lines.extend(["", "## 5. Direction-of-Change Assessment", ""])
    lines.extend(_trend_direction_lines(paper_items, news_items, synthesis=synthesis))
    lines.extend(["", "## 6. Evidence Gaps and Suggested Searches", ""])
    lines.extend(_trend_gap_and_search_lines(metadata, items, paper_items, news_items, synthesis=synthesis))
    lines.extend(_trend_evidence_index_section(paper_items, news_items))
    lines.extend(
        _trend_provenance_and_caveats(
            metadata,
            has_synthesis=has_synthesis,
            synthesis_error=synthesis_error,
        )
    )
    return lines


def _trend_report_header(metadata: Dict[str, Any]) -> List[str]:
    query = _plain_query_text(metadata.get("query", ""))
    title = f"Trend Evidence Report: {query}" if query else "Trend Evidence Report"
    return [f"# {title}", ""]


def _trend_snapshot_lines(
    metadata: Dict[str, Any],
    items: List[Dict[str, Any]],
    paper_items: List[Dict[str, Any]],
    news_items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    study_periods = [_format_study_period(item) for item in paper_items if _format_study_period(item)]
    publication_years = sorted({str(year) for item in paper_items if (year := _item_publication_year(item)[0])})
    event_dates = sorted({date for item in news_items if (date := _item_event_date(item)[0])})
    published = sorted({date for item in news_items if (date := _item_news_published_at(item)[0])})
    lines = [
        f"- Trend question: {_plain_query_text(metadata.get('query', ''))}",
        f"- Evidence coverage: {len(paper_items)} paper/wiki item(s), {len(news_items)} news/wiki item(s), {len(items)} total normalized item(s).",
        f"- Study periods: {', '.join(study_periods[:8]) if study_periods else 'not available'}",
        f"- Paper publication years: {', '.join(publication_years) if publication_years else 'not available'}",
        f"- Explicit event dates: {', '.join(event_dates) if event_dates else 'not available'}",
        f"- News publication window: {_format_time_window(published) if published else 'not available'}",
        "- Reading note: this is an evidence timeline and source-backed trend brief, not a statistical trend model.",
    ]
    strength = synthesis.get("evidence_strength") if isinstance(synthesis, dict) else {}
    if isinstance(strength, dict) and (strength.get("level") or strength.get("rationale")):
        value = str(strength.get("level") or "not specified")
        rationale = str(strength.get("rationale") or "").strip()
        if rationale:
            lines.append(f"- LLM-assisted evidence strength: {value} — {rationale}")
        else:
            lines.append(f"- LLM-assisted evidence strength: {value}")
    return lines


def _trend_time_semantics_lines() -> List[str]:
    return [
        "Different time fields describe different things; read them separately.",
        "",
        "| Time field | Meaning | Caution |",
        "|---|---|---|",
        "| Study period | Years covered by a paper, dataset, or section summary | May be inferred from title/summary text; verify in the original paper |",
        "| Publication year | Year a paper was published | Not the year the study observations occurred |",
        "| Event date | Explicit date an event occurred | Often missing in normalized news evidence |",
        "| News published at | Time a news article was published | Not treated as the event occurrence date |",
        "| Contextual year | Year mentioned in title or summary text | Context only; not automatically an observation or event date |",
        "",
        "Common provenance labels: `raw.paper.year`, `text_inferred`, `raw.date (assumed news publication time)`, and other `raw.*` labels identify where a time value came from. A news publication time is not event time.",
        "",
    ]


def _trend_research_signal_lines(items: List[Dict[str, Any]], *, synthesis: Any = None) -> List[str]:
    if not items:
        return ["No paper/wiki evidence items are available for long-term research signals."]
    lines: List[str] = []
    overview = str(synthesis.get("long_term_research_overview") or "").strip() if isinstance(synthesis, dict) else ""
    signals = synthesis.get("long_term_research_signals") if isinstance(synthesis, dict) else []
    if overview or signals:
        lines.extend(["_Origin: LLM-assisted synthesis grounded in paper evidence IDs._", ""])
        if overview:
            lines.append(_full_text(overview))
            lines.append("")
        for signal in signals or []:
            text = str(signal.get("signal") or "").strip()
            if not text:
                continue
            lines.append(f"- {text}")
            evidence_ids = ", ".join(f"`{value}`" for value in signal.get("supporting_evidence_ids", []))
            if evidence_ids:
                lines.append(f"  - Supporting evidence: {evidence_ids}")
            if signal.get("caveat"):
                lines.append(f"  - Caveat: {signal.get('caveat')}")
        lines.extend(["", "### Paper Evidence Cards", ""])
    lines.extend([
        "_Origin: normalized OceanGraph paper/wiki evidence. These cards organize long-term research signals; they are not LLM-generated conclusions._",
        "",
    ])
    for index, item in enumerate(items[:10], start=1):
        evidence_id = f"P{index}"
        title = _paper_display_title(item) or item.get("title") or "Untitled paper evidence"
        section = _section_display_title(item)
        year, year_source = _item_publication_year(item)
        study_period = _format_study_period(item)
        lines.append(f"### {evidence_id}. {title}")
        lines.append("")
        if section:
            lines.append(f"- Matched section: {section}")
        if study_period:
            lines.append(f"- Study period: {study_period}")
        if year:
            lines.append(f"- Publication year: {year} ({year_source or 'structured'})")
        signal_type = _trend_signal_type(item)
        lines.append(f"- Signal type: {signal_type}")
        if item.get("summary"):
            lines.append(f"- Evidence summary: {_clean_literature_summary(item, item.get('summary'))}")
        keywords = _item_keywords(item)
        if keywords:
            lines.append("- Key terms: " + ", ".join(f"`{keyword}`" for keyword in keywords[:8]))
        if item.get("url"):
            lines.append(f"- Source link: {item.get('url')}")
        lines.append("")
    return lines


def _trend_recent_signal_lines(items: List[Dict[str, Any]], *, synthesis: Any = None) -> List[str]:
    if not items:
        return ["No news/wiki evidence items are available for recent event signals."]
    lines: List[str] = []
    overview = str(synthesis.get("recent_event_overview") or "").strip() if isinstance(synthesis, dict) else ""
    signals = synthesis.get("recent_event_signals") if isinstance(synthesis, dict) else []
    if overview or signals:
        lines.extend(["_Origin: LLM-assisted synthesis grounded in news evidence IDs._", ""])
        if overview:
            lines.append(_full_text(overview))
            lines.append("")
        for signal in signals or []:
            text = str(signal.get("signal") or "").strip()
            if not text:
                continue
            lines.append(f"- {text}")
            evidence_ids = ", ".join(f"`{value}`" for value in signal.get("supporting_evidence_ids", []))
            if evidence_ids:
                lines.append(f"  - Supporting evidence: {evidence_ids}")
            if signal.get("caveat"):
                lines.append(f"  - Caveat: {signal.get('caveat')}")
        lines.extend(["", "### News Evidence Cards", ""])
    lines.extend([
        "_Origin: normalized OceanGraph news/wiki evidence. News articles are recent public signals, not long-term trend proof by themselves._",
        "",
    ])
    for index, item in enumerate(items[:10], start=1):
        evidence_id = f"N{index}"
        lines.append(f"### {evidence_id}. {item.get('title') or 'Untitled article evidence'}")
        lines.append("")
        publisher = _item_publisher(item)
        if publisher:
            lines.append(f"- Publisher: {publisher}")
        event_date, event_source = _item_event_date(item)
        if event_date:
            lines.append(f"- Event date: {event_date} ({event_source or 'structured'})")
        published_at, published_source = _item_news_published_at(item)
        if published_at:
            lines.append(f"- Published at: {published_at} ({published_source or 'structured'})")
        lines.append(f"- Signal type: {_trend_signal_type(item)}")
        if item.get("summary"):
            lines.append(f"- Article evidence: {_full_text(item.get('summary'))}")
        if item.get("url"):
            lines.append(f"- Source link: {item.get('url')}")
        lines.append("")
    return lines


def _trend_direction_lines(
    paper_items: List[Dict[str, Any]],
    news_items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    if not paper_items and not news_items:
        return ["No evidence is available for a direction-of-change reading."]
    assessments = synthesis.get("direction_assessments") if isinstance(synthesis, dict) else []
    strength = synthesis.get("evidence_strength") if isinstance(synthesis, dict) else {}
    if assessments:
        lines = ["_Origin: LLM-assisted direction reading grounded in saved evidence IDs; this is not statistical modeling._", ""]
        for item in assessments:
            dimension = str(item.get("dimension") or "other").replace("_", " ")
            assessment = str(item.get("assessment") or "").strip()
            if not assessment:
                continue
            lines.append(f"### Signals related to {dimension}")
            lines.append("")
            lines.append(f"- {assessment}")
            evidence_ids = ", ".join(f"`{value}`" for value in item.get("supporting_evidence_ids", []))
            if evidence_ids:
                lines.append(f"- Supporting evidence: {evidence_ids}")
            if item.get("caveat"):
                lines.append(f"- Caveat: {item.get('caveat')}")
            lines.append("")
        if isinstance(strength, dict) and (strength.get("level") or strength.get("rationale")):
            lines.extend(["### Current Evidence Strength", ""])
            level = str(strength.get("level") or "not specified")
            rationale = str(strength.get("rationale") or "").strip()
            lines.append(f"- {level}: {rationale}" if rationale else f"- {level}")
            lines.append("")
        lines.extend(
            [
                "### What this evidence can and cannot support",
                "",
                "- It can support a source-backed discussion of time signals, mechanisms, and recent public reports.",
                "- It cannot by itself estimate rates, frequencies, or statistical significance.",
                "- News evidence can show recent attention or reported events, but it does not establish a long-term trend alone.",
            ]
        )
        return lines
    lines = [
        "_Origin: deterministic reading of saved evidence terms and summaries; this is not LLM synthesis or statistical modeling._",
        "",
    ]
    increase_terms = ("increase", "increasing", "rise", "rising", "more frequent", "frequency", "intens", "duration", "worsen", "decline", "risk", "threshold", "breach")
    supporting = [item for item in paper_items + news_items if any(term in _summary_text(item).lower() for term in increase_terms)]
    if supporting:
        lines.append("### Signals suggesting change or intensification")
        lines.append("")
        for item in supporting[:8]:
            evidence_id = _trend_evidence_id(paper_items, news_items, item)
            lines.append(f"- `{evidence_id}` {item.get('title') or 'Evidence item'}")
        lines.append("")
    else:
        lines.append("- No direct increase/intensification wording was detected by deterministic keyword rules.")
    lines.extend(
        [
            "### What this evidence can and cannot support",
            "",
            "- It can support a source-backed discussion of time signals, mechanisms, and recent public reports.",
            "- It cannot by itself estimate rates, frequencies, or statistical significance.",
            "- News evidence can show recent attention or reported events, but it does not establish a long-term trend alone.",
        ]
    )
    return lines


def _trend_gap_and_search_lines(
    metadata: Dict[str, Any],
    items: List[Dict[str, Any]],
    paper_items: List[Dict[str, Any]],
    news_items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    query = _plain_query_text(metadata.get("query", ""))
    lines: List[str] = []
    gaps = synthesis.get("evidence_gaps") if isinstance(synthesis, dict) else []
    searches = synthesis.get("suggested_searches") if isinstance(synthesis, dict) else []
    if gaps or searches:
        lines.extend(["_Origin: LLM-assisted gap reading grounded in the saved evidence pack._", ""])
        if gaps:
            lines.append("Evidence gaps:")
            lines.extend(f"- {gap}" for gap in gaps)
        if searches:
            if gaps:
                lines.append("")
            lines.append("Suggested follow-up searches:")
            lines.extend(f"- {search}" for search in searches)
        return lines
    if len(paper_items) < 3:
        lines.append("- Paper evidence is narrow; increase `--top-k` or search for long-term observational datasets.")
    if len(news_items) < 3:
        lines.append("- News evidence is narrow; search for recent updates, affected regions, or management responses.")
    if not any(_format_study_period(item) for item in paper_items):
        lines.append("- Study periods are missing or weak; search for papers with explicit dataset years or monitoring periods.")
    if not any(_item_event_date(item)[0] for item in news_items):
        lines.append("- Explicit event dates are not available in normalized news evidence; verify source articles before building an event timeline.")
    if not lines:
        lines.append("- Evidence coverage is usable for a first trend brief, but original sources should still be verified.")
    lines.extend(
        [
            "",
            "Suggested follow-up searches:",
            f"- Search `{query} long-term observational dataset`",
            f"- Search `{query} regional comparison`",
            f"- Search `{query} monitoring trend study`",
            f"- Search `{query} latest update`",
        ]
    )
    return lines


def _trend_evidence_index_section(paper_items: List[Dict[str, Any]], news_items: List[Dict[str, Any]]) -> List[str]:
    lines = [
        "",
        "## 7. Evidence Index",
        "",
        "These are source links and evidence handles for checking the report. They are not formatted citations.",
        "",
        "| Evidence ID | Kind | Time Field | Title | Score | Link |",
        "|---|---|---|---|---:|---|",
    ]
    if not paper_items and not news_items:
        lines.append("| - | - | - | No evidence items available | - | - |")
        return lines
    for index, item in enumerate(paper_items[:20], start=1):
        time_bits = []
        if (period := _format_study_period(item)):
            time_bits.append(f"study_period={period}")
        if (year := _item_publication_year(item)[0]):
            time_bits.append(f"publication_year={year}")
        lines.append(
            "| {eid} | paper section | {time} | {title} | {score} | {url} |".format(
                eid=f"P{index}",
                time=_escape_table("; ".join(time_bits)),
                title=_escape_table(_paper_display_title(item) or item.get("title", "")),
                score=_format_score(item.get("score")),
                url=_escape_table(item.get("url", "")),
            )
        )
    for index, item in enumerate(news_items[:20], start=1):
        time_bits = []
        if (event_date := _item_event_date(item)[0]):
            time_bits.append(f"event_date={event_date}")
        if (published := _item_news_published_at(item)[0]):
            time_bits.append(f"published_at={published}")
        lines.append(
            "| {eid} | news article | {time} | {title} | {score} | {url} |".format(
                eid=f"N{index}",
                time=_escape_table("; ".join(time_bits)),
                title=_escape_table(item.get("title", "")),
                score=_format_score(item.get("score")),
                url=_escape_table(item.get("url", "")),
            )
        )
    return lines


def _trend_provenance_and_caveats(
    metadata: Dict[str, Any],
    *,
    has_synthesis: bool = False,
    synthesis_error: str = "",
) -> List[str]:
    synthesis_line = (
        "- Synthesis artifact: generated with the configured LLM and stored in `synthesis-trend.json`."
        if has_synthesis
        else "- Synthesis artifact: not generated; report uses deterministic trend evidence organization."
    )
    if synthesis_error:
        synthesis_line = f"- Synthesis artifact: attempted but unavailable ({synthesis_error})."
    return [
        "",
        "## 8. Provenance and Caveats",
        "",
        f"- Run ID: `{metadata.get('run_id', '')}`",
        "- Generated from saved local artifacts: `metadata.json`, `evidence.json`, and `response.json` when available.",
        f"- Generation mode: {'LLM-assisted trend reading plus deterministic evidence organization' if has_synthesis else 'deterministic trend evidence organization'}.",
        synthesis_line,
        "- Publication years, study periods, event dates, and news publication times are shown separately because they describe different things.",
        "- Study periods marked `text_inferred` were extracted from year ranges in titles or summaries and should be verified in the original paper.",
        "- A news publication time is not treated as the event date. Missing event dates remain missing.",
        "- Contextual years are text mentions, not automatically observations or event dates.",
        "- Search scores are backend relevance signals, not source credibility, paper quality, event severity, or trend strength.",
        "- LLM-assisted trend reading, when available, is grounded in saved evidence IDs and is not an independent fact source.",
        "- This report is an evidence timeline, not a statistical trend model.",
    ]


def _trend_signal_type(item: Dict[str, Any]) -> str:
    text = " ".join(str(part or "") for part in (item.get("title"), item.get("summary"), " ".join(_item_keywords(item)))).lower()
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


def _trend_evidence_id(
    paper_items: List[Dict[str, Any]],
    news_items: List[Dict[str, Any]],
    item: Dict[str, Any],
) -> str:
    for index, candidate in enumerate(paper_items, start=1):
        if candidate is item:
            return f"P{index}"
    for index, candidate in enumerate(news_items, start=1):
        if candidate is item:
            return f"N{index}"
    return "E?"


def _render_generic_workflow_report(report_type: str, metadata: Dict[str, Any], items: List[Dict[str, Any]]) -> List[str]:
    lines = _report_header(report_type, metadata, items)
    lines.extend(["## Answer-Ready Notes", ""])
    lines.extend(_report_notes(report_type, items))
    lines.extend(_evidence_table_section(items))
    lines.extend(["", "## Evidence Details", ""])
    lines.extend(_evidence_cards(items, empty="No evidence details available."))
    lines.extend(_caveats(report_kind="evidence material"))
    return lines


def _render_item(item: Dict[str, Any]) -> List[str]:
    title = item.get("title") or f"Evidence item {item.get('rank', '')}"
    summary = item.get("summary") or ""
    source = item.get("source") or ""
    item_type = item.get("type") or ""
    score = item.get("score", 0.0)
    url = item.get("url") or ""
    paper_title, section_title = _paper_section_titles(item)
    if paper_title and section_title:
        lines = [
            f"{item.get('rank', '-')}. **[PAPER] Paper: {paper_title}**",
            f"   - matched section: **{section_title}**",
            f"   - evidence granularity: `{item_type or 'paper_section'}`",
            "   - metadata:",
            f"     - source: `{source}`",
            f"     - type: `{item_type}`",
            f"     - score: `{score}`",
        ]
        summary_label = "section evidence"
    else:
        badge = _source_badge(item.get("source"))
        lines = [
            f"{item.get('rank', '-')}. **{badge} {title}**",
            "   - metadata:",
            f"     - source: `{source}`",
            f"     - type: `{item_type}`",
            f"     - score: `{score}`",
        ]
        summary_label = "summary"
    lines.extend(_item_metadata_lines(item))
    if summary:
        lines.append(f"   - {summary_label}: {summary}")
    if url:
        lines.append(f"   - url: {url}")
    lines.append("")
    return lines


def _source_badge(source: Any) -> str:
    if source == "paper_wiki":
        return "[PAPER]"
    if source == "news_wiki":
        return "[NEWS]"
    return "[EVIDENCE]"


def _item_metadata_lines(item: Dict[str, Any]) -> List[str]:
    lines: List[str] = []
    paper_id = _path_value(item, ("paper", "paper_id"))
    section_id = _path_value(item, ("paper", "section_id"))
    publication_year, publication_source = _item_publication_year(item)
    study_start, study_end, study_source = _item_study_period(item)
    event_date, event_source = _item_event_date(item)
    news_published_at, news_source = _item_news_published_at(item)
    publisher = _item_publisher(item)
    keywords = _item_keywords(item)
    if paper_id:
        lines.append(f"     - paper_id: `{paper_id}`")
    if section_id:
        lines.append(f"     - section_id: `{section_id}`")
    if publication_year:
        lines.append(f"     - publication_year: `{publication_year}` ({publication_source or 'structured'})")
    if study_start or study_end:
        start = study_start or study_end
        end = study_end or study_start
        period = str(start) if start == end else f"{start}-{end}"
        lines.append(f"     - study_period: `{period}` ({study_source or 'structured'})")
    if event_date:
        lines.append(f"     - event_date: `{event_date}` ({event_source or 'structured'})")
    if news_published_at:
        lines.append(
            f"     - news_published_at: `{news_published_at}` "
            f"({news_source or 'structured'})"
        )
    if publisher:
        lines.append(f"     - publisher: `{publisher}`")
    if keywords:
        lines.append("     - keywords: " + ", ".join(f"`{keyword}`" for keyword in keywords[:8]))
    return lines


def _paper_section_titles(item: Dict[str, Any]) -> Tuple[str, str]:
    if item.get("source") != "paper_wiki":
        return "", ""
    raw = item.get("raw")
    paper_title = _path_value(raw, ("paper", "title"))
    section_title = _path_value(raw, ("section", "title"))
    return (
        str(paper_title).strip() if paper_title else "",
        str(section_title).strip() if section_title else "",
    )


def _paper_display_title(item: Dict[str, Any]) -> str:
    paper_title, _ = _paper_section_titles(item)
    return paper_title or str(item.get("title") or f"Evidence item {item.get('rank', '')}").strip()


def _section_display_title(item: Dict[str, Any]) -> str:
    _, section_title = _paper_section_titles(item)
    if section_title:
        return section_title
    value = (
        _path_value(item, ("paper", "section_title"))
        or _path_value(item, ("section", "title"))
        or _path_value(item.get("raw"), ("section", "title"))
    )
    return str(value).strip() if value else ""


def _report_header(report_type: str, metadata: Dict[str, Any], items: List[Dict[str, Any]]) -> List[str]:
    return [
        f"# {_report_title(report_type)}",
        "",
        "## Run Context",
        "",
        f"- run_id: `{metadata.get('run_id', '')}`",
        f"- command: `{metadata.get('command', '')}`",
        f"- query: {metadata.get('query', '')}",
        f"- source: {metadata.get('source', '')}",
        f"- status: {metadata.get('status', '')}",
        f"- evidence_count: {len(items)}",
        f"- source_mix: {_format_counts(_count_by(items, 'source')) if items else 'none'}",
        "",
    ]


def _literature_report_header(metadata: Dict[str, Any]) -> List[str]:
    query = _question_text(metadata.get("query", ""))
    title = f"Literature Report: {query}" if query else "Literature Report"
    return [f"# {title}", ""]


def _evidence_table_section(items: List[Dict[str, Any]]) -> List[str]:
    lines = [
        "",
        "## Evidence Table",
        "",
        "| Rank | Source | Type | Time Details | Publisher | Title | Score |",
        "|---:|---|---|---|---|---|---:|",
    ]
    if not items:
        lines.append("| - | - | - | - | - | No evidence items available | - |")
        return lines
    for item in items[:20]:
        lines.append(
            "| {rank} | {source} | {type} | {date} | {publisher} | {title} | {score} |".format(
                rank=item.get("rank", ""),
                source=_escape_table(item.get("source", "")),
                type=_escape_table(item.get("type", "")),
                date=_escape_table(_item_time_details(item)),
                publisher=_escape_table(_item_publisher(item)),
                title=_escape_table(item.get("title", "")),
                score=item.get("score", ""),
            )
        )
    return lines


def _evidence_cards(items: List[Dict[str, Any]], *, empty: str) -> List[str]:
    if not items:
        return [empty]
    lines: List[str] = []
    for item in items[:10]:
        lines.extend(_render_item(item))
    return lines


def _takeaway_lines(items: List[Dict[str, Any]], *, empty: str) -> List[str]:
    if not items:
        return [f"- {empty}"]
    lines = []
    for item in items[:5]:
        title = item.get("title") or f"Evidence item {item.get('rank', '')}"
        summary = item.get("summary") or "No summary text was normalized for this evidence item."
        lines.append(f"- **{title}**: {_full_text(summary)}")
    return lines


def _literature_executive_summary(
    metadata: Dict[str, Any],
    paper_items: List[Dict[str, Any]],
    all_items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    query = _question_text(metadata.get("query", ""))
    terms = _keywords(paper_items, limit=5)
    executive = synthesis.get("executive_summary") if isinstance(synthesis, dict) else []
    lines: List[str] = []
    if executive:
        lines.extend(f"- {item}" for item in executive)
        lines.append(f"- Evidence base: {len(paper_items)} paper/wiki item(s) out of {len(all_items)} total normalized item(s).")
        return lines
    lines.extend(
        [
            f"- Topic: {query}" if query else "- Topic: not recorded in metadata.",
            f"- Evidence available: {len(paper_items)} paper/wiki item(s) out of {len(all_items)} total normalized item(s).",
            f"- Source mix: {_format_counts(_count_by(all_items, 'source')) if all_items else 'none'}.",
        ]
    )
    if terms:
        lines.append("- Recurring evidence-linked terms: " + ", ".join(f"`{term}`" for term in terms) + ".")
    else:
        lines.append("- Recurring evidence-linked terms: none extracted from saved evidence.")
    if len(paper_items) < 5:
        lines.append("- Coverage note: evidence is narrow; treat this as a reading brief rather than a complete literature review.")
    else:
        lines.append("- Coverage note: this is still a source-backed brief; verify original papers before formal citation.")
    return lines


def _literature_core_finding_lines(
    items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    findings = synthesis.get("core_findings") if isinstance(synthesis, dict) else []
    if findings:
        lines: List[str] = []
        for index, finding in enumerate(findings, start=1):
            evidence_ids = ", ".join(f"`{item}`" for item in finding.get("supporting_evidence_ids", []))
            statement = str(finding.get("finding") or "").strip()
            if not statement:
                continue
            lines.append(f"### Finding {index}. {statement}")
            lines.append("")
            lines.append(f"- Supporting evidence: {evidence_ids or 'not specified'}")
            if finding.get("caveat"):
                lines.append(f"- Caveat: {finding.get('caveat')}")
            lines.append("")
        if lines:
            return lines
    signal_lines = _literature_signal_lines(items)
    if signal_lines:
        return signal_lines
    return ["No grounded core findings could be formed from the saved paper evidence."]


def _literature_coverage_lines(paper_items: List[Dict[str, Any]], all_items: List[Dict[str, Any]]) -> List[str]:
    paper_ids = sorted({value for item in paper_items if (value := _item_paper_id(item))})
    section_ids = sorted({value for item in paper_items if (value := _item_section_id(item))})
    publication_years = sorted(
        {str(year) for item in paper_items if (year := _item_publication_year(item)[0])}
    )
    study_periods = [_format_study_period(item) for item in paper_items if _format_study_period(item)]
    lines = [
        f"- Paper evidence items: {len(paper_items)}",
        f"- Total normalized evidence items in run: {len(all_items)}",
        f"- Unique papers: {len(paper_ids) if paper_ids else 'unknown'}",
        f"- Evidence sections: {len(section_ids) if section_ids else 'unknown'}",
        f"- Source mix: {_format_counts(_count_by(all_items, 'source')) if all_items else 'none'}",
        f"- Evidence type mix: {_format_counts(_count_by(paper_items, 'type')) if paper_items else 'none'}",
        f"- Publication years: {', '.join(publication_years) if publication_years else 'not available'}",
        f"- Study periods: {', '.join(study_periods[:8]) if study_periods else 'not available'}",
    ]
    terms = _keywords(paper_items, limit=8)
    lines.append(f"- Main evidence-linked terms: {', '.join(f'`{term}`' for term in terms) if terms else 'not available'}")
    non_paper_count = len(all_items) - len(paper_items)
    if non_paper_count > 0:
        lines.append(f"- Non-paper evidence items not used as literature body: {non_paper_count}")
    return lines


def _literature_signal_lines(items: List[Dict[str, Any]]) -> List[str]:
    if not items:
        return ["No paper evidence is available for evidence-signal grouping."]
    term_to_items: Dict[str, List[Dict[str, Any]]] = {}
    for item in items:
        for term in _item_keywords(item):
            key = term.lower()
            term_to_items.setdefault(key, []).append(item)
    shared = [
        (term, linked_items)
        for term, linked_items in term_to_items.items()
        if len(linked_items) >= 2
    ]
    if not shared:
        return [
            "No repeated structured keyword appears across multiple paper items. Read the evidence notes and paper cards directly."
        ]
    lines = [
        "These are repeated evidence-linked terms, not LLM-generated scientific findings.",
        "",
    ]
    for term, linked_items in sorted(shared, key=lambda row: (-len(row[1]), row[0]))[:6]:
        titles = [_compact(_paper_display_title(item), 120) for item in linked_items[:4]]
        lines.append(f"- **{term}** appears in {len(linked_items)} paper evidence item(s): " + "; ".join(titles))
    return lines


def _literature_key_paper_lines(items: List[Dict[str, Any]]) -> List[str]:
    if not items:
        return ["No paper/wiki evidence items are available."]
    lines: List[str] = [
        "Papers are ordered by saved relevance score when available; each card shows the section used as evidence.",
        "",
    ]
    for evidence_index, item in enumerate(items[:10], start=1):
        paper_title = _paper_display_title(item)
        section_title = _section_display_title(item)
        year, year_source = _item_publication_year(item)
        keywords = _item_keywords(item)
        lines.append(f"### E{evidence_index}. {paper_title}")
        if year:
            lines.append(f"- Year: {year} ({year_source or 'structured'})")
        if section_title:
            lines.append(f"- Section title: {section_title}")
        summary = item.get("summary")
        if summary:
            lines.append(f"- Evidence summary: {_clean_literature_summary(item, summary)}")
        if keywords:
            lines.append("- Keywords: " + ", ".join(f"`{keyword}`" for keyword in keywords[:8]))
        if item.get("url"):
            lines.append(f"- URL: {item.get('url')}")
        source_ids = []
        if _item_paper_id(item):
            source_ids.append(f"paper=`{_item_paper_id(item)}`")
        if _item_section_id(item):
            source_ids.append(f"section=`{_item_section_id(item)}`")
        if source_ids:
            lines.append("- Source IDs: " + "; ".join(source_ids))
        lines.append("")
    return lines


def _literature_term_category_lines(items: List[Dict[str, Any]]) -> List[str]:
    if not items:
        return ["No stable terms could be extracted from the saved paper evidence."]
    categories = {
        "Mechanisms / processes": [],
        "Environmental drivers": [],
        "Measurements / responses": [],
        "Organisms / systems": [],
        "Other related concepts": [],
    }
    seen = set()
    for term in _keywords(items, limit=40):
        if term in seen:
            continue
        seen.add(term)
        categories[_term_category(term)].append(term)
    lines: List[str] = [
        "Terms are categorized with lightweight rules from saved keywords; verify categories before formal use.",
        "",
    ]
    for category, terms in categories.items():
        lines.append(f"### {category}")
        lines.append("")
        if terms:
            for term in terms[:10]:
                support = sum(1 for item in items if term.lower() in {kw.lower() for kw in _item_keywords(item)})
                lines.append(f"- `{term}`" + (f" ({support} evidence item(s))" if support else ""))
        else:
            lines.append("No terms classified in this group.")
        lines.append("")
    return lines


def _literature_agreement_lines(
    items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    if not items:
        return ["No paper evidence is available for agreement or difference signals."]
    adt = synthesis.get("agreements_differences_tensions") if isinstance(synthesis, dict) else {}
    term_counts = Counter(term.lower() for item in items for term in _item_keywords(item))
    shared = [term for term, count in term_counts.most_common(8) if count >= 2]
    lines: List[str] = ["### Agreements", ""]
    agreements = adt.get("agreements") if isinstance(adt, dict) else []
    if agreements:
        lines.extend(f"- {value}" for value in agreements)
    elif shared:
        lines.append("- Repeated terms across paper evidence include " + ", ".join(f"`{term}`" for term in shared) + ".")
    else:
        lines.append("- No repeated structured keyword appears across multiple paper evidence items in this run.")

    lines.extend(["", "### Differences", ""])
    differences = adt.get("differences") if isinstance(adt, dict) else []
    if differences:
        lines.extend(f"- {value}" for value in differences)
    elif len(items) >= 2:
        added = False
        for item in items[:5]:
            item_terms = [term for term in _item_keywords(item) if term.lower() not in shared]
            if item_terms:
                added = True
                lines.append(f"- **{_compact(_paper_display_title(item), 90)}** emphasizes " + ", ".join(f"`{term}`" for term in item_terms[:5]) + ".")
        if not added:
            lines.append("- No clear paper-specific term differences were extracted from normalized keywords.")
    else:
        lines.append("- At least two paper evidence items are needed to compare differences.")

    lines.extend(["", "### Tensions", ""])
    tensions = adt.get("tensions") if isinstance(adt, dict) else []
    if tensions:
        lines.extend(f"- {value}" for value in tensions)
    else:
        lines.append("- No direct contradiction is identified in the saved evidence; this does not rule out disagreement outside the retrieved items.")
    return lines


def _literature_limitation_lines(
    paper_items: List[Dict[str, Any]],
    all_items: List[Dict[str, Any]],
    *,
    synthesis: Any = None,
) -> List[str]:
    lines: List[str] = []
    llm_limitations = synthesis.get("limitations") if isinstance(synthesis, dict) else []
    if llm_limitations:
        lines.extend(f"- {value}" for value in llm_limitations)
    if not paper_items:
        lines.append("- No paper/wiki evidence was normalized, so this is not sufficient for literature review material.")
        return lines
    if len(paper_items) < 5:
        lines.append(f"- Only {len(paper_items)} paper evidence item(s) are available; coverage is narrow.")
    if len({_item_paper_id(item) or _paper_display_title(item) for item in paper_items}) <= 1:
        lines.append("- Evidence appears to come from one paper or an unknown paper set.")
    if not any(_item_publication_year(item)[0] for item in paper_items):
        lines.append("- Publication years are missing for all paper items.")
    if not any(_format_study_period(item) for item in paper_items):
        lines.append("- Study periods are not available in the normalized evidence.")
    if not any(_item_keywords(item) for item in paper_items):
        lines.append("- Structured keywords are missing, so mechanism/category grouping is weak.")
    if any(not item.get("url") for item in paper_items):
        lines.append("- Some paper evidence items do not have a URL.")
    if len(all_items) != len(paper_items):
        lines.append("- This literature report focuses on paper evidence; non-paper evidence remains in the run artifacts.")
    lines.append("- The report does not inspect full papers, methods, sample sizes, or citation networks.")
    lines.append("- Verify original sources before citing or turning these notes into a formal literature review.")
    next_steps = synthesis.get("next_steps") if isinstance(synthesis, dict) else []
    if next_steps:
        lines.extend(["", "### Suggested Follow-up Searches", ""])
        lines.extend(f"- {value}" for value in next_steps)
    return lines


def _literature_evidence_table_section(items: List[Dict[str, Any]]) -> List[str]:
    lines = [
        "",
        "## Evidence Index",
        "",
        "Compact index for scanning and downstream agents. Full summaries are in `Key Papers and Evidence Sections` above.",
        "Source links are not formatted citations; verify bibliographic metadata before citing.",
        "",
        "| Evidence ID | Paper | Section | Year | Score | Source Link |",
        "|---|---|---|---:|---:|---|",
    ]
    if not items:
        lines.append("| - | No paper evidence | - | - | - | - |")
        return lines
    for index, item in enumerate(items[:20], start=1):
        year, _ = _item_publication_year(item)
        lines.append(
            "| {evidence_id} | {paper} | {section} | {year} | {score} | {url} |".format(
                evidence_id=f"E{index}",
                paper=_escape_table(_paper_display_title(item)),
                section=_escape_table(_section_display_title(item)),
                year=year or "",
                score=_format_score(item.get("score")),
                url=_escape_table(item.get("url", "")),
            )
        )
    return lines


def _literature_provenance_and_caveats(
    metadata: Dict[str, Any],
    *,
    has_synthesis: bool = False,
    synthesis_error: str = "",
) -> List[str]:
    synthesis_line = (
        "- Synthesis artifact: generated with the configured LLM and stored in `synthesis.json`."
        if has_synthesis
        else "- Synthesis artifact: not generated; report uses deterministic evidence organization."
    )
    if synthesis_error:
        synthesis_line = f"- Synthesis artifact: attempted but unavailable ({synthesis_error})."
    return [
        "",
        "## Provenance and Caveats",
        "",
        f"- Run ID: `{metadata.get('run_id', '')}`",
        "- Generated from saved local artifacts: `metadata.json`, `evidence.json`, and `response.json` when available.",
        f"- Generation mode: {'LLM-assisted synthesis plus deterministic metadata organization' if has_synthesis else 'deterministic evidence organization'}.",
        synthesis_line,
        "- The report does not call the OceanGraph API again unless the report command was started with `--query`.",
        "- It does not create unsupported scientific conclusions beyond saved evidence.",
        "- Treat it as source-backed literature reading notes, not as a final scientific review.",
    ]


def _impact_lines(items: List[Dict[str, Any]]) -> List[str]:
    if not items:
        return ["No reported impact statements are available because no event evidence was normalized."]
    impact_words = ("impact", "affect", "damage", "risk", "loss", "bleaching", "mortality", "warming", "heatwave", "decline")
    lines = []
    for item in items[:8]:
        text = _summary_text(item)
        if any(word in text.lower() for word in impact_words):
            lines.append(f"- **{item.get('title') or 'Evidence item'}**: {_full_text(text)}")
    return lines or ["No clear impact sentence was extracted; inspect `response.json` for full event context."]


def _keyword_lines(items: List[Dict[str, Any]], *, fallback: str) -> List[str]:
    terms = _keywords(items, limit=10)
    if not terms:
        return [fallback]
    return [f"- `{term}`" for term in terms]


def _citation_lines(items: List[Dict[str, Any]]) -> List[str]:
    if not items:
        return ["No evidence items are available to cite."]
    lines = []
    for item in items[:8]:
        title = item.get("title") or f"Evidence item {item.get('rank', '')}"
        source = item.get("source") or "unknown"
        url = item.get("url") or ""
        metadata_bits = _item_metadata_bits(item)
        suffix = f" - {url}" if url else ""
        metadata_suffix = f" [{'; '.join(metadata_bits)}]" if metadata_bits else ""
        lines.append(f"- {title} (`{source}`){metadata_suffix}{suffix}")
    return lines


def _alignment_lines(paper_items: List[Dict[str, Any]], news_items: List[Dict[str, Any]]) -> List[str]:
    if not paper_items or not news_items:
        return ["No cross-source alignment can be suggested without both paper/wiki and news/wiki evidence."]
    alignments: List[Tuple[int, Dict[str, Any], Dict[str, Any], List[str]]] = []
    for paper in paper_items:
        paper_terms = _item_keyword_set(paper)
        for news in news_items:
            shared = sorted(paper_terms & _item_keyword_set(news))
            if shared:
                alignments.append((len(shared), paper, news, shared))
    if not alignments:
        return ["No shared-keyword alignments were found. Compare the paper and news evidence manually."]
    lines = []
    for _, paper, news, shared in sorted(alignments, key=lambda row: row[0], reverse=True)[:5]:
        lines.append(f"- Shared terms: {', '.join(f'`{term}`' for term in shared[:6])}")
        lines.append(f"  - paper evidence: {paper.get('title') or 'Untitled paper evidence'}")
        lines.append(f"  - news evidence: {news.get('title') or 'Untitled news evidence'}")
    return lines


def _timeline_lines(items: List[Dict[str, Any]]) -> List[str]:
    study_periods: List[Tuple[str, str, str]] = []
    publication_years: List[Tuple[str, str, str]] = []
    event_dates: List[Tuple[str, str, str]] = []
    news_publication_times: List[Tuple[str, str, str]] = []
    contextual_years: List[Tuple[str, str, str]] = []
    for item in items:
        title = item.get("title") or f"Evidence item {item.get('rank', '')}"
        used_years = set()
        study_start, study_end, study_source = _item_study_period(item)
        if study_start or study_end:
            start = str(study_start or study_end)
            end = str(study_end or study_start)
            label = start if start == end else f"{start}-{end}"
            study_periods.append((label, title, study_source or "structured"))
            used_years.update({start, end})
        publication_year, publication_source = _item_publication_year(item)
        if publication_year:
            year = str(publication_year)
            publication_years.append((year, title, publication_source or "structured"))
            used_years.add(year)
        event_date, event_source = _item_event_date(item)
        if event_date:
            event_dates.append((event_date, title, event_source or "structured"))
            used_years.update(_extract_years(event_date))
        news_published_at, news_source = _item_news_published_at(item)
        if news_published_at:
            news_publication_times.append((news_published_at, title, news_source or "structured"))
            used_years.update(_extract_years(news_published_at))
        text = " ".join(str(part) for part in (item.get("title"), item.get("summary")) if part)
        for year in _extract_years(text):
            if year not in used_years:
                contextual_years.append((year, title, "text mention"))

    lines: List[str] = []
    lines.extend(_timeline_group("Study Periods", study_periods, "No paper study periods were identified."))
    lines.extend(
        _timeline_group(
            "Paper Publication Timeline",
            publication_years,
            "No paper publication years were identified.",
        )
    )
    lines.extend(_timeline_group("Event Dates", event_dates, "No explicit event dates were identified."))
    lines.extend(
        _timeline_group(
            "News Publication Timeline",
            news_publication_times,
            "No news publication times were identified.",
        )
    )
    lines.extend(
        _timeline_group(
            "Other Contextual Years",
            contextual_years,
            "No additional year mentions were extracted from titles or summaries.",
        )
    )
    return lines


def _time_source_legend() -> List[str]:
    return [
        "### How to Read Time Sources",
        "",
        "- `text_inferred`: a year range extracted from a paper title or summary; verify it in the original paper.",
        "- `raw.paper.year`: the paper publication year supplied by the API.",
        "- `raw.date (assumed news publication time)`: a top-level news date treated conservatively as publication time, not event time.",
        "- Other `raw.*` labels identify the exact API field used without inference.",
        "",
    ]


def _timeline_group(
    heading: str,
    signals: List[Tuple[str, str, str]],
    empty: str,
) -> List[str]:
    lines = [f"### {heading}", ""]
    if not signals:
        lines.extend([empty, ""])
        return lines
    seen = set()
    for value, title, basis in sorted(signals, key=lambda pair: pair[0])[:12]:
        key = (value, title)
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"- **{value}**: {title} ({basis})")
    lines.append("")
    return lines


def _empty_event_guidance() -> List[str]:
    return [
        "",
        "## Empty Result Guidance",
        "",
        "- The API call may have succeeded while selecting zero normalized evidence items.",
        "- Try removing or broadening `--time-range`.",
        "- Try a broader query with fewer constraints.",
        "- Try `oceangraph search-evidence --query ...` to include paper/wiki evidence alongside news/wiki evidence.",
        "- Inspect `response.json` for backend metadata such as selected counts or raw candidates.",
    ]


def _caveats(*, report_kind: str) -> List[str]:
    return [
        "",
        "## Caveats",
        "",
        f"- This {report_kind} is generated only from saved local run artifacts.",
        "- It does not call the OceanGraph API again unless the report command was started with `--query`.",
        "- It does not call an LLM or create unsupported conclusions.",
        "- Treat it as source-backed notes, not as a final scientific conclusion.",
    ]


def _report_title(report_type: str) -> str:
    titles = {
        "literature": "OceanGraph Literature Evidence Report",
        "event": "OceanGraph Event Evidence Report",
        "concept": "OceanGraph Concept Brief",
        "paper-news": "OceanGraph Paper-News Alignment Report",
        "trend": "OceanGraph Trend Evidence Report",
    }
    return titles.get(report_type, "OceanGraph Evidence Report")


def _report_notes(report_type: str, items: List[Dict[str, Any]]) -> List[str]:
    if not items:
        return ["No normalized evidence items are available for synthesis."]
    source_counts: Dict[str, int] = {}
    type_counts: Dict[str, int] = {}
    for item in items:
        source_counts[str(item.get("source", "unknown"))] = source_counts.get(str(item.get("source", "unknown")), 0) + 1
        type_counts[str(item.get("type", "unknown"))] = type_counts.get(str(item.get("type", "unknown")), 0) + 1
    lines = [
        f"- Top saved evidence title: {items[0].get('title', '')}",
        f"- Source mix: {_format_counts(source_counts)}",
        f"- Evidence type mix: {_format_counts(type_counts)}",
    ]
    if report_type == "paper-news":
        lines.append("- Compare paper/wiki and news/wiki items by shared concepts, mechanisms, locations, or impacts.")
    elif report_type == "trend":
        lines.append("- Read dates and event descriptions in raw evidence before making a trend claim.")
    elif report_type == "concept":
        lines.append("- Use wiki-like definitions, paper sections, and event evidence to separate concept meaning from examples.")
    elif report_type == "literature":
        lines.append("- Prioritize paper and section evidence before turning this into a literature review.")
    elif report_type == "event":
        lines.append("- Prioritize event and article evidence before turning this into an event narrative.")
    return lines


def _format_counts(counts: Dict[str, int]) -> str:
    if not counts:
        return "none"
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))


def _format_names(counts: Dict[str, int]) -> str:
    if not counts:
        return "not available"
    return ", ".join(sorted(counts))


def _format_date_list(values: List[str]) -> str:
    dates = sorted({_date_part(value) for value in values if value})
    return ", ".join(dates) if dates else "not available"


def _format_time_window(values: List[str]) -> str:
    values = sorted(value for value in values if value)
    if not values:
        return "not available"
    if len(values) == 1:
        return values[0]
    return f"{values[0]} to {values[-1]}"


def _date_part(value: str) -> str:
    text = str(value or "").strip()
    return text[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", text) else text


def _escape_table(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def _paper_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [item for item in items if item.get("source") == "paper_wiki" or str(item.get("type", "")).startswith("paper")]


def _news_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [item for item in items if item.get("source") == "news_wiki" or str(item.get("type", "")).startswith("news")]


def _count_by(items: List[Dict[str, Any]], key: str) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for item in items:
        value = str(item.get(key) or "unknown")
        counts[value] = counts.get(value, 0) + 1
    return counts


def _summary_text(item: Dict[str, Any]) -> str:
    return str(item.get("summary") or item.get("title") or "").strip()


def _full_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _clean_literature_summary(item: Dict[str, Any], value: Any) -> str:
    text = _full_text(value)
    prefixes = [
        _paper_display_title(item),
        _section_display_title(item),
    ]
    changed = True
    while changed:
        changed = False
        for prefix in prefixes:
            prefix_text = _full_text(prefix)
            if prefix_text and text.lower().startswith(prefix_text.lower()):
                text = text[len(prefix_text):].lstrip(" .:-")
                changed = True
    keywords = _item_keywords(item)
    if keywords:
        keyword_suffix = ", ".join(keywords)
        if text.lower().endswith(keyword_suffix.lower()):
            text = text[: -len(keyword_suffix)].rstrip(" .,:;")
    return text or _full_text(value)


def _format_score(value: Any) -> str:
    if value in (None, ""):
        return ""
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return str(value)


def _plain_query_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _compact(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def _question_text(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = text.rstrip(" ?!.")
    return f"{text}?" if text else ""


def _item_metadata_bits(item: Dict[str, Any]) -> List[str]:
    bits = []
    publication_year, _ = _item_publication_year(item)
    study_start, study_end, study_source = _item_study_period(item)
    event_date, _ = _item_event_date(item)
    news_published_at, _ = _item_news_published_at(item)
    publisher = _item_publisher(item)
    keywords = _item_keywords(item)
    if publication_year:
        bits.append(f"publication_year={publication_year}")
    if study_start or study_end:
        start = study_start or study_end
        end = study_end or study_start
        period = str(start) if start == end else f"{start}-{end}"
        bits.append(f"study_period={period} ({study_source or 'structured'})")
    if event_date:
        bits.append(f"event_date={event_date}")
    if news_published_at:
        bits.append(f"news_published_at={news_published_at}")
    if publisher:
        bits.append(f"publisher={publisher}")
    if keywords:
        bits.append("keywords=" + ", ".join(keywords[:5]))
    return bits


def _item_time_details(item: Dict[str, Any]) -> str:
    details: List[str] = []
    publication_year, _ = _item_publication_year(item)
    study_start, study_end, _ = _item_study_period(item)
    event_date, _ = _item_event_date(item)
    news_published_at, _ = _item_news_published_at(item)
    if publication_year:
        details.append(f"publication={publication_year}")
    if study_start or study_end:
        start = study_start or study_end
        end = study_end or study_start
        details.append(f"study={start}" if start == end else f"study={start}-{end}")
    if event_date:
        details.append(f"event={event_date}")
    if news_published_at:
        details.append(f"news_published={news_published_at}")
    return "; ".join(details)


def _item_publication_year(item: Dict[str, Any]) -> Tuple[Any, str]:
    publication = _path_value(item, ("paper", "publication"))
    if not isinstance(publication, dict):
        return None, ""
    return _clean_year(publication.get("year")), str(publication.get("provenance") or "")


def _item_study_period(item: Dict[str, Any]) -> Tuple[Any, Any, str]:
    period = _path_value(item, ("paper", "study_period"))
    if not isinstance(period, dict):
        return None, None, ""
    return (
        _clean_year(period.get("start_year")),
        _clean_year(period.get("end_year")),
        str(period.get("provenance") or ""),
    )


def _item_event_date(item: Dict[str, Any]) -> Tuple[str, str]:
    event_date = _path_value(item, ("news", "event_date"))
    if not isinstance(event_date, dict):
        return "", ""
    return str(event_date.get("value") or ""), str(event_date.get("provenance") or "")


def _item_news_published_at(item: Dict[str, Any]) -> Tuple[str, str]:
    published_at = _path_value(item, ("news", "published_at"))
    if not isinstance(published_at, dict):
        return "", ""
    return str(published_at.get("value") or ""), str(published_at.get("provenance") or "")


def _item_publisher(item: Dict[str, Any]) -> str:
    value = _path_value(item, ("paper", "publisher")) or _path_value(item, ("news", "publisher"))
    return str(value) if value else ""


def _item_raw_id(item: Dict[str, Any]) -> str:
    value = (
        _path_value(item, ("paper", "paper_id"))
        or _path_value(item, ("paper", "section_id"))
        or _path_value(item, ("news", "article_id"))
    )
    return str(value) if value else ""


def _item_paper_id(item: Dict[str, Any]) -> str:
    value = _path_value(item, ("paper", "paper_id")) or _path_value(item.get("raw"), ("paper", "id"))
    return str(value) if value else ""


def _item_section_id(item: Dict[str, Any]) -> str:
    value = _path_value(item, ("paper", "section_id")) or _path_value(item.get("raw"), ("section", "id"))
    return str(value) if value else ""


def _item_event_id(item: Dict[str, Any]) -> str:
    value = _path_value(item, ("news", "event_id"))
    return str(value) if value else ""


def _item_keywords(item: Dict[str, Any]) -> List[str]:
    keywords: List[str] = []
    seen = set()
    for value in _keyword_values(item):
        for keyword in _normalize_keyword_value(value):
            key = keyword.lower()
            if key in seen:
                continue
            seen.add(key)
            keywords.append(keyword)
    return keywords


def _item_keyword_set(item: Dict[str, Any]) -> set[str]:
    keywords = {keyword.lower() for keyword in _item_keywords(item)}
    if keywords:
        return keywords
    return set(_keywords([item], limit=12))


def _keyword_values(item: Dict[str, Any]) -> List[Any]:
    return [item.get("keywords")]


def _normalize_keyword_value(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, dict):
        value = value.get("name") or value.get("label") or value.get("title") or value.get("keyword") or value.get("term")
    if isinstance(value, (list, tuple, set)):
        keywords: List[str] = []
        for child in value:
            keywords.extend(_normalize_keyword_value(child))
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


def _path_value(value: Any, path: Tuple[str, ...]) -> Any:
    current = value
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _item_score(item: Dict[str, Any]) -> float:
    try:
        return float(item.get("score", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _format_study_period(item: Dict[str, Any]) -> str:
    start, end, provenance = _item_study_period(item)
    if not (start or end):
        return ""
    first = start or end
    last = end or start
    label = str(first) if first == last else f"{first}-{last}"
    return f"{label} ({provenance or 'structured'})"


def _term_category(term: str) -> str:
    lowered = term.lower()
    if any(word in lowered for word in ("pco2", "co2", "temperature", "warming", "heat", "ph", "salinity", "oxygen", "hypoxia", "nutrient", "acidification")):
        return "Environmental drivers"
    if any(word in lowered for word in ("rate", "height", "morphology", "bleaching", "mortality", "growth", "density", "cover", "response", "calcification")):
        return "Measurements / responses"
    if any(word in lowered for word in ("coral", "reef", "algae", "symbiodiniaceae", "siderastrea", "polyp", "ecosystem")):
        return "Organisms / systems"
    if any(word in lowered for word in ("chemistry", "fluid", "carbonate", "saturation", "diffusion", "photosynthesis", "oxidative", "reactive", "symbiotic", "regulation", "buffer")):
        return "Mechanisms / processes"
    return "Other related concepts"


def _clean_year(value: Any) -> Any:
    if value is None:
        return None
    match = re.search(r"\b(?:18|19|20)\d{2}\b", str(value))
    if not match:
        return None
    return int(match.group(0))


def _wiki_context_definition(response: Any) -> str:
    for context in _find_wiki_contexts(response):
        text = _full_text(context)
        definition = _definition_like_sentence(text)
        if definition:
            return definition
        if text:
            return text
    return ""


def _related_entity_lines(response: Any) -> List[str]:
    relations = _extract_related_relations(response)
    if not relations:
        return [
            "No explicit knowledge-graph entity relations were found in the saved `wiki_context`."
        ]
    lines = [
        "These entities come from explicit semantic relations in the saved `wiki_context`, not from keyword frequency.",
        "",
    ]
    for source, relation, target in relations[:12]:
        lines.append(f"- `{source}` --`{relation}`--> `{target}`")
    return lines


def _extract_related_relations(response: Any) -> List[Tuple[str, str, str]]:
    relations: List[Tuple[str, str, str]] = []
    seen = set()
    pattern = re.compile(r"^\s*-\s*(.+?)\s+--(.+?)-->\s+(.+?)(?::\s+.*)?$")
    for context in _find_wiki_contexts(response):
        for line in context.splitlines():
            match = pattern.match(line)
            if not match:
                continue
            source, relation, target = (part.strip() for part in match.groups())
            key = (source.lower(), relation.lower(), target.lower())
            if key in seen:
                continue
            seen.add(key)
            relations.append((source, relation, target))
    return relations


def _find_wiki_contexts(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "wiki_context":
                if isinstance(child, str):
                    yield child
                elif isinstance(child, list):
                    for item in child:
                        if isinstance(item, str):
                            yield item
                        elif isinstance(item, dict):
                            text = item.get("text") or item.get("summary") or item.get("content")
                            if isinstance(text, str):
                                yield text
                elif isinstance(child, dict):
                    text = child.get("text") or child.get("summary") or child.get("content")
                    if isinstance(text, str):
                        yield text
            else:
                yield from _find_wiki_contexts(child)
    elif isinstance(value, list):
        for child in value:
            yield from _find_wiki_contexts(child)


def _definition_like_sentence(text: str) -> str:
    for sentence in re.split(r"(?<=[.!?。！？])\s+", text.strip()):
        lowered = sentence.lower()
        if " is " in lowered or " refers to " in lowered or " are " in lowered or " means " in lowered:
            return sentence.strip()
    return ""


def _keywords(items: Iterable[Dict[str, Any]], *, limit: int) -> List[str]:
    item_list = list(items)
    keyword_counts = Counter(
        keyword.lower()
        for item in item_list
        for keyword in _item_keywords(item)
        if len(keyword.strip()) >= 3
    )
    if keyword_counts:
        return [term for term, _ in keyword_counts.most_common(limit)]

    text = " ".join(
        " ".join(str(part) for part in (item.get("title"), item.get("summary")) if part)
        for item in item_list
    )
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", text.lower())
    stopwords = {
        "about",
        "after",
        "also",
        "analysis",
        "based",
        "between",
        "coral",
        "does",
        "during",
        "evidence",
        "from",
        "have",
        "into",
        "marine",
        "news",
        "ocean",
        "paper",
        "recent",
        "report",
        "section",
        "study",
        "that",
        "their",
        "this",
        "through",
        "using",
        "with",
    }
    counts = Counter(token for token in tokens if token not in stopwords and len(token) >= 4)
    return [term for term, _ in counts.most_common(limit)]


def _extract_years(text: str) -> List[str]:
    years = re.findall(r"\b(?:18|19|20)\d{2}\b", text)
    return sorted(set(years))


def _extract_contextual_time_mentions(text: str) -> List[str]:
    source = str(text or "")
    mentions: List[str] = []
    range_pattern = re.compile(
        r"\b(?:from\s+)?(?:[A-Z][a-z]+\s+)?((?:18|19|20)\d{2})\s+"
        r"(?:to|through|-|–|—)\s+"
        r"(?:[A-Z][a-z]+\s+)?((?:18|19|20)\d{2})\b"
    )
    for match in range_pattern.finditer(source):
        start, end = match.groups()
        mentions.append(start if start == end else f"{start}-{end}")
    for year in _extract_years(source):
        if not any(year in mention for mention in mentions):
            mentions.append(year)
    return mentions


def _unique_contextual_mentions(
    mentions: List[Tuple[str, Dict[str, Any]]],
) -> List[Tuple[str, Dict[str, Any]]]:
    seen = set()
    unique: List[Tuple[str, Dict[str, Any]]] = []
    for mention, item in mentions:
        key = (mention, item.get("title"))
        if key in seen:
            continue
        seen.add(key)
        unique.append((mention, item))
    return unique[:12]
