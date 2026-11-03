from __future__ import annotations

from copy import deepcopy
from importlib import resources
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .config import OceanGraphConfig
from .workflow_profiles import (
    load_workflow_profiles,
    resolve_workflow_profile,
    validate_profile_manifest_alignment,
)


SKILL_MANIFEST_SCHEMA_VERSION = "1.0"
SKILL_ROUTE_SCHEMA_VERSION = "1.0"
ROUTING_LEXICON_VERSION = "1.1"
SUPPORTED_ROUTING_LEXICON_VERSIONS = ("1.0", "1.1")
ROUTE_STATUSES = {"selected", "needs_clarification", "not_applicable"}
IMPLEMENTATION_STATUSES = {"available", "planned"}
FAILURE_CODES = (
    "capability_unavailable",
    "insufficient_evidence",
    "partial_completion",
    "needs_user_input",
    "internal_error",
)

_SKILL_ID = re.compile(r"^ocean-[a-z0-9-]+$")
_ROUTING_LEXICON_BASE_KEYS = {
    "schema_version",
    "ocean_context_terms",
    "research_action_terms",
    "translation_terms",
    "weather_terms",
}
_ROUTING_LEXICON_V11_KEYS = _ROUTING_LEXICON_BASE_KEYS | {"intent_composites"}


class SkillRouterError(ValueError):
    pass


def load_routing_lexicon(version: str = ROUTING_LEXICON_VERSION) -> Dict[str, Any]:
    if version not in SUPPORTED_ROUTING_LEXICON_VERSIONS:
        raise SkillRouterError(f"Unsupported routing lexicon schema: {version!r}")
    filename = f"routing-lexicon-{version}.json"
    path = resources.files("oceangraph").joinpath(
        "data", "routing", filename
    )
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SkillRouterError(
            f"Packaged routing lexicon not found: {filename}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise SkillRouterError(
            f"Invalid routing lexicon JSON in {filename}: {exc}"
        ) from exc
    validate_routing_lexicon(value)
    return value


def validate_routing_lexicon(value: Any) -> None:
    if not isinstance(value, dict):
        raise SkillRouterError("Routing lexicon must be a JSON object.")
    version = value.get("schema_version")
    if version not in SUPPORTED_ROUTING_LEXICON_VERSIONS:
        raise SkillRouterError(
            f"Unsupported routing lexicon schema: {version!r}"
        )
    expected_keys = (
        _ROUTING_LEXICON_V11_KEYS
        if version == "1.1"
        else _ROUTING_LEXICON_BASE_KEYS
    )
    missing = sorted(expected_keys - set(value))
    unknown = sorted(set(value) - expected_keys)
    if missing:
        raise SkillRouterError(
            f"Routing lexicon is missing: {', '.join(missing)}"
        )
    if unknown:
        raise SkillRouterError(
            f"Routing lexicon has unknown field(s): {', '.join(unknown)}"
        )
    for key in sorted(_ROUTING_LEXICON_BASE_KEYS - {"schema_version"}):
        _require_string_list(value[key], f"routing_lexicon.{key}", allow_empty=False)
        normalized = [_normalize(term) for term in value[key]]
        if len(normalized) != len(set(normalized)):
            raise SkillRouterError(
                f"routing_lexicon.{key} contains duplicate normalized terms."
            )
    if version == "1.1":
        _validate_intent_composites(value["intent_composites"])


