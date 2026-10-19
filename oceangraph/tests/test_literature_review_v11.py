import json
from pathlib import Path

import pytest

from oceangraph import cli
from oceangraph.evidence import PAPER_SOURCE, normalize_evidence
from oceangraph.evidence_signals import match_role_signals, normalized_evidence_text
from oceangraph.literature_review import LiteratureReviewError
from oceangraph.literature_review_v11 import (
    EVIDENCE_MATRIX_V11_FILE,
    FOLLOWUP_REVIEW_QUERIES_FILE,
    LITERATURE_REVIEW_V11_REPORT_FILE,
    PAPER_MAP_V11_FILE,
    REVIEW_PLAN_V11_FILE,
    assemble_literature_review_v11,
    build_literature_review_v11,
    render_literature_review_v11_report,
    validate_literature_review_v11_package,
)
from oceangraph.planning import ResearchPlanStore
from oceangraph.retrieval import RetrievalController, _assess_cell, stable_document_id
from oceangraph.workspace import WorkspaceStore


SCHEMA_DIR = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"


def _paper(paper_id, title, summary, *, keywords=(), year=2022, raw_extra=None):
    paper = {
        "id": paper_id,
        "title": title,
        "year": year,
        "doi": f"https://doi.org/10.0000/{paper_id.lower()}",
    }
    if raw_extra:
        paper.update(raw_extra)
    return {
        "type": "paper_section",
        "score": 0.9,
        "paper": paper,
        "section": {
            "id": f"{paper_id}#section",
            "title": "Returned section",
            "summary": summary,
            "keywords": list(keywords),
        },
    }


def _responses():
    return [
        {
            "action_id": "QA-0001",
            "run_id": "RUN-V11-01",
            "evidence": [
                _paper(
                    "P-NEWS",
                    "A large ecosystem changed after a warm season",
                    "NEWS IN FOCUS reports observations from a recent scientific paper.",
                )
            ],
        },
        {
            "action_id": "QA-0002",
            "run_id": "RUN-V11-02",
            "evidence": [
                _paper(
                    "P-MECHANISM",
                    "Physiological pathway of the observed response",
                    "A physiological mechanism links exposure with the measured response.",
                    keywords=("mechanism", "pathway"),
                ),
                _paper(
                    "P-CANDIDATE",
                    "Thermal stress observations",
                    "The response varied across repeated surveys.",
                    keywords=("thermal stress",),
                    raw_extra={"description": "A hidden raw mechanism statement."},
                ),
            ],
        },
        {
            "action_id": "QA-0003",
            "run_id": "RUN-V11-03",
            "evidence": [
                _paper(
                    "P-REGION",
                    "Regional observations in Example Sea",
                    "Field surveys in Example Sea recorded the response.",
                    keywords=("Example Sea", "field survey"),
                )
            ],
        },
        {
            "action_id": "QA-0004",
            "run_id": "RUN-V11-04",
            "evidence": [
                _paper(
                    "P-MONITOR",
                    "Long-term monitoring of ecosystem response",
                    "A time series and satellite observation tracked change.",
                    keywords=("long-term monitoring", "time series", "satellite"),
                )
            ],
        },
        {
            "action_id": "QA-0005",
            "run_id": "RUN-V11-05",
            "evidence": [
                _paper(
                    "P-PEER",
                    'Peer Review #1 of "An enigmatic decoupling between exposure and response"',
                    "The response was absent despite sustained exposure.",
                ),
                _paper(
                    "P-CONFLICT-CANDIDATE",
                    "Response variability across sites",
                    "Measurements differed among locations.",
                ),
            ],
        },
    ]


