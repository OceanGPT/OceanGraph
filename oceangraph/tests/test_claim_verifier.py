import json
from pathlib import Path

import pytest

from oceangraph.claim_verifier import (
    ADJUDICATOR_PROMPT_FILE,
    DECOMPOSER_PROMPT_FILE,
    ClaimVerifierError,
    adjudicator_input,
    assemble_package,
    deterministic_verdict,
    fallback_decomposition,
    load_prompt,
    run_claim_verification,
    validate_assessments,
)
from oceangraph.cli import main
from oceangraph.config import load_config
from oceangraph.sources import FixtureEvidenceSource
from oceangraph.workspace import WorkspaceStore


FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "claim_verifier_v1.json").read_text(encoding="utf-8"))


def _package(evidence=None, assessments=None, model_used=True):
    return assemble_package(
        workspace_id="WS-fixture",
        claim_text=FIXTURE["claim"],
        claim_id=None,
        mode="standard",
        decomposition=FIXTURE["decomposition"],
        evidence=evidence if evidence is not None else FIXTURE["evidence"],
        adjudication=assessments if assessments is not None else FIXTURE["assessments"],
        verification_id="CV-fixture",
        created_at="2026-10-13T00:00:00Z",
        request_records=[],
        model_used=model_used,
    )


def test_prompts_are_versioned_and_have_one_bounded_input_slot():
    for filename in (DECOMPOSER_PROMPT_FILE, ADJUDICATOR_PROMPT_FILE):
        prompt = load_prompt(filename)
        assert prompt.count("{{INPUT_JSON}}") == 1
        assert "final verdict" in prompt


def test_decomposition_schema_v11_is_strict_for_structured_output():
    schema_path = Path(__file__).parents[1] / "src" / "oceangraph" / "data" / "claim-verification" / "claim-decomposition-output-1.1.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    scope = schema["properties"]["scope"]
    assert scope["additionalProperties"] is False
    assert set(scope["required"]) == {"population_or_object", "region", "time", "depth", "variables", "conditions"}
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(FIXTURE["decomposition"], schema)


def test_standard_fixture_distinguishes_four_relations_and_derives_mixed():
    package = _package()
    assert [row["relation"] for row in package["matrix"]["items"]] == ["supports", "qualifies", "contradicts", "related_only"]
    assert package["result"]["verdict"] == "mixed"


@pytest.mark.parametrize(
    ("relations", "expected"),
    [
        (["supports", "qualifies"], "supported_with_limits"),
        (["related_only"], "insufficient"),
        (["contradicts"], "not_supported_by_current_evidence"),
    ],
)
def test_verdict_table(relations, expected):
    rows = [{"document_id": f"DOC-{i}", "relation": relation} for i, relation in enumerate(relations)]
    assert deterministic_verdict(rows) == expected


def test_invalid_quote_unknown_id_and_duplicate_fail_closed():
    assessments = {"assessments": [
        {**FIXTURE["assessments"]["assessments"][0], "quote": "invented"},
        {**FIXTURE["assessments"]["assessments"][1], "evidence_id": "E-unknown"},
        FIXTURE["assessments"]["assessments"][3],
        FIXTURE["assessments"]["assessments"][3],
    ]}
    accepted, rejected = validate_assessments(assessments, FIXTURE["evidence"])
    assert [item["evidence_id"] for item in accepted] == ["E-topic"]
    assert {item["reason"] for item in rejected} == {"quote_not_exact", "unknown_evidence_id", "duplicate_assessment"}


def test_model_input_excludes_rank_score_and_verdict():
    evidence = [dict(FIXTURE["evidence"][0], rank=1, score=0.99, gold_label="supports")]
    rendered = json.dumps(adjudicator_input(FIXTURE["decomposition"], evidence), sort_keys=True)
    assert '"rank"' not in rendered
    assert '"score"' not in rendered
    assert "gold_label" not in rendered
    assert '"verdict"' not in rendered


def test_product_artifacts_validate_against_packaged_schemas():
    jsonschema = pytest.importorskip("jsonschema")
    package = _package()
    schema_root = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"
    for key, filename in (
        ("plan", "claim-verification-plan-1.0.schema.json"),
        ("matrix", "claim-evidence-matrix-1.0.schema.json"),
        ("result", "claim-verification-1.0.schema.json"),
    ):
        schema = json.loads((schema_root / filename).read_text(encoding="utf-8"))
        jsonschema.validate(package[key], schema)


def test_retrieval_only_runtime_writes_new_run_and_is_partial(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    store.create(goal="Verify a claim", workspace_id="WS-fixture")
    source = FixtureEvidenceSource({"papers": [{"id": "p1", "title": "Paper", "text": "A relevant section."}]})
    package, output = run_claim_verification(
        store=store,
        source=source,
        workspace_id="WS-fixture",
        claim_text=FIXTURE["claim"],
        mode="standard",
        llm_client=None,
        verification_id="CV-runtime",
        created_at="2026-10-13T00:00:00Z",
    )
    assert package["result"]["status"] == "partial_completion"
    assert package["result"]["verdict"] == "insufficient"
    assert [request["role"] for request in package["plan"]["requests"]] == ["support", "conflict", "condition"]
    assert sorted(path.name for path in output.iterdir()) == ["claim-evidence-matrix.json", "claim-verification-plan.json", "claim-verification.json", "report-claim-verification.md"]
    with pytest.raises(ClaimVerifierError, match="overwrite"):
        run_claim_verification(store=store, source=source, workspace_id="WS-fixture", claim_text=FIXTURE["claim"], mode="standard", verification_id="CV-runtime", created_at="2026-10-13T00:00:00Z")


def test_fallback_has_exactly_three_stable_query_roles():
    value = fallback_decomposition(FIXTURE["claim"])
    assert [item["role"] for item in value["queries"]] == ["support", "conflict", "condition"]


def test_cli_runs_retrieval_only_without_network_or_model(tmp_path, capsys):
    workspaces = tmp_path / "workspaces"
    WorkspaceStore(workspaces).create(goal="Verify", workspace_id="WS-cli")
    rc = main([
        "--offline", "--workspaces-dir", str(workspaces),
        "skill", "run", "ocean-claim-verifier",
        "--workspace-id", "WS-cli", "--claim", FIXTURE["claim"],
        "--workflow-mode", "standard",
    ])
    assert rc == 1
    output = capsys.readouterr().out
    assert "Status: partial_completion" in output
    assert "Verdict: insufficient" in output
    assert "Source request(s): 3" in output
    assert "Client-side model call(s): 0" in output
