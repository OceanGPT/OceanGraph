from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest
from scipy.io import netcdf_file

from oceangraph.argo_adapter import (
    ArgoAdapterError,
    inspect_argo_file,
    query_argo_file,
)
from oceangraph.cli import main


PACKAGE_ROOT = Path(__file__).parents[1] / "src/oceangraph"
FIXTURE = PACKAGE_ROOT / "data/observations/argo_core_profiles_v1.nc"
SCHEMAS = PACKAGE_ROOT / "schema"


def load_schema(name: str):
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


def dateline_query(**overrides):
    values = {
        "variables": ["temperature", "salinity"],
        "bbox": [160, 0, -170, 20],
        "start_date": "2023-01-01",
        "end_date": "2023-01-31",
    }
    values.update(overrides)
    return query_argo_file(FIXTURE, **values)


def test_inspection_reports_fixture_coverage_and_validates_schema():
    result = inspect_argo_file(FIXTURE)
    assert result["dimensions"]["N_PROF"] == 3
    assert result["dimensions"]["N_LEVELS"] == 4
    assert result["summary"]["longitude_min_normalized"] == -175.0
    assert result["summary"]["longitude_max_normalized"] == 170.0
    assert result["summary"]["time_start"] == "2023-01-10T12:00:00Z"
    schema = load_schema("argo-inspection-1.0.schema.json")
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(result)


def test_dateline_query_normalizes_longitude_and_exposes_qc_counts():
    result = dateline_query()
    assert result["summary"] == {
        "profiles_scanned": 3,
        "profiles_matched": 2,
        "profiles_excluded_position": 1,
        "profiles_excluded_time": 0,
        "profiles_excluded_profile_qc": 0,
        "levels_scanned": 8,
        "levels_excluded_missing_pressure": 0,
        "levels_excluded_pressure_qc": 1,
        "levels_excluded_depth": 0,
        "values_scanned": 14,
        "values_excluded_missing": 2,
        "values_excluded_qc": 1,
        "observations_returned": 11,
    }
    profiles = {profile["platform_number"]: profile for profile in result["profiles"]}
    assert set(profiles) == {"5900001", "5900002"}
    assert profiles["5900002"]["longitude"] == -175.0
    assert profiles["5900002"]["longitude_original"] == 185.0


def test_adjusted_values_take_priority_and_missing_adjusted_values_fall_back_to_raw():
    result = dateline_query(variables=["temperature"])
    by_platform = {}
    for observation in result["observations"]:
        by_platform.setdefault(observation["platform_number"], []).append(observation)
    assert {item["source_variable"] for item in by_platform["5900001"]} == {
        "TEMP_ADJUSTED"
    }
    assert {item["source_variable"] for item in by_platform["5900002"]} == {"TEMP"}
    assert not any(
        item["platform_number"] == "5900001" and item["level_index"] == 2
        for item in result["observations"]
    )
    assert result["summary"]["values_excluded_qc"] == 1


def test_depth_filter_uses_converted_pressure_depth():
    result = dateline_query(
        variables=["ocean temperature"], min_depth_m=45, max_depth_m=80
    )
    assert result["query"]["variables"] == ["sea_water_temperature"]
    assert result["summary"]["levels_excluded_depth"] == 5
    assert result["summary"]["levels_excluded_pressure_qc"] == 1
    assert result["summary"]["observations_returned"] == 2
    assert {item["level_index"] for item in result["observations"]} == {1, 2}
    assert all(45 <= item["depth_m"] <= 80 for item in result["observations"])


def test_query_result_schema_ids_and_references_are_valid():
    result = dateline_query()
    schema = load_schema("argo-observation-result-1.0.schema.json")
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(result)
    profile_ids = {profile["profile_id"] for profile in result["profiles"]}
    observation_ids = [item["observation_id"] for item in result["observations"]]
    assert len(observation_ids) == len(set(observation_ids))
    assert all(item["profile_id"] in profile_ids for item in result["observations"])
    assert all(item["source_sha256"] == result["source"]["sha256"] for item in result["observations"])
    assert result == dateline_query()


def test_valid_zero_match_query_is_success_with_empty_records():
    result = query_argo_file(
        FIXTURE,
        variables=["temperature"],
        bbox=[-10, -10, 10, 10],
    )
    assert result["status"] == "success"
    assert result["summary"]["profiles_scanned"] == 3
    assert result["summary"]["profiles_matched"] == 0
    assert result["profiles"] == []
    assert result["observations"] == []


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"variables": []}, "At least one variable"),
        ({"variables": ["oxygen"]}, "Unsupported Argo variable"),
        ({"variables": ["temperature"], "bbox": [0, 1, 2]}, "bbox"),
        (
            {"variables": ["temperature"], "start_date": "2023-02-01", "end_date": "2023-01-01"},
            "start_date",
        ),
        ({"variables": ["temperature"], "min_depth_m": 10, "max_depth_m": 5}, "min_depth_m"),
        ({"variables": ["temperature"], "accepted_qc": ["good"]}, "accepted_qc"),
    ],
)
def test_invalid_queries_fail_closed(kwargs, message):
    with pytest.raises(ArgoAdapterError, match=message):
        query_argo_file(FIXTURE, **kwargs)


def test_missing_required_netcdf_fields_fail_closed(tmp_path):
    invalid = tmp_path / "invalid.nc"
    with netcdf_file(str(invalid), "w") as dataset:
        dataset.createDimension("N_PROF", 1)
        dataset.createDimension("N_LEVELS", 1)
    with pytest.raises(ArgoAdapterError, match="missing required variables"):
        inspect_argo_file(invalid)


def test_cli_inspect_query_output_and_refuse_overwrite(tmp_path, capsys):
    assert main(["argo", "inspect", str(FIXTURE)]) == 0
    inspection_text = capsys.readouterr().out
    assert "Profiles: 3" in inspection_text
    assert "Network requests: 0" in inspection_text
    assert "Model calls: 0" in inspection_text

    output = tmp_path / "observations.json"
    command = [
        "argo",
        "query",
        str(FIXTURE),
        "--variable",
        "temperature",
        "--bbox",
        "160",
        "0",
        "-170",
        "20",
        "--start-date",
        "2023-01-01",
        "--end-date",
        "2023-01-31",
        "--output",
        str(output),
        "--json",
    ]
    assert main(command) == 0
    stdout_result = json.loads(capsys.readouterr().out)
    assert json.loads(output.read_text(encoding="utf-8")) == stdout_result
    assert stdout_result["summary"]["observations_returned"] == 6

    assert main(command) == 5
    assert "Refusing to overwrite" in capsys.readouterr().err
