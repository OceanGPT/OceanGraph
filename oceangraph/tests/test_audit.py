from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from oceangraph import cli
from oceangraph.audit import (
    AuditError,
    append_operation_event,
    build_audit_summary,
    build_operation_event,
    checkpoint_reference,
    operation_event_from_run_metadata,
    operation_event_from_analysis_result,
    sanitize_error_message,
    write_workspace_audit,
)
from oceangraph.workspace import WorkspaceStore


SCHEMA_DIR = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"
WORKSPACE_ID = "WS-AUDIT-001"
CHECKPOINT = {
    "kind": "retrieval",
    "id": "RET-AUDIT-001",
    "path": "retrieval-checkpoint.json",
    "resumable": True,
}


def _error(error_class, code, *, http_status=None, retryable=False, provider_id=None, provider_status=None):
    return {
        "class": error_class,
        "code": code,
        "message": f"fixture {code}",
        "retryable": retryable,
        "http_status": http_status,
        "provider_request_id": provider_id,
        "provider_request_id_status": provider_status or ("provided" if provider_id else "not_returned"),
    }


def _recovery(decision, *, checkpoint=None):
    return {
        "decision": decision,
        "reason": f"fixture recovery: {decision}",
        "checkpoint": checkpoint,
    }


def _event(
    operation_id,
    status,
    *,
    run_id,
    attempt=1,
    error=None,
    recovery=None,
    evidence_usable=False,
    stage="retrieval",
    timestamp="2026-10-14T01:00:00Z",
):
    return build_operation_event(
        operation_id=operation_id,
        workspace_id=WORKSPACE_ID,
        run_id=run_id,
        stage=stage,
        source="hosted" if stage == "retrieval" else "analysis",
        action="search-papers" if stage == "retrieval" else "execute-analysis",
        attempt=attempt,
        duration_seconds=0.25,
        required=True,
        status=status,
        evidence_usable=evidence_usable,
        affected_scope=[] if status == "success" else [stage],
        error=error,
        recovery=recovery,
        event_id=f"EVT-{operation_id}-{attempt}-{status}",
        timestamp=timestamp,
    )


def test_mixed_failures_are_partial_and_only_successful_evidence_is_usable():
    events = [
        _event(
            "OP-RATE",
            "failed",
            run_id="RUN-429",
            error=_error("rate_limit", "http_429", http_status=429, retryable=True),
            recovery=_recovery("resume_checkpoint", checkpoint=CHECKPOINT),
        ),
        _event(
            "OP-SCHEMA",
            "failed",
            run_id="RUN-SCHEMA",
            error=_error("schema", "response_schema"),
            recovery=_recovery("manual_action"),
            timestamp="2026-10-14T01:00:01Z",
        ),
        _event(
            "OP-SUCCESS",
            "success",
            run_id="RUN-OK",
            evidence_usable=True,
            timestamp="2026-10-14T01:00:02Z",
        ),
    ]

    summary = build_audit_summary(events, workspace_id=WORKSPACE_ID)

    assert summary["status"] == "partial"
    assert summary["usable_run_ids"] == ["RUN-OK"]
    assert summary["affected_scope"] == ["retrieval"]
    assert summary["history_error_counts"] == {"rate_limit": 1, "schema": 1}
    assert summary["current_error_counts"] == {"rate_limit": 1, "schema": 1}
    assert len(summary["failed_operations"]) == 2
    assert summary["resume_candidates"][0]["checkpoint"] == CHECKPOINT


def test_later_success_recovers_operation_but_keeps_failure_history():
    events = [
        _event(
            "OP-RETRY",
            "failed",
            run_id="RUN-1",
            error=_error("rate_limit", "http_429", http_status=429, retryable=True),
            recovery=_recovery("retry_recommended"),
        ),
        _event(
            "OP-RETRY",
            "success",
            run_id="RUN-2",
            attempt=2,
            evidence_usable=True,
            timestamp="2026-10-14T01:01:00Z",
        ),
    ]

    summary = build_audit_summary(events, workspace_id=WORKSPACE_ID)

    assert summary["status"] == "success"
    assert summary["history_error_counts"] == {"rate_limit": 1}
    assert summary["current_error_counts"] == {}
    assert summary["failed_operations"] == []
    assert summary["usable_run_ids"] == ["RUN-2"]
    assert summary["current_operations"][0]["attempt"] == 2


