from __future__ import annotations

import json
from pathlib import Path
import shutil

from jsonschema import Draft202012Validator
import pytest

from oceangraph.analysis_executor import (
    AnalysisExecutorError,
    approve_analysis_plan,
    create_analysis_plan,
    execute_analysis_plan,
    load_analysis_plan,
    validate_analysis_plan,
    write_analysis_plan,
)
from oceangraph.argo_adapter import query_argo_file
from oceangraph.cli import main
from oceangraph.dataset_matcher import match_claim_to_datasets
from oceangraph.grid_adapter import query_grid_file


PACKAGE_ROOT = Path(__file__).parents[1] / "src/oceangraph"
FIXTURES = Path(__file__).parent / "fixtures"
GRID_FIXTURE = PACKAGE_ROOT / "data/grids/noaa_crw_grid_v1.nc"
ARGO_FIXTURE = PACKAGE_ROOT / "data/observations/argo_core_profiles_v1.nc"
BLEACHING_CLAIM = FIXTURES / "dataset_match_bleaching_claim_v1.json"
PLAN_SCHEMA = PACKAGE_ROOT / "schema/analysis-plan-1.0.schema.json"
RESULT_SCHEMA = PACKAGE_ROOT / "schema/analysis-result-1.0.schema.json"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> Path:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def grid_input(tmp_path: Path) -> Path:
    result = query_grid_file(
        GRID_FIXTURE,
        variables=["sst"],
        start_date="2023-07-01",
        end_date="2023-07-03",
    )
    return write_json(tmp_path / "grid-subset.json", result)


def argo_input(tmp_path: Path) -> Path:
    result = query_argo_file(ARGO_FIXTURE, variables=["temperature"])
    return write_json(tmp_path / "argo-observations.json", result)


def full_grid_plan(tmp_path: Path, **overrides):
    values = {
        "variable": "sea_surface_temperature",
        "operations": ["summary", "temporal_mean", "anomaly", "linear_trend"],
        "group_by": "day",
        "baseline_mode": "full-input-mean",
        "min_records": 3,
        "min_time_points": 3,
        "min_coverage_fraction": 0.5,
    }
    values.update(overrides)
    return create_analysis_plan(grid_input(tmp_path), **values)


def approve_to_file(tmp_path: Path, plan, name="approved.json") -> Path:
    approved = approve_analysis_plan(plan)
    return write_analysis_plan(tmp_path / name, approved)


def test_plan_links_dataset_match_and_passes_schema(tmp_path):
    dataset_match_path = write_json(
        tmp_path / "dataset-match.json",
        match_claim_to_datasets(read_json(BLEACHING_CLAIM)),
    )
    plan = full_grid_plan(tmp_path, dataset_match_path=dataset_match_path)
    assert plan["status"] == "draft"
    assert plan["dataset_match"]["claim_id"] == "C-11111111111111111111"
    assert plan["input"]["dataset_id"] == "DATASET-NOAA-CRW-5KM-V3.1"
    assert plan["input"]["selected_variable_record_count"] == 35
    assert plan["operations"] == [
        "summary", "temporal_mean", "anomaly", "linear_trend"
    ]
    schema = read_json(PLAN_SCHEMA)
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(plan)


def test_approval_preserves_plan_identity_and_fingerprint(tmp_path):
    draft = full_grid_plan(tmp_path)
    approved = approve_analysis_plan(draft)
    assert approved["status"] == "approved"
    assert approved["approved_at"] is not None
    assert approved["plan_id"] == draft["plan_id"]
    assert approved["configuration_fingerprint"] == draft["configuration_fingerprint"]
    assert draft["status"] == "draft"
    validate_analysis_plan(approved)


def test_grid_execution_numeric_result_schema_and_artifacts(tmp_path):
    plan_path = approve_to_file(tmp_path, full_grid_plan(tmp_path))
    result, run_dir = execute_analysis_plan(plan_path, tmp_path / "run")
    assert result["status"] == "success"
    assert result["summary"] == {
        "record_count": 35,
        "minimum": 27.0,
        "maximum": 30.5,
        "mean": 28.874285714286,
        "population_stddev": 1.328875541231,
    }
    assert [item["record_count"] for item in result["temporal_series"]] == [11, 12, 12]
    assert result["trend"] == {
        "method": "ordinary_least_squares_on_temporal_means",
        "time_origin": "2023-07-01T00:00:00Z",
        "time_points": 3,
        "slope_per_day": 0.123106060606,
        "slope_per_year": 44.963565340887,
        "intercept_at_origin": 28.747601010101,
        "r_squared": 0.999088799486,
    }
    weighted_anomaly = sum(
        item["value"] * item["record_count"] for item in result["anomalies"]
    ) / sum(item["record_count"] for item in result["anomalies"])
    assert weighted_anomaly == pytest.approx(0.0, abs=1e-12)
    assert {path.name for path in run_dir.iterdir()} == {
        "analysis-plan.json", "result.json", "environment.json", "analysis.py", "command.txt"
    }
    schema = read_json(RESULT_SCHEMA)
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(result)


def test_draft_cannot_execute_and_output_is_not_created(tmp_path):
    draft_path = write_analysis_plan(tmp_path / "draft.json", full_grid_plan(tmp_path))
    output = tmp_path / "run"
    with pytest.raises(AnalysisExecutorError, match="approved"):
        execute_analysis_plan(draft_path, output)
    assert not output.exists()


def test_plan_tampering_fails_fingerprint_validation(tmp_path):
    plan = approve_analysis_plan(full_grid_plan(tmp_path))
    plan["quality_gates"]["min_records"] = 99
    path = write_json(tmp_path / "tampered.json", plan)
    with pytest.raises(AnalysisExecutorError, match="fingerprint"):
        load_analysis_plan(path)


