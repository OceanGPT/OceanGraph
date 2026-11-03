from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from uuid import uuid4

from .skill_router import load_skill_manifests
from .workspace import WorkspaceError, WorkspaceStore
from .workflow_profiles import (
    WORKFLOW_MODES,
    WORKFLOW_PROFILE_FILENAME,
    WorkflowProfileError,
    resolve_workflow_profile,
    validate_workspace_workflow_profile,
)


RESEARCH_PLAN_SCHEMA_VERSION = "1.0"
FOLLOWUP_QUERIES_SCHEMA_VERSION = "1.0"
PLANNER_VERSION = "deterministic-v1"
PLAN_FILENAME = "research-plan.json"
FOLLOWUP_FILENAME = "followup-queries.json"

ENDPOINTS = {"papers", "events", "evidence"}
ACTION_STATES = {"planned", "completed", "partial", "failed", "disabled"}
COVERAGE_STATES = {"unfilled", "attempted", "covered"}
DEPTHS = {"exploratory", "standard", "deep"}
_MODE_DEPTH = {"flash": "exploratory", "standard": "standard", "full": "deep"}
_MODE_RANK = {"flash": 0, "standard": 1, "full": 2}

_CONCEPT_PATTERN_EN = re.compile(
    r"^\s*how\s+(?:do|does|did)\s+(.+?)\s+(affect|influence|impact)\s+(.+?)[?.!]?\s*$",
    flags=re.IGNORECASE,
)
_CONCEPT_PATTERN_ZH = re.compile(r"^\s*(.+?)如何(影响|作用于)(.+?)[？?。.]?\s*$")
_TIME_YEAR_PATTERN = re.compile(r"^\s*(\d{4})\s*$")
_TIME_AFTER_PATTERN = re.compile(r"^\s*after\s+(\d{4})\s*$", re.IGNORECASE)
_TIME_BEFORE_PATTERN = re.compile(r"^\s*before\s+(\d{4})\s*$", re.IGNORECASE)
_TIME_RANGE_PATTERN = re.compile(
    r"^\s*(\d{4})\s*(?:-|–|to)\s*(\d{4})\s*$", re.IGNORECASE
)
_CANONICAL_TIME_KEYS = (
    "after_year",
    "before_year",
    "year",
    "start_date",
    "end_date",
)


