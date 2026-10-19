from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest

from oceangraph.cli import main
from oceangraph.dataset_catalog import load_catalog
from oceangraph.dataset_matcher import DatasetMatcherError, match_claim_to_datasets


PACKAGE_ROOT = Path(__file__).parents[1] / "src/oceangraph"
FIXTURES = Path(__file__).parent / "fixtures"
SCHEMA = PACKAGE_ROOT / "schema/dataset-match-1.0.schema.json"
CLAIM_SCHEMA = PACKAGE_ROOT / "schema/claim-revision-1.0.schema.json"
BLEACHING_CLAIM = FIXTURES / "dataset_match_bleaching_claim_v1.json"
PH_CLAIM = FIXTURES / "dataset_match_ph_claim_v1.json"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def bleaching_result():
    return match_claim_to_datasets(load_json(BLEACHING_CLAIM))


def test_claim_requirements_preserve_roles_without_scope_duplicates():
    result = bleaching_result()
    requirements = result["requirements"]["variables"]
    assert [(item["role"], item["concept_id"]) for item in requirements] == [
        ("predictor", "thermal_stress"),
        ("outcome", "coral_bleaching_response"),
    ]
    assert result["requirements"]["region"]["region_id"] == "north-pacific"
    assert result["requirements"]["temporal"]["start_date"] == "2023-01-01"
    assert result["requirements"]["temporal"]["end_date"] == "2023-12-31"
    assert result["requirements"]["depth"]["kind"] == "surface"
    assert result["requirements"]["resolution"]["temporal"] == "daily"


def test_bleaching_case_is_partial_and_keeps_response_missing():
    result = bleaching_result()
    assert result["overall_status"] == "partial_validation_only"
    assert result["recommendations"] == []
    assert [item["dataset_id"] for item in result["partial_matches"]] == [
        "DATASET-NOAA-CRW-5KM-V3.1",
        "DATASET-ARGO-GDAC-CORE-PROFILES",
    ]
    role_status = {item["role"]: item["status"] for item in result["role_coverage"]}
    assert role_status == {
        "predictor": "direct",
        "outcome": "missing",
        "covariate": "not_requested",
    }
    assert [(item["role"], item["concept_id"], item["best_available_match"])
            for item in result["missing_requirements"]] == [
        ("outcome", "coral_bleaching_response", "none")
    ]


def test_crw_is_direct_predictor_and_argo_is_proxy_only():
    result = bleaching_result()
    matches = {item["dataset_id"]: item for item in result["partial_matches"]}
    crw = {item["role"]: item for item in matches["DATASET-NOAA-CRW-5KM-V3.1"]["requirement_matches"]}
    argo = {item["role"]: item for item in matches["DATASET-ARGO-GDAC-CORE-PROFILES"]["requirement_matches"]}
    assert crw["predictor"]["match_kind"] == "direct"
    assert crw["outcome"]["match_kind"] == "none"
    assert set(crw["predictor"]["matched_variables"]) == {
        "coral_bleaching_hotspot",
        "degree_heating_week",
        "sea_surface_temperature_anomaly",
    }
    assert argo["predictor"]["match_kind"] == "proxy"
    assert argo["predictor"]["matched_variables"] == ["sea_water_temperature"]
    assert argo["outcome"]["match_kind"] == "none"


def test_ph_calcification_case_has_no_validation_dataset():
    result = match_claim_to_datasets(load_json(PH_CLAIM))
    assert result["overall_status"] == "no_validation_dataset"
    assert result["recommendations"] == []
    assert result["partial_matches"] == []
    assert {item["dataset_id"] for item in result["excluded"]} == {
        "DATASET-ARGO-GDAC-CORE-PROFILES",
        "DATASET-NOAA-CRW-5KM-V3.1",
    }
    assert {item["concept_id"] for item in result["missing_requirements"]} == {
        "ocean_ph",
        "calcification",
    }


def test_output_schema_and_ids_are_stable():
    claim_schema = load_json(CLAIM_SCHEMA)
    Draft202012Validator(claim_schema).validate(load_json(BLEACHING_CLAIM))
    Draft202012Validator(claim_schema).validate(load_json(PH_CLAIM))
    result = bleaching_result()
    schema = load_json(SCHEMA)
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(result)
    assert result == bleaching_result()
    assert result["match_id"].startswith("DM-")
    assert len({item["requirement_id"] for item in result["requirements"]["variables"]}) == 2


def test_unrecognized_variables_require_human_confirmation():
    claim = load_json(BLEACHING_CLAIM)
    claim["subject"] = "phytoplankton fluorescence"
    claim["object"] = "predator migration"
    claim["scope"]["variables"] = []
    result = match_claim_to_datasets(claim)
    assert result["requirements"]["variables"] == []
    assert result["overall_status"] == "needs_human_confirmation"
    assert "No controlled measurable variable" in result["assumptions"][0]


def test_new_scope_variable_becomes_covariate_and_baseline_is_explicit():
    claim = load_json(BLEACHING_CLAIM)
    claim["scope"]["variables"].append("salinity")
    claim["scope"]["time"] = "2023-07-01 to 2023-07-31"
    claim["normalized_claim"] += " The analysis estimates a long-term trend."
    result = match_claim_to_datasets(claim)
    assert ("covariate", "salinity") in [
        (item["role"], item["concept_id"])
        for item in result["requirements"]["variables"]
    ]
    assert result["requirements"]["baseline"]["required"] is True
    assert result["requirements"]["temporal"]["start_date"] == "2023-07-01"
    assert result["requirements"]["temporal"]["end_date"] == "2023-07-31"


def test_catalog_with_direct_outcome_can_be_full_candidate():
    catalog = deepcopy(load_catalog())
    crw = next(item for item in catalog["entries"] if item["dataset_id"] == "DATASET-NOAA-CRW-5KM-V3.1")
    crw["variables"].append(
        {
            "canonical_name": "coral_bleaching_response",
            "source_names": ["BLEACHING_RESPONSE"],
            "aliases": ["observed coral bleaching response"],
            "units": "fraction",
        }
    )
    result = match_claim_to_datasets(load_json(BLEACHING_CLAIM), catalog)
    assert result["overall_status"] == "full_validation_candidate"
    assert result["recommendations"][0]["dataset_id"] == "DATASET-NOAA-CRW-5KM-V3.1"


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda claim: claim.pop("subject"), "missing required fields"),
        (lambda claim: claim.__setitem__("claim_id", "bad"), "claim_id"),
        (lambda claim: claim.__setitem__("review_status", "rejected"), "Rejected Claims"),
    ],
)
def test_invalid_claims_fail_closed(mutate, message):
    claim = load_json(BLEACHING_CLAIM)
    mutate(claim)
    with pytest.raises(DatasetMatcherError, match=message):
        match_claim_to_datasets(claim)


def test_cli_json_human_output_and_refuse_overwrite(tmp_path, capsys):
    output = tmp_path / "dataset-match.json"
    command = [
        "dataset-match",
        "--claim",
        str(BLEACHING_CLAIM),
        "--output",
        str(output),
        "--json",
    ]
    assert main(command) == 0
    stdout_result = json.loads(capsys.readouterr().out)
    assert stdout_result == load_json(output)
    assert stdout_result["overall_status"] == "partial_validation_only"

    assert main(command) == 5
    assert "Refusing to overwrite" in capsys.readouterr().err

    assert main(["dataset-match", "--claim", str(PH_CLAIM)]) == 0
    human = capsys.readouterr().out
    assert "Overall status: no_validation_dataset" in human
    assert "Network requests: 0" in human
    assert "Model calls: 0" in human