def test_input_tampering_saves_failed_result(tmp_path):
    draft = full_grid_plan(tmp_path)
    input_path = Path(draft["input"]["path"])
    plan_path = approve_to_file(tmp_path, draft)
    input_path.write_text(input_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    result, run_dir = execute_analysis_plan(plan_path, tmp_path / "run")
    assert result["status"] == "failed"
    assert "SHA-256" in result["errors"][0]
    assert read_json(run_dir / "result.json") == result
    Draft202012Validator(read_json(RESULT_SCHEMA)).validate(result)


def test_missing_underlying_source_saves_failed_result(tmp_path):
    local_source = tmp_path / "local-grid.nc"
    shutil.copy2(GRID_FIXTURE, local_source)
    normalized = query_grid_file(local_source, variables=["sst"])
    input_path = write_json(tmp_path / "local-grid.json", normalized)
    draft = create_analysis_plan(
        input_path,
        variable="sea_surface_temperature",
        operations=["summary"],
    )
    plan_path = approve_to_file(tmp_path, draft)
    local_source.unlink()
    result, _ = execute_analysis_plan(plan_path, tmp_path / "missing-source-run")
    assert result["status"] == "failed"
    assert "Underlying observation source not found" in result["errors"][0]


def test_quality_gate_failure_is_recorded_and_not_disguised_as_success(tmp_path):
    plan = full_grid_plan(tmp_path, min_records=100)
    result, _ = execute_analysis_plan(
        approve_to_file(tmp_path, plan), tmp_path / "failed-run"
    )
    assert result["status"] == "failed"
    assert result["summary"] is None
    record_check = next(item for item in result["quality"]["checks"] if item["name"] == "record_count")
    assert record_check["actual"] == 35
    assert record_check["required"] == 100


def test_unit_conversion_is_whitelisted_and_semantically_checked(tmp_path):
    plan = full_grid_plan(tmp_path, target_units="kelvin")
    result, _ = execute_analysis_plan(
        approve_to_file(tmp_path, plan), tmp_path / "kelvin-run"
    )
    assert result["output_units"] == "K"
    assert result["summary"]["mean"] == pytest.approx(302.024285714286)

    anomaly_input = query_grid_file(GRID_FIXTURE, variables=["ssta"])
    anomaly_path = write_json(tmp_path / "ssta.json", anomaly_input)
    with pytest.raises(AnalysisExecutorError, match="absolute temperature"):
        create_analysis_plan(
            anomaly_path,
            variable="sea_surface_temperature_anomaly",
            operations=["summary"],
            target_units="K",
        )


def test_date_range_baseline_without_samples_fails_at_runtime(tmp_path):
    plan = full_grid_plan(
        tmp_path,
        baseline_mode="date-range",
        baseline_start_date="1990-01-01",
        baseline_end_date="1990-12-31",
    )
    result, _ = execute_analysis_plan(
        approve_to_file(tmp_path, plan), tmp_path / "baseline-failed-run"
    )
    assert result["status"] == "failed"
    assert result["errors"] == ["No records fall inside the approved anomaly baseline."]


def test_argo_summary_path_and_pressure_conversion(tmp_path):
    path = argo_input(tmp_path)
    plan = create_analysis_plan(
        path,
        variable="sea_water_temperature",
        operations=["summary"],
        min_records=1,
    )
    result, _ = execute_analysis_plan(
        approve_to_file(tmp_path, plan), tmp_path / "argo-run"
    )
    assert result["status"] == "success"
    assert result["dataset_id"] == "DATASET-ARGO-GDAC-CORE-PROFILES"
    assert result["summary"]["record_count"] > 0
    assert result["quality"]["checks"][2]["actual"] is None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"variable": "chlorophyll"}, "not present"),
        ({"operations": ["regression"]}, "Unsupported analysis operations"),
        ({"operations": ["anomaly"], "baseline_mode": None}, "explicit baseline"),
        ({"operations": ["linear_trend"], "min_time_points": 1}, "at least 2"),
        ({"min_coverage_fraction": 1.1}, "between 0 and 1"),
    ],
)
def test_invalid_plan_requests_fail_closed(tmp_path, kwargs, message):
    values = {"variable": "sea_surface_temperature", "operations": ["summary"]}
    values.update(kwargs)
    with pytest.raises(AnalysisExecutorError, match=message):
        create_analysis_plan(grid_input(tmp_path), **values)


def test_cli_full_lifecycle_nonzero_failure_and_refuse_overwrite(tmp_path, capsys):
    input_path = grid_input(tmp_path)
    draft = tmp_path / "draft.json"
    approved = tmp_path / "approved.json"
    create_command = [
        "analysis", "plan", "create",
        "--input", str(input_path),
        "--variable", "sea_surface_temperature",
        "--operation", "summary",
        "--operation", "temporal-mean",
        "--min-records", "3",
        "--min-time-points", "3",
        "--output", str(draft),
        "--json",
    ]
    assert main(create_command) == 0
    assert json.loads(capsys.readouterr().out) == read_json(draft)
    assert main(create_command) == 5
    assert "Refusing to overwrite" in capsys.readouterr().err

    assert main([
        "analysis", "plan", "approve", "--plan", str(draft),
        "--output", str(approved), "--json",
    ]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "approved"

    run_dir = tmp_path / "cli-run"
    assert main([
        "analysis", "run", "--plan", str(approved),
        "--output-dir", str(run_dir), "--json",
    ]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "success"
    assert main([
        "analysis", "run", "--plan", str(approved),
        "--output-dir", str(run_dir),
    ]) == 5
    assert "Refusing to overwrite" in capsys.readouterr().err
