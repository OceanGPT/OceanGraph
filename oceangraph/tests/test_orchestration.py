import json
from pathlib import Path

import pytest

from oceangraph.cli import main
from oceangraph.config import load_config
from oceangraph.orchestration import (
    ORCHESTRATION_PLAN_FILE,
    ORCHESTRATION_STATE_FILE,
    OrchestrationError,
    build_planner_input,
    create_orchestration_plan,
    create_orchestration_state,
    detect_task_intents,
    load_planner_output_schema,
    load_planner_prompt,
    read_orchestration_files,
    render_planner_prompt,
    validate_orchestration_plan,
    validate_orchestration_state,
    validate_planner_output,
    write_orchestration_files,
)
from oceangraph.skill_router import load_skill_manifests, route_request


SCHEMA_DIR = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"
FIXTURE_DIR = Path(__file__).parent / "fixtures"


def _offline_config(tmp_path):
    return load_config(
        offline=True,
        runs_dir=str(tmp_path / "runs"),
        workspaces_dir=str(tmp_path / "workspaces"),
    )


def test_prompt_and_model_output_schema_are_packaged_and_minimal():
    prompt = load_planner_prompt()
    schema = load_planner_output_schema()
    assert prompt.count("{{INPUT_JSON}}") == 1
    assert set(schema["required"]) == {
        "decision",
        "normalized_goal",
        "tasks",
        "clarification_question",
    }
    assert '"command"' not in json.dumps(schema)


@pytest.mark.parametrize(
    "case",
    json.loads(
        (FIXTURE_DIR / "orchestration_routing_v1.json").read_text(encoding="utf-8")
    )["cases"],
    ids=lambda case: case["case_id"],
)
def test_fixed_orchestration_routing_cases(tmp_path, case):
    plan = create_orchestration_plan(
        case["request"],
        _offline_config(tmp_path),
        orchestration_id=f"ORC-{case['case_id']}",
        created_at="2026-10-12T00:00:00Z",
    )
    assert plan["decision"] == case["decision"]
    assert [task["skill_id"] for task in plan["tasks"]] == case["skills"]
    assert [task["status"] for task in plan["tasks"]] == case["statuses"]


def test_planner_input_contains_only_bounded_context(tmp_path):
    manifests = load_skill_manifests()
    route = route_request("写一份珊瑚白化文献综述", manifests=manifests)
    value = build_planner_input(
        "写一份珊瑚白化文献综述",
        workspace_id=None,
        route=route,
        candidate_skill_ids=["ocean-literature-review"],
        max_requests=6,
        manifests=manifests,
    )
    rendered = render_planner_prompt(value)
    assert set(value) == {
        "request",
        "workspace_scope",
        "router",
        "candidate_skills",
        "total_request_budget",
    }
    assert "api_key" not in rendered.casefold()
    assert "gold" not in rendered.casefold()
    assert "ocean-literature-review" in rendered


def test_single_quick_evidence_uses_flash_and_one_retrieval_owner(tmp_path):
    plan = create_orchestration_plan(
        "快速找几篇海洋热浪影响珊瑚的论文",
        _offline_config(tmp_path),
        orchestration_id="ORC-fixture",
        created_at="2026-10-12T00:00:00Z",
    )
    assert plan["decision"] == "execute"
    assert plan["workflow_mode"] == "flash"
    assert [task["skill_id"] for task in plan["tasks"]] == [
        "ocean-quick-evidence"
    ]
    assert plan["tasks"][0]["retrieval_owner"] is True
    validate_orchestration_plan(plan)


def test_compound_event_and_trend_have_ordered_tasks_and_shared_budget(tmp_path):
    request = "调查 2024 年全球珊瑚白化，并判断是否存在加剧趋势"
    manifests = load_skill_manifests()
    assert detect_task_intents(request, manifests) == [
        "ocean-event-investigator",
        "ocean-trend-report",
    ]
    plan = create_orchestration_plan(
        request,
        _offline_config(tmp_path),
        orchestration_id="ORC-fixture",
        created_at="2026-10-12T00:00:00Z",
    )
    assert plan["workflow_mode"] == "full"
    assert [task["skill_id"] for task in plan["tasks"]] == [
        "ocean-event-investigator",
        "ocean-trend-report",
    ]
    assert [task["retrieval_owner"] for task in plan["tasks"]] == [True, False]
    assert plan["tasks"][1]["depends_on"] == ["TASK-0001"]
    assert plan["tasks"][1]["request_budget"] == 0
    assert plan["reason_codes"][-1] == "deterministic_compound_task"


