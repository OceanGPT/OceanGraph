from __future__ import annotations

import json
from pathlib import Path
import shutil

from jsonschema import Draft202012Validator
import pytest
from scipy.io import netcdf_file

from oceangraph.cli import main
from oceangraph.grid_adapter import (
    GridAdapterError,
    GriddedObservationSource,
    LocalNetCDFGridSource,
    inspect_grid_file,
    query_grid_file,
)


PACKAGE_ROOT = Path(__file__).parents[1] / "src/oceangraph"
FIXTURE = PACKAGE_ROOT / "data/grids/noaa_crw_grid_v1.nc"
SCHEMAS = PACKAGE_ROOT / "schema"


def load_schema(name: str):
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


def dateline_query(**overrides):
    values = {
        "variables": ["sst", "ssta", "hotspot", "dhw"],
        "bbox": [165, 5, -170, 15],
        "start_date": "2023-07-01",
        "end_date": "2023-07-02",
    }
    values.update(overrides)
    return query_grid_file(FIXTURE, **values)


def test_generic_source_contract_and_inspection_schema():
    source = LocalNetCDFGridSource(FIXTURE)
    assert isinstance(source, GriddedObservationSource)
    result = source.inspect()
    assert result["dimensions"] == {"time": 3, "lat": 3, "lon": 4}
    assert result["coordinates"]["latitude"]["orientation"] == "descending"
    assert result["coordinates"]["longitude"]["minimum_normalized"] == -175.0
    assert result["coordinates"]["time"]["start"] == "2023-07-01T00:00:00Z"
    schema = load_schema("grid-inspection-1.0.schema.json")
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(result)


def test_dateline_subset_handles_descending_latitude_fill_and_scale():
    result = dateline_query()
    assert result["summary"] == {
        "time_steps_selected": 2,
        "latitude_cells_selected": 1,
        "longitude_cells_selected": 2,
        "spatial_cells_selected": 2,
        "candidate_values": 16,
        "valid_values": 14,
        "missing_values": 2,
        "coverage_fraction": 0.875,
        "records_returned": 14,
    }
    reference = result["subset_reference"]
    assert reference["selected_indices"] == {
        "time": [0, 1],
        "latitude": [1],
        "longitude": [1, 2],
    }
    assert reference["selected_coordinates"]["longitude"] == [170.0, -175.0]
    assert reference["selected_coordinates"]["longitude_original"] == [170.0, 185.0]
    sst = next(item for item in result["per_variable"] if item["source_variable"] == "CRW_SST")
    assert sst["valid_cells"] == 3
    assert sst["missing_cells"] == 1
    assert sst["statistics"] == {"minimum": 29.0, "maximum": 29.2, "mean": 29.1}


def test_variable_semantics_are_distinct_and_units_preserved():
    result = dateline_query()
    semantics = {
        item["variable"]: (item["semantic_type"], item["units"])
        for item in result["per_variable"]
    }
    assert semantics == {
        "sea_surface_temperature": ("absolute_temperature", "degree_C"),
        "sea_surface_temperature_anomaly": ("temperature_anomaly", "degree_C"),
        "coral_bleaching_hotspot": ("instantaneous_heat_stress", "degree_C"),
        "degree_heating_week": ("cumulative_heat_stress", "degree_C_week"),
    }
    assert {item["record_kind"] for item in result["records"]} == {
        "source_product_value"
    }


def test_none_aggregation_keeps_coverage_but_omits_statistics():
    result = dateline_query(variables=["CRW_DHW"], aggregation="none")
    assert result["query"]["variables"] == ["degree_heating_week"]
    assert result["per_variable"][0]["statistics"] is None
    assert result["per_variable"][0]["valid_cells"] == 4
    assert result["summary"]["records_returned"] == 4


def test_result_schema_stable_ids_and_source_references():
    result = dateline_query()
    schema = load_schema("grid-subset-result-1.0.schema.json")
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(result)
    identifiers = [item["cell_id"] for item in result["records"]]
    assert len(identifiers) == len(set(identifiers))
    assert all(item["source_sha256"] == result["source"]["sha256"] for item in result["records"])
    assert result["subset_reference"]["source_sha256"] == result["source"]["sha256"]
    assert result == dateline_query()


def test_valid_zero_match_query_returns_empty_success():
    result = query_grid_file(
        FIXTURE,
        variables=["sst"],
        bbox=[-10, -10, 10, -5],
    )
    assert result["status"] == "success"
    assert result["summary"]["candidate_values"] == 0
    assert result["summary"]["records_returned"] == 0
    assert result["records"] == []
    assert result["per_variable"][0]["statistics"] is None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"variables": []}, "At least one variable"),
        ({"variables": ["chlorophyll"]}, "Unsupported grid variable"),
        ({"variables": ["sst"], "bbox": [0, 1, 2]}, "bbox"),
        (
            {"variables": ["sst"], "start_date": "2023-07-03", "end_date": "2023-07-01"},
            "start_date",
        ),
        ({"variables": ["sst"], "aggregation": "median"}, "aggregation"),
    ],
)
def test_invalid_queries_fail_closed(kwargs, message):
    with pytest.raises(GridAdapterError, match=message):
        query_grid_file(FIXTURE, **kwargs)


def test_unsupported_calendar_and_units_fail_closed(tmp_path):
    calendar_file = tmp_path / "calendar.nc"
    shutil.copy2(FIXTURE, calendar_file)
    with netcdf_file(str(calendar_file), "a", mmap=False) as dataset:
        dataset.variables["time"].calendar = "360_day"
    with pytest.raises(GridAdapterError, match="calendar"):
        inspect_grid_file(calendar_file)

    units_file = tmp_path / "units.nc"
    shutil.copy2(FIXTURE, units_file)
    with netcdf_file(str(units_file), "a", mmap=False) as dataset:
        dataset.variables["CRW_SST"].units = "kelvin"
    with pytest.raises(GridAdapterError, match="units"):
        query_grid_file(units_file, variables=["sst"])


def test_missing_coordinates_fail_closed(tmp_path):
    invalid = tmp_path / "invalid.nc"
    with netcdf_file(str(invalid), "w") as dataset:
        dataset.createDimension("time", 1)
        dataset.createDimension("lat", 1)
        dataset.createDimension("lon", 1)
    with pytest.raises(GridAdapterError, match="coordinate"):
        inspect_grid_file(invalid)


def test_cli_inspect_query_output_and_refuse_overwrite(tmp_path, capsys):
    assert main(["grid", "inspect", str(FIXTURE)]) == 0
    inspection_text = capsys.readouterr().out
    assert "Latitude: 0.0 to 20.0 (descending)" in inspection_text
    assert "Network requests: 0" in inspection_text
    assert "Model calls: 0" in inspection_text

    output = tmp_path / "grid-result.json"
    command = [
        "grid",
        "query",
        str(FIXTURE),
        "--variable",
        "sst",
        "--variable",
        "ssta",
        "--bbox",
        "165",
        "5",
        "-170",
        "15",
        "--start-date",
        "2023-07-01",
        "--end-date",
        "2023-07-02",
        "--output",
        str(output),
        "--json",
    ]
    assert main(command) == 0
    stdout_result = json.loads(capsys.readouterr().out)
    assert json.loads(output.read_text(encoding="utf-8")) == stdout_result
    assert stdout_result["summary"]["records_returned"] == 6

    assert main(command) == 5
    assert "Refusing to overwrite" in capsys.readouterr().err
