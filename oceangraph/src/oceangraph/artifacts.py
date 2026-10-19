from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional
from uuid import uuid4

from .config import OceanGraphConfig
from .evidence import EVIDENCE_SCHEMA_VERSION
from .llm import (
    OpenAICompatibleLLMClient,
    build_literature_chat_request,
    extract_chat_message_content,
)
from .reports import render_summary, render_workflow_report
from .synthesis import (
    build_concept_evidence_pack,
    build_concept_synthesis_messages,
    build_event_evidence_pack,
    build_event_synthesis_messages,
    build_literature_evidence_pack,
    build_literature_synthesis_messages,
    build_trend_evidence_pack,
    build_trend_synthesis_messages,
    extract_json_object,
    normalize_concept_synthesis,
    normalize_event_synthesis,
    normalize_literature_synthesis,
    normalize_trend_synthesis,
)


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
    errors_by_source: Optional[Dict[str, str]] = None,
    source_errors: Optional[Dict[str, Any]] = None,
    durations_by_source: Optional[Dict[str, float]] = None,
    source_provenance: Optional[Dict[str, Any]] = None,
    provider_request_ids: Optional[Dict[str, Optional[str]]] = None,
    network_policy: Optional[str] = None,
    workspace_context: Optional[Dict[str, Any]] = None,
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
    if errors_by_source is not None:
        metadata["errors_by_source"] = errors_by_source
    if source_errors is not None:
        metadata["source_errors"] = source_errors
    if durations_by_source is not None:
        metadata["durations_by_source"] = durations_by_source
    if source_provenance is not None:
        metadata["source_provenance"] = source_provenance
    if provider_request_ids is not None:
        metadata["provider_request_ids"] = provider_request_ids
    if network_policy is not None:
        metadata["network_policy"] = network_policy
    if workspace_context is not None:
        for key in (
            "workspace_id",
            "parent_run_id",
            "branch_id",
            "trigger",
            "inherited_constraints",
            "constraint_updates",
            "plan_id",
            "action_id",
            "workflow_profile",
        ):
            if key in workspace_context:
                metadata[key] = workspace_context[key]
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


def build_workflow_report(
    run_dir: Path,
    report_type: str,
    *,
    config: Optional[OceanGraphConfig] = None,
    llm_max_items: int = 12,
) -> Path:
    evidence = read_json(run_dir / "evidence.json")
    if evidence.get("schema_version") != EVIDENCE_SCHEMA_VERSION:
        raise ValueError(
            f"Run uses unsupported evidence schema; expected {EVIDENCE_SCHEMA_VERSION}. "
            "Run a new query with the current CLI."
        )
    metadata = read_json(run_dir / "metadata.json")
    response_path = run_dir / "response.json"
    response = read_json(response_path) if response_path.exists() else None
    synthesis: Optional[Dict[str, Any]] = None
    synthesis_error = ""
    if report_type == "literature" and config is not None:
        synthesis, synthesis_error = _try_literature_synthesis(
            run_dir,
            metadata,
            evidence,
            config,
            max_items=llm_max_items,
        )
    elif report_type == "event" and config is not None:
        synthesis, synthesis_error = _try_event_synthesis(
            run_dir,
            metadata,
            evidence,
            config,
            max_items=llm_max_items,
        )
    elif report_type == "concept" and config is not None:
        synthesis, synthesis_error = _try_concept_synthesis(
            run_dir,
            metadata,
            evidence,
            response,
            config,
            max_items=llm_max_items,
        )
    elif report_type == "trend" and config is not None:
        synthesis, synthesis_error = _try_trend_synthesis(
            run_dir,
            metadata,
            evidence,
            config,
            max_items=llm_max_items,
        )
    report = render_workflow_report(
        report_type=report_type,
        metadata=metadata,
        evidence=evidence,
        response=response,
        synthesis=synthesis,
        synthesis_error=synthesis_error,
    )
    report_path = run_dir / f"report-{report_type}.md"
    report_path.write_text(report, encoding="utf-8")
    _record_derived_report(run_dir, metadata, evidence, report_type, report_path.name)
    rebuild_report(run_dir)
    return report_path


