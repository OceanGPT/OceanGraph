import json
from pathlib import Path

import pytest

from oceangraph import cli
from oceangraph.evidence import NEWS_SOURCE, PAPER_SOURCE, merge_evidence, normalize_evidence
from oceangraph.resource_schema import (
    RESOURCE_SCHEMA_VERSION,
    ResourceValidationError,
    collect_validation_issues,
    migrate_evidence_v2,
    validate_resource,
)


FIXTURE_DIR = Path(__file__).parent / "fixtures" / "regression"
SCHEMA_PATH = (
    Path(__file__).parents[1]
    / "src"
    / "oceangraph"
    / "schema"
    / "research-resource-1.0.schema.json"
)
NOW = "2026-10-09T00:00:00Z"


def _provenance(source_id):
    return {
        "source_type": "test_fixture",
        "source_id": source_id,
        "created_at": NOW,
    }


def _valid_resource():
    return {
        "schema_version": RESOURCE_SCHEMA_VERSION,
        "resource_id": "RES-test-resource",
        "question": "How does heat stress affect coral bleaching?",
        "created_at": NOW,
        "provenance": _provenance("fixture-resource"),
        "evidence": [
            {
                "id": "E-0001",
                "kind": "evidence",
                "evidence_type": "paper_section",
                "source": "paper_wiki",
                "title": "Fixture paper",
                "summary": "The study reports a bleaching response under heat stress.",
                "provenance": _provenance("paper-section-1"),
            }
        ],
        "entities": [
            {
                "id": "N-heat-stress",
                "kind": "entity",
                "entity_type": "stressor",
                "label": "Heat stress",
                "provenance": _provenance("entity-heat-stress"),
            },
            {
                "id": "N-coral-bleaching",
                "kind": "entity",
                "entity_type": "response",
                "label": "Coral bleaching",
                "provenance": _provenance("entity-coral-bleaching"),
            },
        ],
        "relations": [
            {
                "id": "R-0001",
                "kind": "relation",
                "source_id": "N-heat-stress",
                "target_id": "N-coral-bleaching",
                "relation_type": "associated_with",
                "relation_origin": "extracted",
                "provenance": _provenance("paper-section-1"),
            }
        ],
        "claims": [
            {
                "id": "C-0001",
                "kind": "claim",
                "statement": "Heat stress is associated with coral bleaching.",
                "claim_type": "normalized",
                "evidence_ids": ["E-0001"],
                "subject_id": "N-heat-stress",
                "predicate": "associated_with",
                "object_id": "N-coral-bleaching",
                "provenance": _provenance("paper-section-1"),
            }
        ],
        "datasets": [
            {
                "id": "D-0001",
                "kind": "dataset",
                "name": "Fixture temperature observations",
                "version": "2026-10-09",
                "variables": ["sea_water_temperature"],
                "provenance": _provenance("dataset-fixture"),
            }
        ],
        "observations": [
            {
                "id": "O-0001",
                "kind": "observation",
                "dataset_id": "D-0001",
                "variable": "sea_water_temperature",
                "value": 29.4,
                "unit": "degree_Celsius",
                "provenance": _provenance("observation-fixture"),
            }
        ],
        "analyses": [
            {
                "id": "A-0001",
                "kind": "analysis",
                "method": "fixture_summary",
                "result": {"mean_temperature": 29.4},
                "claim_ids": ["C-0001"],
                "dataset_ids": ["D-0001"],
                "observation_ids": ["O-0001"],
                "provenance": _provenance("analysis-fixture"),
            }
        ],
    }


def _load_raw_fixture(name):
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def test_complete_research_resource_is_valid():
    resource = _valid_resource()

    validate_resource(resource)

    assert collect_validation_issues(resource) == []


def test_missing_required_field_reports_exact_path():
    resource = _valid_resource()
    del resource["claims"][0]["statement"]

    issues = collect_validation_issues(resource)

    assert any(
        issue.path == "$.claims[0].statement" and issue.code == "missing_field"
        for issue in issues
    )


def test_duplicate_id_across_sections_is_rejected():
    resource = _valid_resource()
    resource["entities"][0]["id"] = "E-0001"

    issues = collect_validation_issues(resource)

    assert any(issue.code == "duplicate_id" for issue in issues)
    with pytest.raises(ResourceValidationError):
        validate_resource(resource)


def test_dangling_relation_reference_is_rejected():
    resource = _valid_resource()
    resource["relations"][0]["target_id"] = "N-missing"

    issues = collect_validation_issues(resource)

    assert any(
        issue.path == "$.relations[0].target_id"
        and issue.code == "dangling_reference"
        for issue in issues
    )


