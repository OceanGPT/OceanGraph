from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple
from uuid import uuid4

from .claim_ledger import CLAIMS_FILENAME, LINKS_FILENAME, ClaimLedger
from .graph_ledger import EDGES_FILENAME, NODES_FILENAME, GraphLedger
from .resource_schema import RESOURCE_SCHEMA_VERSION, validate_resource
from .workspace import WorkspaceStore, stable_evidence_id


BUNDLE_SCHEMA_VERSION = "1.0"
MANIFEST_FILENAME = "resource.json"
RESEARCH_RESOURCE_FILENAME = "research-resource.json"
BRIEF_FILENAME = "research-brief.md"

OPTIONAL_RUN_ARTIFACTS = {"request", "response", "summary", "derived", "llm"}
_MANDATORY_RUN_FILES = {"metadata.json", "evidence.json"}
_SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ResourceBundleError(ValueError):
    pass


def export_workspace_resource(
    workspace_store: WorkspaceStore,
    workspace_id: str,
    output_dir: Path,
    *,
    branch_id: Optional[str] = None,
    excluded_run_artifacts: Iterable[str] = (),
) -> Path:
    """Export one workspace branch as a self-contained, hash-checked directory."""
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise ResourceBundleError(
            f"Refusing to overwrite existing resource: {output_dir}"
        )
    excluded = {str(value).strip() for value in excluded_run_artifacts}
    unsupported = excluded - OPTIONAL_RUN_ARTIFACTS
    if unsupported:
        raise ResourceBundleError(
            f"Unsupported run artifact exclusion(s): {', '.join(sorted(unsupported))}"
        )

    workspace = workspace_store.load(workspace_id)
    selected_branch = branch_id or str(workspace["current_branch_id"])
    if selected_branch not in workspace["branches"]:
        raise ResourceBundleError(f"Workspace branch not found: {selected_branch}")
    selected_runs = _branch_lineage(workspace, selected_branch)
    created_at = _utc_now_iso()
    claim_snapshot = ClaimLedger(workspace_store).snapshot(workspace_id)
    graph_snapshot = GraphLedger(workspace_store).snapshot(workspace_id)
    source_state_digest = _mapping_digest(
        {
            "evidence_ledger": workspace_store.read_evidence_ledger(workspace_id),
            "claim_ledger": claim_snapshot,
            "graph_ledger": graph_snapshot,
        }
    )
    resource_id = _resource_id(
        workspace_id,
        selected_branch,
        selected_runs,
        source_updated_at=str(workspace.get("updated_at") or ""),
        source_state_digest=source_state_digest,
    )

    output_dir.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_dir.parent / f".{output_dir.name}.tmp-{uuid4().hex}"
    temporary.mkdir(parents=False, exist_ok=False)
    try:
        research_resource = _build_research_resource(
            workspace_store,
            workspace,
            selected_runs,
            resource_id=resource_id,
            created_at=created_at,
            branch_id=selected_branch,
            claim_snapshot=claim_snapshot,
        )
        _write_json(temporary / RESEARCH_RESOURCE_FILENAME, research_resource)
        _write_workspace_snapshot(
            temporary,
            workspace_store,
            workspace,
            selected_runs,
            selected_branch,
        )
        _copy_run_artifacts(temporary, selected_runs, excluded)
        coverage, coverage_status = _write_coverage(
            temporary,
            workspace_store,
            workspace_id,
            selected_branch,
            resource_id,
        )
        exported_claims = _filter_claim_snapshot(
            claim_snapshot,
            {str(value["id"]) for value in research_resource["evidence"]},
        )
        exported_graph = _filter_graph_snapshot(
            graph_snapshot,
            {str(value["claim_id"]) for value in exported_claims["items"]},
            {str(value["id"]) for value in research_resource["evidence"]},
        )
        _write_json(
            temporary / "claims.json",
            {
                "schema_version": "1.0",
                "resource_id": resource_id,
                "capability_status": "available",
                "items": exported_claims["items"],
                "evidence_links": exported_claims["evidence_links"],
            },
        )
        _write_json(
            temporary / "graph.json",
            {
                "schema_version": "1.0",
                "resource_id": resource_id,
                "capability_status": exported_graph["capability_status"],
                "entities": exported_graph["entities"],
                "relations": exported_graph["relations"],
            },
        )

        manifest_stub = _manifest(
            resource_id=resource_id,
            workspace=workspace,
            branch_id=selected_branch,
            selected_runs=selected_runs,
            created_at=created_at,
            evidence_count=len(research_resource["evidence"]),
            coverage=coverage,
            coverage_status=coverage_status,
            excluded=excluded,
            contents=[],
            source_state_digest=source_state_digest,
            claim_count=len(exported_claims["items"]),
            claim_link_count=len(exported_claims["evidence_links"]),
            graph_status=exported_graph["capability_status"],
            graph_entity_count=len(exported_graph["entities"]),
            graph_relation_count=len(exported_graph["relations"]),
        )
        brief = render_research_brief_data(manifest_stub, research_resource, coverage)
        (temporary / BRIEF_FILENAME).write_text(brief, encoding="utf-8")

        contents = _content_inventory(temporary)
        manifest = _manifest(
            resource_id=resource_id,
            workspace=workspace,
            branch_id=selected_branch,
            selected_runs=selected_runs,
            created_at=created_at,
            evidence_count=len(research_resource["evidence"]),
            coverage=coverage,
            coverage_status=coverage_status,
            excluded=excluded,
            contents=contents,
            source_state_digest=source_state_digest,
            claim_count=len(exported_claims["items"]),
            claim_link_count=len(exported_claims["evidence_links"]),
            graph_status=exported_graph["capability_status"],
            graph_entity_count=len(exported_graph["entities"]),
            graph_relation_count=len(exported_graph["relations"]),
        )
        _write_json(temporary / MANIFEST_FILENAME, manifest)
        validate_resource_bundle(temporary)
        temporary.replace(output_dir)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return output_dir