def _try_literature_synthesis(
    run_dir: Path,
    metadata: Dict[str, Any],
    evidence: Dict[str, Any],
    config: OceanGraphConfig,
    *,
    max_items: int = 12,
) -> tuple[Optional[Dict[str, Any]], str]:
    if not config.can_call_llm:
        return None, ""
    evidence_pack = build_literature_evidence_pack(
        metadata=metadata,
        evidence=evidence,
        max_items=max_items,
    )
    messages = build_literature_synthesis_messages(evidence_pack)
    request_json = build_literature_chat_request(model=config.llm_model, messages=messages)
    llm_request = {
        "method": "POST",
        "url": f"{config.llm_base_url}/chat/completions",
        "headers": {
            "Authorization": f"Bearer {config.llm_api_key}",
            "Content-Type": "application/json",
        },
        "json": request_json,
    }
    try:
        response = OpenAICompatibleLLMClient(config).chat_completion(
            messages,
            response_format={"type": "json_object"},
        )
        if not (200 <= response.status_code < 300):
            error = _llm_http_error_message(response.status_code, response.data)
            save_literature_synthesis_artifacts(
                run_dir,
                llm_request=llm_request,
                llm_response=response.data,
                synthesis={"error": error},
                model=config.llm_model,
                status="error",
                error=error,
            )
            return None, error
        content = extract_chat_message_content(response.data)
        raw_synthesis = extract_json_object(content)
        synthesis = normalize_literature_synthesis(
            raw_synthesis,
            allowed_evidence_ids=evidence_pack["evidence_policy"]["allowed_evidence_ids"],
        )
        save_literature_synthesis_artifacts(
            run_dir,
            llm_request=llm_request,
            llm_response=response.data,
            synthesis=synthesis,
            model=config.llm_model,
            status="success",
        )
        return synthesis, ""
    except Exception as exc:
        error = str(exc)
        save_literature_synthesis_artifacts(
            run_dir,
            llm_request=llm_request,
            llm_response={"error": error},
            synthesis={"error": error},
            model=config.llm_model,
            status="error",
            error=error,
        )
        return None, error


def _try_event_synthesis(
    run_dir: Path,
    metadata: Dict[str, Any],
    evidence: Dict[str, Any],
    config: OceanGraphConfig,
    *,
    max_items: int = 12,
) -> tuple[Optional[Dict[str, Any]], str]:
    if not config.can_call_llm:
        return None, ""
    evidence_pack = build_event_evidence_pack(
        metadata=metadata,
        evidence=evidence,
        max_items=max_items,
    )
    messages = build_event_synthesis_messages(evidence_pack)
    request_json = build_literature_chat_request(model=config.llm_model, messages=messages)
    llm_request = {
        "method": "POST",
        "url": f"{config.llm_base_url}/chat/completions",
        "headers": {
            "Authorization": f"Bearer {config.llm_api_key}",
            "Content-Type": "application/json",
        },
        "json": request_json,
    }
    try:
        response = OpenAICompatibleLLMClient(config).chat_completion(
            messages,
            response_format={"type": "json_object"},
        )
        if not (200 <= response.status_code < 300):
            error = _llm_http_error_message(response.status_code, response.data)
            save_event_synthesis_artifacts(
                run_dir,
                llm_request=llm_request,
                llm_response=response.data,
                synthesis={"error": error},
                model=config.llm_model,
                status="error",
                error=error,
            )
            return None, error
        content = extract_chat_message_content(response.data)
        raw_synthesis = extract_json_object(content)
        synthesis = normalize_event_synthesis(
            raw_synthesis,
            allowed_evidence_ids=evidence_pack["evidence_policy"]["allowed_evidence_ids"],
        )
        save_event_synthesis_artifacts(
            run_dir,
            llm_request=llm_request,
            llm_response=response.data,
            synthesis=synthesis,
            model=config.llm_model,
            status="success",
        )
        return synthesis, ""
    except Exception as exc:
        error = str(exc)
        save_event_synthesis_artifacts(
            run_dir,
            llm_request=llm_request,
            llm_response={"error": error},
            synthesis={"error": error},
            model=config.llm_model,
            status="error",
            error=error,
        )
        return None, error


