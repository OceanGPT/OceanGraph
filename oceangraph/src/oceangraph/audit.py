from __future__ import annotations

from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4


EVENT_SCHEMA_VERSION = "1.0"
SUMMARY_SCHEMA_VERSION = "1.0"
AUDIT_EVENT_TYPE = "operation_audit"
STAGES = {
    "retrieval",
    "normalization",
    "synthesis",
    "analysis",
    "orchestration",
    "web_job",
}
EVENT_STATUSES = {"started", "success", "partial", "failed", "skipped", "cancelled"}
TERMINAL_STATUSES = EVENT_STATUSES - {"started"}
ERROR_CLASSES = {
    "authentication",
    "authorization",
    "rate_limit",
    "connection",
    "timeout",
    "server",
    "request",
    "schema",
    "parse",
    "data_quality",
    "budget_exhausted",
    "user_cancelled",
    "capability",
    "unknown",
}
RECOVERY_DECISIONS = {
    "none",
    "retry_recommended",
    "resume_checkpoint",
    "manual_action",
    "abort",
}
PROVIDER_ID_STATUSES = {"provided", "not_returned", "unavailable_before_headers"}
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)((?:oceangraph_)?api[_-]?key|authorization|access[_-]?token|token|cookie)"
    r"(\s*[:=]\s*)([^\s,;]+)"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[^\s,;]+")
_URL = re.compile(r"https?://[^\s\]\[(){}<>\"']+")
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


