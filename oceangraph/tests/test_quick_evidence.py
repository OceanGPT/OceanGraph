import json
from pathlib import Path

import pytest

from oceangraph import cli
from oceangraph.evidence import PAPER_SOURCE, normalize_evidence
from oceangraph.quick_evidence import (
    QuickEvidenceError,
    build_quick_evidence,
    select_source_mode,
    validate_quick_evidence,
)
from oceangraph.workspace import WorkspaceStore


SCHEMA_PATH = (
    Path(__file__).parents[1]
    / "src"
    / "oceangraph"
    / "schema"
    / "quick-evidence-1.0.schema.json"
)
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "quick_evidence_sections_v1.json"


def _paper_item(paper_id, section_id, *, score, year=2024, metadata=True):
    title = f"Paper {paper_id}"
    paper = {"paper_id": paper_id, "section_id": f"{paper_id}#{section_id}"}
    if metadata:
        paper.update(
            {
                "publisher": "Ocean Test Journal",
                "publication": {"year": year, "provenance": "fixture"},
            }
        )
    return {
        "rank": 1,
        "source": "paper_wiki",
        "type": "paper_section",
        "title": f"{title} - {section_id}",
        "summary": f"Coral bleaching marine heat stress evidence from {section_id}.",
        "score": score,
        "url": f"https://example.test/{paper_id}" if metadata else "",
        "keywords": ["coral bleaching", "marine heat stress"],
        "graph_path": [],
        "paper": paper,
        "provenance": {
            "provider": "fixture",
            "logical_source": "paper_wiki",
            "source_version": "fixture-v1",
            "snapshot": "quick-v1",
            "citable": True,
        },
        "raw": {
            "paper": {"id": paper_id, "title": title, "year": year},
            "section": {"id": f"{paper_id}#{section_id}"},
        },
    }


def _write_run(tmp_path, items, *, status="success", source="paper_wiki"):
    run_dir = tmp_path / "runs" / "RUN-QUICK"
    run_dir.mkdir(parents=True)
    metadata = {
        "run_id": "RUN-QUICK",
        "query": "coral bleaching marine heat stress",
        "source": source,
        "status": status,
        "artifact_files": ["metadata.json", "request.json", "evidence.json"],
        "derived_artifacts": [],
    }
    request = {
        "method": "POST",
        "endpoint": "/v1/search",
        "body": {
            "query": metadata["query"],
            "top_k": 5,
            "region": "tropical Pacific",
        },
    }
    evidence = {"schema_version": "2.0", "items": items}
    for name, value in (
        ("metadata.json", metadata),
        ("request.json", request),
        ("evidence.json", evidence),
    ):
        (run_dir / name).write_text(json.dumps(value), encoding="utf-8")
    return run_dir


def test_document_level_selection_preserves_three_sections(tmp_path):
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    items = normalize_evidence(fixture["response"], PAPER_SOURCE)["items"]
    run_dir = _write_run(tmp_path, items)

    result = build_quick_evidence(run_dir, requested_top_k=5)

    validate_quick_evidence(result)
    assert result["status"] == "success"
    assert result["counts"] == {
        "returned_items": 5,
        "returned_documents": 3,
        "selected_documents": 3,
    }
    assert [item["title"] for item in result["evidence"]] == [
        "Thermal stress and coral bleaching",
        "Reef responses to heat exposure",
        "Bleaching observations across reefs",
    ]
    assert result["evidence"][0]["section_count"] == 3
    assert result["evidence"][0]["raw_ids"]["section_ids"] == [
        "P1#methods",
        "P1#results",
        "P1#discussion",
    ]
    assert result["quality"]["overconcentrated"] is True
    assert result["quality"]["fewer_than_requested"] is True
    assert result["query"]["constraints"] == {"region": "tropical Pacific"}
    assert (run_dir / "quick-evidence.json").exists()
    report = (run_dir / "report-quick-evidence.md").read_text(encoding="utf-8")
    assert "Evidence items/documents/selected: 5/3/3" in report
    assert "section count must not be interpreted as document count" in report


