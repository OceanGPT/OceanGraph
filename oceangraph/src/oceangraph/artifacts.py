from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from .reports import render_summary, render_workflow_report


ARTIFACT_FILES = [
    "request.json",
    "response.json",
    "evidence.json",
    "summary.md",
    "metadata.json",
]


def new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{uuid4().hex[:8]}"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def save_run_artifacts(
    *,
    runs_dir: Path,
    command: str,
    query: str,
    source: str,
    endpoint: str,
    base_url: str,
    request_body: Dict[str, Any],
    response: Any,
    evidence: Dict[str, List[Dict[str, Any]]],
    duration_seconds: float,
    status: str,
    http_status: Any = None,
    error: str = "",
) -> Path:
    run_id = new_run_id()
    run_dir = Path(runs_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    request = {
        "method": "POST",
        "endpoint": endpoint,
        "body": request_body,
    }
    metadata = {
        "run_id": run_id,
        "command": command,
        "query": query,
        "source": source,
        "endpoint": endpoint,
        "base_url": base_url,
        "created_at": utc_now_iso(),
        "duration_seconds": round(duration_seconds, 3),
        "status": status,
        "http_status": http_status,
        "error": error,
        "artifact_files": ARTIFACT_FILES,
    }
    summary = render_summary(metadata=metadata, request=request, evidence=evidence)
    _write_json(run_dir / "request.json", request)
    _write_json(run_dir / "response.json", response)
    _write_json(run_dir / "evidence.json", evidence)
    (run_dir / "summary.md").write_text(summary, encoding="utf-8")
    _write_json(run_dir / "metadata.json", metadata)
    return run_dir


def list_runs(runs_dir: Path) -> List[Dict[str, Any]]:
    root = Path(runs_dir)
    if not root.exists():
        return []
    runs: List[Dict[str, Any]] = []
    for child in root.iterdir():
        if not child.is_dir():
            continue
        metadata_path = child / "metadata.json"
        if not metadata_path.exists():
            continue
        metadata = read_json(metadata_path)
        metadata["_path"] = str(child)
        runs.append(metadata)
    return sorted(runs, key=lambda item: item.get("created_at", ""), reverse=True)


def find_run_dir(runs_dir: Path, run_id: str) -> Path:
    run_dir = Path(runs_dir) / run_id
    if not run_dir.exists():
        raise FileNotFoundError(f"Run not found: {run_id}")
    return run_dir


def rebuild_report(run_dir: Path) -> Path:
    request = read_json(run_dir / "request.json")
    evidence = read_json(run_dir / "evidence.json")
    metadata = read_json(run_dir / "metadata.json")
    summary = render_summary(metadata=metadata, request=request, evidence=evidence)
    report_path = run_dir / "summary.md"
    report_path.write_text(summary, encoding="utf-8")
    return report_path


def build_workflow_report(run_dir: Path, report_type: str) -> Path:
    evidence = read_json(run_dir / "evidence.json")
    metadata = read_json(run_dir / "metadata.json")
    response_path = run_dir / "response.json"
    response = read_json(response_path) if response_path.exists() else None
    report = render_workflow_report(
        report_type=report_type,
        metadata=metadata,
        evidence=evidence,
        response=response,
    )
    report_path = run_dir / f"report-{report_type}.md"
    report_path.write_text(report, encoding="utf-8")
    return report_path


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: Path, data: Any) -> None:
    Path(path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
