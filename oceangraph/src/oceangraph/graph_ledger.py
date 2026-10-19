from __future__ import annotations

from collections import deque
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from .claim_ledger import ClaimLedger
from .workspace import WorkspaceStore, utc_now_iso


GRAPH_SCHEMA_VERSION = "1.0"
NODES_FILENAME = "graph-nodes.jsonl"
EDGES_FILENAME = "graph-edges.jsonl"

NODE_TYPES = {
    "claim",
    "evidence",
    "evidence_span",
    "variable",
    "dataset",
    "observation",
    "analysis",
    "event",
    "document",
    "entity",
}
RELATION_ORIGINS = {"extracted", "curated", "computed", "inferred"}
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SAFE_RELATION = re.compile(r"^[a-z][a-z0-9_]*$")


class GraphLedgerError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class GraphLedger:
    """Append-only Workspace graph with deterministic construction and queries."""

    def __init__(self, workspace_store: WorkspaceStore):
        self.workspace_store = workspace_store

    def ensure(self, workspace_id: str) -> Path:
        workspace = self.workspace_store.load(workspace_id)
        root = self.workspace_store.workspace_dir(workspace_id)
        created = False
        for filename in (NODES_FILENAME, EDGES_FILENAME):
            path = root / filename
            if not path.exists():
                path.write_text("", encoding="utf-8")
                created = True
        expected = {
            "graph_nodes": NODES_FILENAME,
            "graph_edges": EDGES_FILENAME,
        }
        artifacts = workspace.get("artifacts") or {}
        if any(artifacts.get(key) != value for key, value in expected.items()):
            self.workspace_store.register_artifacts(workspace_id, expected)
            created = True
        if created:
            self.workspace_store.append_event(
                workspace_id,
                "graph_ledger_initialized",
                expected,
            )
        return root

    def available(self, workspace_id: str) -> bool:
        root = self.workspace_store.workspace_dir(workspace_id)
        return (root / NODES_FILENAME).is_file() and (root / EDGES_FILENAME).is_file()

    def add_node(
        self,
        workspace_id: str,
        draft: Mapping[str, Any],
        *,
        default_origin: str = "curated",
        default_method: str = "manual_v1",
    ) -> Dict[str, Any]:
        root = self.ensure(workspace_id)
        normalized = _normalize_node_draft(
            draft,
            default_origin=default_origin,
            default_method=default_method,
        )
        node_id = str(draft.get("node_id") or _stable_node_id(normalized))
        _validate_id(node_id, "node ID")
        current = self.current_nodes(workspace_id)
        previous = current.get(node_id)
        record_body = {"workspace_id": workspace_id, "node_id": node_id, **normalized}
        if previous is not None and _same_current_record(previous, record_body):
            return {"action": "duplicate_no_change", "node": deepcopy(previous)}
        revision = 1 if previous is None else int(previous["revision"]) + 1
        record = {
            "schema_version": GRAPH_SCHEMA_VERSION,
            **record_body,
            "revision_id": "",
            "revision": revision,
            "previous_revision_id": None if previous is None else previous["revision_id"],
            "created_at": utc_now_iso(),
        }
        record["revision_id"] = _revision_id(node_id, revision, record)
        _append_jsonl(root / NODES_FILENAME, record)
        action = "created" if previous is None else "revised"
        self.workspace_store.append_event(
            workspace_id,
            "graph_node_changed",
            {
                "node_id": node_id,
                "revision_id": record["revision_id"],
                "node_type": record["node_type"],
                "action": action,
            },
        )
        return {"action": action, "node": deepcopy(record)}

    def add_edge(
        self,
        workspace_id: str,
        draft: Mapping[str, Any],
        *,
        default_origin: str = "curated",
        default_method: str = "manual_v1",
    ) -> Dict[str, Any]:
        root = self.ensure(workspace_id)
        normalized = _normalize_edge_draft(
            draft,
            default_origin=default_origin,
            default_method=default_method,
        )
        nodes = self.current_nodes(workspace_id)
        for endpoint in (normalized["source_node_id"], normalized["target_node_id"]):
            if endpoint not in nodes or not nodes[endpoint]["active"]:
                raise GraphLedgerError(
                    "dangling_endpoint", f"Graph edge endpoint is not active: {endpoint}"
                )
        edge_id = str(draft.get("edge_id") or _stable_edge_id(normalized))
        _validate_id(edge_id, "edge ID")
        current = self.current_edges(workspace_id)
        previous = current.get(edge_id)
        record_body = {"workspace_id": workspace_id, "edge_id": edge_id, **normalized}
        if previous is not None and _same_current_record(previous, record_body):
            return {"action": "duplicate_no_change", "edge": deepcopy(previous)}
        revision = 1 if previous is None else int(previous["revision"]) + 1
        record = {
            "schema_version": GRAPH_SCHEMA_VERSION,
            **record_body,
            "revision_id": "",
            "revision": revision,
            "previous_revision_id": None if previous is None else previous["revision_id"],
            "created_at": utc_now_iso(),
        }
        record["revision_id"] = _revision_id(edge_id, revision, record)
        _append_jsonl(root / EDGES_FILENAME, record)
        action = "created" if previous is None else "revised"
        self.workspace_store.append_event(
            workspace_id,
            "graph_edge_changed",
            {
                "edge_id": edge_id,
                "revision_id": record["revision_id"],
                "relation": record["relation"],
                "action": action,
            },
        )
        return {"action": action, "edge": deepcopy(record)}

    def retire_node(self, workspace_id: str, node_id: str) -> Dict[str, Any]:
        _validate_id(node_id, "node ID")
        current = self.current_nodes(workspace_id)
        if node_id not in current:
            raise GraphLedgerError("node_not_found", f"Graph node not found: {node_id}")
        previous = current[node_id]
        if not previous["active"]:
            return {"action": "duplicate_no_change", "node": deepcopy(previous)}
        draft = {
            "node_id": node_id,
            "node_type": previous["node_type"],
            "label": previous["label"],
            "properties": previous["properties"],
            "active": False,
            "provenance": previous["provenance"],
        }
        return self.add_node(workspace_id, draft)

    def build(self, workspace_id: str) -> Dict[str, Any]:
        """Idempotently derive graph records from current Claim and Evidence ledgers."""
        self.ensure(workspace_id)
        claims = ClaimLedger(self.workspace_store)
        current_claims = claims.current_claims(workspace_id)
        current_links = claims.current_links(workspace_id)
        evidence_items = self.workspace_store.read_evidence_ledger(workspace_id).get("items", {})
        actions = {"nodes_created": 0, "nodes_revised": 0, "edges_created": 0, "edges_revised": 0, "duplicates": 0}

        def count(kind: str, result: Mapping[str, Any]) -> None:
            action = str(result["action"])
            if action == "duplicate_no_change":
                actions["duplicates"] += 1
            else:
                actions[f"{kind}_{action}"] += 1

        for claim_id in sorted(current_claims):
            claim = current_claims[claim_id]
            if claim.get("review_status") == "rejected":
                continue
            result = self.add_node(
                workspace_id,
                {
                    "node_id": claim_id,
                    "node_type": "claim",
                    "label": claim["normalized_claim"],
                    "properties": {
                        "claim_revision_id": claim["revision_id"],
                        "review_status": claim["review_status"],
                        "subject": claim["subject"],
                        "predicate": claim["predicate"],
                        "object": claim["object"],
                        "scope": claim["scope"],
                    },
                    "active": True,
                    "provenance": {
                        "origin": "computed",
                        "method": "claim_ledger_projection_v1",
                        "source_refs": [{"claim_id": claim_id, "revision_id": claim["revision_id"]}],
                    },
                },
                default_origin="computed",
                default_method="claim_ledger_projection_v1",
            )
            count("nodes", result)

            for variable in claim.get("scope", {}).get("variables", []):
                variable_node = self.add_node(
                    workspace_id,
                    {
                        "node_type": "variable",
                        "label": variable,
                        "properties": {"canonical_label": _canonical_text(variable)},
                        "active": True,
                        "provenance": {
                            "origin": "extracted",
                            "method": "claim_scope_variables_v1",
                            "source_refs": [],
                        },
                    },
                    default_origin="extracted",
                    default_method="claim_scope_variables_v1",
                )
                count("nodes", variable_node)
                variable_id = variable_node["node"]["node_id"]
                edge = self.add_edge(
                    workspace_id,
                    {
                        "source_node_id": claim_id,
                        "target_node_id": variable_id,
                        "relation": "mentions_variable",
                        "relation_origin": "extracted",
                        "active": True,
                        "properties": {},
                        "provenance": {
                            "method": "claim_scope_variables_v1",
                            "source_refs": [{"claim_id": claim_id, "revision_id": claim["revision_id"]}],
                        },
                    },
                    default_origin="extracted",
                    default_method="claim_scope_variables_v1",
                )
                count("edges", edge)

            for source_ref in claim.get("source_refs", []):
                source_id, node_type, label, properties = _source_node(source_ref, evidence_items)
                source_node = self.add_node(
                    workspace_id,
                    {
                        "node_id": source_id,
                        "node_type": node_type,
                        "label": label,
                        "properties": properties,
                        "active": True,
                        "provenance": {
                            "origin": "computed",
                            "method": "source_reference_projection_v1",
                            "source_refs": [source_ref],
                        },
                    },
                    default_origin="computed",
                    default_method="source_reference_projection_v1",
                )
                count("nodes", source_node)
                edge = self.add_edge(
                    workspace_id,
                    {
                        "source_node_id": claim_id,
                        "target_node_id": source_id,
                        "relation": "grounded_in",
                        "relation_origin": "computed",
                        "active": True,
                        "properties": {},
                        "provenance": {
                            "method": "claim_source_projection_v1",
                            "source_refs": [{"claim_id": claim_id, "revision_id": claim["revision_id"]}, source_ref],
                        },
                    },
                    default_origin="computed",
                    default_method="claim_source_projection_v1",
                )
                count("edges", edge)

        for link_id in sorted(current_links):
            link = current_links[link_id]
            claim = current_claims.get(str(link.get("claim_id") or ""))
            if claim is None or claim.get("review_status") == "rejected" or link.get("review_status") == "rejected":
                continue
            source_ref = link["source_ref"]
            source_id, node_type, label, properties = _source_node(source_ref, evidence_items)
            source_node = self.add_node(
                workspace_id,
                {
                    "node_id": source_id,
                    "node_type": node_type,
                    "label": label,
                    "properties": properties,
                    "active": True,
                    "provenance": {
                        "origin": "computed",
                        "method": "source_reference_projection_v1",
                        "source_refs": [source_ref],
                    },
                },
                default_origin="computed",
                default_method="source_reference_projection_v1",
            )
            count("nodes", source_node)
            relation_origin = "curated" if link.get("origin") == "human" else "extracted"
            edge = self.add_edge(
                workspace_id,
                {
                    "source_node_id": source_id,
                    "target_node_id": link["claim_id"],
                    "relation": link["relation"],
                    "relation_origin": relation_origin,
                    "active": True,
                    "properties": {"rationale": link["rationale"]},
                    "provenance": {
                        "method": "claim_evidence_link_projection_v1",
                        "source_refs": [
                            {"link_id": link_id, "revision_id": link["revision_id"]},
                            source_ref,
                        ],
                    },
                },
                default_origin=relation_origin,
                default_method="claim_evidence_link_projection_v1",
            )
            count("edges", edge)

        integrity = self.check(workspace_id)
        return {
            "workspace_id": workspace_id,
            **actions,
            "node_count": integrity["node_count"],
            "edge_count": integrity["edge_count"],
            "integrity": integrity,
        }

    def current_nodes(self, workspace_id: str) -> Dict[str, Dict[str, Any]]:
        self.workspace_store.load(workspace_id)
        path = self.workspace_store.workspace_dir(workspace_id) / NODES_FILENAME
        return _current_revisions(_read_jsonl(path) if path.exists() else [], "node_id", "Graph node")

    def current_edges(self, workspace_id: str) -> Dict[str, Dict[str, Any]]:
        self.workspace_store.load(workspace_id)
        path = self.workspace_store.workspace_dir(workspace_id) / EDGES_FILENAME
        return _current_revisions(_read_jsonl(path) if path.exists() else [], "edge_id", "Graph edge")

    def check(self, workspace_id: str) -> Dict[str, Any]:
        nodes = self.current_nodes(workspace_id)
        edges = self.current_edges(workspace_id)
        active_nodes = {key: value for key, value in nodes.items() if value["active"]}
        active_edges = {key: value for key, value in edges.items() if value["active"]}
        errors: List[Dict[str, str]] = []
        for edge_id, edge in sorted(active_edges.items()):
            for field in ("source_node_id", "target_node_id"):
                endpoint = str(edge[field])
                if endpoint not in active_nodes:
                    errors.append(
                        {
                            "code": "dangling_endpoint",
                            "edge_id": edge_id,
                            "field": field,
                            "node_id": endpoint,
                        }
                    )
        return {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "workspace_id": workspace_id,
            "status": "valid" if not errors else "invalid",
            "node_count": len(active_nodes),
            "edge_count": len(active_edges),
            "retired_node_count": len(nodes) - len(active_nodes),
            "retired_edge_count": len(edges) - len(active_edges),
            "errors": errors,
        }

    def snapshot(self, workspace_id: str, *, require_valid: bool = True) -> Dict[str, Any]:
        available = self.available(workspace_id)
        if not available:
            return {
                "schema_version": GRAPH_SCHEMA_VERSION,
                "workspace_id": workspace_id,
                "capability_status": "not_implemented",
                "entities": [],
                "relations": [],
            }
        integrity = self.check(workspace_id)
        if require_valid and integrity["status"] != "valid":
            first = integrity["errors"][0]
            raise GraphLedgerError(
                "graph_invalid",
                f"Graph integrity failed: {first['code']} for {first.get('edge_id', '')}",
            )
        nodes = self.current_nodes(workspace_id)
        edges = self.current_edges(workspace_id)
        return {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "workspace_id": workspace_id,
            "capability_status": "available",
            "entities": [deepcopy(nodes[key]) for key in sorted(nodes) if nodes[key]["active"]],
            "relations": [deepcopy(edges[key]) for key in sorted(edges) if edges[key]["active"]],
            "integrity": integrity,
        }

    def neighbors(
        self,
        workspace_id: str,
        node_id: str,
        *,
        direction: str = "any",
        include_inferred: bool = False,
        origins: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        nodes, edges = self._query_state(workspace_id, include_inferred, origins)
        if node_id not in nodes:
            raise GraphLedgerError("node_not_found", f"Graph node not found: {node_id}")
        if direction not in {"any", "in", "out"}:
            raise GraphLedgerError("schema_invalid", f"Unsupported direction: {direction}")
        selected_edges = []
        neighbor_ids: Set[str] = set()
        for edge in edges.values():
            is_out = edge["source_node_id"] == node_id
            is_in = edge["target_node_id"] == node_id
            if (direction in {"any", "out"} and is_out) or (direction in {"any", "in"} and is_in):
                selected_edges.append(deepcopy(edge))
                neighbor_ids.add(edge["target_node_id"] if is_out else edge["source_node_id"])
        return {
            "workspace_id": workspace_id,
            "seed": deepcopy(nodes[node_id]),
            "nodes": [deepcopy(nodes[key]) for key in sorted(neighbor_ids)],
            "edges": sorted(selected_edges, key=lambda value: value["edge_id"]),
        }

    def path(
        self,
        workspace_id: str,
        source_node_id: str,
        target_node_id: str,
        *,
        max_hops: int = 4,
        include_inferred: bool = False,
        origins: Optional[Iterable[str]] = None,
        direction: str = "out",
    ) -> Dict[str, Any]:
        if max_hops < 1 or max_hops > 12:
            raise GraphLedgerError("schema_invalid", "max_hops must be between 1 and 12.")
        if direction not in {"out", "any"}:
            raise GraphLedgerError("schema_invalid", "path direction must be out or any.")
        nodes, edges = self._query_state(workspace_id, include_inferred, origins)
        for node_id in (source_node_id, target_node_id):
            if node_id not in nodes:
                raise GraphLedgerError("node_not_found", f"Graph node not found: {node_id}")
        adjacency: Dict[str, List[Tuple[str, str]]] = {key: [] for key in nodes}
        for edge_id, edge in edges.items():
            adjacency[edge["source_node_id"]].append((edge["target_node_id"], edge_id))
            if direction == "any":
                adjacency[edge["target_node_id"]].append((edge["source_node_id"], edge_id))
        queue = deque([(source_node_id, [source_node_id], [])])
        visited = {source_node_id}
        found_nodes: List[str] = []
        found_edges: List[str] = []
        while queue:
            current, node_path, edge_path = queue.popleft()
            if current == target_node_id:
                found_nodes, found_edges = node_path, edge_path
                break
            if len(edge_path) >= max_hops:
                continue
            for neighbor, edge_id in sorted(adjacency[current]):
                if neighbor in visited:
                    continue
                visited.add(neighbor)
                queue.append((neighbor, [*node_path, neighbor], [*edge_path, edge_id]))
        return {
            "workspace_id": workspace_id,
            "source_node_id": source_node_id,
            "target_node_id": target_node_id,
            "max_hops": max_hops,
            "found": bool(found_nodes),
            "nodes": [deepcopy(nodes[key]) for key in found_nodes],
            "edges": [deepcopy(edges[key]) for key in found_edges],
        }

    def subgraph(
        self,
        workspace_id: str,
        seeds: Sequence[str],
        *,
        max_hops: int = 1,
        include_inferred: bool = False,
        origins: Optional[Iterable[str]] = None,
        node_types: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        if not seeds:
            raise GraphLedgerError("schema_invalid", "subgraph requires at least one seed.")
        if max_hops < 0 or max_hops > 12:
            raise GraphLedgerError("schema_invalid", "max_hops must be between 0 and 12.")
        nodes, edges = self._query_state(workspace_id, include_inferred, origins)
        for seed in seeds:
            if seed not in nodes:
                raise GraphLedgerError("node_not_found", f"Graph node not found: {seed}")
        selected = set(seeds)
        frontier = set(seeds)
        for _ in range(max_hops):
            next_frontier: Set[str] = set()
            for edge in edges.values():
                if edge["source_node_id"] in frontier:
                    next_frontier.add(edge["target_node_id"])
                if edge["target_node_id"] in frontier:
                    next_frontier.add(edge["source_node_id"])
            next_frontier -= selected
            selected.update(next_frontier)
            frontier = next_frontier
            if not frontier:
                break
        allowed_types = set(node_types or [])
        visible = selected if not allowed_types else {key for key in selected if nodes[key]["node_type"] in allowed_types or key in seeds}
        selected_edges = [
            deepcopy(edge)
            for edge in edges.values()
            if edge["source_node_id"] in visible and edge["target_node_id"] in visible
        ]
        return {
            "workspace_id": workspace_id,
            "seeds": list(seeds),
            "nodes": [deepcopy(nodes[key]) for key in sorted(visible)],
            "edges": sorted(selected_edges, key=lambda value: value["edge_id"]),
        }

    def evidence_for(
        self,
        workspace_id: str,
        claim_id: str,
        *,
        include_inferred: bool = False,
    ) -> Dict[str, Any]:
        result = self.neighbors(
            workspace_id,
            claim_id,
            direction="any",
            include_inferred=include_inferred,
        )
        evidence_ids = {
            node["node_id"]
            for node in result["nodes"]
            if node["node_type"] in {"evidence", "evidence_span"}
        }
        return {
            "workspace_id": workspace_id,
            "claim": result["seed"],
            "evidence": [node for node in result["nodes"] if node["node_id"] in evidence_ids],
            "relations": [
                edge
                for edge in result["edges"]
                if edge["source_node_id"] in evidence_ids or edge["target_node_id"] in evidence_ids
            ],
        }

    def _query_state(
        self,
        workspace_id: str,
        include_inferred: bool,
        origins: Optional[Iterable[str]],
    ) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        integrity = self.check(workspace_id)
        if integrity["status"] != "valid":
            raise GraphLedgerError("graph_invalid", "Graph integrity check failed before query.")
        nodes = {key: value for key, value in self.current_nodes(workspace_id).items() if value["active"]}
        edges = {key: value for key, value in self.current_edges(workspace_id).items() if value["active"]}
        selected_origins = set(origins or [])
        invalid = selected_origins - RELATION_ORIGINS
        if invalid:
            raise GraphLedgerError("schema_invalid", f"Unsupported relation origin: {sorted(invalid)[0]}")
        if selected_origins:
            edges = {key: value for key, value in edges.items() if value["relation_origin"] in selected_origins}
        elif not include_inferred:
            edges = {key: value for key, value in edges.items() if value["relation_origin"] != "inferred"}
        return nodes, edges


def _source_node(
    source_ref: Mapping[str, Any], evidence_items: Mapping[str, Any]
) -> Tuple[str, str, str, Dict[str, Any]]:
    evidence_id = str(source_ref.get("evidence_id") or "")
    if evidence_id:
        item = evidence_items.get(evidence_id) or {}
        if not isinstance(item, Mapping):
            item = {}
        return (
            evidence_id,
            "evidence",
            str(item.get("title") or evidence_id),
            {
                "state": item.get("state"),
                "source": item.get("source"),
                "url": item.get("url"),
            },
        )
    span_id = str(source_ref.get("span_id") or "")
    if span_id:
        return (
            span_id,
            "evidence_span",
            span_id,
            {
                "document_id": source_ref.get("document_id"),
                "page_start": source_ref.get("page_start"),
                "page_end": source_ref.get("page_end"),
                "char_start": source_ref.get("char_start"),
                "char_end": source_ref.get("char_end"),
            },
        )
    raise GraphLedgerError("source_not_found", "Graph provenance source has no evidence_id or span_id.")


def _normalize_node_draft(
    draft: Mapping[str, Any], *, default_origin: str, default_method: str
) -> Dict[str, Any]:
    if not isinstance(draft, Mapping):
        raise GraphLedgerError("schema_invalid", "Graph node draft must be an object.")
    node_type = str(draft.get("node_type") or "")
    if node_type not in NODE_TYPES:
        raise GraphLedgerError("schema_invalid", f"Unsupported node_type: {node_type}")
    label = str(draft.get("label") or "").strip()
    if not label:
        raise GraphLedgerError("schema_invalid", "Graph node label must not be empty.")
    properties = draft.get("properties") or {}
    if not isinstance(properties, Mapping):
        raise GraphLedgerError("schema_invalid", "Graph node properties must be an object.")
    provenance = _normalize_provenance(
        draft.get("provenance"), default_origin=default_origin, default_method=default_method
    )
    return {
        "node_type": node_type,
        "label": label,
        "properties": deepcopy(dict(properties)),
        "active": bool(draft.get("active", True)),
        "provenance": provenance,
    }


def _normalize_edge_draft(
    draft: Mapping[str, Any], *, default_origin: str, default_method: str
) -> Dict[str, Any]:
    if not isinstance(draft, Mapping):
        raise GraphLedgerError("schema_invalid", "Graph edge draft must be an object.")
    source = str(draft.get("source_node_id") or "")
    target = str(draft.get("target_node_id") or "")
    _validate_id(source, "source node ID")
    _validate_id(target, "target node ID")
    relation = str(draft.get("relation") or "")
    if not _SAFE_RELATION.fullmatch(relation):
        raise GraphLedgerError("schema_invalid", f"Invalid graph relation: {relation!r}")
    relation_origin = str(draft.get("relation_origin") or default_origin)
    if relation_origin not in RELATION_ORIGINS:
        raise GraphLedgerError("schema_invalid", f"Unsupported relation_origin: {relation_origin}")
    properties = draft.get("properties") or {}
    if not isinstance(properties, Mapping):
        raise GraphLedgerError("schema_invalid", "Graph edge properties must be an object.")
    provenance = _normalize_provenance(
        draft.get("provenance"),
        default_origin=relation_origin,
        default_method=default_method,
        require_source_ref=True,
    )
    return {
        "source_node_id": source,
        "target_node_id": target,
        "relation": relation,
        "relation_origin": relation_origin,
        "properties": deepcopy(dict(properties)),
        "active": bool(draft.get("active", True)),
        "provenance": provenance,
    }


def _normalize_provenance(
    value: Any,
    *,
    default_origin: str,
    default_method: str,
    require_source_ref: bool = False,
) -> Dict[str, Any]:
    value = value or {}
    if not isinstance(value, Mapping):
        raise GraphLedgerError("schema_invalid", "Graph provenance must be an object.")
    origin = str(value.get("origin") or default_origin)
    if origin not in RELATION_ORIGINS:
        raise GraphLedgerError("schema_invalid", f"Unsupported provenance origin: {origin}")
    method = str(value.get("method") or default_method).strip()
    if not method:
        raise GraphLedgerError("schema_invalid", "Graph provenance method must not be empty.")
    raw_refs = value.get("source_refs") or []
    if not isinstance(raw_refs, list):
        raise GraphLedgerError("schema_invalid", "Graph provenance source_refs must be an array.")
    if require_source_ref and not raw_refs:
        raise GraphLedgerError(
            "schema_invalid", "Graph edge provenance requires at least one source_ref."
        )
    refs: List[Dict[str, Any]] = []
    for raw in raw_refs:
        if not isinstance(raw, Mapping) or not raw:
            raise GraphLedgerError("schema_invalid", "Each graph source_ref must be a non-empty object.")
        normalized = deepcopy(dict(raw))
        if normalized not in refs:
            refs.append(normalized)
    refs.sort(key=lambda item: _digest(item))
    return {"origin": origin, "method": method, "source_refs": refs}


def _stable_node_id(value: Mapping[str, Any]) -> str:
    node_type = str(value["node_type"])
    prefix = {
        "variable": "VAR",
        "dataset": "DATASET",
        "observation": "OBS",
        "event": "EVENT",
        "document": "DOCNODE",
    }.get(node_type, "NODE")
    identity = {
        "node_type": node_type,
        "label": _canonical_text(value["label"]),
        "identity": value.get("properties", {}).get("identity"),
    }
    return f"{prefix}-{_digest(identity)[:20]}"


def _stable_edge_id(value: Mapping[str, Any]) -> str:
    identity = {
        "source_node_id": value["source_node_id"],
        "target_node_id": value["target_node_id"],
        "relation": value["relation"],
        "relation_origin": value["relation_origin"],
        "method": value["provenance"]["method"],
    }
    return f"GE-{_digest(identity)[:20]}"


def _same_current_record(previous: Mapping[str, Any], body: Mapping[str, Any]) -> bool:
    prior_body = {
        key: value
        for key, value in previous.items()
        if key not in {"schema_version", "revision_id", "revision", "previous_revision_id", "created_at"}
    }
    return prior_body == dict(body)


def _current_revisions(
    records: Sequence[Mapping[str, Any]], id_key: str, label: str
) -> Dict[str, Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for raw in records:
        value = deepcopy(dict(raw))
        if value.get("schema_version") != GRAPH_SCHEMA_VERSION:
            raise GraphLedgerError("ledger_invalid", f"Unsupported {label} schema version.")
        identifier = str(value.get(id_key) or "")
        _validate_id(identifier, id_key)
        grouped.setdefault(identifier, []).append(value)
    current: Dict[str, Dict[str, Any]] = {}
    for identifier, values in grouped.items():
        ordered = sorted(values, key=lambda item: int(item.get("revision") or 0))
        previous_revision_id = None
        for expected, value in enumerate(ordered, start=1):
            if value.get("revision") != expected:
                raise GraphLedgerError("ledger_invalid", f"{label} revisions are not contiguous: {identifier}")
            if value.get("previous_revision_id") != previous_revision_id:
                raise GraphLedgerError("ledger_invalid", f"{label} revision chain is invalid: {identifier}")
            expected_revision_id = _revision_id(identifier, expected, value)
            if value.get("revision_id") != expected_revision_id:
                raise GraphLedgerError("ledger_invalid", f"{label} revision hash is invalid: {identifier}")
            previous_revision_id = str(value["revision_id"])
        current[identifier] = ordered[-1]
    return current


def _revision_id(identifier: str, revision: int, record: Mapping[str, Any]) -> str:
    payload = {
        key: value
        for key, value in record.items()
        if key not in {"revision_id", "created_at"}
    }
    return f"GREV-{_digest({'id': identifier, 'revision': revision, 'record': payload})[:20]}"


def _canonical_text(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _validate_id(value: str, label: str) -> None:
    if not _SAFE_ID.fullmatch(str(value or "")):
        raise GraphLedgerError("schema_invalid", f"Invalid {label}: {value!r}")


def _append_jsonl(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    values: List[Dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise GraphLedgerError("ledger_invalid", f"Invalid JSONL at {path}:{line_number}: {exc}") from exc
        if not isinstance(value, dict):
            raise GraphLedgerError("ledger_invalid", f"Expected object at {path}:{line_number}.")
        values.append(value)
    return values
