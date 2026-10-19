from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .workspace import WorkspaceStore, stable_evidence_id, utc_now_iso


CLAIM_SCHEMA_VERSION = "1.0"
LINK_SCHEMA_VERSION = "1.0"
CLAIMS_FILENAME = "claims.jsonl"
LINKS_FILENAME = "claim-evidence-links.jsonl"

REVIEW_STATUSES = {
    "machine_extracted",
    "human_confirmed",
    "human_corrected",
    "rejected",
}
ORIGINS = {"human", "structured_import", "model_extracted"}
POLARITIES = {"affirmed", "negated", "uncertain"}
MODALITIES = {
    "observed",
    "associated",
    "causal",
    "projected",
    "hypothesized",
    "unknown",
}
LINK_RELATIONS = {"supports", "contradicts", "qualifies", "insufficient"}
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ClaimLedgerError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class ClaimLedger:
    """Append-only Claim and Claim-Evidence relation storage for one Workspace."""

    def __init__(self, workspace_store: WorkspaceStore):
        self.workspace_store = workspace_store

    def ensure(self, workspace_id: str) -> Path:
        workspace = self.workspace_store.load(workspace_id)
        root = self.workspace_store.workspace_dir(workspace_id)
        created = False
        for filename in (CLAIMS_FILENAME, LINKS_FILENAME):
            path = root / filename
            if not path.exists():
                path.write_text("", encoding="utf-8")
                created = True
        artifacts = workspace.get("artifacts") or {}
        expected = {
            "claims": CLAIMS_FILENAME,
            "claim_evidence_links": LINKS_FILENAME,
        }
        if any(artifacts.get(key) != value for key, value in expected.items()):
            self.workspace_store.register_artifacts(workspace_id, expected)
            created = True
        if created:
            self.workspace_store.append_event(
                workspace_id,
                "claim_ledger_initialized",
                {"claims": CLAIMS_FILENAME, "claim_evidence_links": LINKS_FILENAME},
            )
        return root

    def available(self, workspace_id: str) -> bool:
        root = self.workspace_store.workspace_dir(workspace_id)
        return (root / CLAIMS_FILENAME).is_file() and (root / LINKS_FILENAME).is_file()

    def add(
        self,
        workspace_id: str,
        draft: Mapping[str, Any],
        *,
        origin: Optional[str] = None,
    ) -> Dict[str, Any]:
        root = self.ensure(workspace_id)
        normalized = self._normalize_draft(
            workspace_id,
            draft,
            origin=origin,
            default_status=None,
        )
        current = self.current_claims(workspace_id)
        fingerprint = _claim_fingerprint(normalized)
        claim_id = f"C-{fingerprint[:20]}"
        matching = [
            value
            for value in current.values()
            if value.get("fingerprint_sha256") == fingerprint
            and value.get("review_status") != "rejected"
        ]
        if matching:
            existing = matching[0]
            merged_sources = _merge_source_refs(
                existing.get("source_refs") or [], normalized["source_refs"]
            )
            if merged_sources == existing.get("source_refs"):
                return {"action": "duplicate_no_change", "claim": deepcopy(existing)}
            record = deepcopy(existing)
            record.update(
                {
                    "revision": int(existing["revision"]) + 1,
                    "previous_revision_id": existing["revision_id"],
                    "source_refs": merged_sources,
                    "context_scope": _context_scope(merged_sources),
                    "origin": normalized["origin"],
                    "created_at": utc_now_iso(),
                }
            )
            record["revision_id"] = _revision_id(
                claim_id, int(record["revision"]), record
            )
            _append_jsonl(root / CLAIMS_FILENAME, record)
            self._claim_event(workspace_id, "claim_sources_merged", record)
            return {"action": "source_revision_added", "claim": deepcopy(record)}

        if claim_id in current:
            raise ClaimLedgerError(
                "claim_id_collision",
                f"Claim ID collision for fingerprint: {claim_id}",
            )
        now = utc_now_iso()
        record = {
            "schema_version": CLAIM_SCHEMA_VERSION,
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "revision_id": "",
            "revision": 1,
            "previous_revision_id": None,
            **normalized,
            "fingerprint_sha256": fingerprint,
            "created_at": now,
        }
        record["revision_id"] = _revision_id(claim_id, 1, record)
        _append_jsonl(root / CLAIMS_FILENAME, record)
        self._claim_event(workspace_id, "claim_created", record)
        return {"action": "created", "claim": deepcopy(record)}

    def import_candidates(
        self,
        workspace_id: str,
        payload: Mapping[str, Any],
        *,
        origin: str = "structured_import",
    ) -> Dict[str, Any]:
        candidates = payload.get("candidates")
        if not isinstance(candidates, list):
            raise ClaimLedgerError(
                "schema_invalid", "Candidate import requires a candidates array."
            )
        accepted: List[Dict[str, Any]] = []
        duplicates: List[Dict[str, Any]] = []
        rejected: List[Dict[str, Any]] = []
        for index, candidate in enumerate(candidates):
            if not isinstance(candidate, Mapping):
                rejected.append(
                    {
                        "index": index,
                        "code": "schema_invalid",
                        "message": "Candidate must be an object.",
                    }
                )
                continue
            draft = dict(candidate)
            source_ref = draft.pop("source_ref", None)
            if "source_refs" not in draft:
                draft["source_refs"] = [source_ref] if source_ref is not None else []
            try:
                result = self.add(workspace_id, draft, origin=origin)
            except ClaimLedgerError as exc:
                rejected.append(
                    {"index": index, "code": exc.code, "message": str(exc)}
                )
                continue
            row = {
                "index": index,
                "action": result["action"],
                "claim_id": result["claim"]["claim_id"],
                "revision": result["claim"]["revision"],
            }
            if result["action"] == "duplicate_no_change":
                duplicates.append(row)
            else:
                accepted.append(row)
        status = "success" if not rejected else ("failed" if not accepted and not duplicates else "partial")
        return {
            "status": status,
            "accepted_count": len(accepted),
            "duplicate_count": len(duplicates),
            "rejected_count": len(rejected),
            "accepted": accepted,
            "duplicates": duplicates,
            "rejected": rejected,
        }

    def revise(
        self,
        workspace_id: str,
        claim_id: str,
        draft: Mapping[str, Any],
        *,
        expected_revision: int,
    ) -> Dict[str, Any]:
        _validate_id(claim_id, "claim ID")
        root = self.ensure(workspace_id)
        current = self.current_claims(workspace_id)
        if claim_id not in current:
            raise ClaimLedgerError("claim_not_found", f"Claim not found: {claim_id}")
        previous = current[claim_id]
        if int(previous["revision"]) != int(expected_revision):
            raise ClaimLedgerError(
                "stale_revision",
                f"Expected revision {expected_revision}, current revision is {previous['revision']}.",
            )
        merged = {
            key: deepcopy(value)
            for key, value in previous.items()
            if key
            in {
                "quoted_claim",
                "normalized_claim",
                "synthesized_claim",
                "subject",
                "predicate",
                "object",
                "polarity",
                "modality",
                "scope",
                "source_refs",
                "review_status",
                "origin",
            }
        }
        merged.update(deepcopy(dict(draft)))
        if "origin" not in draft:
            merged["origin"] = "human"
        if "review_status" not in draft:
            merged["review_status"] = "human_corrected"
        normalized = self._normalize_draft(
            workspace_id,
            merged,
            origin=str(merged["origin"]),
            default_status="human_corrected",
        )
        fingerprint = _claim_fingerprint(normalized)
        for other_id, other in current.items():
            if (
                other_id != claim_id
                and other.get("review_status") != "rejected"
                and other.get("fingerprint_sha256") == fingerprint
            ):
                raise ClaimLedgerError(
                    "duplicate_claim",
                    f"Revision would duplicate existing Claim: {other_id}",
                )
        comparable = {
            key: previous.get(key)
            for key in normalized
        }
        if comparable == normalized and previous.get("fingerprint_sha256") == fingerprint:
            raise ClaimLedgerError("duplicate_no_change", "Revision does not change the Claim.")
        record = {
            "schema_version": CLAIM_SCHEMA_VERSION,
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "revision_id": "",
            "revision": int(previous["revision"]) + 1,
            "previous_revision_id": previous["revision_id"],
            **normalized,
            "fingerprint_sha256": fingerprint,
            "created_at": utc_now_iso(),
        }
        record["revision_id"] = _revision_id(
            claim_id, int(record["revision"]), record
        )
        _append_jsonl(root / CLAIMS_FILENAME, record)
        self._claim_event(workspace_id, "claim_revised", record)
        return deepcopy(record)

    def link(
        self,
        workspace_id: str,
        claim_id: str,
        draft: Mapping[str, Any],
    ) -> Dict[str, Any]:
        _validate_id(claim_id, "claim ID")
        root = self.ensure(workspace_id)
        claims = self.current_claims(workspace_id)
        if claim_id not in claims:
            raise ClaimLedgerError("claim_not_found", f"Claim not found: {claim_id}")
        claim = claims[claim_id]
        claim_revision_id = str(draft.get("claim_revision_id") or claim["revision_id"])
        history_ids = {
            value["revision_id"]
            for value in self.claim_history(workspace_id, claim_id)
        }
        if claim_revision_id not in history_ids:
            raise ClaimLedgerError(
                "dangling_claim_revision",
                f"Claim revision is not in Claim history: {claim_revision_id}",
            )
        relation = _required_enum(draft, "relation", LINK_RELATIONS)
        rationale = _required_text(draft, "rationale")
        source_value = draft.get("source_ref")
        if source_value is None:
            raise ClaimLedgerError("schema_invalid", "source_ref is required.")
        source_ref, _ = self._resolve_source_ref(workspace_id, source_value)
        review_status = str(draft.get("review_status") or "human_confirmed")
        if review_status not in REVIEW_STATUSES:
            raise ClaimLedgerError("schema_invalid", "Unsupported review_status.")
        origin = str(draft.get("origin") or "human")
        if origin not in ORIGINS:
            raise ClaimLedgerError("schema_invalid", "Unsupported origin.")
        identity = {
            "claim_id": claim_id,
            "source_ref": source_ref,
        }
        link_id = f"CEL-{_digest(identity)[:20]}"
        current = self.current_links(workspace_id)
        previous = current.get(link_id)
        if previous is not None:
            expected = draft.get("expected_revision")
            if expected is not None and int(expected) != int(previous["revision"]):
                raise ClaimLedgerError(
                    "stale_revision",
                    f"Expected link revision {expected}, current revision is {previous['revision']}.",
                )
            if all(
                previous.get(key) == value
                for key, value in {
                    "claim_revision_id": claim_revision_id,
                    "relation": relation,
                    "rationale": rationale,
                    "source_ref": source_ref,
                    "review_status": review_status,
                    "origin": origin,
                }.items()
            ):
                return {"action": "duplicate_no_change", "link": deepcopy(previous)}
            revision = int(previous["revision"]) + 1
            previous_revision_id = previous["revision_id"]
            action = "revised"
        else:
            revision = 1
            previous_revision_id = None
            action = "created"
        record = {
            "schema_version": LINK_SCHEMA_VERSION,
            "workspace_id": workspace_id,
            "link_id": link_id,
            "revision_id": "",
            "revision": revision,
            "previous_revision_id": previous_revision_id,
            "claim_id": claim_id,
            "claim_revision_id": claim_revision_id,
            "relation": relation,
            "rationale": rationale,
            "source_ref": source_ref,
            "context_scope": source_ref["source_type"],
            "review_status": review_status,
            "origin": origin,
            "created_at": utc_now_iso(),
        }
        record["revision_id"] = _revision_id(link_id, revision, record)
        _append_jsonl(root / LINKS_FILENAME, record)
        self.workspace_store.append_event(
            workspace_id,
            "claim_evidence_link_changed",
            {
                "link_id": link_id,
                "revision_id": record["revision_id"],
                "claim_id": claim_id,
                "relation": relation,
                "action": action,
            },
        )
        return {"action": action, "link": deepcopy(record)}

    def current_claims(self, workspace_id: str) -> Dict[str, Dict[str, Any]]:
        self.workspace_store.load(workspace_id)
        path = self.workspace_store.workspace_dir(workspace_id) / CLAIMS_FILENAME
        if not path.exists():
            return {}
        records = _read_jsonl(path)
        return _current_revisions(records, "claim_id", "Claim")

    def current_links(self, workspace_id: str) -> Dict[str, Dict[str, Any]]:
        self.workspace_store.load(workspace_id)
        path = self.workspace_store.workspace_dir(workspace_id) / LINKS_FILENAME
        if not path.exists():
            return {}
        records = _read_jsonl(path)
        return _current_revisions(records, "link_id", "Claim-Evidence Link")

    def claim_history(self, workspace_id: str, claim_id: str) -> List[Dict[str, Any]]:
        _validate_id(claim_id, "claim ID")
        self.workspace_store.load(workspace_id)
        path = self.workspace_store.workspace_dir(workspace_id) / CLAIMS_FILENAME
        values = [
            value
            for value in (_read_jsonl(path) if path.exists() else [])
            if value.get("claim_id") == claim_id
        ]
        if not values:
            raise ClaimLedgerError("claim_not_found", f"Claim not found: {claim_id}")
        _current_revisions(values, "claim_id", "Claim")
        return sorted(values, key=lambda value: int(value["revision"]))

    def show(self, workspace_id: str, claim_id: str) -> Dict[str, Any]:
        history = self.claim_history(workspace_id, claim_id)
        links = [
            value
            for value in self.current_links(workspace_id).values()
            if value.get("claim_id") == claim_id
        ]
        return {
            "claim": deepcopy(history[-1]),
            "history": deepcopy(history),
            "evidence_links": sorted(links, key=lambda value: value["link_id"]),
        }

    def snapshot(self, workspace_id: str) -> Dict[str, Any]:
        claims = self.current_claims(workspace_id)
        links = self.current_links(workspace_id)
        return {
            "schema_version": "1.0",
            "workspace_id": workspace_id,
            "items": [deepcopy(claims[key]) for key in sorted(claims)],
            "evidence_links": [deepcopy(links[key]) for key in sorted(links)],
        }

    def _normalize_draft(
        self,
        workspace_id: str,
        draft: Mapping[str, Any],
        *,
        origin: Optional[str],
        default_status: Optional[str],
    ) -> Dict[str, Any]:
        if not isinstance(draft, Mapping):
            raise ClaimLedgerError("schema_invalid", "Claim draft must be an object.")
        resolved: List[Dict[str, Any]] = []
        source_texts: List[str] = []
        raw_sources = draft.get("source_refs")
        if not isinstance(raw_sources, list) or not raw_sources:
            raise ClaimLedgerError(
                "schema_invalid", "Claim draft requires at least one source_refs item."
            )
        for raw in raw_sources:
            source_ref, text = self._resolve_source_ref(workspace_id, raw)
            resolved.append(source_ref)
            source_texts.append(text)
        resolved = _merge_source_refs([], resolved)
        quoted_claim = _required_text(draft, "quoted_claim")
        if not any(quoted_claim in text for text in source_texts):
            raise ClaimLedgerError(
                "quote_not_found", "quoted_claim is not an exact substring of any source."
            )
        normalized_claim = _required_text(draft, "normalized_claim")
        synthesized = draft.get("synthesized_claim")
        if synthesized is not None:
            synthesized = str(synthesized).strip() or None
        polarity = _required_enum(draft, "polarity", POLARITIES)
        modality = _required_enum(draft, "modality", MODALITIES)
        selected_origin = str(origin or draft.get("origin") or "human")
        if selected_origin not in ORIGINS:
            raise ClaimLedgerError("schema_invalid", f"Unsupported origin: {selected_origin}")
        status = str(
            draft.get("review_status")
            or default_status
            or ("human_confirmed" if selected_origin == "human" else "machine_extracted")
        )
        if status not in REVIEW_STATUSES:
            raise ClaimLedgerError("schema_invalid", f"Unsupported review_status: {status}")
        scope = _normalize_scope(draft.get("scope"))
        return {
            "review_status": status,
            "quoted_claim": quoted_claim,
            "normalized_claim": normalized_claim,
            "synthesized_claim": synthesized,
            "subject": _required_text(draft, "subject"),
            "predicate": _required_text(draft, "predicate"),
            "object": _required_text(draft, "object"),
            "polarity": polarity,
            "modality": modality,
            "scope": scope,
            "source_refs": resolved,
            "context_scope": _context_scope(resolved),
            "origin": selected_origin,
        }

    def _resolve_source_ref(
        self, workspace_id: str, value: Any
    ) -> Tuple[Dict[str, Any], str]:
        if isinstance(value, str):
            if value.startswith("E-"):
                value = {"evidence_id": value}
            elif value.startswith("SPAN-"):
                value = {"span_id": value}
            else:
                raise ClaimLedgerError(
                    "source_not_found", f"Unsupported source reference: {value}"
                )
        if not isinstance(value, Mapping):
            raise ClaimLedgerError("schema_invalid", "source_ref must be an object or ID.")
        evidence_id = str(value.get("evidence_id") or "").strip()
        document_id = str(value.get("document_id") or "").strip()
        span_id = str(value.get("span_id") or "").strip()
        if span_id:
            return self._resolve_span(workspace_id, document_id, span_id)
        if evidence_id:
            return self._resolve_evidence(workspace_id, evidence_id)
        raise ClaimLedgerError(
            "source_not_found", "source_ref requires evidence_id or span_id."
        )

    def _resolve_evidence(
        self, workspace_id: str, evidence_id: str
    ) -> Tuple[Dict[str, Any], str]:
        _validate_id(evidence_id, "evidence ID")
        ledger = self.workspace_store.read_evidence_ledger(workspace_id)
        item = (ledger.get("items") or {}).get(evidence_id)
        if not isinstance(item, Mapping):
            raise ClaimLedgerError(
                "source_not_found", f"Evidence is not present in Workspace: {evidence_id}"
            )
        if item.get("state") == "rejected":
            raise ClaimLedgerError(
                "source_rejected", f"Evidence is rejected in Workspace: {evidence_id}"
            )
        workspace = self.workspace_store.load(workspace_id)
        matches: List[Tuple[str, Mapping[str, Any]]] = []
        for run in workspace.get("runs", []):
            if not isinstance(run, Mapping):
                continue
            path = Path(str(run.get("run_dir") or "")) / "evidence.json"
            if not path.is_file():
                continue
            payload = _read_json(path)
            for raw in payload.get("items", []):
                if isinstance(raw, Mapping) and stable_evidence_id(raw) == evidence_id:
                    matches.append((str(run.get("run_id") or ""), raw))
        if not matches:
            raise ClaimLedgerError(
                "source_not_found", f"Evidence text cannot be located: {evidence_id}"
            )
        text = _evidence_text(matches[-1][1])
        if not text:
            raise ClaimLedgerError(
                "source_not_found", f"Evidence has no claim-addressable text: {evidence_id}"
            )
        source_ref = {
            "source_type": "api_passage",
            "evidence_id": evidence_id,
            "run_ids": sorted({run_id for run_id, _ in matches if run_id}),
            "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
        return source_ref, text

    def _resolve_span(
        self, workspace_id: str, document_id: str, span_id: str
    ) -> Tuple[Dict[str, Any], str]:
        _validate_id(span_id, "span ID")
        root = self.workspace_store.workspace_dir(workspace_id) / "documents"
        if document_id:
            _validate_id(document_id, "document ID")
            candidates = [root / document_id]
        else:
            candidates = sorted(path for path in root.iterdir()) if root.is_dir() else []
        for document_root in candidates:
            span_path = document_root / "spans.jsonl"
            document_path = document_root / "document.json"
            if not span_path.is_file() or not document_path.is_file():
                continue
            document = _read_json(document_path)
            for span in _read_jsonl(span_path):
                if span.get("span_id") != span_id:
                    continue
                if document.get("status") != "success":
                    raise ClaimLedgerError(
                        "source_not_found", f"Document parsing did not succeed: {document_root.name}"
                    )
                if not span.get("eligible_for_claims"):
                    raise ClaimLedgerError(
                        "span_not_claim_eligible",
                        f"Span is excluded from Claim extraction: {span_id}",
                    )
                text = str(span.get("text") or "")
                if not text:
                    raise ClaimLedgerError(
                        "source_not_found", f"Span contains no text: {span_id}"
                    )
                alignment = document.get("alignment") or {}
                aligned_ids = alignment.get("evidence_ids") or []
                source_ref: Dict[str, Any] = {
                    "source_type": "user_fulltext",
                    "document_id": str(document["document_id"]),
                    "span_id": span_id,
                    "source_sha256": str(document["source"]["sha256"]),
                    "page_start": span.get("page_start"),
                    "page_end": span.get("page_end"),
                    "char_start": span.get("char_start"),
                    "char_end": span.get("char_end"),
                }
                if len(aligned_ids) == 1:
                    source_ref["evidence_id"] = str(aligned_ids[0])
                return source_ref, text
        raise ClaimLedgerError("source_not_found", f"Span not found: {span_id}")

    def _claim_event(
        self, workspace_id: str, event_type: str, record: Mapping[str, Any]
    ) -> None:
        self.workspace_store.append_event(
            workspace_id,
            event_type,
            {
                "claim_id": record["claim_id"],
                "revision_id": record["revision_id"],
                "revision": record["revision"],
                "review_status": record["review_status"],
            },
        )


def _normalize_scope(value: Any) -> Dict[str, Any]:
    if value is None:
        value = {}
    if not isinstance(value, Mapping):
        raise ClaimLedgerError("schema_invalid", "scope must be an object.")
    allowed = {
        "population_or_object",
        "region",
        "time",
        "depth",
        "variables",
        "conditions",
    }
    extra = sorted(set(value) - allowed)
    if extra:
        raise ClaimLedgerError(
            "schema_invalid", f"Unsupported scope field(s): {', '.join(extra)}"
        )
    return {
        "population_or_object": str(value.get("population_or_object") or "").strip(),
        "region": str(value.get("region") or "").strip(),
        "time": str(value.get("time") or "").strip(),
        "depth": str(value.get("depth") or "").strip(),
        "variables": _unique_strings(value.get("variables") or []),
        "conditions": _unique_strings(value.get("conditions") or []),
    }


def _claim_fingerprint(value: Mapping[str, Any]) -> str:
    identity = {
        "subject": _canonical_text(value.get("subject")),
        "predicate": _canonical_text(value.get("predicate")),
        "object": _canonical_text(value.get("object")),
        "polarity": value.get("polarity"),
        "modality": value.get("modality"),
        "scope": {
            key: (
                sorted(_canonical_text(item) for item in raw)
                if isinstance(raw, list)
                else _canonical_text(raw)
            )
            for key, raw in (value.get("scope") or {}).items()
        },
    }
    return _digest(identity)


def _context_scope(source_refs: Sequence[Mapping[str, Any]]) -> str:
    scopes = {str(value.get("source_type") or "") for value in source_refs}
    if scopes == {"api_passage"}:
        return "api_passage"
    if scopes == {"user_fulltext"}:
        return "user_fulltext"
    return "mixed"


def _merge_source_refs(
    existing: Iterable[Mapping[str, Any]], incoming: Iterable[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    for value in [*existing, *incoming]:
        copied = deepcopy(dict(value))
        if copied.get("source_type") == "api_passage":
            identity = {"source_type": "api_passage", "evidence_id": copied.get("evidence_id")}
        else:
            identity = {
                "source_type": "user_fulltext",
                "document_id": copied.get("document_id"),
                "span_id": copied.get("span_id"),
            }
        key = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        merged[key] = copied
    return [merged[key] for key in sorted(merged)]


def _current_revisions(
    records: Sequence[Mapping[str, Any]], id_field: str, label: str
) -> Dict[str, Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for raw in records:
        if not isinstance(raw, Mapping):
            raise ClaimLedgerError("ledger_invalid", f"{label} record must be an object.")
        record = deepcopy(dict(raw))
        identifier = str(record.get(id_field) or "")
        _validate_id(identifier, id_field)
        revision = record.get("revision")
        if not isinstance(revision, int) or revision < 1:
            raise ClaimLedgerError("ledger_invalid", f"Invalid {label} revision: {identifier}")
        grouped.setdefault(identifier, []).append(record)
    current: Dict[str, Dict[str, Any]] = {}
    for identifier, values in grouped.items():
        ordered = sorted(values, key=lambda value: int(value["revision"]))
        if [value["revision"] for value in ordered] != list(range(1, len(ordered) + 1)):
            raise ClaimLedgerError(
                "ledger_invalid", f"Non-contiguous {label} revisions: {identifier}"
            )
        previous: Optional[str] = None
        seen_revision_ids = set()
        for value in ordered:
            revision_id = str(value.get("revision_id") or "")
            _validate_id(revision_id, "revision ID")
            if revision_id in seen_revision_ids:
                raise ClaimLedgerError("ledger_invalid", f"Duplicate revision ID: {revision_id}")
            seen_revision_ids.add(revision_id)
            if value.get("previous_revision_id") != previous:
                raise ClaimLedgerError(
                    "ledger_invalid", f"Broken {label} revision chain: {identifier}"
                )
            previous = revision_id
        current[identifier] = ordered[-1]
    return current


def _revision_id(identifier: str, revision: int, record: Mapping[str, Any]) -> str:
    payload = {
        key: value
        for key, value in record.items()
        if key not in {"revision_id", "created_at"}
    }
    return f"REV-{_digest({'id': identifier, 'revision': revision, 'record': payload})[:20]}"


def _evidence_text(item: Mapping[str, Any]) -> str:
    candidates = [item.get("summary")]
    raw = item.get("raw")
    if isinstance(raw, Mapping):
        candidates.extend(
            raw.get(key)
            for key in ("text", "content", "section_text", "abstract", "summary")
        )
    values = [str(value) for value in candidates if isinstance(value, str) and value]
    return max(values, key=len) if values else ""


def _required_text(value: Mapping[str, Any], key: str) -> str:
    text = str(value.get(key) or "").strip()
    if not text:
        raise ClaimLedgerError("schema_invalid", f"{key} must not be empty.")
    return text


def _required_enum(value: Mapping[str, Any], key: str, allowed: set[str]) -> str:
    selected = str(value.get(key) or "")
    if selected not in allowed:
        raise ClaimLedgerError(
            "schema_invalid", f"{key} must be one of: {', '.join(sorted(allowed))}."
        )
    return selected


def _unique_strings(values: Any) -> List[str]:
    if not isinstance(values, list):
        raise ClaimLedgerError("schema_invalid", "Scope list fields must be arrays.")
    result = []
    for value in values:
        text = str(value).strip()
        if not text:
            raise ClaimLedgerError("schema_invalid", "Scope list values must not be empty.")
        if text not in result:
            result.append(text)
    return result


def _canonical_text(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _validate_id(value: str, label: str) -> None:
    if not _SAFE_ID.fullmatch(str(value or "")):
        raise ClaimLedgerError("schema_invalid", f"Invalid {label}: {value!r}")


def _append_jsonl(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")


def _read_json(path: Path) -> Dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ClaimLedgerError("source_not_found", f"Expected JSON object: {path}")
    return value


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    values: List[Dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ClaimLedgerError(
                "ledger_invalid", f"Invalid JSONL at {path}:{line_number}: {exc}"
            ) from exc
        if not isinstance(value, dict):
            raise ClaimLedgerError(
                "ledger_invalid", f"Expected JSON object at {path}:{line_number}."
            )
        values.append(value)
    return values
