import json
from pathlib import Path

import pytest

from oceangraph import cli
from oceangraph.evidence import PAPER_SOURCE, normalize_evidence
from oceangraph.literature_review import (
    EVIDENCE_MATRIX_FILE,
    LITERATURE_REVIEW_REPORT_FILE,
    PAPER_MAP_FILE,
    REVIEW_PLAN_FILE,
    LiteratureReviewError,
    assemble_literature_review,
    build_literature_review,
    render_literature_review_report,
    validate_literature_review_package,
)
from oceangraph.planning import ResearchPlanStore
from oceangraph.retrieval import RetrievalController
from oceangraph.workspace import WorkspaceStore


FIXTURE_PATH = (
    Path(__file__).parent / "fixtures" / "literature_review_multirun_v1.json"
)
SCHEMA_DIR = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"


def _build_retrieved_workspace(tmp_path):
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    workspace_store = WorkspaceStore(workspaces_dir)
    workspace_dir = workspace_store.create(
        goal=fixture["goal"],
        constraints=fixture["constraints"],
        workspace_id="WS-LITERATURE-TEST",
    )
    workspace_id = workspace_dir.name
    plan_store = ResearchPlanStore(workspace_store)
    plan_store.create_deterministic(
        workspace_id,
        depth="standard",
        max_requests=5,
        default_top_k=5,
    )
    controller = RetrievalController(workspace_store, plan_store, runs_dir)
    controller.start(workspace_id, max_no_gain_rounds=1)

    for fixture_run in fixture["runs"]:
        plan = plan_store.load(workspace_id)
        workspace = workspace_store.load(workspace_id)
        action_id = fixture_run["action_id"]
        action = next(
            action for action in plan["actions"] if action["action_id"] == action_id
        )
        run_id = fixture_run["run_id"]
        run_dir = runs_dir / run_id
        run_dir.mkdir(parents=True)
        evidence = normalize_evidence(fixture_run["response"], PAPER_SOURCE)
        metadata = {
            "run_id": run_id,
            "workspace_id": workspace_id,
            "parent_run_id": workspace["branches"]["main"]["head_run_id"],
            "branch_id": "main",
            "query": action["query"],
            "command": "workspace continue papers",
            "source": PAPER_SOURCE,
            "status": "success",
            "created_at": f"2026-10-09T00:00:0{len(workspace['runs']) + 1}Z",
            "plan_id": plan["plan_id"],
            "action_id": action_id,
            "inherited_constraints": plan["scope"]["hard_constraints"],
            "constraint_updates": plan["scope"]["hard_constraints"],
        }
        (run_dir / "metadata.json").write_text(
            json.dumps(metadata), encoding="utf-8"
        )
        (run_dir / "evidence.json").write_text(
            json.dumps(evidence), encoding="utf-8"
        )
        workspace_store.record_run(workspace_id, run_dir)
        plan_store.record_execution(
            workspace_id,
            action_id,
            run_id=run_id,
            status="success",
            query=action["query"],
            endpoint="papers",
            evidence_count=len(evidence["items"]),
        )
        trace = controller.observe_run(workspace_id, action_id, run_id)
        if action_id != "QA-0005":
            assert trace["decision"]["continue"] is True

    assert controller.load_checkpoint(workspace_id)["stop_reason"] == "coverage_complete"
    return workspace_store, workspace_id, workspaces_dir, runs_dir


def test_builds_deduplicated_coverage_aware_review_package(tmp_path):
    store, workspace_id, _, _ = _build_retrieved_workspace(tmp_path)

    package = build_literature_review(store, workspace_id)

    validate_literature_review_package(
        package,
        report=(store.workspace_dir(workspace_id) / LITERATURE_REVIEW_REPORT_FILE).read_text(
            encoding="utf-8"
        ),
    )
    assert package["review_plan"]["status"] == "success"
    assert package["review_plan"]["generation"] == {
        "mode": "deterministic-v1",
        "client_model_calls": 0,
        "network_requests": 0,
    }
    paper_map = package["paper_map"]
    assert paper_map["counts"] == {
        "source_runs": 5,
        "documents": 5,
        "sections": 6,
        "rejected_sections_excluded": 0,
    }
    mechanism = next(
        card for card in paper_map["documents"] if card["raw_paper_id"] == "P-MECH"
    )
    assert mechanism["section_count"] == 2
    assert len(mechanism["section_evidence_ids"]) == 2
    roles = {group["role"] for group in paper_map["groups"]}
    assert {
        "foundation_mechanism",
        "methods_monitoring",
        "regional_context",
        "conflict_boundary",
    } <= roles
    assert paper_map["reading_path"][:3] == [
        "GROUP-01",
        "GROUP-02",
        "GROUP-03",
    ]


