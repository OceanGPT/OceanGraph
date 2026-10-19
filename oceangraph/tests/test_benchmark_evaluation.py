from __future__ import annotations

from copy import deepcopy
from importlib.resources import files
import json
from pathlib import Path

import pytest

from oceangraph.benchmark_evaluation import (
    BenchmarkEvaluationError,
    evaluate_benchmark,
    write_evaluation,
)
from oceangraph.cli import main


SCHEMA_DIR = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"
SHA = "a" * 64
METRICS = [
    "retrieval_precision",
    "reference_coverage",
    "unique_evidence_gain",
    "duplicate_rate",
    "citation_resolvability",
    "claim_relation_macro_f1",
    "provenance_completeness",
    "unknown_preservation",
    "graph_reference_closure",
    "analysis_reproducibility",
    "api_requests",
    "model_calls",
    "wall_time_seconds",
]


def _documents():
    return {
        "manifest": {
            "schema_version": "1.0",
            "benchmark_id": "BM-synthetic-calibration",
            "benchmark_version": "1.0",
            "tasks": [
                {
                    "task_id": "SYN-001",
                    "category": "data_analysis",
                    "question": "Can the frozen evidence and analysis be reproduced?",
                    "allowed_arms": ["claim_observation"],
                    "required_metrics": METRICS,
                    "inputs": [{"name": "synthetic-input", "sha256": SHA}],
                }
            ],
        },
        "references": {
            "schema_version": "1.0",
            "benchmark_id": "BM-synthetic-calibration",
            "cases": [
                {
                    "task_id": "SYN-001",
                    "applicable_metrics": METRICS,
                    "document_labels": {
                        "DOC-1": "relevant",
                        "DOC-2": "irrelevant",
                    },
                    "reference_evidence_ids": ["EV-1", "EV-2"],
                    "relation_labels": {
                        "EV-1": "supports",
                        "EV-2": "qualifies",
                    },
                    "required_provenance_paths": ["/source/id", "/analysis/input_sha256"],
                    "expected_unknowns": {"causality": "not_assessed"},
                    "analysis": {
                        "required_metric_keys": ["mean", "slope"],
                        "metric_tolerances": {"mean": 1e-9, "slope": 1e-9},
                    },
                    "success_thresholds": {
                        "retrieval_precision": {"operator": "gte", "value": 0.5},
                        "reference_coverage": {"operator": "gte", "value": 1.0},
                        "duplicate_rate": {"operator": "lte", "value": 0.0},
                        "citation_resolvability": {"operator": "gte", "value": 1.0},
                        "claim_relation_macro_f1": {"operator": "gte", "value": 1.0},
                        "provenance_completeness": {"operator": "gte", "value": 1.0},
                        "unknown_preservation": {"operator": "gte", "value": 1.0},
                        "graph_reference_closure": {"operator": "gte", "value": 1.0},
                        "analysis_reproducibility": {"operator": "gte", "value": 1.0},
                    },
                }
            ],
        },
        "predictions": {
            "schema_version": "1.0",
            "benchmark_id": "BM-synthetic-calibration",
            "run_id": "RUN-synthetic-001",
            "arm": "claim_observation",
            "items": [
                {
                    "task_id": "SYN-001",
                    "status": "completed",
                    "documents": ["DOC-1", "DOC-2"],
                    "evidence_ids": ["EV-1", "EV-2", "EV-NEW"],
                    "evidence_occurrences": ["EV-1", "EV-2", "EV-NEW"],
                    "baseline_evidence_ids": ["EV-1"],
                    "citations": [
                        {"evidence_id": "EV-1", "source_locator": "doi:10/example#p1"},
                        {"evidence_id": "EV-2", "source_locator": "doi:10/example#p2"},
                    ],
                    "relations": {"EV-1": "supports", "EV-2": "qualifies"},
                    "provenance": {
                        "source": {"id": "fixture"},
                        "analysis": {"input_sha256": SHA},
                    },
                    "unknowns": {"causality": "not_assessed"},
                    "graph": {
                        "node_ids": ["CLAIM-1", "EV-1", "EV-2"],
                        "edges": [
                            {"source": "CLAIM-1", "target": "EV-1"},
                            {"source": "CLAIM-1", "target": "EV-2"},
                        ],
                        "references": ["EV-1", "EV-2"],
                    },
                    "analysis": {
                        "original": {
                            "input_sha256": SHA,
                            "operator": "linear_trend_v1",
                            "record_count": 12,
                            "metrics": {"mean": 2.5, "slope": 0.25},
                        },
                        "replay": {
                            "input_sha256": SHA,
                            "operator": "linear_trend_v1",
                            "record_count": 12,
                            "metrics": {"mean": 2.5, "slope": 0.25},
                        },
                    },
                    "budget": {
                        "api_requests": 3,
                        "model_calls": 0,
                        "wall_time_seconds": 1.25,
                    },
                }
            ],
        },
    }


