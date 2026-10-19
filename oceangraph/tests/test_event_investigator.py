import json
from pathlib import Path

import pytest

from oceangraph import cli
from oceangraph.evidence import normalize_evidence
from oceangraph.event_investigator import (
    EVENT_FILE,
    EVENT_INVESTIGATION_FILES,
    EVENT_INVESTIGATION_REPORT_FILE,
    EventInvestigationError,
    assemble_event_investigation,
    build_event_investigation,
    render_event_investigation_report,
    validate_event_investigation_package,
)
from oceangraph.planning import ResearchPlanStore
from oceangraph.retrieval import RetrievalController
from oceangraph.workspace import WorkspaceStore


FIXTURE = Path(__file__).parents[1] / "src" / "oceangraph" / "data" / "offline" / "event-investigation-multirun-v1.json"
SCHEMA_DIR = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"


def _workspace(tmp_path):
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    workspaces = tmp_path / "workspaces"
    runs = tmp_path / "runs"
    store = WorkspaceStore(workspaces)
    workspace_id = store.create(goal=fixture["goal"], workspace_id="WS-EVENT-TEST").name
    plan_store = ResearchPlanStore(store)
    plan_store.create_deterministic(workspace_id, depth="exploratory", max_requests=4, default_top_k=5)
    RetrievalController(store, plan_store, runs).start(workspace_id)
    parent = None
    for index, run in enumerate(fixture["runs"], start=1):
        run_dir = runs / run["run_id"]
        run_dir.mkdir(parents=True)
        evidence = normalize_evidence(run["response"], run["source"])
        metadata = {
            "run_id": run["run_id"], "workspace_id": workspace_id,
            "parent_run_id": parent, "branch_id": "main", "query": fixture["goal"],
            "command": "fixture", "source": run["source"], "status": "success",
            "created_at": f"2026-10-09T00:00:0{index}Z", "action_id": f"QA-000{index}",
        }
        (run_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
        (run_dir / "evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
        store.record_run(workspace_id, run_dir)
        parent = run["run_id"]
    return fixture, store, workspace_id, workspaces, runs


def test_event_investigation_acceptance_fixture(tmp_path):
    fixture, store, workspace_id, _, _ = _workspace(tmp_path)
    package = assemble_event_investigation(
        store, workspace_id, event_name=fixture["event_name"], aliases=fixture["aliases"]
    )
    event, sources = package["event"], package["source_table"]
    timeline, mechanisms = package["event_timeline"], package["mechanism_evidence"]
    assert event["status"] == "success"
    assert event["counts"]["news_occurrences"] == 4
    assert event["counts"]["news_evidence_records"] == 4
    assert sources["counts"]["canonical_article_groups"] == 2
    assert [len(group["variants"]) for group in sources["canonical_article_groups"]] == [3, 1]
    first = sources["canonical_article_groups"][0]
    assert first["duplicate_assessment"] == "cross_outlet_republication_candidate"
    assert [v["dedup_relation"] for v in first["variants"]] == ["canonical", "exact_duplicate", "near_duplicate"]
    assert any(v["status"] == "independent_reporting_candidate" for v in sources["independence_assessments"])
    assert sources["unknowns"] == {
        "publisher_news_evidence_ids": [],
        "url_news_evidence_ids": [],
    }
    assert timeline["counts"]["event_time_conflicts"] == 1
    assert timeline["conflicts"][0]["normalized_event_dates"] == ["2026-05-18", "2026-05-19"]
    assert timeline["counts"]["article_publication_times"] == 4
    assert timeline["unknown_event_time_news_evidence_ids"] == ["N4"]
    assert len(timeline["event_clusters"]) == 1
    assert timeline["unassigned_news_evidence_ids"] == ["N4"]
    assert [p["classification"] for p in mechanisms["documents"]] == ["explicit_background_mechanism", "retrieval_candidate"]
    assert all(p["relation_to_event"] == "background_only" and p["event_occurrence_support"] is False and p["event_causality_status"] == "not_established" for p in mechanisms["documents"])
    assert event["observation_assessment"]["status"] == "not_assessed"
    assert event["generation"] == {"source_requests": 0, "network_requests": 0, "client_model_calls": 0}


def test_deterministic_report_references_and_rejected_exclusion(tmp_path):
    _, store, workspace_id, _, _ = _workspace(tmp_path)
    ledger = store.read_evidence_ledger(workspace_id)
    reject = next(key for key, value in ledger["items"].items() if value["title"].startswith("Local divers"))
    store.set_evidence_state(workspace_id, reject, state="rejected")
    first = assemble_event_investigation(store, workspace_id)
    second = assemble_event_investigation(store, workspace_id)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["event"]["counts"]["rejected_records_excluded"] == 1
    report = render_event_investigation_report(first)
    validate_event_investigation_package(first, report=report)
    assert "Local divers" not in report


def test_build_writes_atomically_registers_and_refuses_overwrite(tmp_path):
    _, store, workspace_id, _, _ = _workspace(tmp_path)
    package = build_event_investigation(store, workspace_id)
    root = store.workspace_dir(workspace_id)
    assert package["event"]["status"] == "success"
    assert all((root / name).exists() for name in EVENT_INVESTIGATION_FILES)
    assert store.load(workspace_id)["artifacts"]["event_investigation"] == EVENT_FILE
    with pytest.raises(EventInvestigationError, match="Refusing to overwrite"):
        build_event_investigation(store, workspace_id)


def test_schemas_are_draft_2020_12_and_validate(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    _, store, workspace_id, _, _ = _workspace(tmp_path)
    package = assemble_event_investigation(store, workspace_id)
    pairs = {
        "event-1.0.schema.json": package["event"],
        "event-timeline-1.0.schema.json": package["event_timeline"],
        "source-table-1.0.schema.json": package["source_table"],
        "mechanism-evidence-1.0.schema.json": package["mechanism_evidence"],
    }
    for name, instance in pairs.items():
        schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(instance)


def test_offline_cli_uses_no_source_or_model_calls(tmp_path, capsys):
    fixture, _, workspace_id, workspaces, runs = _workspace(tmp_path)
    code = cli.main([
        "--offline", "--workspaces-dir", str(workspaces), "--runs-dir", str(runs),
        "skill", "run", "ocean-event-investigator", "--workspace-id", workspace_id,
        "--event-name", fixture["event_name"], "--alias", fixture["aliases"][0],
    ])
    output = capsys.readouterr().out
    assert code == 0
    assert "Status: success" in output
    assert "Source request(s): 0" in output
    assert "Network request: no" in output
    assert "Client-side model call: no" in output
    assert (workspaces / workspace_id / EVENT_INVESTIGATION_REPORT_FILE).exists()


def test_no_news_is_insufficient_and_no_paper_is_partial(tmp_path):
    _, store, workspace_id, _, _ = _workspace(tmp_path)
    ledger = store.read_evidence_ledger(workspace_id)
    for evidence_id, value in ledger["items"].items():
        if value["source"] == "news_wiki":
            store.set_evidence_state(workspace_id, evidence_id, state="rejected")
    assert assemble_event_investigation(store, workspace_id)["event"]["status"] == "insufficient_evidence"

    _, store2, workspace_id2, _, _ = _workspace(tmp_path / "second")
    ledger2 = store2.read_evidence_ledger(workspace_id2)
    for evidence_id, value in ledger2["items"].items():
        if value["source"] == "paper_wiki":
            store2.set_evidence_state(workspace_id2, evidence_id, state="rejected")
    assert assemble_event_investigation(store2, workspace_id2)["event"]["status"] == "partial_completion"


def test_event_promotes_complete_causal_chain_but_keeps_causal_boundary(tmp_path):
    _, store, workspace_id, _, _ = _workspace(tmp_path)
    workspace = store.load(workspace_id)
    paper_run = next(
        Path(run["run_dir"])
        for run in workspace["runs"]
        if json.loads(
            (Path(run["run_dir"]) / "metadata.json").read_text(encoding="utf-8")
        )["source"]
        == "paper_wiki"
    )
    evidence_path = paper_run / "evidence.json"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    candidate = next(
        item
        for item in evidence["items"]
        if item["title"].startswith("Regional coral condition survey")
    )
    candidate["summary"] = "High water temperatures cause corals to expel their symbiotic algae."
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")

    package = assemble_event_investigation(store, workspace_id)
    document = next(
        item
        for item in package["mechanism_evidence"]["documents"]
        if item["title"].startswith("Regional coral condition survey")
    )
    assert document["classification"] == "explicit_background_mechanism"
    assert "causal_chain:high_temperature|cause|symbiont_expulsion" in document["matched_signals"]
    assert document["signal_registry_version"] == "1.3"
    assert document["relation_to_event"] == "background_only"
    assert document["event_occurrence_support"] is False
    assert document["event_causality_status"] == "not_established"


@pytest.mark.parametrize("summary,explicit", [
    ("Ocean warming was driven by anomalous heat fluxes.", True),
    ("Warming could be driven by anomalous heat fluxes.", False),
])
def test_event_physical_mechanisms_preserve_event_causality_boundary(tmp_path, summary, explicit):
    _, store, workspace_id, _, _ = _workspace(tmp_path)
    for run in store.load(workspace_id)["runs"]:
        path = Path(run["run_dir"]) / "evidence.json"
        evidence = json.loads(path.read_text())
        for item in evidence["items"]:
            if item["title"].startswith("Regional coral condition survey"):
                item["summary"] = summary
        path.write_text(json.dumps(evidence))
    package = assemble_event_investigation(store, workspace_id)
    document = next(item for item in package["mechanism_evidence"]["documents"]
                    if item["title"].startswith("Regional coral condition survey"))
    assert (document["classification"] == "explicit_background_mechanism") is explicit
    assert any(s.startswith("physical_causal_chain:") for s in document["matched_signals"]) is explicit
    assert document["relation_to_event"] == "background_only"
    assert document["event_occurrence_support"] is False
    assert document["event_causality_status"] == "not_established"


def test_cross_workspace_run_metadata_fails_before_writing(tmp_path):
    _, store, workspace_id, _, _ = _workspace(tmp_path)
    workspace = store.load(workspace_id)
    run_dir = Path(workspace["runs"][0]["run_dir"])
    metadata = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    metadata["workspace_id"] = "WS-OTHER"
    (run_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    with pytest.raises(EventInvestigationError, match="ownership mismatch"):
        build_event_investigation(store, workspace_id)
    assert not (store.workspace_dir(workspace_id) / EVENT_FILE).exists()


def test_source_failure_and_unknown_metadata_are_preserved(tmp_path):
    _, store, workspace_id, _, _ = _workspace(tmp_path)
    workspace = store.load(workspace_id)
    news_run = Path(workspace["runs"][0]["run_dir"])
    evidence = json.loads((news_run / "evidence.json").read_text(encoding="utf-8"))
    evidence["items"][3]["url"] = ""
    evidence["items"][3]["news"].pop("publisher")
    (news_run / "evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
    metadata = json.loads((news_run / "metadata.json").read_text(encoding="utf-8"))
    metadata["errors_by_source"] = {"news_wiki": "fixture source timeout"}
    (news_run / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")

    package = assemble_event_investigation(store, workspace_id)
    assert package["event"]["status"] == "partial_completion"
    unknowns = package["source_table"]["unknowns"]
    assert unknowns["publisher_news_evidence_ids"] == ["N4"]
    assert unknowns["url_news_evidence_ids"] == ["N4"]
    assert package["event"]["counts"]["source_failures"] == 1
