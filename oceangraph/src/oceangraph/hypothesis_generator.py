from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from importlib import resources
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence
from urllib.parse import urlsplit, urlunsplit

from .claim_ledger import ClaimLedger
from .dataset_catalog import load_catalog
from .graph_ledger import GraphLedger
from .hypothesis_grounding import DIMENSIONS, OVERLAP_TYPES
from .llm import OpenAICompatibleLLMClient, extract_chat_message_content
from .quotes import source_quote
from .retrieval import stable_document_id
from .sources import EvidenceSource, PAPER_SEARCH, SearchRequest, SourceResult
from .workspace import WorkspaceStore, stable_evidence_id


SCHEMA_VERSION = "1.0"
SKILL_ID = "ocean-hypothesis-generator"
MODE_LIMITS = {
    "flash": {"seeds": 6, "cards": 1, "requests": 1},
    "standard": {"seeds": 12, "cards": 3, "requests": 3},
    "full": {"seeds": 12, "cards": 3, "requests": 3},
}
GENERATION_PATHS = {
    "graph_derived",
    "conflict_derived",
    "gap_derived",
    "analogy_derived",
    "model_suggested",
}
CARD_STATUSES = {
    "recommended",
    "revision_required",
    "needs_grounding",
    "speculative",
}
SEEDS_FILE = "hypothesis-candidate-seeds.json"
CARDS_FILE = "hypothesis-cards.json"
GROUNDING_FILE = "hypothesis-grounding-summary.json"
REPORT_FILE = "report-hypotheses.md"
GENERATOR_PROMPT_FILE = "candidate-generator-v2.prompt.txt"
ADJUDICATOR_PROMPT_FILE = "prior-art-adjudicator-v1.prompt.txt"
GENERATOR_FIELDS = {
    "candidate_key",
    "statement",
    "generation_path",
    "source_seed_ids",
    "source_evidence_ids",
    "unresolved_connection",
    "mechanism_chain",
    "predictor",
    "outcome",
    "covariates",
    "testable_prediction",
    "disconfirmation_condition",
    "required_observables",
    "minimum_test",
    "assumptions",
}
ASSESSMENT_FIELDS = {
    "candidate_key",
    "document_id",
    "overlap_type",
    "matched_dimensions",
    "differing_dimensions",
    "evidence_quotes",
    "rationale",
}