def test_deeper_task_subsumes_quick_evidence(tmp_path):
    plan = create_orchestration_plan(
        "先快速找几篇论文，再写一份珊瑚白化文献综述",
        _offline_config(tmp_path),
        orchestration_id="ORC-fixture",
        created_at="2026-10-12T00:00:00Z",
    )
    assert [task["skill_id"] for task in plan["tasks"]] == [
        "ocean-literature-review"
    ]
    assert "quick_evidence_subsumed_by_deeper_task" in plan["reason_codes"]


def test_claim_verifier_and_literature_review_are_both_executable(tmp_path):
    plan = create_orchestration_plan(
        "核验这个海洋主张，并写一份相关文献综述",
        _offline_config(tmp_path),
        orchestration_id="ORC-fixture",
        created_at="2026-10-12T00:00:00Z",
    )
    by_skill = {task["skill_id"]: task for task in plan["tasks"]}
    assert plan["decision"] == "execute"
    assert by_skill["ocean-claim-verifier"]["status"] == "planned"
    assert by_skill["ocean-literature-review"]["status"] == "planned"
    assert by_skill["ocean-literature-review"]["retrieval_owner"] is True


@pytest.mark.parametrize(
    ("request_text", "decision"),
    [
        ("我想研究珊瑚礁", "clarify"),
        ("把这句话翻译成英文", "block"),
    ],
)
def test_ambiguous_and_out_of_scope_requests_do_not_execute(tmp_path, request_text, decision):
    plan = create_orchestration_plan(
        request_text,
        _offline_config(tmp_path),
        orchestration_id="ORC-fixture",
        created_at="2026-10-12T00:00:00Z",
    )
    assert plan["decision"] == decision
    assert plan["workspace_strategy"]["mode"] == "none"


def test_injected_model_output_is_bounded_to_candidates(tmp_path):
    request = "调查 2024 年全球珊瑚白化，并判断是否存在加剧趋势"
    output = {
        "decision": "execute",
        "normalized_goal": request,
        "tasks": [
            {"skill_id": "ocean-event-investigator", "objective": "调查事件"},
            {"skill_id": "ocean-trend-report", "objective": "分层判断趋势"},
        ],
        "clarification_question": None,
    }
    validate_planner_output(
        output,
        allowed_skill_ids=["ocean-event-investigator", "ocean-trend-report"],
    )
    plan = create_orchestration_plan(
        request,
        _offline_config(tmp_path),
        planner_output=output,
        orchestration_id="ORC-fixture",
        created_at="2026-10-12T00:00:00Z",
    )
    assert plan["planner"] == {
        "kind": "model",
        "version": "model-output-v1",
        "model_used": True,
    }
    bad = dict(output)
    bad["tasks"] = [{"skill_id": "ocean-made-up", "objective": "bad"}]
    with pytest.raises(OrchestrationError, match="non-candidate"):
        create_orchestration_plan(
            request,
            _offline_config(tmp_path),
            planner_output=bad,
        )


def test_plan_and_state_validate_against_json_schemas(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    plan = create_orchestration_plan(
        "写一份珊瑚白化文献综述",
        _offline_config(tmp_path),
        orchestration_id="ORC-fixture",
        created_at="2026-10-12T00:00:00Z",
    )
    state = create_orchestration_state(
        plan, "WS-fixture", timestamp="2026-10-12T00:00:00Z"
    )
    validate_orchestration_state(state)
    workspace_dir = tmp_path / "workspace"
    write_orchestration_files(workspace_dir, plan, state)
    loaded_plan, loaded_state = read_orchestration_files(workspace_dir)
    assert loaded_plan == plan
    assert loaded_state == state
    with pytest.raises(OrchestrationError, match="already exist"):
        write_orchestration_files(workspace_dir, plan, state)
    for filename, instance in (
        ("orchestration-plan-1.0.schema.json", plan),
        ("orchestration-state-1.0.schema.json", state),
    ):
        schema = json.loads((SCHEMA_DIR / filename).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(instance)


def test_cli_plan_only_writes_no_workspace_or_run(tmp_path, capsys):
    runs = tmp_path / "runs"
    workspaces = tmp_path / "workspaces"
    output = tmp_path / "plan.json"
    code = main(
        [
            "--offline",
            "--runs-dir",
            str(runs),
            "--workspaces-dir",
            str(workspaces),
            "ask",
            "调查 2024 年全球珊瑚白化，并判断是否存在加剧趋势",
            "--plan-only",
            "--output",
            str(output),
            "--json",
        ]
    )
    printed = json.loads(capsys.readouterr().out)
    assert code == 0
    assert printed["decision"] == "execute"
    assert output.is_file()
    assert not runs.exists()
    assert not workspaces.exists()


def test_cli_offline_quick_execution_and_resume_are_idempotent(tmp_path, capsys):
    runs = tmp_path / "runs"
    workspaces = tmp_path / "workspaces"
    common = [
        "--offline",
        "--runs-dir",
        str(runs),
        "--workspaces-dir",
        str(workspaces),
    ]
    request = "快速找几篇海洋热浪影响珊瑚的论文"
    first = main(common + ["ask", request, "--json"])
    payload = json.loads(capsys.readouterr().out)
    workspace_id = payload["state"]["workspace_id"]
    workspace_dir = workspaces / workspace_id
    assert first in {0, 1}
    assert payload["result"]["workflow_id"] == "ocean-quick-evidence"
    assert payload["result"]["summary"]["selected_workflows"] == [
        "ocean-quick-evidence"
    ]
    assert payload["result"]["budget"]["model_calls_used"] == 0
    assert (workspace_dir / ORCHESTRATION_PLAN_FILE).is_file()
    assert (workspace_dir / ORCHESTRATION_STATE_FILE).is_file()
    result_path = workspace_dir / "task-result.json"
    assert json.loads(result_path.read_text(encoding="utf-8")) == payload["result"]
    jsonschema = pytest.importorskip("jsonschema")
    result_schema = json.loads(
        (SCHEMA_DIR / "simple-task-result-2.0.schema.json").read_text(encoding="utf-8")
    )
    jsonschema.Draft202012Validator(result_schema).validate(payload["result"])
    run_count = len(list(runs.glob("*")))

    second = main(
        common
        + [
            "ask",
            request,
            "--workspace-id",
            workspace_id,
            "--resume",
            "--json",
        ]
    )
    resumed = json.loads(capsys.readouterr().out)
    assert second == first
    assert resumed["state"]["workspace_id"] == workspace_id
    assert resumed["result"] == payload["result"]
    assert len(list(runs.glob("*"))) == run_count


def test_cli_offline_compound_execution_shares_one_retrieval_plan(tmp_path, capsys):
    runs = tmp_path / "runs"
    workspaces = tmp_path / "workspaces"
    code = main(
        [
            "--offline",
            "--runs-dir",
            str(runs),
            "--workspaces-dir",
            str(workspaces),
            "ask",
            "调查 2024 年全球珊瑚白化事件，并判断是否存在加剧趋势",
            "--max-requests",
            "4",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    state = payload["state"]
    plan = payload["plan"]
    workspace_dir = workspaces / state["workspace_id"]
    research_plan = json.loads(
        (workspace_dir / "research-plan.json").read_text(encoding="utf-8")
    )
    assert code == 1
    assert state["status"] == "partial"
    assert state["consumed_requests"] <= 4
    assert [task["retrieval_owner"] for task in plan["tasks"]] == [True, False]
    assert research_plan["workflow_profile"]["skill_id"] == "ocean-event-investigator"
    assert (workspace_dir / "event.json").is_file()
    assert (workspace_dir / "trend-layers.json").is_file()
