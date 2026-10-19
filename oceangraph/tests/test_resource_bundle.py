import json
from pathlib import Path
import shutil

import pytest

from oceangraph import cli
from oceangraph.resource_bundle import (
    ResourceBundleError,
    export_workspace_resource,
    inspect_resource_bundle,
    rebuild_research_brief,
    validate_resource_bundle,
)
from oceangraph.workspace import WorkspaceStore


def _item(raw_id, *, title="Heat stress study", source="paper_wiki", rank=1):
    return {
        "rank": rank,
        "source": source,
        "type": "paper_section" if source == "paper_wiki" else "news_article",
        "title": title,
        "summary": "Thermal stress affects coral bleaching through a physiological pathway.",
        "score": 0.9,
        "url": f"https://example.test/{raw_id}",
        "keywords": ["coral", "heat"],
        "graph_path": [],
        "raw": {"id": raw_id, "title": title},
        "provenance": {"provider": "fixture", "raw_id": raw_id},
        "paper": {
            "paper_id": raw_id.split("#")[0],
            "section_id": raw_id,
            "publication": {"year": 2020, "provenance": "fixture"},
        },
    }


def _record_run(
    store,
    runs_dir,
    workspace_id,
    run_id,
    items,
    *,
    branch_id="main",
    parent_run_id=None,
):
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True)
    metadata = {
        "run_id": run_id,
        "workspace_id": workspace_id,
        "branch_id": branch_id,
        "parent_run_id": parent_run_id,
        "query": f"query for {run_id}",
        "command": "search-evidence",
        "status": "success",
        "created_at": "2026-10-09T00:00:00Z",
        "inherited_constraints": {},
    }
    files = {
        "metadata.json": metadata,
        "evidence.json": {"schema_version": "2.0", "items": items},
        "request.json": {"query": metadata["query"]},
        "response.json": {"fixture": True},
    }
    for filename, value in files.items():
        (run_dir / filename).write_text(json.dumps(value), encoding="utf-8")
    (run_dir / "summary.md").write_text(f"# {run_id}\n", encoding="utf-8")
    store.record_run(workspace_id, run_dir)
    return run_dir


def _workspace_with_runs(tmp_path):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    store = WorkspaceStore(workspaces_dir)
    workspace_id = store.create(
        goal="How do marine heatwaves affect coral bleaching?",
        open_questions=["What contrary evidence exists?"],
    ).name
    first = _item("P1#results", rank=1)
    _record_run(store, runs_dir, workspace_id, "RUN-01", [first])
    duplicate = _item("P1#results", rank=7)
    second = _item("P2#mechanism", title="Mechanism study", rank=2)
    _record_run(
        store,
        runs_dir,
        workspace_id,
        "RUN-02",
        [duplicate, second],
        parent_run_id="RUN-01",
    )
    coverage = {
        "schema_version": "1.0",
        "updated_at": "2026-10-09T00:00:00Z",
        "retrieval_id": "RET-fixture",
        "workspace_id": workspace_id,
        "plan_id": "PLAN-fixture",
        "status": "stopped",
        "stop_reason": "no_coverage_gain",
        "summary": {
            "round_count": 2,
            "evidence_count": 2,
            "document_count": 2,
            "total_cells": 2,
            "covered_cells": 1,
            "attempted_cells": 1,
            "unfilled_cells": 0,
        },
        "cells": [
            {"cell_id": "CELL-1", "label": "core relation", "status": "covered"},
            {"cell_id": "CELL-2", "label": "contrary evidence", "status": "attempted"},
        ],
        "documents": [],
        "unexecuted_action_ids": [],
    }
    (store.workspace_dir(workspace_id) / "coverage.json").write_text(
        json.dumps(coverage), encoding="utf-8"
    )
    return store, workspace_id, workspaces_dir, runs_dir


