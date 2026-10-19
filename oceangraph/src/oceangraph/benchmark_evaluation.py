from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile
from typing import Any, Dict, Iterable, Mapping, Sequence


SCHEMA_VERSION = "1.0"
ARM_IDS = {"single_retrieval", "workspace_multiround", "graph_augmented", "claim_observation"}
CATEGORIES = {"literature", "event", "claim", "data_analysis"}
RELATIONS = {"supports", "contradicts", "qualifies", "related_only", "insufficient"}
METRIC_DIRECTIONS = {
    "retrieval_precision": "higher",
    "reference_coverage": "higher",
    "unique_evidence_gain": "higher",
    "duplicate_rate": "lower",
    "citation_resolvability": "higher",
    "claim_relation_macro_f1": "higher",
    "provenance_completeness": "higher",
    "unknown_preservation": "higher",
    "graph_reference_closure": "higher",
    "analysis_reproducibility": "higher",
    "api_requests": "lower",
    "model_calls": "lower",
    "wall_time_seconds": "lower",
}
METRIC_IDS = set(METRIC_DIRECTIONS)


class BenchmarkEvaluationError(ValueError):
    pass


def load_json_object(path: str | Path) -> Dict[str, Any]:
    source = Path(path)
    try:
        value = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BenchmarkEvaluationError(f"Cannot read JSON object: {source}") from exc
    if not isinstance(value, dict):
        raise BenchmarkEvaluationError(f"Expected JSON object: {source}")
    return value


def evaluate_benchmark(
    task_manifest_path: str | Path,
    reference_set_path: str | Path,
    prediction_package_path: str | Path,
) -> Dict[str, Any]:
    manifest_path = Path(task_manifest_path)
    references_path = Path(reference_set_path)
    predictions_path = Path(prediction_package_path)
    manifest = load_json_object(manifest_path)
    references = load_json_object(references_path)
    predictions = load_json_object(predictions_path)
    validate_task_manifest(manifest)
    validate_reference_set(references)
    validate_prediction_package(predictions)
    benchmark_id = str(manifest["benchmark_id"])
    if references["benchmark_id"] != benchmark_id or predictions["benchmark_id"] != benchmark_id:
        raise BenchmarkEvaluationError("benchmark_id differs across task, reference, and prediction inputs.")

    task_by_id = {item["task_id"]: item for item in manifest["tasks"]}
    reference_by_id = {item["task_id"]: item for item in references["cases"]}
    prediction_lists: Dict[str, list[Mapping[str, Any]]] = {}
    global_errors = []
    for item in predictions["items"]:
        task_id = str(item["task_id"])
        prediction_lists.setdefault(task_id, []).append(item)
        if task_id not in task_by_id:
            global_errors.append(f"unknown_prediction_task:{task_id}")
    for task_id in reference_by_id:
        if task_id not in task_by_id:
            global_errors.append(f"unknown_reference_task:{task_id}")

    item_results = []
    for task in manifest["tasks"]:
        task_id = task["task_id"]
        if predictions["arm"] not in task["allowed_arms"]:
            item_results.append(_excluded_item(task, "arm_not_applicable"))
            continue
        reference = reference_by_id.get(task_id)
        candidates = prediction_lists.get(task_id, [])
        if reference is None:
            item_results.append(_invalid_item(task, "missing_reference"))
            continue
        if not candidates:
            item_results.append(_invalid_item(task, "missing_prediction"))
            continue
        if len(candidates) != 1:
            item_results.append(_invalid_item(task, "duplicate_prediction"))
            continue
        prediction = candidates[0]
        if prediction["status"] == "failed":
            item_results.append(_invalid_item(task, "prediction_failed"))
            continue
        item_results.append(_evaluate_item(task, reference, prediction))

    counts = {
        "selected": len(manifest["tasks"]),
        "evaluated": sum(item["status"] == "evaluated" for item in item_results),
        "invalid": sum(item["status"] == "invalid" for item in item_results),
        "excluded": sum(item["status"] == "excluded" for item in item_results),
    }
    aggregate = _aggregate(item_results)
    status = (
        "failed"
        if counts["evaluated"] == 0
        else "partial"
        if counts["invalid"] or global_errors
        else "success"
    )
    input_sha256 = {
        "task_manifest": _sha256_file(manifest_path),
        "reference_set": _sha256_file(references_path),
        "prediction_package": _sha256_file(predictions_path),
    }
    evaluation_id = "BE-" + _digest(
        {
            "benchmark_id": benchmark_id,
            "run_id": predictions["run_id"],
            "arm": predictions["arm"],
            "input_sha256": input_sha256,
        }
    )[:20]
    return {
        "schema_version": SCHEMA_VERSION,
        "evaluation_id": evaluation_id,
        "benchmark_id": benchmark_id,
        "run_id": predictions["run_id"],
        "arm": predictions["arm"],
        "status": status,
        "input_sha256": input_sha256,
        "counts": counts,
        "items": item_results,
        "aggregate": aggregate,
        "global_errors": sorted(global_errors),
    }


