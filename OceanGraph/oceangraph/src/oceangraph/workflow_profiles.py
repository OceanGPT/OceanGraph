from __future__ import annotations

from copy import deepcopy
from importlib import resources
import json
from typing import Any, Dict, Mapping, Optional


WORKFLOW_PROFILE_SCHEMA_VERSION = "1.0"
WORKFLOW_PROFILE_VERSION = "1.1"
SUPPORTED_WORKFLOW_PROFILE_VERSIONS = ("1.0", WORKFLOW_PROFILE_VERSION)
WORKFLOW_MODES = ("flash", "standard", "full")
WORKFLOW_PROFILE_FILENAME = "workflow-profile.json"
_COVERAGE_KINDS = {
    "core_relation",
    "mechanism",
    "region",
    "time",
    "event_evidence",
    "conflict",
}


class WorkflowProfileError(ValueError):
    pass


def load_workflow_profiles(
    profile_version: str = WORKFLOW_PROFILE_VERSION,
) -> Dict[str, Any]:
    if profile_version not in SUPPORTED_WORKFLOW_PROFILE_VERSIONS:
        raise WorkflowProfileError(
            f"Unsupported workflow profile version: {profile_version}"
        )
    path = resources.files("oceangraph").joinpath(
        "data", "workflow", f"workflow-profiles-{profile_version}.json"
    )
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise WorkflowProfileError(f"Invalid workflow profile JSON: {exc}") from exc
    validate_workflow_profiles(value, expected_profile_version=profile_version)
    return value


def validate_workflow_profiles(
    value: Any, *, expected_profile_version: Optional[str] = None
) -> None:
    if not isinstance(value, Mapping):
        raise WorkflowProfileError("Workflow profiles must be a JSON object.")
    if value.get("schema_version") != WORKFLOW_PROFILE_SCHEMA_VERSION:
        raise WorkflowProfileError("Unsupported workflow profile schema version.")
    profile_version = value.get("profile_version")
    if profile_version not in SUPPORTED_WORKFLOW_PROFILE_VERSIONS:
        raise WorkflowProfileError("Unsupported workflow profile version.")
    if (
        expected_profile_version is not None
        and profile_version != expected_profile_version
    ):
        raise WorkflowProfileError(
            "Workflow profile version does not match the requested catalog."
        )
    suffixes = value.get("verification_query_suffixes")
    if not isinstance(suffixes, Mapping):
        raise WorkflowProfileError("verification_query_suffixes must be an object.")
    if set(suffixes) != _COVERAGE_KINDS:
        raise WorkflowProfileError("Verification suffixes must cover every supported cell kind.")
    if any(not str(item).strip() for item in suffixes.values()):
        raise WorkflowProfileError("Verification suffixes must not be empty.")
    skills = value.get("skills")
    if not isinstance(skills, Mapping) or not skills:
        raise WorkflowProfileError("Workflow profiles must define skills.")
    for skill_id, skill in skills.items():
        if not str(skill_id).startswith("ocean-") or not isinstance(skill, Mapping):
            raise WorkflowProfileError(f"Invalid workflow profile Skill: {skill_id}")
        modes = skill.get("modes")
        if not isinstance(modes, Mapping) or set(modes) != set(WORKFLOW_MODES):
            raise WorkflowProfileError(f"{skill_id} must define flash, standard, and full.")
        previous_ceiling = -1
        for mode in WORKFLOW_MODES:
            config = modes[mode]
            if not isinstance(config, Mapping):
                raise WorkflowProfileError(f"Invalid {skill_id}.{mode} profile.")
            required = {
                "request_ceiling",
                "default_top_k",
                "max_no_gain_rounds",
                "min_new_documents",
                "base_coverage_order",
                "enable_verification_stage",
                "fulltext_document_budget",
                "client_model_call_budget",
            }
            if set(config) != required:
                raise WorkflowProfileError(f"Unexpected fields in {skill_id}.{mode} profile.")
            for field in (
                "request_ceiling",
                "default_top_k",
                "max_no_gain_rounds",
                "min_new_documents",
                "fulltext_document_budget",
                "client_model_call_budget",
            ):
                if not isinstance(config[field], int):
                    raise WorkflowProfileError(f"{skill_id}.{mode}.{field} must be an integer.")
            if config["request_ceiling"] < 0 or config["default_top_k"] < 1:
                raise WorkflowProfileError(f"Invalid budget in {skill_id}.{mode}.")
            if config["max_no_gain_rounds"] < 1 or config["min_new_documents"] < 1:
                raise WorkflowProfileError(f"Invalid stop settings in {skill_id}.{mode}.")
            if config["fulltext_document_budget"] < 0 or config["client_model_call_budget"] < 0:
                raise WorkflowProfileError(f"Invalid optional-stage budget in {skill_id}.{mode}.")
            order = config["base_coverage_order"]
            if not isinstance(order, list) or len(order) != len(set(order)):
                raise WorkflowProfileError(f"Invalid coverage order in {skill_id}.{mode}.")
            if set(order) - _COVERAGE_KINDS:
                raise WorkflowProfileError(f"Unknown coverage kind in {skill_id}.{mode}.")
            if not isinstance(config["enable_verification_stage"], bool):
                raise WorkflowProfileError(f"Invalid verification flag in {skill_id}.{mode}.")
            if config["request_ceiling"] < previous_ceiling:
                raise WorkflowProfileError(f"Request ceilings must be monotonic for {skill_id}.")
            previous_ceiling = config["request_ceiling"]