def test_export_is_self_contained_deduplicated_and_rebuilds_brief(tmp_path):
    store, workspace_id, workspaces_dir, runs_dir = _workspace_with_runs(tmp_path)
    exported = export_workspace_resource(
        store, workspace_id, tmp_path / "resource-original"
    )
    copied = tmp_path / "resource-copied"
    shutil.copytree(exported, copied)
    shutil.rmtree(workspaces_dir)
    shutil.rmtree(runs_dir)

    manifest = validate_resource_bundle(copied)
    info = inspect_resource_bundle(copied)
    resource = json.loads(
        (copied / "research-resource.json").read_text(encoding="utf-8")
    )
    assert manifest["workspace"]["run_ids"] == ["RUN-01", "RUN-02"]
    assert manifest["resource_version"] == 2
    assert len(resource["evidence"]) == 2
    duplicated = next(
        item for item in resource["evidence"] if item["raw_id"] == "P1#results"
    )
    assert duplicated["provenance"]["source_run_ids"] == ["RUN-01", "RUN-02"]
    assert duplicated["provenance"]["source_provenance"] == {
        "provider": "fixture",
        "raw_id": "P1#results",
    }
    assert [
        value["rank"] for value in duplicated["provenance"]["occurrences"]
    ] == [1, 7]
    assert info["question"] == "How do marine heatwaves affect coral bleaching?"
    assert info["sources"] == {"paper_wiki": 2}
    assert info["coverage_gaps"] == ["contrary evidence [attempted]"]
    assert info["claims_status"] == "available"
    assert info["graph_status"] == "available"

    rebuilt = rebuild_research_brief(copied, tmp_path / "rebuilt.md")
    assert rebuilt.read_bytes() == (copied / "research-brief.md").read_bytes()


def test_validate_detects_tampering_and_undeclared_files(tmp_path):
    store, workspace_id, _, _ = _workspace_with_runs(tmp_path)
    exported = export_workspace_resource(store, workspace_id, tmp_path / "resource")
    (exported / "coverage.json").write_text("{}\n", encoding="utf-8")
    with pytest.raises(ResourceBundleError, match="mismatch"):
        validate_resource_bundle(exported)

    clean = export_workspace_resource(store, workspace_id, tmp_path / "resource-clean")
    extra = clean / "extra.txt"
    extra.write_text("undeclared", encoding="utf-8")
    with pytest.raises(ResourceBundleError, match="undeclared"):
        validate_resource_bundle(clean)
    extra.unlink()

    manifest_path = clean / "resource.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["capabilities"]["claims"]["status"] = "not_implemented"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ResourceBundleError, match="Claims capability"):
        validate_resource_bundle(clean)


def test_branch_export_contains_only_selected_lineage(tmp_path):
    store, workspace_id, _, runs_dir = _workspace_with_runs(tmp_path)
    store.prepare_run(workspace_id, new_branch="alternative")
    _record_run(
        store,
        runs_dir,
        workspace_id,
        "RUN-ALT",
        [_item("P3#alternative", title="Alternative branch evidence")],
        branch_id="branch-alternative",
        parent_run_id="RUN-02",
    )

    main_resource = export_workspace_resource(
        store,
        workspace_id,
        tmp_path / "main-resource",
        branch_id="main",
    )
    alternative_resource = export_workspace_resource(
        store,
        workspace_id,
        tmp_path / "alternative-resource",
        branch_id="branch-alternative",
    )
    main_manifest = validate_resource_bundle(main_resource)
    alternative_manifest = validate_resource_bundle(alternative_resource)
    assert main_manifest["workspace"]["run_ids"] == ["RUN-01", "RUN-02"]
    assert alternative_manifest["workspace"]["run_ids"] == [
        "RUN-01",
        "RUN-02",
        "RUN-ALT",
    ]
    assert not (main_resource / "runs" / "RUN-ALT").exists()


