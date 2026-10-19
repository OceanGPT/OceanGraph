import json

import pytest

from oceangraph import cli
from oceangraph.artifacts import read_json
from oceangraph.evidence import NEWS_SOURCE, PAPER_SOURCE
from oceangraph.workspace import WorkspaceError, WorkspaceStore, stable_evidence_id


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


def test_stable_evidence_id_ignores_rank_but_preserves_source_identity():
    base = {
        "rank": 1,
        "source": PAPER_SOURCE,
        "title": "A paper section",
        "summary": "Evidence text",
        "provenance": {"provider": "hosted", "raw_id": "paper-1#results"},
    }
    reranked = {**base, "rank": 7}
    news = {**base, "source": NEWS_SOURCE}

    assert stable_evidence_id(base) == stable_evidence_id(reranked)
    assert stable_evidence_id(base).startswith("E-")
    assert stable_evidence_id(base) != stable_evidence_id(news)


def test_workspace_create_writes_contract_and_append_only_creation_event(tmp_path):
    store = WorkspaceStore(tmp_path)

    workspace_dir = store.create(
        goal="Study marine heatwave impacts",
        constraints={"region": "global", "after_year": 2015},
        open_questions=["Which mechanisms are supported?"],
    )

    workspace = store.load(workspace_dir.name)
    events = store.read_events(workspace_dir.name)
    assert workspace["schema_version"] == "1.0"
    assert workspace["branches"]["main"]["constraints"] == {
        "after_year": 2015,
        "region": "global",
    }
    assert workspace["summary"]["run_count"] == 0
    assert [event["type"] for event in events] == ["workspace_created"]
    assert (workspace_dir / "queries.jsonl").read_text(encoding="utf-8") == ""
    questions = read_json(workspace_dir / "open-questions.json")
    assert questions["items"][0]["status"] == "open"


def test_workspace_three_round_journey_persists_lineage_and_evidence_decisions(
    tmp_path, capsys
):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "create",
        "--goal",
        "How do marine heatwaves affect coral bleaching?",
        "--constraint",
        "after_year=2015",
        "--open-question",
        "What contrary evidence exists?",
    ) == 0
    workspace_id = next(workspaces_dir.iterdir()).name

    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "continue",
        workspace_id,
        "--query",
        "marine heatwaves coral bleaching",
        "--top-k",
        "1",
    ) == 0
    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "continue",
        workspace_id,
        "--query",
        "marine heatwaves coral bleaching tropical Pacific",
        "--constraint",
        "region=tropical Pacific",
        "--top-k",
        "1",
    ) == 0

    restarted_store = WorkspaceStore(workspaces_dir)
    ledger = restarted_store.read_evidence_ledger(workspace_id)
    paper_id = next(
        evidence_id
        for evidence_id, item in ledger["items"].items()
        if item["source"] == PAPER_SOURCE
    )
    news_id = next(
        evidence_id
        for evidence_id, item in ledger["items"].items()
        if item["source"] == NEWS_SOURCE
    )
    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "evidence",
        "pin",
        workspace_id,
        paper_id,
        "--note",
        "Keep for mechanism review",
    ) == 0
    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "evidence",
        "reject",
        workspace_id,
        news_id,
        "--note",
        "Demonstration news is not scientific evidence",
    ) == 0
    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "evidence",
        "annotate",
        workspace_id,
        paper_id,
        "--note",
        "Check species scope before citing",
    ) == 0

    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "continue",
        workspace_id,
        "--query",
        "marine heatwaves no bleaching effect contrary evidence",
        "--new-branch",
        "counter-evidence",
        "--constraint",
        "evidence_role=conflict",
        "--top-k",
        "1",
    ) == 0

    workspace = WorkspaceStore(workspaces_dir).load(workspace_id)
    ledger = WorkspaceStore(workspaces_dir).read_evidence_ledger(workspace_id)
    queries = WorkspaceStore(workspaces_dir).read_queries(workspace_id)
    events = WorkspaceStore(workspaces_dir).read_events(workspace_id)
    assert workspace["summary"] == {
        "run_count": 3,
        "evidence_count": 2,
        "pinned_count": 1,
        "rejected_count": 1,
        "annotation_count": 3,
    }
    first, second, third = workspace["runs"]
    assert first["parent_run_id"] is None
    assert second["parent_run_id"] == first["run_id"]
    assert third["parent_run_id"] == second["run_id"]
    assert first["branch_id"] == second["branch_id"] == "main"
    assert third["branch_id"] == "branch-counter-evidence"
    assert workspace["branches"]["main"]["head_run_id"] == second["run_id"]
    assert (
        workspace["branches"]["branch-counter-evidence"]["head_run_id"]
        == third["run_id"]
    )
    assert workspace["branches"]["branch-counter-evidence"]["constraints"] == {
        "after_year": 2015,
        "region": "tropical Pacific",
        "evidence_role": "conflict",
    }
    assert ledger["items"][paper_id]["state"] == "pinned"
    assert ledger["items"][news_id]["state"] == "rejected"
    assert len(ledger["items"][paper_id]["occurrences"]) == 3
    assert len(queries) == 3
    assert queries[-1]["constraints"]["region"] == "tropical Pacific"
    assert queries[-1]["constraints"]["evidence_role"] == "conflict"
    assert [event["type"] for event in events].count("run_recorded") == 3
    assert "branch_created" in [event["type"] for event in events]

    third_metadata = read_json(runs_dir / third["run_id"] / "metadata.json")
    assert third_metadata["workspace_id"] == workspace_id
    assert third_metadata["parent_run_id"] == second["run_id"]
    assert third_metadata["branch_id"] == "branch-counter-evidence"
    assert third_metadata["inherited_constraints"]["region"] == "tropical Pacific"
    original_evidence = read_json(runs_dir / first["run_id"] / "evidence.json")
    assert all("state" not in item for item in original_evidence["items"])

    assert _workspace_cli(
        workspaces_dir, runs_dir, "show", workspace_id
    ) == 0
    output = capsys.readouterr().out
    assert paper_id in output
    assert "pinned: 1" in output
    assert "rejected: 1" in output