def test_relation_cannot_use_another_relation_as_an_endpoint():
    resource = _valid_resource()
    resource["relations"][0]["target_id"] = "R-0001"

    issues = collect_validation_issues(resource)

    assert any(
        issue.path == "$.relations[0].target_id"
        and issue.code == "dangling_reference"
        for issue in issues
    )


def test_claim_subject_and_object_must_reference_entities():
    resource = _valid_resource()
    resource["claims"][0]["object_id"] = "N-missing"

    issues = collect_validation_issues(resource)

    assert any(
        issue.path == "$.claims[0].object_id"
        and issue.code == "dangling_reference"
        for issue in issues
    )


def test_observation_must_reference_existing_dataset():
    resource = _valid_resource()
    resource["observations"][0]["dataset_id"] = "D-missing"

    issues = collect_validation_issues(resource)

    assert any(
        issue.path == "$.observations[0].dataset_id"
        and issue.code == "dangling_reference"
        for issue in issues
    )


def test_missing_record_provenance_is_rejected():
    resource = _valid_resource()
    del resource["evidence"][0]["provenance"]

    issues = collect_validation_issues(resource)

    assert any(
        issue.path == "$.evidence[0].provenance"
        and issue.code == "missing_field"
        for issue in issues
    )


def test_migrate_evidence_v2_preserves_time_semantics_and_raw_ids():
    paper = normalize_evidence(_load_raw_fixture("paper_success.json"), PAPER_SOURCE)
    news = normalize_evidence(_load_raw_fixture("news_success.json"), NEWS_SOURCE)
    evidence = merge_evidence(paper, news)

    resource = migrate_evidence_v2(
        evidence,
        question="Marine heatwaves and coral bleaching",
        resource_id="RES-migrated-fixture",
        source_run_id="run-fixture-001",
        created_at=NOW,
    )

    validate_resource(resource)
    assert len(resource["evidence"]) == 4
    paper_record = next(
        item for item in resource["evidence"] if item["source"] == PAPER_SOURCE
    )
    news_record = next(
        item for item in resource["evidence"] if item["source"] == NEWS_SOURCE
    )
    assert paper_record["time"]["publication_time"]["year"] == 2023
    assert paper_record["raw_id"] == "https://openalex.org/W-FIXTURE-001#results"
    assert news_record["time"]["news_publication_time"]["value"] == "2026-06-01T09:00:00Z"
    assert "event_time" not in news_record["time"]
    assert news_record["provenance"]["source_run_id"] == "run-fixture-001"


def test_migration_rejects_legacy_evidence_without_schema_version():
    legacy = _load_raw_fixture("legacy_evidence_v1.json")

    with pytest.raises(ValueError, match="schema_version '2.0'"):
        migrate_evidence_v2(legacy, question="Legacy fixture")


def test_versioned_json_schema_file_is_valid_json():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    assert schema["title"] == "OceanGraph Research Resource"
    assert schema["properties"]["schema_version"] == {"const": "1.0"}
    assert set(schema["properties"]) >= {
        "evidence",
        "entities",
        "relations",
        "claims",
        "datasets",
        "observations",
        "analyses",
    }


def test_resource_validate_cli_accepts_valid_resource(tmp_path, capsys):
    path = tmp_path / "resource.json"
    path.write_text(json.dumps(_valid_resource()), encoding="utf-8")

    code = cli.main(["resource", "validate", str(path)])

    assert code == 0
    output = capsys.readouterr().out
    assert f"Resource valid: {path}" in output
    assert "Resource ID: RES-test-resource" in output


def test_resource_validate_cli_rejects_dangling_reference(tmp_path, capsys):
    resource = _valid_resource()
    resource["claims"][0]["evidence_ids"] = ["E-missing"]
    path = tmp_path / "invalid-resource.json"
    path.write_text(json.dumps(resource), encoding="utf-8")

    code = cli.main(["resource", "validate", str(path)])

    assert code == 5
    assert "Referenced ID does not exist" in capsys.readouterr().err


def test_resource_migrate_cli_creates_new_file_and_refuses_overwrite(tmp_path, capsys):
    evidence = normalize_evidence(
        _load_raw_fixture("paper_success.json"), PAPER_SOURCE
    )
    evidence_path = tmp_path / "evidence.json"
    output_path = tmp_path / "resource.json"
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    args = [
        "resource",
        "migrate-evidence",
        str(evidence_path),
        "--question",
        "Marine heatwave impacts",
        "--source-run-id",
        "run-fixture-002",
        "--output",
        str(output_path),
    ]

    first_code = cli.main(args)
    original = output_path.read_text(encoding="utf-8")
    second_code = cli.main(args)

    assert first_code == 0
    assert second_code == 5
    assert output_path.read_text(encoding="utf-8") == original
    resource = json.loads(original)
    validate_resource(resource)
    assert len(resource["evidence"]) == 2
    captured = capsys.readouterr()
    assert "Refusing to overwrite existing resource" in captured.err
