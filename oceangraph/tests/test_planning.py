import json

import pytest

from oceangraph import cli
from oceangraph.artifacts import read_json
from oceangraph.planning import (
    ResearchPlanError,
    ResearchPlanStore,
    validate_research_plan,
)
from oceangraph.workspace import WorkspaceStore


def _workspace_cli(workspaces_dir, runs_dir, *args):
    return cli.main(
        [
            "--offline",
            "--workspaces-dir",
            str(workspaces_dir),
            "--runs-dir",
            str(runs_dir),
            "workspace",
            *args,
        ]
    )


def _create_constrained_workspace(workspaces_dir):
    store = WorkspaceStore(workspaces_dir)
    workspace_dir = store.create(
        goal="How do marine heatwaves affect coral bleaching?",
        constraints={
            "after_year": 2015,
            "region": "tropical Pacific",
            "object": "coral",
        },
        open_questions=["What contrary evidence exists?"],
    )
    return store, workspace_dir.name


def test_deterministic_plan_preserves_hard_constraints_and_targets_coverage(tmp_path):
    store, workspace_id = _create_constrained_workspace(tmp_path / "workspaces")
    plan_store = ResearchPlanStore(store)

    plan = plan_store.create_deterministic(
        workspace_id,
        depth="standard",
        max_requests=6,
        default_top_k=4,
    )

    assert plan["planner"] == {
        "kind": "deterministic",
        "version": "deterministic-v1",
        "model_used": False,
    }
    assert plan["scope"]["research_objects"] == ["coral"]
    assert plan["scope"]["regions"] == ["tropical Pacific"]
    assert plan["scope"]["time"] == {"after_year": 2015}
    assert {cell["kind"] for cell in plan["coverage_cells"]} == {
        "core_relation",
        "mechanism",
        "region",
        "time",
        "conflict",
    }
    cell_ids = {cell["cell_id"] for cell in plan["coverage_cells"]}
    for action in plan["actions"]:
        assert action["hard_constraints"] == plan["scope"]["hard_constraints"]
        assert set(action["coverage_cell_ids"]) <= cell_ids
        assert action["coverage_cell_ids"]
        assert "2015" in action["query"]
        assert "tropical Pacific" in action["query"]
        assert "coral" in action["query"]
        assert action["request_budget"] == {"requests": 1, "top_k": 4}

    workspace_dir = store.workspace_dir(workspace_id)
    followups = read_json(workspace_dir / "followup-queries.json")
    workspace = store.load(workspace_id)
    assert followups["plan_id"] == plan["plan_id"]
    assert len(followups["queries"]) == len(plan["actions"])
    assert workspace["artifacts"]["research_plan"] == "research-plan.json"
    assert workspace["artifacts"]["followup_queries"] == "followup-queries.json"
    assert "research_plan_created" in [
        event["type"] for event in store.read_events(workspace_id)
    ]


def test_plan_refuses_overwrite_and_replace_creates_new_revision(tmp_path):
    store, workspace_id = _create_constrained_workspace(tmp_path / "workspaces")
    plan_store = ResearchPlanStore(store)
    first = plan_store.create_deterministic(workspace_id)

    with pytest.raises(ResearchPlanError, match="already exists"):
        plan_store.create_deterministic(workspace_id)

    second = plan_store.create_deterministic(workspace_id, replace=True)
    assert second["plan_id"] != first["plan_id"]
    assert second["revision"] == first["revision"] + 1