def _try_concept_synthesis(
    run_dir: Path,
    metadata: Dict[str, Any],
    evidence: Dict[str, Any],
    response_data: Any,
    config: OceanGraphConfig,
    *,
    max_items: int = 12,
) -> tuple[Optional[Dict[str, Any]], str]:
    if not config.can_call_llm:
        return None, ""
    evidence_pack = build_concept_evidence_pack(
        metadata=metadata,
        evidence=evidence,
        response=response_data,
        max_items=max_items,
    )
    messages = build_concept_synthesis_messages(evidence_pack)
    request_json = build_literature_chat_request(model=config.llm_model, messages=messages)
    llm_request = {
        "method": "POST",
        "url": f"{config.llm_base_url}/chat/completions",
        "headers": {
            "Authorization": f"Bearer {config.llm_api_key}",
            "Content-Type": "application/json",
        },
        "json": request_json,
    }
    try:
        response = OpenAICompatibleLLMClient(config).chat_completion(
            messages,
            response_format={"type": "json_object"},
        )
        if not (200 <= response.status_code < 300):
            error = _llm_http_error_message(response.status_code, response.data)
            save_concept_synthesis_artifacts(
                run_dir,
                llm_request=llm_request,
                llm_response=response.data,
                synthesis={"error": error},
                model=config.llm_model,
                status="error",
                error=error,
            )
            return None, error
        content = extract_chat_message_content(response.data)
        raw_synthesis = extract_json_object(content)
        synthesis = normalize_concept_synthesis(
            raw_synthesis,
            allowed_evidence_ids=evidence_pack["evidence_policy"]["allowed_evidence_ids"],
        )
        save_concept_synthesis_artifacts(
            run_dir,
            llm_request=llm_request,
            llm_response=response.data,
            synthesis=synthesis,
            model=config.llm_model,
            status="success",
        )
        return synthesis, ""
    except Exception as exc:
        error = str(exc)
        save_concept_synthesis_artifacts(
            run_dir,
            llm_request=llm_request,
            llm_response={"error": error},
            synthesis={"error": error},
            model=config.llm_model,
            status="error",
            error=error,
        )
        return None, error


def _try_trend_synthesis(
    run_dir: Path,
    metadata: Dict[str, Any],
    evidence: Dict[str, Any],
    config: OceanGraphConfig,
    *,
    max_items: int = 12,
) -> tuple[Optional[Dict[str, Any]], str]:
    if not config.can_call_llm:
        return None, ""
    evidence_pack = build_trend_evidence_pack(
        metadata=metadata,
        evidence=evidence,
        max_items=max_items,
    )
    messages = build_trend_synthesis_messages(evidence_pack)
    request_json = build_literature_chat_request(model=config.llm_model, messages=messages)
    llm_request = {
        "method": "POST",
        "url": f"{config.llm_base_url}/chat/completions",
        "headers": {
            "Authorization": f"Bearer {config.llm_api_key}",
            "Content-Type": "application/json",
        },
        "json": request_json,
    }
    try:
        response = OpenAICompatibleLLMClient(config).chat_completion(
            messages,
            response_format={"type": "json_object"},
        )
        if not (200 <= response.status_code < 300):
            error = _llm_http_error_message(response.status_code, response.data)
            save_trend_synthesis_artifacts(
                run_dir,
                llm_request=llm_request,
                llm_response=response.data,
                synthesis={"error": error},
                model=config.llm_model,
                status="error",
                error=error,
            )
            return None, error
        content = extract_chat_message_content(response.data)
        raw_synthesis = extract_json_object(content)
        synthesis = normalize_trend_synthesis(
            raw_synthesis,
            allowed_evidence_ids=evidence_pack["evidence_policy"]["allowed_evidence_ids"],
        )
        save_trend_synthesis_artifacts(
            run_dir,
            llm_request=llm_request,
            llm_response=response.data,
            synthesis=synthesis,
            model=config.llm_model,
            status="success",
        )
        return synthesis, ""
    except Exception as exc:
        error = str(exc)
        save_trend_synthesis_artifacts(
            run_dir,
            llm_request=llm_request,
            llm_response={"error": error},
            synthesis={"error": error},
            model=config.llm_model,
            status="error",
            error=error,
        )
        return None, error


def _llm_http_error_message(status_code: int, data: Any) -> str:
    base = f"LLM HTTP {status_code}"
    if not isinstance(data, dict):
        return base
    error = data.get("error")
    if not isinstance(error, dict):
        return base
    code = str(error.get("code") or error.get("type") or "").strip()
    message = str(error.get("message") or "").strip()
    message = re.sub(r"\s*\(request id:.*?\)\s*$", "", message, flags=re.IGNORECASE)
    if code == "insufficient_user_quota":
        message = "用户额度不足" if "用户额度不足" in message else "quota exhausted"
    if code and message:
        return f"{base}: {code} - {message}"
    if code:
        return f"{base}: {code}"
    if message:
        return f"{base}: {message}"
    return base


