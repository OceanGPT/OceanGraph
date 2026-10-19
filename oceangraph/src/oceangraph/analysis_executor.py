from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import math
from pathlib import Path
import platform
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple


PLAN_SCHEMA_VERSION = "1.0"
RESULT_SCHEMA_VERSION = "1.0"
INPUT_KINDS = {
    "DATASET-ARGO-GDAC-CORE-PROFILES": ("argo_observation_result", "observations"),
    "DATASET-NOAA-CRW-5KM-V3.1": ("grid_subset_result", "records"),
}
OPERATIONS = ("summary", "temporal_mean", "anomaly", "linear_trend")
GROUP_BY = {"day", "month"}
BASELINE_MODES = {"not_requested", "full_input_mean", "date_range"}


class AnalysisExecutorError(ValueError):
    pass


def create_analysis_plan(
    input_path: Path,
    *,
    variable: str,
    operations: Sequence[str],
    group_by: str = "day",
    baseline_mode: Optional[str] = None,
    baseline_start_date: Optional[str] = None,
    baseline_end_date: Optional[str] = None,
    target_units: Optional[str] = None,
    min_records: int = 1,
    min_time_points: int = 2,
    min_coverage_fraction: float = 0.0,
    dataset_match_path: Optional[Path] = None,
) -> Dict[str, Any]:
    source_path = _require_file(input_path, "Analysis input")
    payload = _read_json(source_path, "Analysis input")
    kind, record_key = _validate_normalized_input(payload)
    selected_variable = str(variable).strip()
    if not selected_variable:
        raise AnalysisExecutorError("variable must be a non-empty canonical name.")
    records = [
        item for item in payload[record_key]
        if isinstance(item, Mapping) and item.get("variable") == selected_variable
    ]
    if not records:
        raise AnalysisExecutorError(
            f"Variable {selected_variable!r} is not present in the normalized input."
        )
    _validate_record_provenance(records, payload["source"])
    source_units = _single_units(records)
    semantic_type = _semantic_type(selected_variable, records)
    unit_conversion = _resolve_unit_conversion(
        selected_variable, semantic_type, source_units, target_units
    )
    normalized_operations = _normalize_operations(operations)
    normalized_group = str(group_by).strip().lower()
    if normalized_group not in GROUP_BY:
        raise AnalysisExecutorError("group_by must be day or month.")
    baseline = _normalize_baseline(
        normalized_operations,
        baseline_mode,
        baseline_start_date,
        baseline_end_date,
    )
    gates = _quality_gates(
        min_records=min_records,
        min_time_points=min_time_points,
        min_coverage_fraction=min_coverage_fraction,
    )
    if "linear_trend" in normalized_operations and gates["min_time_points"] < 2:
        raise AnalysisExecutorError("linear_trend requires min_time_points of at least 2.")
    source = payload["source"]
    underlying_source = _require_file(Path(source["path"]), "Underlying observation source")
    if _sha256_file(underlying_source) != source["sha256"]:
        raise AnalysisExecutorError(
            "Underlying observation source SHA-256 does not match the normalized input."
        )
    coverage = _input_coverage(payload, kind)
    input_reference = {
        "path": str(source_path),
        "sha256": _sha256_file(source_path),
        "kind": kind,
        "schema_version": payload["schema_version"],
        "dataset_id": payload["dataset_id"],
        "source_path": str(underlying_source),
        "source_sha256": str(source["sha256"]),
        "selection": deepcopy(payload["query"]),
        "record_count": len(payload[record_key]),
        "selected_variable_record_count": len(records),
        "coverage_fraction": coverage,
    }
    dataset_match_reference = _dataset_match_reference(
        dataset_match_path, str(payload["dataset_id"])
    )
    configuration = {
        "input": input_reference,
        "dataset_match": dataset_match_reference,
        "variable": {
            "canonical_name": selected_variable,
            "semantic_type": semantic_type,
            "source_units": source_units,
        },
        "unit_conversion": unit_conversion,
        "operations": normalized_operations,
        "group_by": normalized_group,
        "baseline": baseline,
        "quality_gates": gates,
    }
    fingerprint = _fingerprint(configuration)
    plan = {
        "schema_version": PLAN_SCHEMA_VERSION,
        "plan_id": f"AP-{fingerprint[:20]}",
        "configuration_fingerprint": fingerprint,
        "status": "draft",
        "created_at": _utc_now(),
        "approved_at": None,
        **configuration,
        "expected_outputs": [
            "analysis-plan.json",
            "result.json",
            "environment.json",
            "analysis.py",
            "command.txt",
        ],
        "limitations": [
            "The plan analyzes only records already present in the normalized local input.",
            "Summary, anomaly, and trend operators do not establish causality.",
            "Temporal means are unweighted across records within each UTC period.",
        ],
    }
    validate_analysis_plan(plan)
    return plan


