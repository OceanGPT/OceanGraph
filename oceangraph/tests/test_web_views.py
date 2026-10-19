from __future__ import annotations

import json

import pytest

from oceangraph.claim_ledger import ClaimLedger
from oceangraph.graph_ledger import GraphLedger
from oceangraph.web_views import ResearchViewBuilder, ResearchViewError
from oceangraph.workspace import WorkspaceStore, stable_evidence_id


def _item():
    summary = "Calcification was lower under reduced pH in adult pteropods."
    return {
        "rank": 1,
        "source": "paper_wiki",
        "type": "paper_section",
        "title": "Pteropod response study",
        "summary": summary,
        "score": 0.91,
        "url": "https://example.test/P1-results",
        "keywords": ["pteropod", "pH"],
        "graph_path": [],
        "raw": {"id": "P1#results", "text": summary},
        "provenance": {"provider": "fixture", "raw_id": "P1#results"},
        "paper": {"paper_id": "P1", "section_id": "P1#results"},
    }


def _claim(evidence_id):
    return {
        "quoted_claim": "Calcification was lower under reduced pH in adult pteropods.",
        "normalized_claim": "Reduced pH was associated with lower adult pteropod calcification.",
        "synthesized_claim": None,
        "subject": "reduced pH",
        "predicate": "was associated with lower",
        "object": "adult pteropod calcification",
        "polarity": "affirmed",
        "modality": "associated",
        "scope": {
            "population_or_object": "adult pteropods",
            "region": "North Pacific",
            "time": "",
            "depth": "surface mesocosm",
            "variables": ["pH", "calcification"],
            "conditions": ["controlled exposure"],
        },
        "source_refs": [evidence_id],
    }


def _write_json(root, name, value):
    path = root / name
    path.write_text(json.dumps(value), encoding="utf-8")
    return name


