from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Tuple


def render_summary(
    *,
    metadata: Dict[str, Any],
    request: Dict[str, Any],
    evidence: Dict[str, List[Dict[str, Any]]],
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
    evidence: Dict[str, List[Dict[str, Any]]],
    response: Any = None,
) -> str:
    items = evidence.get("items", [])
    if report_type == "literature":
        lines = _render_literature_report(metadata, items)
    elif report_type == "event":
        lines = _render_event_report(metadata, items)
    elif report_type == "concept":
        lines = _render_concept_report(metadata, items, response=response)
    elif report_type == "paper-news":
        lines = _render_paper_news_report(metadata, items)
    elif report_type == "trend":
        lines = _render_trend_report(metadata, items)
    else:
        lines = _render_generic_workflow_report(report_type, metadata, items)
    return "\n".join(lines) + "\n"


def _render_literature_report(metadata: Dict[str, Any], items: List[Dict[str, Any]]) -> List[str]:
    paper_items = _paper_items(items) or items
    lines = _report_header("literature", metadata, items)
    lines.extend(
        [
            "## Research Question",
            "",
            f"What evidence does OceanGraph provide for: {metadata.get('query', '')}?",
            "",
            "## Evidence-Based Takeaways",
            "",
        ]
    )
    lines.extend(_takeaway_lines(paper_items, empty="No paper evidence was normalized for this run."))
    lines.extend(
        [
            "",
            "## Paper Evidence",
            "",
        ]
    )
    lines.extend(_evidence_cards(paper_items, empty="No paper/wiki evidence items are available."))
    lines.extend(
        [
            "",
            "## Mechanisms Mentioned",
            "",
        ]
    )
    lines.extend(_keyword_lines(paper_items, fallback="No stable mechanism terms could be extracted from the saved evidence."))
    lines.extend(_evidence_table_section(items))
    lines.extend(_caveats(report_kind="literature review material"))
    return lines


def _render_event_report(metadata: Dict[str, Any], items: List[Dict[str, Any]]) -> List[str]:
    news_items = _news_items(items) or items
    lines = _report_header("event", metadata, items)
    lines.extend(["## Event Snapshot", ""])
    if news_items:
        top = news_items[0]
        lines.append(f"- Primary saved event/source: {top.get('title') or 'Untitled evidence'}")
        if _item_date(top):
            lines.append(f"- Date: {_item_date(top)}")
        if _item_publisher(top):
            lines.append(f"- News/source publisher: {_item_publisher(top)}")
        event_id = _item_event_id(top) or _item_raw_id(top)
        if event_id:
            lines.append(f"- Event/raw id: `{event_id}`")
        if top.get("summary"):
            lines.append(f"- Evidence summary: {_compact(top.get('summary'), 420)}")
        lines.append(f"- Source mix: {_format_counts(_count_by(items, 'source'))}")
    else:
        lines.append("No event evidence was normalized for this run.")
    lines.extend(["", "## Source Articles", ""])
    lines.extend(_evidence_cards(news_items, empty="No news/wiki evidence items are available."))
    lines.extend(["", "## Reported Impacts", ""])
    lines.extend(_impact_lines(news_items))
    lines.extend(["", "## Related Concepts", ""])
    lines.extend(_keyword_lines(news_items, fallback="No stable related concepts could be extracted from the saved evidence."))
    if not items:
        lines.extend(_empty_event_guidance())
    lines.extend(_evidence_table_section(items))
    lines.extend(_caveats(report_kind="event analysis material"))
    return lines


