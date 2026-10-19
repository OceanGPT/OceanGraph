from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import shutil

from jsonschema import Draft202012Validator
import pytest

from oceangraph.analysis_executor import (
    approve_analysis_plan,
    create_analysis_plan,
    execute_analysis_plan,
    write_analysis_plan,
)
from oceangraph.cli import main
from oceangraph.data_validator import (
    DataValidationError,
    record_validation_in_workspace,
    run_data_validation,
)
from oceangraph.dataset_matcher import match_claim_to_datasets
from oceangraph.graph_ledger import GraphLedger
from oceangraph.grid_adapter import query_grid_file
from oceangraph.skill_router import route_request
from oceangraph.workspace import WorkspaceStore


PACKAGE_ROOT = Path(__file__).parents[1] / "src/oceangraph"
FIXTURES = Path(__file__).parent / "fixtures"
GRID_FIXTURE = PACKAGE_ROOT / "data/grids/noaa_crw_grid_v1.nc"
CLAIM_FIXTURE = FIXTURES / "dataset_match_bleaching_claim_v1.json"
VALIDATION_SCHEMA = PACKAGE_ROOT / "schema/data-validation-1.0.schema.json"
RELATION_SCHEMA = PACKAGE_ROOT / "schema/analysis-claim-relation-1.0.schema.json"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> Path:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def build_case(tmp_path: Path, *, local_source: bool = False):
    tmp_path.mkdir(parents=True, exist_ok=True)
    claim_path = tmp_path / "claim.json"
    shutil.copy2(CLAIM_FIXTURE, claim_path)
    claim = read_json(claim_path)
    match_path = write_json(
        tmp_path / "dataset-match.json", match_claim_to_datasets(claim)
    )
    source = GRID_FIXTURE
    if local_source:
        source = tmp_path / "grid.nc"
        shutil.copy2(GRID_FIXTURE, source)
    normalized = query_grid_file(
        source,
        variables=["ssta"],
        start_date="2023-07-01",
        end_date="2023-07-03",
    )
    input_path = write_json(tmp_path / "grid-subset.json", normalized)
    draft = create_analysis_plan(
        input_path,
        dataset_match_path=match_path,
        variable="sea_surface_temperature_anomaly",
        operations=["summary", "temporal_mean", "linear_trend"],
        group_by="day",
        min_records=3,
        min_time_points=3,
        min_coverage_fraction=0.5,
    )
    plan_path = write_analysis_plan(
        tmp_path / "approved-plan.json", approve_analysis_plan(draft)
    )
    result, analysis_dir = execute_analysis_plan(plan_path, tmp_path / "analysis")
    assert result["status"] == "success"
    return {
        "claim": claim_path,
        "match": match_path,
        "plan": plan_path,
        "result": analysis_dir / "result.json",
        "source": source,
    }


def run_case(case, output: Path, *, generated_at="2026-10-14T00:00:00Z"):
    return run_data_validation(
        claim_path=case["claim"],
        dataset_match_path=case["match"],
        analysis_plan_path=case["plan"],
        analysis_result_path=case["result"],
        output_dir=output,
        generated_at=generated_at,
    )


def test_partial_validation_keeps_bleaching_outcome_unresolved_and_passes_schemas(tmp_path):
    case = build_case(tmp_path)
    validation, relation, output = run_case(case, tmp_path / "validation")
    assert validation["status"] == "partial_validation"
    assert validation["evidence_level"] == "descriptive_consistency"
    assert validation["tested_components"] == [
        {
            "requirement_id": "REQ-9ba29a77a1d96e207f95",
            "role": "predictor",
            "concept_id": "thermal_stress",
            "match_kind": "direct",
            "variable": "sea_surface_temperature_anomaly",
        }
    ]
    assert [item["concept_id"] for item in validation["untested_components"]] == [
        "coral_bleaching_response"
    ]
    assert relation["evidence_level"] == "descriptive_consistency"
    assert validation["alignment"] == "not_assessable"
    assert relation["relation_type"] == "tests_predictor_component"
    report = (output / "report-data-validation.md").read_text(encoding="utf-8")
    assert "does not establish statistical association or causality" in report
    assert "coral_bleaching_response" in report
    for schema_path, value in (
        (VALIDATION_SCHEMA, validation),
        (RELATION_SCHEMA, relation),
    ):
        schema = read_json(schema_path)
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(value)


def test_fixed_inputs_are_deterministic_and_output_cannot_be_overwritten(tmp_path):
    case = build_case(tmp_path)
    first, first_relation, _ = run_case(case, tmp_path / "first")
    second, second_relation, _ = run_case(case, tmp_path / "second")
    assert first == second
    assert first_relation == second_relation
    with pytest.raises(DataValidationError, match="overwrite"):
        run_case(case, tmp_path / "first")


def test_tampered_analysis_result_is_rejected_before_output_creation(tmp_path):
    case = build_case(tmp_path)
    tampered = read_json(case["result"])
    tampered["summary"]["mean"] += 1
    write_json(tmp_path / "tampered-result.json", tampered)
    case["result"] = tmp_path / "tampered-result.json"
    output = tmp_path / "rejected"
    with pytest.raises(DataValidationError, match="deterministic replay"):
        run_case(case, output)
    assert not output.exists()


def test_tampered_source_is_rejected_by_sha_chain(tmp_path):
    case = build_case(tmp_path, local_source=True)
    case["source"].write_bytes(case["source"].read_bytes() + b"tamper")
    output = tmp_path / "rejected-source"
    with pytest.raises(DataValidationError, match="current inputs"):
        run_case(case, output)
    assert not output.exists()


def test_tampered_plan_input_and_dataset_match_are_each_rejected(tmp_path):
    plan_case = build_case(tmp_path / "plan-case")
    plan = read_json(plan_case["plan"])
    plan["quality_gates"]["min_records"] += 1
    tampered_plan = write_json(tmp_path / "tampered-plan.json", plan)
    plan_case["plan"] = tampered_plan
    with pytest.raises(DataValidationError, match="fingerprint"):
        run_case(plan_case, tmp_path / "rejected-plan")

    input_case = build_case(tmp_path / "input-case")
    input_path = Path(read_json(input_case["plan"])["input"]["path"])
    input_path.write_text(input_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(DataValidationError, match="current inputs"):
        run_case(input_case, tmp_path / "rejected-input")

    match_case = build_case(tmp_path / "match-case")
    match_case["match"].write_text(
        match_case["match"].read_text(encoding="utf-8") + " ", encoding="utf-8"
    )
    with pytest.raises(DataValidationError, match="Dataset Match SHA-256"):
        run_case(match_case, tmp_path / "rejected-match")


def test_claim_or_dataset_match_identity_mismatch_is_rejected(tmp_path):
    case = build_case(tmp_path)
    claim = read_json(case["claim"])
    claim["fingerprint_sha256"] = "2" * 64
    write_json(tmp_path / "other-claim.json", claim)
    case["claim"] = tmp_path / "other-claim.json"
    with pytest.raises(DataValidationError, match="fingerprint"):
        run_case(case, tmp_path / "rejected-claim")


def test_workspace_records_separate_analysis_node_and_relation(tmp_path):
    case = build_case(tmp_path)
    validation, relation, output = run_case(case, tmp_path / "validation")
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(goal="Validate a bleaching Claim with observations").name
    recorded = record_validation_in_workspace(
        workspace_store=store,
        workspace_id=workspace_id,
        claim=read_json(case["claim"]),
        validation=validation,
        relation=relation,
        run_dir=output,
    )
    graph = GraphLedger(store)
    nodes = graph.current_nodes(workspace_id)
    edges = graph.current_edges(workspace_id)
    assert nodes[validation["analysis"]["analysis_id"]]["node_type"] == "analysis"
    assert nodes[validation["claim"]["claim_id"]]["node_type"] == "claim"
    assert edges[relation["relation_id"]]["target_node_id"] == validation["claim"]["claim_id"]
    assert recorded["relation_edge"]["edge"]["relation"] == relation["relation_type"]
    workspace = store.load(workspace_id)
    assert workspace["artifacts"]["latest_data_validation"] == str(output.resolve())


def test_skill_cli_runs_offline_without_api_or_model(tmp_path, capsys):
    case = build_case(tmp_path)
    output = tmp_path / "cli-validation"
    rc = main(
        [
            "--offline",
            "skill", "run", "ocean-data-validation",
            "--claim", str(case["claim"]),
            "--dataset-match", str(case["match"]),
            "--analysis-plan", str(case["plan"]),
            "--analysis-result", str(case["result"]),
            "--output-dir", str(output),
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert "Status: partial_validation" in captured.out
    assert "Network request: no" in captured.out
    assert "Client-side model call(s): 0" in captured.out
    assert (output / "validation.json").is_file()


def test_router_distinguishes_data_validation_from_literature_claim_check():
    data_route = route_request("用观测数据验证这个海洋热浪与珊瑚白化 claim")
    claim_route = route_request("这个 claim 可靠吗：海洋热浪会影响珊瑚白化")
    assert data_route["selected_skill"]["skill_id"] == "ocean-data-validation"
    assert data_route["execution_contract"]["budget"]["effective_requests"] == 0
    assert claim_route["selected_skill"]["skill_id"] == "ocean-claim-verifier"
