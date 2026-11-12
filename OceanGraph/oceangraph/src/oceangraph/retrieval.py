from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from uuid import uuid4

from .artifacts import read_json
from .evidence_signals import match_role_signals, normalized_evidence_text
from .planning import ResearchPlanError, ResearchPlanStore
from .workspace import WorkspaceStore, stable_evidence_id


RETRIEVAL_CHECKPOINT_SCHEMA_VERSION = "1.0"
COVERAGE_SCHEMA_VERSION = "1.0"
RETRIEVAL_TRACE_SCHEMA_VERSION = "1.0"
CHECKPOINT_FILENAME = "retrieval-checkpoint.json"
COVERAGE_FILENAME = "coverage.json"
TRACE_FILENAME = "retrieval-trace.jsonl"

NORMAL_STOP_REASONS = {
    "coverage_complete",
    "budget_exhausted",
    "no_coverage_gain",
    "no_actions_remaining",
    "action_limit",
    "user_stopped",
}

class RetrievalError(ResearchPlanError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def stable_document_id(item: Mapping[str, Any]) -> str:
    source_key, _ = _document_source_identity(item)
    digest = hashlib.sha256(source_key.encode("utf-8")).hexdigest()[:20]
    return f"DOC-{digest}"


class RetrievalController:
    def __init__(
        self,
        workspace_store: WorkspaceStore,
        plan_store: ResearchPlanStore,
        runs_dir: Path,
    ):
        self.workspace_store = workspace_store
        self.plan_store = plan_store
        self.runs_dir = Path(runs_dir)

    def start(
        self,
        workspace_id: str,
        *,
        resume: bool = False,
        max_no_gain_rounds: int = 1,
        min_new_documents: int = 1,
    ) -> Dict[str, Any]:
        if max_no_gain_rounds < 1:
            raise RetrievalError("max_no_gain_rounds must be at least 1.")
        if min_new_documents < 1:
            raise RetrievalError("min_new_documents must be at least 1.")
        plan = self.plan_store.load(workspace_id)
        workflow_summary = _workflow_summary(plan)
        checkpoint_path = self._checkpoint_path(workspace_id)
        trace_path = self._trace_path(workspace_id)
        if checkpoint_path.exists():
            checkpoint = self.load_checkpoint(workspace_id)
            if checkpoint["plan_id"] != plan["plan_id"]:
                raise RetrievalError(
                    "Retrieval checkpoint belongs to a different plan; archive the current retrieval state before starting the new plan."
                )
            if not resume:
                raise RetrievalError(
                    "Retrieval checkpoint already exists; use --resume to continue it."
                )
            checkpoint["status"] = "running"
            checkpoint["stop_reason"] = None
            checkpoint["stop_requested"] = False
            checkpoint["consecutive_no_gain_rounds"] = 0
            checkpoint["settings"] = {
                "max_no_gain_rounds": max_no_gain_rounds,
                "min_new_documents": min_new_documents,
            }
            if workflow_summary is not None:
                checkpoint["workflow_profile"] = workflow_summary
            checkpoint["updated_at"] = utc_now_iso()
            self._write_checkpoint(workspace_id, checkpoint)
            self.workspace_store.append_event(
                workspace_id,
                "retrieval_resumed",
                {"plan_id": plan["plan_id"]},
            )
        else:
            if trace_path.exists():
                raise RetrievalError(
                    f"Retrieval trace exists without checkpoint: {trace_path}"
                )
            now = utc_now_iso()
            checkpoint = {
                "schema_version": RETRIEVAL_CHECKPOINT_SCHEMA_VERSION,
                "retrieval_id": f"RET-{uuid4().hex[:12]}",
                "workspace_id": workspace_id,
                "plan_id": plan["plan_id"],
                "branch_id": plan["branch_id"],
                "status": "running",
                "stop_reason": None,
                "stop_requested": False,
                "created_at": now,
                "updated_at": now,
                "round_count": 0,
                "consecutive_no_gain_rounds": 0,
                "known_evidence_ids": [],
                "known_document_ids": [],
                "documents": {},
                "observed_run_ids": [],
                "settings": {
                    "max_no_gain_rounds": max_no_gain_rounds,
                    "min_new_documents": min_new_documents,
                },
            }
            if workflow_summary is not None:
                checkpoint["workflow_profile"] = workflow_summary
            trace_path.parent.mkdir(parents=True, exist_ok=True)
            trace_path.write_text("", encoding="utf-8")
            self._write_checkpoint(workspace_id, checkpoint)
            self.workspace_store.register_artifacts(
                workspace_id,
                {
                    "retrieval_checkpoint": CHECKPOINT_FILENAME,
                    "retrieval_trace": TRACE_FILENAME,
                    "coverage": COVERAGE_FILENAME,
                },
            )
            self.workspace_store.append_event(
                workspace_id,
                "retrieval_started",
                {"plan_id": plan["plan_id"], "retrieval_id": checkpoint["retrieval_id"]},
            )
        self._bootstrap_unobserved_runs(workspace_id)
        checkpoint = self.load_checkpoint(workspace_id)
        self._write_coverage(workspace_id, checkpoint)
        return checkpoint

    def load_checkpoint(self, workspace_id: str) -> Dict[str, Any]:
        path = self._checkpoint_path(workspace_id)
        if not path.exists():
            raise FileNotFoundError(
                f"Retrieval checkpoint not found for workspace: {workspace_id}"
            )
        checkpoint = _read_json(path)
        _validate_checkpoint(checkpoint, workspace_id)
        return checkpoint

    def read_trace(self, workspace_id: str) -> List[Dict[str, Any]]:
        path = self._trace_path(workspace_id)
        if not path.exists():
            return []
        return _read_jsonl(path)

    def next_action(self, workspace_id: str) -> Optional[Dict[str, Any]]:
        checkpoint = self.load_checkpoint(workspace_id)
        if checkpoint["status"] != "running":
            return None
        if checkpoint.get("stop_requested"):
            self.stop(workspace_id, "user_stopped")
            return None
        self.plan_store.disable_satisfied_verifications(workspace_id)
        plan = self.plan_store.load(workspace_id)
        if _all_required_cells_covered(plan):
            self.stop(workspace_id, "coverage_complete")
            return None
        if plan["budget"]["used_requests"] >= plan["budget"]["max_requests"]:
            self.stop(workspace_id, "budget_exhausted")
            return None
        candidates: List[Tuple[int, int, int, Dict[str, Any]]] = []
        action_by_id = {action["action_id"]: action for action in plan["actions"]}
        for index, action in enumerate(plan["actions"]):
            if not action["enabled"] or action["status"] in {"disabled", "completed"}:
                continue
            if any(
                action_by_id[dependency_id]["status"] != "completed"
                for dependency_id in action["depends_on"]
            ):
                continue
            pass_type = _pass_type(plan, action)
            priority = {"precision": 0, "coverage": 1, "conflict": 2}[pass_type]
            stage_order = int(action.get("stage_order") or 0)
            candidates.append((stage_order, priority, index, action))
        if not candidates:
            self.stop(workspace_id, "no_actions_remaining")
            return None
        candidates.sort(key=lambda value: (value[0], value[1], value[2]))
        selected = deepcopy(candidates[0][3])
        if (plan.get("workflow_profile") or {}).get("skill_id") == "ocean-literature-review":
            trace = self.read_trace(workspace_id)
            if trace:
                from .query_strategy import scientific_query
                from .task_acceptance import source_quality
                last = trace[-1]
                evidence_path = self._resolve_run_dir(workspace_id, last["run_id"]) / "evidence.json"
                items = _read_json(evidence_path).get("items", []) if evidence_path.is_file() else []
                cells = {cell["cell_id"]: cell for cell in plan["coverage_cells"]}
                role = cells[selected["coverage_cell_ids"][0]]["kind"]
                reason = None
                if not items:
                    reason = "broaden_after_empty"
                elif not any(source_quality(item)["scientific"] for item in items):
                    reason = "seek_scientific_sources"
                elif not last["new_document_count"]:
                    reason = "change_angle_after_duplicates"
                if reason:
                    focus = {"core_relation": "direct evidence", "mechanism": "physiological mechanism",
                             "region": "regional field observations", "conflict": "null results boundary conditions"}.get(role, role)
                    focus += " research article" if reason == "seek_scientific_sources" else " comparative study"
                    query = scientific_query(plan["goal"], focus, broad=reason == "broaden_after_empty")
                    used = {execution["actual_query"] for action in plan["actions"] for execution in action["executions"]}
                    if query not in used and query != selected["query"]:
                        selected = self.plan_store.adapt_action_query(workspace_id, selected["action_id"], query=query, reason=reason)
        return selected

    def observe_run(
        self,
        workspace_id: str,
        action_id: str,
        run_id: str,
        *,
        bootstrap: bool = False,
    ) -> Dict[str, Any]:
        checkpoint = self.load_checkpoint(workspace_id)
        existing = next(
            (
                record
                for record in self.read_trace(workspace_id)
                if record.get("run_id") == run_id
            ),
            None,
        )
        if existing is not None:
            return existing
        plan = self.plan_store.load(workspace_id)
        action = _find_action(plan, action_id)
        execution = next(
            (
                item
                for item in action.get("executions", [])
                if item.get("run_id") == run_id
            ),
            None,
        )
        if execution is None:
            raise RetrievalError(
                f"Run {run_id} is not recorded as an execution of {action_id}."
            )
        run_dir = self._resolve_run_dir(workspace_id, run_id)
        evidence = read_json(run_dir / "evidence.json")
        metadata = read_json(run_dir / "metadata.json")
        items = [item for item in evidence.get("items", []) if isinstance(item, Mapping)]
        returned_evidence_ids = [stable_evidence_id(item) for item in items]
        returned_document_ids = [stable_document_id(item) for item in items]
        known_evidence_ids = set(checkpoint["known_evidence_ids"])
        known_document_ids = set(checkpoint["known_document_ids"])
        new_evidence_ids = sorted(set(returned_evidence_ids) - known_evidence_ids)
        new_document_ids = sorted(set(returned_document_ids) - known_document_ids)
        self._update_document_catalog(checkpoint, items, run_id)

        cells_by_id = {cell["cell_id"]: cell for cell in plan["coverage_cells"]}
        cell_results: Dict[str, Dict[str, Any]] = {}
        for cell_id in action["coverage_cell_ids"]:
            cell_results[cell_id] = _assess_cell(
                cells_by_id[cell_id],
                items,
                new_document_ids=set(new_document_ids),
                scope=plan["scope"],
                run_status=str(metadata.get("status") or execution.get("status") or "error"),
            )
        newly_covered_cell_ids = [
            cell_id
            for cell_id, result in cell_results.items()
            if result["covered"] and cells_by_id[cell_id]["status"] != "covered"
        ]
        metrics = {
            "returned_evidence_count": len(items),
            "new_evidence_count": len(new_evidence_ids),
            "returned_document_count": len(set(returned_document_ids)),
            "new_document_count": len(new_document_ids),
            "newly_covered_cell_count": len(newly_covered_cell_ids),
            "newly_covered_cell_ids": newly_covered_cell_ids,
            "coverage_gain": len(new_document_ids) + len(newly_covered_cell_ids),
        }
        self.plan_store.record_coverage_assessment(
            workspace_id,
            action_id,
            run_id=run_id,
            cell_results=cell_results,
            metrics=metrics,
        )
        plan = self.plan_store.load(workspace_id)
        checkpoint["known_evidence_ids"] = sorted(
            known_evidence_ids | set(returned_evidence_ids)
        )
        checkpoint["known_document_ids"] = sorted(
            known_document_ids | set(returned_document_ids)
        )
        checkpoint["observed_run_ids"].append(run_id)
        checkpoint["round_count"] += 1
        if (
            len(new_document_ids) < checkpoint["settings"]["min_new_documents"]
            and not newly_covered_cell_ids
        ):
            checkpoint["consecutive_no_gain_rounds"] += 1
        else:
            checkpoint["consecutive_no_gain_rounds"] = 0

        run_status = str(metadata.get("status") or execution.get("status") or "error")
        stop_reason = self._stop_reason_after_round(
            checkpoint, plan, run_status=run_status
        )
        trace_record = {
            "schema_version": RETRIEVAL_TRACE_SCHEMA_VERSION,
            "trace_id": f"TR-{uuid4().hex[:12]}",
            "timestamp": utc_now_iso(),
            "retrieval_id": checkpoint["retrieval_id"],
            "workspace_id": workspace_id,
            "plan_id": plan["plan_id"],
            "round": checkpoint["round_count"],
            "origin": "checkpoint_recovery" if bootstrap else "workflow",
            "pass_type": _pass_type(plan, action),
            "action_id": action_id,
            "run_id": run_id,
            "run_status": run_status,
            "target_cell_ids": list(action["coverage_cell_ids"]),
            "cell_results": cell_results,
            **metrics,
            "new_evidence_ids": new_evidence_ids,
            "new_document_ids": new_document_ids,
            "decision": {
                "continue": stop_reason is None,
                "reason": stop_reason or "next_action",
            },
        }
        workflow_summary = _workflow_summary(plan)
        if workflow_summary is not None:
            trace_record["workflow_profile"] = {
                **workflow_summary,
                "stage": action.get("workflow_stage"),
                "stage_order": action.get("stage_order"),
            }
        _append_jsonl(self._trace_path(workspace_id), trace_record)
        if stop_reason is not None:
            checkpoint["status"] = "stopped"
            checkpoint["stop_reason"] = stop_reason
        checkpoint["updated_at"] = utc_now_iso()
        self._write_checkpoint(workspace_id, checkpoint)
        self._write_coverage(workspace_id, checkpoint)
        self.workspace_store.append_event(
            workspace_id,
            "retrieval_round_recorded",
            {
                "retrieval_id": checkpoint["retrieval_id"],
                "round": checkpoint["round_count"],
                "action_id": action_id,
                "run_id": run_id,
                "new_document_count": len(new_document_ids),
                "stop_reason": stop_reason,
            },
        )
        return trace_record

    def stop(self, workspace_id: str, reason: str) -> Dict[str, Any]:
        checkpoint = self.load_checkpoint(workspace_id)
        checkpoint["status"] = "stopped"
        checkpoint["stop_reason"] = reason
        checkpoint["stop_requested"] = False
        checkpoint["updated_at"] = utc_now_iso()
        self._write_checkpoint(workspace_id, checkpoint)
        self._write_coverage(workspace_id, checkpoint)
        self.workspace_store.append_event(
            workspace_id,
            "retrieval_stopped",
            {"retrieval_id": checkpoint["retrieval_id"], "reason": reason},
        )
        return checkpoint

    def request_stop(self, workspace_id: str) -> Dict[str, Any]:
        checkpoint = self.load_checkpoint(workspace_id)
        if checkpoint["status"] == "stopped":
            return checkpoint
        checkpoint["stop_requested"] = True
        checkpoint["updated_at"] = utc_now_iso()
        self._write_checkpoint(workspace_id, checkpoint)
        self.workspace_store.append_event(
            workspace_id,
            "retrieval_stop_requested",
            {"retrieval_id": checkpoint["retrieval_id"]},
        )
        return checkpoint

    def coverage(self, workspace_id: str) -> Dict[str, Any]:
        checkpoint = self.load_checkpoint(workspace_id)
        self._write_coverage(workspace_id, checkpoint)
        return _read_json(self._coverage_path(workspace_id))

    def render_status(self, workspace_id: str) -> str:
        checkpoint = self.load_checkpoint(workspace_id)
        coverage = self.coverage(workspace_id)
        summary = coverage["summary"]
        gain_summary = coverage["gain_summary"]
        lines = [
            f"Retrieval: {checkpoint['retrieval_id']}",
            f"Workspace: {workspace_id}",
            f"Plan: {checkpoint['plan_id']}",
            f"Status: {checkpoint['status']}",
            f"Stop reason: {checkpoint.get('stop_reason') or '(none)'}",
            f"Rounds: {checkpoint['round_count']}",
            f"Documents: {summary['document_count']}",
            f"Evidence items: {summary['evidence_count']}",
            (
                "Corpus gain: "
                f"documents={gain_summary['new_document_count']}, "
                f"evidence={gain_summary['new_evidence_count']}, "
                f"source-gain-rounds={gain_summary['source_gain_rounds']}"
            ),
            (
                "Coverage gain: "
                f"newly-covered={gain_summary['newly_covered_cell_count']}, "
                f"coverage-only-rounds={gain_summary['coverage_only_rounds']}, "
                f"no-gain-rounds={gain_summary['no_gain_rounds']}"
            ),
            (
                "Coverage cells: "
                f"covered={summary['covered_cells']}, "
                f"attempted={summary['attempted_cells']}, "
                f"unfilled={summary['unfilled_cells']}"
            ),
            "Cells:",
        ]
        if "workflow_profile" in checkpoint:
            workflow = checkpoint["workflow_profile"]
            lines.insert(
                3,
                (
                    "Workflow: "
                    f"{workflow['effective_mode']} skill={workflow['skill_id']} "
                    f"profile-revision={workflow['profile_revision']}"
                ),
            )
        for cell in coverage["cells"]:
            lines.append(
                f"- {cell['cell_id']} [{cell['status']}] {cell['label']}"
            )
        return "\n".join(lines) + "\n"

    def _bootstrap_unobserved_runs(self, workspace_id: str) -> None:
        checkpoint = self.load_checkpoint(workspace_id)
        plan = self.plan_store.load(workspace_id)
        known = set(checkpoint["observed_run_ids"])
        executions: List[Tuple[str, str, str]] = []
        for action in plan["actions"]:
            for execution in action.get("executions", []):
                run_id = str(execution.get("run_id") or "")
                if run_id and run_id not in known:
                    executions.append(
                        (
                            str(execution.get("created_at") or ""),
                            action["action_id"],
                            run_id,
                        )
                    )
        for _, action_id, run_id in sorted(executions):
            self.observe_run(
                workspace_id, action_id, run_id, bootstrap=True
            )

    def _stop_reason_after_round(
        self,
        checkpoint: Mapping[str, Any],
        plan: Mapping[str, Any],
        *,
        run_status: str,
    ) -> Optional[str]:
        if checkpoint.get("stop_requested"):
            return "user_stopped"
        if run_status == "error":
            return "action_failed"
        if run_status == "partial":
            return "action_partial"
        if _all_required_cells_covered(plan):
            return "coverage_complete"
        if plan["budget"]["used_requests"] >= plan["budget"]["max_requests"]:
            return "budget_exhausted"
        if checkpoint["consecutive_no_gain_rounds"] >= checkpoint["settings"][
            "max_no_gain_rounds"
        ] and not _has_unattempted_required_base_action(plan):
            return "no_coverage_gain"
        return None

    def _update_document_catalog(
        self,
        checkpoint: Dict[str, Any],
        items: Sequence[Mapping[str, Any]],
        run_id: str,
    ) -> None:
        for item in items:
            document_id = stable_document_id(item)
            evidence_id = stable_evidence_id(item)
            source_key, raw_document_id = _document_source_identity(item)
            entry = checkpoint["documents"].setdefault(
                document_id,
                {
                    "document_id": document_id,
                    "source": str(item.get("source") or ""),
                    "source_key": source_key,
                    "raw_document_id": raw_document_id,
                    "title": str(item.get("title") or ""),
                    "year": _publication_year(item),
                    "evidence_ids": [],
                    "run_ids": [],
                },
            )
            if evidence_id not in entry["evidence_ids"]:
                entry["evidence_ids"].append(evidence_id)
            if run_id not in entry["run_ids"]:
                entry["run_ids"].append(run_id)

    def _resolve_run_dir(self, workspace_id: str, run_id: str) -> Path:
        workspace = self.workspace_store.load(workspace_id)
        for run in workspace.get("runs", []):
            if run.get("run_id") == run_id and run.get("run_dir"):
                return Path(str(run["run_dir"]))
        return self.runs_dir / run_id

    def _write_coverage(
        self, workspace_id: str, checkpoint: Mapping[str, Any]
    ) -> None:
        plan = self.plan_store.load(workspace_id)
        covered = sum(1 for cell in plan["coverage_cells"] if cell["status"] == "covered")
        attempted = sum(
            1 for cell in plan["coverage_cells"] if cell["status"] == "attempted"
        )
        unfilled = sum(
            1 for cell in plan["coverage_cells"] if cell["status"] == "unfilled"
        )
        unexecuted = [
            action["action_id"]
            for action in plan["actions"]
            if action["enabled"] and action["status"] != "completed"
        ]
        value = {
            "schema_version": COVERAGE_SCHEMA_VERSION,
            "updated_at": utc_now_iso(),
            "retrieval_id": checkpoint["retrieval_id"],
            "workspace_id": workspace_id,
            "plan_id": plan["plan_id"],
            "branch_id": plan["branch_id"],
            "status": checkpoint["status"],
            "stop_reason": checkpoint.get("stop_reason"),
            "summary": {
                "round_count": checkpoint["round_count"],
                "evidence_count": len(checkpoint["known_evidence_ids"]),
                "document_count": len(checkpoint["known_document_ids"]),
                "total_cells": len(plan["coverage_cells"]),
                "covered_cells": covered,
                "attempted_cells": attempted,
                "unfilled_cells": unfilled,
            },
            "gain_summary": _build_gain_summary(self.read_trace(workspace_id)),
            "cells": deepcopy(plan["coverage_cells"]),
            "documents": [
                deepcopy(checkpoint["documents"][document_id])
                for document_id in sorted(checkpoint["documents"])
            ],
            "unexecuted_action_ids": unexecuted,
        }
        workflow_summary = _workflow_summary(plan)
        if workflow_summary is not None:
            value["workflow_profile"] = workflow_summary
        _write_json(self._coverage_path(workspace_id), value)

    def _write_checkpoint(
        self, workspace_id: str, checkpoint: Mapping[str, Any]
    ) -> None:
        _validate_checkpoint(checkpoint, workspace_id)
        _write_json(self._checkpoint_path(workspace_id), checkpoint)

    def _workspace_dir(self, workspace_id: str) -> Path:
        return self.workspace_store.workspace_dir(workspace_id)

    def _checkpoint_path(self, workspace_id: str) -> Path:
        return self._workspace_dir(workspace_id) / CHECKPOINT_FILENAME

    def _coverage_path(self, workspace_id: str) -> Path:
        return self._workspace_dir(workspace_id) / COVERAGE_FILENAME

    def _trace_path(self, workspace_id: str) -> Path:
        return self._workspace_dir(workspace_id) / TRACE_FILENAME


def _validate_checkpoint(checkpoint: Mapping[str, Any], workspace_id: str) -> None:
    if checkpoint.get("schema_version") != RETRIEVAL_CHECKPOINT_SCHEMA_VERSION:
        raise RetrievalError(
            f"Unsupported retrieval checkpoint schema: {checkpoint.get('schema_version')!r}"
        )
    if checkpoint.get("workspace_id") != workspace_id:
        raise RetrievalError(
            f"Retrieval checkpoint workspace mismatch: expected {workspace_id}."
        )
    for field in ("retrieval_id", "plan_id", "branch_id"):
        if not str(checkpoint.get(field) or "").strip():
            raise RetrievalError(f"Retrieval checkpoint field is empty: {field}")
    if checkpoint.get("status") not in {"running", "stopped"}:
        raise RetrievalError(
            f"Invalid retrieval checkpoint status: {checkpoint.get('status')}"
        )
    for field in (
        "known_evidence_ids",
        "known_document_ids",
        "observed_run_ids",
    ):
        if not isinstance(checkpoint.get(field), list):
            raise RetrievalError(f"Retrieval checkpoint {field} must be an array.")
    if not isinstance(checkpoint.get("documents"), Mapping):
        raise RetrievalError("Retrieval checkpoint documents must be an object.")
    for field in ("round_count", "consecutive_no_gain_rounds"):
        if not isinstance(checkpoint.get(field), int) or checkpoint[field] < 0:
            raise RetrievalError(f"Retrieval checkpoint {field} is invalid.")
    settings = checkpoint.get("settings")
    if not isinstance(settings, Mapping):
        raise RetrievalError("Retrieval checkpoint settings must be an object.")
    for field in ("max_no_gain_rounds", "min_new_documents"):
        if not isinstance(settings.get(field), int) or settings[field] < 1:
            raise RetrievalError(f"Retrieval checkpoint setting is invalid: {field}")
    workflow = checkpoint.get("workflow_profile")
    if workflow is not None:
        if not isinstance(workflow, Mapping):
            raise RetrievalError("Retrieval checkpoint workflow_profile must be an object.")
        for field in (
            "profile_version",
            "skill_id",
            "requested_mode",
            "effective_mode",
            "profile_revision",
        ):
            if field not in workflow:
                raise RetrievalError(
                    f"Retrieval checkpoint workflow_profile is missing: {field}"
                )


def _workflow_summary(plan: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    profile = plan.get("workflow_profile")
    if not isinstance(profile, Mapping):
        return None
    return {
        "profile_version": str(profile["profile_version"]),
        "skill_id": str(profile["skill_id"]),
        "requested_mode": str(profile["requested_mode"]),
        "effective_mode": str(profile["effective_mode"]),
        "profile_revision": int(profile["profile_revision"]),
    }


def _build_gain_summary(
    trace_records: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    new_document_count = 0
    new_evidence_count = 0
    newly_covered_cell_count = 0
    source_gain_rounds = 0
    coverage_only_rounds = 0
    no_gain_rounds = 0
    for record in trace_records:
        documents = int(record.get("new_document_count") or 0)
        evidence = int(record.get("new_evidence_count") or 0)
        cells = int(record.get("newly_covered_cell_count") or 0)
        new_document_count += documents
        new_evidence_count += evidence
        newly_covered_cell_count += cells
        if documents > 0 or evidence > 0:
            source_gain_rounds += 1
        elif cells > 0:
            coverage_only_rounds += 1
        else:
            no_gain_rounds += 1
    last_round = None
    if trace_records:
        record = trace_records[-1]
        last_round = {
            "new_document_count": int(record.get("new_document_count") or 0),
            "new_evidence_count": int(record.get("new_evidence_count") or 0),
            "newly_covered_cell_count": int(
                record.get("newly_covered_cell_count") or 0
            ),
        }
    return {
        "new_document_count": new_document_count,
        "new_evidence_count": new_evidence_count,
        "newly_covered_cell_count": newly_covered_cell_count,
        "source_gain_rounds": source_gain_rounds,
        "coverage_only_rounds": coverage_only_rounds,
        "no_gain_rounds": no_gain_rounds,
        "last_round": last_round,
    }


def _pass_type(plan: Mapping[str, Any], action: Mapping[str, Any]) -> str:
    cells = {
        cell["cell_id"]: cell for cell in plan.get("coverage_cells", [])
    }
    kinds = {
        str(cells[cell_id].get("kind") or "")
        for cell_id in action.get("coverage_cell_ids", [])
        if cell_id in cells
    }
    if "core_relation" in kinds:
        return "precision"
    if "conflict" in kinds:
        return "conflict"
    return "coverage"


def _all_required_cells_covered(plan: Mapping[str, Any]) -> bool:
    required = [
        cell for cell in plan.get("coverage_cells", []) if cell.get("required", True)
    ]
    return bool(required) and all(cell.get("status") == "covered" for cell in required)


def _has_unattempted_required_base_action(plan: Mapping[str, Any]) -> bool:
    """Let reachable required sources get a first attempt within the budget."""
    cells = {cell["cell_id"]: cell for cell in plan.get("coverage_cells", [])}
    actions = {action["action_id"]: action for action in plan.get("actions", [])}
    for action in actions.values():
        if (
            not action.get("enabled")
            or action.get("status") != "planned"
            or action.get("executions")
            or action.get("workflow_stage", "base_coverage") != "base_coverage"
        ):
            continue
        if not all(
            actions.get(dependency_id, {}).get("status") == "completed"
            for dependency_id in action.get("depends_on", [])
        ):
            continue
        if any(
            cells[cell_id].get("required", True)
            and cells[cell_id].get("status") != "covered"
            for cell_id in action.get("coverage_cell_ids", [])
            if cell_id in cells
        ):
            return True
    return False


def _assess_cell(
    cell: Mapping[str, Any],
    items: Sequence[Mapping[str, Any]],
    *,
    new_document_ids: set[str],
    scope: Mapping[str, Any],
    run_status: str,
) -> Dict[str, Any]:
    if run_status not in {"success", "partial"}:
        return {"covered": False, "reason": "request_failed"}
    # Novelty controls document counts; it does not determine evidence support.
    # Keep new_document_ids in the call contract for existing callers.
    candidates = list(items)
    if not candidates:
        return {"covered": False, "reason": "no_evidence"}
    kind = str(cell.get("kind") or "user_defined")
    if kind in {"core_relation", "user_defined"}:
        return {"covered": True, "reason": "evidence_available"}
    if kind == "mechanism":
        explicit = [str(value).casefold() for value in scope.get("mechanisms", [])]
        covered = any(
            match_role_signals(
                normalized_evidence_text(item),
                "foundation_mechanism",
                extra_terms=explicit,
            )
            for item in candidates
        )
        return {
            "covered": covered,
            "reason": "mechanism_signal" if covered else "missing_mechanism_signal",
        }
    if kind == "region":
        regions = [str(value).casefold() for value in scope.get("regions", [])]
        if not regions:
            from .literature_review import _KNOWN_REGION_MARKERS
            combined = " ".join(normalized_evidence_text(item) for item in candidates).casefold()
            covered = any(region.casefold() in combined for region in _KNOWN_REGION_MARKERS)
            return {"covered": covered, "reason": "regional_context_signal" if covered else "missing_regional_context_signal"}
        combined = " ".join(_searchable_text(item) for item in candidates).casefold()
        covered = bool(regions) and all(region in combined for region in regions)
        return {
            "covered": covered,
            "reason": "region_signal" if covered else "missing_region_signal",
        }
    if kind == "time":
        covered = any(_satisfies_time_scope(item, scope.get("time") or {}) for item in candidates)
        return {
            "covered": covered,
            "reason": "time_metadata_match" if covered else "missing_time_metadata_match",
        }
    if kind == "event_evidence":
        covered = any(str(item.get("source") or "") == "news_wiki" for item in candidates)
        return {
            "covered": covered,
            "reason": "event_document" if covered else "missing_event_document",
        }
    if kind == "conflict":
        covered = any(
            match_role_signals(
                normalized_evidence_text(item), "conflict_boundary"
            )
            for item in candidates
        )
        return {
            "covered": covered,
            "reason": "conflict_signal" if covered else "missing_conflict_signal",
        }
    return {"covered": True, "reason": "evidence_available"}


def _searchable_text(item: Mapping[str, Any]) -> str:
    parts = [
        str(item.get("title") or ""),
        str(item.get("summary") or ""),
        " ".join(str(value) for value in item.get("keywords", []) if value),
    ]
    raw = item.get("raw")
    if isinstance(raw, Mapping):
        parts.append(json.dumps(raw, ensure_ascii=False, sort_keys=True))
    return " ".join(parts)


def _satisfies_time_scope(item: Mapping[str, Any], scope: Mapping[str, Any]) -> bool:
    year = _publication_year(item)
    if year is None:
        return False
    if not any(
        key in scope
        for key in ("after_year", "before_year", "year", "start_date", "end_date")
    ):
        return False
    try:
        if "after_year" in scope and year <= int(scope["after_year"]):
            return False
        if "before_year" in scope and year >= int(scope["before_year"]):
            return False
        if "year" in scope and year != int(scope["year"]):
            return False
        if "start_date" in scope and year < int(str(scope["start_date"])[:4]):
            return False
        if "end_date" in scope and year > int(str(scope["end_date"])[:4]):
            return False
    except (TypeError, ValueError):
        return False
    return True


def _publication_year(item: Mapping[str, Any]) -> Optional[int]:
    paper = item.get("paper")
    if isinstance(paper, Mapping):
        publication = paper.get("publication")
        if isinstance(publication, Mapping) and publication.get("year") is not None:
            try:
                return int(publication["year"])
            except (TypeError, ValueError):
                pass
    raw = item.get("raw")
    if isinstance(raw, Mapping):
        raw_paper = raw.get("paper")
        if isinstance(raw_paper, Mapping) and raw_paper.get("year") is not None:
            try:
                return int(raw_paper["year"])
            except (TypeError, ValueError):
                pass
        for key in ("year", "publication_year"):
            if raw.get(key) is not None:
                try:
                    return int(raw[key])
                except (TypeError, ValueError):
                    pass
    return None


def _document_source_identity(item: Mapping[str, Any]) -> Tuple[str, str]:
    source = str(item.get("source") or "unknown")
    paper = item.get("paper")
    paper = paper if isinstance(paper, Mapping) else {}
    news = item.get("news")
    news = news if isinstance(news, Mapping) else {}
    raw = item.get("raw")
    raw = raw if isinstance(raw, Mapping) else {}
    raw_paper = raw.get("paper")
    raw_paper = raw_paper if isinstance(raw_paper, Mapping) else {}
    raw_article = raw.get("article")
    raw_article = raw_article if isinstance(raw_article, Mapping) else {}
    if source == "paper_wiki":
        identifier = str(
            paper.get("paper_id")
            or raw_paper.get("id")
            or raw.get("paper_id")
            or ""
        ).strip()
        if not identifier:
            section_id = str(paper.get("section_id") or "").strip()
            identifier = section_id.split("#", 1)[0] if section_id else ""
    elif source == "news_wiki":
        identifier = str(
            news.get("article_id")
            or raw_article.get("id")
            or raw.get("article_id")
            or news.get("event_id")
            or raw.get("event_id")
            or ""
        ).strip()
    else:
        identifier = ""
    if not identifier:
        identifier = str(item.get("url") or item.get("title") or item.get("summary") or "")
    return f"{source}:{identifier}", identifier


def _find_action(plan: Mapping[str, Any], action_id: str) -> Dict[str, Any]:
    for action in plan.get("actions", []):
        if action.get("action_id") == action_id:
            return action
    raise RetrievalError(f"Query action not found: {action_id}")


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise RetrievalError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise RetrievalError(f"Expected JSON object in {path}.")
    return value


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8-sig").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise RetrievalError(
                f"Invalid JSONL in {path} at line {line_number}: {exc}"
            ) from exc
        if not isinstance(value, dict):
            raise RetrievalError(
                f"Expected JSON object in {path} at line {line_number}."
            )
        records.append(value)
    return records


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _append_jsonl(path: Path, value: Mapping[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")