def validate_profile_manifest_alignment(
    profiles: Mapping[str, Any], manifests: Mapping[str, Mapping[str, Any]]
) -> None:
    profile_skills = set(profiles.get("skills") or {})
    manifest_skills = set(manifests)
    if profile_skills != manifest_skills:
        raise WorkflowProfileError(
            "Workflow profile Skill IDs do not match packaged Skill manifests."
        )
    for skill_id, manifest in manifests.items():
        maximum = int(manifest["budget"]["maximum_requests"])
        standard = int(manifest["budget"]["default_requests"])
        modes = profiles["skills"][skill_id]["modes"]
        if int(modes["standard"]["request_ceiling"]) != standard:
            raise WorkflowProfileError(
                f"{skill_id} standard ceiling must match manifest default_requests."
            )
        if any(int(config["request_ceiling"]) > maximum for config in modes.values()):
            raise WorkflowProfileError(
                f"{skill_id} workflow profile exceeds manifest maximum_requests."
            )


def resolve_workflow_profile(
    skill_id: str,
    mode: str,
    *,
    max_requests: Optional[int] = None,
    profiles: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    if mode not in WORKFLOW_MODES:
        raise WorkflowProfileError(
            "workflow mode must be one of: flash, standard, full."
        )
    if max_requests is not None and max_requests < 0:
        raise WorkflowProfileError("max_requests must be non-negative.")
    catalog = profiles or load_workflow_profiles()
    skill = (catalog.get("skills") or {}).get(skill_id)
    if not isinstance(skill, Mapping):
        raise WorkflowProfileError(f"Workflow profile not found for Skill: {skill_id}")
    selected = deepcopy(dict(skill["modes"][mode]))
    ceiling = int(selected["request_ceiling"])
    effective = ceiling if max_requests is None else min(max_requests, ceiling)
    selected.update(
        {
            "profile_version": str(catalog["profile_version"]),
            "skill_id": skill_id,
            "requested_mode": mode,
            "effective_mode": mode,
            "requested_max_requests": max_requests,
            "effective_max_requests": effective,
            "clamped": max_requests is not None and effective != max_requests,
            "compressed_by_user_budget": max_requests is not None and effective < ceiling,
            "verification_query_suffixes": deepcopy(
                dict(catalog["verification_query_suffixes"])
            ),
        }
    )
    return selected


def profile_summary(profile: Mapping[str, Any], *, profile_revision: int) -> Dict[str, Any]:
    return {
        "profile_version": str(profile["profile_version"]),
        "skill_id": str(profile["skill_id"]),
        "requested_mode": str(profile["requested_mode"]),
        "effective_mode": str(profile["effective_mode"]),
        "profile_revision": int(profile_revision),
    }


def validate_workspace_workflow_profile(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise WorkflowProfileError("Workspace workflow profile must be an object.")
    required = {
        "schema_version",
        "profile_version",
        "workspace_id",
        "branch_id",
        "plan_id",
        "skill_id",
        "requested_mode",
        "effective_mode",
        "profile_revision",
        "effective_config",
        "stages",
        "skipped_or_compressed_stages",
        "history",
    }
    if set(value) != required:
        raise WorkflowProfileError("Workspace workflow profile fields are invalid.")
    if value["schema_version"] != WORKFLOW_PROFILE_SCHEMA_VERSION:
        raise WorkflowProfileError("Unsupported Workspace workflow profile schema.")
    if value["profile_version"] not in SUPPORTED_WORKFLOW_PROFILE_VERSIONS:
        raise WorkflowProfileError("Unsupported Workspace workflow profile version.")
    for field in ("workspace_id", "branch_id", "plan_id", "skill_id"):
        if not str(value.get(field) or "").strip():
            raise WorkflowProfileError(f"Workspace workflow profile field is empty: {field}")
    if value["requested_mode"] not in WORKFLOW_MODES or value["effective_mode"] not in WORKFLOW_MODES:
        raise WorkflowProfileError("Workspace workflow mode is invalid.")
    if not isinstance(value["profile_revision"], int) or value["profile_revision"] < 1:
        raise WorkflowProfileError("Workspace workflow profile revision is invalid.")
    if not isinstance(value["effective_config"], Mapping):
        raise WorkflowProfileError("Workspace workflow effective_config must be an object.")
    for field in ("stages", "skipped_or_compressed_stages", "history"):
        if not isinstance(value[field], list):
            raise WorkflowProfileError(f"Workspace workflow profile {field} must be an array.")
    if not value["history"]:
        raise WorkflowProfileError("Workspace workflow profile history must not be empty.")