def test_matrix_exposes_unknown_method_and_region_without_inference(tmp_path):
    store, workspace_id, _, _ = _build_retrieved_workspace(tmp_path)
    package = assemble_literature_review(store, workspace_id)
    conflict = next(
        card
        for card in package["paper_map"]["documents"]
        if card["raw_paper_id"] == "P-CONFLICT"
    )

    assert conflict["methods"] == []
    assert conflict["regions"] == []
    assert {"methods", "regions", "study_period"} <= set(
        conflict["unknown_fields"]
    )
    assert conflict["support_type"] == "explicit_conflict_signal"
    gaps = {
        gap["dimension"]: gap
        for gap in package["evidence_matrix"]["unfilled_dimensions"]
    }
    assert conflict["evidence_id"] in gaps["methods"]["evidence_ids"]
    assert conflict["evidence_id"] in gaps["regions"]["evidence_ids"]


def test_every_report_evidence_reference_exists_in_paper_map(tmp_path):
    store, workspace_id, _, _ = _build_retrieved_workspace(tmp_path)
    package = assemble_literature_review(store, workspace_id)
    report = render_literature_review_report(package)
    valid_ids = {
        card["evidence_id"] for card in package["paper_map"]["documents"]
    }
    cited_ids = set(__import__("re").findall(r"\[(LR\d+)\]", report))

    assert cited_ids
    assert cited_ids <= valid_ids
    validate_literature_review_package(package, report=report)


def test_assembly_is_deterministic_before_artifact_write(tmp_path):
    store, workspace_id, _, _ = _build_retrieved_workspace(tmp_path)
    first = assemble_literature_review(store, workspace_id)
    second = assemble_literature_review(store, workspace_id)
    assert json.dumps(first, ensure_ascii=False, sort_keys=True) == json.dumps(
        second, ensure_ascii=False, sort_keys=True
    )


def test_builder_writes_all_artifacts_and_refuses_overwrite(tmp_path):
    store, workspace_id, _, _ = _build_retrieved_workspace(tmp_path)
    root = store.workspace_dir(workspace_id)
    build_literature_review(store, workspace_id)

    for name in (
        REVIEW_PLAN_FILE,
        PAPER_MAP_FILE,
        EVIDENCE_MATRIX_FILE,
        "coverage.json",
        LITERATURE_REVIEW_REPORT_FILE,
    ):
        assert (root / name).exists()
    with pytest.raises(LiteratureReviewError, match="Refusing to overwrite"):
        build_literature_review(store, workspace_id)


def test_rejected_section_is_excluded_from_review(tmp_path):
    store, workspace_id, _, _ = _build_retrieved_workspace(tmp_path)
    ledger = store.read_evidence_ledger(workspace_id)
    rejected_id = next(
        evidence_id
        for evidence_id, item in ledger["items"].items()
        if item["title"].startswith("Boundary conditions")
    )
    store.set_evidence_state(workspace_id, rejected_id, state="rejected")

    package = assemble_literature_review(store, workspace_id)
    assert all(
        rejected_id not in card["section_evidence_ids"]
        for card in package["paper_map"]["documents"]
    )
    assert package["review_plan"]["status"] == "success"


def test_missing_plan_and_empty_lineage_fail_before_writing(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(goal="Review coral bleaching").name
    with pytest.raises(LiteratureReviewError, match="research plan"):
        build_literature_review(store, workspace_id)
    assert not (store.workspace_dir(workspace_id) / REVIEW_PLAN_FILE).exists()


def test_literature_review_schemas_are_packaged_json():
    for name in (
        "review-plan-1.0.schema.json",
        "paper-map-1.0.schema.json",
        "evidence-matrix-1.0.schema.json",
    ):
        schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["properties"]["skill_id"]["const"] == "ocean-literature-review"


def test_generated_artifacts_validate_against_draft_2020_12_schemas(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    store, workspace_id, _, _ = _build_retrieved_workspace(tmp_path)
    package = assemble_literature_review(store, workspace_id)
    pairs = (
        ("review-plan-1.0.schema.json", package["review_plan"]),
        ("paper-map-1.0.schema.json", package["paper_map"]),
        ("evidence-matrix-1.0.schema.json", package["evidence_matrix"]),
    )
    for name, instance in pairs:
        schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(instance)


def test_offline_cli_assembles_existing_workspace_without_network_or_model(
    tmp_path, capsys
):
    store, workspace_id, workspaces_dir, runs_dir = _build_retrieved_workspace(
        tmp_path
    )
    code = cli.main(
        [
            "--offline",
            "--workspaces-dir",
            str(workspaces_dir),
            "--runs-dir",
            str(runs_dir),
            "skill",
            "run",
            "ocean-literature-review",
            "--workspace-id",
            workspace_id,
            "--review-version",
            "1.0",
        ]
    )
    output = capsys.readouterr().out

    assert code == 0
    assert "Review version: 1.0" in output
    assert "Status: success" in output
    assert "Source request(s): 0" in output
    assert "Network request: no" in output
    assert "Client-side model call: no" in output
    workspace = store.load(workspace_id)
    assert workspace["artifacts"]["literature_paper_map"] == PAPER_MAP_FILE