def validate_resource_bundle(path: Path) -> Dict[str, Any]:
    root, manifest_path = _resolve_bundle(path)
    manifest = _read_json(manifest_path)
    _validate_manifest_shape(manifest)

    declared: Set[str] = set()
    for index, entry in enumerate(manifest["contents"]):
        if not isinstance(entry, Mapping):
            raise ResourceBundleError(f"contents[{index}] must be an object.")
        relative = str(entry.get("path") or "")
        _validate_relative_path(relative)
        if relative in declared:
            raise ResourceBundleError(f"Duplicate content path: {relative}")
        declared.add(relative)
        target = root / Path(relative)
        if target.is_symlink():
            raise ResourceBundleError(f"Resource content must not be a symlink: {relative}")
        if not target.is_file():
            raise ResourceBundleError(f"Declared resource file is missing: {relative}")
        expected_size = entry.get("size")
        if not isinstance(expected_size, int) or expected_size != target.stat().st_size:
            raise ResourceBundleError(f"Size mismatch for resource file: {relative}")
        expected_hash = str(entry.get("sha256") or "")
        if expected_hash != _sha256(target):
            raise ResourceBundleError(f"SHA-256 mismatch for resource file: {relative}")

    actual = {
        file.relative_to(root).as_posix()
        for file in root.rglob("*")
        if file.is_file() and file != manifest_path
    }
    if actual != declared:
        missing = sorted(declared - actual)
        undeclared = sorted(actual - declared)
        details = []
        if missing:
            details.append(f"missing={missing}")
        if undeclared:
            details.append(f"undeclared={undeclared}")
        raise ResourceBundleError(
            "Resource inventory does not match directory: " + ", ".join(details)
        )

    research_resource = _read_json(root / RESEARCH_RESOURCE_FILENAME)
    validate_resource(research_resource)
    if research_resource["resource_id"] != manifest["resource_id"]:
        raise ResourceBundleError("Research Resource ID does not match manifest.")
    if research_resource["question"] != manifest["question"]:
        raise ResourceBundleError("Research question does not match manifest.")
    expected_count = manifest["capabilities"]["evidence"]["item_count"]
    if expected_count != len(research_resource["evidence"]):
        raise ResourceBundleError("Evidence count does not match manifest.")

    coverage = _read_json(root / "coverage.json")
    claims = _read_json(root / "claims.json")
    graph = _read_json(root / "graph.json")
    for name, value in (("claims", claims), ("graph", graph)):
        if value.get("resource_id") != manifest["resource_id"]:
            raise ResourceBundleError(f"{name}.json Resource ID does not match manifest.")
        if value.get("capability_status") != manifest["capabilities"][name]["status"]:
            raise ResourceBundleError(
                f"{name}.json capability status does not match manifest."
            )
    if manifest["resource_version"] == 1:
        if claims.get("items") != []:
            raise ResourceBundleError("claims.json must be an empty layer in bundle v1.")
    else:
        if not isinstance(claims.get("items"), list):
            raise ResourceBundleError("claims.json items must be an array in bundle v2.")
        if not isinstance(claims.get("evidence_links"), list):
            raise ResourceBundleError(
                "claims.json evidence_links must be an array in bundle v2."
            )
        capability = manifest["capabilities"]["claims"]
        if len(claims["items"]) != capability["item_count"]:
            raise ResourceBundleError("Claim count does not match manifest.")
        if len(claims["evidence_links"]) != capability["link_count"]:
            raise ResourceBundleError("Claim-Evidence Link count does not match manifest.")
        claim_ids = {str(value.get("claim_id") or "") for value in claims["items"]}
        if len(claim_ids) != len(claims["items"]) or "" in claim_ids:
            raise ResourceBundleError("claims.json contains duplicate or missing Claim IDs.")
        claim_revision_ids = {
            str(value["claim_id"]): str(value.get("revision_id") or "")
            for value in claims["items"]
        }
        resource_claim_ids = {
            str(value.get("ledger_claim_id") or "")
            for value in research_resource.get("claims", [])
        }
        if not resource_claim_ids <= claim_ids:
            raise ResourceBundleError("Research Resource contains an unknown Claim ID.")
        for link in claims["evidence_links"]:
            if str(link.get("claim_id") or "") not in claim_ids:
                raise ResourceBundleError("Claim-Evidence Link references an unknown Claim.")
            if str(link.get("claim_revision_id") or "") != claim_revision_ids[
                str(link["claim_id"])
            ]:
                raise ResourceBundleError(
                    "Claim-Evidence Link does not reference the exported Claim revision."
                )
    graph_status = manifest["capabilities"]["graph"]["status"]
    if graph_status == "not_implemented":
        if graph.get("entities") != [] or graph.get("relations") != []:
            raise ResourceBundleError(
                "graph.json must be empty when Graph is not implemented."
            )
    else:
        entities = graph.get("entities")
        relations = graph.get("relations")
        if not isinstance(entities, list) or not isinstance(relations, list):
            raise ResourceBundleError("Available graph must contain entity and relation arrays.")
        capability = manifest["capabilities"]["graph"]
        if len(entities) != capability.get("entity_count"):
            raise ResourceBundleError("Graph entity count does not match manifest.")
        if len(relations) != capability.get("relation_count"):
            raise ResourceBundleError("Graph relation count does not match manifest.")
        node_ids = {str(value.get("node_id") or "") for value in entities if isinstance(value, Mapping)}
        if len(node_ids) != len(entities) or "" in node_ids:
            raise ResourceBundleError("graph.json contains duplicate or missing node IDs.")
        edge_ids = {str(value.get("edge_id") or "") for value in relations if isinstance(value, Mapping)}
        if len(edge_ids) != len(relations) or "" in edge_ids:
            raise ResourceBundleError("graph.json contains duplicate or missing edge IDs.")
        for relation in relations:
            if not isinstance(relation, Mapping):
                raise ResourceBundleError("graph.json relation must be an object.")
            if relation.get("source_node_id") not in node_ids or relation.get("target_node_id") not in node_ids:
                raise ResourceBundleError("graph.json contains a dangling relation endpoint.")
    coverage_available = manifest["capabilities"]["coverage"]["status"] == "available"
    if coverage_available == (coverage.get("status") == "not_available"):
        raise ResourceBundleError("Coverage capability status does not match coverage.json.")
    selected_run_ids = set(manifest["workspace"]["run_ids"])
    for run_id in selected_run_ids:
        _validate_component(str(run_id), "run ID")
        for mandatory in _MANDATORY_RUN_FILES:
            if not (root / "runs" / str(run_id) / mandatory).is_file():
                raise ResourceBundleError(
                    f"Bundled run {run_id} is missing mandatory artifact: {mandatory}"
                )
    for item in research_resource["evidence"]:
        provenance = item.get("provenance") or {}
        source_run_ids = set(provenance.get("source_run_ids") or [])
        if not source_run_ids or not source_run_ids <= selected_run_ids:
            raise ResourceBundleError(
                f"Evidence {item['id']} has invalid source run provenance."
            )
    expected_brief = render_research_brief_data(
        manifest, research_resource, coverage
    )
    actual_brief = (root / BRIEF_FILENAME).read_text(encoding="utf-8")
    if actual_brief != expected_brief:
        raise ResourceBundleError(
            "research-brief.md is not the deterministic rendering of this resource."
        )
    return manifest


