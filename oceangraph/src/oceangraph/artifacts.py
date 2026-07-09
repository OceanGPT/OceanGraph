from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from .evidence import EVIDENCE_SCHEMA_VERSION
from .reports import render_summary, render_workflow_report


ARTIFACT_FILES = [
    "request.json",
    "response.json",
    "evidence.json",
    "summary.md",
    "metadata.json",
]
ARTIFACT_CONTRACT_VERSION = "1.0"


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
    evidence: Dict[str, Any],
    duration_seconds: float,
    status: str,
    http_status: Any = None,
    error: str = "",
    invocation: Optional[Dict[str, Any]] = None,
) -> Path:
    run_id = new_run_id()
    run_dir = Path(runs_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    request = {
        "method": "POST",
        "endpoint": endpoint,
        "body": request_body,
    }
    created_at = utc_now_iso()
    source_counts = _evidence_counts_by_source(evidence)
    metadata = {
        "artifact_contract_version": ARTIFACT_CONTRACT_VERSION,
        "evidence_schema_version": evidence.get("schema_version", "legacy"),
        "run_id": run_id,
        "command": command,
        "query": query,
        "source": source,
        "endpoint": endpoint,
        "base_url": base_url,
        "created_at": created_at,
        "updated_at": created_at,
        "duration_seconds": round(duration_seconds, 3),
        "status": status,
        "http_status": http_status,
        "error": error,
        "evidence_count": sum(source_counts.values()),
        "evidence_counts_by_source": source_counts,
        "invocation": invocation or {"kind": "command", "name": command},
        "artifact_files": list(ARTIFACT_FILES),
        "derived_artifacts": [],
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
        evidence_path = child / "evidence.json"
        if "evidence_count" not in metadata and evidence_path.exists():
            evidence = read_json(evidence_path)
            _refresh_evidence_counts(metadata, evidence)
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
    generated_at = utc_now_iso()
    metadata["artifact_contract_version"] = metadata.get(
        "artifact_contract_version",
        ARTIFACT_CONTRACT_VERSION,
    )
    metadata["updated_at"] = generated_at
    metadata["summary_generated_at"] = generated_at
    metadata.setdefault(
        "invocation",
        {"kind": "command", "name": str(metadata.get("command") or "unknown")},
    )
    _refresh_evidence_counts(metadata, evidence)
    _refresh_artifact_files(run_dir, metadata)
    summary = render_summary(metadata=metadata, request=request, evidence=evidence)
    report_path = run_dir / "summary.md"
    report_path.write_text(summary, encoding="utf-8")
    _write_json(run_dir / "metadata.json", metadata)
    return report_path


def build_workflow_report(run_dir: Path, report_type: str) -> Path:
    evidence = read_json(run_dir / "evidence.json")
    if evidence.get("schema_version") != EVIDENCE_SCHEMA_VERSION:
        raise ValueError(
            f"Run uses unsupported evidence schema; expected {EVIDENCE_SCHEMA_VERSION}. "
            "Run a new query with the current CLI."
        )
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
    _record_derived_report(run_dir, metadata, evidence, report_type, report_path.name)
    rebuild_report(run_dir)
    return report_path


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: Path, data: Any) -> None:
    Path(path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def _evidence_counts_by_source(evidence: Dict[str, Any]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for item in evidence.get("items", []):
        source = str(item.get("source") or "unknown")
        counts[source] = counts.get(source, 0) + 1
    return counts


def _refresh_evidence_counts(metadata: Dict[str, Any], evidence: Dict[str, Any]) -> None:
    counts = _evidence_counts_by_source(evidence)
    metadata["evidence_count"] = sum(counts.values())
    metadata["evidence_counts_by_source"] = counts


def _refresh_artifact_files(run_dir: Path, metadata: Dict[str, Any]) -> None:
    existing = {path.name for path in run_dir.iterdir() if path.is_file()}
    ordered = [name for name in ARTIFACT_FILES if name in existing or name == "metadata.json"]
    ordered.extend(sorted(existing.difference(ordered)))
    metadata["artifact_files"] = ordered


def _record_derived_report(
    run_dir: Path,
    metadata: Dict[str, Any],
    evidence: Dict[str, Any],
    report_type: str,
    filename: str,
) -> None:
    generated_at = utc_now_iso()
    derived = [
        item
        for item in metadata.get("derived_artifacts", [])
        if not (item.get("kind") == "report" and item.get("report_type") == report_type)
    ]
    derived.append(
        {
            "kind": "report",
            "report_type": report_type,
            "file": filename,
            "generated_at": generated_at,
            "mode": "deterministic",
            "inputs": ["metadata.json", "response.json", "evidence.json"],
        }
    )
    metadata["artifact_contract_version"] = metadata.get(
        "artifact_contract_version",
        ARTIFACT_CONTRACT_VERSION,
    )
    metadata["updated_at"] = generated_at
    metadata["derived_artifacts"] = derived
    metadata.setdefault(
        "invocation",
        {"kind": "command", "name": str(metadata.get("command") or "unknown")},
    )
    _refresh_evidence_counts(metadata, evidence)
    _refresh_artifact_files(run_dir, metadata)
    _write_json(run_dir / "metadata.json", metadata)