def test_run_metadata_classifies_pre_header_connection_failure_and_redacts_message():
    metadata = {
        "run_id": "RUN-CONNECTION",
        "workspace_id": WORKSPACE_ID,
        "action_id": "QA-0001",
        "command": "workspace continue papers",
        "status": "error",
        "created_at": "2026-10-14T02:00:00Z",
        "duration_seconds": 1.5,
        "http_status": None,
        "evidence_count": 0,
        "source_errors": {
            "paper_wiki": {
                "code": "connection_error",
                "message": "Bearer secret OCEANGRAPH_API_KEY=og_live_example https://api.test/search?token=secret",
                "retryable": True,
                "details": {"provider_request_id_status": "unavailable_before_headers"},
            }
        },
        "source_provenance": {"paper_wiki": {"provider": "hosted"}},
    }

    event = operation_event_from_run_metadata(metadata)
    error = event["data"]["error"]

    assert error["class"] == "connection"
    assert error["provider_request_id"] is None
    assert error["provider_request_id_status"] == "unavailable_before_headers"
    serialized = json.dumps(event)
    assert "og_live_example" not in serialized
    assert "token=secret" not in serialized
    assert "Bearer secret" not in serialized
    assert "[redacted]" in error["message"]


def test_sanitizer_bounds_messages_and_removes_common_secret_shapes():
    source = (
        "Authorization: Bearer abcdef Cookie=session-secret "
        "access_token=token-secret API_KEY=key-secret "
        "https://example.test/path?a=1&token=2 " + "x" * 700
    )

    sanitized = sanitize_error_message(source)

    assert len(sanitized) <= 500
    assert "abcdef" not in sanitized
    assert "session-secret" not in sanitized
    assert "token-secret" not in sanitized
    assert "key-secret" not in sanitized
    assert "a=1" not in sanitized
    assert "[redacted]" in sanitized
    assert sanitized.endswith("…[truncated]")


def test_analysis_result_adapter_distinguishes_success_and_quality_failure():
    success = {
        "analysis_id": "AN-audit-success",
        "plan_id": "AP-audit-plan",
        "generated_at": "2026-10-14T02:30:00Z",
        "status": "success",
        "quality": {"passed": True, "checks": []},
        "errors": [],
    }
    failed = {
        **success,
        "analysis_id": "AN-audit-failed",
        "status": "failed",
        "quality": {"passed": False, "checks": [{"name": "record_count", "passed": False}]},
        "errors": ["Record count is below the approved minimum."],
    }

    success_event = operation_event_from_analysis_result(success, workspace_id=WORKSPACE_ID)
    failed_event = operation_event_from_analysis_result(failed, workspace_id=WORKSPACE_ID)

    assert success_event["data"]["status"] == "success"
    assert success_event["data"]["evidence_usable"] is True
    assert failed_event["data"]["error"]["class"] == "data_quality"
    assert failed_event["data"]["recovery"]["decision"] == "manual_action"