def test_user_can_disable_edit_enable_and_add_plan_actions(tmp_path):
    store, workspace_id = _create_constrained_workspace(tmp_path / "workspaces")
    plan_store = ResearchPlanStore(store)
    plan_store.create_deterministic(workspace_id)

    disabled = plan_store.set_action_enabled(workspace_id, "QA-0001", enabled=False)
    assert disabled["enabled"] is False
    assert disabled["status"] == "disabled"
    with pytest.raises(ResearchPlanError, match="disabled"):
        plan_store.prepare_action(workspace_id, "QA-0001")

    edited = plan_store.edit_action(
        workspace_id,
        "QA-0001",
        purpose="Verify the central relationship with direct observations.",
        query="marine heatwave coral bleaching direct observations after 2015 tropical Pacific",
        top_k=3,
    )
    assert edited["request_budget"]["top_k"] == 3
    enabled = plan_store.set_action_enabled(workspace_id, "QA-0001", enabled=True)
    assert enabled["status"] == "planned"

    added = plan_store.add_action(
        workspace_id,
        purpose="Check species-level differences.",
        query="marine heatwave species differences",
        endpoint="papers",
        coverage_label="Species-level evidence",
        top_k=2,
        depends_on=["QA-0001"],
    )
    assert added["created_by"] == "user"
    assert added["depends_on"] == ["QA-0001"]
    assert added["hard_constraints"]["region"] == "tropical Pacific"
    assert "2015" in added["query"]
    assert "tropical Pacific" in added["query"]
    assert "coral" in added["query"]
    validate_research_plan(plan_store.load(workspace_id))


def test_planned_action_execution_records_actual_run_and_attempted_cell(
    tmp_path, capsys
):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    store, workspace_id = _create_constrained_workspace(workspaces_dir)
    plan_store = ResearchPlanStore(store)
    plan = plan_store.create_deterministic(workspace_id, default_top_k=1)

    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "continue",
        workspace_id,
        "--action-id",
        "QA-0001",
    ) == 0

    updated = plan_store.load(workspace_id)
    action = updated["actions"][0]
    target_cell = next(
        cell
        for cell in updated["coverage_cells"]
        if cell["cell_id"] in action["coverage_cell_ids"]
    )
    assert action["status"] == "completed"
    assert len(action["executions"]) == 1
    assert target_cell["status"] == "attempted"
    assert updated["budget"]["used_requests"] == 1

    run_id = action["executions"][0]["run_id"]
    metadata = read_json(runs_dir / run_id / "metadata.json")
    assert metadata["plan_id"] == plan["plan_id"]
    assert metadata["action_id"] == "QA-0001"
    assert metadata["inherited_constraints"] == plan["scope"]["hard_constraints"]
    workspace = store.load(workspace_id)
    assert workspace["runs"][0]["plan_id"] == plan["plan_id"]
    assert workspace["runs"][0]["action_id"] == "QA-0001"
    output = capsys.readouterr().out
    assert f"Plan ID: {plan['plan_id']}" in output
    assert "Action ID: QA-0001" in output


def test_plan_validator_rejects_action_that_drops_a_hard_constraint(tmp_path):
    store, workspace_id = _create_constrained_workspace(tmp_path / "workspaces")
    plan_store = ResearchPlanStore(store)
    plan_store.create_deterministic(workspace_id)
    plan_path = store.workspace_dir(workspace_id) / "research-plan.json"
    plan = read_json(plan_path)
    del plan["actions"][0]["hard_constraints"]["region"]
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    with pytest.raises(ResearchPlanError, match="does not preserve"):
        plan_store.load(workspace_id)


def test_workspace_export_includes_plan_state_when_available(tmp_path):
    store, workspace_id = _create_constrained_workspace(tmp_path / "workspaces")
    plan = ResearchPlanStore(store).create_deterministic(workspace_id)
    output_path = tmp_path / "exports" / "workspace.json"

    store.export(workspace_id, output_path)

    exported = read_json(output_path)
    assert exported["research_plan"]["plan_id"] == plan["plan_id"]
    assert exported["followup_queries"]["plan_id"] == plan["plan_id"]


def test_planned_execution_rejects_runtime_constraint_override_before_search(
    tmp_path, capsys
):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    store, workspace_id = _create_constrained_workspace(workspaces_dir)
    ResearchPlanStore(store).create_deterministic(workspace_id)

    code = _workspace_cli(
        workspaces_dir,
        runs_dir,
        "continue",
        workspace_id,
        "--action-id",
        "QA-0001",
        "--constraint",
        "region=North Atlantic",
    )

    assert code == 5
    assert "edit or replace the plan first" in capsys.readouterr().err
    assert not runs_dir.exists()
