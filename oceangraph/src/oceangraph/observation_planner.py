from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

from .dataset_catalog import load_catalog
from .hypothesis_generator import assess_data_feasibility
from .workspace import WorkspaceStore


SCHEMA_VERSION = "1.0"
PLAN_FILE = "observation-plan.json"
MAPPING_FILE = "variable-mapping.json"
REPORT_FILE = "report-observation-plan.md"


class ObservationPlannerError(ValueError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def build_observation_plan(
    *,
    store: WorkspaceStore,
    workspace_id: str,
    card_id: Optional[str] = None,
    plan_id: Optional[str] = None,
    created_at: Optional[str] = None,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    cards_artifact, cards_path = _load_latest_cards(store, workspace_id)
    card = _select_card(cards_artifact.get("cards") or [], card_id)
    catalog = load_catalog()
    observables = deepcopy(list(card.get("required_observables") or []))
    if len(observables) < 2:
        raise ObservationPlannerError("Hypothesis Card requires at least two observables.")
    feasibility = assess_data_feasibility(observables, catalog)
    variables = [_variable_plan(item, feasibility, catalog) for item in observables]
    existing = [
        {"observable": item["observable"], "dataset_ids": item["dataset_ids"], "coverage": item["coverage"], "limitations": item["limitations"]}
        for item in variables if item["availability"] in {"existing", "partial"}
    ]
    missing = [
        {"observable": item["observable"], "role": item["role"], "required_depth_m": item["required_depth_m"], "recommendation": item["new_observation"]}
        for item in variables if item["availability"] in {"partial", "missing"}
    ]
    gap_map = _load_optional_gap_map(store, workspace_id)
    scope = _scope_from_gap_map(gap_map, card)
    now = created_at or utc_now_iso()
    identity = {
        "workspace_id": workspace_id,
        "card_id": card["card_id"],
        "generation_id": cards_artifact["generation_id"],
        "catalog_version": catalog["catalog_version"],
        "variables": variables,
        "scope": scope,
    }
    selected_id = plan_id or f"OPLAN-{_digest(identity)[:20]}"
    status = "draft_review_required"
    plan = {
        "schema_version": SCHEMA_VERSION,
        "plan_id": selected_id,
        "workspace_id": workspace_id,
        "status": status,
        "hypothesis": {
            "generation_id": cards_artifact["generation_id"],
            "card_id": card["card_id"],
            "statement": card["statement"],
            "prediction": card["testable_prediction"],
            "disconfirmation_condition": card["disconfirmation_condition"],
        },
        "scope": scope,
        "variables": variables,
        "existing_data": existing,
        "new_observations": missing,
        "minimum_plan": {
            "objective": card["minimum_test"],
            "steps": _minimum_steps(variables),
            "comparison": "Evaluate the stated prediction and disconfirmation condition without upgrading association to causality.",
        },
        "enhanced_plan": {
            "steps": [
                "Co-locate predictor, outcome, and covariate observations in space and time.",
                "Add independent sites or periods for replication.",
                "Record quality control, missingness, units, depth, and sampling effort before analysis.",
            ]
        },
        "analysis_draft": {
            "predictors": [item["observable"] for item in variables if item["role"] == "predictor"],
            "outcomes": [item["observable"] for item in variables if item["role"] == "outcome"],
            "covariates": [item["observable"] for item in variables if item["role"] == "covariate"],
            "baseline": "Define a comparison period or control condition before execution.",
            "method": "Use a preregistered descriptive or inferential method appropriate to the final sampling design; expert confirmation required.",
        },
        "risks": _risks(variables, scope),
        "approvals": [
            "Scientific design and statistical review",
            "Field safety, permits, ethics, and local access when new observations are collected",
            "Budget, instrument, calibration, and deployment approval",
        ],
        "provenance": {
            "hypothesis_cards": str(cards_path),
            "gap_map_id": gap_map.get("gap_map_id") if gap_map else None,
            "catalog_id": catalog["catalog_id"],
            "catalog_version": catalog["catalog_version"],
            "method": "deterministic_v1",
            "api_calls": 0,
            "model_calls": 0,
        },
        "created_at": now,
    }
    mapping = {
        "schema_version": SCHEMA_VERSION,
        "plan_id": selected_id,
        "workspace_id": workspace_id,
        "card_id": card["card_id"],
        "variables": variables,
        "created_at": now,
    }
    validate_observation_plan(plan, mapping)
    return plan, mapping


def run_observation_planner(**kwargs: Any) -> tuple[Dict[str, Any], Dict[str, Any], Path]:
    store = kwargs["store"]
    workspace_id = kwargs["workspace_id"]
    plan, mapping = build_observation_plan(**kwargs)
    relative = Path("observation-plans") / plan["plan_id"]
    output = store.workspace_dir(workspace_id) / relative
    if output.exists():
        raise ObservationPlannerError(f"Refusing to overwrite observation plan: {plan['plan_id']}")
    output.mkdir(parents=True)
    _write_json(output / PLAN_FILE, plan)
    _write_json(output / MAPPING_FILE, mapping)
    (output / REPORT_FILE).write_text(render_report(plan), encoding="utf-8")
    store.register_artifacts(workspace_id, {"latest_observation_plan": str(relative / PLAN_FILE), "latest_observation_variable_mapping": str(relative / MAPPING_FILE), "latest_observation_plan_report": str(relative / REPORT_FILE)})
    store.append_event(workspace_id, "observation_plan_drafted", {"plan_id": plan["plan_id"], "card_id": plan["hypothesis"]["card_id"], "status": plan["status"], "artifact_dir": str(relative)})
    return plan, mapping, output


def validate_observation_plan(plan: Any, mapping: Any) -> None:
    required = {"schema_version", "plan_id", "workspace_id", "status", "hypothesis", "scope", "variables", "existing_data", "new_observations", "minimum_plan", "enhanced_plan", "analysis_draft", "risks", "approvals", "provenance", "created_at"}
    if not isinstance(plan, Mapping) or set(plan) != required or plan.get("schema_version") != SCHEMA_VERSION:
        raise ObservationPlannerError("Observation plan shape is invalid.")
    if plan.get("status") != "draft_review_required" or len(plan.get("variables") or []) < 2:
        raise ObservationPlannerError("Observation plan status or variables are invalid.")
    if not isinstance(mapping, Mapping) or set(mapping) != {"schema_version", "plan_id", "workspace_id", "card_id", "variables", "created_at"}:
        raise ObservationPlannerError("Variable mapping shape is invalid.")
    if mapping.get("plan_id") != plan.get("plan_id") or mapping.get("variables") != plan.get("variables"):
        raise ObservationPlannerError("Observation plan and variable mapping disagree.")


def render_report(plan: Mapping[str, Any]) -> str:
    lines = ["# OceanGraph observation plan draft", "", f"- Hypothesis: {plan['hypothesis']['statement']}", f"- Status: `{plan['status']}`", f"- Existing/partial data mappings: {len(plan['existing_data'])}", f"- New-observation needs: {len(plan['new_observations'])}", "- OceanGraph API requests: 0", "- Client model calls: 0", "", "## Variables", ""]
    for item in plan["variables"]:
        datasets = ", ".join(item["dataset_ids"]) or "none"
        lines.append(f"- `{item['observable']}` ({item['role']}): `{item['availability']}`; datasets: {datasets}; sampling: {item['sampling_frequency']}.")
    lines.extend(["", "## Minimum plan", ""])
    lines.extend(f"- {step}" for step in plan["minimum_plan"]["steps"])
    lines.extend(["", "## Required review", ""])
    lines.extend(f"- {item}" for item in plan["approvals"])
    lines.append("")
    return "\n".join(lines)


def _variable_plan(observable: Mapping[str, Any], feasibility: Mapping[str, Any], catalog: Mapping[str, Any]) -> Dict[str, Any]:
    name = str(observable["name"])
    matches = [item for item in feasibility["matches"] if item["observable"] == name and item["depth_status"] == "full"]
    dataset_ids = sorted({str(item["dataset_id"]) for item in matches})
    full_units = any(item["unit_status"] == "full" for item in matches)
    if dataset_ids and full_units: availability = "existing"
    elif dataset_ids: availability = "partial"
    else: availability = "missing"
    entries = {entry["dataset_id"]: entry for entry in catalog["entries"]}
    limitations = sorted({limit for dataset_id in dataset_ids for limit in entries[dataset_id]["limitations"]})[:4]
    frequencies = sorted({entries[dataset_id]["resolution"]["temporal"] for dataset_id in dataset_ids})
    requested_depth = {"min_m": observable.get("depth_min_m"), "max_m": observable.get("depth_max_m")}
    return {
        "observable": name,
        "role": str(observable["role"]),
        "unit": observable.get("unit"),
        "required_depth_m": requested_depth,
        "availability": availability,
        "dataset_ids": dataset_ids,
        "catalog_variables": sorted({str(item["variable"]) for item in matches}),
        "coverage": "catalog_match" if dataset_ids else "not_available_in_catalog",
        "sampling_frequency": "; ".join(frequencies) if frequencies else "expert confirmation required",
        "basis": "Dataset Catalog metadata" if dataset_ids else "Hypothesis Card requirement only",
        "limitations": limitations if limitations else ["No matching Dataset Catalog variable at the required depth."],
        "new_observation": "Use a calibrated method selected by a domain expert at the declared depth and a frequency sufficient to resolve the hypothesized change." if availability != "existing" else None,
        "expert_review_required": True,
    }


def _minimum_steps(variables: Sequence[Mapping[str, Any]]) -> list[str]:
    steps = []
    for item in variables:
        if item["availability"] == "existing": steps.append(f"Acquire and quality-control {item['observable']} from {', '.join(item['dataset_ids'])}.")
        else: steps.append(f"Specify and approve a new observation method for {item['observable']} at the required depth.")
    steps.append("Align all observations to a common space-time support and retain missingness and quality flags.")
    return steps


def _risks(variables: Sequence[Mapping[str, Any]], scope: Mapping[str, Any]) -> list[str]:
    risks = []
    if any(item["availability"] != "existing" for item in variables): risks.append("At least one required observable is not fully covered by the Dataset Catalog.")
    if scope["region"] is None: risks.append("Target region is unresolved and requires user or expert selection.")
    if scope["time_window"] is None: risks.append("Observation time window is unresolved and requires user or expert selection.")
    risks.append("Catalog coverage does not guarantee usable observations at every requested location and time.")
    return risks


def _load_latest_cards(store: WorkspaceStore, workspace_id: str) -> tuple[Dict[str, Any], Path]:
    workspace = store.load(workspace_id); raw = (workspace.get("artifacts") or {}).get("latest_hypothesis_cards")
    if not raw: raise ObservationPlannerError("Workspace has no latest Hypothesis Cards artifact.")
    path=Path(str(raw)); path = path if path.is_absolute() else store.workspace_dir(workspace_id)/path
    try: value=json.loads(path.read_text(encoding="utf-8"))
    except (OSError,json.JSONDecodeError) as exc: raise ObservationPlannerError("Latest Hypothesis Cards artifact is unreadable.") from exc
    if value.get("workspace_id") != workspace_id: raise ObservationPlannerError("Hypothesis Cards belong to another Workspace.")
    return value,path


def _select_card(cards: Sequence[Mapping[str, Any]], card_id: Optional[str]) -> Dict[str, Any]:
    if card_id:
        found=[item for item in cards if item.get("card_id")==card_id]
        if not found: raise ObservationPlannerError(f"Hypothesis Card not found: {card_id}")
        return deepcopy(dict(found[0]))
    recommended=[item for item in cards if item.get("status")=="recommended"]
    selected=(recommended or list(cards))
    if not selected: raise ObservationPlannerError("Hypothesis Cards artifact contains no cards.")
    return deepcopy(dict(selected[0]))


def _load_optional_gap_map(store: WorkspaceStore, workspace_id: str) -> Optional[Dict[str, Any]]:
    workspace=store.load(workspace_id); raw=(workspace.get("artifacts") or {}).get("latest_gap_map")
    if not raw: return None
    path=Path(str(raw)); path=path if path.is_absolute() else store.workspace_dir(workspace_id)/path
    try: value=json.loads(path.read_text(encoding="utf-8"))
    except (OSError,json.JSONDecodeError): return None
    return value if value.get("workspace_id")==workspace_id else None


def _scope_from_gap_map(
    gap_map: Optional[Mapping[str, Any]], card: Mapping[str, Any]
) -> Dict[str, Any]:
    region = None
    time_window = None
    candidates = (gap_map or {}).get("candidate_gaps") or []
    if card.get("generation_path") == "gap_derived" and len(candidates) == 1:
        dimensions = candidates[0].get("dimensions") or {}
        region = dimensions.get("region")
        time_window = dimensions.get("time")
    return {
        "region": region,
        "time_window": time_window,
        "spatial_design": "expert confirmation required",
        "depth_design": "derived separately for each observable",
    }


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8")