def test_export_excludes_optional_run_artifacts_and_refuses_overwrite(tmp_path):
    store, workspace_id, _, _ = _workspace_with_runs(tmp_path)
    output = tmp_path / "resource"
    export_workspace_resource(
        store,
        workspace_id,
        output,
        excluded_run_artifacts={"request", "response", "summary"},
    )
    assert (output / "runs" / "RUN-01" / "metadata.json").is_file()
    assert (output / "runs" / "RUN-01" / "evidence.json").is_file()
    assert not (output / "runs" / "RUN-01" / "request.json").exists()
    assert not (output / "runs" / "RUN-01" / "response.json").exists()
    assert not (output / "runs" / "RUN-01" / "summary.md").exists()
    validate_resource_bundle(output)
    with pytest.raises(ResourceBundleError, match="Refusing to overwrite"):
        export_workspace_resource(store, workspace_id, output)


def test_resource_cli_export_validate_inspect_and_rebuild(tmp_path, capsys):
    _, workspace_id, workspaces_dir, runs_dir = _workspace_with_runs(tmp_path)
    resource_dir = tmp_path / "cli-resource"
    common = [
        "--offline",
        "--workspaces-dir",
        str(workspaces_dir),
        "--runs-dir",
        str(runs_dir),
        "resource",
    ]
    assert cli.main([*common, "export", workspace_id, "--output", str(resource_dir)]) == 0
    export_output = capsys.readouterr().out
    assert "API request: no" in export_output
    assert "Model call: no" in export_output

    assert cli.main(["resource", "validate", str(resource_dir)]) == 0
    assert "Files verified:" in capsys.readouterr().out
    assert cli.main(["resource", "inspect", str(resource_dir / "resource.json")]) == 0
    inspect_output = capsys.readouterr().out
    assert "Evidence items: 2" in inspect_output
    assert "contrary evidence [attempted]" in inspect_output
    assert "Brief reproducible: yes" in inspect_output

    rebuilt = tmp_path / "cli-rebuilt.md"
    assert cli.main(
        [
            "resource",
            "rebuild-brief",
            str(resource_dir),
            "--output",
            str(rebuilt),
        ]
    ) == 0
    assert rebuilt.read_bytes() == (resource_dir / "research-brief.md").read_bytes()


def test_empty_workspace_exports_valid_declared_capabilities(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(goal="What is known about an ocean process?").name
    output = export_workspace_resource(store, workspace_id, tmp_path / "empty-resource")
    manifest = validate_resource_bundle(output)
    assert manifest["workspace"]["run_ids"] == []
    assert manifest["capabilities"]["evidence"]["item_count"] == 0
    assert manifest["capabilities"]["coverage"]["status"] == "not_available"


def test_review_decision_changes_resource_identity_and_rejected_set(tmp_path):
    store, workspace_id, _, _ = _workspace_with_runs(tmp_path)
    first = export_workspace_resource(store, workspace_id, tmp_path / "before-review")
    first_manifest = validate_resource_bundle(first)
    ledger = store.read_evidence_ledger(workspace_id)
    rejected_id = next(
        evidence_id
        for evidence_id, value in ledger["items"].items()
        if value["raw_id"] == "P2#mechanism"
    )
    store.set_evidence_state(workspace_id, rejected_id, state="rejected")

    second = export_workspace_resource(store, workspace_id, tmp_path / "after-review")
    second_manifest = validate_resource_bundle(second)
    second_resource = json.loads(
        (second / "research-resource.json").read_text(encoding="utf-8")
    )
    assert second_manifest["resource_id"] != first_manifest["resource_id"]
    assert [item["raw_id"] for item in second_resource["evidence"]] == [
        "P1#results"
    ]


def test_export_rejects_unsafe_run_identifier(tmp_path):
    store, workspace_id, _, _ = _workspace_with_runs(tmp_path)
    workspace_path = store.workspace_dir(workspace_id) / "workspace.json"
    workspace = json.loads(workspace_path.read_text(encoding="utf-8"))
    workspace["runs"][1]["run_id"] = "../escape"
    workspace["branches"]["main"]["head_run_id"] = "../escape"
    workspace_path.write_text(json.dumps(workspace), encoding="utf-8")

    with pytest.raises(ResourceBundleError, match="Invalid run ID"):
        export_workspace_resource(store, workspace_id, tmp_path / "unsafe")
