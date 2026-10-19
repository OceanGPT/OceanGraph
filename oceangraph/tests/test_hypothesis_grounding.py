from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from oceangraph.hypothesis_grounding import (
    ADJUDICATOR_PROMPT_FILE,
    DECOMPOSER_PROMPT_FILE,
    HypothesisGroundingError,
    aggregate_risk,
    assemble_grounding,
    build_query_plan,
    load_prompt,
    run_hypothesis_grounding,
    select_adjudication_input,
    validate_assessments,
)
from oceangraph import cli
from oceangraph.sources import FixtureEvidenceSource
from oceangraph.skill_router import route_request
from oceangraph.workspace import WorkspaceStore


ROOT = Path(__file__).parents[1] / "src" / "oceangraph"
IDEA = "Test whether thermal-stress memory improves coral bleaching forecasts in the South China Sea using graph-guided models."
STRUCTURE = {
    "normalized_idea": IDEA,
    "research_object": "coral bleaching forecasts",
    "relationship": "thermal-stress memory improves forecast skill",
    "mechanism": ["thermal-stress memory"],
    "data": ["satellite thermal stress and bleaching observations"],
    "method": ["graph-guided forecasting model"],
    "region": ["South China Sea"],
    "time": [],
    "expected_contribution": ["improved out-of-region forecast skill"],
}


def _documents():
    specs = [
        ("DOC-exact", "Exact precedent", "The study used thermal-stress memory and a graph-guided forecasting model for coral bleaching forecasts in the South China Sea."),
        ("DOC-region", "Other region", "Thermal-stress memory improved coral bleaching forecasts on the Great Barrier Reef."),
        ("DOC-method", "Different method", "Thermal-stress memory improved coral bleaching forecasts using a generalized additive model."),
        ("DOC-problem", "Different problem", "A graph-guided forecasting model predicted harmful algal blooms from nutrient observations."),
        ("DOC-background", "Background", "Marine heatwaves expose coral reefs to accumulated thermal stress."),
        ("DOC-weak", "Weak", "Graph methods are used in several areas of ocean science."),
    ]
    return [
        {
            "document_id": document_id,
            "title": title,
            "year": 2024,
            "doi_or_url": f"https://example.test/{document_id}",
            "query_ids": ["Q-0001"],
            "query_roles": ["direct_precedent"],
            "evidence": [
                {
                    "evidence_id": f"E-{index}",
                    "locator": f"{document_id}#results",
                    "text": text,
                }
            ],
        }
        for index, (document_id, title, text) in enumerate(specs, start=1)
    ]


def _adjudication():
    docs = _documents()
    quote = lambda index: docs[index - 1]["evidence"][0]["text"]
    return {
        "assessments": [
            {"document_id": "DOC-exact", "overlap_type": "exact_direct", "matched_dimensions": ["research_object", "relationship", "mechanism", "method", "region"], "differing_dimensions": [], "evidence_quotes": [{"evidence_id": "E-1", "quote": quote(1)}], "rationale": "Directly matches the core problem and implementation."},
            {"document_id": "DOC-region", "overlap_type": "partial_component", "matched_dimensions": ["research_object", "relationship", "mechanism"], "differing_dimensions": ["region", "method"], "evidence_quotes": [{"evidence_id": "E-2", "quote": quote(2)}], "rationale": "Same problem in a different region."},
            {"document_id": "DOC-method", "overlap_type": "same_problem_different_method", "matched_dimensions": ["research_object", "relationship", "mechanism"], "differing_dimensions": ["method"], "evidence_quotes": [{"evidence_id": "E-3", "quote": quote(3)}], "rationale": "Same problem with a different model."},
            {"document_id": "DOC-problem", "overlap_type": "same_method_different_problem", "matched_dimensions": ["method"], "differing_dimensions": ["research_object", "relationship", "data"], "evidence_quotes": [{"evidence_id": "E-4", "quote": quote(4)}], "rationale": "Same method for a different target."},
            {"document_id": "DOC-background", "overlap_type": "background", "matched_dimensions": ["research_object"], "differing_dimensions": ["relationship", "method"], "evidence_quotes": [{"evidence_id": "E-5", "quote": quote(5)}], "rationale": "Background context only."},
            {"document_id": "DOC-weak", "overlap_type": "weakly_related", "matched_dimensions": ["method"], "differing_dimensions": ["research_object", "relationship"], "evidence_quotes": [{"evidence_id": "E-6", "quote": quote(6)}], "rationale": "Only broad method overlap."},
        ]
    }