def test_workspace_rejects_missing_parent_before_search(tmp_path, capsys):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    assert _workspace_cli(
        workspaces_dir, runs_dir, "create", "--goal", "A test goal"
    ) == 0
    workspace_id = next(workspaces_dir.iterdir()).name

    code = _workspace_cli(
        workspaces_dir,
        runs_dir,
        "continue",
        workspace_id,
        "--query",
        "coral",
        "--parent-run-id",
        "missing-run",
    )

    assert code == 5
    assert "Parent run is not recorded" in capsys.readouterr().err
    assert not runs_dir.exists()


def test_workspace_pause_blocks_continue_until_resume(tmp_path, capsys):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    assert _workspace_cli(
        workspaces_dir, runs_dir, "create", "--goal", "A test goal"
    ) == 0
    workspace_id = next(workspaces_dir.iterdir()).name
    assert _workspace_cli(
        workspaces_dir, runs_dir, "pause", workspace_id
    ) == 0

    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "continue",
        workspace_id,
        "--query",
        "coral",
    ) == 5
    assert "resume it before continuing" in capsys.readouterr().err
    assert not runs_dir.exists()

    assert _workspace_cli(
        workspaces_dir, runs_dir, "resume", workspace_id
    ) == 0
    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "continue",
        workspace_id,
        "--query",
        "coral",
        "--top-k",
        "1",
    ) == 0
    events = WorkspaceStore(workspaces_dir).read_events(workspace_id)
    status_events = [
        event for event in events if event["type"] == "workspace_status_changed"
    ]
    assert [event["data"]["status"] for event in status_events] == [
        "paused",
        "active",
    ]


def test_workspace_detects_corrupt_branch_head(tmp_path):
    store = WorkspaceStore(tmp_path)
    workspace_dir = store.create(goal="A test goal")
    workspace = read_json(workspace_dir / "workspace.json")
    workspace["branches"]["main"]["head_run_id"] = "missing-run"
    (workspace_dir / "workspace.json").write_text(
        json.dumps(workspace), encoding="utf-8"
    )

    with pytest.raises(WorkspaceError, match="missing head run"):
        WorkspaceStore(tmp_path).load(workspace_dir.name)


def test_workspace_export_is_self_contained_and_refuses_overwrite(
    tmp_path, capsys
):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    output_path = tmp_path / "exports" / "workspace.json"
    assert _workspace_cli(
        workspaces_dir, runs_dir, "create", "--goal", "A test goal"
    ) == 0
    workspace_id = next(workspaces_dir.iterdir()).name

    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "export",
        workspace_id,
        "--output",
        str(output_path),
    ) == 0
    bundle = read_json(output_path)
    assert bundle["schema_version"] == "1.0"
    assert bundle["workspace"]["workspace_id"] == workspace_id
    assert bundle["events"][0]["type"] == "workspace_created"
    assert bundle["evidence_ledger"]["items"] == {}

    assert _workspace_cli(
        workspaces_dir,
        runs_dir,
        "export",
        workspace_id,
        "--output",
        str(output_path),
    ) == 5
    assert "Refusing to overwrite" in capsys.readouterr().err