def inspect_resource_bundle(path: Path) -> Dict[str, Any]:
    root, _ = _resolve_bundle(path)
    manifest = validate_resource_bundle(root)
    research_resource = _read_json(root / RESEARCH_RESOURCE_FILENAME)
    coverage = _read_json(root / "coverage.json")
    sources: Dict[str, int] = {}
    for item in research_resource["evidence"]:
        source = str(item.get("source") or "unknown")
        sources[source] = sources.get(source, 0) + 1
    gaps = _coverage_gaps(coverage)
    return {
        "root": str(root),
        "resource_id": manifest["resource_id"],
        "question": manifest["question"],
        "workspace_id": manifest["workspace"]["workspace_id"],
        "branch_id": manifest["workspace"]["branch_id"],
        "run_count": len(manifest["workspace"]["run_ids"]),
        "evidence_count": len(research_resource["evidence"]),
        "claim_count": manifest["capabilities"]["claims"].get("item_count", 0),
        "claim_link_count": manifest["capabilities"]["claims"].get("link_count", 0),
        "sources": dict(sorted(sources.items())),
        "coverage_status": manifest["capabilities"]["coverage"]["status"],
        "coverage_gaps": gaps,
        "claims_status": manifest["capabilities"]["claims"]["status"],
        "graph_status": manifest["capabilities"]["graph"]["status"],
        "brief_reproducible": True,
    }


def rebuild_research_brief(path: Path, output_path: Path) -> Path:
    root, _ = _resolve_bundle(path)
    manifest = validate_resource_bundle(root)
    research_resource = _read_json(root / RESEARCH_RESOURCE_FILENAME)
    coverage = _read_json(root / "coverage.json")
    output_path = Path(output_path)
    if output_path.exists():
        raise ResourceBundleError(f"Refusing to overwrite existing brief: {output_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        render_research_brief_data(manifest, research_resource, coverage),
        encoding="utf-8",
    )
    return output_path


def render_research_brief_data(
    manifest: Mapping[str, Any],
    research_resource: Mapping[str, Any],
    coverage: Mapping[str, Any],
) -> str:
    sources: Dict[str, int] = {}
    for item in research_resource.get("evidence", []):
        if not isinstance(item, Mapping):
            continue
        source = str(item.get("source") or "unknown")
        sources[source] = sources.get(source, 0) + 1
    gaps = _coverage_gaps(coverage)
    lines = [
        "# Ocean Research Resource Brief",
        "",
        f"- Resource: `{manifest['resource_id']}`",
        f"- Question: {manifest['question']}",
        f"- Workspace: `{manifest['workspace']['workspace_id']}`",
        f"- Branch: `{manifest['workspace']['branch_id']}`",
        f"- Runs: {len(manifest['workspace']['run_ids'])}",
        f"- Evidence items: {len(research_resource.get('evidence', []))}",
        "",
        "## Evidence sources",
        "",
    ]
    if manifest.get("resource_version") == 2:
        lines.insert(
            8,
            f"- Claims: {manifest['capabilities']['claims'].get('item_count', 0)}",
        )
    if sources:
        lines.extend(f"- `{name}`: {count}" for name, count in sorted(sources.items()))
    else:
        lines.append("- No evidence was included.")
    lines.extend(["", "## Coverage gaps", ""])
    if gaps:
        lines.extend(f"- {gap}" for gap in gaps)
    else:
        lines.append("- None recorded by the available coverage artifact.")
    lines.extend(
        [
            "",
            "## Capability status",
            "",
            f"- Evidence: `{manifest['capabilities']['evidence']['status']}`",
            f"- Claims: `{manifest['capabilities']['claims']['status']}`",
            f"- Graph: `{manifest['capabilities']['graph']['status']}`",
            f"- Coverage: `{manifest['capabilities']['coverage']['status']}`",
            "",
            "## Evidence index",
            "",
        ]
    )
    evidence = research_resource.get("evidence", [])
    if evidence:
        for item in evidence:
            lines.append(
                f"- `{item['id']}` [{item['source']}] {item.get('title') or '(untitled)'}"
            )
    else:
        lines.append("- No evidence was included.")
    lines.extend(
        [
            "",
            "This brief is generated deterministically from resource.json, "
            "research-resource.json, and coverage.json.",
            "",
        ]
    )
    return "\n".join(lines)


