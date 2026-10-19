import json
from pathlib import Path
import shutil

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from oceangraph import cli
from oceangraph.claim_ledger import ClaimLedger, ClaimLedgerError
from oceangraph.document_ingest import DocumentIngestor
from oceangraph.resource_bundle import (
    _content_inventory,
    export_workspace_resource,
    render_research_brief_data,
    validate_resource_bundle,
)
from oceangraph.workspace import WorkspaceStore, stable_evidence_id


FIXTURES = Path(__file__).parent / "fixtures"


def _item(raw_id, summary, *, title="Pteropod response study"):
    return {
        "rank": 1,
        "source": "paper_wiki",
        "type": "paper_section",
        "title": title,
        "summary": summary,
        "score": 0.91,
        "url": f"https://example.test/{raw_id}",
        "keywords": ["pteropod", "pH"],
        "graph_path": [],
        "raw": {"id": raw_id, "text": summary},
        "provenance": {"provider": "fixture", "raw_id": raw_id},
        "paper": {"paper_id": raw_id.split("#")[0], "section_id": raw_id},
    }


def _workspace_with_evidence(tmp_path, *, two=False):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(goal="How does lower pH affect pteropods?").name
    first_text = "Calcification was lower under reduced pH in adult pteropods."
    items = [_item("P1#results", first_text)]
    if two:
        items.append(
            _item(
                "P2#results",
                "Calcification was lower under reduced pH in adult pteropods.",
                title="Independent pteropod experiment",
            )
        )
    run_dir = tmp_path / "runs" / "RUN-CLAIM"
    run_dir.mkdir(parents=True)
    metadata = {
        "run_id": "RUN-CLAIM",
        "workspace_id": workspace_id,
        "branch_id": "main",
        "parent_run_id": None,
        "query": "lower pH pteropod calcification",
        "command": "search-evidence",
        "status": "success",
        "created_at": "2026-10-12T00:00:00Z",
        "inherited_constraints": {},
    }
    (run_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    (run_dir / "evidence.json").write_text(
        json.dumps({"schema_version": "2.0", "items": items}), encoding="utf-8"
    )
    store.record_run(workspace_id, run_dir)
    return store, workspace_id, items


def _draft(source, *, region="North Pacific", quote=None):
    return {
        "quoted_claim": quote
        or "Calcification was lower under reduced pH in adult pteropods.",
        "normalized_claim": (
            "Reduced pH was associated with lower adult pteropod calcification."
        ),
        "synthesized_claim": None,
        "subject": "reduced pH",
        "predicate": "was associated with lower",
        "object": "adult pteropod calcification",
        "polarity": "affirmed",
        "modality": "associated",
        "scope": {
            "population_or_object": "adult pteropods",
            "region": region,
            "time": "",
            "depth": "surface mesocosm",
            "variables": ["pH", "calcification"],
            "conditions": ["controlled exposure"],
        },
        "source_refs": [source],
    }


def test_api_claim_is_source_grounded_idempotent_and_schema_valid(tmp_path):
    store, workspace_id, items = _workspace_with_evidence(tmp_path)
    evidence_id = stable_evidence_id(items[0])
    ledger = ClaimLedger(store)
    first = ledger.add(workspace_id, _draft(evidence_id))
    duplicate = ledger.add(workspace_id, _draft(evidence_id))

    assert first["action"] == "created"
    assert duplicate["action"] == "duplicate_no_change"
    assert first["claim"]["claim_id"].startswith("C-")
    assert first["claim"]["context_scope"] == "api_passage"
    assert first["claim"]["source_refs"][0]["evidence_id"] == evidence_id
    assert len(ledger.claim_history(workspace_id, first["claim"]["claim_id"])) == 1

    schema = json.loads(
        (Path(__file__).parents[1] / "src/oceangraph/schema/claim-revision-1.0.schema.json").read_text()
    )
    Draft202012Validator(schema).validate(first["claim"])


def test_quote_and_rejected_evidence_fail_closed(tmp_path):
    store, workspace_id, items = _workspace_with_evidence(tmp_path)
    evidence_id = stable_evidence_id(items[0])
    ledger = ClaimLedger(store)
    with pytest.raises(ClaimLedgerError, match="exact substring") as missing:
        ledger.add(workspace_id, _draft(evidence_id, quote="A stronger absent claim."))
    assert missing.value.code == "quote_not_found"

    store.set_evidence_state(workspace_id, evidence_id, state="rejected")
    with pytest.raises(ClaimLedgerError, match="rejected") as rejected:
        ledger.add(workspace_id, _draft(evidence_id))
    assert rejected.value.code == "source_rejected"


def test_new_source_adds_revision_but_scope_difference_stays_separate(tmp_path):
    store, workspace_id, items = _workspace_with_evidence(tmp_path, two=True)
    first_id, second_id = [stable_evidence_id(item) for item in items]
    ledger = ClaimLedger(store)
    first = ledger.add(workspace_id, _draft(first_id))["claim"]
    merged = ledger.add(workspace_id, _draft(second_id))["claim"]
    distinct = ledger.add(
        workspace_id, _draft(first_id, region="Southern Ocean")
    )["claim"]

    assert merged["claim_id"] == first["claim_id"]
    assert merged["revision"] == 2
    assert {value["evidence_id"] for value in merged["source_refs"]} == {
        first_id,
        second_id,
    }
    assert distinct["claim_id"] != first["claim_id"]
    assert len(ledger.current_claims(workspace_id)) == 2


def test_revision_is_append_only_and_rejects_stale_writer(tmp_path):
    store, workspace_id, items = _workspace_with_evidence(tmp_path)
    ledger = ClaimLedger(store)
    created = ledger.add(workspace_id, _draft(stable_evidence_id(items[0])))["claim"]
    revised = ledger.revise(
        workspace_id,
        created["claim_id"],
        {"scope": {**created["scope"], "conditions": ["48 hour exposure"]}},
        expected_revision=1,
    )
    assert revised["revision"] == 2
    assert revised["previous_revision_id"] == created["revision_id"]
    assert revised["review_status"] == "human_corrected"
    with pytest.raises(ClaimLedgerError, match="current revision is 2") as stale:
        ledger.revise(
            workspace_id,
            created["claim_id"],
            {"normalized_claim": "A stale edit."},
            expected_revision=1,
        )
    assert stale.value.code == "stale_revision"
    assert len(ledger.claim_history(workspace_id, created["claim_id"])) == 2


def test_fulltext_span_claim_and_excluded_reference_boundary(tmp_path):
    store, workspace_id, _ = _workspace_with_evidence(tmp_path)
    document = DocumentIngestor(store).ingest(
        workspace_id,
        FIXTURES / "document_ingest_structured_v1.json",
        input_format="json",
    )
    document_root = store.workspace_dir(workspace_id) / "documents" / document["document_id"]
    spans = [json.loads(line) for line in (document_root / "spans.jsonl").read_text().splitlines()]
    result_span = next(value for value in spans if value["text"].startswith("Calcification was lower"))
    reference_span = next(value for value in spans if value["span_type"] == "reference")
    ledger = ClaimLedger(store)
    claim = ledger.add(
        workspace_id,
        _draft(
            {"document_id": document["document_id"], "span_id": result_span["span_id"]},
            quote=result_span["text"],
        ),
    )["claim"]
    assert claim["context_scope"] == "user_fulltext"
    assert claim["source_refs"][0]["page_start"] == 2

    with pytest.raises(ClaimLedgerError, match="excluded") as excluded:
        ledger.add(
            workspace_id,
            _draft(reference_span["span_id"], quote=reference_span["text"]),
        )
    assert excluded.value.code == "span_not_claim_eligible"


def test_claim_evidence_link_revisions_and_dangling_revision(tmp_path):
    store, workspace_id, items = _workspace_with_evidence(tmp_path)
    evidence_id = stable_evidence_id(items[0])
    ledger = ClaimLedger(store)
    claim = ledger.add(workspace_id, _draft(evidence_id))["claim"]
    created = ledger.link(
        workspace_id,
        claim["claim_id"],
        {
            "source_ref": evidence_id,
            "relation": "qualifies",
            "rationale": "The source is limited to adults and a controlled exposure.",
        },
    )
    revised = ledger.link(
        workspace_id,
        claim["claim_id"],
        {
            "source_ref": evidence_id,
            "relation": "supports",
            "rationale": "The result directly reports the scoped association.",
            "expected_revision": 1,
        },
    )
    assert created["action"] == "created"
    assert revised["action"] == "revised"
    assert revised["link"]["revision"] == 2
    schema_root = Path(__file__).parents[1] / "src/oceangraph/schema"
    claim_schema = json.loads((schema_root / "claim-revision-1.0.schema.json").read_text())
    link_schema = json.loads((schema_root / "claim-evidence-link-1.0.schema.json").read_text())
    registry = Registry().with_resource(
        claim_schema["$id"], Resource.from_contents(claim_schema)
    )
    Draft202012Validator(link_schema, registry=registry).validate(revised["link"])
    with pytest.raises(ClaimLedgerError) as dangling:
        ledger.link(
            workspace_id,
            claim["claim_id"],
            {
                "claim_revision_id": "REV-00000000000000000000",
                "source_ref": evidence_id,
                "relation": "supports",
                "rationale": "Invalid revision.",
            },
        )
    assert dangling.value.code == "dangling_claim_revision"


def test_partial_import_and_cli_report_zero_network_and_model(tmp_path, capsys):
    store, workspace_id, items = _workspace_with_evidence(tmp_path)
    evidence_id = stable_evidence_id(items[0])
    payload = json.loads((FIXTURES / "claim_ledger_v1.json").read_text())
    payload["candidates"][0]["source_ref"] = evidence_id
    bad = dict(payload["candidates"][0])
    bad["quoted_claim"] = "This quote is absent."
    payload["candidates"].append(bad)
    input_path = tmp_path / "candidates.json"
    input_path.write_text(json.dumps(payload), encoding="utf-8")
    result = ClaimLedger(store).import_candidates(workspace_id, payload)
    assert result["status"] == "partial"
    assert result["accepted_count"] == 1
    assert result["rejected"][0]["code"] == "quote_not_found"

    assert cli.main(
        [
            "--offline",
            "--workspaces-dir",
            str(tmp_path / "workspaces"),
            "--runs-dir",
            str(tmp_path / "runs"),
            "workspace",
            "claim",
            "list",
            workspace_id,
        ]
    ) == 0
    output = capsys.readouterr().out
    assert "Claims: 1" in output
    assert "API request: no" in output
    assert "Model call: no" in output


def test_resource_v2_exports_claims_and_state_changes_identity(tmp_path):
    store, workspace_id, items = _workspace_with_evidence(tmp_path)
    before = export_workspace_resource(store, workspace_id, tmp_path / "before")
    before_manifest = validate_resource_bundle(before)
    assert before_manifest["resource_version"] == 2
    assert before_manifest["capabilities"]["claims"]["status"] == "available"
    assert before_manifest["capabilities"]["claims"]["item_count"] == 0

    ledger = ClaimLedger(store)
    evidence_id = stable_evidence_id(items[0])
    claim = ledger.add(workspace_id, _draft(evidence_id))["claim"]
    ledger.link(
        workspace_id,
        claim["claim_id"],
        {
            "source_ref": evidence_id,
            "relation": "qualifies",
            "rationale": "The result is limited to the stated experimental scope.",
        },
    )
    after = export_workspace_resource(store, workspace_id, tmp_path / "after")
    after_manifest = validate_resource_bundle(after)
    claims = json.loads((after / "claims.json").read_text())
    research = json.loads((after / "research-resource.json").read_text())
    assert after_manifest["resource_id"] != before_manifest["resource_id"]
    assert after_manifest["capabilities"]["claims"]["item_count"] == 1
    assert after_manifest["capabilities"]["claims"]["link_count"] == 1
    assert claims["items"][0]["claim_id"] == claim["claim_id"]
    assert {value["claim_type"] for value in research["claims"]} == {
        "quoted",
        "normalized",
    }


def test_legacy_resource_v1_remains_valid(tmp_path):
    store, workspace_id, _ = _workspace_with_evidence(tmp_path)
    root = export_workspace_resource(store, workspace_id, tmp_path / "legacy")
    manifest_path = root / "resource.json"
    manifest = json.loads(manifest_path.read_text())
    research_path = root / "research-resource.json"
    research = json.loads(research_path.read_text())
    research["claims"] = []
    research_path.write_text(json.dumps(research, indent=2, sort_keys=True) + "\n")
    (root / "claims.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "resource_id": manifest["resource_id"],
                "capability_status": "not_implemented",
                "items": [],
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    (root / "workspace/claims.jsonl").unlink()
    (root / "workspace/claim-evidence-links.jsonl").unlink()
    (root / "workspace/graph-nodes.jsonl").unlink()
    (root / "workspace/graph-edges.jsonl").unlink()
    manifest["resource_version"] = 1
    manifest["provenance"]["method"] = "workspace_resource_export_v1"
    manifest["capabilities"]["claims"] = {
        "status": "not_implemented",
        "path": "claims.json",
        "item_count": 0,
    }
    manifest["capabilities"]["graph"] = {
        "status": "not_implemented",
        "path": "graph.json",
        "entity_count": 0,
        "relation_count": 0,
    }
    (root / "graph.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "resource_id": manifest["resource_id"],
                "capability_status": "not_implemented",
                "entities": [],
                "relations": [],
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    coverage = json.loads((root / "coverage.json").read_text())
    (root / "research-brief.md").write_text(
        render_research_brief_data(manifest, research, coverage), encoding="utf-8"
    )
    manifest["contents"] = [
        value for value in _content_inventory(root) if value["path"] != "resource.json"
    ]
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    assert validate_resource_bundle(root)["resource_version"] == 1


def test_all_claim_schemas_and_prompt_contract(tmp_path):
    schema_root = Path(__file__).parents[1] / "src/oceangraph/schema"
    claim_schema = json.loads((schema_root / "claim-revision-1.0.schema.json").read_text())
    link_schema = json.loads((schema_root / "claim-evidence-link-1.0.schema.json").read_text())
    registry = Registry().with_resource(
        claim_schema["$id"], Resource.from_contents(claim_schema)
    )
    Draft202012Validator.check_schema(claim_schema)
    Draft202012Validator.check_schema(link_schema)
    Draft202012Validator(link_schema, registry=registry)

    task_root = Path(__file__).parents[1] / "src/oceangraph/data/claim-extraction"
    extractor_schema = json.loads(
        (task_root / "claim-extractor-output-1.0.schema.json").read_text()
    )
    Draft202012Validator.check_schema(extractor_schema)
    Draft202012Validator(extractor_schema).validate(
        json.loads((FIXTURES / "claim_ledger_v1.json").read_text())
    )
    prompt = (task_root / "claim-extractor-v1.prompt.txt").read_text()
    assert "{{input_json}}" in prompt
    assert '"confidence"' not in json.dumps(extractor_schema)
    assert "Do not output IDs" in prompt
    assert "retrieval rank" in prompt