def approve_analysis_plan(plan: Mapping[str, Any]) -> Dict[str, Any]:
    validate_analysis_plan(plan)
    if plan["status"] != "draft":
        raise AnalysisExecutorError("Only a draft AnalysisPlan can be approved.")
    approved = deepcopy(dict(plan))
    approved["status"] = "approved"
    approved["approved_at"] = _utc_now()
    validate_analysis_plan(approved)
    return approved


def load_analysis_plan(path: Path) -> Dict[str, Any]:
    plan = _read_json(_require_file(path, "AnalysisPlan"), "AnalysisPlan")
    validate_analysis_plan(plan)
    return plan


def load_analysis_result(path: Path) -> Dict[str, Any]:
    result = _read_json(_require_file(path, "Analysis Result"), "Analysis Result")
    validate_analysis_result(result)
    return result


def validate_analysis_result(result: Any) -> None:
    if not isinstance(result, Mapping):
        raise AnalysisExecutorError("Analysis Result must be a JSON object.")
    expected = {
        "schema_version", "analysis_id", "plan_id", "configuration_fingerprint",
        "generated_at", "status", "dataset_id", "variable", "source_units",
        "output_units", "operations", "input", "quality", "summary",
        "temporal_series", "baseline", "anomalies", "trend", "errors",
        "limitations",
    }
    if set(result) != expected:
        missing = sorted(expected - set(result))
        extra = sorted(set(result) - expected)
        raise AnalysisExecutorError(
            f"Analysis Result fields are invalid; missing={missing}, extra={extra}."
        )
    if result["schema_version"] != RESULT_SCHEMA_VERSION:
        raise AnalysisExecutorError("Unsupported Analysis Result schema_version.")
    if result["status"] not in {"success", "failed"}:
        raise AnalysisExecutorError("Analysis Result status must be success or failed.")
    if not re.fullmatch(r"AN-[a-f0-9]{20}", str(result["analysis_id"])):
        raise AnalysisExecutorError("Analysis Result analysis_id has an invalid format.")
    if not re.fullmatch(r"AP-[a-f0-9]{20}", str(result["plan_id"])):
        raise AnalysisExecutorError("Analysis Result plan_id has an invalid format.")
    if not re.fullmatch(r"[a-f0-9]{64}", str(result["configuration_fingerprint"])):
        raise AnalysisExecutorError("Analysis Result fingerprint has an invalid format.")
    _validate_iso_datetime(result["generated_at"], "generated_at")
    if result["dataset_id"] not in INPUT_KINDS:
        raise AnalysisExecutorError("Analysis Result dataset_id is unsupported.")
    if not isinstance(result["operations"], list) or not result["operations"]:
        raise AnalysisExecutorError("Analysis Result operations must be non-empty.")
    if set(result["operations"]) - set(OPERATIONS):
        raise AnalysisExecutorError("Analysis Result contains unsupported operations.")
    quality = result["quality"]
    if not isinstance(quality, Mapping) or not isinstance(quality.get("passed"), bool):
        raise AnalysisExecutorError("Analysis Result quality is invalid.")
    if result["status"] == "success" and (not quality["passed"] or result["errors"]):
        raise AnalysisExecutorError("Successful Analysis Result has inconsistent quality or errors.")
    if result["status"] == "failed" and quality["passed"] and not result["errors"]:
        raise AnalysisExecutorError("Failed Analysis Result has no recorded failure.")


def verify_analysis_result(
    plan: Mapping[str, Any], result: Mapping[str, Any]
) -> Dict[str, Any]:
    """Recompute a deterministic result and reject altered plans, inputs, or results."""
    validate_analysis_plan(plan)
    validate_analysis_result(result)
    if plan["status"] != "approved":
        raise AnalysisExecutorError("AnalysisPlan must be approved for result verification.")
    identity_pairs = (
        ("plan_id", plan["plan_id"]),
        ("configuration_fingerprint", plan["configuration_fingerprint"]),
        ("dataset_id", plan["input"]["dataset_id"]),
        ("variable", plan["variable"]["canonical_name"]),
    )
    for field, expected in identity_pairs:
        if result[field] != expected:
            raise AnalysisExecutorError(
                f"Analysis Result {field} does not match the approved plan."
            )
    recomputed = _execute(plan)
    if recomputed["status"] != "success":
        detail = "; ".join(recomputed["errors"]) or "deterministic replay failed"
        raise AnalysisExecutorError(
            f"Analysis Result cannot be verified against current inputs: {detail}"
        )
    if result["status"] != "success":
        raise AnalysisExecutorError("Only a successful Analysis Result can be validated.")
    observed = deepcopy(dict(result))
    expected_result = deepcopy(recomputed)
    observed.pop("generated_at", None)
    expected_result.pop("generated_at", None)
    if observed != expected_result:
        raise AnalysisExecutorError(
            "Analysis Result differs from deterministic replay of the approved plan."
        )
    return recomputed