class AuditError(ValueError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sanitize_error_message(value: Any, *, max_length: int = 500) -> str:
    """Return a bounded diagnostic string without credentials or URL query values."""
    text = str(value or "").replace("\r", " ").replace("\n", " ")
    text = _BEARER.sub("Bearer [redacted]", text)
    text = _SECRET_ASSIGNMENT.sub(lambda match: f"{match.group(1)}{match.group(2)}[redacted]", text)
    text = _URL.sub(_redact_url_query, text)
    text = " ".join(text.split())
    if len(text) > max_length:
        text = text[: max(0, max_length - 14)].rstrip() + "…[truncated]"
    return text


def classify_error(*, code: Any = None, http_status: Any = None) -> str:
    normalized = str(code or "").strip().lower().replace("-", "_")
    status = _optional_http_status(http_status)
    if status == 401 or normalized in {"missing_api_key", "authentication", "unauthorized"}:
        return "authentication"
    if status == 403 or normalized in {"authorization", "forbidden"}:
        return "authorization"
    if status == 429 or normalized in {"rate_limit", "http_429"}:
        return "rate_limit"
    if status is not None and status >= 500:
        return "server"
    if normalized in {"connection", "connection_error", "network_error"}:
        return "connection"
    if normalized in {"timeout", "request_timeout"}:
        return "timeout"
    if "schema" in normalized or normalized in {"validation_error", "invalid_contract"}:
        return "schema"
    if "parse" in normalized or normalized in {"invalid_json", "decode_error"}:
        return "parse"
    if normalized in {"data_quality", "quality_gate", "insufficient_data"}:
        return "data_quality"
    if normalized in {"budget_exhausted", "request_budget_exhausted"}:
        return "budget_exhausted"
    if normalized in {"user_cancelled", "cancelled", "aborted_by_user"}:
        return "user_cancelled"
    if normalized in {"capability", "capability_unavailable", "not_supported"}:
        return "capability"
    if status is not None and 400 <= status < 500:
        return "request"
    if normalized.startswith("http_"):
        return "request"
    if normalized in {"request", "request_error", "bad_request"}:
        return "request"
    return "unknown"


def build_operation_event(
    *,
    operation_id: str,
    workspace_id: Optional[str],
    run_id: Optional[str],
    stage: str,
    source: str,
    action: str,
    attempt: int,
    duration_seconds: Optional[float],
    required: bool,
    status: str,
    evidence_usable: bool,
    affected_scope: Sequence[str] = (),
    error: Optional[Mapping[str, Any]] = None,
    recovery: Optional[Mapping[str, Any]] = None,
    event_id: Optional[str] = None,
    timestamp: Optional[str] = None,
) -> Dict[str, Any]:
    normalized_error = _normalize_error(error, status=status)
    normalized_recovery = _normalize_recovery(recovery, error=normalized_error)
    event = {
        "event_id": event_id or f"EVT-{uuid4().hex[:12]}",
        "timestamp": timestamp or utc_now_iso(),
        "type": AUDIT_EVENT_TYPE,
        "data": {
            "schema_version": EVENT_SCHEMA_VERSION,
            "operation_id": _identifier(operation_id, "operation_id"),
            "workspace_id": _optional_identifier(workspace_id, "workspace_id"),
            "run_id": _optional_identifier(run_id, "run_id"),
            "stage": stage,
            "source": _bounded_text(source, "source", 100),
            "action": _bounded_text(action, "action", 160),
            "attempt": attempt,
            "duration_seconds": _optional_duration(duration_seconds),
            "required": required,
            "status": status,
            "evidence_usable": evidence_usable,
            "affected_scope": _unique_text_list(affected_scope, "affected_scope", 160),
            "error": normalized_error,
            "recovery": normalized_recovery,
        },
    }
    validate_operation_event(event)
    return event


def validate_operation_event(value: Any) -> None:
    event = _mapping(value, "audit event")
    _exact_keys(event, {"event_id", "timestamp", "type", "data"}, "audit event")
    _identifier(event["event_id"], "event_id")
    _iso_datetime(event["timestamp"], "timestamp")
    if event["type"] != AUDIT_EVENT_TYPE:
        raise AuditError("Audit event type must be operation_audit.")
    data = _mapping(event["data"], "audit event data")
    _exact_keys(
        data,
        {
            "schema_version", "operation_id", "workspace_id", "run_id", "stage",
            "source", "action", "attempt", "duration_seconds", "required", "status",
            "evidence_usable", "affected_scope", "error", "recovery",
        },
        "audit event data",
    )
    if data["schema_version"] != EVENT_SCHEMA_VERSION:
        raise AuditError("Unsupported audit event schema_version.")
    _identifier(data["operation_id"], "operation_id")
    _optional_identifier(data["workspace_id"], "workspace_id")
    _optional_identifier(data["run_id"], "run_id")
    if data["stage"] not in STAGES:
        raise AuditError(f"Unsupported audit stage: {data['stage']}")
    _bounded_text(data["source"], "source", 100)
    _bounded_text(data["action"], "action", 160)
    if not isinstance(data["attempt"], int) or isinstance(data["attempt"], bool) or data["attempt"] < 1:
        raise AuditError("Audit attempt must be a positive integer.")
    _optional_duration(data["duration_seconds"])
    if not isinstance(data["required"], bool) or not isinstance(data["evidence_usable"], bool):
        raise AuditError("Audit required and evidence_usable must be booleans.")
    if data["status"] not in EVENT_STATUSES:
        raise AuditError(f"Unsupported audit status: {data['status']}")
    _unique_text_list(data["affected_scope"], "affected_scope", 160)
    _normalize_error(data["error"], status=data["status"])
    _normalize_recovery(data["recovery"], error=data["error"])


def operation_event_from_run_metadata(
    metadata: Mapping[str, Any],
    *,
    attempt: int = 1,
    checkpoint: Optional[Mapping[str, Any]] = None,
    event_id: Optional[str] = None,
    timestamp: Optional[str] = None,
) -> Dict[str, Any]:
    run_id = str(metadata.get("run_id") or "").strip() or None
    workspace_id = str(metadata.get("workspace_id") or "").strip() or None
    action_identity = str(metadata.get("action_id") or run_id or metadata.get("command") or "retrieval")
    operation_id = "OP-" + _digest({
        "workspace_id": workspace_id,
        "stage": "retrieval",
        "action": action_identity,
    })[:20]
    run_status = str(metadata.get("status") or "error").lower()
    status = "success" if run_status in {"success", "completed"} else "partial" if run_status in {"partial", "partial_success"} else "failed"
    source_errors = metadata.get("source_errors")
    source_errors = source_errors if isinstance(source_errors, Mapping) else {}
    first_error_entry = next(
        ((key, item) for key, item in source_errors.items() if isinstance(item, Mapping)),
        None,
    )
    error_source = first_error_entry[0] if first_error_entry else None
    first_error = first_error_entry[1] if first_error_entry else None
    if first_error is None and status == "failed":
        first_error = {
            "code": "request_error",
            "message": metadata.get("error") or "Retrieval failed.",
            "retryable": False,
        }
    http_status = metadata.get("http_status")
    normalized_error = None
    if first_error is not None:
        details = first_error.get("details") if isinstance(first_error.get("details"), Mapping) else {}
        provider_request_ids = metadata.get("provider_request_ids")
        provider_request_ids = provider_request_ids if isinstance(provider_request_ids, Mapping) else {}
        provider_request_id = (
            first_error.get("provider_request_id")
            or details.get("provider_request_id")
            or provider_request_ids.get(error_source)
            or metadata.get("provider_request_id")
        )
        error_class = classify_error(code=first_error.get("code"), http_status=http_status)
        provider_status = (
            "provided"
            if provider_request_id
            else "unavailable_before_headers"
            if error_class in {"connection", "timeout"} and http_status is None
            else "not_returned"
        )
        normalized_error = {
            "class": error_class,
            "code": str(first_error.get("code") or "unknown"),
            "message": first_error.get("message") or metadata.get("error") or "Retrieval failed.",
            "retryable": bool(first_error.get("retryable")),
            "http_status": http_status,
            "provider_request_id": provider_request_id,
            "provider_request_id_status": provider_status,
        }
    recovery = _recommended_recovery(normalized_error, checkpoint)
    evidence_count = metadata.get("evidence_count", 0)
    evidence_usable = status in {"success", "partial"} and isinstance(evidence_count, int) and evidence_count > 0
    affected = [] if status == "success" else ["retrieval", "evidence"]
    return build_operation_event(
        operation_id=operation_id,
        workspace_id=workspace_id,
        run_id=run_id,
        stage="retrieval",
        source=_run_source(metadata),
        action=str(metadata.get("command") or "retrieval"),
        attempt=attempt,
        duration_seconds=metadata.get("duration_seconds"),
        required=True,
        status=status,
        evidence_usable=evidence_usable,
        affected_scope=affected,
        error=normalized_error,
        recovery=recovery,
        event_id=event_id,
        timestamp=timestamp or metadata.get("created_at"),
    )


def operation_event_from_analysis_result(
    result: Mapping[str, Any],
    *,
    workspace_id: str,
    attempt: int = 1,
    checkpoint: Optional[Mapping[str, Any]] = None,
    event_id: Optional[str] = None,
) -> Dict[str, Any]:
    workspace_id = _identifier(workspace_id, "workspace_id")
    analysis_id = _identifier(result.get("analysis_id"), "analysis_id")
    plan_id = _identifier(result.get("plan_id"), "plan_id")
    status = "success" if result.get("status") == "success" else "failed"
    errors = result.get("errors")
    errors = errors if isinstance(errors, list) else []
    quality = result.get("quality")
    quality = quality if isinstance(quality, Mapping) else {}
    error = None
    if status == "failed":
        error_class = "data_quality" if quality.get("passed") is False and quality.get("checks") else "unknown"
        error = {
            "class": error_class,
            "code": "quality_gate" if error_class == "data_quality" else "analysis_failed",
            "message": "; ".join(str(item) for item in errors if str(item).strip()) or "Analysis failed.",
            "retryable": False,
            "http_status": None,
            "provider_request_id": None,
            "provider_request_id_status": "not_returned",
        }
    return build_operation_event(
        operation_id="OP-" + _digest({"workspace_id": workspace_id, "stage": "analysis", "plan_id": plan_id})[:20],
        workspace_id=workspace_id,
        run_id=analysis_id,
        stage="analysis",
        source="analysis",
        action="execute_analysis_plan",
        attempt=attempt,
        duration_seconds=None,
        required=True,
        status=status,
        evidence_usable=status == "success",
        affected_scope=[] if status == "success" else ["analysis", "analysis_result"],
        error=error,
        recovery=_recommended_recovery(error, checkpoint),
        event_id=event_id,
        timestamp=result.get("generated_at"),
    )


def append_operation_event(workspace_dir: Path, event: Mapping[str, Any]) -> Path:
    validate_operation_event(event)
    normalized_event = deepcopy(dict(event))
    normalized_data = normalized_event["data"]
    normalized_data["error"] = _normalize_error(
        normalized_data["error"], status=normalized_data["status"]
    )
    normalized_data["recovery"] = _normalize_recovery(
        normalized_data["recovery"], error=normalized_data["error"]
    )
    validate_operation_event(normalized_event)
    workspace_dir = Path(workspace_dir)
    workspace = _read_json(workspace_dir / "workspace.json", "Workspace")
    expected_workspace_id = str(workspace.get("workspace_id") or "")
    event_workspace_id = normalized_event["data"]["workspace_id"]
    if event_workspace_id != expected_workspace_id:
        raise AuditError(
            f"Audit event workspace mismatch: expected {expected_workspace_id}, got {event_workspace_id}."
        )
    path = workspace_dir / "events.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(normalized_event, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return path


def load_operation_events(workspace_dir: Path) -> list[Dict[str, Any]]:
    workspace_dir = Path(workspace_dir)
    path = workspace_dir / "events.jsonl"
    events = []
    if not path.exists():
        return events
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AuditError(f"Invalid events.jsonl at line {line_number}.") from exc
        if not isinstance(event, Mapping):
            raise AuditError(f"events.jsonl line {line_number} must be an object.")
        if event.get("type") != AUDIT_EVENT_TYPE:
            continue
        validate_operation_event(event)
        events.append(deepcopy(dict(event)))
    return events


def checkpoint_reference(workspace_dir: Path, filename: str = "retrieval-checkpoint.json") -> Optional[Dict[str, Any]]:
    workspace_dir = Path(workspace_dir)
    workspace = _read_json(workspace_dir / "workspace.json", "Workspace")
    path = workspace_dir / filename
    if not path.exists():
        return None
    checkpoint = _read_json(path, "Checkpoint")
    workspace_id = str(workspace.get("workspace_id") or "")
    if checkpoint.get("workspace_id") != workspace_id:
        raise AuditError(f"Checkpoint workspace mismatch: expected {workspace_id}.")
    checkpoint_id = str(
        checkpoint.get("retrieval_id")
        or checkpoint.get("plan_id")
        or checkpoint.get("checkpoint_id")
        or ""
    )
    if not checkpoint_id:
        raise AuditError("Checkpoint has no stable identifier.")
    status = str(checkpoint.get("status") or "")
    return {
        "kind": "retrieval" if "retrieval_id" in checkpoint else "analysis",
        "id": checkpoint_id,
        "path": filename,
        "resumable": status in {"running", "stopped", "awaiting_input", "awaiting_approval", "partial"},
    }


def rebuild_workspace_audit(workspace_dir: Path) -> Dict[str, Any]:
    workspace_dir = Path(workspace_dir)
    workspace = _read_json(workspace_dir / "workspace.json", "Workspace")
    workspace_id = _identifier(workspace.get("workspace_id"), "workspace_id")
    events = load_operation_events(workspace_dir)
    recorded_run_ids = {event["data"]["run_id"] for event in events if event["data"]["run_id"]}
    checkpoint = checkpoint_reference(workspace_dir)
    historical = []
    runs = workspace.get("runs")
    if not isinstance(runs, list):
        raise AuditError("Workspace runs must be an array.")
    attempt_by_operation: Counter[str] = Counter()
    for event in events:
        operation_id = event["data"]["operation_id"]
        attempt_by_operation[operation_id] = max(
            attempt_by_operation[operation_id], event["data"]["attempt"]
        )
    ordered_runs = sorted(
        (item for item in runs if isinstance(item, Mapping)),
        key=lambda item: (str(item.get("created_at") or ""), str(item.get("run_id") or "")),
    )
    for run in ordered_runs:
        run_id = str(run.get("run_id") or "")
        if not run_id or run_id in recorded_run_ids:
            continue
        run_dir = Path(str(run.get("run_dir") or ""))
        metadata_path = run_dir / "metadata.json"
        if not metadata_path.is_file():
            raise AuditError(f"Run metadata is missing for {run_id}.")
        metadata = _read_json(metadata_path, f"Run metadata {run_id}")
        probe = operation_event_from_run_metadata(metadata, checkpoint=checkpoint)
        operation_id = probe["data"]["operation_id"]
        attempt_by_operation[operation_id] += 1
        historical.append(
            operation_event_from_run_metadata(
                metadata,
                attempt=attempt_by_operation[operation_id],
                checkpoint=checkpoint,
                event_id="EVT-HIST-" + _digest({"run_id": run_id})[:12],
            )
        )
    return build_audit_summary([*events, *historical], workspace_id=workspace_id)


def build_audit_summary(
    events: Iterable[Mapping[str, Any]], *, workspace_id: str
) -> Dict[str, Any]:
    workspace_id = _identifier(workspace_id, "workspace_id")
    normalized = []
    for sequence, source_event in enumerate(events):
        validate_operation_event(source_event)
        event = deepcopy(dict(source_event))
        if event["data"]["workspace_id"] != workspace_id:
            raise AuditError(
                f"Audit event {event['event_id']} does not belong to Workspace {workspace_id}."
            )
        normalized.append((sequence, event))
    if not normalized:
        raise AuditError("Workspace has no auditable operations.")

    groups: Dict[str, list[tuple[int, Dict[str, Any]]]] = {}
    for sequence, event in normalized:
        groups.setdefault(event["data"]["operation_id"], []).append((sequence, event))
    current = []
    for operation_id, values in groups.items():
        highest_attempt = max(event["data"]["attempt"] for _, event in values)
        candidates = [item for item in values if item[1]["data"]["attempt"] == highest_attempt]
        terminal = [item for item in candidates if item[1]["data"]["status"] in TERMINAL_STATUSES]
        selected = (terminal or candidates)[-1][1]
        current.append(selected)
    current.sort(key=lambda event: (event["data"]["stage"], event["data"]["operation_id"]))

    required_current = [event for event in current if event["data"]["required"]]
    running = any(event["data"]["status"] == "started" for event in required_current)
    issues = [event for event in required_current if event["data"]["status"] in {"partial", "failed", "cancelled"}]
    usable = [
        event for event in current
        if event["data"]["evidence_usable"] and event["data"]["status"] in {"success", "partial"}
    ]
    if running:
        overall_status = "running"
    elif issues:
        overall_status = "partial" if usable else "failed"
    else:
        overall_status = "success"

    all_events = [event for _, event in normalized]
    history_error_counts = Counter(
        event["data"]["error"]["class"]
        for event in all_events
        if event["data"]["error"] is not None
    )
    current_error_counts = Counter(
        event["data"]["error"]["class"]
        for event in current
        if event["data"]["error"] is not None
    )
    failed_operations = [_failed_operation(event) for event in issues]
    resume_candidates = [
        _resume_candidate(event)
        for event in issues
        if event["data"]["recovery"]["decision"] == "resume_checkpoint"
    ]
    affected_scope = sorted({scope for event in issues for scope in event["data"]["affected_scope"]})
    latest_timestamp = max(str(event["timestamp"]) for event in all_events)
    summary_basis = [
        {
            "event_id": event["event_id"],
            "operation_id": event["data"]["operation_id"],
            "attempt": event["data"]["attempt"],
            "status": event["data"]["status"],
        }
        for event in all_events
    ]
    result = {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "audit_id": "AUD-" + _digest({"workspace_id": workspace_id, "events": summary_basis})[:20],
        "workspace_id": workspace_id,
        "generated_at": latest_timestamp,
        "status": overall_status,
        "counts": {
            "events": len(all_events),
            "operations": len(current),
            "current_success": sum(event["data"]["status"] == "success" for event in current),
            "current_partial": sum(event["data"]["status"] == "partial" for event in current),
            "current_failed": sum(event["data"]["status"] in {"failed", "cancelled"} for event in current),
            "current_running": sum(event["data"]["status"] == "started" for event in current),
        },
        "history_error_counts": dict(sorted(history_error_counts.items())),
        "current_error_counts": dict(sorted(current_error_counts.items())),
        "usable_run_ids": sorted({event["data"]["run_id"] for event in usable if event["data"]["run_id"]}),
        "affected_scope": affected_scope,
        "failed_operations": failed_operations,
        "resume_candidates": resume_candidates,
        "current_operations": [_current_operation(event) for event in current],
        "redaction": {
            "policy": "allowlisted_fields_and_sanitized_messages_v1",
            "raw_requests_stored": False,
            "raw_responses_stored": False,
            "evidence_content_stored": False,
        },
        "limitations": [
            "Audit status describes workflow execution and artifact usability, not scientific truth.",
            "Recovery entries are recommendations and never trigger automatic retries.",
            "Historical runs may not expose a provider request ID because earlier clients did not retain response headers.",
        ],
    }
    validate_audit_summary(result)
    return result


def validate_audit_summary(value: Any) -> None:
    summary = _mapping(value, "audit summary")
    _exact_keys(
        summary,
        {
            "schema_version", "audit_id", "workspace_id", "generated_at", "status",
            "counts", "history_error_counts", "current_error_counts", "usable_run_ids",
            "affected_scope", "failed_operations", "resume_candidates", "current_operations",
            "redaction", "limitations",
        },
        "audit summary",
    )
    if summary["schema_version"] != SUMMARY_SCHEMA_VERSION:
        raise AuditError("Unsupported audit summary schema_version.")
    if not re.fullmatch(r"AUD-[a-f0-9]{20}", str(summary["audit_id"])):
        raise AuditError("Invalid audit_id.")
    _identifier(summary["workspace_id"], "workspace_id")
    _iso_datetime(summary["generated_at"], "generated_at")
    if summary["status"] not in {"success", "partial", "failed", "running"}:
        raise AuditError("Invalid audit summary status.")
    counts = _mapping(summary["counts"], "audit counts")
    _exact_keys(counts, {"events", "operations", "current_success", "current_partial", "current_failed", "current_running"}, "audit counts")
    if any(not isinstance(item, int) or isinstance(item, bool) or item < 0 for item in counts.values()):
        raise AuditError("Audit counts must be non-negative integers.")
    for label in ("history_error_counts", "current_error_counts"):
        mapping = _mapping(summary[label], label)
        if any(key not in ERROR_CLASSES or not isinstance(item, int) or item < 1 for key, item in mapping.items()):
            raise AuditError(f"Invalid {label}.")
    _unique_text_list(summary["usable_run_ids"], "usable_run_ids", 200)
    _unique_text_list(summary["affected_scope"], "affected_scope", 160)
    if not isinstance(summary["failed_operations"], list) or not isinstance(summary["resume_candidates"], list):
        raise AuditError("Audit failure and resume lists must be arrays.")
    if not isinstance(summary["current_operations"], list) or len(summary["current_operations"]) != counts["operations"]:
        raise AuditError("Audit current_operations count is inconsistent.")
    redaction = _mapping(summary["redaction"], "redaction")
    _exact_keys(redaction, {"policy", "raw_requests_stored", "raw_responses_stored", "evidence_content_stored"}, "redaction")
    if any(redaction[key] is not False for key in ("raw_requests_stored", "raw_responses_stored", "evidence_content_stored")):
        raise AuditError("Audit redaction flags must be false.")
    if not isinstance(summary["limitations"], list) or not summary["limitations"]:
        raise AuditError("Audit limitations must be a non-empty array.")


def write_workspace_audit(workspace_dir: Path, summary: Mapping[str, Any]) -> tuple[Path, Path]:
    validate_audit_summary(summary)
    workspace_dir = Path(workspace_dir)
    workspace = _read_json(workspace_dir / "workspace.json", "Workspace")
    if summary["workspace_id"] != workspace.get("workspace_id"):
        raise AuditError("Audit summary does not belong to the target Workspace.")
    json_path = workspace_dir / "audit.json"
    markdown_path = workspace_dir / "audit.md"
    json_bytes = (json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    markdown_bytes = render_audit_markdown(summary).encode("utf-8")
    _replace_pair(json_path, json_bytes, markdown_path, markdown_bytes)
    return json_path, markdown_path


def render_audit_markdown(summary: Mapping[str, Any]) -> str:
    validate_audit_summary(summary)
    counts = summary["counts"]
    lines = [
        "# OceanGraph workspace audit",
        "",
        f"- Workspace: `{summary['workspace_id']}`",
        f"- Status: `{summary['status']}`",
        f"- Operations: {counts['operations']} (success {counts['current_success']}, partial {counts['current_partial']}, failed {counts['current_failed']}, running {counts['current_running']})",
        f"- Usable runs: {', '.join(f'`{item}`' for item in summary['usable_run_ids']) or 'none'}",
        "",
        "## Current issues",
        "",
    ]
    if not summary["failed_operations"]:
        lines.append("No unresolved required-operation failures.")
    for item in summary["failed_operations"]:
        error = item["error"] or {}
        lines.append(
            f"- `{item['operation_id']}` / `{item['stage']}`: `{item['status']}`; "
            f"error `{error.get('class', 'unknown')}` / `{error.get('code', 'unknown')}`; "
            f"recovery `{item['recovery']['decision']}`."
        )
    lines.extend(["", "## Resume candidates", ""])
    if not summary["resume_candidates"]:
        lines.append("No validated checkpoint resume candidate.")
    for item in summary["resume_candidates"]:
        checkpoint = item["checkpoint"]
        lines.append(
            f"- `{item['operation_id']}`: `{checkpoint['kind']}` checkpoint "
            f"`{checkpoint['id']}` at `{checkpoint['path']}`."
        )
    lines.extend(["", "## Boundary", ""])
    lines.extend(f"- {item}" for item in summary["limitations"])
    return "\n".join(lines) + "\n"


def _normalize_error(value: Any, *, status: str) -> Optional[Dict[str, Any]]:
    if value is None:
        if status in {"failed", "cancelled"}:
            raise AuditError(f"Audit status {status} requires an error object.")
        return None
    error = _mapping(value, "audit error")
    expected = {
        "class", "code", "message", "retryable", "http_status",
        "provider_request_id", "provider_request_id_status",
    }
    _exact_keys(error, expected, "audit error")
    error_class = str(error["class"])
    if error_class not in ERROR_CLASSES:
        raise AuditError(f"Unsupported error class: {error_class}")
    code = _bounded_text(error["code"], "error code", 120)
    message = sanitize_error_message(error["message"])
    if not message:
        raise AuditError("Audit error message must not be empty.")
    if not isinstance(error["retryable"], bool):
        raise AuditError("Audit error retryable must be boolean.")
    http_status = _optional_http_status(error["http_status"])
    provider_request_id = error["provider_request_id"]
    if provider_request_id is not None:
        provider_request_id = _bounded_text(provider_request_id, "provider_request_id", 256)
    provider_status = str(error["provider_request_id_status"])
    if provider_status not in PROVIDER_ID_STATUSES:
        raise AuditError("Invalid provider_request_id_status.")
    if (provider_status == "provided") != (provider_request_id is not None):
        raise AuditError("Provider request ID and status are inconsistent.")
    return {
        "class": error_class,
        "code": code,
        "message": message,
        "retryable": error["retryable"],
        "http_status": http_status,
        "provider_request_id": provider_request_id,
        "provider_request_id_status": provider_status,
    }


def _normalize_recovery(value: Any, *, error: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    if value is None:
        value = {"decision": "none", "reason": "No recovery action is required.", "checkpoint": None}
    recovery = _mapping(value, "audit recovery")
    _exact_keys(recovery, {"decision", "reason", "checkpoint"}, "audit recovery")
    decision = str(recovery["decision"])
    if decision not in RECOVERY_DECISIONS:
        raise AuditError(f"Unsupported recovery decision: {decision}")
    reason = sanitize_error_message(recovery["reason"], max_length=300)
    if not reason:
        raise AuditError("Recovery reason must not be empty.")
    checkpoint = recovery["checkpoint"]
    if checkpoint is not None:
        checkpoint = _mapping(checkpoint, "recovery checkpoint")
        _exact_keys(checkpoint, {"kind", "id", "path", "resumable"}, "recovery checkpoint")
        if checkpoint["kind"] not in {"retrieval", "analysis", "orchestration", "simple_task"}:
            raise AuditError("Unsupported checkpoint kind.")
        checkpoint = {
            "kind": checkpoint["kind"],
            "id": _identifier(checkpoint["id"], "checkpoint id"),
            "path": _safe_relative_path(checkpoint["path"]),
            "resumable": checkpoint["resumable"],
        }
        if not isinstance(checkpoint["resumable"], bool):
            raise AuditError("Checkpoint resumable must be boolean.")
    if decision == "resume_checkpoint" and (checkpoint is None or not checkpoint["resumable"]):
        raise AuditError("resume_checkpoint requires a resumable checkpoint.")
    if decision == "none" and error is not None:
        raise AuditError("An error event must have an explicit recovery decision.")
    return {"decision": decision, "reason": reason, "checkpoint": checkpoint}


def _recommended_recovery(
    error: Optional[Mapping[str, Any]], checkpoint: Optional[Mapping[str, Any]]
) -> Dict[str, Any]:
    if error is None:
        return {"decision": "none", "reason": "The operation completed without an audit error.", "checkpoint": None}
    error_class = error["class"]
    if checkpoint and checkpoint.get("resumable") and error_class in {
        "rate_limit", "connection", "timeout", "server", "budget_exhausted", "user_cancelled"
    }:
        return {
            "decision": "resume_checkpoint",
            "reason": "A validated Workspace checkpoint can resume this operation after the cause is addressed.",
            "checkpoint": dict(checkpoint),
        }
    if error_class in {"rate_limit", "connection", "timeout", "server"}:
        return {"decision": "retry_recommended", "reason": "The transport failure is retryable, but v1 never retries automatically.", "checkpoint": None}
    if error_class == "capability":
        return {"decision": "abort", "reason": "The selected source does not support this operation.", "checkpoint": None}
    return {"decision": "manual_action", "reason": "Review and correct the reported failure before continuing.", "checkpoint": None}


def _current_operation(event: Mapping[str, Any]) -> Dict[str, Any]:
    data = event["data"]
    return {
        "operation_id": data["operation_id"],
        "run_id": data["run_id"],
        "stage": data["stage"],
        "source": data["source"],
        "action": data["action"],
        "attempt": data["attempt"],
        "required": data["required"],
        "status": data["status"],
        "evidence_usable": data["evidence_usable"],
        "error_class": data["error"]["class"] if data["error"] else None,
        "recovery_decision": data["recovery"]["decision"],
    }


def _failed_operation(event: Mapping[str, Any]) -> Dict[str, Any]:
    data = event["data"]
    return {
        "operation_id": data["operation_id"],
        "run_id": data["run_id"],
        "stage": data["stage"],
        "action": data["action"],
        "attempt": data["attempt"],
        "status": data["status"],
        "affected_scope": list(data["affected_scope"]),
        "error": deepcopy(data["error"]),
        "recovery": deepcopy(data["recovery"]),
    }


def _resume_candidate(event: Mapping[str, Any]) -> Dict[str, Any]:
    data = event["data"]
    return {
        "operation_id": data["operation_id"],
        "run_id": data["run_id"],
        "stage": data["stage"],
        "checkpoint": deepcopy(data["recovery"]["checkpoint"]),
    }


def _run_source(metadata: Mapping[str, Any]) -> str:
    provenance = metadata.get("source_provenance")
    if isinstance(provenance, Mapping):
        for item in provenance.values():
            if isinstance(item, Mapping) and item.get("provider"):
                return str(item["provider"])
    return str(metadata.get("source") or "unknown")


def _replace_pair(first: Path, first_data: bytes, second: Path, second_data: bytes) -> None:
    first.parent.mkdir(parents=True, exist_ok=True)
    originals = {path: path.read_bytes() if path.exists() else None for path in (first, second)}
    temporaries = {
        first: first.with_name(f".{first.name}.{uuid4().hex}.tmp"),
        second: second.with_name(f".{second.name}.{uuid4().hex}.tmp"),
    }
    try:
        temporaries[first].write_bytes(first_data)
        temporaries[second].write_bytes(second_data)
        os.replace(temporaries[first], first)
        os.replace(temporaries[second], second)
    except Exception:
        for path, original in originals.items():
            if original is None:
                path.unlink(missing_ok=True)
            else:
                restore = path.with_name(f".{path.name}.{uuid4().hex}.restore")
                restore.write_bytes(original)
                os.replace(restore, path)
        raise
    finally:
        for temporary in temporaries.values():
            temporary.unlink(missing_ok=True)


def _redact_url_query(match: re.Match[str]) -> str:
    text = match.group(0)
    try:
        parts = urlsplit(text)
    except ValueError:
        return "[redacted-url]"
    if not parts.query:
        return text
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "[redacted]", ""))


def _read_json(path: Path, label: str) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AuditError(f"Cannot read {label}: {path}") from exc
    if not isinstance(value, dict):
        raise AuditError(f"{label} must be a JSON object.")
    return value


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise AuditError(f"{label} must be an object.")
    return value


def _exact_keys(value: Mapping[str, Any], expected: set[str], label: str) -> None:
    missing = sorted(expected - set(value))
    extra = sorted(set(value) - expected)
    if missing or extra:
        raise AuditError(f"Invalid {label} keys; missing={missing}, extra={extra}")


def _identifier(value: Any, label: str) -> str:
    text = str(value or "")
    if not _SAFE_ID.fullmatch(text):
        raise AuditError(f"Invalid {label}: {value!r}")
    return text


def _optional_identifier(value: Any, label: str) -> Optional[str]:
    if value is None:
        return None
    return _identifier(value, label)


def _bounded_text(value: Any, label: str, maximum: int) -> str:
    text = str(value or "").strip()
    if not text or len(text) > maximum:
        raise AuditError(f"{label} must contain 1 to {maximum} characters.")
    return text


def _unique_text_list(value: Any, label: str, maximum: int) -> list[str]:
    if not isinstance(value, (list, tuple)):
        raise AuditError(f"{label} must be an array.")
    items = [_bounded_text(item, label, maximum) for item in value]
    if len(items) != len(set(items)):
        raise AuditError(f"{label} must not contain duplicates.")
    return items


def _optional_duration(value: Any) -> Optional[float]:
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(float(value)) or float(value) < 0:
        raise AuditError("duration_seconds must be a finite non-negative number or null.")
    return round(float(value), 6)


def _optional_http_status(value: Any) -> Optional[int]:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 100 or value > 599:
        raise AuditError("http_status must be an HTTP status integer or null.")
    return value


def _iso_datetime(value: Any, label: str) -> str:
    text = str(value or "")
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AuditError(f"{label} must be an ISO-8601 datetime.") from exc
    return text


def _safe_relative_path(value: Any) -> str:
    text = _bounded_text(value, "checkpoint path", 300)
    path = Path(text)
    if path.is_absolute() or ".." in path.parts:
        raise AuditError("Checkpoint path must be a safe relative path.")
    return path.as_posix()


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