def test_legacy_events_remain_ordered_and_workspace_ownership_is_enforced(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_dir = store.create(goal="Audit test", workspace_id=WORKSPACE_ID)
    before = store.read_events(WORKSPACE_ID)
    event = _event("OP-APPEND", "success", run_id="RUN-OK", evidence_usable=True)

    append_operation_event(workspace_dir, event)

    after = store.read_events(WORKSPACE_ID)
    assert after[: len(before)] == before
    assert after[-1] == event
    wrong = deepcopy(event)
    wrong["data"]["workspace_id"] = "WS-OTHER"
    with pytest.raises(AuditError, match="workspace mismatch"):
        append_operation_event(workspace_dir, wrong)


def test_append_reapplies_redaction_before_persisting_external_event(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_dir = store.create(goal="Audit redaction test", workspace_id=WORKSPACE_ID)
    event = _event(
        "OP-REDACT",
        "failed",
        run_id="RUN-REDACT",
        error=_error("request", "request_error"),
        recovery=_recovery("manual_action"),
    )
    event["data"]["error"]["message"] = (
        "Authorization: Bearer secret-token "
        "https://example.test/search?api_key=secret-key"
    )

    append_operation_event(workspace_dir, event)

    persisted = store.read_events(WORKSPACE_ID)[-1]
    serialized = json.dumps(persisted)
    assert "secret-token" not in serialized
    assert "secret-key" not in serialized
    assert "[redacted]" in persisted["data"]["error"]["message"]


def test_checkpoint_reference_rejects_cross_workspace_and_missing_identity(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_dir = store.create(goal="Audit test", workspace_id=WORKSPACE_ID)
    checkpoint_path = workspace_dir / "retrieval-checkpoint.json"
    checkpoint_path.write_text(
        json.dumps({"workspace_id": "WS-OTHER", "retrieval_id": "RET-X", "status": "running"}),
        encoding="utf-8",
    )
    with pytest.raises(AuditError, match="workspace mismatch"):
        checkpoint_reference(workspace_dir)

    checkpoint_path.write_text(
        json.dumps({"workspace_id": WORKSPACE_ID, "status": "running"}),
        encoding="utf-8",
    )
    with pytest.raises(AuditError, match="stable identifier"):
        checkpoint_reference(workspace_dir)


def test_summary_and_event_validate_against_schemas_and_writes_are_stable(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_dir = store.create(goal="Audit test", workspace_id=WORKSPACE_ID)
    event = _event("OP-SUCCESS", "success", run_id="RUN-OK", evidence_usable=True)
    summary = build_audit_summary([event], workspace_id=WORKSPACE_ID)
    instances = {
        "operation-audit-event-1.0.schema.json": event,
        "audit-summary-1.0.schema.json": summary,
    }
    for filename, instance in instances.items():
        schema = json.loads((SCHEMA_DIR / filename).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(instance)

    json_path, markdown_path = write_workspace_audit(workspace_dir, summary)
    first = (json_path.read_bytes(), markdown_path.read_bytes())
    write_workspace_audit(workspace_dir, summary)
    assert first == (json_path.read_bytes(), markdown_path.read_bytes())


def test_recorded_run_appends_audit_and_cli_builds_summary(tmp_path, capsys):
    workspaces = tmp_path / "workspaces"
    runs = tmp_path / "runs"
    store = WorkspaceStore(workspaces)
    workspace_dir = store.create(goal="Audit test", workspace_id=WORKSPACE_ID)
    (workspace_dir / "retrieval-checkpoint.json").write_text(
        json.dumps({
            "workspace_id": WORKSPACE_ID,
            "retrieval_id": "RET-AUDIT-001",
            "status": "stopped",
        }),
        encoding="utf-8",
    )
    run_dir = runs / "RUN-429"
    run_dir.mkdir(parents=True)
    metadata = {
        "run_id": "RUN-429",
        "workspace_id": WORKSPACE_ID,
        "parent_run_id": None,
        "branch_id": "main",
        "query": "not copied into audit",
        "command": "workspace continue papers",
        "status": "error",
        "created_at": "2026-10-14T03:00:00Z",
        "duration_seconds": 0.5,
        "http_status": 429,
        "evidence_count": 0,
        "action_id": "QA-0001",
        "source_errors": {
            "paper_wiki": {
                "code": "http_429",
                "message": "HTTP 429",
                "retryable": True,
                "details": {
                    "provider_request_id": "provider-trace-1",
                    "provider_request_id_status": "provided",
                },
            }
        },
        "source_provenance": {"paper_wiki": {"provider": "hosted"}},
    }
    (run_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    (run_dir / "evidence.json").write_text(
        json.dumps({"schema_version": "2.0", "items": []}), encoding="utf-8"
    )
    (run_dir / "request.json").write_text(
        json.dumps({"method": "POST", "endpoint": "/v1/search", "body": {}}),
        encoding="utf-8",
    )

    store.record_run(WORKSPACE_ID, run_dir)
    operation_events = [item for item in store.read_events(WORKSPACE_ID) if item["type"] == "operation_audit"]
    assert len(operation_events) == 1
    assert operation_events[0]["data"]["error"]["class"] == "rate_limit"
    assert operation_events[0]["data"]["recovery"]["decision"] == "resume_checkpoint"

    code = cli.main([
        "--workspaces-dir", str(workspaces),
        "--runs-dir", str(runs),
        "workspace", "audit", WORKSPACE_ID,
    ])
    out = capsys.readouterr().out
    assert code == 0
    assert "Audit status: failed" in out
    audit = json.loads((workspace_dir / "audit.json").read_text(encoding="utf-8"))
    assert audit["resume_candidates"][0]["checkpoint"]["id"] == "RET-AUDIT-001"
    assert store.load(WORKSPACE_ID)["artifacts"]["audit"] == "audit.json"

    code = cli.main([
        "--workspaces-dir", str(workspaces),
        "--runs-dir", str(runs),
        "run", "show", "RUN-429",
    ])
    run_out = capsys.readouterr().out
    assert code == 0
    assert "error_class: rate_limit" in run_out
    assert "provider_request_id: provider-trace-1" in run_out

    code = cli.main([
        "--workspaces-dir", str(workspaces),
        "workspace", "show", WORKSPACE_ID,
    ])
    workspace_out = capsys.readouterr().out
    assert code == 0
    assert "audit_status: failed" in workspace_out
    assert "audit_resume_candidates: 1" in workspace_out
