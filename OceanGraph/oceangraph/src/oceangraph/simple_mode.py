from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from importlib import resources
import json
from pathlib import Path
import re
from typing import Any, Dict, Mapping, Optional, Sequence
from uuid import uuid4

from .analysis_executor import (
    approve_analysis_plan,
    create_analysis_plan,
    execute_analysis_plan,
    write_analysis_plan,
)
from .argo_adapter import ArgoAdapterError, inspect_argo_file, query_argo_file
from .claim_ledger import ClaimLedger
from .data_validator import record_validation_in_workspace, run_data_validation
from .dataset_matcher import load_claim, match_claim_to_datasets
from .document_ingest import DocumentIngestor
from .graph_ledger import GraphLedger
from .gap_map import run_gap_map, validate_dimension_config
from .hypothesis_grounding import run_hypothesis_grounding
from .hypothesis_generator import run_hypothesis_generation
from .observation_planner import run_observation_planner
from .grid_adapter import GridAdapterError, inspect_grid_file, query_grid_file
from .resource_bundle import export_workspace_resource
from .workspace import WorkspaceStore


SIMPLE_MODE_VERSION = "2.0"
REGISTRY_VERSION = "1.0"
PLAN_FILE = "orchestration-plan.json"
STATE_FILE = "orchestration-state.json"
RESULT_FILE = "task-result.json"
REPORT_FILE = "report-research-task.md"
UNIFIED_RESULT_FILE = "task-result.json"
SIMPLE_TASKS_DIR = "simple-tasks"
PLANNER_V2_PROMPT_FILE = "orchestrator-planner-v2.txt"
PLANNER_V2_SCHEMA_FILE = "orchestrator-planner-output-2.0.schema.json"

WORKFLOW_STATUSES = {"available", "planned"}
STATE_STATUSES = {
    "ready",
    "running",
    "awaiting_input",
    "awaiting_approval",
    "completed",
    "partial",
    "failed",
    "blocked",
}
INPUT_KINDS = {
    "document",
    "claim",
    "claim_candidates",
    "dataset_match",
    "grid_subset",
    "argo_observations",
    "analysis_plan",
    "analysis_result",
    "data_validation",
    "resource",
    "dimension_config",
    "netcdf",
    "unknown_json",
}