def _build_research_resource(
    workspace_store: WorkspaceStore,
    workspace: Mapping[str, Any],
    selected_runs: Sequence[Mapping[str, Any]],
    *,
    resource_id: str,
    created_at: str,
    branch_id: str,
    claim_snapshot: Mapping[str, Any],
) -> Dict[str, Any]:
    ledger = workspace_store.read_evidence_ledger(str(workspace["workspace_id"]))
    records: Dict[str, Dict[str, Any]] = {}
    occurrences: Dict[str, List[Dict[str, Any]]] = {}
    for run in selected_runs:
        run_id = str(run["run_id"])
        run_dir = Path(str(run["run_dir"]))
        evidence = _read_json(run_dir / "evidence.json")
        for item in evidence.get("items", []):
            if not isinstance(item, Mapping):
                continue
            evidence_id = stable_evidence_id(item)
            ledger_item = (ledger.get("items") or {}).get(evidence_id) or {}
            if ledger_item.get("state") == "rejected":
                continue
            raw_id = _raw_source_id(item)
            source = str(item.get("source") or "unknown")
            provenance = item.get("provenance")
            provenance = provenance if isinstance(provenance, Mapping) else {}
            occurrence = {
                "run_id": run_id,
                "rank": item.get("rank"),
                "source": source,
                "source_id": raw_id,
                "provider": str(provenance.get("provider") or ""),
            }
            bucket = occurrences.setdefault(evidence_id, [])
            if occurrence not in bucket:
                bucket.append(occurrence)
            if evidence_id not in records:
                record: Dict[str, Any] = {
                    "id": evidence_id,
                    "kind": "evidence",
                    "evidence_type": str(item.get("type") or "unknown"),
                    "source": source,
                    "title": str(item.get("title") or ""),
                    "summary": str(item.get("summary") or ""),
                    "score": _number(item.get("score")),
                    "url": str(item.get("url") or ""),
                    "keywords": _string_list(item.get("keywords")),
                    "graph_path": item.get("graph_path")
                    if isinstance(item.get("graph_path"), list)
                    else [],
                    "raw_id": raw_id,
                    "raw": deepcopy(item.get("raw")),
                    "time": _time_semantics(item),
                    "provenance": {
                        "source_type": "oceangraph_evidence_v2",
                        "source_id": raw_id or evidence_id,
                        "source_run_id": run_id,
                        "created_at": created_at,
                        "method": "workspace_branch_merge_v1",
                        "workspace_id": workspace["workspace_id"],
                        "branch_id": branch_id,
                        "review_state": str(ledger_item.get("state") or "unreviewed"),
                        "annotations": deepcopy(ledger_item.get("annotations") or []),
                        "source_provenance": deepcopy(dict(provenance)),
                    },
                }
                records[evidence_id] = record
    for evidence_id, record in records.items():
        ordered = sorted(
            occurrences[evidence_id],
            key=lambda value: (
                str(value["run_id"]),
                value["rank"] if isinstance(value["rank"], int) else 10**9,
            ),
        )
        record["provenance"]["source_run_ids"] = sorted(
            {str(value["run_id"]) for value in ordered}
        )
        record["provenance"]["occurrences"] = ordered

    filtered_claims = _filter_claim_snapshot(claim_snapshot, set(records))
    resource = {
        "schema_version": RESOURCE_SCHEMA_VERSION,
        "resource_id": resource_id,
        "question": str(workspace["goal"]),
        "created_at": created_at,
        "provenance": {
            "source_type": "oceangraph_workspace_branch",
            "source_id": str(workspace["workspace_id"]),
            "created_at": created_at,
            "method": "workspace_resource_export_v2",
            "branch_id": branch_id,
            "run_ids": [str(run["run_id"]) for run in selected_runs],
        },
        "evidence": [records[key] for key in sorted(records)],
        "entities": [],
        "relations": [],
        "claims": _research_claim_records(filtered_claims),
        "datasets": [],
        "observations": [],
        "analyses": [],
    }
    validate_resource(resource)
    return resource


