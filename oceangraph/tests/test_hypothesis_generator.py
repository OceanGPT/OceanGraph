from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from oceangraph import cli
from oceangraph.claim_ledger import ClaimLedger
from oceangraph.graph_ledger import GraphLedger
from oceangraph.hypothesis_generator import (
    ADJUDICATOR_PROMPT_FILE,
    GENERATOR_PROMPT_FILE,
    HypothesisGeneratorError,
    assess_data_feasibility,
    build_candidate_seeds,
    gate_candidates,
    load_prompt,
    run_hypothesis_generation,
    select_adjudication_input,
    validate_generated_candidates,
    validate_prior_art_assessments,
)
from oceangraph.dataset_catalog import load_catalog
from oceangraph.sources import FixtureEvidenceSource, PAPER_SEARCH, SearchRequest
from oceangraph.workspace import WorkspaceStore, stable_evidence_id


ROOT = Path(__file__).parents[1] / "src" / "oceangraph"
GOAL = "Generate a testable hypothesis linking thermal stress, bleaching severity, and coral recovery."


def _item(raw_id, text, title):
    return {
        "rank": 1,
        "source": "paper_wiki",
        "type": "paper_section",
        "title": title,
        "summary": text,
        "score": 0.93,
        "url": f"https://example.test/{raw_id}",
        "keywords": [],
        "graph_path": [],
        "raw": {"id": raw_id, "text": text},
        "provenance": {"provider": "fixture", "raw_id": raw_id},
        "paper": {"paper_id": raw_id.split("#")[0], "section_id": raw_id},
    }


def _draft(evidence_id, text, *, subject, predicate, object_, variables, region="South China Sea"):
    return {
        "quoted_claim": text,
        "normalized_claim": text,
        "synthesized_claim": None,
        "subject": subject,
        "predicate": predicate,
        "object": object_,
        "polarity": "affirmed",
        "modality": "associated",
        "scope": {
            "population_or_object": "reef-building corals",
            "region": region,
            "time": "summer",
            "depth": "surface reef",
            "variables": variables,
            "conditions": ["marine heatwave exposure"],
        },
        "source_refs": [evidence_id],
    }