class SimpleModeError(ValueError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def load_planner_v2_prompt() -> str:
    path = resources.files("oceangraph").joinpath(
        "data", "orchestration", PLANNER_V2_PROMPT_FILE
    )
    try:
        value = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise SimpleModeError("Simple-mode Planner v2 prompt is unavailable.") from exc
    if value.count("{{INPUT_JSON}}") != 1:
        raise SimpleModeError("Planner v2 prompt must contain one input placeholder.")
    return value


def load_planner_v2_schema() -> Dict[str, Any]:
    path = resources.files("oceangraph").joinpath(
        "data", "orchestration", PLANNER_V2_SCHEMA_FILE
    )
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        raise SimpleModeError("Simple-mode Planner v2 output Schema is unavailable.") from exc
    if not isinstance(value, dict):
        raise SimpleModeError("Planner v2 output Schema must be an object.")
    return value


def render_planner_v2_prompt(value: Mapping[str, Any]) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return load_planner_v2_prompt().replace("{{INPUT_JSON}}", payload)


def validate_planner_v2_output(
    value: Any, *, allowed_workflow_ids: Sequence[str]
) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        raise SimpleModeError("Planner v2 output must be an object.")
    required = {"decision", "normalized_goal", "tasks", "clarification_question"}
    if set(value) != required:
        raise SimpleModeError("Planner v2 output fields are invalid.")
    decision = value.get("decision")
    if decision not in {"execute", "clarify", "block"}:
        raise SimpleModeError("Planner v2 decision is invalid.")
    if not str(value.get("normalized_goal") or "").strip():
        raise SimpleModeError("Planner v2 normalized_goal is empty.")
    tasks = value.get("tasks")
    if not isinstance(tasks, list) or len(tasks) > 5:
        raise SimpleModeError("Planner v2 tasks must contain at most five items.")
    allowed = set(allowed_workflow_ids)
    seen: set[str] = set()
    normalized_tasks = []
    for task in tasks:
        if not isinstance(task, Mapping) or set(task) != {"workflow_id", "objective"}:
            raise SimpleModeError("Planner v2 task fields are invalid.")
        workflow_id = str(task.get("workflow_id") or "")
        if workflow_id not in allowed or workflow_id in seen:
            raise SimpleModeError("Planner v2 selected an invalid or repeated workflow.")
        objective = str(task.get("objective") or "").strip()
        if not objective:
            raise SimpleModeError("Planner v2 task objective is empty.")
        seen.add(workflow_id)
        normalized_tasks.append({"workflow_id": workflow_id, "objective": objective})
    question = value.get("clarification_question")
    if decision == "execute" and not normalized_tasks:
        raise SimpleModeError("Planner v2 execute requires tasks.")
    if decision == "clarify":
        if normalized_tasks or not str(question or "").strip():
            raise SimpleModeError("Planner v2 clarify requires one question and no tasks.")
    elif question is not None:
        raise SimpleModeError("Only Planner v2 clarify may include a question.")
    return {
        "decision": decision,
        "normalized_goal": str(value["normalized_goal"]).strip(),
        "tasks": normalized_tasks,
        "clarification_question": str(question).strip() if question is not None else None,
    }


def load_workflow_adapters() -> Dict[str, Dict[str, Any]]:
    path = resources.files("oceangraph").joinpath(
        "data", "workflow", "workflow-adapters-1.0.json"
    )
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        raise SimpleModeError("Workflow Adapter registry is unavailable.") from exc
    if not isinstance(value, Mapping) or value.get("schema_version") != REGISTRY_VERSION:
        raise SimpleModeError("Unsupported Workflow Adapter registry version.")
    adapters = value.get("adapters")
    if not isinstance(adapters, list) or not adapters:
        raise SimpleModeError("Workflow Adapter registry must contain adapters.")
    result: Dict[str, Dict[str, Any]] = {}
    required = {
        "workflow_id",
        "display_name",
        "description",
        "implementation_status",
        "required_inputs",
        "optional_inputs",
        "capabilities",
        "approval",
        "api_policy",
        "maximum_model_calls",
        "output_artifacts",
    }
    for adapter in adapters:
        if not isinstance(adapter, Mapping) or set(adapter) != required:
            raise SimpleModeError("Workflow Adapter fields are invalid.")
        workflow_id = str(adapter["workflow_id"])
        if workflow_id in result or not re.fullmatch(r"ocean-[a-z0-9-]+", workflow_id):
            raise SimpleModeError(f"Invalid or duplicate workflow_id: {workflow_id}")
        if adapter["implementation_status"] not in WORKFLOW_STATUSES:
            raise SimpleModeError(f"Invalid implementation status: {workflow_id}")
        result[workflow_id] = deepcopy(dict(adapter))
    return result


def classify_input(path: Path) -> Dict[str, Any]:
    source = Path(path).expanduser().resolve()
    if not source.exists():
        raise SimpleModeError(f"Input does not exist: {source}")
    if source.is_dir():
        manifest = source / "resource.json"
        if manifest.is_file():
            return _binding("resource", source, _directory_fingerprint(source))
        raise SimpleModeError(f"Unsupported input directory: {source}")
    suffix = source.suffix.lower()
    digest = _sha256_file(source)
    if suffix == ".pdf" or suffix in {".xml", ".tei"}:
        return _binding("document", source, digest)
    if suffix in {".nc", ".cdf"}:
        return _binding("netcdf", source, digest)
    if suffix not in {".json", ".jsonl"}:
        raise SimpleModeError(f"Unsupported input type: {source}")
    if suffix == ".jsonl":
        return _binding("claim_candidates", source, digest)
    value = _read_json(source)
    kind = _json_kind(value)
    return _binding(kind, source, digest)


def classify_inputs(paths: Sequence[str | Path]) -> list[Dict[str, Any]]:
    bindings = [classify_input(Path(path)) for path in paths]
    seen: set[str] = set()
    for binding in bindings:
        path = str(binding["path"])
        if path in seen:
            raise SimpleModeError(f"Input path was provided more than once: {path}")
        seen.add(path)
    return bindings


def select_simple_workflow(
    request: str, bindings: Sequence[Mapping[str, Any]]
) -> Optional[str]:
    text = " ".join(str(request).lower().split())
    kinds = {str(item["kind"]) for item in bindings}
    if {"claim", "dataset_match", "analysis_plan", "analysis_result"} <= kinds:
        return "ocean-data-validation"
    if "claim" in kinds and "netcdf" in kinds:
        return "ocean-observation-validation"
    if "document" in kinds:
        return "ocean-document-claim-graph"
    if _contains_any(
        text,
        (
            "观测计划",
            "观测方案",
            "采样计划",
            "采样方案",
            "如何观测",
            "observation plan",
            "sampling plan",
            "design observations",
        ),
    ):
        return "ocean-observation-planner"
    if _contains_any(
        text,
        (
            "研究空白地图",
            "研究缺口地图",
            "覆盖空白",
            "覆盖缺口",
            "gap map",
            "research gap map",
            "coverage gap",
        ),
    ):
        return "ocean-research-gap-map"
    if _contains_any(
        text,
        (
            "假设查重",
            "研究想法查重",
            "已有先例",
            "已有类似研究",
            "先验工作",
            "已有工作重叠",
            "prior art",
            "novelty check",
            "hypothesis grounding",
        ),
    ):
        return "ocean-hypothesis-grounding"
    if _contains_any(
        text,
        (
            "生成假设",
            "提出假设",
            "假设生成",
            "可检验假设",
            "研究假设",
            "generate hypotheses",
            "testable hypotheses",
            "hypothesis generator",
        ),
    ):
        return "ocean-hypothesis-generator"
    if _contains_any(
        text,
        ("这篇论文", "这份文档", "读取论文", "解析论文", "document claim", "this paper"),
    ):
        return "ocean-document-claim-graph"
    if _contains_any(text, ("数据集", "dataset", "数据匹配", "match data")):
        return "ocean-dataset-discovery"
    if _contains_any(
        text,
        ("验证分析结果", "已有分析", "validate analysis result", "data validation result"),
    ):
        return "ocean-data-validation"
    if _contains_any(
        text,
        ("导出资源", "导出研究资源", "resource export", "export resource", "研究资源"),
    ):
        return "ocean-resource-export"
    if _contains_any(
        text,
        (
            "观测验证",
            "数据验证",
            "用观测",
            "用这些数据",
            "validate with observations",
            "observation validation",
        ),
    ):
        return "ocean-observation-validation"
    return None


def run_simple_mode(
    *,
    store: WorkspaceStore,
    request: str,
    input_paths: Sequence[str | Path] = (),
    workspace_id: Optional[str] = None,
    approve: Optional[str] = None,
    workflow_mode: str = "auto",
    max_requests: Optional[int] = None,
    plan_only: bool = False,
    evidence_source: Optional[Any] = None,
    llm_client: Optional[Any] = None,
    conversation_context: Optional[Mapping[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    adapters = load_workflow_adapters()
    if approve:
        if input_paths:
            raise SimpleModeError("Do not provide new --input values while approving a checkpoint.")
        if not workspace_id:
            raise SimpleModeError("--approve requires --workspace-id.")
        return _resume_approved_task(
            store=store,
            workspace_id=workspace_id,
            checkpoint_id=str(approve),
            request=request,
        )
    bindings = classify_inputs(input_paths)
    if input_paths and workspace_id and not plan_only:
        resumed = _resume_awaiting_input_task(
            store=store,
            workspace_id=workspace_id,
            request=request,
            new_bindings=bindings,
        )
        if resumed is not None:
            return resumed
    workflow_id = select_simple_workflow(request, bindings)
    if workflow_id is None:
        if input_paths:
            return _unresolved_input_result(
                request=request,
                bindings=bindings,
                workflow_mode=workflow_mode,
                max_requests=max_requests,
            )
        return None
    adapter = adapters[workflow_id]
    if adapter["implementation_status"] != "available":
        return _blocked_result(request, adapter, bindings)
    if "workspace" in adapter["required_inputs"] and not workspace_id:
        return _missing_workspace_result(request, workflow_id, bindings)
    if workspace_id:
        bindings, conflicts = _bind_workspace_artifacts(
            store=store,
            workspace_id=workspace_id,
            explicit_bindings=bindings,
            adapter=adapter,
        )
        if conflicts:
            return _binding_conflict_result(
                request=request,
                workflow_id=workflow_id,
                workspace_id=workspace_id,
                bindings=bindings,
                conflicts=conflicts,
            )
    if plan_only:
        return _plan_only_result(
            request=request,
            adapter=adapter,
            bindings=bindings,
            workflow_mode=workflow_mode,
            max_requests=max_requests,
        )
    selected_workspace = _ensure_workspace(store, workspace_id, request)
    run_dir = _new_task_dir(store, selected_workspace)
    package = _initial_package(
        request=request,
        workspace_id=selected_workspace,
        run_dir=run_dir,
        adapter=adapter,
        bindings=bindings,
        workflow_mode=workflow_mode,
        max_requests=max_requests,
    )
    if workflow_id == "ocean-observation-validation":
        _start_observation_validation(store, package, run_dir)
    elif workflow_id == "ocean-data-validation":
        _run_existing_data_validation(store, package, run_dir)
    elif workflow_id == "ocean-dataset-discovery":
        _run_dataset_discovery(store, package, run_dir)
    elif workflow_id == "ocean-document-claim-graph":
        _run_document_ingest(store, package, run_dir)
    elif workflow_id == "ocean-resource-export":
        _run_resource_export(store, package, run_dir)
    elif workflow_id == "ocean-hypothesis-grounding":
        _run_hypothesis_grounding_simple(
            store,
            package,
            evidence_source=evidence_source,
            llm_client=llm_client,
            conversation_context=conversation_context,
        )
    elif workflow_id == "ocean-hypothesis-generator":
        _run_hypothesis_generator_simple(
            store,
            package,
            evidence_source=evidence_source,
            llm_client=llm_client,
        )
    elif workflow_id == "ocean-research-gap-map":
        _run_gap_map_simple(store, package)
    elif workflow_id == "ocean-observation-planner":
        _run_observation_planner_simple(store, package)
    else:
        raise SimpleModeError(f"Simple mode executor is missing: {workflow_id}")
    _persist_package(store, package, run_dir)
    return package


def render_simple_result(package: Mapping[str, Any]) -> str:
    result = package["result"]
    lines = [
        "# OceanGraph simple research task",
        "",
        f"- Workflow: `{result['workflow_id']}`",
        f"- Status: `{result['status']}`",
        f"- Workspace: `{result.get('workspace_id') or 'not_created'}`",
        f"- API requests: {result['budget']['api_requests_used']}",
        f"- Model calls: {result['budget']['model_calls_used']}",
        "",
        "## Artifacts",
        "",
    ]
    artifacts = result.get("artifacts") or []
    acceptance = result.get("summary", {}).get("task_acceptance", {})
    if acceptance:
        lines[7:7] = [f"- Task acceptance: `{acceptance['status']}`", f"- Acceptance report: {acceptance['report']}"]
    lines.extend(f"- `{value}`" for value in artifacts)
    if not artifacts:
        lines.append("- None")
    pending = result.get("pending_requirements") or []
    if pending:
        lines.extend(["", "## Waiting for", ""])
        for value in pending:
            lines.append(f"- `{value['kind']}`: {value['message']}")
    if result.get("resume"):
        lines.extend(["", "## Resume", "", f"`{result['resume']}`"])
    lines.extend(
        [
            "",
            "## Boundary",
            "",
            "OceanGraph API is used only by retrieval workflows. This task used only the budgets shown above.",
            "",
        ]
    )
    return "\n".join(lines)


def _start_observation_validation(
    store: WorkspaceStore, package: Dict[str, Any], run_dir: Path
) -> None:
    bindings = package["plan"]["input_bindings"]
    claim_binding = _unique_binding(bindings, "claim")
    netcdf_binding = _unique_binding(bindings, "netcdf")
    missing = []
    if claim_binding is None:
        missing.append("claim")
    if netcdf_binding is None:
        missing.append("netcdf")
    if missing:
        _set_awaiting_input(package, missing)
        return
    claim_path = Path(claim_binding["path"])
    netcdf_path = Path(netcdf_binding["path"])
    claim = load_claim(claim_path)
    dataset_match = match_claim_to_datasets(claim)
    match_path = _write_json_new(run_dir / "dataset-match.json", dataset_match)
    normalized, variable, input_filename = _normalize_netcdf(netcdf_path, dataset_match)
    input_path = _write_json_new(run_dir / input_filename, normalized)
    draft = create_analysis_plan(
        input_path,
        dataset_match_path=match_path,
        variable=variable,
        operations=["summary", "temporal_mean", "linear_trend"],
        group_by="day",
        min_records=1,
        min_time_points=2,
        min_coverage_fraction=0.0,
    )
    draft_path = write_analysis_plan(run_dir / "analysis-plan-draft.json", draft)
    checkpoint = {
        "checkpoint_id": draft["plan_id"],
        "kind": "analysis_plan",
        "status": "awaiting_approval",
        "configuration_fingerprint": draft["configuration_fingerprint"],
        "input_sha256": {
            "claim": claim_binding["sha256"],
            "netcdf": netcdf_binding["sha256"],
            "dataset_match": _sha256_file(match_path),
            "normalized_input": _sha256_file(input_path),
            "draft_plan": _sha256_file(draft_path),
        },
    }
    package["state"]["status"] = "awaiting_approval"
    package["state"]["resume_token"] = draft["plan_id"]
    package["state"]["approval_checkpoints"] = [checkpoint]
    package["state"]["pending_requirements"] = [
        {
            "kind": "approval",
            "role": "analysis_plan",
            "message": f"Review and approve AnalysisPlan {draft['plan_id']}.",
        }
    ]
    package["result"].update(
        {
            "status": "awaiting_approval",
            "artifacts": [
                str(match_path),
                str(input_path),
                str(draft_path),
            ],
            "pending_requirements": deepcopy(package["state"]["pending_requirements"]),
            "resume": (
                f'oceangraph ask "continue approved analysis" '
                f"--workspace-id {package['state']['workspace_id']} "
                f"--approve {draft['plan_id']}"
            ),
        }
    )


def _resume_approved_task(
    *, store: WorkspaceStore, workspace_id: str, checkpoint_id: str, request: str
) -> Dict[str, Any]:
    workspace = store.load(workspace_id)
    relative = str((workspace.get("artifacts") or {}).get("latest_simple_task") or "")
    if not relative:
        raise SimpleModeError("Workspace has no resumable simple-mode task.")
    run_dir = store.workspace_dir(workspace_id) / relative
    plan = _read_json(run_dir / PLAN_FILE)
    state = _read_json(run_dir / STATE_FILE)
    result = _read_json(run_dir / RESULT_FILE)
    package = {"plan": plan, "state": state, "result": result}
    if state.get("status") != "awaiting_approval":
        raise SimpleModeError(f"Task is not awaiting approval: {state.get('status')}")
    checkpoints = state.get("approval_checkpoints") or []
    checkpoint = next(
        (item for item in checkpoints if item.get("checkpoint_id") == checkpoint_id),
        None,
    )
    if checkpoint is None:
        raise SimpleModeError("Approval checkpoint does not match the pending task.")
    for binding in plan["input_bindings"]:
        path = Path(binding["path"])
        current = _directory_fingerprint(path) if path.is_dir() else _sha256_file(path)
        if current != binding["sha256"]:
            raise SimpleModeError(f"Input changed after planning: {path}")
    if plan.get("workflow_id") == "ocean-document-claim-graph":
        return _approve_document_claim_graph(
            store=store,
            package=package,
            run_dir=run_dir,
            checkpoint=checkpoint,
        )
    if plan.get("workflow_id") != "ocean-observation-validation":
        raise SimpleModeError("Pending checkpoint belongs to an unsupported workflow.")
    draft_path = run_dir / "analysis-plan-draft.json"
    dataset_match_path = run_dir / "dataset-match.json"
    normalized_candidates = [
        run_dir / "grid-subset.json",
        run_dir / "argo-observations.json",
    ]
    normalized_path = next((path for path in normalized_candidates if path.is_file()), None)
    if normalized_path is None:
        raise SimpleModeError("Normalized observation input is missing.")
    expected = checkpoint["input_sha256"]
    checks = {
        "dataset_match": dataset_match_path,
        "normalized_input": normalized_path,
        "draft_plan": draft_path,
    }
    for name, path in checks.items():
        if _sha256_file(path) != expected[name]:
            raise SimpleModeError(f"Checkpoint artifact changed after planning: {name}")
    draft = _read_json(draft_path)
    if draft.get("configuration_fingerprint") != checkpoint["configuration_fingerprint"]:
        raise SimpleModeError("AnalysisPlan fingerprint does not match the checkpoint.")
    approved_path = write_analysis_plan(
        run_dir / "analysis-plan-approved.json", approve_analysis_plan(draft)
    )
    analysis_result, analysis_dir = execute_analysis_plan(
        approved_path, run_dir / "analysis-run"
    )
    if analysis_result["status"] != "success":
        raise SimpleModeError("Approved local analysis failed its quality gates.")
    claim_path = Path(_unique_binding(plan["input_bindings"], "claim")["path"])
    validation, relation, validation_dir = run_data_validation(
        claim_path=claim_path,
        dataset_match_path=dataset_match_path,
        analysis_plan_path=approved_path,
        analysis_result_path=analysis_dir / "result.json",
        output_dir=run_dir / "validation",
    )
    record_validation_in_workspace(
        workspace_store=store,
        workspace_id=workspace_id,
        claim=load_claim(claim_path),
        validation=validation,
        relation=relation,
        run_dir=validation_dir,
    )
    checkpoint["status"] = "approved_and_executed"
    checkpoint["approved_at"] = utc_now_iso()
    state["status"] = "completed"
    state["resume_token"] = None
    state["pending_requirements"] = []
    state["task_attempts"] = int(state.get("task_attempts") or 1) + 1
    state["updated_at"] = utc_now_iso()
    result.update(
        {
            "status": "completed",
            "artifacts": result.get("artifacts", [])
            + [
                str(approved_path),
                str(analysis_dir / "result.json"),
                str(validation_dir / "validation.json"),
                str(validation_dir / "analysis-claim-relation.json"),
                str(validation_dir / "report-data-validation.md"),
            ],
            "pending_requirements": [],
            "resume": None,
            "summary": {
                "analysis_status": analysis_result["status"],
                "validation_status": validation["status"],
                "alignment": validation["alignment"],
                "relation_type": relation["relation_type"],
            },
        }
    )
    _persist_package(store, package, run_dir)
    return package


def _resume_awaiting_input_task(
    *,
    store: WorkspaceStore,
    workspace_id: str,
    request: str,
    new_bindings: Sequence[Mapping[str, Any]],
) -> Optional[Dict[str, Any]]:
    loaded = _load_latest_simple_package(store, workspace_id)
    if loaded is None:
        return None
    package, run_dir = loaded
    state = package["state"]
    plan = package["plan"]
    if state.get("status") != "awaiting_input":
        return None
    if plan.get("workflow_id") != "ocean-document-claim-graph":
        return None
    if len(new_bindings) != 1 or new_bindings[0].get("kind") != "claim_candidates":
        raise SimpleModeError(
            "The pending document workflow requires exactly one Claim candidates input."
        )
    for binding in plan["input_bindings"]:
        path = Path(binding["path"])
        current = _directory_fingerprint(path) if path.is_dir() else _sha256_file(path)
        if current != binding["sha256"]:
            raise SimpleModeError(f"Input changed after planning: {path}")
    binding = deepcopy(dict(new_bindings[0]))
    if _unique_binding(plan["input_bindings"], "claim_candidates") is not None:
        raise SimpleModeError("Claim candidates are already bound to this task.")
    plan["input_bindings"].append(binding)
    state["input_bindings"].append(deepcopy(binding))
    package["result"]["input_bindings"].append(deepcopy(binding))
    fingerprint = _fingerprint(
        {
            "workflow_id": plan["workflow_id"],
            "inputs": [
                {"kind": item["kind"], "sha256": item["sha256"]}
                for item in plan["input_bindings"]
            ],
        }
    )
    checkpoint_id = f"CR-{fingerprint[:20]}"
    checkpoint = {
        "checkpoint_id": checkpoint_id,
        "kind": "claim_revision",
        "status": "awaiting_approval",
        "configuration_fingerprint": fingerprint,
        "input_sha256": {
            str(item["kind"]): str(item["sha256"])
            for item in plan["input_bindings"]
        },
    }
    pending = [
        {
            "kind": "approval",
            "role": "claim_revision",
            "message": "Review and approve importing the supplied Claim candidates and rebuilding the Workspace graph.",
        }
    ]
    state.update(
        {
            "status": "awaiting_approval",
            "pending_requirements": pending,
            "approval_checkpoints": [checkpoint],
            "resume_token": checkpoint_id,
            "task_attempts": int(state.get("task_attempts") or 1) + 1,
        }
    )
    package["result"].update(
        {
            "status": "awaiting_approval",
            "pending_requirements": deepcopy(pending),
            "resume": (
                f'oceangraph ask "approve Claim import" --workspace-id {workspace_id} '
                f"--approve {checkpoint_id}"
            ),
            "summary": {
                **dict(package["result"].get("summary") or {}),
                "claim_candidates": "bound_awaiting_approval",
                "followup_request": str(request).strip(),
            },
        }
    )
    _persist_package(store, package, run_dir)
    return package


def _approve_document_claim_graph(
    *,
    store: WorkspaceStore,
    package: Dict[str, Any],
    run_dir: Path,
    checkpoint: Dict[str, Any],
) -> Dict[str, Any]:
    plan = package["plan"]
    state = package["state"]
    candidate_binding = _unique_binding(plan["input_bindings"], "claim_candidates")
    if candidate_binding is None:
        raise SimpleModeError("Claim candidates are missing from the approval checkpoint.")
    expected_fingerprint = _fingerprint(
        {
            "workflow_id": plan["workflow_id"],
            "inputs": [
                {"kind": item["kind"], "sha256": item["sha256"]}
                for item in plan["input_bindings"]
            ],
        }
    )
    if checkpoint.get("configuration_fingerprint") != expected_fingerprint:
        raise SimpleModeError("Claim import fingerprint does not match the checkpoint.")
    payload = _read_json(Path(candidate_binding["path"]))
    import_result = ClaimLedger(store).import_candidates(
        state["workspace_id"], payload, origin="structured_import"
    )
    graph_result = GraphLedger(store).build(state["workspace_id"])
    import_path = _write_json_new(run_dir / "claim-import-result.json", import_result)
    graph_path = _write_json_new(run_dir / "graph-build-result.json", graph_result)
    checkpoint["status"] = "approved_and_executed"
    checkpoint["approved_at"] = utc_now_iso()
    successful = import_result["status"] in {"success", "partial"}
    final_status = "completed" if successful else "partial"
    state.update(
        {
            "status": final_status,
            "pending_requirements": [],
            "resume_token": None,
            "task_attempts": int(state.get("task_attempts") or 1) + 1,
        }
    )
    workspace_dir = store.workspace_dir(state["workspace_id"])
    package["result"].update(
        {
            "status": final_status,
            "artifacts": list(package["result"].get("artifacts") or [])
            + [
                str(import_path),
                str(graph_path),
                str(workspace_dir / "claims.jsonl"),
                str(workspace_dir / "graph-nodes.jsonl"),
                str(workspace_dir / "graph-edges.jsonl"),
            ],
            "pending_requirements": [],
            "resume": None,
            "summary": {
                "claim_import_status": import_result["status"],
                "accepted_claims": import_result["accepted_count"],
                "duplicate_claims": import_result["duplicate_count"],
                "rejected_claims": import_result["rejected_count"],
                "graph_status": graph_result["integrity"]["status"],
                "graph_nodes": graph_result["node_count"],
                "graph_edges": graph_result["edge_count"],
            },
            "next_workflows": ["ocean-resource-export"],
        }
    )
    _persist_package(store, package, run_dir)
    return package


def _load_latest_simple_package(
    store: WorkspaceStore, workspace_id: str
) -> Optional[tuple[Dict[str, Any], Path]]:
    workspace = store.load(workspace_id)
    relative = str((workspace.get("artifacts") or {}).get("latest_simple_task") or "")
    if not relative:
        return None
    run_dir = store.workspace_dir(workspace_id) / relative
    package = {
        "plan": _read_json(run_dir / PLAN_FILE),
        "state": _read_json(run_dir / STATE_FILE),
        "result": _read_json(run_dir / RESULT_FILE),
    }
    return package, run_dir


def _run_existing_data_validation(
    store: WorkspaceStore, package: Dict[str, Any], run_dir: Path
) -> None:
    bindings = package["plan"]["input_bindings"]
    required = ("claim", "dataset_match", "analysis_plan", "analysis_result")
    missing = [kind for kind in required if _unique_binding(bindings, kind) is None]
    if missing:
        _set_awaiting_input(package, missing)
        return
    values = {kind: Path(_unique_binding(bindings, kind)["path"]) for kind in required}
    validation, relation, output = run_data_validation(
        claim_path=values["claim"],
        dataset_match_path=values["dataset_match"],
        analysis_plan_path=values["analysis_plan"],
        analysis_result_path=values["analysis_result"],
        output_dir=run_dir / "validation",
    )
    record_validation_in_workspace(
        workspace_store=store,
        workspace_id=package["state"]["workspace_id"],
        claim=load_claim(values["claim"]),
        validation=validation,
        relation=relation,
        run_dir=output,
    )
    _set_completed(
        package,
        [
            output / "validation.json",
            output / "analysis-claim-relation.json",
            output / "report-data-validation.md",
        ],
        summary={
            "validation_status": validation["status"],
            "alignment": validation["alignment"],
            "relation_type": relation["relation_type"],
        },
    )


def _run_dataset_discovery(
    store: WorkspaceStore, package: Dict[str, Any], run_dir: Path
) -> None:
    claim_binding = _unique_binding(package["plan"]["input_bindings"], "claim")
    if claim_binding is None:
        _set_awaiting_input(package, ["claim"])
        return
    value = match_claim_to_datasets(load_claim(Path(claim_binding["path"])))
    path = _write_json_new(run_dir / "dataset-match.json", value)
    _set_completed(
        package,
        [path],
        summary={"match_status": value["overall_status"], "match_id": value["match_id"]},
    )


def _run_document_ingest(
    store: WorkspaceStore, package: Dict[str, Any], run_dir: Path
) -> None:
    binding = _unique_binding(package["plan"]["input_bindings"], "document")
    if binding is None:
        _set_awaiting_input(package, ["document"])
        return
    document = DocumentIngestor(store).ingest(
        package["state"]["workspace_id"], Path(binding["path"])
    )
    artifact = (
        store.workspace_dir(package["state"]["workspace_id"])
        / "documents"
        / str(document["document_id"])
        / str(document["artifacts"]["document"])
    )
    if document["status"] != "success":
        package["state"]["status"] = "partial"
        package["result"].update(
            {
                "status": "partial",
                "artifacts": [str(artifact)],
                "summary": {"document_status": document["status"]},
            }
        )
        return
    claim_candidates = _unique_binding(
        package["plan"]["input_bindings"], "claim_candidates"
    )
    if claim_candidates is None:
        package["state"]["status"] = "awaiting_input"
        package["state"]["pending_requirements"] = [
            {
                "kind": "input",
                "role": "claim_candidates",
                "message": "Document ingestion completed. Provide validated Claim candidates before changing the Claim Ledger or graph.",
            }
        ]
        package["result"].update(
            {
                "status": "awaiting_input",
                "artifacts": [str(artifact)],
                "pending_requirements": deepcopy(package["state"]["pending_requirements"]),
                "resume": (
                    f'oceangraph ask "continue document Claim graph" '
                    f"--workspace-id {package['state']['workspace_id']} "
                    "--input <claim-candidates.json>"
                ),
                "summary": {
                    "document_status": document["status"],
                    "document_id": document["document_id"],
                },
            }
        )
        return
    _set_completed(
        package,
        [artifact],
        summary={
            "document_status": document["status"],
            "document_id": document["document_id"],
            "claim_candidates": "provided_for_followup_import",
        },
    )


def _run_resource_export(
    store: WorkspaceStore, package: Dict[str, Any], run_dir: Path
) -> None:
    output = run_dir / "resource"
    export_workspace_resource(
        store, package["state"]["workspace_id"], output
    )
    _set_completed(
        package,
        [output / "resource.json", output / "research-resource.json", output / "research-brief.md"],
        summary={"resource": str(output)},
    )


def _run_hypothesis_grounding_simple(
    store: WorkspaceStore,
    package: Dict[str, Any],
    *,
    evidence_source: Any,
    llm_client: Any,
    conversation_context=None,
) -> None:
    if evidence_source is None:
        package["state"]["status"] = "blocked"
        pending = [
            {
                "kind": "capability",
                "role": "paper_search",
                "message": "A configured EvidenceSource is required for hypothesis grounding.",
            }
        ]
        package["state"]["pending_requirements"] = pending
        package["result"].update(
            {
                "status": "blocked",
                "pending_requirements": deepcopy(pending),
            }
        )
        return
    mode = package["plan"]["workflow_mode"]
    mode = "standard" if mode == "auto" else mode
    grounding, output = run_hypothesis_grounding(
        store=store,
        source=evidence_source,
        workspace_id=package["state"]["workspace_id"],
        idea_text=package["plan"]["request"],
        mode=mode,
        max_requests=package["plan"]["budget"]["api_request_ceiling"],
        top_k=5,
        llm_client=llm_client,
        reused_documents=(conversation_context or {}).get("documents", []),
        selected_document_ids=(conversation_context or {}).get("selected_document_ids", []),
    )
    matrix = grounding["matrix"]
    package["state"]["api_requests_used"] = matrix["counts"]["api_requests"]
    package["state"]["model_calls_used"] = len(grounding["model_audits"])
    status = {
        "success": "completed",
        "partial_completion": "partial",
        "internal_error": "failed",
    }[matrix["status"]]
    package["state"]["status"] = status
    package["state"]["pending_requirements"] = []
    package["result"].update(
        {
            "status": status,
            "artifacts": [
                str(output / "idea-structure.json"),
                str(output / "prior-art-matrix.json"),
                str(output / "report-hypothesis-grounding.md"),
                str(output / "retrieval-progress.json"),
            ],
            "pending_requirements": [],
            "summary": {
                "grounding_status": matrix["status"],
                "threat_level": matrix["threat_level"],
                "conclusion": matrix["conclusion"],
                "documents": matrix["counts"]["documents"],
            },
            "next_workflows": [
                "ocean-literature-review",
                "ocean-hypothesis-generator",
            ],
        }
    )


def _run_hypothesis_generator_simple(
    store: WorkspaceStore,
    package: Dict[str, Any],
    *,
    evidence_source: Any,
    llm_client: Any,
) -> None:
    if evidence_source is None:
        package["state"]["status"] = "blocked"
        pending = [
            {
                "kind": "capability",
                "role": "paper_search",
                "message": "A configured EvidenceSource is required for hypothesis generation.",
            }
        ]
        package["state"]["pending_requirements"] = pending
        package["result"].update(
            {"status": "blocked", "pending_requirements": deepcopy(pending)}
        )
        return
    mode = package["plan"]["workflow_mode"]
    mode = "standard" if mode == "auto" else mode
    generated, output = run_hypothesis_generation(
        store=store,
        source=evidence_source,
        workspace_id=package["state"]["workspace_id"],
        goal=package["plan"]["request"],
        mode=mode,
        hypothesis_count=3,
        max_requests=package["plan"]["budget"]["api_request_ceiling"],
        top_k=5,
        llm_client=llm_client,
    )
    cards = generated["cards"]
    package["state"]["api_requests_used"] = cards["counts"]["api_requests"]
    package["state"]["model_calls_used"] = cards["counts"]["model_calls"]
    status = {
        "success": "completed",
        "partial_completion": "partial",
        "insufficient_evidence": "partial",
        "internal_error": "failed",
    }[cards["status"]]
    package["state"]["status"] = status
    package["state"]["pending_requirements"] = []
    package["result"].update(
        {
            "status": status,
            "artifacts": [
                str(output / "hypothesis-candidate-seeds.json"),
                str(output / "hypothesis-cards.json"),
                str(output / "hypothesis-grounding-summary.json"),
                str(output / "report-hypotheses.md"),
            ],
            "pending_requirements": [],
            "summary": {
                "generation_status": cards["status"],
                "seeds": cards["counts"]["seeds"],
                "cards": cards["counts"]["cards"],
                "recommended": cards["counts"]["recommended"],
            },
            "next_workflows": [
                "ocean-hypothesis-grounding",
                "ocean-observation-planner",
            ],
        }
    )


def _run_gap_map_simple(store: WorkspaceStore, package: Dict[str, Any]) -> None:
    package["plan"]["budget"]["api_request_ceiling"] = 0
    binding = _unique_binding(package["plan"]["input_bindings"], "dimension_config")
    config = None
    if binding is not None:
        config = validate_dimension_config(_read_json(Path(str(binding["path"]))))
    artifact, _, output = run_gap_map(
        store=store,
        workspace_id=package["state"]["workspace_id"],
        dimension_config=config,
    )
    package["state"]["status"] = "completed"
    package["state"]["api_requests_used"] = 0
    package["state"]["model_calls_used"] = 0
    package["state"]["pending_requirements"] = []
    package["result"].update(
        {
            "status": "completed",
            "artifacts": [
                str(output / "gap-map.json"),
                str(output / "gap-map-view.json"),
                str(output / "report-gap-map.md"),
            ],
            "pending_requirements": [],
            "summary": {
                "gap_map_status": artifact["status"],
                "cells": artifact["counts"]["cells"],
                "candidate_gaps": artifact["counts"]["candidate_gaps"],
                "by_status": deepcopy(artifact["counts"]["by_status"]),
            },
            "next_workflows": ["ocean-hypothesis-generator"],
        }
    )


def _run_observation_planner_simple(
    store: WorkspaceStore, package: Dict[str, Any]
) -> None:
    package["plan"]["budget"]["api_request_ceiling"] = 0
    plan, _, output = run_observation_planner(
        store=store,
        workspace_id=package["state"]["workspace_id"],
    )
    package["state"]["status"] = "completed"
    package["state"]["api_requests_used"] = 0
    package["state"]["model_calls_used"] = 0
    package["state"]["pending_requirements"] = []
    package["result"].update(
        {
            "status": "completed",
            "artifacts": [
                str(output / "observation-plan.json"),
                str(output / "variable-mapping.json"),
                str(output / "report-observation-plan.md"),
            ],
            "pending_requirements": [],
            "summary": {
                "plan_status": plan["status"],
                "variables": len(plan["variables"]),
                "existing_data": len(plan["existing_data"]),
                "new_observations": len(plan["new_observations"]),
            },
            "next_workflows": [
                "ocean-dataset-discovery",
                "ocean-observation-validation",
            ],
        }
    )


def _normalize_netcdf(
    path: Path, dataset_match: Mapping[str, Any]
) -> tuple[Dict[str, Any], str, str]:
    try:
        inspection = inspect_grid_file(path)
    except (GridAdapterError, KeyError, TypeError, ValueError):
        inspection = None
    if inspection is not None:
        available = [str(item["canonical_name"]) for item in inspection["variables"]]
        variable = _preferred_variable(available, dataset_match)
        return (
            query_grid_file(path, variables=[variable]),
            variable,
            "grid-subset.json",
        )
    try:
        inspect_argo_file(path)
    except (ArgoAdapterError, KeyError, TypeError, ValueError) as exc:
        raise SimpleModeError(
            "NetCDF input is neither a supported OceanGraph grid nor Argo file."
        ) from exc
    available = ["sea_water_temperature", "sea_water_salinity"]
    variable = _preferred_variable(available, dataset_match)
    return (
        query_argo_file(path, variables=[variable]),
        variable,
        "argo-observations.json",
    )


def _preferred_variable(
    available: Sequence[str], dataset_match: Mapping[str, Any]
) -> str:
    matched: list[str] = []
    for candidate in list(dataset_match.get("recommended") or []) + list(
        dataset_match.get("partial_matches") or []
    ):
        for requirement in candidate.get("requirement_matches") or []:
            if requirement.get("match_kind") == "none":
                continue
            for value in requirement.get("matched_variables") or []:
                if value not in matched:
                    matched.append(str(value))
    priorities = (
        "sea_surface_temperature_anomaly",
        "coral_bleaching_hotspot",
        "degree_heating_week",
        "sea_surface_temperature",
        "sea_water_temperature",
        "sea_water_salinity",
    )
    for value in priorities:
        if value in available and value in matched:
            return value
    for value in priorities:
        if value in available:
            return value
    if not available:
        raise SimpleModeError("NetCDF input exposes no supported scientific variable.")
    return str(available[0])


def _initial_package(
    *,
    request: str,
    workspace_id: str,
    run_dir: Path,
    adapter: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    workflow_mode: str,
    max_requests: Optional[int],
) -> Dict[str, Any]:
    now = utc_now_iso()
    orchestration_id = run_dir.name
    plan = {
        "schema_version": SIMPLE_MODE_VERSION,
        "orchestration_id": orchestration_id,
        "request": str(request).strip(),
        "normalized_goal": str(request).strip(),
        "workflow_id": adapter["workflow_id"],
        "workflow_mode": workflow_mode,
        "input_bindings": deepcopy(list(bindings)),
        "budget": {
            "api_request_ceiling": max_requests,
            "planner_model_call_ceiling": 0,
            "workflow_model_call_ceiling": adapter["maximum_model_calls"],
        },
        "created_at": now,
    }
    state = {
        "schema_version": SIMPLE_MODE_VERSION,
        "orchestration_id": orchestration_id,
        "workspace_id": workspace_id,
        "status": "running",
        "input_bindings": deepcopy(list(bindings)),
        "pending_requirements": [],
        "approval_checkpoints": [],
        "resume_token": None,
        "task_attempts": 1,
        "api_requests_used": 0,
        "model_calls_used": 0,
        "created_at": now,
        "updated_at": now,
    }
    result = {
        "schema_version": SIMPLE_MODE_VERSION,
        "orchestration_id": orchestration_id,
        "workspace_id": workspace_id,
        "workflow_id": adapter["workflow_id"],
        "status": "running",
        "input_bindings": deepcopy(list(bindings)),
        "artifacts": [],
        "pending_requirements": [],
        "budget": {"api_requests_used": 0, "model_calls_used": 0},
        "resume": None,
        "summary": {},
        "next_workflows": [],
    }
    return {"plan": plan, "state": state, "result": result}


def _persist_package(
    store: WorkspaceStore, package: Mapping[str, Any], run_dir: Path
) -> None:
    package["state"]["updated_at"] = utc_now_iso()
    package["result"]["budget"] = {
        "api_requests_used": package["state"]["api_requests_used"],
        "model_calls_used": package["state"]["model_calls_used"],
    }
    from .task_acceptance import save_acceptance
    save_acceptance(package["plan"]["request"], package["result"], run_dir,
                    workspace_dir=store.workspace_dir(package["state"]["workspace_id"]))
    _write_json(run_dir / PLAN_FILE, package["plan"])
    _write_json(run_dir / STATE_FILE, package["state"])
    _write_json(run_dir / RESULT_FILE, package["result"])
    (run_dir / REPORT_FILE).write_text(render_simple_result(package), encoding="utf-8")
    workspace_id = package["state"]["workspace_id"]
    relative = str(run_dir.relative_to(store.workspace_dir(workspace_id)))
    store.register_artifacts(
        workspace_id,
        {
            "latest_simple_task": relative,
            "simple_task_result": f"{relative}/{RESULT_FILE}",
            "simple_task_report": f"{relative}/{REPORT_FILE}",
        },
    )
    discovered: Dict[str, str] = {}
    for binding in package["plan"].get("input_bindings") or []:
        discovered[f"simple_input_{binding['kind']}"] = str(binding["path"])
    for raw_path in package["result"].get("artifacts") or []:
        path = Path(str(raw_path))
        if not path.exists():
            continue
        try:
            kind = classify_input(path)["kind"]
        except SimpleModeError:
            continue
        if kind != "unknown_json":
            discovered[f"latest_{kind}"] = str(path)
    if discovered:
        store.register_artifacts(workspace_id, discovered)


def _ensure_workspace(
    store: WorkspaceStore, workspace_id: Optional[str], request: str
) -> str:
    if workspace_id:
        store.load(workspace_id)
        return workspace_id
    return store.create(goal=str(request).strip()).name


def _new_task_dir(store: WorkspaceStore, workspace_id: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    task_id = f"SM-{stamp}-{uuid4().hex[:8]}"
    root = store.workspace_dir(workspace_id) / SIMPLE_TASKS_DIR / task_id
    root.mkdir(parents=True, exist_ok=False)
    return root


def _set_awaiting_input(package: Dict[str, Any], roles: Sequence[str]) -> None:
    pending = [
        {"kind": "input", "role": role, "message": f"Provide one {role} input."}
        for role in roles
    ]
    package["state"]["status"] = "awaiting_input"
    package["state"]["resume_token"] = None
    package["state"]["pending_requirements"] = pending
    package["result"].update(
        {
            "status": "awaiting_input",
            "pending_requirements": deepcopy(pending),
        }
    )


def _set_completed(
    package: Dict[str, Any], artifacts: Sequence[Path], *, summary: Mapping[str, Any]
) -> None:
    package["state"]["status"] = "completed"
    package["state"]["resume_token"] = None
    package["state"]["pending_requirements"] = []
    package["result"].update(
        {
            "status": "completed",
            "artifacts": [str(path) for path in artifacts],
            "pending_requirements": [],
            "resume": None,
            "summary": deepcopy(dict(summary)),
        }
    )


def _plan_only_result(
    *,
    request: str,
    adapter: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    workflow_mode: str,
    max_requests: Optional[int],
) -> Dict[str, Any]:
    return {
        "plan": {
            "schema_version": SIMPLE_MODE_VERSION,
            "orchestration_id": None,
            "request": str(request).strip(),
            "normalized_goal": str(request).strip(),
            "workflow_id": adapter["workflow_id"],
            "workflow_mode": workflow_mode,
            "input_bindings": deepcopy(list(bindings)),
            "budget": {
                "api_request_ceiling": max_requests,
                "planner_model_call_ceiling": 0,
                "workflow_model_call_ceiling": adapter["maximum_model_calls"],
            },
            "created_at": utc_now_iso(),
        },
        "state": None,
        "result": {
            "schema_version": SIMPLE_MODE_VERSION,
            "orchestration_id": None,
            "workspace_id": None,
            "workflow_id": adapter["workflow_id"],
            "status": "ready",
            "input_bindings": deepcopy(list(bindings)),
            "artifacts": [],
            "pending_requirements": [],
            "budget": {"api_requests_used": 0, "model_calls_used": 0},
            "resume": None,
            "summary": {"plan_only": True},
            "next_workflows": [],
        },
    }


def _unresolved_input_result(
    *,
    request: str,
    bindings: Sequence[Mapping[str, Any]],
    workflow_mode: str,
    max_requests: Optional[int],
) -> Dict[str, Any]:
    return {
        "plan": {
            "schema_version": SIMPLE_MODE_VERSION,
            "request": request,
            "workflow_mode": workflow_mode,
            "input_bindings": deepcopy(list(bindings)),
            "budget": {"api_request_ceiling": max_requests},
        },
        "state": None,
        "result": {
            "schema_version": SIMPLE_MODE_VERSION,
            "orchestration_id": None,
            "workspace_id": None,
            "workflow_id": "unresolved",
            "status": "awaiting_input",
            "input_bindings": deepcopy(list(bindings)),
            "artifacts": [],
            "pending_requirements": [
                {
                    "kind": "clarification",
                    "role": "workflow",
                    "message": "State whether the supplied input should be ingested, matched to datasets, analyzed, validated, or exported.",
                }
            ],
            "budget": {"api_requests_used": 0, "model_calls_used": 0},
            "resume": None,
            "summary": {},
            "next_workflows": [],
        },
    }


def _blocked_result(
    request: str, adapter: Mapping[str, Any], bindings: Sequence[Mapping[str, Any]]
) -> Dict[str, Any]:
    return {
        "plan": {
            "schema_version": SIMPLE_MODE_VERSION,
            "request": request,
            "workflow_id": adapter["workflow_id"],
            "input_bindings": deepcopy(list(bindings)),
        },
        "state": None,
        "result": {
            "schema_version": SIMPLE_MODE_VERSION,
            "orchestration_id": None,
            "workspace_id": None,
            "workflow_id": adapter["workflow_id"],
            "status": "blocked",
            "input_bindings": deepcopy(list(bindings)),
            "artifacts": [],
            "pending_requirements": [
                {
                    "kind": "capability",
                    "role": adapter["workflow_id"],
                    "message": "Workflow implementation is planned but unavailable.",
                }
            ],
            "budget": {"api_requests_used": 0, "model_calls_used": 0},
            "resume": None,
            "summary": {},
            "next_workflows": [],
        },
    }


def _missing_workspace_result(
    request: str, workflow_id: str, bindings: Sequence[Mapping[str, Any]]
) -> Dict[str, Any]:
    pending = [
        {
            "kind": "input",
            "role": "workspace",
            "message": "Provide --workspace-id for this workflow.",
        }
    ]
    return {
        "plan": {
            "schema_version": SIMPLE_MODE_VERSION,
            "request": request,
            "workflow_id": workflow_id,
            "input_bindings": deepcopy(list(bindings)),
        },
        "state": None,
        "result": {
            "schema_version": SIMPLE_MODE_VERSION,
            "orchestration_id": None,
            "workspace_id": None,
            "workflow_id": workflow_id,
            "status": "awaiting_input",
            "input_bindings": deepcopy(list(bindings)),
            "artifacts": [],
            "pending_requirements": pending,
            "budget": {"api_requests_used": 0, "model_calls_used": 0},
            "resume": None,
            "summary": {},
            "next_workflows": [],
        },
    }


def _bind_workspace_artifacts(
    *,
    store: WorkspaceStore,
    workspace_id: str,
    explicit_bindings: Sequence[Mapping[str, Any]],
    adapter: Mapping[str, Any],
) -> tuple[list[Dict[str, Any]], Dict[str, list[str]]]:
    workspace = store.load(workspace_id)
    workspace_dir = store.workspace_dir(workspace_id)
    result = [deepcopy(dict(item)) for item in explicit_bindings]
    explicit_kinds = {str(item["kind"]) for item in explicit_bindings}
    roles = {
        str(value)
        for value in list(adapter["required_inputs"]) + list(adapter["optional_inputs"])
        if value in INPUT_KINDS
    }
    candidates: Dict[str, list[tuple[int, Dict[str, Any]]]] = {
        role: [] for role in roles - explicit_kinds
    }
    seen_paths = {str(item["path"]) for item in result}
    for key, raw_path in sorted((workspace.get("artifacts") or {}).items()):
        if not (
            str(key).startswith("simple_input_")
            or str(key).startswith("latest_")
            or str(key).startswith("document_")
        ):
            continue
        path = Path(str(raw_path))
        if not path.is_absolute():
            path = workspace_dir / path
        if str(key).startswith("document_") and path.is_file():
            try:
                document_record = _read_json(path)
                source_path = Path(
                    str((document_record.get("source") or {}).get("source_path") or "")
                )
                if source_path.is_file():
                    path = source_path
            except SimpleModeError:
                continue
        try:
            binding = classify_input(path)
        except SimpleModeError:
            continue
        kind = str(binding["kind"])
        if kind not in candidates or str(binding["path"]) in seen_paths:
            continue
        priority = 0 if str(key) == f"simple_input_{kind}" else 1
        if str(key) != f"latest_{kind}" and priority != 0:
            priority = 2
        candidates[kind].append((priority, binding))
    conflicts: Dict[str, list[str]] = {}
    for kind, values in candidates.items():
        if not values:
            continue
        best_priority = min(priority for priority, _ in values)
        best: Dict[str, Dict[str, Any]] = {}
        for priority, binding in values:
            if priority == best_priority:
                best[str(binding["path"])] = binding
        if len(best) == 1:
            result.append(deepcopy(next(iter(best.values()))))
        elif len(best) > 1:
            conflicts[kind] = sorted(best)
    return result, conflicts


def _binding_conflict_result(
    *,
    request: str,
    workflow_id: str,
    workspace_id: str,
    bindings: Sequence[Mapping[str, Any]],
    conflicts: Mapping[str, Sequence[str]],
) -> Dict[str, Any]:
    role = sorted(conflicts)[0]
    candidates = list(conflicts[role])
    pending = [
        {
            "kind": "clarification",
            "role": role,
            "message": (
                f"Multiple Workspace artifacts can fill {role}; provide the intended one "
                f"with --input. Candidates: {', '.join(candidates)}"
            ),
        }
    ]
    return {
        "plan": {
            "schema_version": SIMPLE_MODE_VERSION,
            "request": request,
            "workflow_id": workflow_id,
            "input_bindings": deepcopy(list(bindings)),
        },
        "state": None,
        "result": {
            "schema_version": SIMPLE_MODE_VERSION,
            "orchestration_id": None,
            "workspace_id": workspace_id,
            "workflow_id": workflow_id,
            "status": "awaiting_input",
            "input_bindings": deepcopy(list(bindings)),
            "artifacts": [],
            "pending_requirements": pending,
            "budget": {"api_requests_used": 0, "model_calls_used": 0},
            "resume": None,
            "summary": {"conflicting_role": role, "candidates": candidates},
            "next_workflows": [],
        },
    }


def build_legacy_task_result(
    plan: Mapping[str, Any], state: Mapping[str, Any]
) -> Dict[str, Any]:
    """Project an M2 orchestration into the simple-mode result contract."""
    workflows = [str(task["skill_id"]) for task in plan.get("tasks") or []]
    artifacts: list[str] = []
    pending: list[Dict[str, str]] = []
    for task in state.get("tasks") or []:
        for path in task.get("artifact_paths") or []:
            value = str(path)
            if value not in artifacts:
                artifacts.append(value)
        if task.get("status") in {"partial", "failed", "blocked", "skipped"}:
            pending.append(
                {
                    "kind": "capability",
                    "role": str(task.get("task_id") or "workflow"),
                    "message": str(task.get("error") or "Workflow did not complete."),
                }
            )
    status = str(state.get("status") or "failed")
    resume = None
    if status in {"partial", "failed"}:
        resume = (
            f'oceangraph ask {json.dumps(str(plan.get("request") or ""), ensure_ascii=False)} '
            f'--workspace-id {state["workspace_id"]} --resume'
        )
    api_requests = int(state.get("consumed_requests") or 0)
    model_calls = int(bool((plan.get("planner") or {}).get("model_used")))
    # The standalone verifier has saved request/audit records; allocation is not usage.
    if workflows == ["ocean-claim-verifier"]:
        for artifact in artifacts:
            path = Path(artifact)
            if path.name == "claim-verification-plan.json" and path.is_file():
                verification = _read_json(path)
                api_requests = sum(request.get("provider") == "hosted" for request in verification.get("requests", []))
                model_calls += len(verification.get("model_audit_files", []))
    return {
        "schema_version": SIMPLE_MODE_VERSION,
        "orchestration_id": str(plan["orchestration_id"]),
        "workspace_id": str(state["workspace_id"]),
        "workflow_id": workflows[0] if len(workflows) == 1 else "ocean-research-orchestration",
        "status": status,
        "input_bindings": [],
        "artifacts": artifacts,
        "pending_requirements": pending,
        "budget": {
            "api_requests_used": api_requests,
            "model_calls_used": model_calls,
        },
        "resume": resume,
        "summary": {
            "selected_workflows": workflows,
            "task_statuses": {
                str(task["task_id"]): str(task["status"])
                for task in state.get("tasks") or []
            },
        },
        "next_workflows": [],
    }


def write_legacy_task_result(
    workspace_dir: Path, plan: Mapping[str, Any], state: Mapping[str, Any]
) -> tuple[Dict[str, Any], Path]:
    result = build_legacy_task_result(plan, state)
    if result["workflow_id"] == "ocean-claim-verifier" and result["status"] == "failed":
        workspace = _read_json(Path(workspace_dir) / "workspace.json")
        relative = workspace.get("artifacts", {}).get("latest_claim_model_failure")
        errors = "\n".join(str(task.get("error") or "") for task in state.get("tasks", []))
        if relative:
            diagnostic = Path(workspace_dir) / relative
            if diagnostic.is_file() and str(diagnostic.resolve()) in errors:
                result["budget"] = _read_json(diagnostic)["budget"]
                result["artifacts"].append(str(diagnostic))
    from .task_acceptance import save_acceptance
    save_acceptance(str(plan.get("request") or ""), result,
                    Path(workspace_dir) / "task-assessments" / str(plan["orchestration_id"]),
                    workspace_dir=Path(workspace_dir))
    path = Path(workspace_dir) / UNIFIED_RESULT_FILE
    _write_json(path, result)
    return result, path


def _json_kind(value: Any) -> str:
    if not isinstance(value, Mapping):
        return "unknown_json"
    keys = set(value)
    if keys == {"schema_version", "dimensions", "covered_threshold"}:
        return "dimension_config"
    if {"claim_id", "revision_id", "quoted_claim", "normalized_claim"} <= keys:
        return "claim"
    if {"match_id", "requirements", "overall_status"} <= keys:
        return "dataset_match"
    if {"plan_id", "configuration_fingerprint", "quality_gates"} <= keys:
        return "analysis_plan"
    if {"analysis_id", "plan_id", "summary", "temporal_series"} <= keys:
        return "analysis_result"
    if {"validation_id", "claim", "analysis", "finding"} <= keys:
        return "data_validation"
    if {"dataset_id", "query", "records", "per_variable"} <= keys:
        return "grid_subset"
    if {"dataset_id", "query", "observations", "profiles"} <= keys:
        return "argo_observations"
    if "candidates" in keys:
        return "claim_candidates"
    if "sections" in keys or "blocks" in keys or "pages" in keys:
        return "document"
    return "unknown_json"


def _binding(kind: str, path: Path, digest: str) -> Dict[str, Any]:
    if kind not in INPUT_KINDS:
        raise SimpleModeError(f"Unsupported classified input kind: {kind}")
    return {
        "kind": kind,
        "path": str(path),
        "size": path.stat().st_size if path.is_file() else None,
        "sha256": digest,
    }


def _unique_binding(
    bindings: Sequence[Mapping[str, Any]], kind: str
) -> Optional[Mapping[str, Any]]:
    values = [item for item in bindings if item.get("kind") == kind]
    if len(values) > 1:
        raise SimpleModeError(f"Multiple inputs compete for role {kind}.")
    return values[0] if values else None


def _contains_any(text: str, values: Sequence[str]) -> bool:
    return any(value in text for value in values)


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SimpleModeError(f"Invalid JSON input: {path}") from exc
    if not isinstance(value, dict):
        raise SimpleModeError(f"JSON input must be an object: {path}")
    return value


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{uuid4().hex}")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _write_json_new(path: Path, value: Mapping[str, Any]) -> Path:
    if path.exists():
        raise SimpleModeError(f"Refusing to overwrite artifact: {path}")
    _write_json(path, value)
    return path


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _directory_fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    for child in sorted(value for value in Path(path).rglob("*") if value.is_file()):
        digest.update(str(child.relative_to(path)).encode("utf-8"))
        digest.update(_sha256_file(child).encode("ascii"))
    return digest.hexdigest()


def _fingerprint(value: Mapping[str, Any]) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