def test_missing_metadata_and_non_citable_fixture_are_explicit(tmp_path):
    item = _paper_item("P1", "results", score=0.8, metadata=False)
    item["provenance"]["citable"] = False
    run_dir = _write_run(tmp_path, [item])

    result = build_quick_evidence(run_dir, requested_top_k=3)

    assert result["quality"]["non_citable_evidence"] is True
    assert result["quality"]["fewer_than_requested"] is True
    assert result["quality"]["missing_metadata"] == [
        {"evidence_id": "QE1", "fields": ["time", "publisher", "url"]}
    ]
    assert any("non-citable" in sentence for sentence in result["synthesis"]["sentences"])


def test_empty_successful_run_is_insufficient_evidence(tmp_path):
    result = build_quick_evidence(_write_run(tmp_path, []), requested_top_k=3)
    assert result["status"] == "insufficient_evidence"
    assert result["evidence"] == []
    assert result["next_skills"] == []
    assert len(result["synthesis"]["sentences"]) >= 3


def test_partial_combined_run_keeps_usable_evidence(tmp_path):
    run_dir = _write_run(
        tmp_path,
        [_paper_item("P1", "results", score=0.8)],
        status="partial",
        source="combined",
    )
    result = build_quick_evidence(
        run_dir, requested_top_k=3, source_mode="combined"
    )
    assert result["status"] == "partial_completion"
    assert result["counts"]["selected_documents"] == 1


def test_builder_refuses_to_overwrite_and_validates_top_k(tmp_path):
    run_dir = _write_run(tmp_path, [_paper_item("P1", "results", score=0.8)])
    build_quick_evidence(run_dir, requested_top_k=3)
    with pytest.raises(QuickEvidenceError, match="Refusing to overwrite"):
        build_quick_evidence(run_dir, requested_top_k=3)
    another = _write_run(tmp_path / "other", [])
    with pytest.raises(QuickEvidenceError, match="between 3 and 5"):
        build_quick_evidence(another, requested_top_k=2)


@pytest.mark.parametrize(
    ("query", "preference", "expected"),
    [
        ("coral bleaching papers", "auto", "papers"),
        ("调查 2024 年珊瑚白化事件", "auto", "events"),
        ("coral bleaching", "combined", "combined"),
    ],
)
def test_source_mode_selection(query, preference, expected):
    assert select_source_mode(query, preference) == expected


def test_schema_is_packaged_valid_json():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["properties"]["skill_id"]["const"] == "ocean-quick-evidence"


def test_offline_cli_runs_available_quick_evidence_skill(tmp_path, capsys):
    runs_dir = tmp_path / "runs"
    code = cli.main(
        [
            "--offline",
            "--runs-dir",
            str(runs_dir),
            "skill",
            "run",
            "ocean-quick-evidence",
            "--query",
            "coral bleaching evidence",
            "--top-k",
            "3",
        ]
    )
    output = capsys.readouterr().out
    assert code == 0
    assert "Status: success" in output
    assert "Network request: no" in output
    assert "Client-side model call: no" in output
    run_dir = next(runs_dir.iterdir())
    result = json.loads((run_dir / "quick-evidence.json").read_text(encoding="utf-8"))
    assert result["quality"]["non_citable_evidence"] is True
    assert result["counts"]["selected_documents"] == 1
    assert result["evidence"][0]["url"] == ""
    assert "url" in result["quality"]["missing_metadata"][0]["fields"]


def test_offline_cli_links_quick_evidence_run_to_workspace(tmp_path, capsys):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    workspace_id = WorkspaceStore(workspaces_dir).create(
        goal="Find rapid evidence about coral bleaching",
        constraints={"region": "tropical Pacific"},
    ).name

    code = cli.main(
        [
            "--offline",
            "--runs-dir",
            str(runs_dir),
            "--workspaces-dir",
            str(workspaces_dir),
            "skill",
            "run",
            "ocean-quick-evidence",
            "--query",
            "coral bleaching evidence",
            "--top-k",
            "3",
            "--workspace-id",
            workspace_id,
        ]
    )
    capsys.readouterr()
    assert code == 0
    workspace = WorkspaceStore(workspaces_dir).load(workspace_id)
    assert len(workspace["runs"]) == 1
    run_dir = runs_dir / workspace["runs"][0]["run_id"]
    result = json.loads((run_dir / "quick-evidence.json").read_text(encoding="utf-8"))
    assert result["query"]["constraints"]["region"] == "tropical Pacific"
