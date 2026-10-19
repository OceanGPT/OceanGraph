from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from oceangraph.cli import main
from oceangraph.dataset_catalog import (
    DatasetCatalogError,
    get_dataset,
    load_catalog,
    query_catalog,
    render_data_dictionary,
    validate_catalog,
)


def test_packaged_catalog_and_schema_are_valid():
    catalog = load_catalog()
    assert catalog["catalog_version"] == "2026-10-13"
    assert [entry["dataset_id"] for entry in catalog["entries"]] == [
        "DATASET-ARGO-GDAC-CORE-PROFILES",
        "DATASET-NOAA-CRW-5KM-V3.1",
    ]
    schema_root = Path(__file__).parents[1] / "src/oceangraph/schema"
    catalog_schema = json.loads(
        (schema_root / "dataset-catalog-1.0.schema.json").read_text(encoding="utf-8")
    )
    Draft202012Validator(catalog_schema).validate(catalog)


def test_required_north_pacific_temperature_depth_scenario_distinguishes_profiles_and_surface():
    result = query_catalog(
        load_catalog(),
        variable="temperature",
        start_date="2023-01-01",
        end_date="2023-12-31",
        region="north-pacific",
        min_depth_m=0,
        max_depth_m=200,
    )
    assert result["counts"] == {
        "excluded": 0,
        "full_match": 1,
        "partial_match": 1,
    }
    matches = {item["dataset_id"]: item for item in result["matches"]}
    assert matches["DATASET-ARGO-GDAC-CORE-PROFILES"]["match_status"] == "full_match"
    assert matches["DATASET-ARGO-GDAC-CORE-PROFILES"]["dimension_matches"]["depth"] == "full"
    assert matches["DATASET-NOAA-CRW-5KM-V3.1"]["match_status"] == "partial_match"
    assert matches["DATASET-NOAA-CRW-5KM-V3.1"]["dimension_matches"]["depth"] == "partial"


def test_subsurface_only_query_excludes_surface_product_and_can_report_exclusion():
    result = query_catalog(
        load_catalog(),
        variable="temperature",
        min_depth_m=100,
        max_depth_m=200,
        include_excluded=True,
    )
    matches = {item["dataset_id"]: item for item in result["matches"]}
    assert matches["DATASET-ARGO-GDAC-CORE-PROFILES"]["match_status"] == "full_match"
    noaa = matches["DATASET-NOAA-CRW-5KM-V3.1"]
    assert noaa["match_status"] == "excluded"
    assert noaa["dimension_matches"]["depth"] == "none"


def test_precise_sst_alias_selects_crw_not_argo():
    result = query_catalog(load_catalog(), variable="sst", include_excluded=True)
    matches = {item["dataset_id"]: item for item in result["matches"]}
    assert matches["DATASET-NOAA-CRW-5KM-V3.1"]["match_status"] == "full_match"
    assert matches["DATASET-ARGO-GDAC-CORE-PROFILES"]["match_status"] == "excluded"


def test_time_type_and_availability_filters_are_explicit():
    historical = query_catalog(
        load_catalog(),
        variable="temperature",
        start_date="1990-01-01",
        end_date="1990-12-31",
        include_excluded=True,
    )
    matches = {item["dataset_id"]: item for item in historical["matches"]}
    assert matches["DATASET-ARGO-GDAC-CORE-PROFILES"]["dimension_matches"]["temporal"] == "none"
    assert matches["DATASET-NOAA-CRW-5KM-V3.1"]["dimension_matches"]["temporal"] == "full"

    local = query_catalog(
        load_catalog(), availability="locally_available", include_excluded=True
    )
    assert local["counts"]["excluded"] == 2
    assert all(
        item["dimension_matches"]["availability"] == "none"
        for item in local["matches"]
    )


def test_query_result_schema_is_valid():
    result = query_catalog(
        load_catalog(),
        variable="temperature",
        start_date="2023-01-01",
        end_date="2023-12-31",
        bbox=[120, 0, -100, 66],
        min_depth_m=0,
        max_depth_m=200,
        include_excluded=True,
    )
    schema_path = (
        Path(__file__).parents[1]
        / "src/oceangraph/schema/dataset-query-result-1.0.schema.json"
    )
    Draft202012Validator(json.loads(schema_path.read_text(encoding="utf-8"))).validate(result)


def test_validation_rejects_duplicate_ids_and_bad_source_scheme():
    duplicate = deepcopy(load_catalog())
    duplicate["entries"].append(deepcopy(duplicate["entries"][0]))
    with pytest.raises(DatasetCatalogError, match="Duplicate dataset_id"):
        validate_catalog(duplicate)

    bad_url = deepcopy(load_catalog())
    bad_url["entries"][0]["source_metadata"]["metadata_url"] = "http://example.test"
    with pytest.raises(DatasetCatalogError, match="must use HTTPS"):
        validate_catalog(bad_url)


def test_invalid_query_bounds_and_unknown_dataset_fail_closed():
    catalog = load_catalog()
    with pytest.raises(DatasetCatalogError, match="start_date"):
        query_catalog(catalog, start_date="2024-01-02", end_date="2024-01-01")
    with pytest.raises(DatasetCatalogError, match="min_depth_m"):
        query_catalog(catalog, min_depth_m=200, max_depth_m=100)
    with pytest.raises(DatasetCatalogError, match="Unknown dataset_id"):
        get_dataset(catalog, "DATASET-UNKNOWN")


def test_dictionary_states_scientific_distinction_and_limits():
    text = render_data_dictionary(load_catalog())
    assert "Depth support: profile (0–2000 m)" in text
    assert "Depth support: surface (0–0 m)" in text
    assert "cannot provide a 0-200 m vertical profile" in text
    assert "does not guarantee a profile at every location or date" in text


def test_catalog_cli_list_show_query_check_and_dictionary(capsys):
    assert main(["catalog", "list"]) == 0
    listed = capsys.readouterr().out
    assert "DATASET-ARGO-GDAC-CORE-PROFILES" in listed
    assert "Network requests: 0" in listed

    assert main(["catalog", "show", "DATASET-NOAA-CRW-5KM-V3.1", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["coverage"]["depth"]["kind"] == "surface"

    assert main(
        [
            "catalog",
            "query",
            "--variable",
            "temperature",
            "--start-date",
            "2023-01-01",
            "--end-date",
            "2023-12-31",
            "--region",
            "north-pacific",
            "--min-depth-m",
            "0",
            "--max-depth-m",
            "200",
            "--json",
        ]
    ) == 0
    queried = json.loads(capsys.readouterr().out)
    assert queried["counts"]["full_match"] == 1
    assert queried["counts"]["partial_match"] == 1

    assert main(["catalog", "check", "--json"]) == 0
    checked = json.loads(capsys.readouterr().out)
    assert checked["valid"] is True
    assert checked["entry_count"] == 2

    assert main(["catalog", "dictionary"]) == 0
    dictionary = capsys.readouterr().out
    assert "# OceanGraph Dataset Catalog" in dictionary
    assert "Depth support: surface (0–0 m)" in dictionary
