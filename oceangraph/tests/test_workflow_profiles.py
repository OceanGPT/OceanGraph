import json
from pathlib import Path

import pytest

from oceangraph import cli
from oceangraph.planning import ResearchPlanError, ResearchPlanStore
from oceangraph.retrieval import RetrievalController, _satisfies_time_scope
from oceangraph.resource_bundle import export_workspace_resource
from oceangraph.skill_router import load_skill_manifests, route_request
from oceangraph.workflow_profiles import (
    load_workflow_profiles,
    validate_profile_manifest_alignment,
    validate_workspace_workflow_profile,
)
from oceangraph.workspace import WorkspaceStore


SCHEMA_DIR = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"


def _workspace(tmp_path):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    store = WorkspaceStore(workspaces_dir)
    workspace_id = store.create(
        goal="How do marine heatwaves affect coral bleaching?",
        constraints={
            "after_year": 2015,
            "region": "tropical Pacific",
            "object": "coral",
        },
    ).name
    return store, ResearchPlanStore(store), workspace_id, runs_dir


def _paper_item(paper_id="P1", section="results"):
    return {
        "rank": 1,
        "source": "paper_wiki",
        "type": "paper_section",
        "title": f"Paper {paper_id}",
        "summary": "Direct coral bleaching evidence in the tropical Pacific after 2015.",
        "score": 0.9,
        "url": f"https://example.test/{paper_id}",
        "keywords": ["marine heatwave", "coral bleaching"],
        "graph_path": [],
        "paper": {
            "paper_id": paper_id,
            "section_id": f"{paper_id}#{section}",
            "publication": {"year": 2021, "provenance": {"field": "year"}},
        },
        "provenance": {"provider": "fixture", "raw_id": f"{paper_id}#{section}"},
        "raw": {
            "paper": {"id": paper_id, "year": 2021, "title": f"Paper {paper_id}"},
            "section": {"id": f"{paper_id}#{section}", "summary": "Direct evidence."},
        },
    }