def _render_concept_report(metadata: Dict[str, Any], items: List[Dict[str, Any]], *, response: Any = None) -> List[str]:
    paper_items = _paper_items(items)
    news_items = _news_items(items)
    lines = _report_header("concept", metadata, items)
    lines.extend(["## Working Definition", ""])
    wiki_definition = _wiki_context_definition(response)
    terms = _keywords(items, limit=5)
    if wiki_definition:
        lines.append(f"Wiki-context definition: {_compact(wiki_definition, 700)}")
        if terms:
            lines.append("")
            lines.append(f"Evidence-linked terms: {', '.join(f'`{term}`' for term in terms)}.")
    elif terms:
        lines.append(
            "Use this as a source-backed concept brief. The saved evidence links "
            f"`{metadata.get('query', '')}` with: {', '.join(f'`{term}`' for term in terms)}."
        )
    else:
        lines.append(f"Use this as a source-backed concept brief for `{metadata.get('query', '')}`.")
    lines.extend(["", "## Core Mechanisms", ""])
    lines.extend(_keyword_lines(items, fallback="No stable mechanism terms could be extracted from the saved evidence."))
    lines.extend(["", "## Scientific Evidence", ""])
    lines.extend(_evidence_cards(paper_items, empty="No paper/wiki evidence items are available."))
    lines.extend(["", "## Recent Events / Public Signals", ""])
    lines.extend(_evidence_cards(news_items, empty="No news/wiki evidence items are available."))
    lines.extend(["", "## Evidence To Cite", ""])
    lines.extend(_citation_lines(items))
    lines.extend(_evidence_table_section(items))
    lines.extend(_caveats(report_kind="concept brief"))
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
            "## Paper Mechanisms",
            "",
        ]
    )
    lines.extend(_evidence_cards(paper_items, empty="No paper/wiki evidence items are available."))
    lines.extend(["", "## News Events", ""])
    lines.extend(_evidence_cards(news_items, empty="No news/wiki evidence items are available."))
    lines.extend(["", "## Possible Alignments", ""])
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


def _render_trend_report(metadata: Dict[str, Any], items: List[Dict[str, Any]]) -> List[str]:
    paper_items = _paper_items(items)
    news_items = _news_items(items)
    lines = _report_header("trend", metadata, items)
    lines.extend(
        [
            "## Trend Question",
            "",
            f"What timeline or direction signals appear in the saved evidence for: {metadata.get('query', '')}?",
            "",
            "## Timeline Signals",
            "",
        ]
    )
    lines.extend(_time_source_legend())
    lines.extend(_timeline_lines(items))
    lines.extend(["", "## Long-Run Evidence", ""])
    lines.extend(_evidence_cards(paper_items, empty="No paper/wiki evidence items are available."))
    lines.extend(["", "## Recent Signals", ""])
    lines.extend(_evidence_cards(news_items, empty="No news/wiki evidence items are available."))
    lines.extend(
        [
            "",
            "## Interpretation Cautions",
            "",
            "- Publication years, study periods, event dates, and news publication times are shown separately because they describe different things.",
            "- Study periods marked `text_inferred` were extracted from year ranges in titles or summaries and should be verified in the original paper.",
            "- A news publication time is not treated as the event date. Missing event dates remain missing.",
            "- Contextual years are text mentions, not automatically observations or event dates.",
            "- These time signals are not a statistical trend model.",
            "- Use original sources before making claims about rates, frequencies, or long-term direction.",
            "- If the evidence is sparse, rerun with broader wording or a larger `--top-k`.",
        ]
    )
    lines.extend(_evidence_table_section(items))
    lines.extend(_caveats(report_kind="trend evidence material"))
    return lines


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
    lines = [
        f"{item.get('rank', '-')}. **{title}**",
        f"   - source: `{source}`",
        f"   - type: `{item_type}`",
        f"   - score: `{score}`",
    ]
    lines.extend(_item_metadata_lines(item))
    if summary:
        lines.append(f"   - summary: {summary}")
    if url:
        lines.append(f"   - url: {url}")
    lines.append("")
    return lines


def _item_metadata_lines(item: Dict[str, Any]) -> List[str]:
    lines: List[str] = []
    publication_year, publication_source = _item_publication_year(item)
    study_start, study_end, study_source = _item_study_period(item)
    event_date, event_source = _item_event_date(item)
    news_published_at, news_source = _item_news_published_at(item)
    publisher = _item_publisher(item)
    raw_id = _item_raw_id(item)
    keywords = _item_keywords(item)
    if publication_year:
        lines.append(f"   - publication_year: `{publication_year}` ({publication_source or 'structured'})")
    if study_start or study_end:
        start = study_start or study_end
        end = study_end or study_start
        period = str(start) if start == end else f"{start}-{end}"
        lines.append(f"   - study_period: `{period}` ({study_source or 'structured'})")
    if event_date:
        lines.append(f"   - event_date: `{event_date}` ({event_source or 'structured'})")
    if news_published_at:
        lines.append(
            f"   - news_published_at: `{news_published_at}` "
            f"({news_source or 'structured'})"
        )
    if publisher:
        lines.append(f"   - publisher: `{publisher}`")
    if raw_id:
        lines.append(f"   - raw_id: `{raw_id}`")
    if keywords:
        lines.append("   - keywords: " + ", ".join(f"`{keyword}`" for keyword in keywords[:8]))
    return lines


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
        lines.append(f"- **{title}**: {_compact(summary, 280)}")
    return lines