def _filter_claim_snapshot(
    snapshot: Mapping[str, Any], selected_evidence_ids: Set[str]
) -> Dict[str, List[Dict[str, Any]]]:
    items: List[Dict[str, Any]] = []
    included_claim_ids: Set[str] = set()
    included_revision_ids: Dict[str, str] = {}
    for raw in snapshot.get("items", []):
        if not isinstance(raw, Mapping) or raw.get("review_status") == "rejected":
            continue
        claim = deepcopy(dict(raw))
        selected_sources: List[Dict[str, Any]] = []
        for source in claim.get("source_refs", []):
            if not isinstance(source, Mapping):
                continue
            evidence_id = str(source.get("evidence_id") or "")
            if source.get("source_type") == "api_passage":
                if evidence_id in selected_evidence_ids:
                    selected_sources.append(deepcopy(dict(source)))
            elif source.get("source_type") == "user_fulltext":
                if not evidence_id or evidence_id in selected_evidence_ids:
                    selected_sources.append(deepcopy(dict(source)))
        if not selected_sources:
            continue
        claim["source_refs"] = selected_sources
        claim["context_scope"] = _claim_context_scope(selected_sources)
        items.append(claim)
        included_claim_ids.add(str(claim["claim_id"]))
        included_revision_ids[str(claim["claim_id"])] = str(claim["revision_id"])

    links: List[Dict[str, Any]] = []
    for raw in snapshot.get("evidence_links", []):
        if not isinstance(raw, Mapping) or raw.get("review_status") == "rejected":
            continue
        if str(raw.get("claim_id") or "") not in included_claim_ids:
            continue
        if str(raw.get("claim_revision_id") or "") != included_revision_ids[
            str(raw["claim_id"])
        ]:
            continue
        source = raw.get("source_ref")
        if not isinstance(source, Mapping):
            continue
        evidence_id = str(source.get("evidence_id") or "")
        if (
            source.get("source_type") == "api_passage"
            and evidence_id not in selected_evidence_ids
        ):
            continue
        if (
            source.get("source_type") == "user_fulltext"
            and evidence_id
            and evidence_id not in selected_evidence_ids
        ):
            continue
        links.append(deepcopy(dict(raw)))
    return {
        "items": sorted(items, key=lambda value: str(value["claim_id"])),
        "evidence_links": sorted(links, key=lambda value: str(value["link_id"])),
    }


def _filter_graph_snapshot(
    snapshot: Mapping[str, Any],
    claim_ids: Set[str],
    evidence_ids: Set[str],
) -> Dict[str, Any]:
    status = str(snapshot.get("capability_status") or "not_implemented")
    if status != "available":
        return {"capability_status": "not_implemented", "entities": [], "relations": []}
    nodes = {
        str(value.get("node_id") or ""): deepcopy(dict(value))
        for value in snapshot.get("entities", [])
        if isinstance(value, Mapping) and value.get("node_id")
    }
    edges = [
        deepcopy(dict(value))
        for value in snapshot.get("relations", [])
        if isinstance(value, Mapping)
    ]
    anchors = {
        node_id
        for node_id, node in nodes.items()
        if (node.get("node_type") == "claim" and node_id in claim_ids)
        or (node.get("node_type") == "evidence" and node_id in evidence_ids)
    }
    included = set(anchors)
    changed = True
    while changed:
        changed = False
        for edge in edges:
            source = str(edge.get("source_node_id") or "")
            target = str(edge.get("target_node_id") or "")
            if source in included and target in nodes and target not in included:
                if nodes[target].get("node_type") not in {"claim", "evidence"}:
                    included.add(target)
                    changed = True
            if target in included and source in nodes and source not in included:
                if nodes[source].get("node_type") not in {"claim", "evidence"}:
                    included.add(source)
                    changed = True
    selected_edges = [
        edge
        for edge in edges
        if str(edge.get("source_node_id") or "") in included
        and str(edge.get("target_node_id") or "") in included
    ]
    return {
        "capability_status": "available",
        "entities": [nodes[key] for key in sorted(included)],
        "relations": sorted(
            selected_edges, key=lambda value: str(value.get("edge_id") or "")
        ),
    }