class HypothesisGeneratorError(ValueError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def load_prompt(filename: str) -> str:
    path = resources.files("oceangraph").joinpath(
        "data", "hypothesis-generation", filename
    )
    try:
        value = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise HypothesisGeneratorError(
            f"Hypothesis-generation prompt is unavailable: {filename}"
        ) from exc
    if value.count("{{INPUT_JSON}}") != 1:
        raise HypothesisGeneratorError(
            "Hypothesis-generation prompt must have one input placeholder."
        )
    return value


def render_prompt(filename: str, value: Mapping[str, Any]) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return load_prompt(filename).replace("{{INPUT_JSON}}", payload)


def build_candidate_seeds(
    *,
    store: WorkspaceStore,
    workspace_id: str,
    goal: str,
    max_seeds: int = 12,
    gap_map: Optional[Mapping[str, Any]] = None,
    generation_id: str,
    created_at: str,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    store.load(workspace_id)
    claims = {
        claim_id: claim
        for claim_id, claim in ClaimLedger(store).current_claims(workspace_id).items()
        if claim.get("review_status") != "rejected"
    }
    ledger = store.read_evidence_ledger(workspace_id)
    accepted_evidence = {
        evidence_id: item
        for evidence_id, item in (ledger.get("items") or {}).items()
        if item.get("state") != "rejected"
    }
    graph_available = GraphLedger(store).available(workspace_id)
    catalog = load_catalog()
    seeds: list[Dict[str, Any]] = []
    ordered_claims = [claims[key] for key in sorted(claims)]
    for left_index, left in enumerate(ordered_claims):
        for right in ordered_claims[left_index + 1 :]:
            seed = _seed_from_claim_pair(left, right, catalog)
            if seed is not None:
                seeds.append(seed)
    for claim in ordered_claims:
        source_ids = _claim_source_ids(claim)
        variables = _claim_variables(claim)
        if len(source_ids) < 2 or len(variables) < 2:
            continue
        seed = _make_seed(
            generation_path="graph_derived",
            claim_ids=[str(claim["claim_id"])],
            evidence_ids=source_ids,
            unresolved_connection=(
                f"Test the unresolved relationship between {variables[0]} and "
                f"{variables[1]} within the Claim scope."
            ),
            scope=_compact_scope(claim.get("scope")),
            dataset_hints=_dataset_hints(variables, catalog),
        )
        seeds.append(seed)
    for cell in _eligible_gap_cells(gap_map):
        evidence_ids = _unique_strings(cell.get("evidence_ids") or [])
        if len(evidence_ids) < 2:
            continue
        seeds.append(
            _make_seed(
                generation_path="gap_derived",
                claim_ids=_unique_strings(cell.get("claim_ids") or []),
                evidence_ids=evidence_ids,
                unresolved_connection=_text(
                    cell.get("gap_statement")
                    or cell.get("label")
                    or "Test the recorded coverage gap.",
                    1200,
                ),
                scope=deepcopy(dict(cell.get("dimensions") or {})),
                dataset_hints=_unique_strings(cell.get("dataset_ids") or []),
            )
        )
    deduplicated: Dict[str, Dict[str, Any]] = {}
    for seed in seeds:
        deduplicated.setdefault(seed["seed_id"], seed)
    selected = sorted(
        deduplicated.values(),
        key=lambda value: (
            {
                "conflict_derived": 0,
                "graph_derived": 1,
                "gap_derived": 2,
                "analogy_derived": 3,
            }[value["generation_path"]],
            value["seed_id"],
        ),
    )[:max_seeds]
    limitations = []
    if not graph_available:
        limitations.append("Research graph is unavailable; seeds use the Claim Ledger directly.")
    if gap_map is None:
        limitations.append("A formal OG-503 Gap Map was not available for this run.")
    if not selected:
        limitations.append("No evidence-closed candidate seed could be derived.")
    seed_artifact = {
        "schema_version": SCHEMA_VERSION,
        "generation_id": generation_id,
        "workspace_id": workspace_id,
        "goal": _required_text(goal, "goal", 6000),
        "seeds": selected,
        "coverage": {
            "claims_considered": len(claims),
            "evidence_considered": len(accepted_evidence),
            "graph_available": graph_available,
            "gap_map_used": gap_map is not None,
            "limitations": limitations,
        },
        "created_at": created_at,
    }
    context = _generator_context(
        goal=goal,
        seeds=selected,
        claims=claims,
        accepted_evidence=accepted_evidence,
        catalog=catalog,
        gap_map=gap_map,
    )
    return seed_artifact, context


def validate_generated_candidates(
    value: Any, model_input: Mapping[str, Any]
) -> list[Dict[str, Any]]:
    if not isinstance(value, Mapping) or set(value) != {"candidates"}:
        raise HypothesisGeneratorError(
            "Candidate-generator output must contain only candidates."
        )
    raw = value.get("candidates")
    if not isinstance(raw, list) or len(raw) > 6:
        raise HypothesisGeneratorError(
            "Candidate-generator output must contain at most six candidates."
        )
    allowed_seed_ids = {str(item["seed_id"]) for item in model_input["seeds"]}
    allowed_evidence = {
        str(evidence_id)
        for item in model_input["seeds"]
        for evidence_id in item.get("evidence_ids") or []
    }
    normalized = []
    seen = set()
    for item in raw:
        if not isinstance(item, Mapping) or set(item) != GENERATOR_FIELDS:
            raise HypothesisGeneratorError("Candidate-generator fields are invalid.")
        candidate_key = _required_text(item.get("candidate_key"), "candidate_key", 200)
        if candidate_key in seen:
            raise HypothesisGeneratorError("Candidate keys must be unique.")
        seen.add(candidate_key)
        path = str(item.get("generation_path") or "")
        if path not in GENERATION_PATHS:
            raise HypothesisGeneratorError("Candidate generation_path is invalid.")
        seed_ids = _unique_strings(item.get("source_seed_ids") or [])
        evidence_ids = _unique_strings(item.get("source_evidence_ids") or [])
        if set(seed_ids) - allowed_seed_ids:
            raise HypothesisGeneratorError("Candidate references an unknown seed ID.")
        if set(evidence_ids) - allowed_evidence:
            raise HypothesisGeneratorError("Candidate references an unknown Evidence ID.")
        observables = _normalize_observables(item.get("required_observables"))
        normalized.append(
            {
                "candidate_key": candidate_key,
                "statement": _text(item.get("statement"), 3000),
                "generation_path": path,
                "source_seed_ids": seed_ids,
                "source_evidence_ids": evidence_ids,
                "unresolved_connection": _text(
                    item.get("unresolved_connection"), 1500
                ),
                "mechanism_chain": _unique_strings(
                    item.get("mechanism_chain") or [], maximum=600
                ),
                "predictor": _text(item.get("predictor"), 600),
                "outcome": _text(item.get("outcome"), 600),
                "covariates": _unique_strings(
                    item.get("covariates") or [], maximum=600
                ),
                "testable_prediction": _text(
                    item.get("testable_prediction"), 2000
                ),
                "disconfirmation_condition": _text(
                    item.get("disconfirmation_condition"), 2000
                ),
                "required_observables": observables,
                "minimum_test": _text(item.get("minimum_test"), 2000),
                "assumptions": _unique_strings(
                    item.get("assumptions") or [], maximum=800
                ),
            }
        )
    return normalized


def gate_candidates(
    candidates: Sequence[Mapping[str, Any]],
    seeds: Sequence[Mapping[str, Any]],
    *,
    count: int,
) -> tuple[list[Dict[str, Any]], list[Dict[str, Any]]]:
    seed_map = {str(item["seed_id"]): item for item in seeds}
    catalog = load_catalog()
    accepted = []
    rejected = []
    for candidate in candidates:
        item = deepcopy(dict(candidate))
        reasons = []
        seed_ids = list(item["source_seed_ids"])
        evidence_ids = list(item["source_evidence_ids"])
        if item["generation_path"] != "model_suggested":
            if not seed_ids:
                reasons.append("missing_traceable_seed")
            if len(set(evidence_ids)) < 2:
                reasons.append("insufficient_grounding_sources")
            if not item["unresolved_connection"]:
                reasons.append("missing_unresolved_connection")
        allowed_evidence = {
            str(evidence_id)
            for seed_id in seed_ids
            for evidence_id in (seed_map.get(seed_id) or {}).get("evidence_ids", [])
        }
        if set(evidence_ids) - allowed_evidence and item["generation_path"] != "model_suggested":
            reasons.append("evidence_not_linked_to_seed")
        if not all(
            item[field]
            for field in (
                "statement",
                "predictor",
                "outcome",
                "testable_prediction",
                "disconfirmation_condition",
                "minimum_test",
            )
        ):
            reasons.append("not_falsifiable")
        roles = {value["role"] for value in item["required_observables"]}
        if not {"predictor", "outcome"} <= roles:
            reasons.append("missing_predictor_or_outcome_observable")
        if reasons and item["generation_path"] != "model_suggested":
            rejected.append(
                {"candidate_key": item["candidate_key"], "reasons": sorted(set(reasons))}
            )
            continue
        if item["generation_path"] == "model_suggested" and (
            not seed_ids or len(set(evidence_ids)) < 2
        ):
            item["preliminary_status"] = "speculative"
        else:
            item["preliminary_status"] = "eligible"
        item["data_feasibility"] = assess_data_feasibility(
            item["required_observables"], catalog
        )
        item["card_id"] = f"HC-{_digest(_candidate_identity(item))[:20]}"
        accepted.append(item)
    accepted.sort(
        key=lambda value: (
            1 if value["preliminary_status"] == "speculative" else 0,
            {
                "conflict_derived": 0,
                "graph_derived": 1,
                "gap_derived": 2,
                "analogy_derived": 3,
                "model_suggested": 4,
            }[value["generation_path"]],
            value["card_id"],
        )
    )
    return accepted[:count], rejected


def assess_data_feasibility(
    observables: Sequence[Mapping[str, Any]], catalog: Mapping[str, Any]
) -> Dict[str, Any]:
    matches = []
    matched_names = set()
    for observable in observables:
        wanted = _canonical(str(observable["name"]))
        for entry in catalog["entries"]:
            depth = entry["coverage"]["depth"]
            for variable in entry["variables"]:
                names = [
                    variable["canonical_name"],
                    *variable.get("source_names", []),
                    *variable.get("aliases", []),
                ]
                if not any(_term_match(wanted, _canonical(name)) for name in names):
                    continue
                requested_min = observable.get("depth_min_m")
                requested_max = observable.get("depth_max_m")
                depth_ok = (
                    (requested_min is None or float(requested_min) >= float(depth["min_m"]))
                    and (requested_max is None or float(requested_max) <= float(depth["max_m"]))
                )
                requested_unit = _canonical(observable.get("unit"))
                unit_ok = not requested_unit or requested_unit == _canonical(variable["units"])
                matches.append(
                    {
                        "observable": observable["name"],
                        "role": observable["role"],
                        "dataset_id": entry["dataset_id"],
                        "variable": variable["canonical_name"],
                        "catalog_unit": variable["units"],
                        "depth_status": "full" if depth_ok else "none",
                        "unit_status": "full" if unit_ok else "partial",
                        "availability": entry["availability"]["state"],
                    }
                )
                if depth_ok:
                    matched_names.add(str(observable["name"]))
    missing = [
        str(item["name"])
        for item in observables
        if str(item["name"]) not in matched_names
    ]
    if not matched_names:
        status = "unavailable"
    elif not missing:
        status = "ready"
    else:
        status = "partial"
    return {"status": status, "matches": matches, "missing": _unique_strings(missing)}


def collect_prior_art_documents(
    results: Sequence[tuple[Mapping[str, Any], SourceResult]],
) -> list[Dict[str, Any]]:
    documents: Dict[str, Dict[str, Any]] = {}
    for query, response in results:
        if not response.ok:
            continue
        for raw in response.evidence.get("items", []):
            if not isinstance(raw, Mapping):
                continue
            summary = _text(raw.get("summary"), 1200)
            if not summary:
                continue
            document_id = stable_document_id(raw)
            evidence_id = stable_evidence_id(raw)
            document = documents.setdefault(
                document_id,
                {
                    "document_id": document_id,
                    "title": _text(raw.get("title"), 500),
                    "doi_or_url": _text(raw.get("url"), 500),
                    "candidate_keys": [],
                    "evidence": [],
                },
            )
            candidate_key = str(query["candidate_key"])
            if candidate_key not in document["candidate_keys"]:
                document["candidate_keys"].append(candidate_key)
            if evidence_id not in {item["evidence_id"] for item in document["evidence"]}:
                document["evidence"].append(
                    {
                        "evidence_id": evidence_id,
                        "locator": _locator(raw),
                        "text": summary,
                    }
                )
    return [documents[key] for key in sorted(documents)]


def select_adjudication_input(
    candidates: Sequence[Mapping[str, Any]],
    documents: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    selected_documents = []
    total_chars = 0
    for document in documents:
        if len(selected_documents) >= 12:
            break
        evidence = []
        for unit in list(document.get("evidence") or [])[:2]:
            text = _text(unit.get("text"), 1200)
            if not text or total_chars + len(text) > 18000:
                continue
            evidence.append(
                {
                    "evidence_id": str(unit["evidence_id"]),
                    "locator": _text(unit.get("locator"), 500),
                    "text": text,
                }
            )
            total_chars += len(text)
        if evidence:
            selected_documents.append(
                {
                    "document_id": str(document["document_id"]),
                    "title": _text(document.get("title"), 500),
                    "doi_or_url": _text(document.get("doi_or_url"), 500),
                    "candidate_keys": _unique_strings(
                        document.get("candidate_keys") or []
                    ),
                    "evidence": evidence,
                }
            )
    compact_candidates = [
        {
            "candidate_key": str(item["candidate_key"]),
            "statement": str(item["statement"]),
            "mechanism_chain": list(item["mechanism_chain"]),
            "predictor": str(item["predictor"]),
            "outcome": str(item["outcome"]),
            "testable_prediction": str(item["testable_prediction"]),
        }
        for item in candidates
        if item.get("preliminary_status") != "speculative"
    ]
    return {"candidates": compact_candidates, "documents": selected_documents}


def validate_prior_art_assessments(
    value: Any, model_input: Mapping[str, Any]
) -> tuple[list[Dict[str, Any]], list[Dict[str, Any]]]:
    raw = value.get("assessments") if isinstance(value, Mapping) else None
    if not isinstance(value, Mapping) or set(value) != {"assessments"} or not isinstance(raw, list):
        raise HypothesisGeneratorError(
            "Prior-art output must contain only an assessments array."
        )
    candidates = {str(item["candidate_key"]) for item in model_input["candidates"]}
    documents = {str(item["document_id"]): item for item in model_input["documents"]}
    accepted = []
    rejected = []
    seen = set()
    for index, item in enumerate(raw):
        reason = None
        candidate_key = str(item.get("candidate_key") or "") if isinstance(item, Mapping) else ""
        document_id = str(item.get("document_id") or "") if isinstance(item, Mapping) else ""
        key = (candidate_key, document_id)
        if not isinstance(item, Mapping):
            reason = "assessment_not_object"
        elif set(item) != ASSESSMENT_FIELDS:
            reason = "invalid_fields"
        elif candidate_key not in candidates:
            reason = "unknown_candidate_key"
        elif document_id not in documents:
            reason = "unknown_document_id"
        elif candidate_key not in documents[document_id]["candidate_keys"]:
            reason = "document_not_retrieved_for_candidate"
        elif key in seen:
            reason = "duplicate_assessment"
        elif item.get("overlap_type") not in OVERLAP_TYPES:
            reason = "invalid_overlap_type"
        else:
            matched = _unique_strings(item.get("matched_dimensions") or [])
            differing = _unique_strings(item.get("differing_dimensions") or [])
            if set(matched) - set(DIMENSIONS) or set(differing) - set(DIMENSIONS):
                reason = "invalid_dimensions"
            elif set(matched) & set(differing):
                reason = "overlapping_dimensions"
            else:
                evidence = {
                    str(unit["evidence_id"]): str(unit["text"])
                    for unit in documents[document_id]["evidence"]
                }
                quotes = []
                for quote in item.get("evidence_quotes") or []:
                    evidence_id = str(quote.get("evidence_id") or "") if isinstance(quote, Mapping) else ""
                    text = str(quote.get("quote") or "") if isinstance(quote, Mapping) else ""
                    matched_quote = source_quote(evidence.get(evidence_id, ""), text)
                    if evidence_id not in evidence or matched_quote is None:
                        reason = "quote_not_exact"
                        break
                    quotes.append({"evidence_id": evidence_id, "quote": matched_quote})
                if reason is None:
                    reason = _classification_error(
                        str(item["overlap_type"]), set(matched), set(differing), quotes
                    )
                if reason is None:
                    accepted.append(
                        {
                            "candidate_key": candidate_key,
                            "document_id": document_id,
                            "overlap_type": str(item["overlap_type"]),
                            "matched_dimensions": matched,
                            "differing_dimensions": differing,
                            "evidence_quotes": quotes,
                            "rationale": _text(item.get("rationale"), 1500),
                        }
                    )
                    seen.add(key)
        if reason is not None:
            rejected.append(
                {
                    "index": index,
                    "candidate_key": candidate_key,
                    "document_id": document_id,
                    "reason": reason,
                }
            )
    return accepted, rejected


def run_hypothesis_generation(
    *,
    store: WorkspaceStore,
    source: EvidenceSource,
    workspace_id: str,
    goal: str,
    mode: str = "standard",
    hypothesis_count: int = 3,
    max_requests: Optional[int] = None,
    top_k: int = 5,
    llm_client: Optional[OpenAICompatibleLLMClient] = None,
    generation_id: Optional[str] = None,
    created_at: Optional[str] = None,
    gap_map: Optional[Mapping[str, Any]] = None,
) -> tuple[Dict[str, Any], Path]:
    if mode not in MODE_LIMITS:
        raise HypothesisGeneratorError(f"Unsupported workflow mode: {mode}")
    if hypothesis_count < 1 or hypothesis_count > 3:
        raise HypothesisGeneratorError("hypothesis_count must be between 1 and 3.")
    hypothesis_count = min(hypothesis_count, MODE_LIMITS[mode]["cards"])
    request_limit = MODE_LIMITS[mode]["requests"] if max_requests is None else int(max_requests)
    if request_limit < 0 or request_limit > MODE_LIMITS[mode]["requests"]:
        raise HypothesisGeneratorError(
            f"max_requests must be between 0 and {MODE_LIMITS[mode]['requests']} for {mode} mode."
        )
    if top_k < 1:
        raise HypothesisGeneratorError("top_k must be at least 1.")
    goal = _required_text(goal, "goal", 6000)
    if gap_map is None:
        gap_map = _load_workspace_gap_map(store, workspace_id)
    now = created_at or utc_now_iso()
    generation_id = generation_id or f"HGEN-{_digest({'goal': goal, 'created_at': now})[:20]}"
    seeds, generator_input = build_candidate_seeds(
        store=store,
        workspace_id=workspace_id,
        goal=goal,
        max_seeds=MODE_LIMITS[mode]["seeds"],
        gap_map=gap_map,
        generation_id=generation_id,
        created_at=now,
    )
    audits = []
    generated = []
    generation_error = None
    if seeds["seeds"] and llm_client is not None:
        try:
            raw, audit = _model_json(
                llm_client,
                render_prompt(GENERATOR_PROMPT_FILE, generator_input),
                5000,
                stage="candidate_generation",
            )
            audits.append(audit)
            generated = validate_generated_candidates(raw, generator_input)
        except HypothesisGeneratorError as exc:
            generation_error = str(exc)
    accepted, rejected = gate_candidates(
        generated, seeds["seeds"], count=hypothesis_count
    )
    if generation_error:
        rejected.append(
            {"candidate_key": "model_output", "reasons": ["generator_output_invalid"]}
        )
    queries = []
    responses: list[tuple[Mapping[str, Any], SourceResult]] = []
    groundable = [
        item for item in accepted if item["preliminary_status"] != "speculative"
    ]
    for item in groundable[:request_limit]:
        query = {
            "query_id": f"HQ-{len(queries) + 1:04d}",
            "candidate_key": item["candidate_key"],
            "query": _text(item["statement"], 1200),
            "status": "planned_not_executed",
            "provider": None,
            "http_status": None,
            "error_code": None,
        }
        response = source.search(
            SearchRequest(query=query["query"], kind=PAPER_SEARCH, top_k=top_k)
        )
        query["status"] = (
            "success"
            if response.ok and response.evidence.get("items")
            else ("empty" if response.ok else "error")
        )
        query["provider"] = response.provider
        query["http_status"] = response.http_status
        query["error_code"] = response.error.code if response.error else None
        queries.append(query)
        responses.append((query, response))
    for item in groundable[request_limit:]:
        queries.append(
            {
                "query_id": f"HQ-{len(queries) + 1:04d}",
                "candidate_key": item["candidate_key"],
                "query": _text(item["statement"], 1200),
                "status": "planned_not_executed",
                "provider": None,
                "http_status": None,
                "error_code": None,
            }
        )
    documents = collect_prior_art_documents(responses)
    adjudication_input = select_adjudication_input(accepted, documents)
    assessments = []
    invalid_assessments = []
    if llm_client is not None and adjudication_input["candidates"] and adjudication_input["documents"]:
        try:
            raw, audit = _model_json(
                llm_client,
                render_prompt(ADJUDICATOR_PROMPT_FILE, adjudication_input),
                6000,
                stage="prior_art_adjudication",
            )
            audits.append(audit)
            assessments, invalid_assessments = validate_prior_art_assessments(
                raw, adjudication_input
            )
        except HypothesisGeneratorError as exc:
            invalid_assessments.append(
                {
                    "index": -1,
                    "candidate_key": "",
                    "document_id": "",
                    "reason": f"adjudicator_output_invalid:{exc}",
                }
            )
    cards = _finalize_cards(
        accepted,
        assessments=assessments,
        queries=queries,
        gap_map_used=gap_map is not None,
    )
    grounding_status = "not_run"
    if assessments:
        grounding_status = "partial" if invalid_assessments else "assessed"
    elif queries:
        grounding_status = "partial"
    grounding = {
        "schema_version": SCHEMA_VERSION,
        "generation_id": generation_id,
        "workspace_id": workspace_id,
        "status": grounding_status,
        "queries": queries,
        "documents": documents,
        "assessments": assessments,
        "invalid_assessments": invalid_assessments,
        "counts": {
            "source_requests": sum(
                item["status"] != "planned_not_executed" for item in queries
            ),
            "api_requests": sum(
                item["status"] != "planned_not_executed"
                and item.get("provider") == "hosted"
                for item in queries
            ),
            "documents": len(documents),
            "assessed": len(assessments),
            "invalid": len(invalid_assessments),
        },
        "created_at": now,
    }
    if not seeds["seeds"]:
        status = "insufficient_evidence"
    elif llm_client is None or generation_error or not cards or any(
        card["status"] in {"needs_grounding", "speculative"} for card in cards
    ):
        status = "partial_completion"
    else:
        status = "success"
    cards_artifact = {
        "schema_version": SCHEMA_VERSION,
        "generation_id": generation_id,
        "workspace_id": workspace_id,
        "status": status,
        "goal": goal,
        "cards": cards,
        "rejected_candidates": rejected,
        "counts": {
            "seeds": len(seeds["seeds"]),
            "generated": len(generated),
            "cards": len(cards),
            "recommended": sum(
                card["status"] == "recommended" for card in cards
            ),
            "rejected": len(rejected),
            "source_requests": grounding["counts"]["source_requests"],
            "api_requests": grounding["counts"]["api_requests"],
            "model_calls": len(audits),
        },
        "created_at": now,
    }
    package = {
        "seeds": seeds,
        "cards": cards_artifact,
        "grounding": grounding,
        "model_audits": audits,
    }
    validate_package(package)
    output = write_package(store, workspace_id, package)
    return package, output


def _load_workspace_gap_map(
    store: WorkspaceStore, workspace_id: str
) -> Optional[Dict[str, Any]]:
    workspace = store.load(workspace_id)
    raw_path = (workspace.get("artifacts") or {}).get("latest_gap_map")
    if not raw_path:
        return None
    path = Path(str(raw_path))
    if not path.is_absolute():
        path = store.workspace_dir(workspace_id) / path
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HypothesisGeneratorError(
            f"Workspace latest_gap_map is unreadable: {path}"
        ) from exc
    from .gap_map import validate_gap_map

    try:
        validate_gap_map(value)
    except ValueError as exc:
        raise HypothesisGeneratorError(
            f"Workspace latest_gap_map is invalid: {path}"
        ) from exc
    if value.get("workspace_id") != workspace_id:
        raise HypothesisGeneratorError("Workspace latest_gap_map belongs to another Workspace.")
    return deepcopy(dict(value))


def validate_package(package: Mapping[str, Any]) -> None:
    if set(package) != {"seeds", "cards", "grounding", "model_audits"}:
        raise HypothesisGeneratorError("Hypothesis-generation package shape is invalid.")
    identities = {
        (artifact.get("generation_id"), artifact.get("workspace_id"))
        for artifact in (package["seeds"], package["cards"], package["grounding"])
    }
    if len(identities) != 1:
        raise HypothesisGeneratorError("Hypothesis-generation artifact identity is inconsistent.")
    if len(package["cards"]["cards"]) > 3:
        raise HypothesisGeneratorError("Hypothesis-generation card ceiling was exceeded.")
    for card in package["cards"]["cards"]:
        if card.get("status") not in CARD_STATUSES:
            raise HypothesisGeneratorError("Hypothesis Card status is invalid.")
        expected = f"HC-{_digest(_candidate_identity(card))[:20]}"
        if card.get("card_id") != expected:
            raise HypothesisGeneratorError("Hypothesis Card ID is unstable.")


def write_package(
    store: WorkspaceStore, workspace_id: str, package: Mapping[str, Any]
) -> Path:
    generation_id = str(package["cards"]["generation_id"])
    relative = Path("hypothesis-generations") / generation_id
    output = store.workspace_dir(workspace_id) / relative
    if output.exists():
        raise HypothesisGeneratorError(
            f"Refusing to overwrite hypothesis-generation run: {generation_id}"
        )
    output.mkdir(parents=True, exist_ok=False)
    _write_json(output / SEEDS_FILE, package["seeds"])
    _write_json(output / CARDS_FILE, package["cards"])
    _write_json(output / GROUNDING_FILE, package["grounding"])
    (output / REPORT_FILE).write_text(render_report(package), encoding="utf-8")
    if package["model_audits"]:
        audit_dir = output / "llm"
        audit_dir.mkdir()
        for index, audit in enumerate(package["model_audits"], start=1):
            _write_json(audit_dir / f"model-stage-{index}.json", audit)
    store.register_artifacts(
        workspace_id,
        {
            "latest_hypothesis_generation": str(relative),
            "latest_hypothesis_candidate_seeds": str(relative / SEEDS_FILE),
            "latest_hypothesis_cards": str(relative / CARDS_FILE),
            "latest_hypothesis_generation_grounding": str(
                relative / GROUNDING_FILE
            ),
            "latest_hypothesis_generation_report": str(relative / REPORT_FILE),
        },
    )
    store.append_event(
        workspace_id,
        "hypothesis_generation_completed",
        {
            "generation_id": generation_id,
            "status": package["cards"]["status"],
            "card_count": len(package["cards"]["cards"]),
            "artifact_dir": str(relative),
        },
    )
    return output


def render_report(package: Mapping[str, Any]) -> str:
    cards = package["cards"]
    lines = [
        "# OceanGraph hypothesis cards",
        "",
        f"- Goal: {cards['goal']}",
        f"- Status: `{cards['status']}`",
        f"- Candidate seeds: {cards['counts']['seeds']}",
        f"- Cards: {cards['counts']['cards']}",
        f"- Recommended: {cards['counts']['recommended']}",
        f"- OceanGraph API requests: {cards['counts']['api_requests']}",
        f"- Evidence-source requests: {cards['counts']['source_requests']}",
        f"- Client model calls: {cards['counts']['model_calls']}",
        "",
    ]
    if not cards["cards"]:
        lines.extend(
            [
                "No complete Hypothesis Card was produced.",
                "",
                "The saved candidate seeds and coverage limits show what is missing.",
                "",
            ]
        )
    for card in cards["cards"]:
        lines.extend(
            [
                f"## {card['statement']}",
                "",
                f"- Status: `{card['status']}`",
                f"- Generation path: `{card['generation_path']}`",
                f"- Predictor: {card['predictor']}",
                f"- Outcome: {card['outcome']}",
                f"- Prediction: {card['testable_prediction']}",
                f"- Disconfirmation: {card['disconfirmation_condition']}",
                f"- Evidence: {', '.join(card['source_evidence_ids']) or '(none)' }",
                f"- Data feasibility: `{card['assessments']['data_feasibility']['status']}`",
                f"- Prior-art risk: `{card['assessments']['novelty_risk']}`",
                f"- Minimum test: {card['minimum_test']}",
                "",
            ]
        )
    if not cards["counts"]["model_calls"] or cards["rejected_candidates"] or package["grounding"]["invalid_assessments"]:
        lines.extend(["## Generation and assessment diagnostics", ""])
        if not cards["counts"]["seeds"]:
            lines.append("- No evidence-linked seed was available; add accepted Claims and a research graph or gap map to the Workspace.")
        elif not cards["counts"]["model_calls"]:
            lines.append("- No model output was recorded; configure OCEANGRAPH_LLM_BASE_URL, OCEANGRAPH_LLM_API_KEY and OCEANGRAPH_LLM_MODEL, or inspect the rejected candidates for a model request failure.")
        for rejected in cards["rejected_candidates"]:
            lines.append(f"- Candidate `{rejected['candidate_key']}` rejected: {', '.join(rejected['reasons'])}.")
        for invalid in package["grounding"]["invalid_assessments"]:
            lines.append(f"- Prior-art assessment for `{invalid['candidate_key']}` / `{invalid['document_id']}` rejected: `{invalid['reason']}`.")
        lines.append("")
    lines.extend(
        [
            "## Boundary",
            "",
            "These cards are evidence-linked research candidates. They are not established facts, proof of novelty, or substitutes for expert review.",
            "",
        ]
    )
    return "\n".join(lines)


def _generator_context(
    *,
    goal: str,
    seeds: Sequence[Mapping[str, Any]],
    claims: Mapping[str, Mapping[str, Any]],
    accepted_evidence: Mapping[str, Mapping[str, Any]],
    catalog: Mapping[str, Any],
    gap_map: Optional[Mapping[str, Any]],
) -> Dict[str, Any]:
    visible_claim_ids = {
        claim_id for seed in seeds for claim_id in seed.get("claim_ids") or []
    }
    visible_evidence_ids = {
        evidence_id for seed in seeds for evidence_id in seed.get("evidence_ids") or []
    }
    compact_claims = []
    evidence = []
    total_chars = 0
    for claim_id in sorted(visible_claim_ids):
        claim = claims.get(claim_id)
        if claim is None:
            continue
        text = _text(
            claim.get("normalized_claim") or claim.get("quoted_claim"), 1200
        )
        if total_chars + len(text) > 20000:
            continue
        compact_claims.append(
            {
                "claim_id": claim_id,
                "text": text,
                "subject": _text(claim.get("subject"), 500),
                "predicate": _text(claim.get("predicate"), 500),
                "object": _text(claim.get("object"), 500),
                "polarity": str(claim.get("polarity") or "uncertain"),
                "modality": str(claim.get("modality") or "unknown"),
                "scope": _compact_scope(claim.get("scope")),
                "evidence_ids": _claim_source_ids(claim),
            }
        )
        total_chars += len(text)
        for evidence_id in _claim_source_ids(claim):
            if evidence_id not in visible_evidence_ids:
                continue
            entry = accepted_evidence.get(evidence_id) or {}
            evidence.append(
                {
                    "evidence_id": evidence_id,
                    "title": _text(entry.get("title"), 500),
                    "text": _text(claim.get("quoted_claim"), 1200),
                }
            )
    compact_datasets = [
        {
            "dataset_id": entry["dataset_id"],
            "variables": [
                {
                    "name": variable["canonical_name"],
                    "aliases": list(variable.get("aliases") or []),
                    "unit": variable["units"],
                }
                for variable in entry["variables"]
            ],
            "depth": deepcopy(entry["coverage"]["depth"]),
            "temporal": deepcopy(entry["coverage"]["temporal"]),
            "availability": entry["availability"]["state"],
            "limitations": list(entry.get("limitations") or [])[:4],
        }
        for entry in catalog["entries"]
    ]
    gap_cells = [
        {
            "cell_id": _text(cell.get("cell_id"), 200),
            "status": str(cell.get("status") or ""),
            "dimensions": deepcopy(dict(cell.get("dimensions") or {})),
        }
        for cell in _eligible_gap_cells(gap_map)[:8]
    ]
    return {
        "goal": _text(goal, 6000),
        "seeds": [deepcopy(dict(item)) for item in seeds],
        "claims": compact_claims[:20],
        "evidence": _deduplicate_evidence(evidence)[:20],
        "datasets": compact_datasets,
        "gap_cells": gap_cells,
    }


def _seed_from_claim_pair(
    left: Mapping[str, Any], right: Mapping[str, Any], catalog: Mapping[str, Any]
) -> Optional[Dict[str, Any]]:
    evidence_ids = _unique_strings(
        [*_claim_source_ids(left), *_claim_source_ids(right)]
    )
    if len(evidence_ids) < 2:
        return None
    left_vars = _claim_variables(left)
    right_vars = _claim_variables(right)
    shared = sorted(set(map(_canonical, left_vars)) & set(map(_canonical, right_vars)))
    same_relation = (
        _canonical(left.get("subject")) == _canonical(right.get("subject"))
        and _canonical(left.get("predicate")) == _canonical(right.get("predicate"))
        and _canonical(left.get("object")) == _canonical(right.get("object"))
    )
    opposite = same_relation and left.get("polarity") != right.get("polarity")
    left_region = _text((left.get("scope") or {}).get("region"), 500)
    right_region = _text((right.get("scope") or {}).get("region"), 500)
    analogous = (
        _canonical(left.get("predicate")) == _canonical(right.get("predicate"))
        and left_region
        and right_region
        and _canonical(left_region) != _canonical(right_region)
    )
    if opposite:
        path = "conflict_derived"
        connection = "Resolve the contradictory polarity of two Claims with matched subject, predicate, and object."
    elif analogous:
        path = "analogy_derived"
        connection = (
            f"Test whether the relation observed across {left_region} and {right_region} "
            "has a shared boundary condition or a scope-specific difference."
        )
    elif shared:
        path = "graph_derived"
        connection = (
            f"Test the unresolved connection between two Claims that share {shared[0]}."
        )
    else:
        return None
    variables = _unique_strings([*left_vars, *right_vars])
    return _make_seed(
        generation_path=path,
        claim_ids=[str(left["claim_id"]), str(right["claim_id"])],
        evidence_ids=evidence_ids,
        unresolved_connection=connection,
        scope={
            "regions": _unique_strings([left_region, right_region]),
            "variables": variables,
        },
        dataset_hints=_dataset_hints(variables, catalog),
    )


def _make_seed(
    *,
    generation_path: str,
    claim_ids: Sequence[str],
    evidence_ids: Sequence[str],
    unresolved_connection: str,
    scope: Mapping[str, Any],
    dataset_hints: Sequence[str],
) -> Dict[str, Any]:
    identity = {
        "generation_path": generation_path,
        "claim_ids": sorted(set(claim_ids)),
        "evidence_ids": sorted(set(evidence_ids)),
        "unresolved_connection": _text(unresolved_connection, 1200),
        "scope": deepcopy(dict(scope)),
        "dataset_hints": sorted(set(dataset_hints)),
    }
    return {"seed_id": f"HS-{_digest(identity)[:20]}", **identity}


def _finalize_cards(
    candidates: Sequence[Mapping[str, Any]],
    *,
    assessments: Sequence[Mapping[str, Any]],
    queries: Sequence[Mapping[str, Any]],
    gap_map_used: bool,
) -> list[Dict[str, Any]]:
    result = []
    for candidate in candidates:
        key = str(candidate["candidate_key"])
        rows = [row for row in assessments if row["candidate_key"] == key]
        query = next((item for item in queries if item["candidate_key"] == key), None)
        threat = _candidate_threat(rows, query)
        data = deepcopy(candidate["data_feasibility"])
        if candidate["preliminary_status"] == "speculative":
            status = "speculative"
        elif threat in {"critical", "high"} or data["status"] == "unavailable":
            status = "revision_required"
        elif threat == "indeterminate":
            status = "needs_grounding"
        else:
            status = "recommended"
        limitations = []
        if not gap_map_used:
            limitations.append("No formal OG-503 Gap Map was available.")
        if data["status"] != "ready":
            limitations.append(
                f"Dataset Catalog feasibility is {data['status']}; unmatched observables remain."
            )
        if threat == "indeterminate":
            limitations.append("Prior-art risk could not be determined from valid assessed passages.")
        overlap_types = _unique_strings(row["overlap_type"] for row in rows)
        document_ids = _unique_strings(row["document_id"] for row in rows)
        card = {
            "card_id": str(candidate["card_id"]),
            "candidate_key": key,
            "status": status,
            "generation_path": candidate["generation_path"],
            "statement": candidate["statement"],
            "source_seed_ids": list(candidate["source_seed_ids"]),
            "source_evidence_ids": list(candidate["source_evidence_ids"]),
            "unresolved_connection": candidate["unresolved_connection"],
            "mechanism_chain": list(candidate["mechanism_chain"]),
            "predictor": candidate["predictor"],
            "outcome": candidate["outcome"],
            "covariates": list(candidate["covariates"]),
            "testable_prediction": candidate["testable_prediction"],
            "disconfirmation_condition": candidate["disconfirmation_condition"],
            "required_observables": deepcopy(candidate["required_observables"]),
            "minimum_test": candidate["minimum_test"],
            "assumptions": list(candidate["assumptions"]),
            "assessments": {
                "motivation": candidate["generation_path"],
                "evidence_connection": (
                    "strong"
                    if len(candidate["source_evidence_ids"]) >= 3
                    else (
                        "moderate"
                        if len(candidate["source_evidence_ids"]) >= 2
                        else "weak"
                    )
                ),
                "falsifiability": "ready",
                "data_feasibility": data,
                "novelty_risk": threat,
            },
            "prior_art": {
                "threat_level": threat,
                "overlap_types": overlap_types,
                "document_ids": document_ids,
            },
            "coverage_limitations": limitations,
        }
        result.append(card)
    status_order = {
        "recommended": 0,
        "revision_required": 1,
        "needs_grounding": 2,
        "speculative": 3,
    }
    result.sort(
        key=lambda card: (
            status_order[card["status"]],
            {"strong": 0, "moderate": 1, "weak": 2}[
                card["assessments"]["evidence_connection"]
            ],
            {"ready": 0, "partial": 1, "unavailable": 2}[
                card["assessments"]["data_feasibility"]["status"]
            ],
            card["card_id"],
        )
    )
    return result


def _candidate_threat(
    rows: Sequence[Mapping[str, Any]], query: Optional[Mapping[str, Any]]
) -> str:
    if not rows or query is None or query.get("status") not in {"success", "empty"}:
        return "indeterminate"
    types = {str(row["overlap_type"]) for row in rows}
    if "exact_direct" in types:
        return "critical"
    if "same_problem_different_method" in types:
        return "high"
    if types & {"partial_component", "same_method_different_problem"}:
        return "medium"
    if types <= {"background", "weakly_related", "insufficient"}:
        return "low"
    return "indeterminate"


def _classification_error(
    overlap: str,
    matched: set[str],
    differing: set[str],
    quotes: Sequence[Mapping[str, str]],
) -> Optional[str]:
    if overlap == "exact_direct" and (
        not {"research_object", "relationship"} <= matched or not quotes
    ):
        return "inconsistent_exact_direct"
    if overlap == "same_problem_different_method" and (
        not {"research_object", "relationship"} <= matched
        or "method" not in differing
    ):
        return "inconsistent_problem_method"
    if overlap == "same_method_different_problem" and (
        "method" not in matched
        or not ({"research_object", "relationship"} & differing)
    ):
        return "inconsistent_method_problem"
    return None


def _model_json(
    client: OpenAICompatibleLLMClient,
    prompt: str,
    max_tokens: int,
    *,
    stage: str,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    response = client.chat_completion(
        [{"role": "user", "content": prompt}],
        temperature=0,
        response_format={"type": "json_object"},
        max_tokens=max_tokens,
    )
    if not 200 <= response.status_code < 300:
        raise HypothesisGeneratorError(
            f"Hypothesis-generation model request failed: HTTP {response.status_code}"
        )
    try:
        value = json.loads(extract_chat_message_content(response.data))
    except json.JSONDecodeError as exc:
        raise HypothesisGeneratorError(
            "Hypothesis-generation model response is not valid JSON."
        ) from exc
    if not isinstance(value, dict):
        raise HypothesisGeneratorError(
            "Hypothesis-generation model response must be an object."
        )
    audit = {
        "schema_version": SCHEMA_VERSION,
        "stage": stage,
        "provider_base_url": _safe_url(client.config.llm_base_url),
        "model": client.config.llm_model,
        "temperature": 0,
        "max_tokens": max_tokens,
        "request_messages": [{"role": "user", "content": prompt}],
        "http_status": response.status_code,
        "response": response.data,
    }
    return value, audit


def _claim_source_ids(claim: Mapping[str, Any]) -> list[str]:
    result = []
    for source in claim.get("source_refs") or []:
        if not isinstance(source, Mapping):
            continue
        value = (
            source.get("evidence_id")
            or source.get("span_id")
            or source.get("document_id")
        )
        if value:
            result.append(str(value))
    return _unique_strings(result)


def _claim_variables(claim: Mapping[str, Any]) -> list[str]:
    scope = claim.get("scope") if isinstance(claim.get("scope"), Mapping) else {}
    return _unique_strings(
        [
            *(scope.get("variables") or []),
            claim.get("subject"),
            claim.get("object"),
        ],
        maximum=500,
    )


def _compact_scope(value: Any) -> Dict[str, Any]:
    scope = value if isinstance(value, Mapping) else {}
    return {
        "population_or_object": _text(scope.get("population_or_object"), 500),
        "region": _text(scope.get("region"), 500),
        "time": _text(scope.get("time"), 500),
        "depth": _text(scope.get("depth"), 500),
        "variables": _unique_strings(scope.get("variables") or [], maximum=500),
        "conditions": _unique_strings(scope.get("conditions") or [], maximum=500),
    }


def _dataset_hints(
    variables: Sequence[str], catalog: Mapping[str, Any]
) -> list[str]:
    result = []
    for entry in catalog["entries"]:
        names = [
            name
            for variable in entry["variables"]
            for name in [
                variable["canonical_name"],
                *variable.get("aliases", []),
                *variable.get("source_names", []),
            ]
        ]
        if any(
            _term_match(_canonical(wanted), _canonical(name))
            for wanted in variables
            for name in names
        ):
            result.append(str(entry["dataset_id"]))
    return _unique_strings(result)


def _eligible_gap_cells(
    gap_map: Optional[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    if not isinstance(gap_map, Mapping):
        return []
    cells = gap_map.get("candidate_gaps") or gap_map.get("cells")
    if not isinstance(cells, list):
        return []
    return [
        item
        for item in cells
        if isinstance(item, Mapping)
        and item.get("status") in {"sparse", "searched_no_result"}
    ]


def _normalize_observables(value: Any) -> list[Dict[str, Any]]:
    if not isinstance(value, list) or len(value) > 12:
        raise HypothesisGeneratorError(
            "required_observables must be an array of at most twelve items."
        )
    result = []
    for item in value:
        required = {"name", "role", "unit", "depth_min_m", "depth_max_m"}
        if not isinstance(item, Mapping) or set(item) != required:
            raise HypothesisGeneratorError("Observable fields are invalid.")
        role = str(item.get("role") or "")
        if role not in {"predictor", "outcome", "covariate"}:
            raise HypothesisGeneratorError("Observable role is invalid.")
        minimum = _optional_nonnegative(item.get("depth_min_m"), "depth_min_m")
        maximum = _optional_nonnegative(item.get("depth_max_m"), "depth_max_m")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise HypothesisGeneratorError("Observable depth range is invalid.")
        result.append(
            {
                "name": _required_text(item.get("name"), "observable name", 500),
                "role": role,
                "unit": _text(item.get("unit"), 100) or None,
                "depth_min_m": minimum,
                "depth_max_m": maximum,
            }
        )
    return result


def _optional_nonnegative(value: Any, label: str) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise HypothesisGeneratorError(f"{label} must be numeric or null.") from exc
    if number < 0:
        raise HypothesisGeneratorError(f"{label} must be non-negative.")
    return number


def _candidate_identity(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        key: deepcopy(value[key])
        for key in (
            "statement",
            "generation_path",
            "source_seed_ids",
            "source_evidence_ids",
            "predictor",
            "outcome",
            "testable_prediction",
            "disconfirmation_condition",
        )
    }


def _deduplicate_evidence(values: Sequence[Mapping[str, Any]]) -> list[Dict[str, Any]]:
    result = {}
    for value in values:
        result.setdefault(str(value["evidence_id"]), deepcopy(dict(value)))
    return [result[key] for key in sorted(result)]


def _canonical(value: Any) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _term_match(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left == right:
        return True
    left_tokens = left.split()
    right_tokens = right.split()
    shorter, longer = (
        (left_tokens, right_tokens)
        if len(left_tokens) <= len(right_tokens)
        else (right_tokens, left_tokens)
    )
    return len(shorter) >= 2 and set(shorter) <= set(longer)


def _text(value: Any, maximum: int) -> str:
    return " ".join(str(value or "").split())[:maximum]


def _required_text(value: Any, label: str, maximum: int) -> str:
    result = _text(value, maximum)
    if not result:
        raise HypothesisGeneratorError(f"{label} must not be empty.")
    return result


def _unique_strings(
    values: Iterable[Any], *, maximum: int = 500
) -> list[str]:
    if isinstance(values, str):
        values = [values]
    result = []
    for value in values:
        item = _text(value, maximum)
        if item and item not in result:
            result.append(item)
    return result


def _digest(value: Any) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _locator(item: Mapping[str, Any]) -> str:
    paper = item.get("paper") if isinstance(item.get("paper"), Mapping) else {}
    return _text(
        paper.get("section_id") or paper.get("paper_id") or item.get("url"), 500
    )


def _safe_url(value: str) -> str:
    parts = urlsplit(str(value or ""))
    return urlunsplit((parts.scheme, parts.hostname or "", parts.path, "", ""))


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
