from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from importlib import resources
import json
from pathlib import Path
import re
from typing import Any, Dict, Mapping, Optional, Sequence
from uuid import uuid4

from .config import OceanGraphConfig
from .skill_router import (
    check_skill_capabilities,
    load_skill_manifests,
    route_request,
)
from .workflow_profiles import resolve_workflow_profile


ORCHESTRATION_PLAN_SCHEMA_VERSION = "1.0"
ORCHESTRATION_STATE_SCHEMA_VERSION = "1.0"
ORCHESTRATOR_VERSION = "deterministic-v1"
ORCHESTRATION_PLAN_FILE = "orchestration-plan.json"
ORCHESTRATION_STATE_FILE = "orchestration-state.json"
ORCHESTRATOR_REPORT_FILE = "report-research-task.md"
PLANNER_PROMPT_FILE = "orchestrator-planner-v1.txt"
PLANNER_OUTPUT_SCHEMA_FILE = "orchestrator-planner-output-1.0.schema.json"

DECISIONS = {"execute", "clarify", "block"}
TASK_PLAN_STATUSES = {"planned", "blocked"}
TASK_STATE_STATUSES = {
    "pending",
    "running",
    "completed",
    "partial",
    "failed",
    "blocked",
    "skipped",
}
STATE_STATUSES = {"ready", "running", "completed", "partial", "failed", "blocked"}
AVAILABLE_ASSEMBLY_SKILLS = {
    "ocean-literature-review",
    "ocean-event-investigator",
    "ocean-trend-report",
    "ocean-claim-verifier",
    "ocean-hypothesis-grounding",
}
QUICK_SKILL = "ocean-quick-evidence"

_YEAR_INVESTIGATION = re.compile(
    r"(?:调查|追踪|梳理|investigat|track).{0,24}(?:19|20)\d{2}|"
    r"(?:19|20)\d{2}.{0,24}(?:事件|发生了什么|event)",
    flags=re.IGNORECASE,
)
_TREND_INTENT = re.compile(
    r"(?:是否|有没有|有无).{0,12}(?:加剧|增强|增加|恶化|变化)|"
    r"(?:加剧|增强|增加|恶化|变化).{0,8}(?:趋势|长期)|"
    r"(?:趋势|长期变化|trend|over time|intensif|increas)",
    flags=re.IGNORECASE,
)
_LITERATURE_INTENT = re.compile(
    r"文献综述|系统综述|研究综述|综述|相关工作|研究现状|"
    r"literature review|systematic review|related work|state of research",
    flags=re.IGNORECASE,
)
_SPACE = re.compile(r"\s+")