def _queries():
    queries = build_query_plan(STRUCTURE, mode="full")
    for query in queries:
        query.update({"status": "success", "provider": "fixture", "http_status": None, "error_code": None})
    return queries


def _package(documents=None, adjudication=None, model_used=True):
    return assemble_grounding(
        workspace_id="WS-fixture",
        idea_text=IDEA,
        mode="full",
        structure=STRUCTURE,
        queries=_queries(),
        documents=_documents() if documents is None else documents,
        adjudication=_adjudication() if adjudication is None else adjudication,
        grounding_id="HG-fixture",
        created_at="2026-10-14T00:00:00Z",
        structure_source="model" if model_used else "deterministic_fallback",
        model_used=model_used,
    )


def test_prompts_and_model_output_schemas_are_minimal_and_versioned():
    jsonschema = pytest.importorskip("jsonschema")
    directory = ROOT / "data" / "hypothesis-grounding"
    for prompt_name, schema_name in (
        (DECOMPOSER_PROMPT_FILE, "idea-decomposition-output-1.0.schema.json"),
        (ADJUDICATOR_PROMPT_FILE, "overlap-adjudication-output-1.0.schema.json"),
    ):
        assert load_prompt(prompt_name).count("{{INPUT_JSON}}") == 1
        schema = json.loads((directory / schema_name).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
    rendered = load_prompt(ADJUDICATOR_PROMPT_FILE)
    assert "retrieval rank" in rendered
    assert "overall threat" in rendered


@pytest.mark.parametrize(("mode", "budget"), [("flash", 3), ("standard", 6), ("full", 8)])
def test_query_plan_maps_every_nonempty_dimension_and_respects_mode_budget(mode, budget):
    queries = build_query_plan(STRUCTURE, mode=mode)
    covered = {dimension for query in queries for dimension in query["dimensions"]}
    expected = {name for name, value in STRUCTURE.items() if name != "normalized_idea" and value}
    assert covered >= expected
    assert len(queries[:budget]) <= budget
    assert [query["query_id"] for query in queries] == [f"Q-{index:04d}" for index in range(1, len(queries) + 1)]


def test_six_prior_work_patterns_remain_distinct_and_exact_is_critical():
    package = _package()
    assert [row["overlap_type"] for row in package["matrix"]["documents"]] == [
        "exact_direct",
        "partial_component",
        "same_problem_different_method",
        "same_method_different_problem",
        "background",
        "weakly_related",
    ]
    assert package["matrix"]["threat_level"] == "critical"
    assert package["matrix"]["conclusion"] == "direct_precedent_found"


def test_risk_table_is_code_derived_and_conservative():
    package = _package()
    rows = package["matrix"]["documents"]
    assert aggregate_risk(rows[1:], model_used=True, failed_queries=False) == ("high", "overlap_risk_found")
    assert aggregate_risk(rows[-2:], model_used=True, failed_queries=False) == ("low", "no_direct_precedent_found_within_scope")
    assert aggregate_risk(rows, model_used=False, failed_queries=False) == ("indeterminate", "indeterminate")
    assert aggregate_risk(rows, model_used=True, failed_queries=True) == ("indeterminate", "indeterminate")


@pytest.mark.parametrize(
    "mutator,reason",
    [
        (lambda value: value["assessments"][0].update(document_id="DOC-unknown"), "unknown_document_id"),
        (lambda value: value["assessments"].append(deepcopy(value["assessments"][0])), "duplicate_assessment"),
        (lambda value: value["assessments"][0]["evidence_quotes"][0].update(quote="invented"), "quote_not_exact"),
        (lambda value: value["assessments"][0]["matched_dimensions"].append("novelty"), "invalid_dimensions"),
        (lambda value: value["assessments"][0].update(matched_dimensions=["method"]), "inconsistent_exact_direct"),
    ],
)
def test_invalid_assessments_fail_closed(mutator, reason):
    value = deepcopy(_adjudication())
    mutator(value)
    adjudication_input, _ = select_adjudication_input(STRUCTURE, _documents())
    _, rejected = validate_assessments(value, adjudication_input)
    assert reason in {item["reason"] for item in rejected}


def test_model_input_excludes_rank_score_labels_secrets_and_paths():
    documents = _documents()
    documents[0].update(rank=1, score=0.99, gold_label="exact_direct", api_key="secret", path="/tmp/private")
    model_input, _ = select_adjudication_input(STRUCTURE, documents)
    rendered = json.dumps(model_input, sort_keys=True)
    for forbidden in ("rank", "score", "gold_label", "api_key", "/tmp/private", "threat_level"):
        assert forbidden not in rendered


def test_artifacts_validate_and_report_is_rebuilt_from_json():
    jsonschema = pytest.importorskip("jsonschema")
    package = _package()
    for key, filename in (
        ("idea", "idea-structure-1.0.schema.json"),
        ("matrix", "prior-art-matrix-1.0.schema.json"),
    ):
        schema = json.loads((ROOT / "schema" / filename).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(package[key])


def test_retrieval_only_fallback_is_partial_and_indeterminate(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(goal="Check prior work").name
    source = FixtureEvidenceSource(
        {"papers": [{"id": "p1", "title": "Candidate prior work", "text": "A candidate paper passage."}]}
    )
    package, output = run_hypothesis_grounding(
        store=store,
        source=source,
        workspace_id=workspace_id,
        idea_text=IDEA,
        mode="standard",
        llm_client=None,
        grounding_id="HG-runtime",
        created_at="2026-10-14T00:00:00Z",
    )
    matrix = package["matrix"]
    assert matrix["status"] == "partial_completion"
    assert matrix["threat_level"] == "indeterminate"
    assert matrix["conclusion"] == "indeterminate"
    assert matrix["counts"]["api_requests"] <= 6
    assert {path.name for path in output.iterdir()} == {
        "idea-structure.json",
        "prior-art-matrix.json",
        "report-hypothesis-grounding.md",
    }
    with pytest.raises(HypothesisGroundingError, match="overwrite"):
        run_hypothesis_grounding(
            store=store,
            source=source,
            workspace_id=workspace_id,
            idea_text=IDEA,
            grounding_id="HG-runtime",
            created_at="2026-10-14T00:00:00Z",
        )


def test_unified_ask_routes_grounding_and_writes_unified_result_offline(tmp_path, capsys):
    workspaces = tmp_path / "workspaces"
    code = cli.main(
        [
            "--offline",
            "--workspaces-dir",
            str(workspaces),
            "ask",
            "给这个珊瑚白化研究想法做 prior art 和 hypothesis grounding",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["result"]["workflow_id"] == "ocean-hypothesis-grounding"
    assert payload["result"]["status"] == "partial"
    assert payload["result"]["summary"]["threat_level"] == "indeterminate"
    assert payload["result"]["budget"]["model_calls_used"] == 0
    workspace = workspaces / payload["result"]["workspace_id"]
    assert Path(payload["result"]["artifacts"][0]).is_file()
    task_result = workspace / "simple-tasks" / payload["result"]["orchestration_id"] / "task-result.json"
    assert task_result.is_file()


def test_direct_skill_cli_runs_grounding_retrieval_only_offline(tmp_path, capsys):
    workspaces = tmp_path / "workspaces"
    workspace_id = WorkspaceStore(workspaces).create(goal="Check idea").name
    code = cli.main(
        [
            "--offline",
            "--workspaces-dir",
            str(workspaces),
            "skill",
            "run",
            "ocean-hypothesis-grounding",
            "--workspace-id",
            workspace_id,
            "--idea",
            IDEA,
        ]
    )
    output = capsys.readouterr().out
    assert code == 1
    assert "Status: partial_completion" in output
    assert "Threat: indeterminate" in output
    assert "Client-side model call(s): 0" in output


def test_router_distinguishes_prior_art_check_from_hypothesis_generation():
    grounding = route_request("判断这个珊瑚白化研究假设是否已有先例并做查重")
    generation = route_request("基于珊瑚白化证据生成可检验假设")
    assert grounding["selected_skill"]["skill_id"] == "ocean-hypothesis-grounding"
    assert generation["selected_skill"]["skill_id"] == "ocean-hypothesis-generator"