def validate_analysis_plan(plan: Any) -> None:
    if not isinstance(plan, Mapping):
        raise AnalysisExecutorError("AnalysisPlan must be a JSON object.")
    expected = {
        "schema_version", "plan_id", "configuration_fingerprint", "status",
        "created_at", "approved_at", "input", "dataset_match", "variable",
        "unit_conversion", "operations", "group_by", "baseline",
        "quality_gates", "expected_outputs", "limitations",
    }
    if set(plan) != expected:
        missing = sorted(expected - set(plan))
        extra = sorted(set(plan) - expected)
        raise AnalysisExecutorError(
            f"AnalysisPlan fields are invalid; missing={missing}, extra={extra}."
        )
    if plan["schema_version"] != PLAN_SCHEMA_VERSION:
        raise AnalysisExecutorError("Unsupported AnalysisPlan schema_version.")
    if plan["status"] not in {"draft", "approved"}:
        raise AnalysisExecutorError("AnalysisPlan status must be draft or approved.")
    if not re.fullmatch(r"AP-[a-f0-9]{20}", str(plan["plan_id"])):
        raise AnalysisExecutorError("AnalysisPlan plan_id has an invalid format.")
    if not re.fullmatch(r"[a-f0-9]{64}", str(plan["configuration_fingerprint"])):
        raise AnalysisExecutorError("AnalysisPlan fingerprint has an invalid format.")
    configuration = _configuration_from_plan(plan)
    expected_fingerprint = _fingerprint(configuration)
    if plan["configuration_fingerprint"] != expected_fingerprint:
        raise AnalysisExecutorError("AnalysisPlan configuration fingerprint mismatch.")
    if plan["plan_id"] != f"AP-{expected_fingerprint[:20]}":
        raise AnalysisExecutorError("AnalysisPlan plan_id does not match its configuration.")
    if plan["status"] == "approved" and not plan["approved_at"]:
        raise AnalysisExecutorError("Approved AnalysisPlan is missing approved_at.")
    if plan["status"] == "draft" and plan["approved_at"] is not None:
        raise AnalysisExecutorError("Draft AnalysisPlan cannot have approved_at.")
    _validate_iso_datetime(plan["created_at"], "created_at")
    if plan["approved_at"] is not None:
        _validate_iso_datetime(plan["approved_at"], "approved_at")
    _validate_plan_configuration(configuration)
    if plan["expected_outputs"] != [
        "analysis-plan.json", "result.json", "environment.json", "analysis.py", "command.txt"
    ]:
        raise AnalysisExecutorError("AnalysisPlan expected_outputs are unsupported.")
    if not isinstance(plan["limitations"], list) or not plan["limitations"]:
        raise AnalysisExecutorError("AnalysisPlan limitations must be a non-empty array.")


def write_analysis_plan(path: Path, plan: Mapping[str, Any]) -> Path:
    validate_analysis_plan(plan)
    return _write_json_new(path, plan)


