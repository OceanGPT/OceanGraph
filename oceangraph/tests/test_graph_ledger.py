import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from oceangraph import cli
from oceangraph.claim_ledger import ClaimLedger
from oceangraph.graph_ledger import GraphLedger, GraphLedgerError
from oceangraph.resource_bundle import ResourceBundleError, export_workspace_resource, validate_resource_bundle
from oceangraph.workspace import WorkspaceStore, stable_evidence_id


def _item(raw_id="P1#results"):
    text = "Calcification was lower under reduced pH in adult pteropods."
    return {
        "rank": 1,
        "source": "paper_wiki",
        "type": "paper_section",
        "title": "Pteropod response study",
        "summary": text,
        "score": 0.91,
        "url": f"https://example.test/{raw_id}",
        "keywords": ["pteropod", "pH", "calcification"],
        "graph_path": [],
        "raw": {"id": raw_id, "text": text},
        "provenance": {"provider": "fixture", "raw_id": raw_id},
        "paper": {"paper_id": "P1", "section_id": raw_id},
    }


def _claim_draft(evidence_id):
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


def _workspace_with_claim(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = store.create(goal="How does lower pH affect pteropods?").name
    item = _item()
    evidence_id = stable_evidence_id(item)
    run_dir = tmp_path / "runs" / "RUN-GRAPH"
    run_dir.mkdir(parents=True)
    (run_dir / "metadata.json").write_text(
        json.dumps(
            {
                "run_id": "RUN-GRAPH",
                "workspace_id": workspace_id,
                "branch_id": "main",
                "parent_run_id": None,
                "query": "lower pH pteropod calcification",
                "command": "search-evidence",
                "status": "success",
                "created_at": "2026-10-13T00:00:00Z",
                "inherited_constraints": {},
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "evidence.json").write_text(
        json.dumps({"schema_version": "2.0", "items": [item]}), encoding="utf-8"
    )
    store.record_run(workspace_id, run_dir)
    claim_ledger = ClaimLedger(store)
    claim = claim_ledger.add(workspace_id, _claim_draft(evidence_id))["claim"]
    link = claim_ledger.link(
        workspace_id,
        claim["claim_id"],
        {
            "source_ref": evidence_id,
            "relation": "supports",
            "rationale": "The result directly reports the scoped association.",
        },
    )["link"]
    return store, workspace_id, evidence_id, claim, link


def test_build_is_idempotent_schema_valid_and_provenance_preserving(tmp_path):
    store, workspace_id, evidence_id, claim, _ = _workspace_with_claim(tmp_path)
    graph = GraphLedger(store)
    first = graph.build(workspace_id)
    first_node_lines = (store.workspace_dir(workspace_id) / "graph-nodes.jsonl").read_text().splitlines()
    first_edge_lines = (store.workspace_dir(workspace_id) / "graph-edges.jsonl").read_text().splitlines()
    second = graph.build(workspace_id)

    assert first["integrity"]["status"] == "valid"
    assert second["nodes_created"] == 0
    assert second["nodes_revised"] == 0
    assert second["edges_created"] == 0
    assert second["edges_revised"] == 0
    assert (store.workspace_dir(workspace_id) / "graph-nodes.jsonl").read_text().splitlines() == first_node_lines
    assert (store.workspace_dir(workspace_id) / "graph-edges.jsonl").read_text().splitlines() == first_edge_lines

    nodes = graph.current_nodes(workspace_id)
    edges = graph.current_edges(workspace_id)
    assert nodes[claim["claim_id"]]["properties"]["claim_revision_id"] == claim["revision_id"]
    assert nodes[evidence_id]["node_type"] == "evidence"
    assert {value["label"] for value in nodes.values() if value["node_type"] == "variable"} == {
        "pH",
        "calcification",
    }
    assert {value["relation"] for value in edges.values()} >= {
        "grounded_in",
        "mentions_variable",
        "supports",
    }

    schema_root = Path(__file__).parents[1] / "src/oceangraph/schema"
    node_schema = json.loads((schema_root / "graph-node-revision-1.0.schema.json").read_text())
    edge_schema = json.loads((schema_root / "graph-edge-revision-1.0.schema.json").read_text())
    registry = Registry().with_resource(node_schema["$id"], Resource.from_contents(node_schema))
    for node in nodes.values():
        Draft202012Validator(node_schema).validate(node)
    for edge in edges.values():
        Draft202012Validator(edge_schema, registry=registry).validate(edge)


def test_claim_variable_dataset_path_neighbors_subgraph_and_evidence(tmp_path):
    store, workspace_id, evidence_id, claim, _ = _workspace_with_claim(tmp_path)
    graph = GraphLedger(store)
    graph.build(workspace_id)
    variable = next(
        value for value in graph.current_nodes(workspace_id).values() if value["label"] == "pH"
    )
    dataset = graph.add_node(
        workspace_id,
        {
            "node_type": "dataset",
            "label": "Ocean pH observations",
            "properties": {"identity": "dataset-ocean-ph-v1", "provider": "fixture"},
            "provenance": {"origin": "curated", "method": "fixture_catalog_v1", "source_refs": [{"catalog_id": "CAT-1"}]},
        },
    )["node"]
    graph.add_edge(
        workspace_id,
        {
            "source_node_id": variable["node_id"],
            "target_node_id": dataset["node_id"],
            "relation": "measured_by",
            "relation_origin": "curated",
            "properties": {},
            "provenance": {"method": "fixture_catalog_v1", "source_refs": [{"catalog_id": "CAT-1"}]},
        },
    )

    path = graph.path(workspace_id, claim["claim_id"], dataset["node_id"], max_hops=2)
    assert path["found"] is True
    assert [value["node_type"] for value in path["nodes"]] == ["claim", "variable", "dataset"]
    assert [value["relation"] for value in path["edges"]] == ["mentions_variable", "measured_by"]
    neighbors = graph.neighbors(workspace_id, variable["node_id"])
    assert {value["node_id"] for value in neighbors["nodes"]} >= {claim["claim_id"], dataset["node_id"]}
    subgraph = graph.subgraph(workspace_id, [claim["claim_id"]], max_hops=2)
    assert dataset["node_id"] in {value["node_id"] for value in subgraph["nodes"]}
    evidence = graph.evidence_for(workspace_id, claim["claim_id"])
    assert evidence_id in {value["node_id"] for value in evidence["evidence"]}
    assert {value["relation"] for value in evidence["relations"]} >= {"grounded_in", "supports"}


def test_inferred_edges_are_excluded_by_default(tmp_path):
    store, workspace_id, _, claim, _ = _workspace_with_claim(tmp_path)
    graph = GraphLedger(store)
    graph.build(workspace_id)
    inferred = graph.add_node(
        workspace_id,
        {
            "node_type": "entity",
            "label": "Inferred mechanism",
            "properties": {},
            "provenance": {"origin": "inferred", "method": "fixture_inference_v1", "source_refs": [{"claim_id": claim["claim_id"]}]},
        },
    )["node"]
    graph.add_edge(
        workspace_id,
        {
            "source_node_id": claim["claim_id"],
            "target_node_id": inferred["node_id"],
            "relation": "may_involve",
            "relation_origin": "inferred",
            "properties": {},
            "provenance": {"method": "fixture_inference_v1", "source_refs": [{"claim_id": claim["claim_id"]}]},
        },
    )
    default = graph.neighbors(workspace_id, claim["claim_id"])
    expanded = graph.neighbors(workspace_id, claim["claim_id"], include_inferred=True)
    assert inferred["node_id"] not in {value["node_id"] for value in default["nodes"]}
    assert inferred["node_id"] in {value["node_id"] for value in expanded["nodes"]}


def test_retired_endpoint_fails_integrity_and_queries_fail_closed(tmp_path):
    store, workspace_id, _, claim, _ = _workspace_with_claim(tmp_path)
    graph = GraphLedger(store)
    graph.build(workspace_id)
    variable = next(
        value for value in graph.current_nodes(workspace_id).values() if value["label"] == "pH"
    )
    graph.retire_node(workspace_id, variable["node_id"])
    check = graph.check(workspace_id)
    assert check["status"] == "invalid"
    assert any(value["node_id"] == variable["node_id"] for value in check["errors"])
    with pytest.raises(GraphLedgerError) as invalid:
        graph.neighbors(workspace_id, claim["claim_id"])
    assert invalid.value.code == "graph_invalid"


def test_edge_requires_auditable_source_provenance(tmp_path):
    store, workspace_id, _, claim, _ = _workspace_with_claim(tmp_path)
    graph = GraphLedger(store)
    graph.build(workspace_id)
    variable = next(
        value for value in graph.current_nodes(workspace_id).values() if value["label"] == "pH"
    )
    with pytest.raises(GraphLedgerError, match="at least one source_ref") as missing:
        graph.add_edge(
            workspace_id,
            {
                "source_node_id": claim["claim_id"],
                "target_node_id": variable["node_id"],
                "relation": "related_to",
                "relation_origin": "curated",
                "properties": {},
                "provenance": {"method": "manual_v1", "source_refs": []},
            },
        )
    assert missing.value.code == "schema_invalid"


def test_resource_exports_available_graph_and_rejects_dangling_relation(tmp_path):
    store, workspace_id, _, _, _ = _workspace_with_claim(tmp_path)
    graph = GraphLedger(store)
    graph.build(workspace_id)
    output = export_workspace_resource(store, workspace_id, tmp_path / "resource")
    manifest = validate_resource_bundle(output)
    graph_payload = json.loads((output / "graph.json").read_text())
    assert manifest["capabilities"]["graph"]["status"] == "available"
    assert manifest["capabilities"]["graph"]["entity_count"] == len(graph_payload["entities"])
    assert manifest["capabilities"]["graph"]["relation_count"] == len(graph_payload["relations"])
    assert (output / "workspace/graph-nodes.jsonl").is_file()
    assert (output / "workspace/graph-edges.jsonl").is_file()

    graph_payload["relations"][0]["target_node_id"] = "MISSING-NODE"
    (output / "graph.json").write_text(json.dumps(graph_payload), encoding="utf-8")
    manifest_payload = json.loads((output / "resource.json").read_text())
    graph_entry = next(value for value in manifest_payload["contents"] if value["path"] == "graph.json")
    import hashlib

    raw = (output / "graph.json").read_bytes()
    graph_entry["size"] = len(raw)
    graph_entry["sha256"] = hashlib.sha256(raw).hexdigest()
    (output / "resource.json").write_text(json.dumps(manifest_payload), encoding="utf-8")
    with pytest.raises(ResourceBundleError, match="dangling"):
        validate_resource_bundle(output)


def test_graph_cli_build_and_query_report_local_boundary(tmp_path, capsys):
    store, workspace_id, _, claim, _ = _workspace_with_claim(tmp_path)
    common = ["--offline", "--workspaces-dir", str(store.root), "workspace", "graph"]
    assert cli.main([*common, "build", workspace_id, "--json"]) == 0
    output = capsys.readouterr().out
    assert '"integrity"' in output
    assert "API request: no" in output
    assert "Model call: no" in output

    assert cli.main([*common, "evidence-for", workspace_id, claim["claim_id"], "--json"]) == 0
    output = capsys.readouterr().out
    assert '"evidence"' in output
    assert "API request: no" in output
    assert "Model call: no" in output
