from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .analysis_executor import (
    AnalysisExecutorError,
    load_analysis_plan,
    load_analysis_result,
    verify_analysis_result,
)
from .dataset_matcher import load_claim


VALIDATION_SCHEMA_VERSION = "1.0"
RELATION_SCHEMA_VERSION = "1.0"
VALIDATION_FILE = "validation.json"
RELATION_FILE = "analysis-claim-relation.json"
REPORT_FILE = "report-data-validation.md"


class DataValidationError(ValueError):
    pass


def run_data_validation(
    *,
    claim_path: Path,
    dataset_match_path: Path,
    analysis_plan_path: Path,
    analysis_result_path: Path,
    output_dir: Path,
    generated_at: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], Path]:
    """Connect one frozen local analysis to a Claim without changing that Claim."""
    paths = {
        "claim": _require_file(claim_path, "Claim"),
        "dataset_match": _require_file(dataset_match_path, "Dataset Match"),
        "analysis_plan": _require_file(analysis_plan_path, "AnalysisPlan"),
        "analysis_result": _require_file(analysis_result_path, "Analysis Result"),
    }
    run_dir = Path(output_dir)
    if run_dir.exists():
        raise DataValidationError(
            f"Refusing to overwrite existing output directory: {run_dir}"
        )

    try:
        claim = load_claim(paths["claim"])
        dataset_match = _read_json(paths["dataset_match"], "Dataset Match")
        _validate_dataset_match(dataset_match, claim)
        plan = load_analysis_plan(paths["analysis_plan"])
        result = load_analysis_result(paths["analysis_result"])
        _validate_chain(dataset_match, plan, result, paths)
        verify_analysis_result(plan, result)
    except (AnalysisExecutorError, OSError, KeyError, TypeError, ValueError) as exc:
        raise DataValidationError(str(exc)) from exc

    timestamp = generated_at or _utc_now()
    validation = _build_validation(
        claim, dataset_match, plan, result, paths, generated_at=timestamp
    )
    relation = _build_relation(validation, generated_at=timestamp)
    validate_validation(validation)
    validate_analysis_claim_relation(relation)

    run_dir.mkdir(parents=True, exist_ok=False)
    _write_json_new(run_dir / VALIDATION_FILE, validation)
    _write_json_new(run_dir / RELATION_FILE, relation)
    (run_dir / REPORT_FILE).write_text(
        render_validation_report(validation, relation), encoding="utf-8"
    )
    return validation, relation, run_dir