def _record_run(store, plan_store, runs_dir, workspace_id, action_id, run_id, items):
    plan = plan_store.load(workspace_id)
    workspace = store.load(workspace_id)
    branch_id = plan["branch_id"]
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True)
    action = next(item for item in plan["actions"] if item["action_id"] == action_id)
    metadata = {
        "run_id": run_id,
        "workspace_id": workspace_id,
        "parent_run_id": workspace["branches"][branch_id]["head_run_id"],
        "branch_id": branch_id,
        "query": action["query"],
        "command": "workspace continue papers",
        "status": "success",
        "created_at": "2026-10-12T00:00:00Z",
        "plan_id": plan["plan_id"],
        "action_id": action_id,
        "inherited_constraints": plan["scope"]["hard_constraints"],
        "constraint_updates": plan["scope"]["hard_constraints"],
    }
    (run_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    (run_dir / "evidence.json").write_text(
        json.dumps({"schema_version": "2.0", "items": items}), encoding="utf-8"
    )
    store.record_run(workspace_id, run_dir)
    plan_store.record_execution(
        workspace_id,
        action_id,
        run_id=run_id,
        status="success",
        query=action["query"],
        endpoint=action["endpoint"],
        evidence_count=len(items),
    )


def test_central_profiles_align_with_manifests_and_route_contract():
    profiles = load_workflow_profiles()
    manifests = load_skill_manifests()
    validate_profile_manifest_alignment(profiles, manifests)
    assert set(profiles["skills"]) == set(manifests)

    flash = route_request("写一份珊瑚白化文献综述", workflow_mode="flash")
    full = route_request("写一份珊瑚白化文献综述", workflow_mode="full")
    assert flash["execution_contract"]["budget"]["effective_requests"] == 2
    assert flash["execution_contract"]["budget"]["default_top_k"] == 3
    assert full["execution_contract"]["budget"]["effective_requests"] == 12
    assert full["execution_contract"]["workflow_stages"]["verification_enabled"] is True
    assert full["execution_contract"]["budget"]["profile_version"] == "1.1"
    assert profiles["verification_query_suffixes"] == {
        "core_relation": "independent replication observational validation",
        "mechanism": "competing pathways mediation physiological response",
        "region": "independent site-specific regional observations",
        "time": "independent longitudinal time-series validation",
        "event_evidence": "independent primary-source event reporting",
        "conflict": "replication failure contradictory findings scope limitations",
    }
    assert load_workflow_profiles("1.0")["profile_version"] == "1.0"


@pytest.mark.parametrize(
    "skill_id,expected",
    [
        ("ocean-literature-review", ["core_relation", "mechanism"]),
        ("ocean-event-investigator", ["event_evidence", "mechanism"]),
        ("ocean-trend-report", ["core_relation", "event_evidence"]),
    ],
)
def test_flash_plan_uses_task_aware_coverage_and_writes_profile(
    tmp_path, skill_id, expected
):
    store, plan_store, workspace_id, _ = _workspace(tmp_path)
    plan = plan_store.create_profiled(
        workspace_id, skill_id=skill_id, workflow_mode="flash"
    )
    assert [cell["kind"] for cell in plan["coverage_cells"]] == expected
    assert len(plan["actions"]) == 2
    assert all(action["workflow_stage"] == "base_coverage" for action in plan["actions"])
    assert all(action["request_budget"]["top_k"] == 3 for action in plan["actions"])
    assert plan["budget"] == {"max_requests": 2, "default_top_k": 3, "used_requests": 0}
    profile_path = store.workspace_dir(workspace_id) / "workflow-profile.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    validate_workspace_workflow_profile(profile)
    assert profile["skill_id"] == skill_id
    assert profile["effective_mode"] == "flash"
    assert store.load(workspace_id)["artifacts"]["workflow_profile"] == "workflow-profile.json"


def test_full_plan_orders_base_before_verification_and_validates_schema(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    store, plan_store, workspace_id, _ = _workspace(tmp_path)
    plan = plan_store.create_profiled(
        workspace_id,
        skill_id="ocean-literature-review",
        workflow_mode="full",
    )
    base = [action for action in plan["actions"] if action["workflow_stage"] == "base_coverage"]
    verification = [
        action for action in plan["actions"] if action["workflow_stage"] == "verification"
    ]
    assert [cell["kind"] for cell in plan["coverage_cells"]] == [
        "core_relation",
        "mechanism",
        "region",
        "time",
        "conflict",
    ]
    assert len(base) == 5
    assert len(verification) == 5
    assert all(action["stage_order"] == 0 for action in base)
    assert all(action["stage_order"] == 1 for action in verification)
    assert all(action["depends_on"] for action in verification)
    assert "independent replication observational validation" in verification[0]["query"]
    assert plan["workflow_profile"]["profile_version"] == "1.1"

    profile = json.loads(
        (store.workspace_dir(workspace_id) / "workflow-profile.json").read_text(
            encoding="utf-8"
        )
    )
    for name, instance in (
        ("workflow-profiles-1.0.schema.json", load_workflow_profiles("1.0")),
        ("workflow-profiles-1.1.schema.json", load_workflow_profiles()),
        ("workspace-workflow-profile-1.1.schema.json", profile),
    ):
        schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(instance)


def test_time_scope_alias_is_normalized_and_creates_time_coverage(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(
        goal="How do marine heatwaves affect coral bleaching after 2015?",
        constraints={"time_scope": "after 2015"},
    ).name
    plan = ResearchPlanStore(store).create_profiled(
        workspace_id,
        skill_id="ocean-literature-review",
        workflow_mode="full",
    )
    assert plan["scope"]["time"] == {"after_year": 2015}
    assert "time" in [cell["kind"] for cell in plan["coverage_cells"]]
    assert not any(
        item.get("coverage_kind") == "time" and item.get("reason") == "not_applicable"
        for item in plan["workflow_profile"]["skipped_or_compressed_stages"]
    )
    assert _satisfies_time_scope(_paper_item("P2015"), {"after_year": 2015}) is True
    item_2015 = _paper_item("P2015")
    item_2015["paper"]["publication"]["year"] = 2015
    assert _satisfies_time_scope(item_2015, plan["scope"]["time"]) is False
    item_2016 = _paper_item("P2016")
    item_2016["paper"]["publication"]["year"] = 2016
    assert _satisfies_time_scope(item_2016, plan["scope"]["time"]) is True


@pytest.mark.parametrize("text", ["2015-2020", "2015–2020", "2015 to 2020"])
def test_time_scope_range_and_mapping_have_canonical_scope(tmp_path, text):
    plans = []
    for index, value in enumerate((text, {"start_date": 2015, "end_date": 2020})):
        store = WorkspaceStore(tmp_path / f"workspaces-{index}")
        workspace_id = store.create(
            goal="Coral bleaching literature review",
            constraints={"time_scope": value},
        ).name
        plans.append(
            ResearchPlanStore(store).create_profiled(
                workspace_id,
                skill_id="ocean-literature-review",
                workflow_mode="standard",
            )
        )
    assert plans[0]["scope"]["time"] == {"start_date": 2015, "end_date": 2020}
    assert plans[1]["scope"]["time"] == plans[0]["scope"]["time"]


def test_v10_workspace_profile_remains_loadable_and_resumable(tmp_path):
    store, plan_store, workspace_id, runs_dir = _workspace(tmp_path)
    plan_store.create_profiled(
        workspace_id,
        skill_id="ocean-literature-review",
        workflow_mode="flash",
    )
    root = store.workspace_dir(workspace_id)
    plan_path = root / "research-plan.json"
    profile_path = root / "workflow-profile.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    plan["workflow_profile"]["profile_version"] = "1.0"
    profile["profile_version"] = "1.0"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    profile_path.write_text(json.dumps(profile), encoding="utf-8")

    validate_workspace_workflow_profile(profile)
    assert plan_store.load(workspace_id)["workflow_profile"]["profile_version"] == "1.0"
    checkpoint = RetrievalController(store, plan_store, runs_dir).start(workspace_id)
    assert checkpoint["workflow_profile"]["profile_version"] == "1.0"


@pytest.mark.parametrize(
    "constraints,error",
    [
        ({"time_scope": "recent years"}, "Invalid time_scope"),
        ({"time_scope": "2020-2015"}, "start year"),
        (
            {"after_year": 2015, "time_scope": {"after_year": 2016}},
            "Conflicting time constraint",
        ),
    ],
)
def test_invalid_or_conflicting_time_scope_fails_before_plan_write(
    tmp_path, constraints, error
):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(
        goal="Coral bleaching literature review", constraints=constraints
    ).name
    with pytest.raises(ResearchPlanError, match=error):
        ResearchPlanStore(store).create_profiled(
            workspace_id,
            skill_id="ocean-literature-review",
            workflow_mode="standard",
        )
    assert not (store.workspace_dir(workspace_id) / "research-plan.json").exists()


def test_verification_v11_rebuilds_diverse_queries_from_goal(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    goal = "How do marine heatwaves affect coral bleaching after 2015?"
    workspace_id = store.create(
        goal=goal,
        constraints={"time_scope": "after 2015", "region": "tropical Pacific"},
    ).name
    plan = ResearchPlanStore(store).create_profiled(
        workspace_id,
        skill_id="ocean-literature-review",
        workflow_mode="full",
    )
    cells = {cell["cell_id"]: cell for cell in plan["coverage_cells"]}
    conflict = next(
        action
        for action in plan["actions"]
        if action.get("workflow_stage") == "verification"
        and cells[action["coverage_cell_ids"][0]]["kind"] == "conflict"
    )
    assert conflict["query"].startswith(goal)
    assert "replication failure contradictory findings scope limitations" in conflict["query"]
    assert "null result contrary evidence boundary conditions" not in conflict["query"]
    assert conflict["query"].count("after 2015") == 1
    assert conflict["query"].count("tropical Pacific") == 1


def test_gain_summary_separates_source_coverage_only_and_no_gain_rounds(tmp_path):
    store, plan_store, workspace_id, runs_dir = _workspace(tmp_path)
    plan = plan_store.create_profiled(
        workspace_id,
        skill_id="ocean-literature-review",
        workflow_mode="full",
    )
    controller = RetrievalController(store, plan_store, runs_dir)
    controller.start(workspace_id, max_no_gain_rounds=2, min_new_documents=1)
    item = _paper_item()
    item["summary"] = (
        "A physiological mechanism and pathway affecting coral bleaching in the "
        "tropical Pacific after 2015."
    )
    item["raw"]["section"]["summary"] = item["summary"]

    _record_run(store, plan_store, runs_dir, workspace_id, "QA-0001", "RUN-01", [item])
    controller.observe_run(workspace_id, "QA-0001", "RUN-01")
    _record_run(store, plan_store, runs_dir, workspace_id, "QA-0002", "RUN-02", [item])
    controller.observe_run(workspace_id, "QA-0002", "RUN-02")
    conflict_action = next(
        action
        for action in plan["actions"]
        if action.get("workflow_stage") == "base_coverage"
        and any(
            cell["kind"] == "conflict"
            and cell["cell_id"] in action["coverage_cell_ids"]
            for cell in plan["coverage_cells"]
        )
    )
    _record_run(
        store,
        plan_store,
        runs_dir,
        workspace_id,
        conflict_action["action_id"],
        "RUN-03",
        [],
    )
    controller.observe_run(workspace_id, conflict_action["action_id"], "RUN-03")

    gain = controller.coverage(workspace_id)["gain_summary"]
    assert gain == {
        "new_document_count": 1,
        "new_evidence_count": 1,
        "newly_covered_cell_count": 2,
        "source_gain_rounds": 1,
        "coverage_only_rounds": 1,
        "no_gain_rounds": 1,
        "last_round": {
            "new_document_count": 0,
            "new_evidence_count": 0,
            "newly_covered_cell_count": 0,
        },
    }
    status = controller.render_status(workspace_id)
    assert "Corpus gain: documents=1, evidence=1, source-gain-rounds=1" in status
    assert "Coverage gain: newly-covered=2, coverage-only-rounds=1, no-gain-rounds=1" in status


def test_full_user_cap_records_compressed_verification_stage(tmp_path):
    _, plan_store, workspace_id, _ = _workspace(tmp_path)
    plan = plan_store.create_profiled(
        workspace_id,
        skill_id="ocean-trend-report",
        workflow_mode="full",
        max_requests=3,
    )
    assert plan["budget"]["max_requests"] == 3
    assert len(plan["actions"]) == 3
    assert all(action["workflow_stage"] == "base_coverage" for action in plan["actions"])
    assert {
        (item["stage"], item["reason"])
        for item in plan["workflow_profile"]["skipped_or_compressed_stages"]
    } >= {
        ("verification", "compressed_by_request_budget"),
        ("fulltext", "not_available"),
        ("client_model", "not_available"),
    }


def test_covered_cell_disables_its_pending_verification(tmp_path):
    store, plan_store, workspace_id, runs_dir = _workspace(tmp_path)
    plan_store.create_profiled(
        workspace_id,
        skill_id="ocean-literature-review",
        workflow_mode="full",
    )
    controller = RetrievalController(store, plan_store, runs_dir)
    controller.start(workspace_id, max_no_gain_rounds=2, min_new_documents=1)
    _record_run(
        store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0001",
        "RUN-COVERED",
        [_paper_item()],
    )
    controller.observe_run(workspace_id, "QA-0001", "RUN-COVERED")
    assert controller.next_action(workspace_id)["action_id"] == "QA-0002"
    updated = plan_store.load(workspace_id)
    verification = next(
        action
        for action in updated["actions"]
        if action.get("verification_for_action_id") == "QA-0001"
    )
    assert verification["status"] == "disabled"
    assert verification["skip_reason"] == "coverage_already_satisfied"
    assert any(
        item.get("action_id") == verification["action_id"]
        and item.get("reason") == "coverage_already_satisfied"
        for item in updated["workflow_profile"]["skipped_or_compressed_stages"]
    )


def test_flash_to_full_upgrade_preserves_lineage_and_deduplicates(tmp_path):
    store, plan_store, workspace_id, runs_dir = _workspace(tmp_path)
    flash = plan_store.create_profiled(
        workspace_id,
        skill_id="ocean-literature-review",
        workflow_mode="flash",
    )
    controller = RetrievalController(store, plan_store, runs_dir)
    controller.start(workspace_id, max_no_gain_rounds=1, min_new_documents=1)
    first_item = _paper_item()
    _record_run(store, plan_store, runs_dir, workspace_id, "QA-0001", "RUN-01", [first_item])
    first_trace = controller.observe_run(workspace_id, "QA-0001", "RUN-01")
    assert first_trace["new_document_count"] == 1
    controller.stop(workspace_id, "action_limit")
    before = controller.load_checkpoint(workspace_id)

    full = plan_store.upgrade_profile(workspace_id, workflow_mode="full")
    assert full["plan_id"] == flash["plan_id"]
    assert full["workflow_profile"]["profile_revision"] == 2
    assert full["actions"][0]["executions"][0]["run_id"] == "RUN-01"
    assert len(full["actions"]) > len(flash["actions"])
    assert full["budget"]["used_requests"] == 1

    resumed = controller.start(
        workspace_id, resume=True, max_no_gain_rounds=2, min_new_documents=1
    )
    assert resumed["retrieval_id"] == before["retrieval_id"]
    assert resumed["round_count"] == 1
    assert resumed["known_document_ids"] == before["known_document_ids"]
    assert resumed["workflow_profile"]["effective_mode"] == "full"
    assert resumed["workflow_profile"]["profile_revision"] == 2

    next_action = controller.next_action(workspace_id)
    assert next_action["action_id"] == "QA-0002"
    _record_run(
        store,
        plan_store,
        runs_dir,
        workspace_id,
        next_action["action_id"],
        "RUN-02",
        [first_item],
    )
    duplicate_trace = controller.observe_run(
        workspace_id, next_action["action_id"], "RUN-02"
    )
    assert duplicate_trace["new_document_count"] == 0
    assert duplicate_trace["new_evidence_count"] == 0
    assert duplicate_trace["workflow_profile"]["effective_mode"] == "full"
    assert duplicate_trace["workflow_profile"]["stage"] == "base_coverage"


def test_profile_upgrade_rejects_downgrade_and_legacy_plan(tmp_path):
    _, plan_store, workspace_id, _ = _workspace(tmp_path / "profile")
    plan_store.create_profiled(
        workspace_id,
        skill_id="ocean-event-investigator",
        workflow_mode="full",
    )
    with pytest.raises(ResearchPlanError, match="increase depth"):
        plan_store.upgrade_profile(workspace_id, workflow_mode="standard")

    _, legacy_store, legacy_id, _ = _workspace(tmp_path / "legacy")
    legacy_store.create_deterministic(legacy_id)
    with pytest.raises(ResearchPlanError, match="Legacy manual plans"):
        legacy_store.upgrade_profile(legacy_id, workflow_mode="full")


def test_profile_cli_create_upgrade_and_offline_run_metadata(tmp_path):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    store = WorkspaceStore(workspaces_dir)
    workspace_id = store.create(goal="coral bleaching literature review").name
    common = [
        "--offline",
        "--workspaces-dir",
        str(workspaces_dir),
        "--runs-dir",
        str(runs_dir),
        "workspace",
    ]
    assert cli.main(
        common
        + [
            "plan",
            "create",
            workspace_id,
            "--skill-id",
            "ocean-literature-review",
            "--workflow-mode",
            "flash",
        ]
    ) == 0
    assert cli.main(
        common + ["retrieve", "run", workspace_id, "--max-actions", "1"]
    ) == 0
    workspace = store.load(workspace_id)
    first_run = Path(workspace["runs"][0]["run_dir"])
    metadata = json.loads((first_run / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["workflow_profile"]["effective_mode"] == "flash"
    assert metadata["workflow_profile"]["stage"] == "base_coverage"
    plan_id = ResearchPlanStore(store).load(workspace_id)["plan_id"]

    assert cli.main(
        common
        + [
            "plan",
            "upgrade",
            workspace_id,
            "--workflow-mode",
            "full",
        ]
    ) == 0
    upgraded = ResearchPlanStore(store).load(workspace_id)
    assert upgraded["plan_id"] == plan_id
    assert upgraded["workflow_profile"]["effective_mode"] == "full"
    resource = export_workspace_resource(
        store, workspace_id, tmp_path / "resource", branch_id="main"
    )
    exported_profile = json.loads(
        (resource / "workspace" / "workflow-profile.json").read_text(encoding="utf-8")
    )
    assert exported_profile["effective_mode"] == "full"