def save_literature_synthesis_artifacts(
    run_dir: Path,
    *,
    llm_request: Dict[str, Any],
    llm_response: Any,
    synthesis: Dict[str, Any],
    model: str,
    status: str,
    error: str = "",
) -> None:
    metadata = read_json(run_dir / "metadata.json")
    _write_json(run_dir / "llm-request.json", _without_sensitive_headers(llm_request))
    _write_json(run_dir / "llm-response.json", llm_response)
    _write_json(run_dir / "synthesis.json", synthesis)
    generated_at = utc_now_iso()
    derived = [
        item
        for item in metadata.get("derived_artifacts", [])
        if not (item.get("kind") == "synthesis" and item.get("report_type") == "literature")
    ]
    derived.append(
        {
            "kind": "synthesis",
            "report_type": "literature",
            "files": ["llm-request.json", "llm-response.json", "synthesis.json"],
            "generated_at": generated_at,
            "mode": "llm",
            "model": model,
            "status": status,
            "error": error,
        }
    )
    metadata["updated_at"] = generated_at
    metadata["derived_artifacts"] = derived
    _refresh_artifact_files(run_dir, metadata)
    _write_json(run_dir / "metadata.json", metadata)


def save_event_synthesis_artifacts(
    run_dir: Path,
    *,
    llm_request: Dict[str, Any],
    llm_response: Any,
    synthesis: Dict[str, Any],
    model: str,
    status: str,
    error: str = "",
) -> None:
    _save_synthesis_artifacts(
        run_dir,
        report_type="event",
        llm_request=llm_request,
        llm_response=llm_response,
        synthesis=synthesis,
        model=model,
        status=status,
        error=error,
        request_file="llm-request-event.json",
        response_file="llm-response-event.json",
        synthesis_file="synthesis-event.json",
    )


def save_concept_synthesis_artifacts(
    run_dir: Path,
    *,
    llm_request: Dict[str, Any],
    llm_response: Any,
    synthesis: Dict[str, Any],
    model: str,
    status: str,
    error: str = "",
) -> None:
    _save_synthesis_artifacts(
        run_dir,
        report_type="concept",
        llm_request=llm_request,
        llm_response=llm_response,
        synthesis=synthesis,
        model=model,
        status=status,
        error=error,
        request_file="llm-request-concept.json",
        response_file="llm-response-concept.json",
        synthesis_file="synthesis-concept.json",
    )


def save_trend_synthesis_artifacts(
    run_dir: Path,
    *,
    llm_request: Dict[str, Any],
    llm_response: Any,
    synthesis: Dict[str, Any],
    model: str,
    status: str,
    error: str = "",
) -> None:
    _save_synthesis_artifacts(
        run_dir,
        report_type="trend",
        llm_request=llm_request,
        llm_response=llm_response,
        synthesis=synthesis,
        model=model,
        status=status,
        error=error,
        request_file="llm-request-trend.json",
        response_file="llm-response-trend.json",
        synthesis_file="synthesis-trend.json",
    )


def _save_synthesis_artifacts(
    run_dir: Path,
    *,
    report_type: str,
    llm_request: Dict[str, Any],
    llm_response: Any,
    synthesis: Dict[str, Any],
    model: str,
    status: str,
    error: str,
    request_file: str,
    response_file: str,
    synthesis_file: str,
) -> None:
    metadata = read_json(run_dir / "metadata.json")
    _write_json(run_dir / request_file, _without_sensitive_headers(llm_request))
    _write_json(run_dir / response_file, llm_response)
    _write_json(run_dir / synthesis_file, synthesis)
    generated_at = utc_now_iso()
    derived = [
        item
        for item in metadata.get("derived_artifacts", [])
        if not (item.get("kind") == "synthesis" and item.get("report_type") == report_type)
    ]
    derived.append(
        {
            "kind": "synthesis",
            "report_type": report_type,
            "files": [request_file, response_file, synthesis_file],
            "generated_at": generated_at,
            "mode": "llm",
            "model": model,
            "status": status,
            "error": error,
        }
    )
    metadata["updated_at"] = generated_at
    metadata["derived_artifacts"] = derived
    _refresh_artifact_files(run_dir, metadata)
    _write_json(run_dir / "metadata.json", metadata)


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: Path, data: Any) -> None:
    Path(path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def _without_sensitive_headers(data: Dict[str, Any]) -> Dict[str, Any]:
    sanitized = json.loads(json.dumps(data))
    headers = sanitized.get("headers")
    if isinstance(headers, dict):
        for key in list(headers):
            if str(key).lower() in {"authorization", "api-key", "x-api-key"}:
                headers[key] = "[redacted]"
    return sanitized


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
    current_metadata_path = run_dir / "metadata.json"
    current_derived = metadata.get("derived_artifacts", [])
    if current_metadata_path.exists():
        current_derived = read_json(current_metadata_path).get("derived_artifacts", current_derived)
    derived = [
        item
        for item in current_derived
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