def _build_workspace(tmp_path, *, max_requests=6):
    workspaces_dir = tmp_path / "workspaces"
    runs_dir = tmp_path / "runs"
    store = WorkspaceStore(workspaces_dir)
    workspace_id = store.create(
        goal="How does sustained exposure affect ecosystem response?",
        constraints={"after_year": 2015, "region": "Example Sea"},
        workspace_id="WS-LITERATURE-V11",
    ).name
    plan_store = ResearchPlanStore(store)
    plan_store.create_deterministic(
        workspace_id,
        depth="standard",
        max_requests=max_requests,
        default_top_k=5,
    )
    controller = RetrievalController(store, plan_store, runs_dir)
    controller.start(workspace_id, max_no_gain_rounds=5)

    for index, fixture_run in enumerate(_responses(), start=1):
        plan = plan_store.load(workspace_id)
        action = next(
            value
            for value in plan["actions"]
            if value["action_id"] == fixture_run["action_id"]
        )
        workspace = store.load(workspace_id)
        run_dir = runs_dir / fixture_run["run_id"]
        run_dir.mkdir(parents=True)
        evidence = normalize_evidence(
            {"evidence": fixture_run["evidence"]}, PAPER_SOURCE
        )
        metadata = {
            "run_id": fixture_run["run_id"],
            "workspace_id": workspace_id,
            "parent_run_id": workspace["branches"]["main"]["head_run_id"],
            "branch_id": "main",
            "query": action["query"],
            "command": "workspace continue papers",
            "source": PAPER_SOURCE,
            "status": "success",
            "created_at": f"2026-10-09T01:00:0{index}Z",
            "plan_id": plan["plan_id"],
            "action_id": action["action_id"],
            "inherited_constraints": plan["scope"]["hard_constraints"],
            "constraint_updates": plan["scope"]["hard_constraints"],
        }
        (run_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
        (run_dir / "evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
        store.record_run(workspace_id, run_dir)
        plan_store.record_execution(
            workspace_id,
            action["action_id"],
            run_id=fixture_run["run_id"],
            status="success",
            query=action["query"],
            endpoint="papers",
            evidence_count=len(evidence["items"]),
        )
        controller.observe_run(workspace_id, action["action_id"], fixture_run["run_id"])
    return store, workspace_id, workspaces_dir, runs_dir


def _assignment(card, role):
    return next(
        (item for item in card["role_assignments"] if item["role"] == role),
        None,
    )


def test_v11_separates_explicit_roles_from_retrieval_candidates(tmp_path):
    store, workspace_id, _, _ = _build_workspace(tmp_path)
    package = assemble_literature_review_v11(store, workspace_id)
    documents = {card["raw_paper_id"]: card for card in package["paper_map"]["documents"]}

    explicit = _assignment(documents["P-MECHANISM"], "foundation_mechanism")
    candidate = _assignment(documents["P-CANDIDATE"], "foundation_mechanism")
    conflict = _assignment(documents["P-PEER"], "conflict_boundary")
    conflict_candidate = _assignment(
        documents["P-CONFLICT-CANDIDATE"], "conflict_boundary"
    )

    assert explicit["level"] == "explicit_evidence"
    assert candidate == {
        "role": "foundation_mechanism",
        "level": "retrieval_candidate",
        "matched_signals": [],
        "source_action_ids": ["QA-0002"],
    }
    assert "hidden raw mechanism" not in " ".join(candidate["matched_signals"])
    assert conflict["level"] == "explicit_evidence"
    assert "decoupling" in conflict["matched_signals"]
    assert conflict_candidate["level"] == "retrieval_candidate"
    assert package["review_plan"]["status"] == "success"


def test_v11_labels_source_types_and_quality_flags(tmp_path):
    store, workspace_id, _, _ = _build_workspace(tmp_path)
    package = assemble_literature_review_v11(store, workspace_id)
    documents = {card["raw_paper_id"]: card for card in package["paper_map"]["documents"]}

    assert documents["P-NEWS"]["document_type"] == "news_commentary"
    assert documents["P-PEER"]["document_type"] == "peer_review"
    assert documents["P-CANDIDATE"]["document_type"] == "unknown"
    assert "non_primary_record" in documents["P-NEWS"]["quality_flags"]
    assert "text_inferred_document_type" in documents["P-PEER"]["quality_flags"]
    assert "missing_publisher" in documents["P-CANDIDATE"]["quality_flags"]


def test_candidate_does_not_clear_gap_and_followup_respects_budget(tmp_path):
    store, workspace_id, _, _ = _build_workspace(tmp_path, max_requests=6)
    ledger = store.read_evidence_ledger(workspace_id)
    for evidence_id, item in ledger["items"].items():
        if item["title"].startswith(("Physiological pathway", "Peer Review #1")):
            store.set_evidence_state(workspace_id, evidence_id, state="rejected")

    package = assemble_literature_review_v11(store, workspace_id)
    candidate = next(
        card
        for card in package["paper_map"]["documents"]
        if card["raw_paper_id"] == "P-CANDIDATE"
    )

    assert _assignment(candidate, "foundation_mechanism")["level"] == "retrieval_candidate"
    assert package["review_plan"]["status"] == "partial_completion"
    assert "foundation_mechanism" in package["review_plan"]["missing_required_roles"]
    assert package["followup_queries"]["remaining_request_budget"] == 1
    assert len(package["followup_queries"]["queries"]) == 1
    assert package["followup_queries"]["queries"][0]["target_role"] == "foundation_mechanism"
    assert package["followup_queries"]["queries"][0]["requires_user_execution"] is True
    assert any(
        item["role"] == "foundation_mechanism"
        and item["reason"].startswith("saved coverage is covered")
        for item in package["review_plan"]["coverage_alignment"]["mismatches"]
    )


def test_budget_exhaustion_keeps_gaps_without_executable_query(tmp_path):
    store, workspace_id, _, _ = _build_workspace(tmp_path, max_requests=5)
    ledger = store.read_evidence_ledger(workspace_id)
    mechanism_id = next(
        evidence_id
        for evidence_id, item in ledger["items"].items()
        if item["title"].startswith("Physiological pathway")
    )
    store.set_evidence_state(workspace_id, mechanism_id, state="rejected")

    package = assemble_literature_review_v11(store, workspace_id)
    assert package["followup_queries"]["status"] == "budget_exhausted"
    assert package["followup_queries"]["remaining_request_budget"] == 0
    assert package["followup_queries"]["queries"] == []


def test_shared_signals_are_strict_for_mechanism_and_expand_conflict():
    item = {
        "source": "paper_wiki",
        "title": "Thermal stress observations",
        "summary": "Repeated measurements were collected.",
        "keywords": ["thermal stress"],
        "paper": {"paper_id": "P-SIGNAL"},
    }
    text = normalized_evidence_text(item)
    assert match_role_signals(text, "foundation_mechanism") == []
    assert match_role_signals("An enigmatic decoupling", "conflict_boundary") == [
        "decoupling"
    ]
    result = _assess_cell(
        {"kind": "mechanism"},
        [item],
        new_document_ids={stable_document_id(item)},
        scope={},
        run_status="success",
    )
    assert result == {"covered": False, "reason": "missing_mechanism_signal"}


def test_v11_promotes_a_complete_causal_chain_without_using_provenance(tmp_path):
    store, workspace_id, _, _ = _build_workspace(tmp_path)
    workspace = store.load(workspace_id)
    for run in workspace["runs"]:
        run_dir = Path(run["run_dir"])
        evidence_path = run_dir / "evidence.json"
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        changed = False
        for item in evidence["items"]:
            if item["title"].startswith("Thermal stress observations"):
                item["summary"] = "Heat stress triggered coral bleaching."
                changed = True
        if changed:
            evidence_path.write_text(json.dumps(evidence), encoding="utf-8")

    package = assemble_literature_review_v11(store, workspace_id)
    document = next(
        card
        for card in package["paper_map"]["documents"]
        if card["raw_paper_id"] == "P-CANDIDATE"
    )
    assignment = _assignment(document, "foundation_mechanism")
    assert assignment["level"] == "explicit_evidence"
    assert "causal_chain:heat_stress|trigger|bleaching" in assignment["matched_signals"]
    assert package["review_plan"]["generation"]["signal_registry_version"] == "1.3"


@pytest.mark.parametrize("summary,explicit", [
    ("Reduced cloud cover enhanced downward shortwave radiation.", True),
    ("Cloud cover was correlated with shortwave radiation.", False),
])
def test_v11_physical_mechanism_uses_the_shared_evidence_boundary(tmp_path, summary, explicit):
    store, workspace_id, _, _ = _build_workspace(tmp_path)
    for run in store.load(workspace_id)["runs"]:
        path = Path(run["run_dir"]) / "evidence.json"
        evidence = json.loads(path.read_text())
        for item in evidence["items"]:
            if item["title"].startswith("Thermal stress observations"):
                item["summary"] = summary
        path.write_text(json.dumps(evidence))
    package = assemble_literature_review_v11(store, workspace_id)
    document = next(card for card in package["paper_map"]["documents"]
                    if card["raw_paper_id"] == "P-CANDIDATE")
    assignment = _assignment(document, "foundation_mechanism")
    assert (assignment["level"] == "explicit_evidence") is explicit
    assert any(s.startswith("physical_causal_chain:") for s in assignment["matched_signals"]) is explicit


@pytest.mark.parametrize("version", ["1.1", "1.2", "1.3"])
def test_review_schema_preserves_historical_signal_registry_versions(tmp_path, version):
    jsonschema = pytest.importorskip("jsonschema")
    store, workspace_id, _, _ = _build_workspace(tmp_path)
    plan = assemble_literature_review_v11(store, workspace_id)["review_plan"]
    plan["generation"]["signal_registry_version"] = version
    schema = json.loads((SCHEMA_DIR / "review-plan-1.1.schema.json").read_text())
    jsonschema.Draft202012Validator(schema).validate(plan)


def test_v11_build_is_deterministic_atomic_and_refuses_overwrite(tmp_path):
    store, workspace_id, _, _ = _build_workspace(tmp_path)
    first = assemble_literature_review_v11(store, workspace_id)
    second = assemble_literature_review_v11(store, workspace_id)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)

    built = build_literature_review_v11(store, workspace_id)
    root = store.workspace_dir(workspace_id)
    for name in (
        REVIEW_PLAN_V11_FILE,
        PAPER_MAP_V11_FILE,
        EVIDENCE_MATRIX_V11_FILE,
        FOLLOWUP_REVIEW_QUERIES_FILE,
        LITERATURE_REVIEW_V11_REPORT_FILE,
    ):
        assert (root / name).is_file()
    report = (root / LITERATURE_REVIEW_V11_REPORT_FILE).read_text(encoding="utf-8")
    validate_literature_review_v11_package(built, report=report)
    with pytest.raises(LiteratureReviewError, match="Refusing to overwrite"):
        build_literature_review_v11(store, workspace_id)


def test_v11_artifacts_validate_against_draft_2020_12_schemas(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    store, workspace_id, _, _ = _build_workspace(tmp_path)
    package = assemble_literature_review_v11(store, workspace_id)
    pairs = (
        ("review-plan-1.1.schema.json", package["review_plan"]),
        ("paper-map-1.1.schema.json", package["paper_map"]),
        ("evidence-matrix-1.1.schema.json", package["evidence_matrix"]),
        ("followup-review-queries-1.0.schema.json", package["followup_queries"]),
    )
    for name, instance in pairs:
        schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(instance)


def test_cli_defaults_to_v11_without_network_or_model(tmp_path, capsys):
    store, workspace_id, workspaces_dir, runs_dir = _build_workspace(tmp_path)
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
        ]
    )
    output = capsys.readouterr().out

    assert code == 0
    assert "Review version: 1.1" in output
    assert "Source request(s): 0" in output
    assert "Network request: no" in output
    assert "Client-side model call: no" in output
    workspace = store.load(workspace_id)
    assert workspace["artifacts"]["literature_paper_map_v11"] == PAPER_MAP_V11_FILE


def test_v11_report_references_only_known_evidence_ids(tmp_path):
    store, workspace_id, _, _ = _build_workspace(tmp_path)
    package = assemble_literature_review_v11(store, workspace_id)
    report = render_literature_review_v11_report(package)
    validate_literature_review_v11_package(package, report=report)