def execute_analysis_plan(plan_path: Path, output_dir: Path) -> Tuple[Dict[str, Any], Path]:
    plan_source = _require_file(plan_path, "AnalysisPlan")
    plan = load_analysis_plan(plan_source)
    if plan["status"] != "approved":
        raise AnalysisExecutorError("AnalysisPlan must be approved before execution.")
    run_dir = Path(output_dir)
    if run_dir.exists():
        raise AnalysisExecutorError(f"Refusing to overwrite existing output directory: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=False)
    _write_json_new(run_dir / "analysis-plan.json", plan)
    _write_json_new(run_dir / "environment.json", _environment_record())
    (run_dir / "analysis.py").write_text(_reproduction_script(), encoding="utf-8")
    (run_dir / "command.txt").write_text(
        "python analysis.py --output-dir <new-output-directory>\n", encoding="utf-8"
    )
    result = _execute(plan)
    _write_json_new(run_dir / "result.json", result)
    return result, run_dir


def _execute(plan: Mapping[str, Any]) -> Dict[str, Any]:
    base = _base_result(plan)
    try:
        dataset_match_reference = plan["dataset_match"]
        if dataset_match_reference is not None:
            dataset_match_path = _require_file(
                Path(dataset_match_reference["path"]), "Dataset Match"
            )
            if _sha256_file(dataset_match_path) != dataset_match_reference["sha256"]:
                raise AnalysisExecutorError(
                    "Dataset Match SHA-256 does not match the approved plan."
                )
            dataset_match = _read_json(dataset_match_path, "Dataset Match")
            if (
                dataset_match.get("match_id") != dataset_match_reference["match_id"]
                or (dataset_match.get("claim") or {}).get("claim_id")
                != dataset_match_reference["claim_id"]
            ):
                raise AnalysisExecutorError(
                    "Dataset Match identity does not match the approved plan."
                )
        input_path = _require_file(Path(plan["input"]["path"]), "Normalized analysis input")
        actual_input_hash = _sha256_file(input_path)
        if actual_input_hash != plan["input"]["sha256"]:
            raise AnalysisExecutorError("Normalized input SHA-256 does not match the approved plan.")
        payload = _read_json(input_path, "Normalized analysis input")
        kind, record_key = _validate_normalized_input(payload)
        if kind != plan["input"]["kind"] or payload["dataset_id"] != plan["input"]["dataset_id"]:
            raise AnalysisExecutorError("Normalized input identity does not match the approved plan.")
        source = payload["source"]
        if source["sha256"] != plan["input"]["source_sha256"]:
            raise AnalysisExecutorError("Normalized input source SHA-256 changed.")
        source_path = _require_file(Path(source["path"]), "Underlying observation source")
        if _sha256_file(source_path) != source["sha256"]:
            raise AnalysisExecutorError("Underlying observation source SHA-256 mismatch.")
        records = [
            item for item in payload[record_key]
            if item.get("variable") == plan["variable"]["canonical_name"]
        ]
        _validate_record_provenance(records, source)
        units = _single_units(records)
        if units != plan["variable"]["source_units"]:
            raise AnalysisExecutorError("Input units do not match the approved plan.")
        converted = [
            {
                "observed_at": _parse_observed_at(item["observed_at"]),
                "value": _convert_value(float(item["value"]), plan["unit_conversion"]),
            }
            for item in records
        ]
        coverage = _input_coverage(payload, kind)
        series = _temporal_means(converted, plan["group_by"])
        quality = _quality_checks(plan, len(converted), len(series), coverage)
        base["input"] = {
            "path": str(input_path),
            "sha256": actual_input_hash,
            "source_path": str(source_path),
            "source_sha256": str(source["sha256"]),
            "records_available": len(payload[record_key]),
            "records_selected": len(converted),
            "coverage_fraction": coverage,
        }
        base["quality"] = quality
        failed_checks = [item for item in quality["checks"] if not item["passed"]]
        if failed_checks:
            base["errors"] = [item["message"] for item in failed_checks]
            return base
        operations = set(plan["operations"])
        if "summary" in operations:
            base["summary"] = _summary([item["value"] for item in converted])
        if operations.intersection({"temporal_mean", "anomaly", "linear_trend"}):
            base["temporal_series"] = series
        if "anomaly" in operations:
            baseline_records = _baseline_records(converted, plan["baseline"])
            if not baseline_records:
                base["quality"]["passed"] = False
                base["quality"]["checks"].append(
                    {
                        "name": "baseline_records",
                        "passed": False,
                        "actual": 0,
                        "required": 1,
                        "message": "No records fall inside the approved anomaly baseline.",
                    }
                )
                base["errors"] = ["No records fall inside the approved anomaly baseline."]
                return base
            baseline_mean = _mean([item["value"] for item in baseline_records])
            base["baseline"] = {
                "mode": plan["baseline"]["mode"],
                "start_date": plan["baseline"]["start_date"],
                "end_date": plan["baseline"]["end_date"],
                "record_count": len(baseline_records),
                "mean": _rounded(baseline_mean),
            }
            base["anomalies"] = [
                {
                    "period": item["period"],
                    "record_count": item["record_count"],
                    "value": _rounded(item["mean"] - baseline_mean),
                }
                for item in series
            ]
        if "linear_trend" in operations:
            base["trend"] = _linear_trend(series)
        base["status"] = "success"
        return base
    except (AnalysisExecutorError, FileNotFoundError, OSError, KeyError, TypeError, ValueError) as exc:
        base["errors"] = [str(exc)]
        return base


def _base_result(plan: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "analysis_id": _stable_id("AN", plan["plan_id"], plan["input"]["sha256"]),
        "plan_id": plan["plan_id"],
        "configuration_fingerprint": plan["configuration_fingerprint"],
        "generated_at": _utc_now(),
        "status": "failed",
        "dataset_id": plan["input"]["dataset_id"],
        "variable": plan["variable"]["canonical_name"],
        "source_units": plan["variable"]["source_units"],
        "output_units": plan["unit_conversion"]["to_units"],
        "operations": list(plan["operations"]),
        "input": {
            "path": plan["input"]["path"],
            "sha256": plan["input"]["sha256"],
            "source_path": plan["input"]["source_path"],
            "source_sha256": plan["input"]["source_sha256"],
            "records_available": 0,
            "records_selected": 0,
            "coverage_fraction": None,
        },
        "quality": {
            "passed": False,
            "thresholds": deepcopy(plan["quality_gates"]),
            "checks": [],
        },
        "summary": None,
        "temporal_series": [],
        "baseline": None,
        "anomalies": [],
        "trend": None,
        "errors": [],
        "limitations": [
            "Results apply only to the frozen normalized input and source file.",
            "The linear trend is descriptive and does not establish causality or significance.",
            "No spatial weighting or sampling-bias correction is applied in version 1.",
        ],
    }


def _quality_checks(
    plan: Mapping[str, Any], record_count: int, time_points: int, coverage: Optional[float]
) -> Dict[str, Any]:
    gates = plan["quality_gates"]
    checks = []
    records_pass = record_count >= gates["min_records"]
    checks.append({
        "name": "record_count",
        "passed": records_pass,
        "actual": record_count,
        "required": gates["min_records"],
        "message": (
            "Record count meets the approved minimum."
            if records_pass else "Record count is below the approved minimum."
        ),
    })
    needs_time = bool(set(plan["operations"]).intersection({"temporal_mean", "anomaly", "linear_trend"}))
    required_time = gates["min_time_points"] if needs_time else 0
    time_pass = time_points >= required_time
    checks.append({
        "name": "time_points",
        "passed": time_pass,
        "actual": time_points,
        "required": required_time,
        "message": (
            "Independent time points meet the approved minimum."
            if time_pass else "Independent time points are below the approved minimum."
        ),
    })
    coverage_required = gates["min_coverage_fraction"]
    coverage_pass = coverage_required == 0 or (
        coverage is not None and coverage >= coverage_required
    )
    checks.append({
        "name": "coverage_fraction",
        "passed": coverage_pass,
        "actual": coverage,
        "required": coverage_required,
        "message": (
            "Coverage meets the approved minimum."
            if coverage_pass else "Coverage is unavailable or below the approved minimum."
        ),
    })
    return {
        "passed": all(item["passed"] for item in checks),
        "thresholds": deepcopy(gates),
        "checks": checks,
    }


def _summary(values: Sequence[float]) -> Dict[str, Any]:
    mean = _mean(values)
    variance = math.fsum((value - mean) ** 2 for value in values) / len(values)
    return {
        "record_count": len(values),
        "minimum": _rounded(min(values)),
        "maximum": _rounded(max(values)),
        "mean": _rounded(mean),
        "population_stddev": _rounded(math.sqrt(variance)),
    }


def _temporal_means(records: Sequence[Mapping[str, Any]], group_by: str) -> List[Dict[str, Any]]:
    groups: Dict[str, List[float]] = {}
    bounds: Dict[str, List[datetime]] = {}
    for item in records:
        observed_at = item["observed_at"]
        period = observed_at.strftime("%Y-%m-%d" if group_by == "day" else "%Y-%m")
        groups.setdefault(period, []).append(float(item["value"]))
        bounds.setdefault(period, []).append(observed_at)
    output = []
    for period in sorted(groups):
        timestamps = bounds[period]
        output.append({
            "period": period,
            "start": _iso(min(timestamps)),
            "end": _iso(max(timestamps)),
            "record_count": len(groups[period]),
            "mean": _rounded(_mean(groups[period])),
        })
    return output


def _baseline_records(
    records: Sequence[Mapping[str, Any]], baseline: Mapping[str, Any]
) -> List[Mapping[str, Any]]:
    if baseline["mode"] == "full_input_mean":
        return list(records)
    start = datetime.fromisoformat(baseline["start_date"] + "T00:00:00+00:00")
    end = datetime.fromisoformat(baseline["end_date"] + "T23:59:59.999999+00:00")
    return [item for item in records if start <= item["observed_at"] <= end]


def _linear_trend(series: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    if len(series) < 2:
        raise AnalysisExecutorError("Linear trend requires at least two time points.")
    timestamps = [_parse_observed_at(item["start"]) for item in series]
    origin = min(timestamps)
    x = [(value - origin).total_seconds() / 86400.0 for value in timestamps]
    y = [float(item["mean"]) for item in series]
    x_mean, y_mean = _mean(x), _mean(y)
    ss_x = math.fsum((value - x_mean) ** 2 for value in x)
    if math.isclose(ss_x, 0.0):
        raise AnalysisExecutorError("Linear trend time axis has zero variance.")
    slope = math.fsum((xv - x_mean) * (yv - y_mean) for xv, yv in zip(x, y)) / ss_x
    intercept = y_mean - slope * x_mean
    predictions = [intercept + slope * value for value in x]
    residual = math.fsum((actual - predicted) ** 2 for actual, predicted in zip(y, predictions))
    total = math.fsum((actual - y_mean) ** 2 for actual in y)
    r_squared = 1.0 if math.isclose(total, 0.0) and math.isclose(residual, 0.0) else (
        0.0 if math.isclose(total, 0.0) else 1.0 - residual / total
    )
    return {
        "method": "ordinary_least_squares_on_temporal_means",
        "time_origin": _iso(origin),
        "time_points": len(series),
        "slope_per_day": _rounded(slope),
        "slope_per_year": _rounded(slope * 365.2425),
        "intercept_at_origin": _rounded(intercept),
        "r_squared": _rounded(r_squared),
    }


def _validate_normalized_input(payload: Any) -> Tuple[str, str]:
    if not isinstance(payload, Mapping):
        raise AnalysisExecutorError("Normalized analysis input must be a JSON object.")
    for name in ("schema_version", "dataset_id", "status", "source", "query", "summary"):
        if name not in payload:
            raise AnalysisExecutorError(f"Normalized analysis input is missing {name}.")
    if payload["schema_version"] != "1.0" or payload["status"] != "success":
        raise AnalysisExecutorError("Normalized analysis input must be a successful version 1.0 result.")
    dataset_id = str(payload["dataset_id"])
    if dataset_id not in INPUT_KINDS:
        raise AnalysisExecutorError(f"Unsupported normalized dataset_id {dataset_id!r}.")
    kind, record_key = INPUT_KINDS[dataset_id]
    if record_key not in payload or not isinstance(payload[record_key], list):
        raise AnalysisExecutorError(f"Normalized analysis input is missing {record_key} records.")
    source = payload["source"]
    if not isinstance(source, Mapping) or not re.fullmatch(r"[a-f0-9]{64}", str(source.get("sha256", ""))):
        raise AnalysisExecutorError("Normalized analysis input has an invalid source reference.")
    return kind, record_key


def _dataset_match_reference(path: Optional[Path], dataset_id: str) -> Optional[Dict[str, Any]]:
    if path is None:
        return None
    source = _require_file(path, "Dataset Match")
    payload = _read_json(source, "Dataset Match")
    if payload.get("schema_version") != "1.0" or not re.fullmatch(r"DM-[a-f0-9]{20}", str(payload.get("match_id", ""))):
        raise AnalysisExecutorError("Dataset Match has an invalid identity.")
    candidates = list(payload.get("recommendations") or []) + list(payload.get("partial_matches") or [])
    if dataset_id not in {item.get("dataset_id") for item in candidates if isinstance(item, Mapping)}:
        raise AnalysisExecutorError(
            f"Dataset {dataset_id!r} is not a recommended or partial Dataset Match candidate."
        )
    claim = payload.get("claim") or {}
    return {
        "path": str(source),
        "sha256": _sha256_file(source),
        "match_id": payload["match_id"],
        "claim_id": claim.get("claim_id"),
        "claim_fingerprint_sha256": claim.get("fingerprint_sha256"),
    }


def _normalize_operations(operations: Sequence[str]) -> List[str]:
    requested = {str(value).strip().lower().replace("-", "_") for value in operations}
    if not requested:
        raise AnalysisExecutorError("At least one analysis operation is required.")
    unsupported = sorted(requested - set(OPERATIONS))
    if unsupported:
        raise AnalysisExecutorError(f"Unsupported analysis operations: {', '.join(unsupported)}.")
    return [value for value in OPERATIONS if value in requested]


def _normalize_baseline(
    operations: Sequence[str],
    mode: Optional[str],
    start_date: Optional[str],
    end_date: Optional[str],
) -> Dict[str, Any]:
    normalized = str(mode or "not_requested").strip().lower().replace("-", "_")
    if normalized not in BASELINE_MODES:
        raise AnalysisExecutorError("baseline must be full-input-mean or date-range.")
    if "anomaly" in operations and normalized == "not_requested":
        raise AnalysisExecutorError("An anomaly operation requires an explicit baseline.")
    if normalized == "date_range":
        if not start_date or not end_date:
            raise AnalysisExecutorError("date-range baseline requires start and end dates.")
        start = _parse_date(start_date, "baseline_start_date")
        end = _parse_date(end_date, "baseline_end_date")
        if start > end:
            raise AnalysisExecutorError("baseline start date must not exceed end date.")
        return {"mode": normalized, "start_date": start, "end_date": end}
    if start_date or end_date:
        raise AnalysisExecutorError("Baseline dates require baseline mode date-range.")
    return {"mode": normalized, "start_date": None, "end_date": None}


def _quality_gates(
    *, min_records: int, min_time_points: int, min_coverage_fraction: float
) -> Dict[str, Any]:
    if int(min_records) < 1:
        raise AnalysisExecutorError("min_records must be at least 1.")
    if int(min_time_points) < 1:
        raise AnalysisExecutorError("min_time_points must be at least 1.")
    coverage = float(min_coverage_fraction)
    if not 0 <= coverage <= 1:
        raise AnalysisExecutorError("min_coverage_fraction must be between 0 and 1.")
    return {
        "min_records": int(min_records),
        "min_time_points": int(min_time_points),
        "min_coverage_fraction": coverage,
    }


def _resolve_unit_conversion(
    variable: str, semantic_type: str, source_units: str, target_units: Optional[str]
) -> Dict[str, str]:
    requested = str(target_units or source_units).strip()
    normalized = requested.lower().replace("°", "").replace(" ", "_")
    if requested == source_units or normalized == source_units.lower():
        return {"from_units": source_units, "to_units": source_units, "method": "identity"}
    if source_units == "degree_C" and normalized in {"k", "kelvin"}:
        if semantic_type != "absolute_temperature":
            raise AnalysisExecutorError(
                "Celsius-to-kelvin offset is allowed only for absolute temperature variables."
            )
        return {"from_units": source_units, "to_units": "K", "method": "add_273.15"}
    if source_units == "dbar" and normalized in {"pa", "pascal", "pascals"}:
        return {"from_units": source_units, "to_units": "Pa", "method": "multiply_10000"}
    raise AnalysisExecutorError(
        f"Unsupported unit conversion for {variable}: {source_units!r} to {requested!r}."
    )


def _convert_value(value: float, conversion: Mapping[str, str]) -> float:
    if not math.isfinite(value):
        raise AnalysisExecutorError("Analysis input contains a non-finite value.")
    method = conversion["method"]
    if method == "identity":
        return value
    if method == "add_273.15":
        return value + 273.15
    if method == "multiply_10000":
        return value * 10000.0
    raise AnalysisExecutorError(f"Unsupported unit conversion method {method!r}.")


def _semantic_type(variable: str, records: Sequence[Mapping[str, Any]]) -> str:
    values = {str(item.get("semantic_type")) for item in records if item.get("semantic_type")}
    if len(values) > 1:
        raise AnalysisExecutorError("Selected records contain mixed semantic types.")
    if values:
        return next(iter(values))
    return {
        "sea_water_temperature": "absolute_temperature",
        "sea_water_practical_salinity": "salinity",
        "sea_water_pressure": "pressure",
    }.get(variable, "unknown")


def _single_units(records: Sequence[Mapping[str, Any]]) -> str:
    units = {str(item.get("units", "")).strip() for item in records}
    if "" in units or len(units) != 1:
        raise AnalysisExecutorError("Selected records must contain one non-empty unit.")
    return next(iter(units))


def _validate_record_provenance(
    records: Sequence[Mapping[str, Any]], source: Mapping[str, Any]
) -> None:
    source_hash = str(source["sha256"])
    mismatched = [
        item for item in records if str(item.get("source_sha256", "")) != source_hash
    ]
    if mismatched:
        raise AnalysisExecutorError(
            "Selected records contain source SHA-256 values that do not match the input source."
        )


def _input_coverage(payload: Mapping[str, Any], kind: str) -> Optional[float]:
    if kind == "grid_subset_result":
        value = payload["summary"].get("coverage_fraction")
        return float(value) if value is not None else None
    return None


def _configuration_from_plan(plan: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "input": deepcopy(plan["input"]),
        "dataset_match": deepcopy(plan["dataset_match"]),
        "variable": deepcopy(plan["variable"]),
        "unit_conversion": deepcopy(plan["unit_conversion"]),
        "operations": list(plan["operations"]),
        "group_by": plan["group_by"],
        "baseline": deepcopy(plan["baseline"]),
        "quality_gates": deepcopy(plan["quality_gates"]),
    }


def _validate_plan_configuration(configuration: Mapping[str, Any]) -> None:
    input_reference = configuration["input"]
    if input_reference.get("kind") not in {value[0] for value in INPUT_KINDS.values()}:
        raise AnalysisExecutorError("AnalysisPlan input kind is unsupported.")
    if input_reference.get("dataset_id") not in INPUT_KINDS:
        raise AnalysisExecutorError("AnalysisPlan dataset_id is unsupported.")
    for name in ("sha256", "source_sha256"):
        if not re.fullmatch(r"[a-f0-9]{64}", str(input_reference.get(name, ""))):
            raise AnalysisExecutorError(f"AnalysisPlan input {name} is invalid.")
    operations = configuration["operations"]
    if operations != _normalize_operations(operations):
        raise AnalysisExecutorError("AnalysisPlan operations are not canonical.")
    if configuration["group_by"] not in GROUP_BY:
        raise AnalysisExecutorError("AnalysisPlan group_by is unsupported.")
    baseline = configuration["baseline"]
    if baseline.get("mode") not in BASELINE_MODES:
        raise AnalysisExecutorError("AnalysisPlan baseline is unsupported.")
    _quality_gates(**configuration["quality_gates"])
    conversion = configuration["unit_conversion"]
    if conversion.get("method") not in {"identity", "add_273.15", "multiply_10000"}:
        raise AnalysisExecutorError("AnalysisPlan unit conversion is unsupported.")


def _environment_record() -> Dict[str, Any]:
    packages = {}
    for package in ("oceangraph-cli", "numpy", "scipy"):
        try:
            packages[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            packages[package] = "not-installed"
    return {
        "schema_version": "1.0",
        "generated_at": _utc_now(),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "executable": sys.executable,
        "packages": packages,
        "randomness_used": False,
        "random_seed": None,
        "network_requests": 0,
        "oceangraph_api_calls": 0,
        "model_calls": 0,
    }


def _reproduction_script() -> str:
    return '''#!/usr/bin/env python3
"""Replay an approved OceanGraph AnalysisPlan with the installed executor."""
import argparse
from pathlib import Path
from oceangraph.analysis_executor import execute_analysis_plan

parser = argparse.ArgumentParser()
parser.add_argument("--output-dir", required=True)
args = parser.parse_args()
result, run_dir = execute_analysis_plan(
    Path(__file__).with_name("analysis-plan.json"), Path(args.output_dir)
)
print(f"status={result['status']} output={run_dir}")
raise SystemExit(0 if result["status"] == "success" else 6)
'''


def _read_json(path: Path, label: str) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AnalysisExecutorError(f"{label} is not valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise AnalysisExecutorError(f"{label} must be a JSON object.")
    return value


def _write_json_new(path: Path, payload: Mapping[str, Any]) -> Path:
    output = Path(path)
    if output.exists():
        raise AnalysisExecutorError(f"Refusing to overwrite existing output: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    if temporary.exists():
        raise AnalysisExecutorError(f"Temporary output already exists: {temporary}")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(output)
    return output


def _require_file(path: Path, label: str) -> Path:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"{label} not found: {source}")
    return source.resolve()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fingerprint(value: Mapping[str, Any]) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _stable_id(prefix: str, *parts: Any) -> str:
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"{prefix}-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]}"


def _parse_observed_at(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise AnalysisExecutorError(f"Invalid observed_at timestamp {value!r}.") from exc
    if parsed.tzinfo is None:
        raise AnalysisExecutorError("observed_at timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _parse_date(value: str, name: str) -> str:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date().isoformat()
    except ValueError as exc:
        raise AnalysisExecutorError(f"{name} must use YYYY-MM-DD.") from exc


def _validate_iso_datetime(value: Any, name: str) -> None:
    _parse_observed_at(str(value))


def _mean(values: Sequence[float]) -> float:
    if not values:
        raise AnalysisExecutorError("Cannot calculate a mean from zero values.")
    return math.fsum(values) / len(values)


def _rounded(value: float) -> float:
    return round(float(value), 12)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