def _workspace_with_claims(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(goal=GOAL).name
    first_text = "Elevated sea surface temperature was associated with greater coral bleaching severity."
    second_text = "Greater coral bleaching severity was associated with slower coral recovery."
    items = [
        _item("P1#results", first_text, "Thermal stress and bleaching"),
        _item("P2#results", second_text, "Bleaching and recovery"),
    ]
    run_dir = tmp_path / "runs" / "RUN-HGEN"
    run_dir.mkdir(parents=True)
    (run_dir / "metadata.json").write_text(
        json.dumps(
            {
                "run_id": "RUN-HGEN",
                "workspace_id": workspace_id,
                "branch_id": "main",
                "parent_run_id": None,
                "query": GOAL,
                "command": "search-evidence",
                "status": "success",
                "created_at": "2026-10-14T00:00:00Z",
                "inherited_constraints": {},
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "evidence.json").write_text(
        json.dumps({"schema_version": "2.0", "items": items}), encoding="utf-8"
    )
    store.record_run(workspace_id, run_dir)
    ids = [stable_evidence_id(item) for item in items]
    ledger = ClaimLedger(store)
    ledger.add(
        workspace_id,
        _draft(
            ids[0],
            first_text,
            subject="sea surface temperature",
            predicate="was associated with greater",
            object_="coral bleaching severity",
            variables=["sea_surface_temperature", "coral_bleaching_severity"],
        ),
    )
    ledger.add(
        workspace_id,
        _draft(
            ids[1],
            second_text,
            subject="coral bleaching severity",
            predicate="was associated with slower",
            object_="coral recovery rate",
            variables=["coral_bleaching_severity", "coral_recovery_rate"],
        ),
    )
    GraphLedger(store).build(workspace_id)
    return store, workspace_id, ids


def _seed_context(store, workspace_id):
    return build_candidate_seeds(
        store=store,
        workspace_id=workspace_id,
        goal=GOAL,
        generation_id="HGEN-fixture",
        created_at="2026-10-14T00:00:00Z",
    )


def _candidate(seed):
    return {
        "candidate_key": "candidate-1",
        "statement": "Accumulated thermal stress increases bleaching severity, which slows coral recovery.",
        "generation_path": "graph_derived",
        "source_seed_ids": [seed["seed_id"]],
        "source_evidence_ids": list(seed["evidence_ids"]),
        "unresolved_connection": seed["unresolved_connection"],
        "mechanism_chain": ["thermal stress", "bleaching severity", "recovery impairment"],
        "predictor": "sea surface temperature",
        "outcome": "coral recovery rate",
        "covariates": ["reef depth"],
        "testable_prediction": "Recovery rate decreases after greater thermal stress and bleaching severity.",
        "disconfirmation_condition": "Recovery rate does not decrease across the prespecified thermal-stress contrast.",
        "required_observables": [
            {"name": "sea_surface_temperature", "role": "predictor", "unit": "degree_C", "depth_min_m": 0, "depth_max_m": 0},
            {"name": "coral_recovery_rate", "role": "outcome", "unit": None, "depth_min_m": None, "depth_max_m": None},
        ],
        "minimum_test": "Compare recovery rates across a prespecified thermal-stress contrast with the same reef inclusion rules.",
        "assumptions": ["Bleaching severity is measured before recovery."],
    }


class _FakeResponse:
    def __init__(self, value):
        self.status_code = 200
        self.data = {"choices": [{"message": {"content": json.dumps(value)}}]}


class _FakeLLM:
    def __init__(self, values):
        self.values = list(values)
        self.calls = []
        self.config = SimpleNamespace(
            llm_base_url="https://llm.example.test/v1",
            llm_model="fixture-model",
        )

    def chat_completion(self, messages, **kwargs):
        self.calls.append({"messages": deepcopy(messages), **kwargs})
        return _FakeResponse(self.values.pop(0))


def test_prompts_and_model_schemas_are_versioned_and_minimal():
    jsonschema = pytest.importorskip("jsonschema")
    directory = ROOT / "data" / "hypothesis-generation"
    for prompt, schema in (
        (GENERATOR_PROMPT_FILE, "candidate-generator-output-1.0.schema.json"),
        (ADJUDICATOR_PROMPT_FILE, "prior-art-adjudication-output-1.0.schema.json"),
    ):
        assert load_prompt(prompt).count("{{INPUT_JSON}}") == 1
        value = json.loads((directory / schema).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(value)
    assert "novel" in load_prompt(GENERATOR_PROMPT_FILE)
    assert "exact substring" in load_prompt(ADJUDICATOR_PROMPT_FILE)


def test_claim_graph_produces_stable_evidence_closed_seed(tmp_path):
    store, workspace_id, evidence_ids = _workspace_with_claims(tmp_path)
    first, context = _seed_context(store, workspace_id)
    second, _ = _seed_context(store, workspace_id)
    assert first["seeds"] == second["seeds"]
    assert first["seeds"][0]["generation_path"] == "graph_derived"
    assert set(first["seeds"][0]["evidence_ids"]) == set(evidence_ids)
    assert len(context["claims"]) == 2
    assert context["datasets"]


def test_generator_input_excludes_rejected_claims_scores_secrets_and_paths(tmp_path):
    store, workspace_id, _ = _workspace_with_claims(tmp_path)
    claims = ClaimLedger(store).current_claims(workspace_id)
    claim = next(iter(claims.values()))
    ClaimLedger(store).revise(
        workspace_id,
        claim["claim_id"],
        {"review_status": "rejected"},
        expected_revision=claim["revision"],
    )
    _, context = _seed_context(store, workspace_id)
    rendered = json.dumps(context, sort_keys=True)
    for forbidden in ("api_key", "/tmp/private", "gold_label", "score", "review_status"):
        assert forbidden not in rendered


def test_candidate_validation_rejects_unknown_ids_and_gate_rejects_unfalsifiable(tmp_path):
    store, workspace_id, _ = _workspace_with_claims(tmp_path)
    seeds, context = _seed_context(store, workspace_id)
    value = {"candidates": [_candidate(seeds["seeds"][0])]}
    accepted = validate_generated_candidates(value, context)
    broken = deepcopy(accepted[0])
    broken["predictor"] = ""
    broken["testable_prediction"] = ""
    cards, rejected = gate_candidates([broken], seeds["seeds"], count=3)
    assert cards == []
    assert "not_falsifiable" in rejected[0]["reasons"]

    unknown = deepcopy(value)
    unknown["candidates"][0]["source_evidence_ids"] = ["E-unknown"]
    with pytest.raises(HypothesisGeneratorError, match="unknown Evidence"):
        validate_generated_candidates(unknown, context)


def test_surface_dataset_cannot_cover_100m_observable_and_predictor_only_is_partial():
    catalog = load_catalog()
    result = assess_data_feasibility(
        [
            {"name": "sea_surface_temperature", "role": "predictor", "unit": "degree_C", "depth_min_m": 100, "depth_max_m": 100},
            {"name": "coral_recovery_rate", "role": "outcome", "unit": None, "depth_min_m": None, "depth_max_m": None},
        ],
        catalog,
    )
    assert result["status"] == "unavailable"
    assert set(result["missing"]) == {"sea_surface_temperature", "coral_recovery_rate"}

    partial = assess_data_feasibility(
        [
            {"name": "sea_surface_temperature", "role": "predictor", "unit": "degree_C", "depth_min_m": 0, "depth_max_m": 0},
            {"name": "coral_recovery_rate", "role": "outcome", "unit": None, "depth_min_m": None, "depth_max_m": None},
        ],
        catalog,
    )
    assert partial["status"] == "partial"
    assert partial["missing"] == ["coral_recovery_rate"]


def test_model_suggested_without_traceable_seed_stays_speculative():
    candidate = _candidate(
        {"seed_id": "HS-deadbeefdeadbeefdead", "evidence_ids": [], "unresolved_connection": ""}
    )
    candidate.update(
        generation_path="model_suggested",
        source_seed_ids=[],
        source_evidence_ids=[],
        unresolved_connection="",
    )
    cards, rejected = gate_candidates([candidate], [], count=3)
    assert not rejected
    assert cards[0]["preliminary_status"] == "speculative"


def test_invalid_prior_art_quote_and_candidate_document_pair_fail_closed():
    candidates = [
        {
            **_candidate({"seed_id": "HS-deadbeefdeadbeefdead", "evidence_ids": ["E-a", "E-b"], "unresolved_connection": "gap"}),
            "preliminary_status": "eligible",
        }
    ]
    documents = [
        {
            "document_id": "DOC-1",
            "title": "Prior work",
            "doi_or_url": "https://example.test/prior",
            "candidate_keys": ["candidate-1"],
            "evidence": [{"evidence_id": "E-prior", "locator": "results", "text": "Thermal stress predicted bleaching."}],
        }
    ]
    model_input = select_adjudication_input(candidates, documents)
    invalid = {
        "assessments": [
            {
                "candidate_key": "candidate-1",
                "document_id": "DOC-1",
                "overlap_type": "background",
                "matched_dimensions": ["research_object"],
                "differing_dimensions": ["relationship"],
                "evidence_quotes": [{"evidence_id": "E-prior", "quote": "invented"}],
                "rationale": "Background only.",
            }
        ]
    }
    accepted, rejected = validate_prior_art_assessments(invalid, model_input)
    assert accepted == []
    assert rejected[0]["reason"] == "quote_not_exact"


def test_full_fake_model_run_builds_recommended_card_and_valid_artifacts(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    store, workspace_id, _ = _workspace_with_claims(tmp_path)
    seeds, _ = _seed_context(store, workspace_id)
    candidate = _candidate(seeds["seeds"][0])
    source = FixtureEvidenceSource(
        {
            "papers": [
                {
                    "id": "PRIOR#background",
                    "title": "Background thermal-stress study",
                    "text": "Marine heatwaves expose reefs to accumulated thermal stress.",
                }
            ]
        }
    )
    preview = source.search(SearchRequest(query=candidate["statement"], kind=PAPER_SEARCH, top_k=5))
    from oceangraph.hypothesis_generator import collect_prior_art_documents

    documents = collect_prior_art_documents(
        [({"candidate_key": "candidate-1"}, preview)]
    )
    document = documents[0]
    unit = document["evidence"][0]
    adjudication = {
        "assessments": [
            {
                "candidate_key": "candidate-1",
                "document_id": document["document_id"],
                "overlap_type": "background",
                "matched_dimensions": ["research_object"],
                "differing_dimensions": ["relationship", "method"],
                "evidence_quotes": [{"evidence_id": unit["evidence_id"], "quote": unit["text"]}],
                "rationale": "The paper provides background thermal-stress context only.",
            }
        ]
    }
    fake = _FakeLLM([{"candidates": [candidate]}, adjudication])
    package, output = run_hypothesis_generation(
        store=store,
        source=source,
        workspace_id=workspace_id,
        goal=GOAL,
        mode="standard",
        llm_client=fake,
        generation_id="HGEN-runtime",
        created_at="2026-10-14T00:00:00Z",
    )
    cards = package["cards"]
    assert cards["status"] == "success"
    assert cards["cards"][0]["status"] == "recommended"
    assert cards["cards"][0]["assessments"]["data_feasibility"]["status"] == "partial"
    assert cards["counts"]["model_calls"] == 2
    assert cards["counts"]["api_requests"] == 0
    assert len(fake.calls) == 2
    for key, filename in (
        ("seeds", "hypothesis-candidate-seeds-1.0.schema.json"),
        ("cards", "hypothesis-cards-1.0.schema.json"),
        ("grounding", "hypothesis-grounding-summary-1.0.schema.json"),
    ):
        schema = json.loads((ROOT / "schema" / filename).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(package[key])
    assert {path.name for path in output.iterdir()} == {
        "hypothesis-candidate-seeds.json",
        "hypothesis-cards.json",
        "hypothesis-grounding-summary.json",
        "report-hypotheses.md",
        "llm",
    }


def test_no_model_fallback_saves_seeds_without_claiming_cards(tmp_path):
    store, workspace_id, _ = _workspace_with_claims(tmp_path)
    package, output = run_hypothesis_generation(
        store=store,
        source=FixtureEvidenceSource({"papers": []}),
        workspace_id=workspace_id,
        goal=GOAL,
        llm_client=None,
        generation_id="HGEN-fallback",
        created_at="2026-10-14T00:00:00Z",
    )
    assert package["seeds"]["seeds"]
    assert package["cards"]["status"] == "partial_completion"
    assert package["cards"]["cards"] == []
    assert package["cards"]["counts"]["model_calls"] == 0
    assert package["cards"]["counts"]["source_requests"] == 0
    assert (output / "report-hypotheses.md").is_file()


def test_empty_workspace_is_insufficient_evidence_without_calls(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(goal=GOAL).name
    source = FixtureEvidenceSource({"papers": []})
    package, _ = run_hypothesis_generation(
        store=store,
        source=source,
        workspace_id=workspace_id,
        goal=GOAL,
        llm_client=None,
        generation_id="HGEN-empty",
        created_at="2026-10-14T00:00:00Z",
    )
    assert package["cards"]["status"] == "insufficient_evidence"
    assert package["cards"]["counts"]["source_requests"] == 0


def test_unified_ask_selects_generator_and_writes_task_result_offline(tmp_path, capsys):
    store, workspace_id, _ = _workspace_with_claims(tmp_path)
    code = cli.main(
        [
            "--offline",
            "--workspaces-dir",
            str(store.root),
            "ask",
            "基于当前工作区生成三个可检验假设",
            "--workspace-id",
            workspace_id,
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["result"]["workflow_id"] == "ocean-hypothesis-generator"
    assert payload["result"]["status"] == "partial"
    assert payload["result"]["summary"]["seeds"] >= 1
    assert payload["result"]["budget"] == {"api_requests_used": 0, "model_calls_used": 0}
    task_result = (
        store.workspace_dir(workspace_id)
        / "simple-tasks"
        / payload["result"]["orchestration_id"]
        / "task-result.json"
    )
    assert task_result.is_file()


def test_direct_skill_cli_runs_offline_fallback(tmp_path, capsys):
    store, workspace_id, _ = _workspace_with_claims(tmp_path)
    code = cli.main(
        [
            "--offline",
            "--workspaces-dir",
            str(store.root),
            "skill",
            "run",
            "ocean-hypothesis-generator",
            "--workspace-id",
            workspace_id,
            "--goal",
            GOAL,
        ]
    )
    output = capsys.readouterr().out
    assert code == 1
    assert "Status: partial_completion" in output
    assert "Source request(s): 0" in output
    assert "Client-side model call(s): 0" in output
