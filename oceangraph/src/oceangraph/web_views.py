from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from .claim_ledger import ClaimLedger
from .graph_ledger import GraphLedger
from .workspace import WorkspaceStore


VIEW_KINDS = ("evidence", "graph", "gaps", "hypotheses", "observations")
MAX_GRAPH_NODES = 120
MAX_GRAPH_EDGES = 240


class ResearchViewError(ValueError):
    pass


class ResearchViewBuilder:
    def __init__(self, store: WorkspaceStore):
        self.store = store

    def availability(self, workspace_id: str) -> Dict[str, Any]:
        workspace = self.store.load(workspace_id)
        artifacts = workspace.get("artifacts") or {}
        claims = ClaimLedger(self.store).current_claims(workspace_id)
        nodes = GraphLedger(self.store).current_nodes(workspace_id)
        ledger = self.store.read_evidence_ledger(workspace_id)
        return {
            "evidence": bool((ledger.get("items") or {}) or claims),
            "graph": bool(nodes),
            "gaps": self._registered_file(workspace_id, artifacts, "latest_gap_map_view") is not None,
            "hypotheses": self._registered_file(workspace_id, artifacts, "latest_hypothesis_cards") is not None,
            "observations": self._registered_file(workspace_id, artifacts, "latest_observation_plan") is not None,
        }

    def build(self, workspace_id: str, kind: str) -> Dict[str, Any]:
        if kind not in VIEW_KINDS:
            raise ResearchViewError(f"Unsupported research view: {kind}")
        builders = {
            "evidence": self._evidence_view,
            "graph": self._graph_view,
            "gaps": self._gap_view,
            "hypotheses": self._hypothesis_view,
            "observations": self._observation_view,
        }
        return builders[kind](workspace_id)

    def _evidence_view(self, workspace_id: str) -> Dict[str, Any]:
        ledger = self.store.read_evidence_ledger(workspace_id)
        claims = ClaimLedger(self.store).current_claims(workspace_id)
        links = ClaimLedger(self.store).current_links(workspace_id)
        evidence = []
        for evidence_id, item in sorted((ledger.get("items") or {}).items()):
            evidence.append(
                {
                    "evidence_id": evidence_id,
                    "title": str(item.get("title") or evidence_id),
                    "state": str(item.get("state") or "unreviewed"),
                    "source": str(item.get("source") or "unknown"),
                    "type": str(item.get("type") or "unknown"),
                    "provider": str(item.get("provider") or "unknown"),
                    "url": str(item.get("url") or ""),
                    "occurrence_count": len(item.get("occurrences") or []),
                    "annotation_count": len(item.get("annotations") or []),
                }
            )
        claim_rows = []
        for claim_id, claim in sorted(claims.items()):
            source_ids = []
            for ref in claim.get("source_refs") or []:
                if isinstance(ref, Mapping):
                    value = ref.get("evidence_id") or ref.get("document_id") or ref.get("span_id")
                else:
                    value = ref
                if value and str(value) not in source_ids:
                    source_ids.append(str(value))
            claim_rows.append(
                {
                    "claim_id": claim_id,
                    "statement": str(claim.get("normalized_claim") or claim.get("quoted_claim") or claim_id),
                    "subject": str(claim.get("subject") or ""),
                    "predicate": str(claim.get("predicate") or ""),
                    "object": str(claim.get("object") or ""),
                    "modality": str(claim.get("modality") or "unknown"),
                    "review_status": str(claim.get("review_status") or "unknown"),
                    "source_ids": source_ids,
                    "revision": int(claim.get("revision") or 1),
                }
            )
        link_rows = []
        for link_id, link in sorted(links.items()):
            source_ref = link.get("source_ref")
            if isinstance(source_ref, Mapping):
                source_id = source_ref.get("evidence_id") or source_ref.get("document_id") or source_ref.get("span_id")
            else:
                source_id = source_ref
            link_rows.append(
                {
                    "link_id": link_id,
                    "claim_id": str(link.get("claim_id") or ""),
                    "source_id": str(source_id or ""),
                    "relation": str(link.get("relation") or "related"),
                    "review_status": str(link.get("review_status") or "unknown"),
                }
            )
        status = "available" if evidence or claim_rows else "empty"
        return self._view(
            workspace_id,
            "evidence",
            status,
            "Evidence & Claims",
            {
                "evidence": len(evidence),
                "claims": len(claim_rows),
                "links": len(link_rows),
                "pinned": sum(1 for item in evidence if item["state"] == "pinned"),
            },
            {
                "evidence": evidence,
                "claims": claim_rows,
                "links": link_rows,
            },
            [
                "Evidence state is a Workspace review decision, not a truth label.",
                "Claim modality and exact source links must remain visible when interpreting a statement.",
            ],
            {"source": "Workspace evidence and append-only Claim ledgers"},
        )

    def _graph_view(self, workspace_id: str) -> Dict[str, Any]:
        graph = GraphLedger(self.store)
        current_nodes = graph.current_nodes(workspace_id)
        current_edges = graph.current_edges(workspace_id)
        active_nodes = [item for _, item in sorted(current_nodes.items()) if item.get("active")]
        active_ids = {str(item.get("node_id")) for item in active_nodes}
        active_edges = [
            item
            for _, item in sorted(current_edges.items())
            if item.get("active")
            and str(item.get("source_node_id")) in active_ids
            and str(item.get("target_node_id")) in active_ids
        ]
        selected_nodes = active_nodes[:MAX_GRAPH_NODES]
        selected_ids = {str(item.get("node_id")) for item in selected_nodes}
        selected_edges = [
            item
            for item in active_edges
            if str(item.get("source_node_id")) in selected_ids
            and str(item.get("target_node_id")) in selected_ids
        ][:MAX_GRAPH_EDGES]
        nodes = [
            {
                "node_id": str(item["node_id"]),
                "node_type": str(item["node_type"]),
                "label": str(item["label"]),
                "origin": str((item.get("provenance") or {}).get("origin") or "unknown"),
                "method": str((item.get("provenance") or {}).get("method") or "unknown"),
                "source_ref_count": len((item.get("provenance") or {}).get("source_refs") or []),
            }
            for item in selected_nodes
        ]
        edges = [
            {
                "edge_id": str(item["edge_id"]),
                "source": str(item["source_node_id"]),
                "target": str(item["target_node_id"]),
                "relation": str(item["relation"]),
                "origin": str(item.get("relation_origin") or (item.get("provenance") or {}).get("origin") or "unknown"),
            }
            for item in selected_edges
        ]
        by_type: Dict[str, int] = {}
        for item in active_nodes:
            key = str(item.get("node_type") or "unknown")
            by_type[key] = by_type.get(key, 0) + 1
        status = "available" if active_nodes else "empty"
        return self._view(
            workspace_id,
            "graph",
            status,
            "Research-derived Graph",
            {
                "nodes": len(active_nodes),
                "edges": len(active_edges),
                "displayed_nodes": len(nodes),
                "displayed_edges": len(edges),
                "by_type": by_type,
            },
            {"nodes": nodes, "edges": edges},
            [
                "This graph is research-derived and does not write back to the hosted OceanGraph service.",
                "Inferred and computed relations remain visually distinct from extracted or curated relations.",
                *(["The browser view is truncated; use graph commands for the complete graph."] if len(active_nodes) > len(nodes) or len(active_edges) > len(edges) else []),
            ],
            {"source": "Workspace append-only graph revisions", "truncated": len(active_nodes) > len(nodes) or len(active_edges) > len(edges)},
        )

    def _gap_view(self, workspace_id: str) -> Dict[str, Any]:
        workspace = self.store.load(workspace_id)
        artifacts = workspace.get("artifacts") or {}
        view = self._read_registered_json(
            workspace_id, artifacts, "latest_gap_map_view", required=False
        )
        gap_map = self._read_registered_json(workspace_id, artifacts, "latest_gap_map", required=False) or {}
        if view is None:
            return self._empty_view(workspace_id, "gaps", "Research Gap Map", "No Gap Map has been generated in this Workspace.")
        records = list(view.get("records") or [])
        by_status: Dict[str, int] = {}
        for record in records:
            key = str(record.get("status") or "unknown")
            by_status[key] = by_status.get(key, 0) + 1
        candidates = []
        for item in gap_map.get("candidate_gaps") or []:
            candidates.append(
                {
                    "gap_id": str(item.get("gap_id") or item.get("cell_id") or ""),
                    "dimensions": deepcopy(
                        dict(item.get("dimensions") or item.get("coordinates") or {})
                    ),
                    "status": str(item.get("status") or "candidate"),
                    "dataset_ids": [str(value) for value in item.get("dataset_ids") or []],
                    "evidence_ids": [str(value) for value in item.get("evidence_ids") or []],
                    "reason": str(
                        item.get("reason")
                        or item.get("gap_statement")
                        or "Limited Workspace coverage with a matching catalog dataset."
                    ),
                }
            )
        return self._view(
            workspace_id,
            "gaps",
            "available",
            "Research Gap Map",
            {
                "cells": len(records),
                "candidate_gaps": len(candidates),
                "by_status": by_status,
            },
            {
                "axes": [str(value) for value in view.get("axes") or []],
                "legend": deepcopy(list(view.get("legend") or [])),
                "records": deepcopy(records),
                "candidate_gaps": candidates,
            },
            [str(value) for value in gap_map.get("limitations") or []]
            + ["A candidate gap describes this Workspace and search denominator; it is not proof of global novelty."],
            {
                "gap_map_id": view.get("gap_map_id"),
                "source_scope": deepcopy(gap_map.get("source_scope") or {}),
            },
        )

    def _hypothesis_view(self, workspace_id: str) -> Dict[str, Any]:
        workspace = self.store.load(workspace_id)
        artifact = self._read_registered_json(
            workspace_id, workspace.get("artifacts") or {}, "latest_hypothesis_cards", required=False
        )
        if artifact is None:
            return self._empty_view(workspace_id, "hypotheses", "Hypothesis Cards", "No Hypothesis Cards have been generated in this Workspace.")
        cards = []
        limitations = []
        for item in artifact.get("cards") or []:
            assessments = item.get("assessments") or {}
            data_feasibility = assessments.get("data_feasibility") or {}
            card_limitations = [str(value) for value in item.get("coverage_limitations") or []]
            limitations.extend(card_limitations)
            cards.append(
                {
                    "card_id": str(item.get("card_id") or ""),
                    "status": str(item.get("status") or "unknown"),
                    "generation_path": str(item.get("generation_path") or "unknown"),
                    "statement": str(item.get("statement") or ""),
                    "prediction": str(item.get("testable_prediction") or ""),
                    "disconfirmation_condition": str(item.get("disconfirmation_condition") or ""),
                    "mechanism_chain": [str(value) for value in item.get("mechanism_chain") or []],
                    "observables": deepcopy(list(item.get("required_observables") or [])),
                    "evidence_ids": [str(value) for value in item.get("source_evidence_ids") or []],
                    "novelty_risk": str(assessments.get("novelty_risk") or "indeterminate"),
                    "data_feasibility": str(data_feasibility.get("status") or "unavailable"),
                    "coverage_limitations": card_limitations,
                }
            )
        return self._view(
            workspace_id,
            "hypotheses",
            "available" if cards else "empty",
            "Hypothesis Cards",
            {
                "cards": len(cards),
                "recommended": sum(1 for item in cards if item["status"] == "recommended"),
                "generation_status": artifact.get("status"),
            },
            {"goal": artifact.get("goal"), "cards": cards},
            sorted(set(limitations)) + ["A recommended card is testable and traceable; it is not established as true or globally novel."],
            {"generation_id": artifact.get("generation_id"), "created_at": artifact.get("created_at")},
        )

    def _observation_view(self, workspace_id: str) -> Dict[str, Any]:
        workspace = self.store.load(workspace_id)
        plan = self._read_registered_json(
            workspace_id, workspace.get("artifacts") or {}, "latest_observation_plan", required=False
        )
        if plan is None:
            return self._empty_view(workspace_id, "observations", "Observation Plan", "No Observation Plan has been generated in this Workspace.")
        variables = []
        for item in plan.get("variables") or []:
            variables.append(
                {
                    "observable": str(item.get("observable") or ""),
                    "role": str(item.get("role") or "unknown"),
                    "availability": str(item.get("availability") or "missing"),
                    "unit": item.get("unit"),
                    "required_depth_m": deepcopy(item.get("required_depth_m") or {}),
                    "dataset_ids": [str(value) for value in item.get("dataset_ids") or []],
                    "sampling_frequency": str(item.get("sampling_frequency") or "expert confirmation required"),
                    "limitations": [str(value) for value in item.get("limitations") or []],
                    "expert_review_required": bool(item.get("expert_review_required", True)),
                }
            )
        by_availability: Dict[str, int] = {}
        for item in variables:
            by_availability[item["availability"]] = by_availability.get(item["availability"], 0) + 1
        return self._view(
            workspace_id,
            "observations",
            "available",
            "Observation Plan",
            {
                "variables": len(variables),
                "by_availability": by_availability,
                "new_observations": len(plan.get("new_observations") or []),
                "status": plan.get("status"),
            },
            {
                "hypothesis": deepcopy(plan.get("hypothesis") or {}),
                "scope": deepcopy(plan.get("scope") or {}),
                "variables": variables,
                "minimum_plan": deepcopy(plan.get("minimum_plan") or {}),
                "enhanced_plan": deepcopy(plan.get("enhanced_plan") or {}),
                "analysis_draft": deepcopy(plan.get("analysis_draft") or {}),
                "approvals": [str(value) for value in plan.get("approvals") or []],
            },
            [str(value) for value in plan.get("risks") or []]
            + ["Catalog matches do not guarantee usable observations at every requested place and time."],
            deepcopy(plan.get("provenance") or {}),
        )

    def _read_registered_json(
        self,
        workspace_id: str,
        artifacts: Mapping[str, Any],
        key: str,
        *,
        required: bool = True,
    ) -> Optional[Dict[str, Any]]:
        path = self._registered_file(workspace_id, artifacts, key)
        if path is None:
            if required:
                raise ResearchViewError(f"Workspace artifact is unavailable: {key}")
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ResearchViewError(f"Workspace artifact is unreadable: {key}") from exc
        if not isinstance(value, dict) or value.get("workspace_id") != workspace_id:
            raise ResearchViewError(f"Workspace artifact has invalid ownership: {key}")
        return value

    def _registered_file(
        self, workspace_id: str, artifacts: Mapping[str, Any], key: str
    ) -> Optional[Path]:
        raw = artifacts.get(key)
        if not raw:
            return None
        root = self.store.workspace_dir(workspace_id).resolve()
        path = Path(str(raw))
        resolved = (path if path.is_absolute() else root / path).resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise ResearchViewError(f"Workspace artifact escapes its root: {key}") from exc
        return resolved if resolved.is_file() else None

    @staticmethod
    def _view(
        workspace_id: str,
        kind: str,
        status: str,
        title: str,
        summary: Mapping[str, Any],
        data: Mapping[str, Any],
        limitations: list[str],
        provenance: Mapping[str, Any],
    ) -> Dict[str, Any]:
        return {
            "schema_version": "1.0",
            "workspace_id": workspace_id,
            "kind": kind,
            "status": status,
            "title": title,
            "summary": deepcopy(dict(summary)),
            "data": deepcopy(dict(data)),
            "limitations": list(dict.fromkeys(value for value in limitations if value)),
            "provenance": deepcopy(dict(provenance)),
        }

    def _empty_view(
        self, workspace_id: str, kind: str, title: str, reason: str
    ) -> Dict[str, Any]:
        return self._view(
            workspace_id,
            kind,
            "empty",
            title,
            {},
            {},
            [reason],
            {"source": "Workspace"},
        )