def load_skill_manifests() -> Dict[str, Dict[str, Any]]:
    lexicon = load_routing_lexicon()
    root = resources.files("oceangraph").joinpath("data", "skills")
    manifests: Dict[str, Dict[str, Any]] = {}
    for entry in sorted(root.iterdir(), key=lambda value: value.name):
        if not entry.name.endswith(".json"):
            continue
        try:
            value = json.loads(entry.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SkillRouterError(
                f"Invalid Skill manifest JSON in {entry.name}: {exc}"
            ) from exc
        validate_skill_manifest(value)
        skill_id = value["skill_id"]
        if skill_id in manifests:
            raise SkillRouterError(f"Duplicate Skill ID: {skill_id}")
        manifests[skill_id] = value
    if not manifests:
        raise SkillRouterError("No packaged OceanGraph Skill manifests were found.")
    _validate_next_skill_references(manifests)
    _validate_composite_skill_references(lexicon, manifests)
    validate_profile_manifest_alignment(load_workflow_profiles(), manifests)
    return dict(sorted(manifests.items()))


def validate_skill_manifest(manifest: Any) -> None:
    if not isinstance(manifest, dict):
        raise SkillRouterError("Skill manifest must be a JSON object.")
    required = {
        "schema_version",
        "skill_id",
        "kind",
        "display_name",
        "description",
        "implementation_status",
        "routing",
        "input_contract",
        "execution",
        "required_capabilities",
        "output_artifacts",
        "budget",
        "next_skills",
        "failure_codes",
    }
    missing = sorted(required - set(manifest))
    if missing:
        raise SkillRouterError(
            f"Skill manifest is missing required field(s): {', '.join(missing)}"
        )
    if manifest["schema_version"] != SKILL_MANIFEST_SCHEMA_VERSION:
        raise SkillRouterError(
            f"Unsupported Skill manifest schema: {manifest['schema_version']!r}"
        )
    skill_id = str(manifest["skill_id"])
    if not _SKILL_ID.fullmatch(skill_id):
        raise SkillRouterError(f"Invalid Skill ID: {skill_id!r}")
    if manifest["kind"] != "agent_skill":
        raise SkillRouterError(f"Skill {skill_id} kind must be 'agent_skill'.")
    if manifest["implementation_status"] not in IMPLEMENTATION_STATUSES:
        raise SkillRouterError(f"Skill {skill_id} has invalid implementation status.")
    _require_nonempty_string(manifest["display_name"], f"{skill_id}.display_name")
    _require_nonempty_string(manifest["description"], f"{skill_id}.description")

    routing = _require_mapping(manifest["routing"], f"{skill_id}.routing")
    _require_keys(
        routing,
        {
            "priority",
            "requires_ocean_context",
            "strong_phrases",
            "keywords",
            "exclude_phrases",
        },
        f"{skill_id}.routing",
    )
    if not isinstance(routing["priority"], int) or routing["priority"] < 1:
        raise SkillRouterError(f"{skill_id}.routing.priority must be positive.")
    if not isinstance(routing["requires_ocean_context"], bool):
        raise SkillRouterError(
            f"{skill_id}.routing.requires_ocean_context must be boolean."
        )
    for key in ("strong_phrases", "keywords", "exclude_phrases"):
        _require_string_list(routing[key], f"{skill_id}.routing.{key}")

    input_contract = _require_mapping(
        manifest["input_contract"], f"{skill_id}.input_contract"
    )
    _require_keys(input_contract, {"required", "optional"}, f"{skill_id}.input_contract")
    _require_string_list(input_contract["required"], f"{skill_id}.input_contract.required")
    _require_string_list(input_contract["optional"], f"{skill_id}.input_contract.optional")
    if "goal" not in input_contract["required"]:
        raise SkillRouterError(f"{skill_id} must require the goal input.")

    execution = _require_mapping(manifest["execution"], f"{skill_id}.execution")
    _require_keys(
        execution,
        {"allowed_commands", "cli_presets", "preflight", "plan_steps"},
        f"{skill_id}.execution",
    )
    for key in ("allowed_commands", "cli_presets", "preflight", "plan_steps"):
        _require_string_list(execution[key], f"{skill_id}.execution.{key}")

    capabilities = _require_mapping(
        manifest["required_capabilities"], f"{skill_id}.required_capabilities"
    )
    _require_keys(capabilities, {"all", "any"}, f"{skill_id}.required_capabilities")
    _require_string_list(capabilities["all"], f"{skill_id}.required_capabilities.all")
    if not isinstance(capabilities["any"], list):
        raise SkillRouterError(f"{skill_id}.required_capabilities.any must be an array.")
    for index, group in enumerate(capabilities["any"]):
        _require_string_list(
            group, f"{skill_id}.required_capabilities.any[{index}]", allow_empty=False
        )

    _require_string_list(manifest["output_artifacts"], f"{skill_id}.output_artifacts")
    _require_string_list(manifest["next_skills"], f"{skill_id}.next_skills")
    for next_skill in manifest["next_skills"]:
        if not _SKILL_ID.fullmatch(next_skill):
            raise SkillRouterError(f"{skill_id} has invalid next Skill ID: {next_skill}")
    if manifest["failure_codes"] != list(FAILURE_CODES):
        raise SkillRouterError(
            f"{skill_id}.failure_codes must use the unified ordered contract."
        )

    budget = _require_mapping(manifest["budget"], f"{skill_id}.budget")
    _require_keys(
        budget,
        {"default_requests", "maximum_requests", "default_top_k"},
        f"{skill_id}.budget",
    )
    for key in ("default_requests", "maximum_requests", "default_top_k"):
        if not isinstance(budget[key], int):
            raise SkillRouterError(f"{skill_id}.budget.{key} must be an integer.")
    if budget["default_requests"] < 0 or budget["maximum_requests"] < 0:
        raise SkillRouterError(f"{skill_id} request budgets must be non-negative.")
    if budget["default_requests"] > budget["maximum_requests"]:
        raise SkillRouterError(f"{skill_id} default request budget exceeds maximum.")
    if budget["default_top_k"] < 1:
        raise SkillRouterError(f"{skill_id}.budget.default_top_k must be positive.")


def route_request(
    request: str,
    *,
    workspace_id: Optional[str] = None,
    workflow_mode: str = "standard",
    max_requests: Optional[int] = None,
    manifests: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    request = str(request or "").strip()
    if not request:
        raise SkillRouterError("Routing request must not be empty.")
    if workflow_mode not in {"standard", "flash", "full"}:
        raise SkillRouterError(
            "workflow_mode must be one of: standard, flash, full."
        )
    if max_requests is not None and max_requests < 0:
        raise SkillRouterError("max_requests must be non-negative.")
    catalog = dict(manifests or load_skill_manifests())
    lexicon = load_routing_lexicon()
    normalized = _normalize(request)
    scored = [
        _score_manifest(normalized, manifest, lexicon)
        for manifest in catalog.values()
    ]
    scored.sort(
        key=lambda value: (
            -value["score"],
            -value["priority"],
            value["skill_id"],
        )
    )
    context = {
        "workspace_id": workspace_id,
        "workflow_mode": workflow_mode,
        "max_requests": max_requests,
    }

    if _is_pure_translation(normalized, scored, lexicon):
        return _unselected_result(
            request,
            status="not_applicable",
            reason="The request is a translation task without an OceanGraph research action.",
            reason_codes=["excluded_translation"],
            context=context,
        )
    if _is_operational_weather(normalized, lexicon):
        return _unselected_result(
            request,
            status="not_applicable",
            reason="Operational weather lookup is outside the OceanGraph research Skill.",
            reason_codes=["excluded_weather"],
            context=context,
        )

    eligible = [value for value in scored if value["eligible"] and value["score"] >= 3]
    if not eligible:
        if _has_ocean_context(normalized, lexicon):
            candidates = [
                "ocean-quick-evidence",
                "ocean-literature-review",
                "ocean-event-investigator",
                "ocean-trend-report",
            ]
            return _unselected_result(
                request,
                status="needs_clarification",
                reason=(
                    "The ocean topic is clear, but the requested research deliverable "
                    "is not. Ask whether the user wants quick evidence, a literature "
                    "review, an event investigation, or a trend report."
                ),
                reason_codes=["ambiguous_research_goal"],
                context=context,
                candidates=candidates,
            )
        return _unselected_result(
            request,
            status="not_applicable",
            reason="No OceanGraph research task and ocean-science context were detected.",
            reason_codes=["outside_oceangraph_scope"],
            context=context,
        )

    top_score = eligible[0]["score"]
    tied = [value for value in eligible if value["score"] == top_score]
    if len(tied) > 1:
        candidates = [value["skill_id"] for value in tied]
        return _unselected_result(
            request,
            status="needs_clarification",
            reason=(
                "The request matches multiple OceanGraph research deliverables with "
                "equal confidence. Ask the user to choose the primary outcome."
            ),
            reason_codes=["ambiguous_route_tie"],
            context=context,
            candidates=candidates,
        )

    selected = eligible[0]
    manifest = deepcopy(dict(catalog[selected["skill_id"]]))
    profile = resolve_workflow_profile(
        manifest["skill_id"], workflow_mode, max_requests=max_requests
    )
    compressed = []
    if profile["compressed_by_user_budget"]:
        compressed.append(
            {
                "stage": "base_coverage",
                "reason": "compressed_by_user_budget",
            }
        )
    if not profile["enable_verification_stage"]:
        compressed.append(
            {
                "stage": "verification",
                "reason": "disabled_by_workflow_mode",
            }
        )
    compressed.extend(
        [
            {"stage": "fulltext", "reason": "not_available"},
            {"stage": "client_model", "reason": "not_available"},
        ]
    )
    execution_contract = {
        "implementation_status": manifest["implementation_status"],
        "can_execute": manifest["implementation_status"] == "available",
        "input_contract": deepcopy(manifest["input_contract"]),
        "preflight": deepcopy(manifest["execution"]["preflight"]),
        "allowed_commands": deepcopy(manifest["execution"]["allowed_commands"]),
        "cli_presets": deepcopy(manifest["execution"]["cli_presets"]),
        "plan_steps": deepcopy(manifest["execution"]["plan_steps"]),
        "required_capabilities": deepcopy(manifest["required_capabilities"]),
        "expected_artifacts": deepcopy(manifest["output_artifacts"]),
        "budget": {
            "requested_mode": workflow_mode,
            "effective_mode": profile["effective_mode"],
            "profile_version": profile["profile_version"],
            "effective_requests": profile["effective_max_requests"],
            "request_ceiling": profile["request_ceiling"],
            "maximum_requests": manifest["budget"]["maximum_requests"],
            "default_top_k": profile["default_top_k"],
            "max_no_gain_rounds": profile["max_no_gain_rounds"],
            "min_new_documents": profile["min_new_documents"],
            "fulltext_document_budget": profile["fulltext_document_budget"],
            "client_model_call_budget": profile["client_model_call_budget"],
            "clamped": profile["clamped"],
        },
        "workflow_stages": {
            "base_coverage_order": deepcopy(profile["base_coverage_order"]),
            "verification_enabled": profile["enable_verification_stage"],
            "skipped_or_compressed": compressed,
        },
        "failure_codes": list(FAILURE_CODES),
        "next_skills": deepcopy(manifest["next_skills"]),
    }
    result = {
        "schema_version": SKILL_ROUTE_SCHEMA_VERSION,
        "status": "selected",
        "request": request,
        "selected_skill": {
            "skill_id": manifest["skill_id"],
            "display_name": manifest["display_name"],
            "kind": manifest["kind"],
            "implementation_status": manifest["implementation_status"],
        },
        "candidate_skills": [manifest["skill_id"]],
        "reason": _selection_reason(manifest, selected),
        "reason_codes": ["deterministic_manifest_match"],
        "requested_context": context,
        "execution_contract": execution_contract,
    }
    validate_route_result(result)
    return result


def capability_snapshot(config: OceanGraphConfig) -> Dict[str, bool]:
    source = config.evidence_source
    searchable = source in {"hosted", "local-fixture", "fixture"}
    credentials = source != "hosted" or config.has_api_key
    return {
        "paper_search": searchable and credentials,
        "event_search": searchable and credentials,
        "workspace": True,
        "research_plan": True,
        "multi_round_retrieval": True,
        "resource_bundle": True,
        "claim_ledger": True,
        "research_graph": True,
        "dataset_catalog": True,
        "local_analysis": True,
        "observation_analysis": True,
        "api_credentials": credentials,
        "network_allowed": config.allows_network,
    }


def check_skill_capabilities(
    manifest: Mapping[str, Any], config: OceanGraphConfig
) -> Dict[str, Any]:
    validate_skill_manifest(dict(manifest))
    available = capability_snapshot(config)
    required = manifest["required_capabilities"]
    missing = [name for name in required["all"] if not available.get(name, False)]
    unsatisfied_groups: List[List[str]] = []
    for group in required["any"]:
        if not any(available.get(name, False) for name in group):
            unsatisfied_groups.append(list(group))
    if manifest["implementation_status"] != "available":
        status = "implementation_planned"
    elif missing or unsatisfied_groups:
        status = "capability_unavailable"
    else:
        status = "ready"
    return {
        "schema_version": "1.0",
        "skill_id": manifest["skill_id"],
        "status": status,
        "implementation_status": manifest["implementation_status"],
        "source": config.evidence_source,
        "network_policy": config.network_policy,
        "available": available,
        "missing_required": missing,
        "unsatisfied_any_groups": unsatisfied_groups,
        "failure_code": "capability_unavailable"
        if manifest["implementation_status"] != "available"
        or missing
        or unsatisfied_groups
        else None,
    }


def validate_route_result(result: Any) -> None:
    if not isinstance(result, dict):
        raise SkillRouterError("Skill route result must be an object.")
    required = {
        "schema_version",
        "status",
        "request",
        "selected_skill",
        "candidate_skills",
        "reason",
        "reason_codes",
        "requested_context",
        "execution_contract",
    }
    missing = sorted(required - set(result))
    if missing:
        raise SkillRouterError(
            f"Skill route result is missing: {', '.join(missing)}"
        )
    if result["schema_version"] != SKILL_ROUTE_SCHEMA_VERSION:
        raise SkillRouterError("Unsupported Skill route result schema.")
    if result["status"] not in ROUTE_STATUSES:
        raise SkillRouterError(f"Invalid route status: {result['status']!r}")
    _require_nonempty_string(result["request"], "route.request")
    _require_nonempty_string(result["reason"], "route.reason")
    _require_string_list(result["candidate_skills"], "route.candidate_skills")
    _require_string_list(result["reason_codes"], "route.reason_codes")
    if result["status"] == "selected":
        if not isinstance(result["selected_skill"], dict):
            raise SkillRouterError("Selected route requires selected_skill.")
        if not isinstance(result["execution_contract"], dict):
            raise SkillRouterError("Selected route requires execution_contract.")
    elif result["selected_skill"] is not None or result["execution_contract"] is not None:
        raise SkillRouterError("Unselected route must not contain execution details.")


def write_route_result(path: Path, result: Mapping[str, Any]) -> Path:
    validate_route_result(dict(result))
    path = Path(path)
    if path.exists():
        raise SkillRouterError(f"Refusing to overwrite existing route result: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def _score_manifest(
    text: str,
    manifest: Mapping[str, Any],
    lexicon: Mapping[str, Any],
) -> Dict[str, Any]:
    routing = manifest["routing"]
    strong_hits = [phrase for phrase in routing["strong_phrases"] if phrase in text]
    if manifest["skill_id"] == "ocean-claim-verifier":
        # A leading label is an explicit task entry point. Mentions inside a
        # translation, review, or paper description remain ordinary keywords.
        label = re.match(r"^(?:claim|statement|主张|说法)\s*[:：]\s*(?=\S)", text)
        if label:
            strong_hits.append(label.group(0).strip())
    keyword_hits = [keyword for keyword in routing["keywords"] if keyword in text]
    exclude_hits = [phrase for phrase in routing["exclude_phrases"] if phrase in text]
    composite_hits = []
    composite_score = 0
    for composite in lexicon.get("intent_composites", []):
        if composite["skill_id"] != manifest["skill_id"]:
            continue
        if all(
            any(term in text for term in group)
            for group in composite["all_term_groups"]
        ):
            composite_hits.append(composite["name"])
            composite_score += composite["weight"]
    ocean_context = _has_ocean_context(text, lexicon)
    eligible = not routing["requires_ocean_context"] or ocean_context
    score = (
        5 * len(strong_hits)
        + len(keyword_hits)
        + composite_score
        - 6 * len(exclude_hits)
    )
    return {
        "skill_id": manifest["skill_id"],
        "score": score,
        "priority": routing["priority"],
        "eligible": eligible,
        "strong_hits": strong_hits,
        "keyword_hits": keyword_hits,
        "composite_hits": composite_hits,
        "exclude_hits": exclude_hits,
    }


def _selection_reason(
    manifest: Mapping[str, Any], score: Mapping[str, Any]
) -> str:
    hits = (
        list(score["strong_hits"])
        or list(score["composite_hits"])
        or list(score["keyword_hits"])
    )
    rendered = ", ".join(repr(value) for value in hits[:3])
    return (
        f"Selected {manifest['skill_id']} using deterministic manifest terms"
        + (f": {rendered}." if rendered else ".")
    )


def _unselected_result(
    request: str,
    *,
    status: str,
    reason: str,
    reason_codes: Sequence[str],
    context: Mapping[str, Any],
    candidates: Sequence[str] = (),
) -> Dict[str, Any]:
    result = {
        "schema_version": SKILL_ROUTE_SCHEMA_VERSION,
        "status": status,
        "request": request,
        "selected_skill": None,
        "candidate_skills": list(candidates),
        "reason": reason,
        "reason_codes": list(reason_codes),
        "requested_context": dict(context),
        "execution_contract": None,
    }
    validate_route_result(result)
    return result


def _is_pure_translation(
    text: str,
    scored: Sequence[Mapping[str, Any]],
    lexicon: Mapping[str, Any],
) -> bool:
    if not any(term in text for term in lexicon["translation_terms"]):
        return False
    strong_research_hit = any(
        value["strong_hits"] and value["score"] >= 5 for value in scored
    )
    return not strong_research_hit


def _is_operational_weather(text: str, lexicon: Mapping[str, Any]) -> bool:
    if not any(term in text for term in lexicon["weather_terms"]):
        return False
    return not any(term in text for term in lexicon["research_action_terms"])


def _has_ocean_context(text: str, lexicon: Mapping[str, Any]) -> bool:
    return any(term in text for term in lexicon["ocean_context_terms"])


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _validate_next_skill_references(
    manifests: Mapping[str, Mapping[str, Any]]
) -> None:
    known = set(manifests)
    for skill_id, manifest in manifests.items():
        missing = sorted(set(manifest["next_skills"]) - known)
        if missing:
            raise SkillRouterError(
                f"Skill {skill_id} references unknown next Skill(s): {', '.join(missing)}"
            )


def _validate_intent_composites(value: Any) -> None:
    if not isinstance(value, list):
        raise SkillRouterError("routing_lexicon.intent_composites must be an array.")
    names = set()
    for index, composite in enumerate(value):
        path = f"routing_lexicon.intent_composites[{index}]"
        composite = _require_mapping(composite, path)
        _require_keys(
            composite,
            {"name", "skill_id", "weight", "all_term_groups"},
            path,
        )
        unknown = sorted(
            set(composite)
            - {"name", "skill_id", "weight", "all_term_groups"}
        )
        if unknown:
            raise SkillRouterError(
                f"{path} has unknown field(s): {', '.join(unknown)}"
            )
        _require_nonempty_string(composite["name"], f"{path}.name")
        name = _normalize(composite["name"])
        if name in names:
            raise SkillRouterError("intent_composites contains duplicate names.")
        names.add(name)
        skill_id = composite["skill_id"]
        if not isinstance(skill_id, str) or not _SKILL_ID.fullmatch(skill_id):
            raise SkillRouterError(f"{path}.skill_id is invalid.")
        if not isinstance(composite["weight"], int) or composite["weight"] < 1:
            raise SkillRouterError(f"{path}.weight must be a positive integer.")
        groups = composite["all_term_groups"]
        if not isinstance(groups, list) or len(groups) < 2:
            raise SkillRouterError(
                f"{path}.all_term_groups must contain at least two term groups."
            )
        for group_index, group in enumerate(groups):
            group_path = f"{path}.all_term_groups[{group_index}]"
            _require_string_list(group, group_path, allow_empty=False)
            normalized = [_normalize(term) for term in group]
            if len(normalized) != len(set(normalized)):
                raise SkillRouterError(
                    f"{group_path} contains duplicate normalized terms."
                )


def _validate_composite_skill_references(
    lexicon: Mapping[str, Any], manifests: Mapping[str, Mapping[str, Any]]
) -> None:
    known = set(manifests)
    missing = sorted(
        {
            composite["skill_id"]
            for composite in lexicon.get("intent_composites", [])
        }
        - known
    )
    if missing:
        raise SkillRouterError(
            "Routing lexicon references unknown Skill(s): " + ", ".join(missing)
        )


def _require_mapping(value: Any, path: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise SkillRouterError(f"{path} must be an object.")
    return value


def _require_keys(value: Mapping[str, Any], keys: Iterable[str], path: str) -> None:
    missing = sorted(set(keys) - set(value))
    if missing:
        raise SkillRouterError(f"{path} is missing: {', '.join(missing)}")


def _require_nonempty_string(value: Any, path: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise SkillRouterError(f"{path} must be a non-empty string.")


def _require_string_list(
    value: Any, path: str, *, allow_empty: bool = True
) -> None:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise SkillRouterError(f"{path} must be an array of strings.")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise SkillRouterError(f"{path} must contain non-empty strings.")