def _workspace(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = "WS-research-views"
    store.create(goal="Find testable pteropod research opportunities", workspace_id=workspace_id)
    root = store.workspace_dir(workspace_id)

    item = _item()
    evidence_id = stable_evidence_id(item)
    run_dir = tmp_path / "runs" / "RUN-WEB-VIEWS"
    run_dir.mkdir(parents=True)
    (run_dir / "metadata.json").write_text(
        json.dumps(
            {
                "run_id": "RUN-WEB-VIEWS",
                "workspace_id": workspace_id,
                "branch_id": "main",
                "parent_run_id": None,
                "query": "pteropod pH calcification",
                "command": "search-evidence",
                "status": "success",
                "created_at": "2026-10-14T00:00:00Z",
                "inherited_constraints": {},
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "evidence.json").write_text(
        json.dumps({"schema_version": "2.0", "items": [item]}), encoding="utf-8"
    )
    store.record_run(workspace_id, run_dir)
    store.set_evidence_state(workspace_id, evidence_id, state="pinned")

    claims = ClaimLedger(store)
    claim = claims.add(workspace_id, _claim(evidence_id))["claim"]
    claims.link(
        workspace_id,
        claim["claim_id"],
        {
            "source_ref": evidence_id,
            "relation": "supports",
            "rationale": "The result directly reports the scoped association.",
        },
    )
    GraphLedger(store).build(workspace_id)

    gap_map = {
        "workspace_id": workspace_id,
        "gap_map_id": "GAPMAP-test",
        "candidate_gaps": [
            {
                "cell_id": "GAPCELL-test",
                "coordinates": {"region": "Southern Ocean", "variable": "pH"},
                "status": "not_searched",
                "dataset_ids": ["DATASET-ARGO-GDAC-CORE-PROFILES"],
                "evidence_ids": [],
                "gap_statement": "No Workspace search covers this configured cell.",
            }
        ],
        "source_scope": {"workspace_goal": "Find testable opportunities"},
        "limitations": ["Coverage reflects the configured denominator."],
    }
    gap_view = {
        "workspace_id": workspace_id,
        "gap_map_id": "GAPMAP-test",
        "axes": ["region", "variable"],
        "legend": [{"status": "not_searched", "meaning": "No matching query."}],
        "records": [
            {
                "cell_id": "GAPCELL-test",
                "region": "Southern Ocean",
                "variable": "pH",
                "status": "not_searched",
                "claim_count": 0,
                "evidence_count": 0,
                "query_count": 0,
                "dataset_count": 1,
            }
        ],
    }
    hypothesis_cards = {
        "workspace_id": workspace_id,
        "generation_id": "HGEN-test",
        "created_at": "2026-10-14T00:02:00Z",
        "status": "success",
        "goal": "Propose one falsifiable hypothesis",
        "cards": [
            {
                "card_id": "HC-test",
                "status": "recommended",
                "generation_path": "gap_derived",
                "statement": "Subsurface pH variability predicts pteropod calcification.",
                "testable_prediction": "Calcification decreases as low-pH exposure increases.",
                "disconfirmation_condition": "No reproducible association after adjustment.",
                "mechanism_chain": ["lower pH", "reduced saturation", "lower calcification"],
                "required_observables": [{"name": "sea_water_ph"}],
                "source_evidence_ids": [evidence_id],
                "assessments": {
                    "novelty_risk": "indeterminate",
                    "data_feasibility": {"status": "partial"},
                },
                "coverage_limitations": ["Prior-art search is bounded."],
            }
        ],
    }
    observation_plan = {
        "workspace_id": workspace_id,
        "status": "draft_review_required",
        "hypothesis": {
            "statement": hypothesis_cards["cards"][0]["statement"],
            "prediction": hypothesis_cards["cards"][0]["testable_prediction"],
        },
        "scope": {"region": "Southern Ocean"},
        "variables": [
            {
                "observable": "sea_water_ph",
                "role": "predictor",
                "availability": "partial",
                "unit": "1",
                "required_depth_m": {"min": 0, "max": 200},
                "dataset_ids": ["DATASET-ARGO-GDAC-CORE-PROFILES"],
                "sampling_frequency": "expert confirmation required",
                "limitations": ["Coverage varies in space and time."],
                "expert_review_required": True,
            },
            {
                "observable": "pteropod_calcification",
                "role": "outcome",
                "availability": "missing",
                "unit": None,
                "required_depth_m": {},
                "dataset_ids": [],
                "sampling_frequency": "expert confirmation required",
                "limitations": [],
                "expert_review_required": True,
            },
        ],
        "new_observations": [{"observable": "pteropod_calcification"}],
        "minimum_plan": {"steps": ["Co-locate pH and calcification observations."]},
        "enhanced_plan": {"steps": []},
        "analysis_draft": {"method": "hierarchical regression"},
        "approvals": ["Confirm sampling frequency with a domain expert."],
        "risks": ["One required variable has no catalog match."],
        "provenance": {"api_calls": 0, "model_calls": 0},
    }
    artifacts = {
        "latest_gap_map": _write_json(root, "gap-map.json", gap_map),
        "latest_gap_map_view": _write_json(root, "gap-map-view.json", gap_view),
        "latest_hypothesis_cards": _write_json(root, "hypothesis-cards.json", hypothesis_cards),
        "latest_observation_plan": _write_json(root, "observation-plan.json", observation_plan),
    }
    store.register_artifacts(workspace_id, artifacts)
    return store, workspace_id, evidence_id, claim


def test_all_research_views_preserve_scientific_state_and_boundaries(tmp_path):
    store, workspace_id, evidence_id, claim = _workspace(tmp_path)
    builder = ResearchViewBuilder(store)

    assert builder.availability(workspace_id) == {
        "evidence": True,
        "graph": True,
        "gaps": True,
        "hypotheses": True,
        "observations": True,
    }

    evidence = builder.build(workspace_id, "evidence")
    assert evidence["summary"]["pinned"] == 1
    assert evidence["data"]["claims"][0]["claim_id"] == claim["claim_id"]
    assert evidence["data"]["claims"][0]["modality"] == "associated"
    assert evidence["data"]["claims"][0]["source_ids"] == [evidence_id]
    assert evidence["data"]["links"][0]["relation"] == "supports"

    graph = builder.build(workspace_id, "graph")
    assert graph["summary"]["nodes"] >= 4
    assert {node["node_type"] for node in graph["data"]["nodes"]} >= {
        "claim",
        "evidence",
        "variable",
    }
    assert "unknown" not in {node["origin"] for node in graph["data"]["nodes"]}
    assert graph["provenance"]["truncated"] is False

    gaps = builder.build(workspace_id, "gaps")
    assert gaps["summary"]["by_status"] == {"not_searched": 1}
    assert gaps["data"]["candidate_gaps"][0]["dimensions"] == {
        "region": "Southern Ocean",
        "variable": "pH",
    }
    assert gaps["data"]["candidate_gaps"][0]["reason"].startswith("No Workspace")
    assert any("not proof of global novelty" in item for item in gaps["limitations"])

    hypotheses = builder.build(workspace_id, "hypotheses")
    card = hypotheses["data"]["cards"][0]
    assert card["prediction"].startswith("Calcification decreases")
    assert card["disconfirmation_condition"].startswith("No reproducible")
    assert card["data_feasibility"] == "partial"
    assert card["evidence_ids"] == [evidence_id]

    observations = builder.build(workspace_id, "observations")
    assert observations["summary"]["by_availability"] == {"partial": 1, "missing": 1}
    assert observations["data"]["variables"][1]["expert_review_required"] is True
    assert observations["data"]["approvals"]
    assert observations["provenance"] == {"api_calls": 0, "model_calls": 0}


def test_empty_views_and_unsupported_kind_are_explicit(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = "WS-empty-views"
    store.create(goal="Start a new study", workspace_id=workspace_id)
    builder = ResearchViewBuilder(store)

    assert builder.availability(workspace_id) == dict.fromkeys(
        ["evidence", "graph", "gaps", "hypotheses", "observations"], False
    )
    assert builder.build(workspace_id, "gaps")["status"] == "empty"
    assert builder.build(workspace_id, "hypotheses")["status"] == "empty"
    assert builder.build(workspace_id, "observations")["status"] == "empty"
    with pytest.raises(ResearchViewError, match="Unsupported"):
        builder.build(workspace_id, "unknown")


def test_registered_view_artifacts_cannot_escape_workspace(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = "WS-view-boundary"
    store.create(goal="Keep artifacts scoped", workspace_id=workspace_id)
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"workspace_id": workspace_id}), encoding="utf-8")
    store.register_artifacts(workspace_id, {"latest_gap_map_view": str(outside)})

    with pytest.raises(ResearchViewError, match="escapes its root"):
        ResearchViewBuilder(store).availability(workspace_id)


def test_registered_view_artifact_must_belong_to_workspace(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = "WS-view-owner"
    store.create(goal="Reject foreign artifacts", workspace_id=workspace_id)
    root = store.workspace_dir(workspace_id)
    _write_json(root, "foreign-cards.json", {"workspace_id": "WS-foreign", "cards": []})
    store.register_artifacts(workspace_id, {"latest_hypothesis_cards": "foreign-cards.json"})

    with pytest.raises(ResearchViewError, match="invalid ownership"):
        ResearchViewBuilder(store).build(workspace_id, "hypotheses")