def validate_validation(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise DataValidationError("Validation must be a JSON object.")
    expected = {
        "schema_version", "validation_id", "generated_at", "status",
        "evidence_level", "alignment", "claim", "measurable_prediction",
        "dataset_match", "analysis", "tested_components", "untested_components",
        "finding", "scope", "limitations", "provenance",
    }
    if set(value) != expected:
        raise DataValidationError("Validation fields are invalid.")
    if value["schema_version"] != VALIDATION_SCHEMA_VERSION:
        raise DataValidationError("Unsupported Validation schema_version.")
    if value["status"] not in {
        "full_validation", "partial_validation", "unavailable", "not_supported"
    }:
        raise DataValidationError("Validation status is invalid.")
    if value["evidence_level"] not in {
        "descriptive_consistency", "statistical_association", "causal_evidence"
    }:
        raise DataValidationError("Validation evidence_level is invalid.")
    if value["alignment"] not in {"consistent", "inconsistent", "not_assessable"}:
        raise DataValidationError("Validation alignment is invalid.")
    if not re.fullmatch(r"DV-[a-f0-9]{20}", str(value["validation_id"])):
        raise DataValidationError("Validation ID has an invalid format.")
    _validate_iso(value["generated_at"], "generated_at")
    if not isinstance(value["tested_components"], list):
        raise DataValidationError("tested_components must be an array.")
    if not isinstance(value["untested_components"], list):
        raise DataValidationError("untested_components must be an array.")
    if value["status"] == "full_validation" and value["untested_components"]:
        raise DataValidationError("Full validation cannot contain untested components.")
    if value["status"] == "partial_validation" and (
        not value["tested_components"] or not value["untested_components"]
    ):
        raise DataValidationError(
            "Partial validation requires tested and untested components."
        )
    if not isinstance(value["limitations"], list) or not value["limitations"]:
        raise DataValidationError("Validation limitations must be non-empty.")


def validate_analysis_claim_relation(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise DataValidationError("Analysis→Claim relation must be an object.")
    expected = {
        "schema_version", "relation_id", "generated_at", "source_analysis_id",
        "target_claim_id", "validation_id", "relation_type", "evidence_level",
        "effect_direction", "uncertainty", "scope", "tested_components",
        "limitations", "provenance",
    }
    if set(value) != expected:
        raise DataValidationError("Analysis→Claim relation fields are invalid.")
    if value["schema_version"] != RELATION_SCHEMA_VERSION:
        raise DataValidationError("Unsupported Analysis→Claim relation schema_version.")
    if value["relation_type"] not in {
        "descriptively_consistent", "descriptively_inconsistent",
        "partially_descriptively_consistent", "partially_descriptively_inconsistent",
        "tests_predictor_component", "tests_outcome_component", "not_assessable"
    }:
        raise DataValidationError("Analysis→Claim relation type is invalid.")
    if not re.fullmatch(r"ACR-[a-f0-9]{20}", str(value["relation_id"])):
        raise DataValidationError("Analysis→Claim relation ID has an invalid format.")
    _validate_iso(value["generated_at"], "generated_at")


def render_validation_report(
    validation: Mapping[str, Any], relation: Mapping[str, Any]
) -> str:
    finding = validation["finding"]
    tested = validation["tested_components"]
    untested = validation["untested_components"]
    lines = [
        "# OceanGraph data validation",
        "",
        f"- Validation: `{validation['validation_id']}`",
        f"- Claim: `{validation['claim']['claim_id']}`",
        f"- Analysis: `{validation['analysis']['analysis_id']}`",
        f"- Status: **{validation['status']}**",
        f"- Evidence level: `{validation['evidence_level']}`",
        f"- Alignment: `{validation['alignment']}`",
        "",
        "## Measurable prediction",
        "",
        f"- Predictor: {validation['measurable_prediction']['predictor']}",
        f"- Outcome: {validation['measurable_prediction']['outcome']}",
        f"- Expected direction: `{validation['measurable_prediction']['expected_direction']}`",
        "",
        "## What the analysis measured",
        "",
        f"- Variable: `{finding['variable']}` ({finding['units']})",
        f"- Observed direction: `{finding['direction']}`",
        f"- Records: {finding['record_count']}",
        f"- Time points: {finding['time_points']}",
    ]
    if finding["slope_per_day"] is not None:
        lines.append(f"- Descriptive slope/day: {finding['slope_per_day']}")
    lines.extend(["", "## Tested components", ""])
    if tested:
        for item in tested:
            lines.append(
                f"- `{item['role']}` / `{item['concept_id']}`: "
                f"{item['match_kind']} match via `{item['variable']}`"
            )
    else:
        lines.append("- None")
    lines.extend(["", "## Not tested", ""])
    if untested:
        for item in untested:
            lines.append(
                f"- `{item['role']}` / `{item['concept_id']}`: {item['reason']}"
            )
    else:
        lines.append("- None")
    lines.extend(
        [
            "",
            "## Interpretation boundary",
            "",
            "This relation records descriptive consistency only. It does not establish statistical association or causality.",
            "The original Claim is unchanged; this Analysis is stored as a separate evidence layer.",
            "",
            "## Limitations",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in validation["limitations"])
    lines.extend(
        [
            "",
            f"Relation: `{relation['relation_id']}` (`{relation['relation_type']}`)",
            "",
        ]
    )
    return "\n".join(lines)


def record_validation_in_workspace(
    *,
    workspace_store: Any,
    workspace_id: str,
    claim: Mapping[str, Any],
    validation: Mapping[str, Any],
    relation: Mapping[str, Any],
    run_dir: Path,
) -> Dict[str, Any]:
    """Register artifacts and a computed Analysis→Claim edge in one Workspace."""
    from .graph_ledger import GraphLedger

    workspace_store.load(workspace_id)
    graph = GraphLedger(workspace_store)
    graph.ensure(workspace_id)
    current = graph.current_nodes(workspace_id)
    claim_id = str(claim["claim_id"])
    if claim_id not in current:
        graph.add_node(
            workspace_id,
            {
                "node_id": claim_id,
                "node_type": "claim",
                "label": str(claim.get("normalized_claim") or claim["quoted_claim"]),
                "properties": {
                    "claim_revision_id": claim.get("revision_id"),
                    "review_status": claim.get("review_status"),
                    "subject": claim["subject"],
                    "predicate": claim["predicate"],
                    "object": claim["object"],
                    "scope": deepcopy(claim["scope"]),
                },
                "active": True,
                "provenance": {
                    "origin": "computed",
                    "method": "data_validation_claim_projection_v1",
                    "source_refs": [
                        {
                            "claim_id": claim_id,
                            "fingerprint_sha256": claim["fingerprint_sha256"],
                        }
                    ],
                },
            },
            default_origin="computed",
            default_method="data_validation_claim_projection_v1",
        )
    analysis_id = str(validation["analysis"]["analysis_id"])
    analysis_node = graph.add_node(
        workspace_id,
        {
            "node_id": analysis_id,
            "node_type": "analysis",
            "label": f"Analysis of {validation['finding']['variable']}",
            "properties": {
                "validation_id": validation["validation_id"],
                "status": validation["status"],
                "evidence_level": validation["evidence_level"],
                "finding": deepcopy(validation["finding"]),
                "scope": deepcopy(validation["scope"]),
            },
            "active": True,
            "provenance": {
                "origin": "computed",
                "method": "deterministic_ocean_data_validation_v1",
                "source_refs": [
                    {
                        "validation_id": validation["validation_id"],
                        "analysis_result_sha256": validation["provenance"]["analysis_result"]["sha256"],
                    }
                ],
            },
        },
        default_origin="computed",
        default_method="deterministic_ocean_data_validation_v1",
    )
    edge = graph.add_edge(
        workspace_id,
        {
            "edge_id": relation["relation_id"],
            "source_node_id": analysis_id,
            "target_node_id": claim_id,
            "relation": relation["relation_type"],
            "relation_origin": "computed",
            "active": True,
            "properties": {
                "validation_id": validation["validation_id"],
                "evidence_level": relation["evidence_level"],
                "effect_direction": relation["effect_direction"],
                "limitations": deepcopy(relation["limitations"]),
            },
            "provenance": {
                "method": "deterministic_ocean_data_validation_v1",
                "source_refs": [
                    {
                        "validation_id": validation["validation_id"],
                        "relation_id": relation["relation_id"],
                    }
                ],
            },
        },
        default_origin="computed",
        default_method="deterministic_ocean_data_validation_v1",
    )
    workspace_store.register_artifacts(
        workspace_id,
        {
            "latest_data_validation": str(Path(run_dir).resolve()),
            "latest_data_validation_result": str((Path(run_dir) / VALIDATION_FILE).resolve()),
            "latest_analysis_claim_relation": str((Path(run_dir) / RELATION_FILE).resolve()),
        },
    )
    workspace_store.append_event(
        workspace_id,
        "data_validation_recorded",
        {
            "validation_id": validation["validation_id"],
            "analysis_id": analysis_id,
            "claim_id": claim_id,
            "relation_id": relation["relation_id"],
            "status": validation["status"],
        },
    )
    return {"analysis_node": analysis_node, "relation_edge": edge}


def _build_validation(
    claim: Mapping[str, Any],
    dataset_match: Mapping[str, Any],
    plan: Mapping[str, Any],
    result: Mapping[str, Any],
    paths: Mapping[str, Path],
    *,
    generated_at: str,
) -> Dict[str, Any]:
    requirements = list(dataset_match["requirements"]["variables"])
    dataset = _matching_dataset(dataset_match, result["dataset_id"])
    matches = list(dataset.get("requirement_matches") or []) if dataset else []
    tested: List[Dict[str, Any]] = []
    tested_ids: set[str] = set()
    for match in matches:
        variables = [str(item) for item in match.get("matched_variables") or []]
        if result["variable"] not in variables:
            continue
        tested_ids.add(str(match["requirement_id"]))
        tested.append(
            {
                "requirement_id": str(match["requirement_id"]),
                "role": str(match["role"]),
                "concept_id": str(match["concept_id"]),
                "match_kind": str(match["match_kind"]),
                "variable": str(result["variable"]),
            }
        )
    untested = [
        {
            "requirement_id": str(item["requirement_id"]),
            "role": str(item["role"]),
            "concept_id": str(item["concept_id"]),
            "reason": "The approved analysis did not measure this required component.",
        }
        for item in requirements
        if str(item["requirement_id"]) not in tested_ids
    ]
    finding = _finding(result)
    expected_direction = _expected_direction(claim)
    alignment = _claim_alignment(
        expected_direction, finding["direction"], tested, untested
    )
    if not tested:
        status = "unavailable"
    elif untested:
        status = "partial_validation"
    elif alignment == "inconsistent":
        status = "not_supported"
    else:
        status = "full_validation"

    provenance = {
        name: {
            "path": str(path),
            "sha256": _sha256_file(path),
        }
        for name, path in paths.items()
    }
    stable = {
        "claim_id": claim["claim_id"],
        "match_id": dataset_match["match_id"],
        "plan_id": plan["plan_id"],
        "analysis_id": result["analysis_id"],
        "hashes": {name: item["sha256"] for name, item in provenance.items()},
    }
    validation_id = f"DV-{_fingerprint(stable)[:20]}"
    return {
        "schema_version": VALIDATION_SCHEMA_VERSION,
        "validation_id": validation_id,
        "generated_at": generated_at,
        "status": status,
        "evidence_level": "descriptive_consistency",
        "alignment": alignment,
        "claim": {
            "claim_id": claim["claim_id"],
            "revision_id": claim.get("revision_id"),
            "fingerprint_sha256": claim["fingerprint_sha256"],
            "normalized_claim": str(
                claim.get("normalized_claim") or claim["quoted_claim"]
            ),
            "modality": claim["modality"],
        },
        "measurable_prediction": {
            "predictor": claim["subject"],
            "outcome": claim["object"],
            "expected_direction": expected_direction,
            "region": claim["scope"]["region"],
            "time": claim["scope"]["time"],
            "depth": claim["scope"]["depth"],
            "baseline_required": bool(
                dataset_match["requirements"]["baseline"]["required"]
            ),
        },
        "dataset_match": {
            "match_id": dataset_match["match_id"],
            "overall_status": dataset_match["overall_status"],
            "dataset_id": result["dataset_id"],
        },
        "analysis": {
            "analysis_id": result["analysis_id"],
            "plan_id": result["plan_id"],
            "configuration_fingerprint": result["configuration_fingerprint"],
            "quality_passed": result["quality"]["passed"],
        },
        "tested_components": tested,
        "untested_components": untested,
        "finding": finding,
        "scope": {
            "region": claim["scope"]["region"],
            "time": claim["scope"]["time"],
            "depth": claim["scope"]["depth"],
            "dataset_selection": deepcopy(plan["input"]["selection"]),
        },
        "limitations": [
            "The result describes only the frozen local observations and approved operators.",
            "A one-variable descriptive analysis does not estimate an exposure-outcome association.",
            "Descriptive consistency does not establish statistical significance or causality.",
            "Untested Claim components remain unresolved.",
        ],
        "provenance": provenance,
    }


def _build_relation(
    validation: Mapping[str, Any], *, generated_at: str
) -> Dict[str, Any]:
    relation_type = {
        "consistent": "descriptively_consistent",
        "inconsistent": "descriptively_inconsistent",
        "not_assessable": "not_assessable",
    }[validation["alignment"]]
    if validation["status"] == "partial_validation":
        if relation_type != "not_assessable":
            relation_type = f"partially_{relation_type}"
        else:
            roles = {item["role"] for item in validation["tested_components"]}
            if roles == {"predictor"}:
                relation_type = "tests_predictor_component"
            elif roles == {"outcome"}:
                relation_type = "tests_outcome_component"
    body = {
        "analysis_id": validation["analysis"]["analysis_id"],
        "claim_id": validation["claim"]["claim_id"],
        "validation_id": validation["validation_id"],
        "relation_type": relation_type,
    }
    return {
        "schema_version": RELATION_SCHEMA_VERSION,
        "relation_id": f"ACR-{_fingerprint(body)[:20]}",
        "generated_at": generated_at,
        "source_analysis_id": validation["analysis"]["analysis_id"],
        "target_claim_id": validation["claim"]["claim_id"],
        "validation_id": validation["validation_id"],
        "relation_type": relation_type,
        "evidence_level": validation["evidence_level"],
        "effect_direction": validation["finding"]["direction"],
        "uncertainty": {
            "kind": "not_estimated",
            "value": None,
            "reason": "OG-405 v1 provides descriptive summaries and OLS trend fit only.",
        },
        "scope": deepcopy(validation["scope"]),
        "tested_components": deepcopy(validation["tested_components"]),
        "limitations": deepcopy(validation["limitations"]),
        "provenance": {
            "method": "deterministic_ocean_data_validation_v1",
            "input_sha256": {
                name: item["sha256"]
                for name, item in validation["provenance"].items()
            },
        },
    }


def _validate_chain(
    dataset_match: Mapping[str, Any],
    plan: Mapping[str, Any],
    result: Mapping[str, Any],
    paths: Mapping[str, Path],
) -> None:
    reference = plan.get("dataset_match")
    if reference is None:
        raise DataValidationError(
            "Approved AnalysisPlan is not linked to a Dataset Match."
        )
    match_hash = _sha256_file(paths["dataset_match"])
    if reference["sha256"] != match_hash:
        raise DataValidationError(
            "Dataset Match SHA-256 does not match the approved AnalysisPlan."
        )
    if reference["match_id"] != dataset_match["match_id"]:
        raise DataValidationError("Dataset Match identity does not match AnalysisPlan.")
    if reference["claim_id"] != dataset_match["claim"]["claim_id"]:
        raise DataValidationError("Dataset Match Claim does not match AnalysisPlan.")
    if result["plan_id"] != plan["plan_id"]:
        raise DataValidationError("Analysis Result plan_id does not match AnalysisPlan.")
    if result["configuration_fingerprint"] != plan["configuration_fingerprint"]:
        raise DataValidationError(
            "Analysis Result fingerprint does not match AnalysisPlan."
        )


def _validate_dataset_match(
    value: Any, claim: Mapping[str, Any]
) -> None:
    if not isinstance(value, Mapping) or value.get("schema_version") != "1.0":
        raise DataValidationError("Dataset Match must be a version 1.0 object.")
    if not re.fullmatch(r"DM-[a-f0-9]{20}", str(value.get("match_id") or "")):
        raise DataValidationError("Dataset Match ID has an invalid format.")
    matched_claim = value.get("claim")
    if not isinstance(matched_claim, Mapping):
        raise DataValidationError("Dataset Match Claim reference is missing.")
    if matched_claim.get("claim_id") != claim["claim_id"]:
        raise DataValidationError("Dataset Match belongs to a different Claim.")
    if matched_claim.get("fingerprint_sha256") != claim["fingerprint_sha256"]:
        raise DataValidationError("Claim fingerprint does not match Dataset Match.")
    requirements = value.get("requirements")
    if not isinstance(requirements, Mapping) or not isinstance(
        requirements.get("variables"), list
    ):
        raise DataValidationError("Dataset Match requirements are invalid.")


def _matching_dataset(
    dataset_match: Mapping[str, Any], dataset_id: str
) -> Optional[Mapping[str, Any]]:
    for field in ("recommendations", "partial_matches", "excluded"):
        for item in dataset_match.get(field) or []:
            if item.get("dataset_id") == dataset_id:
                return item
    return None


def _finding(result: Mapping[str, Any]) -> Dict[str, Any]:
    trend = result.get("trend")
    anomalies = result.get("anomalies") or []
    slope = float(trend["slope_per_day"]) if trend is not None else None
    if slope is not None:
        direction = "stable" if abs(slope) <= 1e-12 else (
            "increasing" if slope > 0 else "decreasing"
        )
    elif anomalies:
        maximum = max(float(item["value"]) for item in anomalies)
        minimum = min(float(item["value"]) for item in anomalies)
        if maximum > 0:
            direction = "positive_anomaly_observed"
        elif minimum < 0:
            direction = "negative_anomaly_observed"
        else:
            direction = "stable"
    else:
        direction = "observed"
    summary = result.get("summary") or {}
    return {
        "variable": result["variable"],
        "units": result["output_units"],
        "direction": direction,
        "record_count": int(result["input"]["records_selected"]),
        "time_points": len(result.get("temporal_series") or []),
        "coverage_fraction": result["input"]["coverage_fraction"],
        "mean": summary.get("mean"),
        "slope_per_day": slope,
        "r_squared": trend.get("r_squared") if trend else None,
    }


def _expected_direction(claim: Mapping[str, Any]) -> str:
    text = f"{claim.get('predicate', '')} {claim.get('object', '')}".lower()
    increasing = ("increase", "increas", "higher", "enhanc", "rise", "加剧", "增加", "增强", "升高")
    decreasing = ("decrease", "decreas", "lower", "reduce", "declin", "降低", "减少", "减弱", "下降")
    if any(term in text for term in increasing):
        return "increasing"
    if any(term in text for term in decreasing):
        return "decreasing"
    return "unspecified"


def _claim_alignment(
    expected: str,
    observed: str,
    tested: Sequence[Mapping[str, Any]],
    untested: Sequence[Mapping[str, Any]],
) -> str:
    if not tested or expected == "unspecified":
        return "not_assessable"
    if any(item.get("role") == "outcome" for item in untested):
        return "not_assessable"
    if observed == expected:
        return "consistent"
    if {observed, expected} == {"increasing", "decreasing"}:
        return "inconsistent"
    if expected == "increasing" and observed == "positive_anomaly_observed":
        return "consistent"
    if expected == "decreasing" and observed == "negative_anomaly_observed":
        return "consistent"
    return "not_assessable"


def _read_json(path: Path, label: str) -> Dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DataValidationError(f"{label} is invalid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise DataValidationError(f"{label} must be a JSON object.")
    return value


def _write_json_new(path: Path, value: Mapping[str, Any]) -> Path:
    if path.exists():
        raise DataValidationError(f"Refusing to overwrite existing output: {path}")
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def _require_file(path: Path, label: str) -> Path:
    value = Path(path).expanduser().resolve()
    if not value.is_file():
        raise DataValidationError(f"{label} not found: {value}")
    return value


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _fingerprint(value: Mapping[str, Any]) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _validate_iso(value: Any, field: str) -> None:
    try:
        datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise DataValidationError(f"Invalid {field} timestamp.") from exc


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