def _impact_lines(items: List[Dict[str, Any]]) -> List[str]:
    if not items:
        return ["No reported impact statements are available because no event evidence was normalized."]
    impact_words = ("impact", "affect", "damage", "risk", "loss", "bleaching", "mortality", "warming", "heatwave", "decline")
    lines = []
    for item in items[:8]:
        text = _summary_text(item)
        if any(word in text.lower() for word in impact_words):
            lines.append(f"- **{item.get('title') or 'Evidence item'}**: {_compact(text, 260)}")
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


def _compact(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def _item_metadata_bits(item: Dict[str, Any]) -> List[str]:
    bits = []
    publication_year, _ = _item_publication_year(item)
    study_start, study_end, study_source = _item_study_period(item)
    event_date, _ = _item_event_date(item)
    news_published_at, _ = _item_news_published_at(item)
    date_or_year = _item_date_or_year(item)
    publisher = _item_publisher(item)
    raw_id = _item_raw_id(item)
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
    if date_or_year and not any((publication_year, study_start, study_end, event_date, news_published_at)):
        bits.append(f"date/year={date_or_year}")
    if publisher:
        bits.append(f"publisher={publisher}")
    if raw_id:
        bits.append(f"raw_id={raw_id}")
    if keywords:
        bits.append("keywords=" + ", ".join(keywords[:5]))
    return bits


def _item_date_or_year(item: Dict[str, Any]) -> str:
    return _item_date(item) or (str(_item_year(item)) if _item_year(item) else "")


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
    if not details:
        fallback = _item_date_or_year(item)
        if fallback:
            details.append(f"unclassified={fallback}")
    return "; ".join(details)


def _item_year(item: Dict[str, Any]) -> Any:
    value = item.get("year")
    if value:
        return value
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    for path in (
        ("year",),
        ("publication_year",),
        ("published_year",),
        ("paper", "year"),
        ("paper", "publication_year"),
        ("paper", "published_year"),
        ("event", "year"),
        ("article", "year"),
    ):
        year = _clean_year(_path_value(raw, path))
        if year:
            return year
    return None


def _item_publication_year(item: Dict[str, Any]) -> Tuple[Any, str]:
    value = item.get("publication_year")
    if value:
        provenance = item.get("time_provenance")
        source = provenance.get("publication_year", "") if isinstance(provenance, dict) else ""
        return value, source
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    for path in (
        ("publication_year",),
        ("published_year",),
        ("paper", "publication_year"),
        ("paper", "published_year"),
        ("paper", "year"),
    ):
        year = _clean_year(_path_value(raw, path))
        if year:
            return year, "raw." + ".".join(path)
    if item.get("source") == "paper_wiki":
        year = _clean_year(item.get("year"))
        if year:
            return year, "legacy normalized year"
    return None, ""


def _item_study_period(item: Dict[str, Any]) -> Tuple[Any, Any, str]:
    start = _clean_year(item.get("study_start_year"))
    end = _clean_year(item.get("study_end_year"))
    provenance = item.get("time_provenance")
    source = provenance.get("study_period", "") if isinstance(provenance, dict) else ""
    if start or end:
        return start, end, source
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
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
    raw_start = _first_path_year(raw, start_paths)
    raw_end = _first_path_year(raw, end_paths)
    if raw_start or raw_end:
        return raw_start, raw_end, "raw structured fields"
    if item.get("source") != "paper_wiki":
        return None, None, ""
    text = " ".join(str(part) for part in (item.get("title"), item.get("summary")) if part)
    period = _extract_year_range(text)
    if period:
        return period[0], period[1], "text_inferred"
    return None, None, ""


def _item_event_date(item: Dict[str, Any]) -> Tuple[str, str]:
    value = item.get("event_date")
    provenance = item.get("time_provenance")
    source = provenance.get("event_date", "") if isinstance(provenance, dict) else ""
    if value:
        return str(value), source
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    for path in (
        ("event_date",),
        ("event_start_date",),
        ("occurred_at",),
        ("occurrence_date",),
        ("event", "event_date"),
        ("event", "date"),
        ("event", "start_date"),
        ("event", "occurred_at"),
    ):
        candidate = _path_value(raw, path)
        if isinstance(candidate, (str, int, float)) and str(candidate).strip():
            return str(candidate).strip(), "raw." + ".".join(path)
    return "", ""


def _item_news_published_at(item: Dict[str, Any]) -> Tuple[str, str]:
    value = item.get("news_published_at")
    provenance = item.get("time_provenance")
    source = provenance.get("news_published_at", "") if isinstance(provenance, dict) else ""
    if value:
        return str(value), source
    if item.get("source") != "news_wiki":
        return "", ""
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    for path in (
        ("news_published_at",),
        ("published_at",),
        ("published_date",),
        ("publication_date",),
        ("article", "published_at"),
        ("article", "publication_date"),
        ("article", "date"),
        ("date",),
    ):
        candidate = _path_value(raw, path)
        if isinstance(candidate, (str, int, float)) and str(candidate).strip():
            label = "raw." + ".".join(path)
            if path == ("date",):
                label += " (assumed news publication time)"
            return str(candidate).strip(), label
    return "", ""


def _item_date(item: Dict[str, Any]) -> str:
    value = item.get("date")
    if value:
        return str(value)
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    for path in (
        ("date",),
        ("published_at",),
        ("published_date",),
        ("publication_date",),
        ("created_at",),
        ("paper", "date"),
        ("paper", "publication_date"),
        ("paper", "published_at"),
        ("event", "date"),
        ("event", "start_date"),
        ("article", "date"),
        ("article", "published_at"),
        ("source", "date"),
    ):
        candidate = _path_value(raw, path)
        if isinstance(candidate, (str, int, float)) and str(candidate).strip():
            return str(candidate).strip()
    return ""


def _item_publisher(item: Dict[str, Any]) -> str:
    value = item.get("publisher")
    if value:
        return str(value)
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    for path in (
        ("publisher",),
        ("news_source",),
        ("source_name",),
        ("journal",),
        ("venue",),
        ("provider",),
        ("outlet",),
        ("paper", "publisher"),
        ("paper", "journal"),
        ("paper", "venue"),
        ("source", "name"),
        ("article", "source"),
        ("article", "publisher"),
        ("event", "source"),
    ):
        candidate = _path_value(raw, path)
        if isinstance(candidate, dict):
            candidate = candidate.get("name") or candidate.get("title")
        if isinstance(candidate, (str, int, float)) and str(candidate).strip():
            return str(candidate).strip()
    return ""


def _item_raw_id(item: Dict[str, Any]) -> str:
    value = item.get("raw_id")
    if value:
        return str(value)
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    for path in (
        ("raw_id",),
        ("id",),
        ("event_id",),
        ("paper_id",),
        ("section_id",),
        ("uid",),
        ("uuid",),
        ("paper", "id"),
        ("section", "id"),
        ("event", "id"),
        ("article", "id"),
        ("entity", "id"),
    ):
        candidate = _path_value(raw, path)
        if isinstance(candidate, (str, int, float)) and str(candidate).strip():
            return str(candidate).strip()
    return ""


def _item_event_id(item: Dict[str, Any]) -> str:
    value = item.get("event_id")
    if value:
        return str(value)
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    for path in (("event_id",), ("event", "id")):
        candidate = _path_value(raw, path)
        if isinstance(candidate, (str, int, float)) and str(candidate).strip():
            return str(candidate).strip()
    return ""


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
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    return [
        item.get("keywords"),
        _path_value(raw, ("keywords",)),
        _path_value(raw, ("concepts",)),
        _path_value(raw, ("tags",)),
        _path_value(raw, ("section", "keywords")),
        _path_value(raw, ("paper", "keywords")),
        _path_value(raw, ("event", "keywords")),
        _path_value(raw, ("entity", "keywords")),
    ]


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


def _clean_year(value: Any) -> Any:
    if value is None:
        return None
    match = re.search(r"\b(?:18|19|20)\d{2}\b", str(value))
    if not match:
        return None
    return int(match.group(0))


def _wiki_context_definition(response: Any) -> str:
    for context in _find_wiki_contexts(response):
        text = _compact(context, 1200)
        definition = _definition_like_sentence(text)
        if definition:
            return definition
        if text:
            return text
    return ""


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
    end = (start // 100) * 100 + int(end_text) if len(end_text) == 2 else int(end_text)
    if end < start or end - start > 200:
        return None
    return start, end


def _first_path_year(value: Dict[str, Any], paths: Iterable[Tuple[str, ...]]) -> Any:
    for path in paths:
        year = _clean_year(_path_value(value, path))
        if year:
            return year
    return None