def write_evaluation(output_dir: str | Path, result: Mapping[str, Any]) -> Path:
    target = Path(output_dir)
    if target.exists():
        raise BenchmarkEvaluationError(f"Evaluation output already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=target.parent))
    try:
        _write_json(temporary / "evaluation.json", result)
        with (temporary / "per-sample.jsonl").open("w", encoding="utf-8") as handle:
            for item in result["items"]:
                handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
        _write_csv(temporary / "summary.csv", result)
        (temporary / "errors.md").write_text(_render_errors(result), encoding="utf-8")
        temporary.replace(target)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return target


def validate_task_manifest(value: Mapping[str, Any]) -> None:
    _require_top(value, {"schema_version", "benchmark_id", "benchmark_version", "tasks"}, "task manifest")
    if value["schema_version"] != SCHEMA_VERSION:
        raise BenchmarkEvaluationError("Unsupported task manifest schema_version.")
    tasks = _require_list(value["tasks"], "tasks", minimum=1)
    seen = set()
    for task in tasks:
        _require_mapping(task, "task")
        _require_top(task, {"task_id", "category", "question", "allowed_arms", "required_metrics", "inputs"}, "task")
        task_id = _nonempty(task["task_id"], "task_id")
        if task_id in seen:
            raise BenchmarkEvaluationError(f"Duplicate task_id: {task_id}")
        seen.add(task_id)
        if task["category"] not in CATEGORIES:
            raise BenchmarkEvaluationError(f"Invalid task category: {task_id}")
        _nonempty(task["question"], f"question:{task_id}")
        arms = set(_unique_string_list(task["allowed_arms"], f"allowed_arms:{task_id}", minimum=1))
        if not arms.issubset(ARM_IDS):
            raise BenchmarkEvaluationError(f"Invalid allowed arm: {task_id}")
        metrics = set(_unique_string_list(task["required_metrics"], f"required_metrics:{task_id}", minimum=1))
        if not metrics.issubset(METRIC_IDS):
            raise BenchmarkEvaluationError(f"Invalid required metric: {task_id}")
        for input_ref in _require_list(task["inputs"], f"inputs:{task_id}"):
            _require_mapping(input_ref, "input reference")
            _require_top(input_ref, {"name", "sha256"}, "input reference")
            _nonempty(input_ref["name"], "input name")
            _sha256(input_ref["sha256"], "input sha256")


def validate_reference_set(value: Mapping[str, Any]) -> None:
    _require_top(value, {"schema_version", "benchmark_id", "cases"}, "reference set")
    if value["schema_version"] != SCHEMA_VERSION:
        raise BenchmarkEvaluationError("Unsupported reference set schema_version.")
    seen = set()
    for case in _require_list(value["cases"], "reference cases", minimum=1):
        _require_mapping(case, "reference case")
        required = {
            "task_id", "applicable_metrics", "document_labels", "reference_evidence_ids",
            "relation_labels", "required_provenance_paths", "expected_unknowns", "analysis",
            "success_thresholds",
        }
        _require_top(case, required, "reference case")
        task_id = _nonempty(case["task_id"], "reference task_id")
        if task_id in seen:
            raise BenchmarkEvaluationError(f"Duplicate reference task_id: {task_id}")
        seen.add(task_id)
        metrics = set(_unique_string_list(case["applicable_metrics"], f"applicable_metrics:{task_id}", minimum=1))
        if not metrics.issubset(METRIC_IDS):
            raise BenchmarkEvaluationError(f"Invalid applicable metric: {task_id}")
        _validate_string_mapping(case["document_labels"], {"relevant", "irrelevant"}, "document_labels")
        _unique_string_list(case["reference_evidence_ids"], "reference_evidence_ids")
        _validate_string_mapping(case["relation_labels"], RELATIONS, "relation_labels")
        for path in _string_list(case["required_provenance_paths"], "required_provenance_paths"):
            if not path.startswith("/"):
                raise BenchmarkEvaluationError(f"Provenance path must be a JSON pointer: {path}")
        _validate_string_mapping(case["expected_unknowns"], None, "expected_unknowns")
        analysis = _require_mapping(case["analysis"], "analysis reference")
        _require_top(analysis, {"required_metric_keys", "metric_tolerances"}, "analysis reference")
        keys = _unique_string_list(analysis["required_metric_keys"], "required_metric_keys")
        tolerances = _require_mapping(analysis["metric_tolerances"], "metric_tolerances")
        if set(keys) != set(tolerances):
            raise BenchmarkEvaluationError(f"Analysis metric keys and tolerances differ: {task_id}")
        for tolerance in tolerances.values():
            if not _is_number(tolerance) or float(tolerance) < 0:
                raise BenchmarkEvaluationError(f"Invalid analysis tolerance: {task_id}")
        thresholds = _require_mapping(case["success_thresholds"], "success_thresholds")
        if not thresholds:
            raise BenchmarkEvaluationError(f"success_thresholds cannot be empty: {task_id}")
        for metric_id, threshold in thresholds.items():
            if metric_id not in metrics:
                raise BenchmarkEvaluationError(f"Threshold targets non-applicable metric: {task_id}:{metric_id}")
            _require_mapping(threshold, "threshold")
            _require_top(threshold, {"operator", "value"}, "threshold")
            if threshold["operator"] not in {"gte", "lte", "eq"} or not _is_number(threshold["value"]):
                raise BenchmarkEvaluationError(f"Invalid threshold: {task_id}:{metric_id}")


def validate_prediction_package(value: Mapping[str, Any]) -> None:
    _require_top(value, {"schema_version", "benchmark_id", "run_id", "arm", "items"}, "prediction package")
    if value["schema_version"] != SCHEMA_VERSION:
        raise BenchmarkEvaluationError("Unsupported prediction schema_version.")
    _nonempty(value["run_id"], "run_id")
    if value["arm"] not in ARM_IDS:
        raise BenchmarkEvaluationError("Invalid prediction arm.")
    for item in _require_list(value["items"], "prediction items", minimum=1):
        _require_mapping(item, "prediction item")
        required = {
            "task_id", "status", "documents", "evidence_ids", "evidence_occurrences",
            "baseline_evidence_ids", "citations", "relations", "provenance", "unknowns",
            "graph", "analysis", "budget",
        }
        _require_top(item, required, "prediction item")
        _nonempty(item["task_id"], "prediction task_id")
        if item["status"] not in {"completed", "partial", "failed"}:
            raise BenchmarkEvaluationError("Invalid prediction status.")
        for key in ("documents", "evidence_ids", "baseline_evidence_ids"):
            _unique_string_list(item[key], key)
        _string_list(item["evidence_occurrences"], "evidence_occurrences")
        for citation in _require_list(item["citations"], "citations"):
            _require_mapping(citation, "citation")
            _require_top(citation, {"evidence_id", "source_locator"}, "citation")
            _nonempty(citation["evidence_id"], "citation evidence_id")
        _validate_string_mapping(item["relations"], RELATIONS, "relations")
        _require_mapping(item["provenance"], "provenance")
        _validate_string_mapping(item["unknowns"], None, "unknowns")
        graph = _require_mapping(item["graph"], "graph")
        _require_top(graph, {"node_ids", "edges", "references"}, "graph")
        _unique_string_list(graph["node_ids"], "graph node_ids")
        _unique_string_list(graph["references"], "graph references")
        for edge in _require_list(graph["edges"], "graph edges"):
            _require_mapping(edge, "graph edge")
            _require_top(edge, {"source", "target"}, "graph edge")
            _nonempty(edge["source"], "graph edge source")
            _nonempty(edge["target"], "graph edge target")
        if item["analysis"] is not None:
            analysis = _require_mapping(item["analysis"], "analysis")
            _require_top(analysis, {"original", "replay"}, "analysis")
            _validate_analysis_snapshot(analysis["original"])
            _validate_analysis_snapshot(analysis["replay"])
        budget = _require_mapping(item["budget"], "budget")
        _require_top(budget, {"api_requests", "model_calls", "wall_time_seconds"}, "budget")
        if not isinstance(budget["api_requests"], int) or budget["api_requests"] < 0:
            raise BenchmarkEvaluationError("api_requests must be a non-negative integer.")
        if not isinstance(budget["model_calls"], int) or budget["model_calls"] < 0:
            raise BenchmarkEvaluationError("model_calls must be a non-negative integer.")
        if not _is_number(budget["wall_time_seconds"]) or float(budget["wall_time_seconds"]) < 0:
            raise BenchmarkEvaluationError("wall_time_seconds must be non-negative.")


def _evaluate_item(task: Mapping[str, Any], reference: Mapping[str, Any], prediction: Mapping[str, Any]) -> Dict[str, Any]:
    applicable = set(reference["applicable_metrics"])
    metrics = {metric_id: _not_applicable(metric_id) for metric_id in sorted(METRIC_IDS)}
    documents = _unique(prediction["documents"])
    evidence = _unique(prediction["evidence_ids"])
    evidence_set = set(evidence)
    labels = reference["document_labels"]
    judged = [document_id for document_id in documents if document_id in labels]
    relevant = [document_id for document_id in judged if labels[document_id] == "relevant"]
    metrics["retrieval_precision"] = _ratio_metric(
        "retrieval_precision", len(relevant), len(judged), applicable, "no_judged_retrieved_documents"
    )
    reference_evidence = set(reference["reference_evidence_ids"])
    metrics["reference_coverage"] = _ratio_metric(
        "reference_coverage", len(evidence_set & reference_evidence), len(reference_evidence), applicable,
        "reference_evidence_set_empty",
    )
    baseline = set(prediction["baseline_evidence_ids"])
    metrics["unique_evidence_gain"] = _scalar_metric(
        "unique_evidence_gain", len(evidence_set - baseline), applicable
    )
    occurrences = list(prediction["evidence_occurrences"])
    duplicate_count = max(0, len(occurrences) - len(set(occurrences)))
    metrics["duplicate_rate"] = _ratio_metric(
        "duplicate_rate", duplicate_count, len(occurrences), applicable, "no_evidence_occurrences"
    )
    resolved_reference_citations = {
        citation["evidence_id"]
        for citation in prediction["citations"]
        if citation["evidence_id"] in evidence_set
        and citation["evidence_id"] in reference_evidence
        and bool(str(citation["source_locator"]).strip())
    }
    metrics["citation_resolvability"] = _ratio_metric(
        "citation_resolvability",
        len(resolved_reference_citations),
        len(reference_evidence),
        applicable,
        "reference_evidence_set_empty",
    )
    relation_score, relation_classes = _relation_macro_f1(reference["relation_labels"], prediction["relations"])
    metrics["claim_relation_macro_f1"] = _metric(
        "claim_relation_macro_f1", relation_score is not None and "claim_relation_macro_f1" in applicable,
        relation_score * relation_classes if relation_score is not None else None,
        relation_classes if relation_score is not None else None,
        relation_score,
        None if relation_score is not None else "no_relation_labels",
    ) if "claim_relation_macro_f1" in applicable else _not_applicable("claim_relation_macro_f1")
    provenance_checks = [
        _json_pointer_present(prediction["provenance"], pointer)
        for pointer in reference["required_provenance_paths"]
    ]
    metrics["provenance_completeness"] = _ratio_metric(
        "provenance_completeness", sum(provenance_checks), len(provenance_checks), applicable,
        "no_required_provenance_paths",
    )
    expected_unknowns = reference["expected_unknowns"]
    preserved = sum(prediction["unknowns"].get(key) == expected for key, expected in expected_unknowns.items())
    metrics["unknown_preservation"] = _ratio_metric(
        "unknown_preservation", preserved, len(expected_unknowns), applicable, "no_expected_unknowns"
    )
    graph = prediction["graph"]
    nodes = set(graph["node_ids"])
    resolvable = nodes | evidence_set | set(documents)
    graph_checks = [edge["source"] in nodes and edge["target"] in nodes for edge in graph["edges"]]
    graph_checks.extend(reference_id in resolvable for reference_id in graph["references"])
    metrics["graph_reference_closure"] = _ratio_metric(
        "graph_reference_closure", sum(graph_checks), len(graph_checks), applicable, "no_graph_references"
    )
    analysis_passed, analysis_total = _analysis_checks(reference["analysis"], prediction["analysis"])
    metrics["analysis_reproducibility"] = _ratio_metric(
        "analysis_reproducibility", analysis_passed, analysis_total, applicable, "analysis_not_supplied"
    )
    for metric_id in ("api_requests", "model_calls", "wall_time_seconds"):
        metrics[metric_id] = _scalar_metric(metric_id, prediction["budget"][metric_id], applicable)

    threshold_errors = []
    for metric_id, threshold in reference["success_thresholds"].items():
        metric_value = metrics[metric_id]["value"]
        if metric_value is None or not _threshold_passes(metric_value, threshold):
            threshold_errors.append(metric_id)
    required_missing = [metric_id for metric_id in task["required_metrics"] if metrics[metric_id]["value"] is None]
    status_errors = [] if prediction["status"] == "completed" else [f"prediction_not_completed:{prediction['status']}"]
    task_success = not status_errors and not threshold_errors and not required_missing
    return {
        "task_id": task["task_id"],
        "category": task["category"],
        "status": "evaluated",
        "reason": None,
        "prediction_status": prediction["status"],
        "task_success": task_success,
        "metrics": metrics,
        "errors": sorted(
            status_errors
            + [f"threshold_failed:{item}" for item in threshold_errors]
            + [f"required_metric_missing:{item}" for item in required_missing]
        ),
    }


def _analysis_checks(reference: Mapping[str, Any], analysis: Any) -> tuple[int, int]:
    keys = list(reference["required_metric_keys"])
    if analysis is None:
        return 0, 0
    original = analysis["original"]
    replay = analysis["replay"]
    checks = [
        original["input_sha256"] == replay["input_sha256"],
        original["operator"] == replay["operator"],
        original["record_count"] == replay["record_count"],
    ]
    for key in keys:
        left = original["metrics"].get(key)
        right = replay["metrics"].get(key)
        tolerance = float(reference["metric_tolerances"][key])
        checks.append(_is_number(left) and _is_number(right) and math.isclose(float(left), float(right), rel_tol=0.0, abs_tol=tolerance))
    return sum(checks), len(checks)


def _relation_macro_f1(gold: Mapping[str, str], predicted: Mapping[str, str]) -> tuple[float | None, int]:
    if not gold:
        return None, 0
    classes = sorted(set(gold.values()))
    scores = []
    for relation in classes:
        true_positive = sum(gold[key] == relation and predicted.get(key) == relation for key in gold)
        false_positive = sum(gold[key] != relation and predicted.get(key) == relation for key in gold)
        false_negative = sum(gold[key] == relation and predicted.get(key) != relation for key in gold)
        denominator = 2 * true_positive + false_positive + false_negative
        scores.append(0.0 if denominator == 0 else (2 * true_positive) / denominator)
    return sum(scores) / len(scores), len(scores)


def _aggregate(items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    metrics = {}
    for metric_id in sorted(METRIC_IDS):
        values = [
            float(item["metrics"][metric_id]["value"])
            for item in items
            if item["status"] == "evaluated" and item["metrics"][metric_id]["value"] is not None
        ]
        metrics[metric_id] = {
            "case_count": len(values),
            "mean": round(sum(values) / len(values), 12) if values else None,
            "direction": METRIC_DIRECTIONS[metric_id],
        }
    evaluated = [item for item in items if item["status"] == "evaluated"]
    return {
        "metrics": metrics,
        "task_success": {
            "numerator": sum(item["task_success"] is True for item in evaluated),
            "denominator": len(evaluated),
            "value": round(sum(item["task_success"] is True for item in evaluated) / len(evaluated), 12) if evaluated else None,
        },
    }


def _invalid_item(task: Mapping[str, Any], reason: str) -> Dict[str, Any]:
    return _unscored_item(task, "invalid", reason)


def _excluded_item(task: Mapping[str, Any], reason: str) -> Dict[str, Any]:
    return _unscored_item(task, "excluded", reason)


def _unscored_item(task: Mapping[str, Any], status: str, reason: str) -> Dict[str, Any]:
    return {
        "task_id": task["task_id"],
        "category": task["category"],
        "status": status,
        "reason": reason,
        "prediction_status": None,
        "task_success": None,
        "metrics": {metric_id: _not_applicable(metric_id, reason) for metric_id in sorted(METRIC_IDS)},
        "errors": [reason],
    }


def _metric(metric_id: str, applicable: bool, numerator: Any, denominator: Any, value: Any, reason: str | None) -> Dict[str, Any]:
    return {
        "applicable": bool(applicable),
        "numerator": numerator,
        "denominator": denominator,
        "value": round(float(value), 12) if _is_number(value) else None,
        "direction": METRIC_DIRECTIONS[metric_id],
        "reason": reason,
    }


def _not_applicable(metric_id: str, reason: str = "not_applicable") -> Dict[str, Any]:
    return _metric(metric_id, False, None, None, None, reason)


def _ratio_metric(metric_id: str, numerator: int, denominator: int, applicable: set[str], zero_reason: str) -> Dict[str, Any]:
    if metric_id not in applicable:
        return _not_applicable(metric_id)
    if denominator == 0:
        return _metric(metric_id, True, numerator, denominator, None, zero_reason)
    return _metric(metric_id, True, numerator, denominator, numerator / denominator, None)


def _scalar_metric(metric_id: str, value: int | float, applicable: set[str]) -> Dict[str, Any]:
    if metric_id not in applicable:
        return _not_applicable(metric_id)
    return _metric(metric_id, True, value, 1, value, None)


def _threshold_passes(value: float, threshold: Mapping[str, Any]) -> bool:
    target = float(threshold["value"])
    if threshold["operator"] == "gte":
        return value >= target
    if threshold["operator"] == "lte":
        return value <= target
    return math.isclose(value, target, rel_tol=0.0, abs_tol=1e-12)


def _json_pointer_present(value: Any, pointer: str) -> bool:
    current = value
    for raw in pointer.lstrip("/").split("/") if pointer != "/" else []:
        token = raw.replace("~1", "/").replace("~0", "~")
        if not isinstance(current, Mapping) or token not in current:
            return False
        current = current[token]
    return current is not None and current != "" and current != [] and current != {}


def _write_csv(path: Path, result: Mapping[str, Any]) -> None:
    metric_ids = sorted(METRIC_IDS)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["task_id", "category", "status", "reason", "task_success", *metric_ids])
        for item in result["items"]:
            writer.writerow([
                item["task_id"], item["category"], item["status"], item["reason"] or "",
                "" if item["task_success"] is None else str(item["task_success"]).lower(),
                *["" if item["metrics"][metric_id]["value"] is None else item["metrics"][metric_id]["value"] for metric_id in metric_ids],
            ])


def _render_errors(result: Mapping[str, Any]) -> str:
    lines = ["# OceanGraph benchmark evaluation errors", ""]
    problems = [item for item in result["items"] if item["errors"]]
    if not problems and not result["global_errors"]:
        return "\n".join(lines + ["No invalid, excluded, or threshold-failure records.", ""])
    for error in result["global_errors"]:
        lines.append(f"- global: `{error}`")
    for item in problems:
        lines.append(f"- `{item['task_id']}` ({item['status']}): {', '.join(item['errors'])}")
    return "\n".join(lines) + "\n"


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _validate_analysis_snapshot(value: Any) -> None:
    snapshot = _require_mapping(value, "analysis snapshot")
    _require_top(snapshot, {"input_sha256", "operator", "record_count", "metrics"}, "analysis snapshot")
    _sha256(snapshot["input_sha256"], "analysis input_sha256")
    _nonempty(snapshot["operator"], "analysis operator")
    if not isinstance(snapshot["record_count"], int) or snapshot["record_count"] < 0:
        raise BenchmarkEvaluationError("analysis record_count must be a non-negative integer.")
    metrics = _require_mapping(snapshot["metrics"], "analysis metrics")
    if any(not _is_number(item) for item in metrics.values()):
        raise BenchmarkEvaluationError("analysis metric values must be numeric.")


def _require_top(value: Mapping[str, Any], keys: set[str], label: str) -> None:
    missing = sorted(keys - set(value))
    extra = sorted(set(value) - keys)
    if missing or extra:
        raise BenchmarkEvaluationError(f"Invalid {label} keys; missing={missing}, extra={extra}")


def _require_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise BenchmarkEvaluationError(f"{label} must be an object.")
    return value


def _require_list(value: Any, label: str, minimum: int = 0) -> list[Any]:
    if not isinstance(value, list) or len(value) < minimum:
        raise BenchmarkEvaluationError(f"{label} must be an array with at least {minimum} item(s).")
    return value


def _string_list(value: Any, label: str, minimum: int = 0) -> list[str]:
    values = _require_list(value, label, minimum)
    if any(not isinstance(item, str) or not item.strip() for item in values):
        raise BenchmarkEvaluationError(f"{label} must contain non-empty strings.")
    return values


def _unique_string_list(value: Any, label: str, minimum: int = 0) -> list[str]:
    values = _string_list(value, label, minimum)
    if len(values) != len(set(values)):
        raise BenchmarkEvaluationError(f"{label} must not contain duplicate values.")
    return values


def _validate_string_mapping(value: Any, allowed: set[str] | None, label: str) -> None:
    mapping = _require_mapping(value, label)
    for key, item in mapping.items():
        if not isinstance(key, str) or not key or not isinstance(item, str) or not item:
            raise BenchmarkEvaluationError(f"{label} must map non-empty strings to non-empty strings.")
        if allowed is not None and item not in allowed:
            raise BenchmarkEvaluationError(f"Invalid value in {label}: {item}")


def _nonempty(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BenchmarkEvaluationError(f"{label} must be a non-empty string.")
    return value


def _sha256(value: Any, label: str) -> str:
    text = _nonempty(value, label)
    if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise BenchmarkEvaluationError(f"{label} must be a lowercase SHA-256 value.")
    return text


def _unique(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _digest(value: Any) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