class OrchestrationError(ValueError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def new_orchestration_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"ORC-{stamp}-{uuid4().hex[:8]}"


def load_planner_prompt() -> str:
    path = resources.files("oceangraph").joinpath(
        "data", "orchestration", PLANNER_PROMPT_FILE
    )
    try:
        value = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise OrchestrationError("Packaged orchestrator planner prompt is missing.") from exc
    if value.count("{{INPUT_JSON}}") != 1:
        raise OrchestrationError("Planner prompt must contain exactly one input placeholder.")
    return value


def load_planner_output_schema() -> Dict[str, Any]:
    path = resources.files("oceangraph").joinpath(
        "data", "orchestration", PLANNER_OUTPUT_SCHEMA_FILE
    )
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        raise OrchestrationError("Packaged planner output Schema is unavailable.") from exc
    if not isinstance(value, dict):
        raise OrchestrationError("Planner output Schema must be an object.")
    return value


def build_planner_input(
    request: str,
    *,
    workspace_id: Optional[str],
    route: Mapping[str, Any],
    candidate_skill_ids: Sequence[str],
    max_requests: Optional[int],
    manifests: Mapping[str, Mapping[str, Any]],
) -> Dict[str, Any]:
    candidates = []
    for skill_id in candidate_skill_ids:
        manifest = manifests.get(skill_id)
        if manifest is None:
            continue
        candidates.append(
            {
                "skill_id": skill_id,
                "implementation_status": manifest["implementation_status"],
                "description": manifest["description"],
                "required_capabilities": deepcopy(manifest["required_capabilities"]),
            }
        )
    return {
        "request": str(request).strip(),
        "workspace_scope": {"workspace_id": workspace_id},
        "router": {
            "status": route.get("status"),
            "candidate_skills": list(route.get("candidate_skills") or []),
            "reason": route.get("reason"),
        },
        "candidate_skills": candidates,
        "total_request_budget": max_requests,
    }


def render_planner_prompt(planner_input: Mapping[str, Any]) -> str:
    compact = json.dumps(planner_input, ensure_ascii=False, separators=(",", ":"))
    return load_planner_prompt().replace("{{INPUT_JSON}}", compact)


def validate_planner_output(
    value: Any,
    *,
    allowed_skill_ids: Sequence[str],
) -> None:
    if not isinstance(value, Mapping):
        raise OrchestrationError("Planner output must be a JSON object.")
    required = {"decision", "normalized_goal", "tasks", "clarification_question"}
    if set(value) != required:
        raise OrchestrationError("Planner output fields are invalid.")
    decision = value.get("decision")
    if decision not in DECISIONS:
        raise OrchestrationError("Planner decision is invalid.")
    if not str(value.get("normalized_goal") or "").strip():
        raise OrchestrationError("Planner normalized_goal must not be empty.")
    tasks = value.get("tasks")
    if not isinstance(tasks, list) or len(tasks) > 3:
        raise OrchestrationError("Planner tasks must be an array with at most three items.")
    allowed = set(allowed_skill_ids)
    seen: set[str] = set()
    for task in tasks:
        if not isinstance(task, Mapping) or set(task) != {"skill_id", "objective"}:
            raise OrchestrationError("Planner task fields are invalid.")
        skill_id = str(task.get("skill_id") or "")
        if skill_id not in allowed:
            raise OrchestrationError(f"Planner selected a non-candidate Skill: {skill_id}")
        if skill_id in seen:
            raise OrchestrationError(f"Planner repeated a Skill: {skill_id}")
        seen.add(skill_id)
        if not str(task.get("objective") or "").strip():
            raise OrchestrationError("Planner task objective must not be empty.")
    clarification = value.get("clarification_question")
    if decision == "clarify":
        if not str(clarification or "").strip() or tasks:
            raise OrchestrationError("Clarify requires one question and no tasks.")
    elif clarification is not None:
        raise OrchestrationError("Only clarify may contain a clarification question.")
    if decision == "execute" and not tasks:
        raise OrchestrationError("Execute requires at least one task.")


def detect_task_intents(
    request: str,
    manifests: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    text = _normalize(request)
    positions: list[tuple[int, int, str]] = []
    for skill_id, manifest in manifests.items():
        routing = manifest["routing"]
        strong_positions = [
            text.find(_normalize(phrase))
            for phrase in routing["strong_phrases"]
            if _normalize(phrase) and _normalize(phrase) in text
        ]
        keyword_positions = [
            text.find(_normalize(keyword))
            for keyword in routing["keywords"]
            if _normalize(keyword) and _normalize(keyword) in text
        ]
        qualifies = bool(strong_positions) or len(set(keyword_positions)) >= 2
        if skill_id == "ocean-event-investigator" and _YEAR_INVESTIGATION.search(request):
            qualifies = True
            keyword_positions.append(_event_position(text))
        if skill_id == "ocean-trend-report" and _TREND_INTENT.search(request):
            qualifies = True
            keyword_positions.append(_trend_position(text))
        if skill_id == "ocean-literature-review" and _LITERATURE_INTENT.search(request):
            qualifies = True
            keyword_positions.append(_literature_position(text))
        if not qualifies:
            continue
        first = min(strong_positions + keyword_positions)
        positions.append((first, -int(routing["priority"]), skill_id))
    positions.sort()
    return [skill_id for _, _, skill_id in positions]


def create_orchestration_plan(
    request: str,
    config: OceanGraphConfig,
    *,
    workspace_id: Optional[str] = None,
    workflow_mode: str = "auto",
    max_requests: Optional[int] = None,
    manifests: Optional[Mapping[str, Mapping[str, Any]]] = None,
    planner_output: Optional[Mapping[str, Any]] = None,
    orchestration_id: Optional[str] = None,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    request = str(request or "").strip()
    if not request:
        raise OrchestrationError("Research request must not be empty.")
    if workflow_mode not in {"auto", "flash", "standard", "full"}:
        raise OrchestrationError("workflow_mode must be auto, flash, standard, or full.")
    if max_requests is not None and max_requests < 1:
        raise OrchestrationError("max_requests must be at least 1.")
    catalog = dict(manifests or load_skill_manifests())
    route_mode = "standard" if workflow_mode == "auto" else workflow_mode
    route = route_request(
        request,
        workspace_id=workspace_id,
        workflow_mode=route_mode,
        max_requests=max_requests,
        manifests=catalog,
    )
    detected = detect_task_intents(request, catalog)
    selected = route.get("selected_skill") or {}
    selected_id = selected.get("skill_id")
    if selected_id and selected_id not in detected:
        detected.insert(0, str(selected_id))
    detected = _deduplicate(detected)
    reason_codes = ["deterministic_router"]
    if QUICK_SKILL in detected and len(detected) > 1:
        detected = [skill_id for skill_id in detected if skill_id != QUICK_SKILL]
        reason_codes.append("quick_evidence_subsumed_by_deeper_task")

    if planner_output is not None:
        allowed = detected or list(route.get("candidate_skills") or catalog)
        validate_planner_output(planner_output, allowed_skill_ids=allowed)
        decision = str(planner_output["decision"])
        normalized_goal = str(planner_output["normalized_goal"]).strip()
        task_specs = [dict(item) for item in planner_output["tasks"]]
        clarification = planner_output["clarification_question"]
        planner = {"kind": "model", "version": "model-output-v1", "model_used": True}
        reason_codes.append("bounded_model_planner")
    else:
        decision, normalized_goal, task_specs, clarification, deterministic_codes = (
            _deterministic_task_specs(request, route, detected)
        )
        reason_codes.extend(deterministic_codes)
        planner = {
            "kind": "deterministic",
            "version": ORCHESTRATOR_VERSION,
            "model_used": False,
        }

    effective_mode = _effective_workflow_mode(workflow_mode, task_specs)
    tasks, effective_budget = _materialize_tasks(
        task_specs,
        catalog,
        config,
        workflow_mode=effective_mode,
        max_requests=max_requests,
    )
    executable = [task for task in tasks if task["status"] == "planned"]
    if decision == "execute" and not executable:
        decision = "block"
        reason_codes.append("no_executable_skill")
    workspace_mode = "none"
    if decision == "execute":
        workspace_mode = "resume" if workspace_id else "create"
    primary_skill_id = tasks[0]["skill_id"] if tasks else None
    value = {
        "schema_version": ORCHESTRATION_PLAN_SCHEMA_VERSION,
        "orchestration_id": orchestration_id or new_orchestration_id(),
        "request": request,
        "decision": decision,
        "normalized_goal": normalized_goal,
        "primary_skill_id": primary_skill_id,
        "tasks": tasks,
        "clarification_question": clarification,
        "workspace_strategy": {
            "mode": workspace_mode,
            "workspace_id": workspace_id,
        },
        "workflow_mode": effective_mode,
        "budget": {
            "requested_max_requests": max_requests,
            "effective_max_requests": effective_budget,
        },
        "planner": planner,
        "reason_codes": _deduplicate(reason_codes),
        "created_at": created_at or utc_now_iso(),
    }
    validate_orchestration_plan(value)
    return value


def validate_orchestration_plan(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise OrchestrationError("Orchestration plan must be an object.")
    required = {
        "schema_version", "orchestration_id", "request", "decision",
        "normalized_goal", "primary_skill_id", "tasks", "clarification_question",
        "workspace_strategy", "workflow_mode", "budget", "planner", "reason_codes",
        "created_at",
    }
    if set(value) != required:
        raise OrchestrationError("Orchestration plan fields are invalid.")
    if value["schema_version"] != ORCHESTRATION_PLAN_SCHEMA_VERSION:
        raise OrchestrationError("Unsupported orchestration plan schema.")
    if not str(value["orchestration_id"]).startswith("ORC-"):
        raise OrchestrationError("Invalid orchestration ID.")
    if value["decision"] not in DECISIONS:
        raise OrchestrationError("Invalid orchestration decision.")
    for field in ("request", "normalized_goal", "created_at"):
        if not str(value.get(field) or "").strip():
            raise OrchestrationError(f"Orchestration plan field is empty: {field}")
    tasks = value["tasks"]
    if not isinstance(tasks, list) or len(tasks) > 3:
        raise OrchestrationError("Orchestration tasks must contain at most three items.")
    task_ids: set[str] = set()
    retrieval_owners = 0
    for index, task in enumerate(tasks, start=1):
        if not isinstance(task, Mapping):
            raise OrchestrationError("Orchestration task must be an object.")
        expected = {
            "task_id", "skill_id", "objective", "role", "depends_on", "status",
            "capability_status", "retrieval_owner", "request_budget", "expected_artifacts",
        }
        if set(task) != expected:
            raise OrchestrationError("Orchestration task fields are invalid.")
        if task["task_id"] != f"TASK-{index:04d}":
            raise OrchestrationError("Orchestration task IDs must be ordered.")
        if task["task_id"] in task_ids:
            raise OrchestrationError("Duplicate orchestration task ID.")
        task_ids.add(task["task_id"])
        if task["role"] != ("primary" if index == 1 else "secondary"):
            raise OrchestrationError("Orchestration task role is invalid.")
        if task["status"] not in TASK_PLAN_STATUSES:
            raise OrchestrationError("Orchestration task status is invalid.")
        if not isinstance(task["depends_on"], list):
            raise OrchestrationError("Orchestration task dependencies must be an array.")
        if set(task["depends_on"]) - task_ids:
            raise OrchestrationError("Orchestration task dependency is not earlier in the plan.")
        if not isinstance(task["request_budget"], int) or task["request_budget"] < 0:
            raise OrchestrationError("Orchestration task request budget is invalid.")
        if not isinstance(task["expected_artifacts"], list):
            raise OrchestrationError("Expected artifacts must be an array.")
        retrieval_owners += int(task["retrieval_owner"])
    if retrieval_owners > 1:
        raise OrchestrationError("Only one task may own retrieval.")
    expected_primary = tasks[0]["skill_id"] if tasks else None
    if value["primary_skill_id"] != expected_primary:
        raise OrchestrationError("Primary Skill does not match the first task.")
    workspace = value["workspace_strategy"]
    if not isinstance(workspace, Mapping) or set(workspace) != {"mode", "workspace_id"}:
        raise OrchestrationError("Workspace strategy fields are invalid.")
    if workspace["mode"] not in {"create", "resume", "none"}:
        raise OrchestrationError("Workspace strategy mode is invalid.")
    if workspace["mode"] == "resume" and not str(workspace["workspace_id"] or "").strip():
        raise OrchestrationError("Resume workspace strategy requires workspace_id.")
    if value["workflow_mode"] not in {"flash", "standard", "full"}:
        raise OrchestrationError("Orchestration workflow mode is invalid.")
    budget = value["budget"]
    if not isinstance(budget, Mapping) or set(budget) != {
        "requested_max_requests", "effective_max_requests"
    }:
        raise OrchestrationError("Orchestration budget fields are invalid.")
    requested = budget["requested_max_requests"]
    effective = budget["effective_max_requests"]
    if requested is not None and (not isinstance(requested, int) or requested < 0):
        raise OrchestrationError("Requested orchestration budget is invalid.")
    if not isinstance(effective, int) or effective < 0:
        raise OrchestrationError("Effective orchestration budget is invalid.")
    if sum(task["request_budget"] for task in tasks) != effective:
        raise OrchestrationError("Task budgets do not match the orchestration budget.")
    planner = value["planner"]
    if not isinstance(planner, Mapping) or set(planner) != {
        "kind", "version", "model_used"
    }:
        raise OrchestrationError("Orchestration planner fields are invalid.")
    if planner["kind"] not in {"deterministic", "model"}:
        raise OrchestrationError("Orchestration planner kind is invalid.")
    if bool(planner["model_used"]) != (planner["kind"] == "model"):
        raise OrchestrationError("Orchestration planner model flag is inconsistent.")
    if not isinstance(value["reason_codes"], list) or any(
        not str(item).strip() for item in value["reason_codes"]
    ):
        raise OrchestrationError("Orchestration reason codes are invalid.")
    if value["decision"] == "execute" and not tasks:
        raise OrchestrationError("Execute plan requires tasks.")
    if value["decision"] == "clarify":
        if tasks or not str(value.get("clarification_question") or "").strip():
            raise OrchestrationError("Clarify plan requires one question and no tasks.")
    elif value["clarification_question"] is not None:
        raise OrchestrationError("Only clarify may contain a clarification question.")


def create_orchestration_state(
    plan: Mapping[str, Any],
    workspace_id: str,
    *,
    timestamp: Optional[str] = None,
) -> Dict[str, Any]:
    validate_orchestration_plan(plan)
    workspace_id = str(workspace_id or "").strip()
    if not workspace_id:
        raise OrchestrationError("workspace_id must not be empty.")
    now = timestamp or utc_now_iso()
    tasks = [
        {
            "task_id": task["task_id"],
            "status": "blocked" if task["status"] == "blocked" else "pending",
            "artifact_paths": [],
            "error": None
            if task["status"] != "blocked"
            else f"capability status: {task['capability_status']}",
        }
        for task in plan["tasks"]
    ]
    executable = any(task["status"] == "pending" for task in tasks)
    value = {
        "schema_version": ORCHESTRATION_STATE_SCHEMA_VERSION,
        "orchestration_id": plan["orchestration_id"],
        "workspace_id": workspace_id,
        "status": "ready" if executable else "blocked",
        "current_task_id": None,
        "consumed_requests": 0,
        "tasks": tasks,
        "created_at": now,
        "updated_at": now,
    }
    validate_orchestration_state(value)
    return value


def validate_orchestration_state(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise OrchestrationError("Orchestration state must be an object.")
    required = {
        "schema_version", "orchestration_id", "workspace_id", "status",
        "current_task_id", "consumed_requests", "tasks", "created_at", "updated_at",
    }
    if set(value) != required:
        raise OrchestrationError("Orchestration state fields are invalid.")
    if value["schema_version"] != ORCHESTRATION_STATE_SCHEMA_VERSION:
        raise OrchestrationError("Unsupported orchestration state schema.")
    if value["status"] not in STATE_STATUSES:
        raise OrchestrationError("Invalid orchestration state status.")
    for field in ("orchestration_id", "workspace_id", "created_at", "updated_at"):
        if not str(value.get(field) or "").strip():
            raise OrchestrationError(f"Orchestration state field is empty: {field}")
    if not isinstance(value["consumed_requests"], int) or value["consumed_requests"] < 0:
        raise OrchestrationError("Invalid consumed request count.")
    task_ids: set[str] = set()
    for task in value["tasks"]:
        if not isinstance(task, Mapping) or set(task) != {
            "task_id", "status", "artifact_paths", "error"
        }:
            raise OrchestrationError("Invalid orchestration task state.")
        if task["task_id"] in task_ids or task["status"] not in TASK_STATE_STATUSES:
            raise OrchestrationError("Invalid or duplicate orchestration task state.")
        task_ids.add(task["task_id"])
        if not isinstance(task["artifact_paths"], list):
            raise OrchestrationError("Task artifact_paths must be an array.")
    if value["current_task_id"] is not None and value["current_task_id"] not in task_ids:
        raise OrchestrationError("Current task ID is not present in state.")


def write_orchestration_files(
    workspace_dir: Path,
    plan: Mapping[str, Any],
    state: Mapping[str, Any],
) -> tuple[Path, Path]:
    validate_orchestration_plan(plan)
    validate_orchestration_state(state)
    workspace_dir = Path(workspace_dir)
    plan_path = workspace_dir / ORCHESTRATION_PLAN_FILE
    state_path = workspace_dir / ORCHESTRATION_STATE_FILE
    if plan_path.exists() or state_path.exists():
        raise OrchestrationError("Orchestration files already exist; use resume.")
    _write_json(plan_path, plan)
    _write_json(state_path, state)
    return plan_path, state_path


def write_orchestration_plan(path: Path, plan: Mapping[str, Any]) -> Path:
    validate_orchestration_plan(plan)
    path = Path(path)
    if path.exists():
        raise OrchestrationError(f"Refusing to overwrite orchestration plan: {path}")
    _write_json(path, plan)
    return path


def read_orchestration_files(workspace_dir: Path) -> tuple[Dict[str, Any], Dict[str, Any]]:
    plan = _read_json(Path(workspace_dir) / ORCHESTRATION_PLAN_FILE)
    state = _read_json(Path(workspace_dir) / ORCHESTRATION_STATE_FILE)
    validate_orchestration_plan(plan)
    validate_orchestration_state(state)
    if plan["orchestration_id"] != state["orchestration_id"]:
        raise OrchestrationError("Orchestration plan and state IDs do not match.")
    return plan, state


def update_orchestration_state(path: Path, state: Mapping[str, Any]) -> None:
    validate_orchestration_state(state)
    _write_json(Path(path), state)


def render_research_task_report(
    plan: Mapping[str, Any], state: Mapping[str, Any]
) -> str:
    validate_orchestration_plan(plan)
    validate_orchestration_state(state)
    lines = [
        "# OceanGraph research task",
        "",
        f"- Orchestration: `{plan['orchestration_id']}`",
        f"- Workspace: `{state['workspace_id']}`",
        f"- Status: `{state['status']}`",
        f"- Request: {plan['request']}",
        "",
        "## Tasks",
        "",
    ]
    plan_by_id = {task["task_id"]: task for task in plan["tasks"]}
    for task_state in state["tasks"]:
        task = plan_by_id[task_state["task_id"]]
        lines.append(
            f"- `{task['task_id']}` `{task['skill_id']}`: "
            f"**{task_state['status']}** — {task['objective']}"
        )
        for artifact in task_state["artifact_paths"]:
            lines.append(f"  - `{artifact}`")
        if task_state["error"]:
            lines.append(f"  - Limit: {task_state['error']}")
    lines.extend(
        [
            "",
            "## Evidence boundary",
            "",
            "Results are limited to the configured OceanGraph source, saved Workspace evidence, and request budget.",
            "",
        ]
    )
    return "\n".join(lines)


def _deterministic_task_specs(
    request: str,
    route: Mapping[str, Any],
    detected: Sequence[str],
) -> tuple[str, str, list[Dict[str, str]], Optional[str], list[str]]:
    if "ocean-data-validation" in detected:
        return (
            "clarify",
            request,
            [],
            "Provide the Claim, Dataset Match, approved AnalysisPlan, Analysis Result, and a new output directory, then run ocean-data-validation.",
            ["local_validation_artifacts_required"],
        )
    if len(detected) > 3:
        return (
            "clarify",
            request,
            [],
            "Which research outcome should be primary: quick evidence, literature review, event investigation, trend report, claim verification, or hypothesis generation?",
            ["too_many_task_intents"],
        )
    if detected:
        codes = ["deterministic_single_task" if len(detected) == 1 else "deterministic_compound_task"]
        return (
            "execute",
            request,
            [{"skill_id": skill_id, "objective": request} for skill_id in detected],
            None,
            codes,
        )
    if route["status"] == "needs_clarification":
        return (
            "clarify",
            request,
            [],
            "Do you want quick evidence, a literature review, an event investigation, or a trend report?",
            list(route.get("reason_codes") or ["ambiguous_research_goal"]),
        )
    if route["status"] == "not_applicable":
        return (
            "block",
            request,
            [],
            None,
            list(route.get("reason_codes") or ["outside_oceangraph_scope"]),
        )
    selected = route["selected_skill"]["skill_id"]
    return (
        "execute",
        request,
        [{"skill_id": selected, "objective": request}],
        None,
        ["deterministic_single_task"],
    )


def _materialize_tasks(
    task_specs: Sequence[Mapping[str, str]],
    manifests: Mapping[str, Mapping[str, Any]],
    config: OceanGraphConfig,
    *,
    workflow_mode: str,
    max_requests: Optional[int],
) -> tuple[list[Dict[str, Any]], int]:
    capabilities: Dict[str, Dict[str, Any]] = {}
    first_executable: Optional[str] = None
    first_workspace_skill: Optional[str] = None
    for spec in task_specs:
        skill_id = str(spec["skill_id"])
        manifest = manifests.get(skill_id)
        if manifest is None:
            raise OrchestrationError(f"Unknown Skill in orchestration plan: {skill_id}")
        check = check_skill_capabilities(manifest, config)
        capabilities[skill_id] = check
        if check["status"] == "ready" and first_executable is None:
            first_executable = skill_id
        if (
            check["status"] == "ready"
            and skill_id in AVAILABLE_ASSEMBLY_SKILLS
            and (
                first_workspace_skill is None
                or (
                    first_workspace_skill == "ocean-claim-verifier"
                    and skill_id != "ocean-claim-verifier"
                )
            )
        ):
            first_workspace_skill = skill_id
    retrieval_owner_id = first_workspace_skill or first_executable
    effective_budget = 0
    if retrieval_owner_id:
        profile = resolve_workflow_profile(
            retrieval_owner_id,
            workflow_mode,
            max_requests=max_requests,
        )
        effective_budget = int(profile["effective_max_requests"])
    tasks: list[Dict[str, Any]] = []
    previous_executable_task: Optional[str] = None
    for index, spec in enumerate(task_specs, start=1):
        skill_id = str(spec["skill_id"])
        manifest = manifests[skill_id]
        capability_status = str(capabilities[skill_id]["status"])
        status = "planned" if capability_status == "ready" else "blocked"
        task_id = f"TASK-{index:04d}"
        dependencies = [previous_executable_task] if previous_executable_task else []
        retrieval_owner = status == "planned" and skill_id == retrieval_owner_id
        task = {
            "task_id": task_id,
            "skill_id": skill_id,
            "objective": str(spec["objective"]).strip(),
            "role": "primary" if index == 1 else "secondary",
            "depends_on": dependencies,
            "status": status,
            "capability_status": capability_status,
            "retrieval_owner": retrieval_owner,
            "request_budget": effective_budget if retrieval_owner else 0,
            "expected_artifacts": deepcopy(manifest["output_artifacts"]),
        }
        tasks.append(task)
        if status == "planned":
            previous_executable_task = task_id
    return tasks, effective_budget


def _effective_workflow_mode(
    requested: str, task_specs: Sequence[Mapping[str, str]]
) -> str:
    if requested != "auto":
        return requested
    if len(task_specs) > 1:
        return "full"
    if task_specs and task_specs[0]["skill_id"] == QUICK_SKILL:
        return "flash"
    return "standard"


def _event_position(text: str) -> int:
    positions = [text.find(value) for value in ("调查", "追踪", "investigat", "track") if value in text]
    return min(positions) if positions else 0


def _trend_position(text: str) -> int:
    terms = (
        "是否", "有没有", "有无", "加剧", "增强", "增加", "恶化", "变化",
        "趋势", "长期", "trend", "over time", "intensif", "increas",
    )
    positions = [text.find(value) for value in terms if value in text]
    return min(positions) if positions else 0


def _literature_position(text: str) -> int:
    terms = (
        "文献综述", "系统综述", "研究综述", "综述", "相关工作", "研究现状",
        "literature review", "systematic review", "related work", "state of research",
    )
    positions = [text.find(value) for value in terms if value in text]
    return min(positions) if positions else 0


def _normalize(value: Any) -> str:
    return _SPACE.sub(" ", str(value or "").strip().casefold())


def _deduplicate(values: Sequence[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise OrchestrationError(f"Orchestration artifact not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise OrchestrationError(f"Invalid orchestration JSON: {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise OrchestrationError(f"Expected JSON object: {path}")
    return value


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
