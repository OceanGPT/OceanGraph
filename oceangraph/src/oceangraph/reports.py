from __future__ import annotations

from typing import Any, Dict, Iterable, List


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