class ResearchPlanError(WorkspaceError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def new_plan_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"RP-{stamp}-{uuid4().hex[:8]}"


def validate_research_plan(plan: Mapping[str, Any]) -> None:
    if not isinstance(plan, Mapping):
        raise ResearchPlanError("Research plan must be a JSON object.")
    if plan.get("schema_version") != RESEARCH_PLAN_SCHEMA_VERSION:
        raise ResearchPlanError(
            f"Unsupported research plan schema: {plan.get('schema_version')!r}."
        )
    for field in ("plan_id", "workspace_id", "branch_id", "goal"):
        if not str(plan.get(field) or "").strip():
            raise ResearchPlanError(f"Research plan field must not be empty: {field}")
    if plan.get("status") not in {"active", "completed"}:
        raise ResearchPlanError(f"Invalid research plan status: {plan.get('status')}")
    revision = plan.get("revision")
    if not isinstance(revision, int) or revision < 1:
        raise ResearchPlanError("Research plan revision must be a positive integer.")

    scope = plan.get("scope")
    if not isinstance(scope, Mapping):
        raise ResearchPlanError("Research plan scope must be an object.")
    required_scope_fields = (
        "research_objects",
        "relationships",
        "regions",
        "time",
        "depth",
        "variables",
        "mechanisms",
        "evidence_types",
        "exclusions",
        "hard_constraints",
    )
    for field in required_scope_fields:
        if field not in scope:
            raise ResearchPlanError(f"Research plan scope is missing: {field}")
    for field in (
        "research_objects",
        "relationships",
        "regions",
        "variables",
        "mechanisms",
        "evidence_types",
        "exclusions",
    ):
        if not isinstance(scope.get(field), list):
            raise ResearchPlanError(f"Research plan scope.{field} must be an array.")
    if not isinstance(scope.get("time"), Mapping):
        raise ResearchPlanError("Research plan scope.time must be an object.")
    if scope.get("depth") not in DEPTHS:
        raise ResearchPlanError(f"Invalid research depth: {scope.get('depth')}")
    hard_constraints = scope.get("hard_constraints")
    if not isinstance(hard_constraints, Mapping):
        raise ResearchPlanError("Research plan hard_constraints must be an object.")

    budget = plan.get("budget")
    if not isinstance(budget, Mapping):
        raise ResearchPlanError("Research plan budget must be an object.")
    for field in ("max_requests", "default_top_k", "used_requests"):
        value = budget.get(field)
        minimum = 0 if field == "used_requests" else 1
        if not isinstance(value, int) or value < minimum:
            raise ResearchPlanError(f"Research plan budget.{field} is invalid.")
    if budget["used_requests"] > budget["max_requests"]:
        raise ResearchPlanError("Research plan used_requests exceeds max_requests.")

    cells = plan.get("coverage_cells")
    actions = plan.get("actions")
    if not isinstance(cells, list) or not cells:
        raise ResearchPlanError("Research plan must contain coverage cells.")
    if not isinstance(actions, list) or not actions:
        raise ResearchPlanError("Research plan must contain query actions.")

    cell_ids: set[str] = set()
    for cell in cells:
        if not isinstance(cell, Mapping):
            raise ResearchPlanError("Coverage cell must be an object.")
        cell_id = str(cell.get("cell_id") or "")
        if not cell_id or cell_id in cell_ids:
            raise ResearchPlanError(f"Duplicate or empty coverage cell ID: {cell_id!r}")
        cell_ids.add(cell_id)
        if not str(cell.get("label") or "").strip():
            raise ResearchPlanError(f"Coverage cell {cell_id} has no label.")
        if cell.get("status") not in COVERAGE_STATES:
            raise ResearchPlanError(
                f"Coverage cell {cell_id} has invalid status: {cell.get('status')}"
            )

    action_ids: set[str] = set()
    for action in actions:
        if not isinstance(action, Mapping):
            raise ResearchPlanError("Query action must be an object.")
        action_id = str(action.get("action_id") or "")
        if not action_id or action_id in action_ids:
            raise ResearchPlanError(f"Duplicate or empty action ID: {action_id!r}")
        action_ids.add(action_id)
        if action.get("status") not in ACTION_STATES:
            raise ResearchPlanError(
                f"Query action {action_id} has invalid status: {action.get('status')}"
            )
        enabled = action.get("enabled")
        if not isinstance(enabled, bool):
            raise ResearchPlanError(f"Query action {action_id} enabled must be boolean.")
        if enabled == (action.get("status") == "disabled"):
            raise ResearchPlanError(
                f"Query action {action_id} enabled/status fields disagree."
            )
        for field in ("purpose", "query"):
            if not str(action.get(field) or "").strip():
                raise ResearchPlanError(f"Query action {action_id} has no {field}.")
        if action.get("endpoint") not in ENDPOINTS:
            raise ResearchPlanError(
                f"Query action {action_id} has invalid endpoint: {action.get('endpoint')}"
            )
        action_cells = action.get("coverage_cell_ids")
        if not isinstance(action_cells, list) or not action_cells:
            raise ResearchPlanError(
                f"Query action {action_id} must target a coverage cell."
            )
        missing_cells = set(str(value) for value in action_cells) - cell_ids
        if missing_cells:
            raise ResearchPlanError(
                f"Query action {action_id} references missing coverage cells: "
                f"{', '.join(sorted(missing_cells))}"
            )
        action_constraints = action.get("hard_constraints")
        if not isinstance(action_constraints, Mapping):
            raise ResearchPlanError(
                f"Query action {action_id} hard_constraints must be an object."
            )
        if dict(action_constraints) != dict(hard_constraints):
            raise ResearchPlanError(
                f"Query action {action_id} does not preserve plan hard constraints."
            )
        request_budget = action.get("request_budget")
        if not isinstance(request_budget, Mapping):
            raise ResearchPlanError(
                f"Query action {action_id} request_budget must be an object."
            )
        if request_budget.get("requests") != 1:
            raise ResearchPlanError(
                f"Query action {action_id} must consume exactly one request."
            )
        if not isinstance(request_budget.get("top_k"), int) or request_budget["top_k"] < 1:
            raise ResearchPlanError(
                f"Query action {action_id} top_k must be a positive integer."
            )
        if not isinstance(action.get("depends_on"), list):
            raise ResearchPlanError(f"Query action {action_id} depends_on must be an array.")
        if not isinstance(action.get("executions"), list):
            raise ResearchPlanError(f"Query action {action_id} executions must be an array.")
        if "coverage_assessments" in action and not isinstance(
            action.get("coverage_assessments"), list
        ):
            raise ResearchPlanError(
                f"Query action {action_id} coverage_assessments must be an array."
            )

    for action in actions:
        missing_dependencies = set(str(value) for value in action["depends_on"]) - action_ids
        if missing_dependencies:
            raise ResearchPlanError(
                f"Query action {action['action_id']} references missing dependencies: "
                f"{', '.join(sorted(missing_dependencies))}"
            )
        if action["action_id"] in action["depends_on"]:
            raise ResearchPlanError(
                f"Query action {action['action_id']} depends on itself."
            )
    for cell in cells:
        linked_actions = cell.get("action_ids")
        if not isinstance(linked_actions, list) or not linked_actions:
            raise ResearchPlanError(
                f"Coverage cell {cell['cell_id']} must reference a query action."
            )
        missing_actions = set(str(value) for value in linked_actions) - action_ids
        if missing_actions:
            raise ResearchPlanError(
                f"Coverage cell {cell['cell_id']} references missing actions: "
                f"{', '.join(sorted(missing_actions))}"
            )
        for action_id in linked_actions:
            action = next(item for item in actions if item["action_id"] == action_id)
            if cell["cell_id"] not in action["coverage_cell_ids"]:
                raise ResearchPlanError(
                    f"Coverage cell {cell['cell_id']} and action {action_id} disagree."
                )
    _validate_dependency_graph(actions)
    execution_count = sum(len(action["executions"]) for action in actions)
    if execution_count != budget["used_requests"]:
        raise ResearchPlanError(
            "Research plan used_requests does not match recorded executions."
        )
    workflow_profile = plan.get("workflow_profile")
    if workflow_profile is not None:
        try:
            validate_workspace_workflow_profile(workflow_profile)
        except WorkflowProfileError as exc:
            raise ResearchPlanError(str(exc)) from exc
        for field in ("workspace_id", "branch_id", "plan_id"):
            if workflow_profile[field] != plan[field]:
                raise ResearchPlanError(
                    f"Workflow profile {field} does not match research plan."
                )
        for action in actions:
            if action.get("workflow_stage") not in {
                "base_coverage",
                "verification",
            }:
                raise ResearchPlanError(
                    f"Profile action {action['action_id']} has invalid workflow_stage."
                )
            if not isinstance(action.get("stage_order"), int) or action["stage_order"] < 0:
                raise ResearchPlanError(
                    f"Profile action {action['action_id']} has invalid stage_order."
                )


class ResearchPlanStore:
    def __init__(self, workspace_store: WorkspaceStore):
        self.workspace_store = workspace_store

    def create_deterministic(
        self,
        workspace_id: str,
        *,
        branch_id: Optional[str] = None,
        depth: str = "standard",
        max_requests: int = 6,
        default_top_k: int = 5,
        replace: bool = False,
    ) -> Dict[str, Any]:
        if depth not in DEPTHS:
            raise ResearchPlanError(f"Unsupported research depth: {depth}")
        if max_requests < 1:
            raise ResearchPlanError("max_requests must be at least 1.")
        if default_top_k < 1:
            raise ResearchPlanError("default_top_k must be at least 1.")
        workspace = self.workspace_store.load(workspace_id)
        selected_branch_id = branch_id or str(workspace["current_branch_id"])
        if selected_branch_id not in workspace["branches"]:
            raise ResearchPlanError(f"Workspace branch not found: {selected_branch_id}")
        path = self._plan_path(workspace_id)
        if path.exists() and not replace:
            raise ResearchPlanError(
                f"Research plan already exists for {workspace_id}; use --replace to create a new revision."
            )

        branch = workspace["branches"][selected_branch_id]
        constraints = deepcopy(branch.get("constraints") or {})
        scope = _build_scope(workspace["goal"], constraints, depth)
        cell_specs = _coverage_cell_specs(scope)
        selected_specs = cell_specs[:max_requests]
        cells: List[Dict[str, Any]] = []
        actions: List[Dict[str, Any]] = []
        for index, (kind, label, purpose, focus, endpoint) in enumerate(
            selected_specs, start=1
        ):
            cell_id = f"CELL-{index:04d}"
            action_id = f"QA-{index:04d}"
            cells.append(
                {
                    "cell_id": cell_id,
                    "kind": kind,
                    "label": label,
                    "required": True,
                    "status": "unfilled",
                    "action_ids": [action_id],
                }
            )
            actions.append(
                _new_action(
                    action_id=action_id,
                    purpose=purpose,
                    query=_build_query(workspace["goal"], focus, constraints),
                    endpoint=endpoint,
                    coverage_cell_ids=[cell_id],
                    top_k=default_top_k,
                    hard_constraints=constraints,
                    created_by="deterministic_planner",
                )
            )
        now = utc_now_iso()
        previous_revision = 0
        if path.exists():
            previous_revision = int(self.load(workspace_id).get("revision") or 0)
        plan = {
            "schema_version": RESEARCH_PLAN_SCHEMA_VERSION,
            "plan_id": new_plan_id(),
            "workspace_id": workspace_id,
            "branch_id": selected_branch_id,
            "goal": workspace["goal"],
            "status": "active",
            "revision": previous_revision + 1,
            "created_at": now,
            "updated_at": now,
            "planner": {
                "kind": "deterministic",
                "version": PLANNER_VERSION,
                "model_used": False,
            },
            "scope": scope,
            "budget": {
                "max_requests": max_requests,
                "default_top_k": default_top_k,
                "used_requests": 0,
            },
            "coverage_cells": cells,
            "actions": actions,
        }
        self._save(workspace_id, plan, event_type="research_plan_created")
        return plan

    def create_profiled(
        self,
        workspace_id: str,
        *,
        skill_id: str,
        workflow_mode: str,
        branch_id: Optional[str] = None,
        max_requests: Optional[int] = None,
        replace: bool = False,
        goal: Optional[str] = None,
    ) -> Dict[str, Any]:
        manifests = load_skill_manifests()
        manifest = manifests.get(skill_id)
        if manifest is None:
            raise ResearchPlanError(f"OceanGraph Skill not found: {skill_id}")
        if manifest["implementation_status"] != "available":
            raise ResearchPlanError(f"Skill implementation is not available: {skill_id}")
        if "research_plan" not in manifest["required_capabilities"]["all"]:
            raise ResearchPlanError(
                f"Skill does not use a Workspace ResearchPlan: {skill_id}"
            )
        try:
            profile = resolve_workflow_profile(
                skill_id, workflow_mode, max_requests=max_requests
            )
        except WorkflowProfileError as exc:
            raise ResearchPlanError(str(exc)) from exc
        if profile["effective_max_requests"] < 1:
            raise ResearchPlanError("Profile-driven plans require at least one request.")

        workspace = self.workspace_store.load(workspace_id)
        selected_branch_id = branch_id or str(workspace["current_branch_id"])
        if selected_branch_id not in workspace["branches"]:
            raise ResearchPlanError(f"Workspace branch not found: {selected_branch_id}")
        path = self._plan_path(workspace_id)
        if path.exists() and not replace:
            raise ResearchPlanError(
                f"Research plan already exists for {workspace_id}; use --replace to create a new revision."
            )
        if path.exists() and self._checkpoint_path(workspace_id).exists():
            raise ResearchPlanError(
                "Do not replace a plan with retrieval state; use workspace plan upgrade."
            )

        branch = workspace["branches"][selected_branch_id]
        constraints = deepcopy(branch.get("constraints") or {})
        selected_goal = str(goal).strip() if goal is not None else workspace["goal"]
        scope = _build_scope(selected_goal, constraints, _MODE_DEPTH[workflow_mode])
        now = utc_now_iso()
        previous_revision = 0
        if path.exists():
            previous_revision = int(self.load(workspace_id).get("revision") or 0)
        plan: Dict[str, Any] = {
            "schema_version": RESEARCH_PLAN_SCHEMA_VERSION,
            "plan_id": new_plan_id(),
            "workspace_id": workspace_id,
            "branch_id": selected_branch_id,
            "goal": selected_goal,
            "status": "active",
            "revision": previous_revision + 1,
            "created_at": now,
            "updated_at": now,
            "planner": {
                "kind": "deterministic",
                "version": PLANNER_VERSION,
                "model_used": False,
            },
            "scope": scope,
            "budget": {
                "max_requests": int(profile["effective_max_requests"]),
                "default_top_k": int(profile["default_top_k"]),
                "used_requests": 0,
            },
            "coverage_cells": [],
            "actions": [],
        }
        applicable_specs = _profile_coverage_specs(
            scope, profile["base_coverage_order"], review_roles=skill_id == "ocean-literature-review"
        )
        _append_base_profile_actions(plan, applicable_specs, profile, profile_revision=1)
        _append_verification_profile_actions(plan, profile, profile_revision=1)
        plan["workflow_profile"] = _build_workspace_workflow_profile(
            plan,
            profile,
            profile_revision=1,
            applicable_specs=applicable_specs,
            history=[
                {
                    "event": "created",
                    "from_mode": None,
                    "to_mode": workflow_mode,
                    "profile_revision": 1,
                    "effective_max_requests": int(profile["effective_max_requests"]),
                    "timestamp": now,
                }
            ],
        )
        self._save(
            workspace_id,
            plan,
            event_type="research_plan_profile_created",
            event_data={
                "skill_id": skill_id,
                "workflow_mode": workflow_mode,
                "profile_revision": 1,
            },
        )
        return plan

    def upgrade_profile(
        self,
        workspace_id: str,
        *,
        workflow_mode: str,
        max_requests: Optional[int] = None,
    ) -> Dict[str, Any]:
        if workflow_mode not in WORKFLOW_MODES:
            raise ResearchPlanError("workflow_mode must be flash, standard, or full.")
        plan = self.load(workspace_id)
        current = plan.get("workflow_profile")
        if not isinstance(current, Mapping):
            raise ResearchPlanError("Legacy manual plans cannot be upgraded as workflow profiles.")
        old_mode = str(current["effective_mode"])
        if _MODE_RANK[workflow_mode] <= _MODE_RANK[old_mode]:
            raise ResearchPlanError(
                f"Workflow profile upgrade must increase depth: {old_mode} -> {workflow_mode}."
            )
        workspace = self.workspace_store.load(workspace_id)
        branch = workspace["branches"].get(plan["branch_id"])
        if branch is None or dict(branch.get("constraints") or {}) != dict(
            plan["scope"]["hard_constraints"]
        ):
            raise ResearchPlanError(
                "Workspace branch or hard constraints changed after plan creation."
            )
        skill_id = str(current["skill_id"])
        manifest = load_skill_manifests().get(skill_id)
        if manifest is None or manifest["implementation_status"] != "available":
            raise ResearchPlanError(f"Skill implementation is not available: {skill_id}")
        try:
            profile = resolve_workflow_profile(
                skill_id, workflow_mode, max_requests=max_requests
            )
        except WorkflowProfileError as exc:
            raise ResearchPlanError(str(exc)) from exc
        effective_max = int(profile["effective_max_requests"])
        used_requests = int(plan["budget"]["used_requests"])
        if effective_max <= used_requests:
            raise ResearchPlanError(
                "Upgrade request budget must exceed already used requests."
            )
        if effective_max < len(plan["actions"]):
            raise ResearchPlanError(
                "Upgrade request budget is smaller than the existing action set."
            )

        profile_revision = int(current["profile_revision"]) + 1
        plan["scope"]["depth"] = _MODE_DEPTH[workflow_mode]
        plan["budget"]["max_requests"] = effective_max
        plan["budget"]["default_top_k"] = int(profile["default_top_k"])
        changed_top_k: List[Dict[str, Any]] = []
        for action in plan["actions"]:
            if action["status"] == "planned" and action.get("workflow_stage") == "base_coverage":
                old_top_k = int(action["request_budget"]["top_k"])
                new_top_k = int(profile["default_top_k"])
                if old_top_k != new_top_k:
                    action["request_budget"]["top_k"] = new_top_k
                    changed_top_k.append(
                        {"action_id": action["action_id"], "old": old_top_k, "new": new_top_k}
                    )

        applicable_specs = _profile_coverage_specs(
            plan["scope"], profile["base_coverage_order"], review_roles=skill_id == "ocean-literature-review"
        )
        _append_base_profile_actions(
            plan, applicable_specs, profile, profile_revision=profile_revision
        )
        _append_verification_profile_actions(
            plan, profile, profile_revision=profile_revision
        )
        history = deepcopy(list(current["history"]))
        history.append(
            {
                "event": "upgraded",
                "from_mode": old_mode,
                "to_mode": workflow_mode,
                "profile_revision": profile_revision,
                "effective_max_requests": effective_max,
                "timestamp": utc_now_iso(),
            }
        )
        plan["workflow_profile"] = _build_workspace_workflow_profile(
            plan,
            profile,
            profile_revision=profile_revision,
            applicable_specs=applicable_specs,
            history=history,
        )
        self._touch(plan)
        self._save(
            workspace_id,
            plan,
            event_type="research_plan_profile_upgraded",
            event_data={
                "skill_id": skill_id,
                "from_mode": old_mode,
                "to_mode": workflow_mode,
                "profile_revision": profile_revision,
                "changed_top_k": changed_top_k,
            },
        )
        return plan

    def load(self, workspace_id: str) -> Dict[str, Any]:
        self.workspace_store.load(workspace_id)
        path = self._plan_path(workspace_id)
        if not path.exists():
            raise FileNotFoundError(f"Research plan not found for workspace: {workspace_id}")
        plan = _read_json(path)
        validate_research_plan(plan)
        if plan.get("workspace_id") != workspace_id:
            raise ResearchPlanError(
                f"Research plan workspace mismatch: expected {workspace_id}."
            )
        return plan

    def set_action_enabled(
        self, workspace_id: str, action_id: str, *, enabled: bool
    ) -> Dict[str, Any]:
        plan = self.load(workspace_id)
        if "workflow_profile" in plan:
            raise ResearchPlanError(
                "Profile-driven actions cannot be manually enabled or disabled."
            )
        action = _find_action(plan, action_id)
        if action["status"] == "completed":
            raise ResearchPlanError(f"Completed action cannot be disabled: {action_id}")
        action["enabled"] = enabled
        action["status"] = "planned" if enabled else "disabled"
        self._touch(plan)
        self._save(
            workspace_id,
            plan,
            event_type="research_plan_action_enabled" if enabled else "research_plan_action_disabled",
            event_data={"action_id": action_id},
        )
        return deepcopy(action)

    def disable_satisfied_verifications(self, workspace_id: str) -> List[str]:
        plan = self.load(workspace_id)
        if "workflow_profile" not in plan:
            return []
        cells = {cell["cell_id"]: cell for cell in plan["coverage_cells"]}
        disabled: List[str] = []
        for action in plan["actions"]:
            if action.get("workflow_stage") != "verification":
                continue
            if not action["enabled"] or action["status"] != "planned":
                continue
            target_cells = [cells[cell_id] for cell_id in action["coverage_cell_ids"]]
            if target_cells and all(cell["status"] == "covered" for cell in target_cells):
                action["enabled"] = False
                action["status"] = "disabled"
                action["skip_reason"] = "coverage_already_satisfied"
                disabled.append(str(action["action_id"]))
        if disabled:
            profile = plan["workflow_profile"]
            existing_skips = profile["skipped_or_compressed_stages"]
            recorded = {
                str(item.get("action_id"))
                for item in existing_skips
                if item.get("reason") == "coverage_already_satisfied"
            }
            for action_id in disabled:
                if action_id not in recorded:
                    existing_skips.append(
                        {
                            "stage": "verification",
                            "action_id": action_id,
                            "reason": "coverage_already_satisfied",
                        }
                    )
            self._touch(plan)
            self._save(
                workspace_id,
                plan,
                event_type="research_plan_verifications_skipped",
                event_data={
                    "action_ids": disabled,
                    "reason": "coverage_already_satisfied",
                },
            )
        return disabled

    def add_action(
        self,
        workspace_id: str,
        *,
        purpose: str,
        query: str,
        endpoint: str,
        coverage_label: str,
        top_k: Optional[int] = None,
        depends_on: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        plan = self.load(workspace_id)
        if "workflow_profile" in plan:
            raise ResearchPlanError(
                "Profile-driven plans cannot accept manual actions."
            )
        purpose = str(purpose).strip()
        query = str(query).strip()
        coverage_label = str(coverage_label).strip()
        if not purpose or not query or not coverage_label:
            raise ResearchPlanError("purpose, query, and coverage_label must not be empty.")
        if endpoint not in ENDPOINTS:
            raise ResearchPlanError(f"Unsupported endpoint: {endpoint}")
        action_id = _next_identifier(plan["actions"], "action_id", "QA")
        cell_id = _next_identifier(plan["coverage_cells"], "cell_id", "CELL")
        dependencies = [str(value) for value in (depends_on or [])]
        for dependency in dependencies:
            _find_action(plan, dependency)
        cell = {
            "cell_id": cell_id,
            "kind": "user_defined",
            "label": coverage_label,
            "required": True,
            "status": "unfilled",
            "action_ids": [action_id],
        }
        action = _new_action(
            action_id=action_id,
            purpose=purpose,
            query=_build_query(query, "", plan["scope"]["hard_constraints"]),
            endpoint=endpoint,
            coverage_cell_ids=[cell_id],
            top_k=top_k or int(plan["budget"]["default_top_k"]),
            hard_constraints=plan["scope"]["hard_constraints"],
            created_by="user",
            depends_on=dependencies,
        )
        plan["coverage_cells"].append(cell)
        plan["actions"].append(action)
        self._touch(plan)
        self._save(
            workspace_id,
            plan,
            event_type="research_plan_action_added",
            event_data={"action_id": action_id, "cell_id": cell_id},
        )
        return deepcopy(action)

    def edit_action(
        self,
        workspace_id: str,
        action_id: str,
        *,
        purpose: Optional[str] = None,
        query: Optional[str] = None,
        endpoint: Optional[str] = None,
        top_k: Optional[int] = None,
        depends_on: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        plan = self.load(workspace_id)
        if "workflow_profile" in plan:
            raise ResearchPlanError(
                "Profile-driven actions cannot be manually edited."
            )
        action = _find_action(plan, action_id)
        if action["status"] == "completed":
            raise ResearchPlanError(f"Completed action cannot be edited: {action_id}")
        if purpose is not None:
            if not purpose.strip():
                raise ResearchPlanError("Action purpose must not be empty.")
            action["purpose"] = purpose.strip()
        if query is not None:
            if not query.strip():
                raise ResearchPlanError("Action query must not be empty.")
            action["query"] = _build_query(
                query, "", plan["scope"]["hard_constraints"]
            )
        if endpoint is not None:
            if endpoint not in ENDPOINTS:
                raise ResearchPlanError(f"Unsupported endpoint: {endpoint}")
            action["endpoint"] = endpoint
        if top_k is not None:
            if top_k < 1:
                raise ResearchPlanError("Action top_k must be at least 1.")
            action["request_budget"]["top_k"] = top_k
        if depends_on is not None:
            dependencies = [str(value) for value in depends_on]
            for dependency in dependencies:
                _find_action(plan, dependency)
            action["depends_on"] = dependencies
        self._touch(plan)
        self._save(
            workspace_id,
            plan,
            event_type="research_plan_action_edited",
            event_data={"action_id": action_id},
        )
        return deepcopy(action)

    def adapt_action_query(self, workspace_id: str, action_id: str, *, query: str, reason: str) -> Dict[str, Any]:
        """Rewrite one unexecuted query, preserving its role, scope and request budget."""
        plan, action = self.prepare_action(workspace_id, action_id)
        if action.get("executions") or action["status"] != "planned":
            raise ResearchPlanError("Only an unexecuted planned action may be adapted.")
        actual = _find_action(plan, action_id)
        old_query = actual["query"]
        actual["query"] = _build_query(query, "", plan["scope"]["hard_constraints"])
        self._touch(plan)
        self._save(workspace_id, plan, event_type="research_plan_query_adapted",
                   event_data={"action_id": action_id, "original_query": old_query,
                               "actual_query": actual["query"], "reason": reason})
        return deepcopy(actual)

    def prepare_action(self, workspace_id: str, action_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        plan = self.load(workspace_id)
        action = _find_action(plan, action_id)
        workspace = self.workspace_store.load(workspace_id)
        branch = workspace["branches"].get(plan["branch_id"])
        if branch is None:
            raise ResearchPlanError(
                f"Research plan branch no longer exists: {plan['branch_id']}"
            )
        if dict(branch.get("constraints") or {}) != dict(
            plan["scope"]["hard_constraints"]
        ):
            raise ResearchPlanError(
                "Workspace branch constraints changed after plan creation; create a new plan revision."
            )
        if not action["enabled"] or action["status"] == "disabled":
            raise ResearchPlanError(f"Query action is disabled: {action_id}")
        if action["status"] == "completed":
            raise ResearchPlanError(f"Query action is already completed: {action_id}")
        if plan["budget"]["used_requests"] >= plan["budget"]["max_requests"]:
            raise ResearchPlanError("Research plan request budget is exhausted.")
        for dependency_id in action["depends_on"]:
            dependency = _find_action(plan, dependency_id)
            if dependency["status"] != "completed":
                raise ResearchPlanError(
                    f"Query action dependency is not completed: {dependency_id}"
                )
        return deepcopy(plan), deepcopy(action)

    def record_execution(
        self,
        workspace_id: str,
        action_id: str,
        *,
        run_id: str,
        status: str,
        query: str,
        endpoint: str,
        evidence_count: int,
    ) -> Dict[str, Any]:
        plan = self.load(workspace_id)
        action = _find_action(plan, action_id)
        if any(item.get("run_id") == run_id for item in action["executions"]):
            raise ResearchPlanError(
                f"Run is already recorded for query action {action_id}: {run_id}"
            )
        execution = {
            "run_id": run_id,
            "status": status,
            "actual_query": query,
            "actual_endpoint": endpoint,
            "evidence_count": int(evidence_count),
            "created_at": utc_now_iso(),
        }
        action["executions"].append(execution)
        if status == "success":
            action["status"] = "completed"
        elif status == "partial":
            action["status"] = "partial"
        else:
            action["status"] = "failed"
        plan["budget"]["used_requests"] += 1
        for cell_id in action["coverage_cell_ids"]:
            cell = _find_cell(plan, cell_id)
            if cell["status"] == "unfilled":
                cell["status"] = "attempted"
        self._touch(plan)
        self._save(
            workspace_id,
            plan,
            event_type="research_plan_action_executed",
            event_data={
                "action_id": action_id,
                "run_id": run_id,
                "status": status,
                "evidence_count": int(evidence_count),
            },
        )
        return deepcopy(action)

    def record_coverage_assessment(
        self,
        workspace_id: str,
        action_id: str,
        *,
        run_id: str,
        cell_results: Mapping[str, Mapping[str, Any]],
        metrics: Mapping[str, Any],
    ) -> Dict[str, Any]:
        plan = self.load(workspace_id)
        action = _find_action(plan, action_id)
        execution_run_ids = {
            str(item.get("run_id")) for item in action.get("executions", [])
        }
        if run_id not in execution_run_ids:
            raise ResearchPlanError(
                f"Coverage assessment run is not recorded for {action_id}: {run_id}"
            )
        assessments = action.setdefault("coverage_assessments", [])
        for existing in assessments:
            if existing.get("run_id") == run_id:
                return deepcopy(existing)
        target_cells = set(action["coverage_cell_ids"])
        result_cells = set(str(value) for value in cell_results)
        if result_cells != target_cells:
            raise ResearchPlanError(
                f"Coverage assessment cells do not match action {action_id}."
            )
        now = utc_now_iso()
        normalized_results: Dict[str, Dict[str, Any]] = {}
        for cell_id in sorted(target_cells):
            result = deepcopy(dict(cell_results[cell_id]))
            if not isinstance(result.get("covered"), bool):
                raise ResearchPlanError(
                    f"Coverage result for {cell_id} must contain boolean covered."
                )
            result.setdefault("reason", "")
            normalized_results[cell_id] = result
            cell = _find_cell(plan, cell_id)
            if result["covered"]:
                cell["status"] = "covered"
            elif cell["status"] == "unfilled":
                cell["status"] = "attempted"
            cell.setdefault("assessments", []).append(
                {
                    "run_id": run_id,
                    "covered": result["covered"],
                    "reason": result["reason"],
                    "created_at": now,
                }
            )
        assessment = {
            "run_id": run_id,
            "created_at": now,
            "cells": normalized_results,
            "metrics": deepcopy(dict(metrics)),
        }
        assessments.append(assessment)
        self._touch(plan)
        self._save(
            workspace_id,
            plan,
            event_type="research_plan_coverage_assessed",
            event_data={
                "action_id": action_id,
                "run_id": run_id,
                "covered_cell_ids": [
                    cell_id
                    for cell_id, result in normalized_results.items()
                    if result["covered"]
                ],
            },
        )
        return deepcopy(assessment)

    def render(self, workspace_id: str) -> str:
        plan = self.load(workspace_id)
        scope = plan["scope"]
        lines = [
            f"Research plan: {plan['plan_id']}",
            f"Workspace: {plan['workspace_id']}",
            f"Branch: {plan['branch_id']}",
            f"Goal: {plan['goal']}",
            f"Depth: {scope['depth']}",
            (
                "Budget: "
                f"{plan['budget']['used_requests']}/{plan['budget']['max_requests']} requests; "
                f"default top-k={plan['budget']['default_top_k']}"
            ),
            "Hard constraints: "
            + json.dumps(scope["hard_constraints"], ensure_ascii=False, sort_keys=True),
            "Actions:",
        ]
        if "workflow_profile" in plan:
            profile = plan["workflow_profile"]
            lines.insert(
                5,
                (
                    "Workflow: "
                    f"{profile['effective_mode']} skill={profile['skill_id']} "
                    f"profile-revision={profile['profile_revision']}"
                ),
            )
        cells = {cell["cell_id"]: cell for cell in plan["coverage_cells"]}
        for action in plan["actions"]:
            labels = [cells[cell_id]["label"] for cell_id in action["coverage_cell_ids"]]
            lines.extend(
                [
                    (
                        f"- {action['action_id']} [{action['status']}] "
                        f"endpoint={action['endpoint']} top-k={action['request_budget']['top_k']}"
                        + (
                            f" stage={action['workflow_stage']}"
                            if action.get("workflow_stage")
                            else ""
                        )
                    ),
                    f"  purpose: {action['purpose']}",
                    f"  coverage: {'; '.join(labels)}",
                    f"  query: {action['query']}",
                ]
            )
        return "\n".join(lines) + "\n"

    def _touch(self, plan: Dict[str, Any]) -> None:
        plan["revision"] = int(plan["revision"]) + 1
        plan["updated_at"] = utc_now_iso()

    def _save(
        self,
        workspace_id: str,
        plan: Dict[str, Any],
        *,
        event_type: str,
        event_data: Optional[Mapping[str, Any]] = None,
    ) -> None:
        validate_research_plan(plan)
        followups = _followup_projection(plan)
        _write_json(self._plan_path(workspace_id), plan)
        _write_json(self._followup_path(workspace_id), followups)
        artifacts = {
            "research_plan": PLAN_FILENAME,
            "followup_queries": FOLLOWUP_FILENAME,
        }
        if "workflow_profile" in plan:
            _write_json(
                self._workflow_profile_path(workspace_id), plan["workflow_profile"]
            )
            artifacts["workflow_profile"] = WORKFLOW_PROFILE_FILENAME
        self.workspace_store.register_artifacts(
            workspace_id,
            artifacts,
        )
        self.workspace_store.append_event(
            workspace_id,
            event_type,
            {
                "plan_id": plan["plan_id"],
                "revision": plan["revision"],
                **deepcopy(dict(event_data or {})),
            },
        )

    def _plan_path(self, workspace_id: str) -> Path:
        return self.workspace_store.workspace_dir(workspace_id) / PLAN_FILENAME

    def _followup_path(self, workspace_id: str) -> Path:
        return self.workspace_store.workspace_dir(workspace_id) / FOLLOWUP_FILENAME

    def _workflow_profile_path(self, workspace_id: str) -> Path:
        return self.workspace_store.workspace_dir(workspace_id) / WORKFLOW_PROFILE_FILENAME

    def _checkpoint_path(self, workspace_id: str) -> Path:
        return self.workspace_store.workspace_dir(workspace_id) / "retrieval-checkpoint.json"


def _build_scope(goal: str, constraints: Mapping[str, Any], depth: str) -> Dict[str, Any]:
    inferred_objects, inferred_relationships = _infer_relation(goal)
    objects = _constraint_values(
        constraints, ("object", "objects", "subject", "species", "ecosystem")
    ) or inferred_objects
    relationships = _constraint_values(
        constraints, ("relationship", "relationships", "relation")
    ) or inferred_relationships
    regions = _constraint_values(constraints, ("region", "regions", "location", "area"))
    variables = _constraint_values(
        constraints, ("variable", "variables", "outcome", "exposure")
    )
    mechanisms = _constraint_values(constraints, ("mechanism", "mechanisms"))
    evidence_types = _constraint_values(
        constraints, ("evidence_type", "evidence_types", "source_type", "types")
    ) or ["papers"]
    exclusions = _constraint_values(
        constraints, ("exclude", "excludes", "exclusion", "exclusions")
    )
    time_scope = _normalize_time_constraints(constraints)
    return {
        "research_objects": objects,
        "relationships": relationships,
        "regions": regions,
        "time": time_scope,
        "depth": depth,
        "variables": variables,
        "mechanisms": mechanisms,
        "evidence_types": evidence_types,
        "exclusions": exclusions,
        "hard_constraints": deepcopy(dict(constraints)),
    }


def _normalize_time_constraints(constraints: Mapping[str, Any]) -> Dict[str, Any]:
    normalized: Dict[str, Any] = {}
    for key in _CANONICAL_TIME_KEYS:
        if key not in constraints:
            continue
        normalized[key] = _normalize_explicit_time_value(key, constraints[key])

    if "time_range" in constraints:
        raw_range = constraints["time_range"]
        parsed_range = _parse_time_scope_value(raw_range, field="time_range", strict=False)
        if parsed_range:
            _merge_time_scope(normalized, parsed_range, source="time_range")
        elif str(raw_range).strip():
            normalized["time_range"] = deepcopy(raw_range)

    if "time_scope" in constraints:
        parsed_scope = _parse_time_scope_value(
            constraints["time_scope"], field="time_scope", strict=True
        )
        _merge_time_scope(normalized, parsed_scope, source="time_scope")

    start_year = normalized.get("start_date")
    end_year = normalized.get("end_date")
    if start_year is not None and end_year is not None and start_year > end_year:
        raise ResearchPlanError(
            "Invalid time scope: start year must not be later than end year."
        )
    return normalized


def _normalize_explicit_time_value(key: str, value: Any) -> int:
    if key in {"start_date", "end_date"}:
        match = re.match(r"^\s*(\d{4})(?:-\d{2}-\d{2})?\s*$", str(value))
    else:
        match = _TIME_YEAR_PATTERN.match(str(value))
    if match is None:
        raise ResearchPlanError(
            f"Invalid {key}: expected a four-digit year"
            + (" or ISO date." if key in {"start_date", "end_date"} else ".")
        )
    return int(match.group(1))


def _parse_time_scope_value(
    value: Any, *, field: str, strict: bool
) -> Dict[str, int]:
    if isinstance(value, Mapping):
        unknown = set(value) - set(_CANONICAL_TIME_KEYS) - {"time_range"}
        if unknown:
            raise ResearchPlanError(
                f"Invalid {field}: unsupported keys {sorted(unknown)}."
            )
        nested_constraints = dict(value)
        if "time_range" in nested_constraints:
            parsed_range = _parse_time_scope_value(
                nested_constraints.pop("time_range"),
                field=f"{field}.time_range",
                strict=True,
            )
        else:
            parsed_range = {}
        result = {
            key: _normalize_explicit_time_value(key, item)
            for key, item in nested_constraints.items()
        }
        _merge_time_scope(result, parsed_range, source=f"{field}.time_range")
        return result

    text = str(value).strip()
    match = _TIME_AFTER_PATTERN.match(text)
    if match:
        return {"after_year": int(match.group(1))}
    match = _TIME_BEFORE_PATTERN.match(text)
    if match:
        return {"before_year": int(match.group(1))}
    match = _TIME_RANGE_PATTERN.match(text)
    if match:
        start_year, end_year = (int(match.group(1)), int(match.group(2)))
        if start_year > end_year:
            raise ResearchPlanError(
                "Invalid time scope: start year must not be later than end year."
            )
        return {"start_date": start_year, "end_date": end_year}
    match = _TIME_YEAR_PATTERN.match(text)
    if match:
        return {"year": int(match.group(1))}
    if strict:
        raise ResearchPlanError(
            f"Invalid {field}: expected 'after YYYY', 'before YYYY', 'YYYY', "
            "'YYYY-YYYY', or an object with structured time keys."
        )
    return {}


def _merge_time_scope(
    target: Dict[str, Any], incoming: Mapping[str, Any], *, source: str
) -> None:
    for key, value in incoming.items():
        if key in target and target[key] != value:
            raise ResearchPlanError(
                f"Conflicting time constraint for {key}: {target[key]} vs {value} "
                f"from {source}."
            )
        target[key] = value


def _coverage_cell_specs(scope: Mapping[str, Any]) -> List[Tuple[str, str, str, str, str]]:
    specs: List[Tuple[str, str, str, str, str]] = [
        (
            "core_relation",
            "Core concepts and relationship",
            "Establish direct evidence for the research question and its central relationship.",
            "core relationship direct evidence",
            "papers",
        ),
        (
            "mechanism",
            "Mechanisms and causal pathways",
            "Find evidence describing mechanisms or pathways behind the relationship.",
            "mechanism pathway process",
            "papers",
        ),
    ]
    if scope.get("regions"):
        specs.append(
            (
                "region",
                f"Regional evidence: {', '.join(scope['regions'])}",
                "Find evidence specific to the required geographic scope.",
                "regional study observations",
                "papers",
            )
        )
    if scope.get("time"):
        specs.append(
            (
                "time",
                "Evidence within the required time scope",
                "Find evidence that satisfies the explicit temporal constraint.",
                "long-term observations time series",
                "papers",
            )
        )
    if any(str(value).lower() in {"news", "events", "event"} for value in scope.get("evidence_types", [])):
        specs.append(
            (
                "event_evidence",
                "Recent event or news evidence",
                "Collect event evidence separately from scientific paper evidence.",
                "recent event reports",
                "events",
            )
        )
    specs.append(
        (
            "conflict",
            "Contrary evidence and boundary conditions",
            "Look for null results, contrary findings, and limits on applicability.",
            "no effect null result contrary evidence boundary conditions",
            "papers",
        )
    )
    return specs


def _profile_coverage_specs(
    scope: Mapping[str, Any], order: Sequence[str], *, review_roles: bool = False
) -> List[Tuple[str, str, str, str, str]]:
    available = {spec[0]: spec for spec in _coverage_cell_specs(scope)}
    if review_roles:
        available.setdefault("region", ("region", "Regional context and study methods",
            "Compare regional studies and their monitoring or experimental methods without inventing a geographic constraint.",
            "regional field observations monitoring methods remote sensing experiment", "papers"))
    available.setdefault(
        "event_evidence",
        (
            "event_evidence",
            "Recent event or news evidence",
            "Collect event evidence separately from scientific paper evidence.",
            "recent event reports",
            "events",
        ),
    )
    return [available[kind] for kind in order if kind in available]


def _append_base_profile_actions(
    plan: Dict[str, Any],
    specs: Sequence[Tuple[str, str, str, str, str]],
    profile: Mapping[str, Any],
    *,
    profile_revision: int,
) -> None:
    existing_kinds = {
        str(cell.get("kind"))
        for cell in plan["coverage_cells"]
        if any(
            action.get("workflow_stage") == "base_coverage"
            and cell["cell_id"] in action.get("coverage_cell_ids", [])
            for action in plan["actions"]
        )
    }
    for kind, label, purpose, focus, endpoint in specs:
        if kind in existing_kinds:
            continue
        if len(plan["actions"]) >= int(profile["effective_max_requests"]):
            break
        cell_id = _next_identifier(plan["coverage_cells"], "cell_id", "CELL")
        action_id = _next_identifier(plan["actions"], "action_id", "QA")
        cell = {
            "cell_id": cell_id,
            "kind": kind,
            "label": label,
            "required": True,
            "status": "unfilled",
            "action_ids": [action_id],
        }
        action = _new_action(
            action_id=action_id,
            purpose=purpose,
            query=_build_query(
                str(plan["goal"]), focus, plan["scope"]["hard_constraints"]
            ),
            endpoint=endpoint,
            coverage_cell_ids=[cell_id],
            top_k=int(profile["default_top_k"]),
            hard_constraints=plan["scope"]["hard_constraints"],
            created_by="workflow_profile",
        )
        action.update(
            {
                "workflow_stage": "base_coverage",
                "stage_order": 0,
                "profile_revision": profile_revision,
            }
        )
        plan["coverage_cells"].append(cell)
        plan["actions"].append(action)
        existing_kinds.add(kind)


def _append_verification_profile_actions(
    plan: Dict[str, Any],
    profile: Mapping[str, Any],
    *,
    profile_revision: int,
) -> None:
    if not profile["enable_verification_stage"]:
        return
    existing_targets = {
        str(action.get("verification_for_action_id"))
        for action in plan["actions"]
        if action.get("workflow_stage") == "verification"
    }
    cells = {cell["cell_id"]: cell for cell in plan["coverage_cells"]}
    base_actions = [
        action
        for action in plan["actions"]
        if action.get("workflow_stage") == "base_coverage"
    ]
    for base_action in base_actions:
        if base_action["action_id"] in existing_targets:
            continue
        if len(plan["actions"]) >= int(profile["effective_max_requests"]):
            break
        cell_id = str(base_action["coverage_cell_ids"][0])
        kind = str(cells[cell_id]["kind"])
        suffix = str(profile["verification_query_suffixes"][kind])
        action_id = _next_identifier(plan["actions"], "action_id", "QA")
        action = _new_action(
            action_id=action_id,
            purpose=f"Verify unresolved coverage for {cells[cell_id]['label']}.",
            query=_build_query(
                str(plan["goal"]),
                suffix,
                plan["scope"]["hard_constraints"],
            ),
            endpoint=str(base_action["endpoint"]),
            coverage_cell_ids=[cell_id],
            top_k=int(profile["default_top_k"]),
            hard_constraints=plan["scope"]["hard_constraints"],
            created_by="workflow_profile_verification",
            depends_on=[str(base_action["action_id"])],
        )
        action.update(
            {
                "workflow_stage": "verification",
                "stage_order": 1,
                "profile_revision": profile_revision,
                "verification_for_action_id": str(base_action["action_id"]),
            }
        )
        plan["actions"].append(action)
        cells[cell_id]["action_ids"].append(action_id)
        existing_targets.add(str(base_action["action_id"]))


def _build_workspace_workflow_profile(
    plan: Mapping[str, Any],
    profile: Mapping[str, Any],
    *,
    profile_revision: int,
    applicable_specs: Sequence[Tuple[str, str, str, str, str]],
    history: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    base_actions = [
        action
        for action in plan["actions"]
        if action.get("workflow_stage") == "base_coverage"
    ]
    verification_actions = [
        action
        for action in plan["actions"]
        if action.get("workflow_stage") == "verification"
    ]
    cells = {cell["cell_id"]: cell for cell in plan["coverage_cells"]}
    represented_kinds = {
        str(cells[action["coverage_cell_ids"][0]]["kind"])
        for action in base_actions
    }
    applicable_kinds = [spec[0] for spec in applicable_specs]
    skipped: List[Dict[str, Any]] = []
    for kind in profile["base_coverage_order"]:
        if kind not in applicable_kinds:
            skipped.append(
                {"stage": "base_coverage", "coverage_kind": kind, "reason": "not_applicable"}
            )
        elif kind not in represented_kinds:
            skipped.append(
                {"stage": "base_coverage", "coverage_kind": kind, "reason": "compressed_by_user_budget"}
            )
    if not profile["enable_verification_stage"]:
        skipped.append(
            {"stage": "verification", "reason": "disabled_by_workflow_mode"}
        )
    elif len(verification_actions) < len(base_actions):
        skipped.append(
            {"stage": "verification", "reason": "compressed_by_request_budget"}
        )
    skipped.extend(
        [
            {"stage": "fulltext", "reason": "not_available"},
            {"stage": "client_model", "reason": "not_available"},
        ]
    )
    return {
        "schema_version": "1.0",
        "profile_version": str(profile["profile_version"]),
        "workspace_id": str(plan["workspace_id"]),
        "branch_id": str(plan["branch_id"]),
        "plan_id": str(plan["plan_id"]),
        "skill_id": str(profile["skill_id"]),
        "requested_mode": str(profile["requested_mode"]),
        "effective_mode": str(profile["effective_mode"]),
        "profile_revision": int(profile_revision),
        "effective_config": {
            "request_ceiling": int(profile["request_ceiling"]),
            "requested_max_requests": profile["requested_max_requests"],
            "effective_max_requests": int(profile["effective_max_requests"]),
            "default_top_k": int(profile["default_top_k"]),
            "max_no_gain_rounds": int(profile["max_no_gain_rounds"]),
            "min_new_documents": int(profile["min_new_documents"]),
            "base_coverage_order": deepcopy(list(profile["base_coverage_order"])),
            "verification_enabled": bool(profile["enable_verification_stage"]),
            "fulltext_document_budget": int(profile["fulltext_document_budget"]),
            "client_model_call_budget": int(profile["client_model_call_budget"]),
        },
        "stages": [
            {
                "stage": "base_coverage",
                "status": "planned",
                "action_ids": [str(action["action_id"]) for action in base_actions],
            },
            {
                "stage": "verification",
                "status": "planned" if profile["enable_verification_stage"] else "skipped",
                "action_ids": [str(action["action_id"]) for action in verification_actions],
            },
            {"stage": "fulltext", "status": "not_available", "action_ids": []},
            {"stage": "client_model", "status": "not_available", "action_ids": []},
        ],
        "skipped_or_compressed_stages": skipped,
        "history": deepcopy([dict(item) for item in history]),
    }


def _build_query(goal: str, focus: str, constraints: Mapping[str, Any]) -> str:
    if focus:
        from .query_strategy import scientific_query
        goal = scientific_query(goal)
    parts = [str(goal).strip(), str(focus).strip()]
    result: List[str] = []
    seen: set[str] = set()
    for part in parts:
        normalized = " ".join(part.split())
        key = normalized.casefold()
        if normalized and key not in seen:
            result.append(normalized)
            seen.add(key)
    query = " ".join(result)
    query_folded = query.casefold()
    for fragment, values in _constraint_fragments(constraints):
        if all(value.casefold() in query_folded for value in values):
            continue
        query = f"{query} {fragment}".strip()
        query_folded = query.casefold()
    return query


def _constraint_fragments(
    constraints: Mapping[str, Any]
) -> List[Tuple[str, List[str]]]:
    fragments: List[Tuple[str, List[str]]] = []
    for key, value in constraints.items():
        if key == "time_scope":
            fragments.extend(_time_scope_query_fragments(value))
            continue
        values = _as_strings(value)
        if not values:
            continue
        label = str(key).replace("_", " ")
        if key == "after_year":
            fragments.append((f"after {' '.join(values)}", values))
        elif key == "before_year":
            fragments.append((f"before {' '.join(values)}", values))
        elif key in {"exclude", "excludes", "exclusion", "exclusions"}:
            continue
        else:
            fragments.append((f"{label} {' '.join(values)}", values))
    return fragments


def _time_scope_query_fragments(value: Any) -> List[Tuple[str, List[str]]]:
    parsed = _parse_time_scope_value(value, field="time_scope", strict=True)
    fragments: List[Tuple[str, List[str]]] = []
    if "after_year" in parsed:
        text = f"after {parsed['after_year']}"
        fragments.append((text, [text]))
    if "before_year" in parsed:
        text = f"before {parsed['before_year']}"
        fragments.append((text, [text]))
    if "year" in parsed:
        text = str(parsed["year"])
        fragments.append((f"publication year {text}", [text]))
    if "start_date" in parsed and "end_date" in parsed:
        start = str(parsed["start_date"])
        end = str(parsed["end_date"])
        fragments.append((f"publication years {start} to {end}", [start, end]))
    else:
        if "start_date" in parsed:
            text = str(parsed["start_date"])
            fragments.append((f"from {text}", [text]))
        if "end_date" in parsed:
            text = str(parsed["end_date"])
            fragments.append((f"through {text}", [text]))
    return fragments


def _infer_relation(goal: str) -> Tuple[List[str], List[str]]:
    match_en = _CONCEPT_PATTERN_EN.match(goal)
    if match_en:
        return [match_en.group(1).strip(), match_en.group(3).strip()], [match_en.group(2).lower()]
    match_zh = _CONCEPT_PATTERN_ZH.match(goal)
    if match_zh:
        return [match_zh.group(1).strip(), match_zh.group(3).strip()], [match_zh.group(2)]
    return [], []


def _constraint_values(constraints: Mapping[str, Any], keys: Iterable[str]) -> List[str]:
    values: List[str] = []
    for key in keys:
        if key in constraints:
            values.extend(_as_strings(constraints[key]))
    return _deduplicate(values)


def _as_strings(value: Any) -> List[str]:
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    if value is None:
        return []
    text = str(value).strip()
    return [text] if text else []


def _deduplicate(values: Iterable[str]) -> List[str]:
    result: List[str] = []
    seen: set[str] = set()
    for value in values:
        key = value.casefold()
        if key not in seen:
            result.append(value)
            seen.add(key)
    return result


def _new_action(
    *,
    action_id: str,
    purpose: str,
    query: str,
    endpoint: str,
    coverage_cell_ids: Sequence[str],
    top_k: int,
    hard_constraints: Mapping[str, Any],
    created_by: str,
    depends_on: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    return {
        "action_id": action_id,
        "enabled": True,
        "status": "planned",
        "purpose": purpose,
        "query": query,
        "endpoint": endpoint,
        "coverage_cell_ids": list(coverage_cell_ids),
        "request_budget": {"requests": 1, "top_k": int(top_k)},
        "depends_on": list(depends_on or []),
        "hard_constraints": deepcopy(dict(hard_constraints)),
        "created_by": created_by,
        "executions": [],
        "coverage_assessments": [],
    }


def _find_action(plan: Mapping[str, Any], action_id: str) -> Dict[str, Any]:
    for action in plan.get("actions", []):
        if action.get("action_id") == action_id:
            return action
    raise ResearchPlanError(f"Query action not found: {action_id}")


def _find_cell(plan: Mapping[str, Any], cell_id: str) -> Dict[str, Any]:
    for cell in plan.get("coverage_cells", []):
        if cell.get("cell_id") == cell_id:
            return cell
    raise ResearchPlanError(f"Coverage cell not found: {cell_id}")


def _next_identifier(items: Sequence[Mapping[str, Any]], field: str, prefix: str) -> str:
    numbers: List[int] = []
    for item in items:
        value = str(item.get(field) or "")
        match = re.fullmatch(rf"{re.escape(prefix)}-(\d+)", value)
        if match:
            numbers.append(int(match.group(1)))
    return f"{prefix}-{(max(numbers, default=0) + 1):04d}"


def _validate_dependency_graph(actions: Sequence[Mapping[str, Any]]) -> None:
    dependencies = {
        str(action["action_id"]): [str(value) for value in action["depends_on"]]
        for action in actions
    }
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(action_id: str) -> None:
        if action_id in visited:
            return
        if action_id in visiting:
            raise ResearchPlanError(
                f"Research plan contains a dependency cycle at: {action_id}"
            )
        visiting.add(action_id)
        for dependency_id in dependencies[action_id]:
            visit(dependency_id)
        visiting.remove(action_id)
        visited.add(action_id)

    for action_id in dependencies:
        visit(action_id)


def _followup_projection(plan: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "schema_version": FOLLOWUP_QUERIES_SCHEMA_VERSION,
        "plan_id": plan["plan_id"],
        "workspace_id": plan["workspace_id"],
        "branch_id": plan["branch_id"],
        "revision": plan["revision"],
        "updated_at": plan["updated_at"],
        "queries": [
            {
                key: deepcopy(action[key])
                for key in (
                    "action_id",
                    "enabled",
                    "status",
                    "purpose",
                    "query",
                    "endpoint",
                    "coverage_cell_ids",
                    "request_budget",
                    "depends_on",
                    "hard_constraints",
                    "workflow_stage",
                    "stage_order",
                    "profile_revision",
                    "verification_for_action_id",
                    "skip_reason",
                )
                if key in action
            }
            for action in plan["actions"]
        ],
    }


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ResearchPlanError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ResearchPlanError(f"Expected JSON object in {path}.")
    return value


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
