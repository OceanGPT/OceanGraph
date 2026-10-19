import json
from pathlib import Path

import pytest

from oceangraph import cli
from oceangraph.evidence import normalize_evidence
from oceangraph.planning import ResearchPlanStore
from oceangraph.retrieval import RetrievalController
from oceangraph.trend_report import (
    ANALYSIS_REF_FILE,
    PHASE_MAP_FILE,
    TREND_LAYERS_FILE,
    TREND_REPORT_FILE,
    TREND_REPORT_FILES,
    TrendReportError,
    assemble_trend_report,
    build_trend_report,
    render_trend_report,
    validate_trend_analysis,
    validate_trend_report_package,
)
from oceangraph.workspace import WorkspaceStore


DATA = Path(__file__).parents[1] / "src" / "oceangraph" / "data" / "offline"
FIXTURE = DATA / "trend-report-multirun-v1.json"
SUCCESS_ANALYSIS = DATA / "trend-analysis-success-v1.json"
INSUFFICIENT_ANALYSIS = DATA / "trend-analysis-insufficient-v1.json"
SCHEMA_DIR = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"


def _workspace(tmp_path):
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    workspaces, runs = tmp_path / "workspaces", tmp_path / "runs"
    store = WorkspaceStore(workspaces)
    workspace_id = store.create(goal=fixture["goal"], workspace_id="WS-TREND-TEST").name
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
            "created_at": f"2026-10-11T00:00:0{index}Z", "action_id": f"QA-000{index}",
        }
        (run_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
        (run_dir / "evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
        store.record_run(workspace_id, run_dir)
        parent = run["run_id"]
    ledger = store.read_evidence_ledger(workspace_id)
    reject = next(key for key, value in ledger["items"].items() if value["title"] == "Rejected retrieval distractor")
    pin = next(key for key, value in ledger["items"].items() if value["title"] == "Drone mapping of marine heatwave impacts")
    store.set_evidence_state(workspace_id, reject, state="rejected")
    store.set_evidence_state(workspace_id, pin, state="pinned")
    return store, workspace_id, workspaces, runs


def test_three_layers_without_analysis_are_deduplicated_and_partial(tmp_path):
    store, workspace_id, _, _ = _workspace(tmp_path)
    first = assemble_trend_report(store, workspace_id)
    second = assemble_trend_report(store, workspace_id)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    layers, phases = first["trend_layers"], first["phase_map"]
    assert layers["status"] == "partial_completion"
    assert layers["research_evolution"]["status"] == "assessed"
    assert layers["recent_public_signals"]["status"] == "assessed"
    assert layers["observation_trend"]["status"] == "not_assessed"
    assert all(layers["observation_trend"][key] is None for key in ("direction", "slope", "confidence_interval", "p_value"))
    assert phases["counts"] == {
        "documents": 6, "known_publication_year_documents": 5,
        "unknown_publication_year_documents": 1, "sections": 7,
        "phases": 2, "rejected_records_excluded": 1,
    }
    assert phases["phases"][1]["boundary_basis"] == "publication_year_gap=9"
    assert len(phases["phases"][1]["representative_documents"]) == 2
    assert phases["phases"][1]["representative_documents"][0]["selection_basis"]["pinned"] is True
    candidates = {item["term"]: item["document_support"] for item in phases["retrieved_emerging_term_candidates"]}
    assert candidates["drone mapping"] == 2
    weak = {item["term"] for item in phases["weak_single_document_signals"]}
    assert {"environmental dna", "marine heatwave", "reef survey"} <= weak
    early = next(item for item in phases["documents"] if item["paper_id"] == "paper-early")
    assert early["publication_year"] == 2001
    assert early["study_periods"][0]["start_year"] == 1985
    assert early["section_count"] == 2
    news = layers["recent_public_signals"]
    assert news["counts"] == {"records": 3, "occurrences": 4, "event_groups": 2}
    assert {item["time_status"] for item in news["records"]} == {"event_dated", "publication_only"}
    duplicate = next(item for item in news["records"] if item["title"] == "Heat stress observed at northern reef sites")
    assert len(duplicate["evidence_ids"]) == 2
    assert len(duplicate["occurrences"]) == 2


def test_success_analysis_is_hashed_and_enables_success(tmp_path):
    store, workspace_id, _, _ = _workspace(tmp_path)
    package = assemble_trend_report(store, workspace_id, analysis_artifact=SUCCESS_ANALYSIS)
    layers, ref = package["trend_layers"], package["analysis_ref"]
    assert layers["status"] == "success"
    assert layers["observation_trend"]["status"] == "assessed"
    assert layers["observation_trend"]["direction"] == "increasing"
    assert layers["observation_trend"]["slope"] == 0.031
    assert layers["observation_trend"]["method"]["name"] == "ordinary_least_squares"
    assert ref["status"] == "validated"
    assert len(ref["input_sha256"]) == 64
    report = render_trend_report(package)
    validate_trend_report_package(package, report=report)
    assert "[A-TEMP-001]" in report


def test_invalid_analysis_fails_before_write_and_insufficient_stays_unassessed(tmp_path):
    store, workspace_id, _, _ = _workspace(tmp_path)
    invalid = tmp_path / "invalid.json"
    value = json.loads(SUCCESS_ANALYSIS.read_text(encoding="utf-8"))
    value["sample"]["valid"] = 1
    invalid.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(TrendReportError, match="valid > 1"):
        build_trend_report(store, workspace_id, analysis_artifact=invalid)
    assert not any((store.workspace_dir(workspace_id) / name).exists() for name in TREND_REPORT_FILES)
    package = assemble_trend_report(store, workspace_id, analysis_artifact=INSUFFICIENT_ANALYSIS)
    assert package["trend_layers"]["observation_trend"]["status"] == "not_assessed"
    assert package["analysis_ref"]["status"] == "not_assessed"
    assert package["analysis_ref"]["summary"]["result"] is None


def test_build_registers_all_artifacts_and_refuses_overwrite(tmp_path):
    store, workspace_id, _, _ = _workspace(tmp_path)
    package = build_trend_report(store, workspace_id)
    root = store.workspace_dir(workspace_id)
    assert package["trend_layers"]["status"] == "partial_completion"
    assert all((root / name).exists() for name in TREND_REPORT_FILES)
    artifacts = store.load(workspace_id)["artifacts"]
    assert artifacts["trend_layers"] == TREND_LAYERS_FILE
    assert artifacts["ocean_trend_report"] == TREND_REPORT_FILE
    with pytest.raises(TrendReportError, match="Refusing to overwrite"):
        build_trend_report(store, workspace_id)


def test_all_schemas_are_valid_and_accept_outputs(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    store, workspace_id, _, _ = _workspace(tmp_path)
    package = assemble_trend_report(store, workspace_id, analysis_artifact=SUCCESS_ANALYSIS)
    pairs = {
        "trend-layers-1.0.schema.json": package["trend_layers"],
        "phase-map-1.0.schema.json": package["phase_map"],
        "analysis-ref-1.0.schema.json": package["analysis_ref"],
        "trend-analysis-1.0.schema.json": validate_trend_analysis(json.loads(SUCCESS_ANALYSIS.read_text(encoding="utf-8"))),
    }
    for name, instance in pairs.items():
        schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(instance)


def test_offline_cli_uses_no_source_or_model_calls(tmp_path, capsys):
    _, workspace_id, workspaces, runs = _workspace(tmp_path)
    code = cli.main([
        "--offline", "--workspaces-dir", str(workspaces), "--runs-dir", str(runs),
        "skill", "run", "ocean-trend-report", "--workspace-id", workspace_id,
    ])
    output = capsys.readouterr().out
    assert code == 1
    assert "Status: partial_completion" in output
    assert "Observation trend: not_assessed" in output
    assert "Source request(s): 0" in output
    assert "Network request: no" in output
    assert "Client-side model call: no" in output
    assert (workspaces / workspace_id / TREND_REPORT_FILE).exists()


def test_cross_workspace_metadata_and_broken_reference_fail(tmp_path):
    store, workspace_id, _, _ = _workspace(tmp_path)
    workspace = store.load(workspace_id)
    run_dir = Path(workspace["runs"][0]["run_dir"])
    metadata = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    metadata["workspace_id"] = "WS-OTHER"
    (run_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    with pytest.raises(TrendReportError, match="ownership mismatch"):
        assemble_trend_report(store, workspace_id)

    store2, workspace_id2, _, _ = _workspace(tmp_path / "second")
    package = assemble_trend_report(store2, workspace_id2)
    package["phase_map"]["phases"][0]["document_ids"].append("DOC-00000000000000000000")
    with pytest.raises(TrendReportError, match="missing document"):
        validate_trend_report_package(package)
