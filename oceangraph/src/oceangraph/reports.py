from __future__ import annotations

from typing import Any, Dict, List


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
    title = _report_title(report_type)
    lines = [
        f"# {title}",
        "",
        "## Run Context",
        "",
        f"- run_id: `{metadata.get('run_id', '')}`",
        f"- command: `{metadata.get('command', '')}`",
        f"- query: {metadata.get('query', '')}",
        f"- source: {metadata.get('source', '')}",
        f"- status: {metadata.get('status', '')}",
        f"- evidence_count: {len(items)}",
        "",
        "## Answer-Ready Notes",
        "",
    ]
    lines.extend(_report_notes(report_type, items))
    lines.extend(
        [
            "",
            "## Evidence Table",
            "",
            "| Rank | Source | Type | Title | Score |",
            "|---:|---|---|---|---:|",
        ]
    )
    if not items:
        lines.append("| - | - | - | No evidence items available | - |")
    else:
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
    lines.extend(
        [
            "",
            "## Evidence Details",
            "",
        ]
    )
    if not items:
        lines.append("No evidence details available.")
    else:
        for item in items[:10]:
            lines.extend(_render_item(item))
    lines.extend(
        [
            "",
            "## Caveats",
            "",
            "- This report is generated only from saved local run artifacts.",
            "- It does not call the OceanGraph API again.",
            "- Treat the report as source-backed notes, not as a final scientific conclusion.",
        ]
    )
    return "\n".join(lines) + "\n"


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
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))


def _escape_table(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()
