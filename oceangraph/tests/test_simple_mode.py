from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

from oceangraph import cli
from oceangraph.document_ingest import DocumentIngestor
from oceangraph.simple_mode import (
    SimpleModeError,
    classify_input,
    load_workflow_adapters,
    render_planner_v2_prompt,
    run_simple_mode,
    validate_planner_v2_output,
)
from oceangraph.workspace import WorkspaceStore


FIXTURES = Path(__file__).parent / "fixtures"
PACKAGE = Path(__file__).parents[1] / "src" / "oceangraph"
CLAIM = FIXTURES / "dataset_match_bleaching_claim_v1.json"
GRID = PACKAGE / "data" / "grids" / "noaa_crw_grid_v1.nc"


def _validate_saved_package(package):
    jsonschema = pytest.importorskip("jsonschema")
    schema_root = PACKAGE / "schema"
    for key, filename in (
        ("plan", "simple-orchestration-plan-2.0.schema.json"),
        ("state", "simple-orchestration-state-2.0.schema.json"),
        ("result", "simple-task-result-2.0.schema.json"),
    ):
        schema = json.loads((schema_root / filename).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(package[key])


def _start_observation_task(tmp_path, *, claim=CLAIM, grid=GRID):
    store = WorkspaceStore(tmp_path / "workspaces")
    package = run_simple_mode(
        store=store,
        request="用这些观测验证珊瑚白化假设",
        input_paths=[claim, grid],
    )
    assert package is not None
    return store, package


def test_registry_is_schema_valid_and_has_unique_bounded_adapters():
    jsonschema = pytest.importorskip("jsonschema")
    registry_path = PACKAGE / "data" / "workflow" / "workflow-adapters-1.0.json"
    schema_path = PACKAGE / "schema" / "workflow-adapters-1.0.schema.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.Draft202012Validator(schema).validate(registry)

    adapters = load_workflow_adapters()
    assert len(adapters) == 14
    assert len(adapters) == len(set(adapters))
    assert adapters["ocean-observation-validation"]["api_policy"] == "never"
    assert adapters["ocean-hypothesis-grounding"]["implementation_status"] == "available"


def test_planner_v2_contract_accepts_only_known_nonrepeated_workflows():
    workflow_ids = list(load_workflow_adapters())
    value = {
        "decision": "execute",
        "normalized_goal": "Validate one claim with observations",
        "tasks": [
            {
                "workflow_id": "ocean-observation-validation",
                "objective": "Match, plan, approve, analyze, and validate",
            }
        ],
        "clarification_question": None,
    }
    assert validate_planner_v2_output(
        value, allowed_workflow_ids=workflow_ids
    ) == value
    repeated = dict(value)
    repeated["tasks"] = value["tasks"] * 2
    with pytest.raises(SimpleModeError, match="invalid or repeated"):
        validate_planner_v2_output(repeated, allowed_workflow_ids=workflow_ids)
    unknown = dict(value)
    unknown["tasks"] = [{"workflow_id": "ocean-unknown", "objective": "x"}]
    with pytest.raises(SimpleModeError, match="invalid or repeated"):
        validate_planner_v2_output(unknown, allowed_workflow_ids=workflow_ids)

    rendered = render_planner_v2_prompt(
        {
            "request": "validate observations",
            "candidate_workflows": workflow_ids,
            "input_kinds": ["claim", "netcdf"],
        }
    )
    assert "{{INPUT_JSON}}" not in rendered
    assert str(CLAIM) not in rendered


def test_input_classifier_recognizes_claim_netcdf_and_structured_document():
    assert classify_input(CLAIM)["kind"] == "claim"
    assert classify_input(GRID)["kind"] == "netcdf"
    assert classify_input(FIXTURES / "document_ingest_structured_v1.json")["kind"] == "document"


def test_observation_validation_pauses_for_exact_approval_then_completes(tmp_path):
    store, package = _start_observation_task(tmp_path)
    assert package["result"]["status"] == "awaiting_approval"
    assert package["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }
    checkpoint_id = package["state"]["approval_checkpoints"][0]["checkpoint_id"]
    _validate_saved_package(package)

    completed = run_simple_mode(
        store=store,
        request="继续执行已批准的分析",
        workspace_id=package["state"]["workspace_id"],
        approve=checkpoint_id,
    )
    assert completed is not None
    assert completed["result"]["status"] == "completed"
    assert completed["result"]["summary"] == {
        "analysis_status": "success",
        "validation_status": "partial_validation",
        "alignment": "not_assessable",
        "relation_type": "tests_predictor_component",
    }
    assert completed["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }
    _validate_saved_package(completed)


def test_observation_validation_rejects_wrong_checkpoint(tmp_path):
    store, package = _start_observation_task(tmp_path)
    with pytest.raises(SimpleModeError, match="does not match"):
        run_simple_mode(
            store=store,
            request="continue",
            workspace_id=package["state"]["workspace_id"],
            approve="AP-wrong",
        )


def test_observation_validation_rejects_changed_input_after_planning(tmp_path):
    claim = tmp_path / "claim.json"
    grid = tmp_path / "grid.nc"
    shutil.copy2(CLAIM, claim)
    shutil.copy2(GRID, grid)
    store, package = _start_observation_task(tmp_path, claim=claim, grid=grid)
    checkpoint_id = package["state"]["approval_checkpoints"][0]["checkpoint_id"]
    claim.write_text(claim.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(SimpleModeError, match="Input changed after planning"):
        run_simple_mode(
            store=store,
            request="continue",
            workspace_id=package["state"]["workspace_id"],
            approve=checkpoint_id,
        )


def test_document_input_ingests_and_returns_the_real_workspace_artifact(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    package = run_simple_mode(
        store=store,
        request="读取这篇论文并构建 claim graph",
        input_paths=[FIXTURES / "document_ingest_structured_v1.json"],
    )
    assert package is not None
    assert package["result"]["status"] == "awaiting_input"
    assert package["result"]["pending_requirements"][0]["role"] == "claim_candidates"
    artifact = Path(package["result"]["artifacts"][0])
    assert artifact.is_file()
    assert artifact.parent.parent.name == "documents"
    assert json.loads(artifact.read_text(encoding="utf-8"))["status"] == "success"
    _validate_saved_package(package)


def _document_candidate_file(tmp_path, package):
    document_path = Path(package["result"]["artifacts"][0])
    document = json.loads(document_path.read_text(encoding="utf-8"))
    spans = [
        json.loads(line)
        for line in (document_path.parent / "spans.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    span = next(
        item
        for item in spans
        if item["eligible_for_claims"] and item["text"].startswith("Calcification was lower")
    )
    payload = {
        "candidates": [
            {
                "source_ref": {
                    "document_id": document["document_id"],
                    "span_id": span["span_id"],
                },
                "quoted_claim": span["text"],
                "normalized_claim": "Reduced pH was associated with lower pteropod calcification.",
                "subject": "reduced pH",
                "predicate": "was associated with lower",
                "object": "pteropod calcification",
                "polarity": "affirmed",
                "modality": "associated",
                "scope": {
                    "population_or_object": "pteropods",
                    "region": "",
                    "time": "",
                    "depth": "",
                    "variables": ["pH", "calcification"],
                    "conditions": ["controlled exposure"],
                },
            }
        ]
    }
    path = tmp_path / "claim-candidates.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_document_claim_graph_resumes_with_candidates_and_requires_approval(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    first = run_simple_mode(
        store=store,
        request="读取这篇论文并构建 claim graph",
        input_paths=[FIXTURES / "document_ingest_structured_v1.json"],
    )
    assert first is not None
    candidates = _document_candidate_file(tmp_path, first)
    workspace_id = first["state"]["workspace_id"]

    staged = run_simple_mode(
        store=store,
        request="使用这些候选继续构图",
        workspace_id=workspace_id,
        input_paths=[candidates],
    )
    assert staged is not None
    assert staged["result"]["status"] == "awaiting_approval"
    assert not (store.workspace_dir(workspace_id) / "claims.jsonl").read_text(encoding="utf-8")
    checkpoint = staged["state"]["approval_checkpoints"][0]["checkpoint_id"]
    assert checkpoint.startswith("CR-")
    _validate_saved_package(staged)

    completed = run_simple_mode(
        store=store,
        request="批准导入并构建知识图谱",
        workspace_id=workspace_id,
        approve=checkpoint,
    )
    assert completed is not None
    assert completed["result"]["status"] == "completed"
    assert completed["result"]["summary"]["accepted_claims"] == 1
    assert completed["result"]["summary"]["graph_status"] == "valid"
    assert completed["result"]["summary"]["graph_nodes"] >= 3
    assert completed["result"]["next_workflows"] == ["ocean-resource-export"]
    assert completed["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }
    _validate_saved_package(completed)


def test_document_claim_approval_rejects_changed_candidates(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    first = run_simple_mode(
        store=store,
        request="读取论文并构图",
        input_paths=[FIXTURES / "document_ingest_structured_v1.json"],
    )
    assert first is not None
    candidates = _document_candidate_file(tmp_path, first)
    staged = run_simple_mode(
        store=store,
        request="继续",
        workspace_id=first["state"]["workspace_id"],
        input_paths=[candidates],
    )
    assert staged is not None
    checkpoint = staged["state"]["approval_checkpoints"][0]["checkpoint_id"]
    candidates.write_text(candidates.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(SimpleModeError, match="Input changed after planning"):
        run_simple_mode(
            store=store,
            request="批准",
            workspace_id=first["state"]["workspace_id"],
            approve=checkpoint,
        )


def test_cli_plan_only_classifies_inputs_without_creating_workspace(tmp_path, capsys):
    workspaces = tmp_path / "workspaces"
    code = cli.main(
        [
            "--offline",
            "--workspaces-dir",
            str(workspaces),
            "ask",
            "用这些观测验证珊瑚白化假设",
            "--input",
            str(CLAIM),
            "--input",
            str(GRID),
            "--plan-only",
            "--json",
        ]
    )
    output = json.loads(capsys.readouterr().out)
    assert code == 0
    assert output["result"]["status"] == "ready"
    assert output["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }
    assert not workspaces.exists() or not list(workspaces.iterdir())


def test_workspace_reuses_unique_claim_for_dataset_discovery(tmp_path):
    store, staged = _start_observation_task(tmp_path)
    checkpoint = staged["state"]["approval_checkpoints"][0]["checkpoint_id"]
    completed = run_simple_mode(
        store=store,
        request="批准分析",
        workspace_id=staged["state"]["workspace_id"],
        approve=checkpoint,
    )
    assert completed is not None

    matched = run_simple_mode(
        store=store,
        request="为这个主张匹配可用数据集",
        workspace_id=staged["state"]["workspace_id"],
    )
    assert matched is not None
    assert matched["result"]["status"] == "completed"
    assert matched["result"]["workflow_id"] == "ocean-dataset-discovery"
    assert [item["kind"] for item in matched["result"]["input_bindings"]] == ["claim"]
    assert matched["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }


@pytest.mark.parametrize(
    ("request_text", "workflow_id", "missing"),
    [
        ("用观测验证这个假设", "ocean-observation-validation", {"claim", "netcdf"}),
        ("为这个主张匹配数据集", "ocean-dataset-discovery", {"claim"}),
        ("读取这篇论文并构建 Claim 图", "ocean-document-claim-graph", {"document"}),
        ("验证已有分析结果", "ocean-data-validation", {"claim", "dataset_match", "analysis_plan", "analysis_result"}),
    ],
)
def test_local_workflows_route_and_state_exact_missing_inputs(
    tmp_path, request_text, workflow_id, missing
):
    store = WorkspaceStore(tmp_path / "workspaces")
    package = run_simple_mode(store=store, request=request_text)
    assert package is not None
    assert package["result"]["workflow_id"] == workflow_id
    assert package["result"]["status"] == "awaiting_input"
    assert {item["role"] for item in package["result"]["pending_requirements"]} == missing
    assert package["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }


def test_resource_export_requires_existing_workspace_then_runs_from_same_entry(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    missing = run_simple_mode(store=store, request="把目前结果导出成研究资源")
    assert missing is not None
    assert missing["result"]["status"] == "awaiting_input"
    assert missing["result"]["pending_requirements"][0]["role"] == "workspace"
    assert store.list() == []

    workspace_id = store.create(goal="Export one research branch").name
    exported = run_simple_mode(
        store=store,
        request="把目前结果导出成研究资源",
        workspace_id=workspace_id,
    )
    assert exported is not None
    assert exported["result"]["status"] == "completed"
    assert Path(exported["result"]["artifacts"][0]).name == "resource.json"
    assert exported["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }


@pytest.mark.parametrize(
    ("request_text", "workflow_id"),
    [
        ("基于当前工作区生成假设", "ocean-hypothesis-generator"),
        ("生成当前主题的研究空白地图", "ocean-research-gap-map"),
        ("为当前假设生成观测计划", "ocean-observation-planner"),
    ],
)
def test_workspace_required_workflows_request_workspace_without_calls(
    tmp_path, request_text, workflow_id
):
    package = run_simple_mode(
        store=WorkspaceStore(tmp_path / "workspaces"), request=request_text
    )
    assert package is not None
    assert package["result"]["workflow_id"] == workflow_id
    assert package["result"]["status"] == "awaiting_input"
    assert package["result"]["pending_requirements"][0]["role"] == "workspace"
    assert package["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }


def test_multiple_equal_workspace_documents_require_one_explicit_choice(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(goal="Compare two documents").name
    ingestor = DocumentIngestor(store)
    ingestor.ingest(workspace_id, FIXTURES / "document_ingest_structured_v1.json")
    ingestor.ingest(workspace_id, FIXTURES / "document_ingest_tei_v1.xml")

    package = run_simple_mode(
        store=store,
        request="读取这篇论文并构建 Claim 图",
        workspace_id=workspace_id,
    )
    assert package is not None
    assert package["result"]["status"] == "awaiting_input"
    assert package["result"]["summary"]["conflicting_role"] == "document"
    assert len(package["result"]["summary"]["candidates"]) == 2
    assert package["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }
