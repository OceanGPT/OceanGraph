import json

import pytest

from oceangraph import cli
from oceangraph.planning import ResearchPlanStore
from oceangraph.retrieval import RetrievalController, stable_document_id
from oceangraph.workspace import WorkspaceStore


def _paper_item(paper_id, section, *, year, summary, region=""):
    title = f"Paper {paper_id}"
    text = f"{summary} {region}".strip()
    return {
        "rank": 1,
        "source": "paper_wiki",
        "type": "paper_section",
        "title": title,
        "summary": text,
        "score": 0.9,
        "url": f"https://example.test/{paper_id}",
        "keywords": ["marine heatwave", "coral bleaching"],
        "graph_path": [],
        "paper": {
            "paper_id": paper_id,
            "section_id": f"{paper_id}#{section}",
            "publication": {"year": year, "provenance": {"field": "year"}},
        },
        "provenance": {
            "provider": "fixture",
            "raw_id": f"{paper_id}#{section}",
        },
        "raw": {
            "paper": {"id": paper_id, "year": year, "title": title},
            "section": {"id": f"{paper_id}#{section}", "summary": text},
        },
    }


def _setup(tmp_path, *, max_requests=6, constraints=None):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    workspace_store = WorkspaceStore(workspaces_dir)
    workspace_dir = workspace_store.create(
        goal="How do marine heatwaves affect coral bleaching?",
        constraints={
            "after_year": 2015,
            "region": "tropical Pacific",
            "object": "coral",
            **(constraints or {}),
        },
    )
    plan_store = ResearchPlanStore(workspace_store)
    plan_store.create_deterministic(
        workspace_dir.name,
        max_requests=max_requests,
        default_top_k=3,
    )
    controller = RetrievalController(workspace_store, plan_store, runs_dir)
    return workspace_store, plan_store, controller, workspace_dir.name, runs_dir


def _record_run(
    workspace_store,
    plan_store,
    runs_dir,
    workspace_id,
    action_id,
    run_id,
    items,
    *,
    status="success",
):
    plan = plan_store.load(workspace_id)
    workspace = workspace_store.load(workspace_id)
    branch_id = plan["branch_id"]
    parent_run_id = workspace["branches"][branch_id]["head_run_id"]
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True)
    metadata = {
        "run_id": run_id,
        "workspace_id": workspace_id,
        "parent_run_id": parent_run_id,
        "branch_id": branch_id,
        "query": next(
            action["query"]
            for action in plan["actions"]
            if action["action_id"] == action_id
        ),
        "command": "workspace continue papers",
        "status": status,
        "created_at": f"2026-10-09T00:00:{run_id[-2:]}Z",
        "plan_id": plan["plan_id"],
        "action_id": action_id,
        "inherited_constraints": plan["scope"]["hard_constraints"],
        "constraint_updates": plan["scope"]["hard_constraints"],
    }
    evidence = {"schema_version": "2.0", "items": items}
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
        status=status,
        query=metadata["query"],
        endpoint="papers",
        evidence_count=len(items),
    )


def _offline_cli(workspaces_dir, runs_dir, *args):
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


def test_document_identity_groups_sections_but_separates_papers():
    first = _paper_item(
        "P1", "results", year=2019, summary="Direct bleaching evidence."
    )
    second_section = _paper_item(
        "P1", "discussion", year=2019, summary="Discussion of the same paper."
    )
    another_paper = _paper_item(
        "P2", "results", year=2020, summary="A different study."
    )

    assert stable_document_id(first) == stable_document_id(second_section)
    assert stable_document_id(first) != stable_document_id(another_paper)


def test_document_identity_groups_news_by_article_before_event():
    base = {
        "source": "news_wiki",
        "title": "Marine event report",
        "summary": "A report about one event.",
        "news": {"article_id": "A1", "event_id": "EV1"},
        "provenance": {"provider": "fixture", "raw_id": "A1"},
    }
    same_article = {**base, "rank": 4}
    another_article = {
        **base,
        "news": {"article_id": "A2", "event_id": "EV1"},
        "provenance": {"provider": "fixture", "raw_id": "A2"},
    }

    assert stable_document_id(base) == stable_document_id(same_article)
    assert stable_document_id(base) != stable_document_id(another_article)


def test_three_round_retrieval_stops_when_third_round_adds_no_document(tmp_path):
    workspace_store, plan_store, controller, workspace_id, runs_dir = _setup(
        tmp_path
    )
    controller.start(workspace_id)

    first_items = [
        _paper_item(
            "P1", "results", year=2019, summary="Direct bleaching evidence."
        ),
        _paper_item(
            "P1", "discussion", year=2019, summary="Same study, another section."
        ),
    ]
    _record_run(
        workspace_store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0001",
        "RUN-01",
        first_items,
    )
    first = controller.observe_run(workspace_id, "QA-0001", "RUN-01")
    assert first["pass_type"] == "precision"
    assert first["returned_evidence_count"] == 2
    assert first["returned_document_count"] == 1
    assert first["new_document_count"] == 1
    assert first["newly_covered_cell_count"] == 1
    assert first["coverage_gain"] == 2
    assert first["decision"] == {"continue": True, "reason": "next_action"}

    second_items = [
        _paper_item(
            "P2",
            "mechanism",
            year=2021,
            summary="A physiological mechanism and thermal stress pathway explain bleaching.",
        )
    ]
    _record_run(
        workspace_store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0002",
        "RUN-02",
        second_items,
    )
    second = controller.observe_run(workspace_id, "QA-0002", "RUN-02")
    assert second["pass_type"] == "coverage"
    assert second["new_document_count"] == 1
    assert second["cell_results"]["CELL-0002"]["covered"] is True

    duplicate_items = [
        _paper_item(
            "P2",
            "mechanism",
            year=2021,
            summary="A physiological mechanism and thermal stress pathway explain bleaching.",
        )
    ]
    _record_run(
        workspace_store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0003",
        "RUN-03",
        duplicate_items,
    )
    third = controller.observe_run(workspace_id, "QA-0003", "RUN-03")

    assert third["new_evidence_count"] == 0
    assert third["new_document_count"] == 0
    assert third["cell_results"]["CELL-0003"] == {
        "covered": False,
        "reason": "missing_region_signal",
    }
    assert third["decision"]["continue"] is True
    # Time and conflict each get a first attempt despite duplicated papers.
    for index in (4, 5):
        action = controller.next_action(workspace_id)
        assert action["action_id"] == f"QA-{index:04d}"
        _record_run(workspace_store, plan_store, runs_dir, workspace_id,
                    action["action_id"], f"RUN-{index:02d}", duplicate_items)
        last = controller.observe_run(workspace_id, action["action_id"], f"RUN-{index:02d}")
    assert last["decision"] == {"continue": False, "reason": "no_coverage_gain"}
    checkpoint = controller.load_checkpoint(workspace_id)
    coverage = controller.coverage(workspace_id)
    assert checkpoint["stop_reason"] == "no_coverage_gain"
    assert checkpoint["round_count"] == 5
    assert coverage["summary"]["document_count"] == 2
    assert coverage["summary"]["evidence_count"] == 3
    assert coverage["summary"]["covered_cells"] == 3
    assert coverage["summary"]["attempted_cells"] == 2
    assert coverage["unexecuted_action_ids"] == []
    assert len(controller.read_trace(workspace_id)) == 5


def test_resume_retries_failed_action_and_keeps_completed_rounds(tmp_path):
    workspace_store, plan_store, controller, workspace_id, runs_dir = _setup(
        tmp_path, max_requests=4
    )
    controller.start(workspace_id)
    _record_run(
        workspace_store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0001",
        "RUN-01",
        [],
        status="error",
    )
    failed = controller.observe_run(workspace_id, "QA-0001", "RUN-01")
    assert failed["decision"]["reason"] == "action_failed"

    controller.start(workspace_id, resume=True)
    assert controller.next_action(workspace_id)["action_id"] == "QA-0001"
    _record_run(
        workspace_store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0001",
        "RUN-02",
        [
            _paper_item(
                "P1", "results", year=2020, summary="Direct bleaching evidence."
            )
        ],
    )
    recovered = controller.observe_run(workspace_id, "QA-0001", "RUN-02")

    assert recovered["decision"]["continue"] is True
    assert controller.next_action(workspace_id)["action_id"] == "QA-0002"
    plan = plan_store.load(workspace_id)
    first_action = plan["actions"][0]
    assert first_action["status"] == "completed"
    assert [item["run_id"] for item in first_action["executions"]] == [
        "RUN-01",
        "RUN-02",
    ]
    assert controller.load_checkpoint(workspace_id)["round_count"] == 2


def test_resume_recovers_execution_saved_before_trace_checkpoint(tmp_path):
    workspace_store, plan_store, controller, workspace_id, runs_dir = _setup(
        tmp_path
    )
    controller.start(workspace_id)
    _record_run(
        workspace_store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0001",
        "RUN-01",
        [
            _paper_item(
                "P1", "results", year=2020, summary="Direct bleaching evidence."
            )
        ],
    )

    restarted = RetrievalController(
        workspace_store, plan_store, tmp_path / "different-runs-dir"
    )
    restarted.start(workspace_id, resume=True)

    trace = restarted.read_trace(workspace_id)
    assert len(trace) == 1
    assert trace[0]["origin"] == "checkpoint_recovery"
    assert trace[0]["run_id"] == "RUN-01"
    assert restarted.next_action(workspace_id)["action_id"] == "QA-0002"


def test_offline_cli_runs_checkpointed_workflow_without_network(tmp_path, capsys):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    assert _offline_cli(
        workspaces_dir,
        runs_dir,
        "create",
        "--goal",
        "How do marine heatwaves affect coral bleaching?",
        "--constraint",
        "after_year=2015",
        "--constraint",
        "region=tropical Pacific",
    ) == 0
    workspace_id = next(workspaces_dir.iterdir()).name
    assert _offline_cli(
        workspaces_dir,
        runs_dir,
        "plan",
        "create",
        workspace_id,
        "--top-k",
        "1",
    ) == 0

    assert _offline_cli(
        workspaces_dir,
        runs_dir,
        "retrieve",
        "run",
        workspace_id,
    ) == 0

    coverage = json.loads(
        (workspaces_dir / workspace_id / "coverage.json").read_text(encoding="utf-8")
    )
    assert coverage["stop_reason"] == "no_coverage_gain"
    assert coverage["summary"]["round_count"] == 5
    assert (workspaces_dir / workspace_id / "retrieval-trace.jsonl").exists()
    output = capsys.readouterr().out
    assert "Stop reason: no_coverage_gain" in output
    export_path = tmp_path / "workspace-export.json"
    WorkspaceStore(workspaces_dir).export(workspace_id, export_path)
    exported = json.loads(export_path.read_text(encoding="utf-8"))
    assert exported["retrieval_checkpoint"]["stop_reason"] == "no_coverage_gain"
    assert len(exported["retrieval_trace"]) == 5
    assert exported["coverage"]["summary"]["round_count"] == 5


def test_retrieval_distinguishes_coverage_complete_and_budget_exhausted(tmp_path):
    workspace_store, plan_store, controller, workspace_id, runs_dir = _setup(
        tmp_path / "complete", max_requests=2
    )
    controller.start(workspace_id)
    _record_run(
        workspace_store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0001",
        "RUN-01",
        [_paper_item("P1", "results", year=2020, summary="Direct evidence.")],
    )
    controller.observe_run(workspace_id, "QA-0001", "RUN-01")
    _record_run(
        workspace_store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0002",
        "RUN-02",
        [
            _paper_item(
                "P2",
                "mechanism",
                year=2021,
                summary="A physiological mechanism and causal pathway.",
            )
        ],
    )
    complete = controller.observe_run(workspace_id, "QA-0002", "RUN-02")
    assert complete["decision"]["reason"] == "coverage_complete"

    workspace_store, plan_store, controller, workspace_id, runs_dir = _setup(
        tmp_path / "budget", max_requests=2
    )
    controller.start(workspace_id)
    _record_run(
        workspace_store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0001",
        "RUN-01",
        [_paper_item("P1", "results", year=2020, summary="Direct evidence.")],
    )
    controller.observe_run(workspace_id, "QA-0001", "RUN-01")
    _record_run(
        workspace_store,
        plan_store,
        runs_dir,
        workspace_id,
        "QA-0002",
        "RUN-02",
        [_paper_item("P2", "results", year=2021, summary="Descriptive evidence.")],
    )
    exhausted = controller.observe_run(workspace_id, "QA-0002", "RUN-02")
    assert exhausted["decision"]["reason"] == "budget_exhausted"


def test_stop_request_is_checkpointed_before_next_action(tmp_path):
    _, _, controller, workspace_id, _ = _setup(tmp_path)
    controller.start(workspace_id)

    requested = controller.request_stop(workspace_id)
    assert requested["stop_requested"] is True
    assert controller.next_action(workspace_id) is None
    stopped = controller.load_checkpoint(workspace_id)
    assert stopped["status"] == "stopped"
    assert stopped["stop_reason"] == "user_stopped"


def test_reused_sections_fill_new_dimensions_without_inflating_counts(tmp_path):
    store, plans, controller, workspace_id, runs = _setup(tmp_path, max_requests=5)
    controller.start(workspace_id, min_new_documents=2)
    item = _paper_item(
        "P1", "results", year=2021, region="tropical Pacific",
        summary="A physiological mechanism explains bleaching. No effect outside the studied population.",
    )
    for index in range(1, 6):
        action = controller.next_action(workspace_id)
        assert action is not None
        run_id = f"RUN-{index:02d}"
        _record_run(store, plans, runs, workspace_id, action["action_id"], run_id, [item])
        trace = controller.observe_run(workspace_id, action["action_id"], run_id)
        assert trace["newly_covered_cell_count"] == 1
        assert trace["new_document_count"] == (1 if index == 1 else 0)
        assert trace["new_evidence_count"] == (1 if index == 1 else 0)
        assert controller.load_checkpoint(workspace_id)["consecutive_no_gain_rounds"] == 0
    assert trace["decision"]["reason"] == "coverage_complete"
    coverage = controller.coverage(workspace_id)
    assert coverage["summary"]["covered_cells"] == 5
    assert coverage["summary"]["document_count"] == 1
    assert coverage["summary"]["evidence_count"] == 1


def test_repeated_papers_do_not_starve_news_or_conflict_within_budget(tmp_path):
    store, plans, controller, workspace_id, runs = _setup(
        tmp_path, constraints={"evidence_types": ["papers", "news"]})
    controller.start(workspace_id)
    paper = _paper_item("P1", "results", year=2021, summary="Descriptive measurements.")
    endpoints = []
    for index in range(1, 7):
        action = controller.next_action(workspace_id)
        assert action is not None
        endpoints.append(action["endpoint"])
        item = paper
        if action["endpoint"] == "events":
            item = {"source": "news_wiki", "title": "An event report", "summary": "An event was reported.",
                    "news": {"article_id": "N-ARTICLE"}, "provenance": {"provider": "fixture", "raw_id": "N-ARTICLE"}}
        run_id = f"RUN-{index:02d}"
        _record_run(store, plans, runs, workspace_id, action["action_id"], run_id, [item])
        trace = controller.observe_run(workspace_id, action["action_id"], run_id)
    assert endpoints == ["papers", "papers", "papers", "papers", "events", "papers"]
    assert trace["decision"]["reason"] == "budget_exhausted"
    assert controller.next_action(workspace_id) is None
    assert plans.load(workspace_id)["budget"]["used_requests"] == 6
    assert controller.coverage(workspace_id)["summary"]["document_count"] == 2


@pytest.mark.parametrize("status,reason", [("error", "action_failed"), ("partial", "action_partial")])
def test_required_first_attempts_never_bypass_source_failure(tmp_path, status, reason):
    store, plans, controller, workspace_id, runs = _setup(tmp_path)
    controller.start(workspace_id)
    _record_run(store, plans, runs, workspace_id, "QA-0001", "RUN-01", [], status=status)
    trace = controller.observe_run(workspace_id, "QA-0001", "RUN-01")
    assert trace["decision"] == {"continue": False, "reason": reason}
    assert controller.next_action(workspace_id) is None
    assert plans.load(workspace_id)["budget"]["used_requests"] == 1


@pytest.mark.parametrize("remaining", ["disabled", "optional", "verification", "blocked"])
def test_no_gain_guard_only_protects_reachable_required_base_actions(tmp_path, remaining):
    store, plans, controller, workspace_id, runs = _setup(tmp_path, max_requests=3)
    plan_path = store.workspace_dir(workspace_id) / "research-plan.json"
    plan = plans.load(workspace_id)
    last = plan["actions"][-1]
    if remaining == "disabled":
        last.update(enabled=False, status="disabled")
    elif remaining == "optional":
        plan["coverage_cells"][-1]["required"] = False
    elif remaining == "verification":
        last["workflow_stage"] = "verification"
    else:
        # A valid but disabled dependency cannot ever unlock this base action.
        plan["actions"].append({**last, "action_id": "QA-DEPENDENCY", "depends_on": [],
                                "enabled": False, "status": "disabled"})
        last["depends_on"] = ["QA-DEPENDENCY"]
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    controller.start(workspace_id)
    item = _paper_item("P1", "results", year=2021, summary="Descriptive measurements.")
    for index in (1, 2):
        run_id = f"RUN-{index:02d}"
        _record_run(store, plans, runs, workspace_id, f"QA-{index:04d}", run_id, [item])
        trace = controller.observe_run(workspace_id, f"QA-{index:04d}", run_id)
    assert trace["decision"] == {"continue": False, "reason": "no_coverage_gain"}