def _research_claim_records(snapshot: Mapping[str, Any]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for claim in snapshot.get("items", []):
        if not isinstance(claim, Mapping):
            continue
        evidence_ids = sorted(
            {
                str(source.get("evidence_id"))
                for source in claim.get("source_refs", [])
                if isinstance(source, Mapping) and source.get("evidence_id")
            }
        )
        values = [
            ("Q", "quoted", claim.get("quoted_claim")),
            ("N", "normalized", claim.get("normalized_claim")),
            ("S", "synthesized", claim.get("synthesized_claim")),
        ]
        for suffix, claim_type, statement in values:
            if not str(statement or "").strip():
                continue
            records.append(
                {
                    "id": f"{claim['claim_id']}-{suffix}",
                    "kind": "claim",
                    "statement": str(statement),
                    "claim_type": claim_type,
                    "evidence_ids": evidence_ids,
                    "ledger_claim_id": claim["claim_id"],
                    "ledger_revision_id": claim["revision_id"],
                    "context_scope": claim["context_scope"],
                    "scope": deepcopy(claim.get("scope") or {}),
                    "provenance": {
                        "source_type": "workspace_claim_ledger",
                        "source_id": claim["revision_id"],
                        "created_at": claim["created_at"],
                    },
                }
            )
    return records


def _claim_context_scope(source_refs: Sequence[Mapping[str, Any]]) -> str:
    scopes = {str(value.get("source_type") or "") for value in source_refs}
    if scopes == {"api_passage"}:
        return "api_passage"
    if scopes == {"user_fulltext"}:
        return "user_fulltext"
    return "mixed"


def _write_workspace_snapshot(
    root: Path,
    workspace_store: WorkspaceStore,
    workspace: Mapping[str, Any],
    selected_runs: Sequence[Mapping[str, Any]],
    branch_id: str,
) -> None:
    workspace_dir = workspace_store.workspace_dir(str(workspace["workspace_id"]))
    selected_ids = {str(run["run_id"]) for run in selected_runs}
    snapshot = deepcopy(dict(workspace))
    snapshot["current_branch_id"] = branch_id
    snapshot["export_scope"] = {
        "kind": "branch_lineage",
        "branch_id": branch_id,
        "run_ids": [str(run["run_id"]) for run in selected_runs],
        "path_base": "resource_root",
    }
    snapshot["runs"] = []
    for run in selected_runs:
        copied = deepcopy(dict(run))
        copied["run_dir"] = f"runs/{run['run_id']}"
        snapshot["runs"].append(copied)
    snapshot["branches"] = {branch_id: deepcopy(workspace["branches"][branch_id])}
    _write_json(root / "workspace" / "workspace.json", snapshot)

    ledger = workspace_store.read_evidence_ledger(str(workspace["workspace_id"]))
    ledger_copy = deepcopy(ledger)
    filtered_items: Dict[str, Any] = {}
    for evidence_id, item in (ledger_copy.get("items") or {}).items():
        occurrences = [
            value
            for value in item.get("occurrences", [])
            if str(value.get("run_id") or "") in selected_ids
        ]
        if occurrences:
            item["occurrences"] = occurrences
            filtered_items[evidence_id] = item
    ledger_copy["items"] = filtered_items
    _write_json(root / "workspace" / "evidence-ledger.json", ledger_copy)

    queries = [
        value
        for value in workspace_store.read_queries(str(workspace["workspace_id"]))
        if str(value.get("run_id") or "") in selected_ids
    ]
    _write_jsonl(root / "workspace" / "queries.jsonl", queries)
    for filename in (
        "open-questions.json",
        "research-plan.json",
        "followup-queries.json",
        "workflow-profile.json",
        "retrieval-checkpoint.json",
        "retrieval-trace.jsonl",
    ):
        source = workspace_dir / filename
        if source.is_file():
            target = root / "workspace" / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    for filename in (CLAIMS_FILENAME, LINKS_FILENAME):
        source = workspace_dir / filename
        target = root / "workspace" / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_file():
            shutil.copyfile(source, target)
        else:
            target.write_text("", encoding="utf-8")
    for filename in (NODES_FILENAME, EDGES_FILENAME):
        source = workspace_dir / filename
        if source.is_file():
            target = root / "workspace" / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


def _copy_run_artifacts(
    root: Path,
    selected_runs: Sequence[Mapping[str, Any]],
    excluded: Set[str],
) -> None:
    for run in selected_runs:
        run_id = str(run["run_id"])
        _validate_component(run_id, "run ID")
        source_dir = Path(str(run["run_dir"]))
        if not source_dir.is_dir():
            raise FileNotFoundError(f"Run directory not found: {source_dir}")
        destination = root / "runs" / run_id
        destination.mkdir(parents=True, exist_ok=False)
        for source in sorted(source_dir.iterdir(), key=lambda value: value.name):
            if source.is_symlink():
                if _include_run_file(source.name, excluded):
                    raise ResourceBundleError(
                        f"Run artifact must not be a symlink: {source}"
                    )
                continue
            if not source.is_file() or not _include_run_file(source.name, excluded):
                continue
            shutil.copyfile(source, destination / source.name)
        for mandatory in _MANDATORY_RUN_FILES:
            if not (destination / mandatory).is_file():
                raise ResourceBundleError(
                    f"Run {run_id} is missing mandatory artifact: {mandatory}"
                )


def _include_run_file(filename: str, excluded: Set[str]) -> bool:
    if filename in _MANDATORY_RUN_FILES:
        return True
    category: Optional[str] = None
    if filename == "request.json":
        category = "request"
    elif filename == "response.json":
        category = "response"
    elif filename == "summary.md":
        category = "summary"
    elif filename.startswith("report-") or filename == "synthesis.json":
        category = "derived"
    elif filename.startswith("llm-"):
        category = "llm"
    return category is not None and category not in excluded


def _write_coverage(
    root: Path,
    workspace_store: WorkspaceStore,
    workspace_id: str,
    branch_id: str,
    resource_id: str,
) -> Tuple[Dict[str, Any], str]:
    source = workspace_store.workspace_dir(workspace_id) / "coverage.json"
    workspace = workspace_store.load(workspace_id)
    if source.is_file() and _coverage_matches_branch(
        workspace_store.workspace_dir(workspace_id), workspace, branch_id
    ):
        coverage = _read_json(source)
        status = "available"
    else:
        coverage = {
            "schema_version": "1.0",
            "resource_id": resource_id,
            "workspace_id": workspace_id,
            "branch_id": branch_id,
            "status": "not_available",
            "stop_reason": None,
            "summary": {
                "round_count": 0,
                "evidence_count": 0,
                "document_count": 0,
                "total_cells": 0,
                "covered_cells": 0,
                "attempted_cells": 0,
                "unfilled_cells": 0,
            },
            "cells": [],
            "documents": [],
            "unexecuted_action_ids": [],
        }
        status = "not_available"
    _write_json(root / "coverage.json", coverage)
    return coverage, status


def _manifest(
    *,
    resource_id: str,
    workspace: Mapping[str, Any],
    branch_id: str,
    selected_runs: Sequence[Mapping[str, Any]],
    created_at: str,
    evidence_count: int,
    coverage: Mapping[str, Any],
    coverage_status: str,
    excluded: Set[str],
    contents: Sequence[Mapping[str, Any]],
    source_state_digest: str,
    claim_count: int,
    claim_link_count: int,
    graph_status: str,
    graph_entity_count: int,
    graph_relation_count: int,
) -> Dict[str, Any]:
    return {
        "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
        "resource_id": resource_id,
        "resource_version": 2,
        "question": str(workspace["goal"]),
        "created_at": created_at,
        "research_resource_schema_version": RESOURCE_SCHEMA_VERSION,
        "provenance": {
            "source_type": "oceangraph_workspace_branch",
            "source_id": str(workspace["workspace_id"]),
            "created_at": created_at,
            "exporter": "oceangraph-cli",
            "method": "workspace_resource_export_v2",
            "source_updated_at": workspace.get("updated_at"),
            "source_state_sha256": source_state_digest,
        },
        "workspace": {
            "workspace_id": str(workspace["workspace_id"]),
            "branch_id": branch_id,
            "head_run_id": workspace["branches"][branch_id].get("head_run_id"),
            "run_ids": [str(run["run_id"]) for run in selected_runs],
        },
        "selection": {
            "scope": "branch_lineage",
            "excluded_evidence_states": ["rejected"],
            "excluded_run_artifacts": sorted(excluded),
        },
        "capabilities": {
            "evidence": {
                "status": "available",
                "path": RESEARCH_RESOURCE_FILENAME,
                "item_count": evidence_count,
            },
            "claims": {
                "status": "available",
                "path": "claims.json",
                "item_count": claim_count,
                "link_count": claim_link_count,
            },
            "graph": {
                "status": graph_status,
                "path": "graph.json",
                "entity_count": graph_entity_count,
                "relation_count": graph_relation_count,
            },
            "coverage": {
                "status": coverage_status,
                "path": "coverage.json",
                "gap_count": len(_coverage_gaps(coverage)),
            },
            "research_brief": {
                "status": "available",
                "path": BRIEF_FILENAME,
                "renderer": "deterministic-v1",
            },
        },
        "contents": list(contents),
    }


def _branch_lineage(
    workspace: Mapping[str, Any], branch_id: str
) -> List[Mapping[str, Any]]:
    runs = {
        str(run["run_id"]): run
        for run in workspace.get("runs", [])
        if isinstance(run, Mapping)
    }
    for run_id in runs:
        _validate_component(run_id, "run ID")
    head = workspace["branches"][branch_id].get("head_run_id")
    lineage: List[Mapping[str, Any]] = []
    seen: Set[str] = set()
    current = str(head) if head else ""
    while current:
        if current in seen:
            raise ResourceBundleError(f"Run lineage contains a cycle at: {current}")
        seen.add(current)
        if current not in runs:
            raise ResourceBundleError(f"Run lineage references missing run: {current}")
        run = runs[current]
        lineage.append(run)
        parent = run.get("parent_run_id")
        current = str(parent) if parent else ""
    lineage.reverse()
    return lineage


def _coverage_gaps(coverage: Mapping[str, Any]) -> List[str]:
    gaps: List[str] = []
    cells = coverage.get("cells")
    if not isinstance(cells, list):
        return gaps
    for cell in cells:
        if not isinstance(cell, Mapping) or cell.get("status") == "covered":
            continue
        label = str(cell.get("label") or cell.get("cell_id") or "unnamed cell")
        status = str(cell.get("status") or "unfilled")
        gaps.append(f"{label} [{status}]")
    return gaps


def _coverage_matches_branch(
    workspace_dir: Path, workspace: Mapping[str, Any], branch_id: str
) -> bool:
    coverage = _read_json(workspace_dir / "coverage.json")
    declared_branch = str(coverage.get("branch_id") or "")
    if declared_branch:
        return declared_branch == branch_id
    plan_path = workspace_dir / "research-plan.json"
    if plan_path.is_file():
        plan = _read_json(plan_path)
        return str(plan.get("branch_id") or "") == branch_id
    return str(workspace.get("current_branch_id") or "") == branch_id


def _content_inventory(root: Path) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for path in sorted(
        (value for value in root.rglob("*") if value.is_file()),
        key=lambda value: value.relative_to(root).as_posix(),
    ):
        relative = path.relative_to(root).as_posix()
        entries.append(
            {
                "path": relative,
                "role": _content_role(relative),
                "media_type": _media_type(path),
                "size": path.stat().st_size,
                "sha256": _sha256(path),
            }
        )
    return entries


def _content_role(relative: str) -> str:
    if relative == RESEARCH_RESOURCE_FILENAME:
        return "research_resource"
    if relative == BRIEF_FILENAME:
        return "research_brief"
    if relative == "coverage.json":
        return "coverage"
    if relative == "claims.json":
        return "claims"
    if relative == "graph.json":
        return "graph"
    if relative.startswith("runs/"):
        return "run_artifact"
    if relative.startswith("workspace/"):
        return "workspace_artifact"
    return "artifact"


def _validate_manifest_shape(manifest: Mapping[str, Any]) -> None:
    required = {
        "bundle_schema_version",
        "resource_id",
        "resource_version",
        "question",
        "created_at",
        "research_resource_schema_version",
        "provenance",
        "workspace",
        "selection",
        "capabilities",
        "contents",
    }
    missing = sorted(required - set(manifest))
    if missing:
        raise ResourceBundleError(f"Resource manifest is missing: {', '.join(missing)}")
    if manifest["bundle_schema_version"] != BUNDLE_SCHEMA_VERSION:
        raise ResourceBundleError(
            f"Unsupported bundle schema: {manifest['bundle_schema_version']!r}"
        )
    if not str(manifest["resource_id"]).startswith("RES-"):
        raise ResourceBundleError("Resource ID must start with RES-.")
    if manifest["resource_version"] not in (1, 2):
        raise ResourceBundleError("Unsupported resource version.")
    if not str(manifest["question"]).strip():
        raise ResourceBundleError("Resource question must not be empty.")
    if manifest["research_resource_schema_version"] != RESOURCE_SCHEMA_VERSION:
        raise ResourceBundleError("Unsupported embedded Research Resource schema.")
    if not isinstance(manifest["contents"], list):
        raise ResourceBundleError("Resource contents must be an array.")
    capabilities = manifest.get("capabilities")
    if not isinstance(capabilities, Mapping):
        raise ResourceBundleError("Resource capabilities must be an object.")
    expected_capability_paths = {
        "evidence": RESEARCH_RESOURCE_FILENAME,
        "claims": "claims.json",
        "graph": "graph.json",
        "coverage": "coverage.json",
        "research_brief": BRIEF_FILENAME,
    }
    allowed_statuses = {"available", "not_available", "not_implemented"}
    for name in ("evidence", "claims", "graph", "coverage", "research_brief"):
        if not isinstance(capabilities.get(name), Mapping):
            raise ResourceBundleError(f"Missing capability declaration: {name}")
        capability = capabilities[name]
        if capability.get("path") != expected_capability_paths[name]:
            raise ResourceBundleError(f"Invalid capability path for: {name}")
        if capability.get("status") not in allowed_statuses:
            raise ResourceBundleError(f"Invalid capability status for: {name}")
    if capabilities["evidence"]["status"] != "available":
        raise ResourceBundleError("Evidence capability must be available.")
    if manifest["resource_version"] == 1:
        if capabilities["claims"]["status"] != "not_implemented":
            raise ResourceBundleError("Claims capability must be not_implemented in v1.")
    elif capabilities["claims"]["status"] != "available":
        raise ResourceBundleError("Claims capability must be available in v2.")
    if manifest["resource_version"] == 1:
        if capabilities["graph"]["status"] != "not_implemented":
            raise ResourceBundleError("Graph capability must be not_implemented in v1.")
    elif capabilities["graph"]["status"] not in {"available", "not_implemented"}:
        raise ResourceBundleError("Graph capability must be available or not_implemented in v2.")
    if capabilities["research_brief"]["status"] != "available":
        raise ResourceBundleError("Research brief capability must be available.")
    required_paths = {
        RESEARCH_RESOURCE_FILENAME,
        BRIEF_FILENAME,
        "coverage.json",
        "claims.json",
        "graph.json",
        "workspace/workspace.json",
        "workspace/evidence-ledger.json",
        "workspace/queries.jsonl",
    }
    if manifest["resource_version"] == 2:
        required_paths.update(
            {
                f"workspace/{CLAIMS_FILENAME}",
                f"workspace/{LINKS_FILENAME}",
            }
        )
        if capabilities["graph"]["status"] == "available":
            required_paths.update(
                {
                    f"workspace/{NODES_FILENAME}",
                    f"workspace/{EDGES_FILENAME}",
                }
            )
    declared = {
        str(value.get("path") or "")
        for value in manifest["contents"]
        if isinstance(value, Mapping)
    }
    missing_paths = sorted(required_paths - declared)
    if missing_paths:
        raise ResourceBundleError(
            f"Resource manifest lacks required content: {', '.join(missing_paths)}"
        )


def _resolve_bundle(path: Path) -> Tuple[Path, Path]:
    path = Path(path)
    if path.is_symlink():
        raise ResourceBundleError(f"Resource path must not be a symlink: {path}")
    if path.is_dir():
        root = path
        manifest_path = root / MANIFEST_FILENAME
    else:
        manifest_path = path
        root = path.parent
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Resource manifest not found: {manifest_path}")
    return root.resolve(), manifest_path.resolve()


def _validate_relative_path(value: str) -> None:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or "." in path.parts:
        raise ResourceBundleError(f"Unsafe resource content path: {value!r}")
    if path.as_posix() == MANIFEST_FILENAME:
        raise ResourceBundleError("Manifest must not hash itself.")


def _validate_component(value: str, label: str) -> None:
    if not _SAFE_COMPONENT.fullmatch(value):
        raise ResourceBundleError(f"Invalid {label}: {value!r}")


def _resource_id(
    workspace_id: str,
    branch_id: str,
    selected_runs: Sequence[Mapping[str, Any]],
    *,
    source_updated_at: str,
    source_state_digest: str,
) -> str:
    payload = json.dumps(
        {
            "workspace_id": workspace_id,
            "branch_id": branch_id,
            "run_ids": [str(run["run_id"]) for run in selected_runs],
            "source_updated_at": source_updated_at,
            "source_state_sha256": source_state_digest,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]
    return f"RES-{digest}"


def _raw_source_id(item: Mapping[str, Any]) -> str:
    provenance = item.get("provenance")
    provenance = provenance if isinstance(provenance, Mapping) else {}
    paper = item.get("paper")
    paper = paper if isinstance(paper, Mapping) else {}
    news = item.get("news")
    news = news if isinstance(news, Mapping) else {}
    return str(
        provenance.get("raw_id")
        or paper.get("section_id")
        or paper.get("paper_id")
        or news.get("article_id")
        or news.get("event_id")
        or item.get("url")
        or ""
    )


def _time_semantics(item: Mapping[str, Any]) -> Dict[str, Any]:
    value: Dict[str, Any] = {}
    paper = item.get("paper")
    if isinstance(paper, Mapping):
        if isinstance(paper.get("publication"), Mapping):
            value["publication"] = deepcopy(paper["publication"])
        if isinstance(paper.get("study_period"), Mapping):
            value["study_period"] = deepcopy(paper["study_period"])
    news = item.get("news")
    if isinstance(news, Mapping):
        if isinstance(news.get("event_date"), Mapping):
            value["event_date"] = deepcopy(news["event_date"])
        if isinstance(news.get("published_at"), Mapping):
            value["news_published_at"] = deepcopy(news["published_at"])
    return value


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _string_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _media_type(path: Path) -> str:
    if path.suffix == ".json":
        return "application/json"
    if path.suffix == ".jsonl":
        return "application/x-ndjson"
    if path.suffix == ".md":
        return "text/markdown"
    return "application/octet-stream"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _mapping_digest(value: Mapping[str, Any]) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ResourceBundleError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ResourceBundleError(f"Expected JSON object in {path}.")
    return value


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_jsonl(path: Path, values: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(
            json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n"
            for value in values
        ),
        encoding="utf-8",
    )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )
