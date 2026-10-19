from __future__ import annotations

import json
from pathlib import Path

import pytest

from oceangraph import cli
from oceangraph.document_ingest import DocumentIngestError, DocumentIngestor
from oceangraph.workspace import WorkspaceStore


FIXTURES = Path(__file__).parent / "fixtures"


def _jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _workspace(tmp_path: Path, *, with_evidence: bool = False):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(goal="Assess pteropod calcification evidence").name
    if with_evidence:
        ledger_path = store.workspace_dir(workspace_id) / "evidence-ledger.json"
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        ledger["items"]["E-PTEROPOD"] = {
            "evidence_id": "E-PTEROPOD",
            "state": "unreviewed",
            "source": "paper_wiki",
            "title": "Ocean Acidification Effects on Pteropod Calcification",
            "raw": {"doi": "https://doi.org/10.1234/og.fixture.2026"},
            "occurrences": [],
            "annotations": [],
        }
        ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
    return store, workspace_id


def test_structured_fulltext_preserves_offsets_roles_and_exact_alignment(tmp_path):
    store, workspace_id = _workspace(tmp_path, with_evidence=True)
    ingestor = DocumentIngestor(store)

    document = ingestor.ingest(
        workspace_id,
        FIXTURES / "document_ingest_structured_v1.json",
    )

    root = store.workspace_dir(workspace_id) / "documents" / document["document_id"]
    sections = _jsonl(root / "sections.jsonl")
    spans = _jsonl(root / "spans.jsonl")
    extracted = (root / "extracted-text.txt").read_text(encoding="utf-8")
    assert document["status"] == "success"
    assert document["context_scope"] == "user_fulltext"
    assert document["metadata"]["doi"] == "10.1234/og.fixture.2026"
    assert document["alignment"] == {
        "status": "matched",
        "method": "doi_exact",
        "evidence_ids": ["E-PTEROPOD"],
        "candidates": [],
        "reason": "Normalized DOI matched existing Workspace evidence.",
    }
    assert {section["section_type"] for section in sections} >= {
        "abstract", "methods", "results", "references"
    }
    by_type = {span["span_type"]: span for span in spans}
    assert by_type["figure_caption"]["eligible_for_claims"] is False
    assert by_type["table_caption"]["eligible_for_claims"] is False
    assert by_type["reference"]["eligible_for_claims"] is False
    result = next(span for span in spans if span["text"].startswith("Calcification was lower"))
    assert result["page_start"] == 2
    assert result["eligible_for_claims"] is True
    assert extracted[result["char_start"]:result["char_end"]] == result["text"]
    assert document["text_sha256"]
    assert store.load(workspace_id)["artifacts"][f"document_{document['document_id']}"] == (
        f"documents/{document['document_id']}/document.json"
    )
    assert store.read_events(workspace_id)[-1]["type"] == "document_ingested"

    repeated = ingestor.ingest(
        workspace_id,
        FIXTURES / "document_ingest_structured_v1.json",
    )
    assert repeated == document
    assert [event["type"] for event in store.read_events(workspace_id)].count("document_ingested") == 1


def test_pdf_fixture_extracts_pages_sections_and_excludes_references(tmp_path):
    pytest.importorskip("PyPDF2")
    store, workspace_id = _workspace(tmp_path)

    document = DocumentIngestor(store).ingest(
        workspace_id,
        FIXTURES / "document_ingest_v1.pdf",
    )

    root = store.workspace_dir(workspace_id) / "documents" / document["document_id"]
    sections = _jsonl(root / "sections.jsonl")
    spans = _jsonl(root / "spans.jsonl")
    assert document["status"] == "success"
    assert document["page_count"] == 2
    assert document["metadata"]["title"] == "Synthetic Ocean Full Text Fixture"
    assert document["metadata"]["authors"] == ["A. Researcher", "B. Scientist"]
    assert document["metadata"]["doi"] == "10.1234/og.pdf.2026"
    assert {section["section_type"] for section in sections} >= {"methods", "results", "references"}
    assert any(span["span_type"] == "header_footer" for span in spans)
    assert any(span["span_type"] == "figure_caption" for span in spans)
    assert any(span["page_start"] == 2 and span["eligible_for_claims"] for span in spans)
    references = [span for span in spans if span["span_type"] == "reference"]
    assert references and all(not span["eligible_for_claims"] for span in references)


def test_tei_extracts_metadata_pages_and_reference_boundary(tmp_path):
    store, workspace_id = _workspace(tmp_path)

    document = DocumentIngestor(store).ingest(
        workspace_id,
        FIXTURES / "document_ingest_tei_v1.xml",
    )

    root = store.workspace_dir(workspace_id) / "documents" / document["document_id"]
    sections = _jsonl(root / "sections.jsonl")
    spans = _jsonl(root / "spans.jsonl")
    assert document["status"] == "success"
    assert document["metadata"] == {
        "title": "Open TEI Ocean Fixture",
        "authors": ["Ada Current"],
        "doi": "10.1234/og.tei.2026",
    }
    assert document["page_count"] == 4
    assert {section["section_type"] for section in sections} >= {"methods", "results", "references"}
    assert any(span["page_start"] == 3 for span in spans)
    assert any(span["span_type"] == "reference" and not span["eligible_for_claims"] for span in spans)


def test_invalid_pdf_persists_failure_and_passage_only_boundary(tmp_path):
    store, workspace_id = _workspace(tmp_path)
    invalid = tmp_path / "broken.pdf"
    invalid.write_bytes(b"not a pdf")

    document = DocumentIngestor(store).ingest(workspace_id, invalid)

    root = store.workspace_dir(workspace_id) / "documents" / document["document_id"]
    assert document["status"] == "failed"
    assert document["context_scope"] == "passage_only"
    assert document["errors"]
    assert document["section_count"] == document["span_count"] == 0
    assert (root / "document.json").is_file()
    assert (root / "sections.jsonl").read_text(encoding="utf-8") == ""
    assert store.read_events(workspace_id)[-1]["data"]["status"] == "failed"


def test_explicit_evidence_link_and_invalid_link(tmp_path):
    store, workspace_id = _workspace(tmp_path, with_evidence=True)
    ingestor = DocumentIngestor(store)

    document = ingestor.ingest(
        workspace_id,
        FIXTURES / "document_ingest_tei_v1.xml",
        evidence_id="E-PTEROPOD",
    )
    assert document["alignment"]["method"] == "user_confirmed"

    other_store, other_workspace = _workspace(tmp_path / "other", with_evidence=True)
    failed = DocumentIngestor(other_store).ingest(
        other_workspace,
        FIXTURES / "document_ingest_tei_v1.xml",
        evidence_id="E-MISSING",
    )
    assert failed["status"] == "failed"
    assert "E-MISSING" in failed["errors"][0]["message"]


def test_document_id_validation_blocks_path_traversal(tmp_path):
    store, workspace_id = _workspace(tmp_path)
    with pytest.raises(DocumentIngestError, match="Invalid document ID"):
        DocumentIngestor(store).load(workspace_id, "../outside")


def test_document_cli_is_zero_network_and_can_show_saved_record(tmp_path, capsys):
    workspaces = tmp_path / "workspaces"
    store = WorkspaceStore(workspaces)
    workspace_id = store.create(goal="Parse an open full text").name
    common = ["--offline", "--workspaces-dir", str(workspaces), "workspace", "document"]

    assert cli.main([*common, "list", workspace_id]) == 0
    empty = capsys.readouterr().out
    assert "Default context scope without an attached document: passage_only" in empty
    assert "Documents: 0" in empty

    code = cli.main([
        *common,
        "ingest",
        workspace_id,
        "--input",
        str(FIXTURES / "document_ingest_structured_v1.json"),
    ])
    output = capsys.readouterr().out
    assert code == 0
    assert "Network requests: 0" in output
    assert "Model calls: 0" in output
    document_id = next((workspaces / workspace_id / "documents").iterdir()).name

    assert cli.main([*common, "show", workspace_id, document_id]) == 0
    shown = capsys.readouterr().out
    assert f"Document ID: {document_id}" in shown
    assert "Context scope: user_fulltext" in shown

    assert cli.main([*common, "list", workspace_id]) == 0
    listed = capsys.readouterr().out
    assert "Documents: 1" in listed
    assert "scope=user_fulltext" in listed


def test_generated_records_validate_against_draft_2020_12_schemas(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    store, workspace_id = _workspace(tmp_path)
    document = DocumentIngestor(store).ingest(
        workspace_id,
        FIXTURES / "document_ingest_structured_v1.json",
    )
    root = store.workspace_dir(workspace_id) / "documents" / document["document_id"]
    schema_root = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"
    cases = [
        ("document-1.0.schema.json", [document]),
        ("document-section-1.0.schema.json", _jsonl(root / "sections.jsonl")),
        ("document-span-1.0.schema.json", _jsonl(root / "spans.jsonl")),
    ]
    for schema_name, instances in cases:
        schema = json.loads((schema_root / schema_name).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        for instance in instances:
            jsonschema.Draft202012Validator(schema).validate(instance)
