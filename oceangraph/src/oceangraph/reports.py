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
) -> str:
    items = evidence.get("items", [])
    if report_type == "literature":
        lines = _render_literature_report(metadata, items)
    elif report_type == "event":
        lines = _render_event_report(metadata, items)
    elif report_type == "concept":
        lines = _render_concept_report(metadata, items)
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


def _render_concept_report(metadata: Dict[str, Any], items: List[Dict[str, Any]]) -> List[str]:
    paper_items = _paper_items(items)
    news_items = _news_items(items)
    lines = _report_header("concept", metadata, items)
    lines.extend(["## Working Definition", ""])
    terms = _keywords(items, limit=5)
    if terms:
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
            "- Timeline signals are extracted from titles and summaries; they are not a statistical trend model.",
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
        f"   - source: `{source}`; type: `{item_type}`; score: `{score}`",
    ]
    if summary:
        lines.append(f"   - summary: {summary}")
    if url:
        lines.append(f"   - url: {url}")
    lines.append("")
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
        "| Rank | Source | Type | Title | Score |",
        "|---:|---|---|---|---:|",
    ]
    if not items:
        lines.append("| - | - | - | No evidence items available | - |")
        return lines
    for item in items[:20]:
        lines.append(
            "| {rank} | {source} | {type} | {title} | {score} |".format(
                rank=item.get("rank", ""),
                source=_escape_table(item.get("source", "")),
                type=_escape_table(item.get("type", "")),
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
        suffix = f" - {url}" if url else ""
        lines.append(f"- {title} (`{source}`){suffix}")
    return lines


def _alignment_lines(paper_items: List[Dict[str, Any]], news_items: List[Dict[str, Any]]) -> List[str]:
    if not paper_items or not news_items:
        return ["No cross-source alignment can be suggested without both paper/wiki and news/wiki evidence."]
    alignments: List[Tuple[int, Dict[str, Any], Dict[str, Any], List[str]]] = []
    for paper in paper_items:
        paper_terms = set(_keywords([paper], limit=12))
        for news in news_items:
            shared = sorted(paper_terms & set(_keywords([news], limit=12)))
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
    signals: List[Tuple[str, str]] = []
    for item in items:
        text = " ".join(str(part) for part in (item.get("title"), item.get("summary")) if part)
        years = _extract_years(text)
        for year in years:
            signals.append((year, item.get("title") or _compact(text, 90)))
    if not signals:
        return ["No year-like timeline signals were extracted from titles or summaries."]
    lines = []
    seen = set()
    for year, title in sorted(signals, key=lambda pair: pair[0])[:12]:
        key = (year, title)
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"- **{year}**: {title}")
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


def _keywords(items: Iterable[Dict[str, Any]], *, limit: int) -> List[str]:
    text = " ".join(
        " ".join(str(part) for part in (item.get("title"), item.get("summary")) if part)
        for item in items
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