def _write_inputs(tmp_path, documents=None):
    documents = documents or _documents()
    paths = {}
    for key, value in documents.items():
        path = tmp_path / f"{key}.json"
        path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        paths[key] = path
    return paths


def _evaluate(tmp_path, documents=None):
    paths = _write_inputs(tmp_path, documents)
    return evaluate_benchmark(paths["manifest"], paths["references"], paths["predictions"])


def test_happy_path_computes_all_metrics_and_validates_schemas(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    documents = _documents()
    result = _evaluate(tmp_path, documents)

    item = result["items"][0]
    values = {key: metric["value"] for key, metric in item["metrics"].items()}
    assert result["status"] == "success"
    assert result["counts"] == {"selected": 1, "evaluated": 1, "invalid": 0, "excluded": 0}
    assert item["task_success"] is True
    assert values == {
        "analysis_reproducibility": 1.0,
        "api_requests": 3.0,
        "citation_resolvability": 1.0,
        "claim_relation_macro_f1": 1.0,
        "duplicate_rate": 0.0,
        "graph_reference_closure": 1.0,
        "model_calls": 0.0,
        "provenance_completeness": 1.0,
        "reference_coverage": 1.0,
        "retrieval_precision": 0.5,
        "unique_evidence_gain": 2.0,
        "unknown_preservation": 1.0,
        "wall_time_seconds": 1.25,
    }

    instances = {
        "benchmark-task-manifest-1.0.schema.json": documents["manifest"],
        "benchmark-reference-set-1.0.schema.json": documents["references"],
        "benchmark-prediction-package-1.0.schema.json": documents["predictions"],
        "benchmark-evaluation-result-1.0.schema.json": result,
    }
    for filename, instance in instances.items():
        schema = json.loads((SCHEMA_DIR / filename).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(instance)


@pytest.mark.parametrize(
    ("mutation", "metric", "expected"),
    [
        ("citation", "citation_resolvability", 0.5),
        ("provenance", "provenance_completeness", 0.5),
        ("relation", "claim_relation_macro_f1", 0.333333333333),
        ("unknown", "unknown_preservation", 0.0),
        ("analysis", "analysis_reproducibility", 0.8),
        ("duplicate", "duplicate_rate", 0.25),
    ],
)
def test_mutations_lower_the_target_metric(tmp_path, mutation, metric, expected):
    documents = deepcopy(_documents())
    prediction = documents["predictions"]["items"][0]
    if mutation == "citation":
        prediction["citations"].pop()
    elif mutation == "provenance":
        del prediction["provenance"]["analysis"]
    elif mutation == "relation":
        prediction["relations"]["EV-2"] = "supports"
    elif mutation == "unknown":
        prediction["unknowns"]["causality"] = "causal"
    elif mutation == "analysis":
        prediction["analysis"]["replay"]["metrics"]["mean"] = 9.0
    elif mutation == "duplicate":
        prediction["evidence_occurrences"].append("EV-1")

    result = _evaluate(tmp_path, documents)

    assert result["items"][0]["metrics"][metric]["value"] == expected
    assert result["items"][0]["task_success"] is False
    assert f"threshold_failed:{metric}" in result["items"][0]["errors"]


def test_arm_not_applicable_is_excluded_before_missing_prediction(tmp_path):
    documents = _documents()
    documents["predictions"]["arm"] = "single_retrieval"

    result = _evaluate(tmp_path, documents)

    assert result["status"] == "failed"
    assert result["counts"] == {"selected": 1, "evaluated": 0, "invalid": 0, "excluded": 1}
    assert result["items"][0]["reason"] == "arm_not_applicable"


def test_invalid_and_unknown_predictions_are_reported(tmp_path):
    documents = _documents()
    documents["predictions"]["items"].append(deepcopy(documents["predictions"]["items"][0]))
    unknown = deepcopy(documents["predictions"]["items"][0])
    unknown["task_id"] = "UNKNOWN"
    documents["predictions"]["items"].append(unknown)

    result = _evaluate(tmp_path, documents)

    assert result["status"] == "failed"
    assert result["items"][0]["reason"] == "duplicate_prediction"
    assert result["global_errors"] == ["unknown_prediction_task:UNKNOWN"]


def test_runtime_validation_rejects_duplicate_unique_fields(tmp_path):
    documents = _documents()
    documents["predictions"]["items"][0]["evidence_ids"].append("EV-1")
    paths = _write_inputs(tmp_path, documents)

    with pytest.raises(BenchmarkEvaluationError, match="must not contain duplicate"):
        evaluate_benchmark(paths["manifest"], paths["references"], paths["predictions"])


def test_repeated_evaluation_is_stable_and_refuses_overwrite(tmp_path):
    paths = _write_inputs(tmp_path)
    first = evaluate_benchmark(paths["manifest"], paths["references"], paths["predictions"])
    second = evaluate_benchmark(paths["manifest"], paths["references"], paths["predictions"])
    assert first == second

    output_a = write_evaluation(tmp_path / "evaluation-a", first)
    output_b = write_evaluation(tmp_path / "evaluation-b", second)
    for filename in ("evaluation.json", "per-sample.jsonl", "summary.csv", "errors.md"):
        assert (output_a / filename).read_bytes() == (output_b / filename).read_bytes()
    with pytest.raises(BenchmarkEvaluationError, match="already exists"):
        write_evaluation(output_a, first)


def test_cli_writes_offline_artifacts(tmp_path, monkeypatch, capsys):
    paths = _write_inputs(tmp_path)
    monkeypatch.delenv("OCEANGRAPH_API_KEY", raising=False)
    output = tmp_path / "cli-output"

    code = main([
        "evaluate", "benchmark",
        "--tasks", str(paths["manifest"]),
        "--references", str(paths["references"]),
        "--predictions", str(paths["predictions"]),
        "--output-dir", str(output),
    ])

    printed = json.loads(capsys.readouterr().out)
    assert code == 0
    assert printed["result"]["status"] == "success"
    assert printed["result"]["aggregate"]["metrics"]["model_calls"]["mean"] == 0.0
    assert sorted(path.name for path in output.iterdir()) == [
        "errors.md", "evaluation.json", "per-sample.jsonl", "summary.csv"
    ]


def test_packaged_synthetic_calibration_runs_without_network(tmp_path, monkeypatch):
    benchmark_dir = files("oceangraph").joinpath("data", "benchmark")
    monkeypatch.delenv("OCEANGRAPH_API_KEY", raising=False)

    result = evaluate_benchmark(
        benchmark_dir.joinpath("synthetic-calibration-tasks-1.0.json"),
        benchmark_dir.joinpath("synthetic-calibration-references-1.0.json"),
        benchmark_dir.joinpath("synthetic-calibration-predictions-1.0.json"),
    )

    assert result["status"] == "success"
    assert result["aggregate"]["task_success"]["value"] == 1.0
    assert result["aggregate"]["metrics"]["api_requests"]["mean"] == 3.0
    assert result["aggregate"]["metrics"]["model_calls"]["mean"] == 0.0
