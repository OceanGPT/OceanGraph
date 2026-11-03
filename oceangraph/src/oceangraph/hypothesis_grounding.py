from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from importlib import resources
import json
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence
from urllib.parse import urlsplit, urlunsplit

from .llm import OpenAICompatibleLLMClient, extract_chat_message_content
from .query_strategy import AdaptiveSearch, QueryOptionsExhausted
from .quotes import source_quote
from .retrieval import stable_document_id
from .sources import EvidenceSource, PAPER_SEARCH, SearchRequest, SourceResult
from .workspace import WorkspaceStore, stable_evidence_id


SCHEMA_VERSION = "1.0"
SKILL_ID = "ocean-hypothesis-grounding"
MODE_REQUESTS = {"flash": 3, "standard": 6, "full": 8}
DIMENSIONS = (
    "research_object",
    "relationship",
    "mechanism",
    "data",
    "method",
    "region",
    "time",
    "expected_contribution",
)
OVERLAP_TYPES = {
    "exact_direct",
    "partial_component",
    "same_problem_different_method",
    "same_method_different_problem",
    "background",
    "weakly_related",
    "insufficient",
}
IDEA_FILE = "idea-structure.json"
MATRIX_FILE = "prior-art-matrix.json"
REPORT_FILE = "report-hypothesis-grounding.md"
DECOMPOSER_PROMPT_FILE = "idea-decomposer-v1.prompt.txt"
ADJUDICATOR_PROMPT_FILE = "overlap-adjudicator-v3.prompt.txt"


class HypothesisGroundingError(ValueError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def load_prompt(filename: str) -> str:
    path = resources.files("oceangraph").joinpath("data", "hypothesis-grounding", filename)
    try:
        value = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise HypothesisGroundingError(f"Grounding prompt is unavailable: {filename}") from exc
    if value.count("{{INPUT_JSON}}") != 1:
        raise HypothesisGroundingError("Grounding prompt must have one input placeholder.")
    return value


def render_prompt(filename: str, value: Mapping[str, Any]) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return load_prompt(filename).replace("{{INPUT_JSON}}", payload)


def fallback_decomposition(idea_text: str) -> Dict[str, Any]:
    idea = _text(idea_text, 6000)
    if not idea:
        raise HypothesisGroundingError("Idea text must not be empty.")
    return {
        "normalized_idea": idea,
        "research_object": idea,
        "relationship": "",
        "mechanism": [],
        "data": [],
        "method": [],
        "region": [],
        "time": [],
        "expected_contribution": [],
    }


def validate_decomposition(value: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != set(DIMENSIONS) | {"normalized_idea"}:
        raise HypothesisGroundingError("Idea decomposition fields are invalid.")
    result = {"normalized_idea": _text(value.get("normalized_idea"), 4000)}
    if not result["normalized_idea"]:
        raise HypothesisGroundingError("normalized_idea must not be empty.")
    for name in ("research_object", "relationship"):
        result[name] = _text(value.get(name), 800)
    for name in DIMENSIONS[2:]:
        raw = value.get(name)
        if not isinstance(raw, list):
            raise HypothesisGroundingError(f"Idea dimension must be an array: {name}")
        values = [_text(item, 500) for item in raw]
        values = [item for item in values if item]
        if len(values) > 8 or len(values) != len(set(values)):
            raise HypothesisGroundingError(f"Idea dimension is too large or repeated: {name}")
        result[name] = values
    return result


def build_query_plan(structure: Mapping[str, Any], *, mode: str) -> list[Dict[str, Any]]:
    idea = validate_decomposition(structure)
    if mode not in MODE_REQUESTS:
        raise HypothesisGroundingError(f"Unsupported workflow mode: {mode}")
    base = " ".join(value for value in (idea["research_object"], idea["relationship"]) if value).strip()
    if not base:
        base = idea["normalized_idea"]
    nonempty = [name for name in DIMENSIONS if _dimension_values(idea, name)]
    specs: list[tuple[str, str, list[str]]] = [
        ("direct_precedent", _join_terms(base, *_first_terms(idea, DIMENSIONS[2:])), nonempty),
        ("same_problem", base, [name for name in ("research_object", "relationship") if _dimension_values(idea, name)]),
    ]
    for role, name in (
        ("mechanism", "mechanism"),
        ("method", "method"),
        ("data", "data"),
    ):
        if idea[name]:
            specs.append((role, _join_terms(base, *idea[name]), ["research_object", "relationship", name]))
    scope_terms = list(idea["region"]) + list(idea["time"])
    if scope_terms:
        dims = ["research_object", "relationship"] + [name for name in ("region", "time") if idea[name]]
        specs.append(("scope", _join_terms(base, *scope_terms), dims))
    if idea["expected_contribution"]:
        specs.append(("contribution", _join_terms(base, *idea["expected_contribution"]), ["research_object", "relationship", "expected_contribution"]))
    if mode == "full":
        specs.append(("boundary_check", _join_terms(base, "alternative method region variables"), ["method", "region", "data"]))
    covered = {dimension for _, _, dimensions in specs for dimension in dimensions}
    for dimension in nonempty:
        if dimension not in covered:
            specs.append((dimension, _join_terms(base, *_dimension_values(idea, dimension)), [dimension]))
    unique: list[Dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for role, query, dimensions in specs:
        key = (role, query.casefold())
        if not query or key in seen:
            continue
        seen.add(key)
        unique.append(
            {
                "query_id": f"Q-{len(unique) + 1:04d}",
                "role": role,
                "query": query[:1200],
                "dimensions": [name for name in DIMENSIONS if name in dimensions and _dimension_values(idea, name)],
                "status": "planned_not_executed",
                "provider": None,
                "http_status": None,
                "error_code": None,
            }
        )
    return unique


def collect_documents(
    results: Sequence[tuple[Mapping[str, Any], SourceResult]],
    *,
    rejected_ids: Iterable[str] = (),
) -> list[Dict[str, Any]]:
    rejected = set(rejected_ids)
    documents: Dict[str, Dict[str, Any]] = {}
    for query, response in results:
        if not response.ok:
            continue
        for item in response.evidence.get("items", []):
            if not isinstance(item, Mapping):
                continue
            evidence_id = stable_evidence_id(item)
            if evidence_id in rejected:
                continue
            text = _text(item.get("summary"), 1200)
            if not text:
                continue
            document_id = stable_document_id(item)
            paper = item.get("paper") if isinstance(item.get("paper"), Mapping) else {}
            document = documents.setdefault(
                document_id,
                {
                    "document_id": document_id,
                    "title": _text(item.get("title"), 500),
                    "year": _year(paper),
                    "doi_or_url": _text(item.get("url"), 500),
                    "query_ids": [],
                    "query_roles": [],
                    "evidence": [],
                },
            )
            if query["query_id"] not in document["query_ids"]:
                document["query_ids"].append(query["query_id"])
            if query["role"] not in document["query_roles"]:
                document["query_roles"].append(query["role"])
            if evidence_id not in {entry["evidence_id"] for entry in document["evidence"]}:
                document["evidence"].append(
                    {
                        "evidence_id": evidence_id,
                        "locator": _locator(item),
                        "text": text,
                    }
                )
    return list(documents.values())


def select_adjudication_input(
    structure: Mapping[str, Any], documents: Sequence[Mapping[str, Any]]
) -> tuple[Dict[str, Any], set[str]]:
    selected = []
    skipped: set[str] = set()
    total_chars = 0
    for index, raw in enumerate(documents):
        document_id = str(raw["document_id"])
        units = []
        for evidence in list(raw.get("evidence") or [])[:2]:
            text = _text(evidence.get("text"), 1200)
            if total_chars + len(text) > 24000:
                continue
            units.append(
                {
                    "evidence_id": str(evidence["evidence_id"]),
                    "locator": _text(evidence.get("locator"), 500),
                    "text": text,
                }
            )
            total_chars += len(text)
        if index >= 20 or not units:
            skipped.add(document_id)
            continue
        selected.append(
            {
                "document_id": document_id,
                "title": _text(raw.get("title"), 500),
                "year": raw.get("year"),
                "doi_or_url": _text(raw.get("doi_or_url"), 500),
                "query_roles": list(raw.get("query_roles") or []),
                "evidence": units,
            }
        )
    return {"idea": validate_decomposition(structure), "documents": selected}, skipped


def validate_assessments(
    value: Mapping[str, Any], adjudication_input: Mapping[str, Any]
) -> tuple[list[Dict[str, Any]], list[Dict[str, Any]]]:
    raw = value.get("assessments") if isinstance(value, Mapping) else None
    if not isinstance(raw, list):
        raise HypothesisGroundingError("Overlap output requires an assessments array.")
    documents = {str(item["document_id"]): item for item in adjudication_input["documents"]}
    accepted: list[Dict[str, Any]] = []
    rejected: list[Dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        reason = None
        document_id = str(item.get("document_id") or "") if isinstance(item, Mapping) else ""
        overlap = str(item.get("overlap_type") or "") if isinstance(item, Mapping) else ""
        matched = list(item.get("matched_dimensions") or []) if isinstance(item, Mapping) else []
        differing = list(item.get("differing_dimensions") or []) if isinstance(item, Mapping) else []
        quotes = list(item.get("evidence_quotes") or []) if isinstance(item, Mapping) else []
        if not isinstance(item, Mapping):
            reason = "assessment_not_object"
        elif set(item) != {"document_id", "overlap_type", "matched_dimensions", "differing_dimensions", "evidence_quotes", "rationale"}:
            reason = "invalid_fields"
        elif document_id not in documents:
            reason = "unknown_document_id"
        elif document_id in seen:
            reason = "duplicate_assessment"
        elif overlap not in OVERLAP_TYPES:
            reason = "invalid_overlap_type"
        elif set(matched) - set(DIMENSIONS) or set(differing) - set(DIMENSIONS) or set(matched) & set(differing):
            reason = "invalid_dimensions"
        else:
            evidence = {str(unit["evidence_id"]): str(unit["text"]) for unit in documents[document_id]["evidence"]}
            normalized_quotes = []
            for quote in quotes:
                evidence_id = str(quote.get("evidence_id") or "") if isinstance(quote, Mapping) else ""
                text = str(quote.get("quote") or "") if isinstance(quote, Mapping) else ""
                matched_quote = source_quote(evidence.get(evidence_id, ""), text)
                if not isinstance(quote, Mapping) or set(quote) != {"evidence_id", "quote"} or evidence_id not in evidence or matched_quote is None:
                    reason = "quote_not_exact"
                    break
                normalized_quotes.append({"evidence_id": evidence_id, "quote": matched_quote})
            if reason is None:
                reason = _classification_error(overlap, set(matched), set(differing), normalized_quotes)
        if reason:
            rejected.append({"index": index, "document_id": document_id, "reason": reason})
            continue
        seen.add(document_id)
        accepted.append(
            {
                "document_id": document_id,
                "overlap_type": overlap,
                "matched_dimensions": [name for name in DIMENSIONS if name in matched],
                "differing_dimensions": [name for name in DIMENSIONS if name in differing],
                "evidence_quotes": normalized_quotes,
                "rationale": _text(item.get("rationale"), 1500),
            }
        )
    return accepted, rejected


def assemble_grounding(
    *,
    workspace_id: str,
    idea_text: str,
    mode: str,
    structure: Mapping[str, Any],
    queries: Sequence[Mapping[str, Any]],
    documents: Sequence[Mapping[str, Any]],
    adjudication: Optional[Mapping[str, Any]],
    grounding_id: str,
    created_at: str,
    structure_source: str,
    model_used: bool,
    model_audits: Sequence[Mapping[str, Any]] = (),
) -> Dict[str, Any]:
    normalized = validate_decomposition(structure)
    adjudication_input, budget_skipped = select_adjudication_input(normalized, documents)
    if adjudication is None:
        accepted, invalid = [], []
    else:
        accepted, invalid = validate_assessments(adjudication, adjudication_input)
    by_document = {item["document_id"]: item for item in accepted}
    rows = []
    for document in documents:
        document_id = str(document["document_id"])
        assessment = by_document.get(document_id)
        if assessment:
            assessment_status = "assessed"
        elif document_id in budget_skipped:
            assessment_status = "unassessed_due_to_budget"
        else:
            assessment_status = "unassessed"
        rows.append(
            {
                **deepcopy(dict(document)),
                "assessment_status": assessment_status,
                "overlap_type": assessment["overlap_type"] if assessment else None,
                "matched_dimensions": assessment["matched_dimensions"] if assessment else [],
                "differing_dimensions": assessment["differing_dimensions"] if assessment else [],
                "evidence_quotes": assessment["evidence_quotes"] if assessment else [],
                "rationale": assessment["rationale"] if assessment else "",
            }
        )
    failed_queries = [item for item in queries if item["status"] == "error"]
    unexecuted = [item for item in queries if item["status"] == "planned_not_executed"]
    threat, conclusion = aggregate_risk(rows, model_used=model_used, failed_queries=bool(failed_queries))
    nonempty = {name for name in DIMENSIONS if _dimension_values(normalized, name)}
    executed_coverage = {
        dimension
        for query in queries
        if query["status"] in {"success", "empty"}
        for dimension in query["dimensions"]
    }
    next_queries = _next_queries(normalized, rows, nonempty - executed_coverage, failed_queries)
    next_queries = list(dict.fromkeys(next_queries + [query["query"] for query in unexecuted]))[:8]
    status = "success"
    if not rows or not model_used or failed_queries or invalid or any(row["assessment_status"] != "assessed" for row in rows):
        status = "partial_completion"
    executed = [item for item in queries if item["status"] != "planned_not_executed"]
    if executed and all(item["status"] == "error" for item in executed):
        status = "internal_error"
    idea = {
        "schema_version": SCHEMA_VERSION,
        "grounding_id": grounding_id,
        "workspace_id": workspace_id,
        "idea_text": _text(idea_text, 6000),
        "structure": normalized,
        "structure_source": structure_source,
        "constraints": {},
        "fingerprint_sha256": _digest(normalized),
        "created_at": created_at,
    }
    matrix = {
        "schema_version": SCHEMA_VERSION,
        "grounding_id": grounding_id,
        "workspace_id": workspace_id,
        "workflow_mode": mode,
        "status": status,
        "threat_level": threat,
        "conclusion": conclusion,
        "model_used": model_used,
        "queries": [deepcopy(dict(item)) for item in queries],
        "documents": rows,
        "invalid_assessments": invalid,
        "coverage": {
            "nonempty_dimensions": sorted(nonempty),
            "executed_dimensions": sorted(executed_coverage),
            "uncovered_dimensions": sorted(nonempty - executed_coverage),
            "unexecuted_query_ids": [item["query_id"] for item in unexecuted],
            "failed_query_ids": [item["query_id"] for item in failed_queries],
            "unassessed_documents": sum(row["assessment_status"] != "assessed" for row in rows),
        },
        "next_queries": next_queries,
        "counts": {
            "source_requests": sum(item["status"] != "planned_not_executed" for item in queries),
            "api_requests": sum(
                item["status"] != "planned_not_executed"
                and item.get("provider") == "hosted"
                for item in queries
            ),
            "documents": len(rows),
            "assessed": sum(row["assessment_status"] == "assessed" for row in rows),
            "invalid_assessments": len(invalid),
        },
        "model_audit_files": [f"llm/model-stage-{index + 1}.json" for index, _ in enumerate(model_audits)],
        "created_at": created_at,
    }
    package = {"idea": idea, "matrix": matrix, "model_audits": [deepcopy(dict(x)) for x in model_audits]}
    validate_package(package)
    return package


def aggregate_risk(
    rows: Sequence[Mapping[str, Any]], *, model_used: bool, failed_queries: bool
) -> tuple[str, str]:
    if not model_used or failed_queries or not any(row.get("assessment_status") == "assessed" for row in rows):
        return "indeterminate", "indeterminate"
    types = {str(row.get("overlap_type")) for row in rows if row.get("assessment_status") == "assessed"}
    if "exact_direct" in types:
        return "critical", "direct_precedent_found"
    if "same_problem_different_method" in types:
        return "high", "overlap_risk_found"
    if types & {"partial_component", "same_method_different_problem"}:
        return "medium", "overlap_risk_found"
    if types <= {"background", "weakly_related", "insufficient"}:
        return "low", "no_direct_precedent_found_within_scope"
    return "indeterminate", "indeterminate"


def run_hypothesis_grounding(
    *,
    store: WorkspaceStore,
    source: EvidenceSource,
    workspace_id: str,
    idea_text: str,
    mode: str = "standard",
    max_requests: Optional[int] = None,
    top_k: int = 5,
    llm_client: Optional[OpenAICompatibleLLMClient] = None,
    grounding_id: Optional[str] = None,
    created_at: Optional[str] = None,
    reused_documents: Optional[Sequence[Mapping[str, Any]]] = None,
    selected_document_ids: Optional[Sequence[str]] = None,
) -> tuple[Dict[str, Any], Path]:
    store.load(workspace_id)
    idea_text = _text(idea_text, 6000)
    if not idea_text:
        raise HypothesisGroundingError("Idea text must not be empty.")
    if mode not in MODE_REQUESTS:
        raise HypothesisGroundingError(f"Unsupported workflow mode: {mode}")
    limit = MODE_REQUESTS[mode] if max_requests is None else int(max_requests)
    if limit < 0 or limit > MODE_REQUESTS[mode]:
        raise HypothesisGroundingError(f"max_requests must be between 0 and {MODE_REQUESTS[mode]} for {mode} mode.")
    if top_k < 1:
        raise HypothesisGroundingError("top_k must be at least 1.")
    audits = []
    model_used = llm_client is not None
    if model_used:
        structure, audit = _model_json(
            llm_client,
            render_prompt(DECOMPOSER_PROMPT_FILE, {"idea_text": idea_text, "constraints": {}}),
            1500,
            stage="idea_decomposition",
        )
        audits.append(audit)
        source_name = "model"
    else:
        structure = fallback_decomposition(idea_text)
        source_name = "deterministic_fallback"
    structure = validate_decomposition(structure)
    queries = build_query_plan(structure, mode=mode)
    from .conversation import merge_documents, seed_items
    reused_documents = list(reused_documents or [])
    search_policy = AdaptiveSearch(source, idea_text, structure=structure, prior_items=seed_items(reused_documents))
    stop_reason = None
    results: list[tuple[Mapping[str, Any], SourceResult]] = []
    scheduled_queries = queries[:limit]
    for index, query in enumerate(scheduled_queries):
        if index == len(scheduled_queries) - 1 and results and all(response.ok and not response.evidence.get("items") for _, response in results):
            query = {
                "query_id": f"Q-{len(queries) + 1:04d}", "role": "context_fallback",
                "query": structure["research_object"] or structure["normalized_idea"],
                "dimensions": ["research_object"] if structure["research_object"] else [],
                "status": "planned_not_executed", "provider": None,
                "http_status": None, "error_code": None,
            }
            queries.append(query)
        try:
            actual, response, decision = search_policy.run(SearchRequest(query=query["query"], kind=PAPER_SEARCH, top_k=top_k), query["role"])
        except QueryOptionsExhausted as exc:
            store.append_event(workspace_id, "adaptive_search_stopped", {"reason": str(exc)})
            stop_reason = "authentication_failed" if search_policy.history[-1]["http_status"] in {401, 403} else "query_options_exhausted"
            break
        query["query"] = actual.query
        store.append_event(workspace_id, "adaptive_query_selected", decision)
        query["status"] = "success" if response.ok and response.evidence.get("items") else ("empty" if response.ok else "error")
        query["provider"] = response.provider
        query["http_status"] = response.http_status
        query["error_code"] = response.error.code if response.error else None
        results.append((query, response))
    rejected = [
        evidence_id
        for evidence_id, item in store.read_evidence_ledger(workspace_id)["items"].items()
        if item.get("state") == "rejected"
    ]
    documents = collect_documents(results, rejected_ids=rejected)
    documents = merge_documents(documents, reused_documents)
    if selected_document_ids:
        documents = [doc for doc in documents if doc["document_id"] in selected_document_ids]
    for doc in documents:
        doc["evidence"] = [unit for unit in doc["evidence"] if unit["evidence_id"] not in rejected]
    documents = [doc for doc in documents if doc["evidence"]]
    adjudication = None
    adjudication_input, _ = select_adjudication_input(structure, documents)
    successful_requests = any(query["status"] in {"success", "empty"} for query in queries[:limit])
    if model_used and documents and (successful_requests or reused_documents):
        adjudication, audit = _model_json(
            llm_client,
            render_prompt(ADJUDICATOR_PROMPT_FILE, adjudication_input),
            6000,
            stage="overlap_adjudication",
        )
        audits.append(audit)
    now = created_at or utc_now_iso()
    grounding_id = grounding_id or f"HG-{_digest({'idea': idea_text, 'created_at': now})[:20]}"
    package = assemble_grounding(
        workspace_id=workspace_id,
        idea_text=idea_text,
        mode=mode,
        structure=structure,
        queries=queries,
        documents=documents,
        adjudication=adjudication,
        grounding_id=grounding_id,
        created_at=now,
        structure_source=source_name,
        model_used=model_used,
        model_audits=audits,
    )
    output = write_package(store, workspace_id, package)
    progress = search_policy.save_progress(output, budget=limit, stop_reason=stop_reason, report_file=REPORT_FILE)
    store.register_artifacts(workspace_id, {"latest_grounding_retrieval_progress": str(progress.relative_to(store.workspace_dir(workspace_id)))})
    return package, output


def validate_package(package: Mapping[str, Any]) -> None:
    if set(package) != {"idea", "matrix", "model_audits"}:
        raise HypothesisGroundingError("Grounding package shape is invalid.")
    idea, matrix = package["idea"], package["matrix"]
    if idea.get("grounding_id") != matrix.get("grounding_id") or idea.get("workspace_id") != matrix.get("workspace_id"):
        raise HypothesisGroundingError("Grounding artifact identity is inconsistent.")
    if idea.get("fingerprint_sha256") != _digest(validate_decomposition(idea.get("structure") or {})):
        raise HypothesisGroundingError("Idea fingerprint is invalid.")
    expected = aggregate_risk(
        matrix.get("documents") or [],
        model_used=bool(matrix.get("model_used")),
        failed_queries=bool((matrix.get("coverage") or {}).get("failed_query_ids")),
    )
    if (matrix.get("threat_level"), matrix.get("conclusion")) != expected:
        raise HypothesisGroundingError("Grounding risk aggregation is inconsistent.")


def write_package(
    store: WorkspaceStore, workspace_id: str, package: Mapping[str, Any]
) -> Path:
    grounding_id = str(package["idea"]["grounding_id"])
    relative = Path("hypothesis-groundings") / grounding_id
    output = store.workspace_dir(workspace_id) / relative
    if output.exists():
        raise HypothesisGroundingError(f"Refusing to overwrite Grounding run: {grounding_id}")
    output.mkdir(parents=True, exist_ok=False)
    _write_json(output / IDEA_FILE, package["idea"])
    _write_json(output / MATRIX_FILE, package["matrix"])
    (output / REPORT_FILE).write_text(render_report(package), encoding="utf-8")
    if package["model_audits"]:
        audit_dir = output / "llm"
        audit_dir.mkdir()
        for index, audit in enumerate(package["model_audits"], start=1):
            _write_json(audit_dir / f"model-stage-{index}.json", audit)
    store.register_artifacts(
        workspace_id,
        {
            "latest_hypothesis_grounding": str(relative),
            "latest_idea_structure": str(relative / IDEA_FILE),
            "latest_prior_art_matrix": str(relative / MATRIX_FILE),
            "latest_hypothesis_grounding_report": str(relative / REPORT_FILE),
        },
    )
    store.append_event(
        workspace_id,
        "hypothesis_grounding_completed",
        {
            "grounding_id": grounding_id,
            "status": package["matrix"]["status"],
            "threat_level": package["matrix"]["threat_level"],
            "artifact_dir": str(relative),
        },
    )
    return output


def render_report(package: Mapping[str, Any]) -> str:
    idea, matrix = package["idea"], package["matrix"]
    lines = [
        "# OceanGraph hypothesis grounding",
        "",
        f"- Idea: {idea['structure']['normalized_idea']}",
        f"- Status: `{matrix['status']}`",
        f"- Prior-art threat: `{matrix['threat_level']}`",
        f"- Scoped conclusion: `{matrix['conclusion']}`",
        f"- API requests: {matrix['counts']['api_requests']}",
        f"- Evidence-source requests: {matrix['counts']['source_requests']}",
        f"- Documents: {matrix['counts']['documents']}",
        f"- Documents assessed: {matrix['counts']['assessed']}",
        f"- Rejected assessments: {matrix['counts']['invalid_assessments']}",
        "",
        "## Prior-work matrix",
        "",
    ]
    if not matrix["documents"]:
        lines.append("No candidate document was available for semantic assessment.")
    for row in matrix["documents"]:
        lines.extend(
            [
                f"### {row['title'] or row['document_id']}",
                "",
                f"- Source identifier: {row['doi_or_url'] or '(missing)'}",
                f"- Assessment: `{row['assessment_status']}`",
                f"- Overlap: `{row['overlap_type'] or 'unassessed'}`",
                f"- Matched dimensions: {', '.join(row['matched_dimensions']) or '(none)' }",
                f"- Differing dimensions: {', '.join(row['differing_dimensions']) or '(none)' }",
                f"- Rationale: {row['rationale'] or '(not assessed)' }",
                "",
            ]
        )
    if not matrix["model_used"] or matrix["coverage"]["unassessed_documents"] or matrix["invalid_assessments"]:
        lines.extend(["## Assessment diagnostics", ""])
        if not matrix["model_used"]:
            lines.append("- Semantic assessment was not run: configure OCEANGRAPH_LLM_BASE_URL, OCEANGRAPH_LLM_API_KEY and OCEANGRAPH_LLM_MODEL.")
        elif not matrix["counts"]["assessed"]:
            lines.append("- No model assessment passed validation; no semantic conclusion can be derived from the retrieved documents.")
        rejected_ids = set()
        for invalid in matrix["invalid_assessments"]:
            document_id = invalid["document_id"]
            rejected_ids.add(document_id)
            detail = ""
            if invalid["reason"] == "invalid_dimensions":
                detail = "; dimension arrays must contain only " + ", ".join(DIMENSIONS) + ", with no dimension in both arrays"
            lines.append(f"- Rejected assessment for `{document_id}`: `{invalid['reason']}`{detail}.")
        if matrix["model_used"]:
            for row in matrix["documents"]:
                if row["assessment_status"] != "assessed" and row["document_id"] not in rejected_ids:
                    reason = "assessment input budget exceeded" if row["assessment_status"] == "unassessed_due_to_budget" else "model returned no assessment for this document"
                    lines.append(f"- `{row['document_id']}`: {reason}.")
        lines.append("")
    lines.extend(["## Coverage limits", ""])
    if any(query["role"] == "context_fallback" and query["status"] != "planned_not_executed" for query in matrix["queries"]):
        lines.append("- The last available request was broadened to background context after empty targeted searches; context retrieval does not by itself establish a direct precedent.")
    if any(not str(row.get("doi_or_url") or "").startswith(("http://", "https://", "doi:", "10.")) for row in matrix["documents"]):
        lines.append("- Some records lack a resolvable source URL/DOI; verify original sources before citing them as prior work.")
    coverage = matrix["coverage"]
    lines.append(f"- Uncovered dimensions: {', '.join(coverage['uncovered_dimensions']) or '(none)'}")
    lines.append(f"- Unexecuted queries: {', '.join(coverage['unexecuted_query_ids']) or '(none)'}")
    lines.append(f"- Failed queries: {', '.join(coverage['failed_query_ids']) or '(none)'}")
    lines.extend(["", "## Next queries", ""])
    lines.extend(f"- {query}" for query in matrix["next_queries"])
    if not matrix["next_queries"]:
        lines.append("- None generated from the recorded coverage and differences.")
    lines.extend(
        [
            "",
            "The conclusion is limited to this OceanGraph query plan, request budget, filters, and visible evidence passages.",
            "",
        ]
    )
    return "\n".join(lines)


def _classification_error(
    overlap: str,
    matched: set[str],
    differing: set[str],
    quotes: Sequence[Mapping[str, str]],
) -> Optional[str]:
    if overlap == "exact_direct" and (not {"research_object", "relationship"} <= matched or not quotes):
        return "inconsistent_exact_direct"
    if overlap == "same_problem_different_method" and (
        not {"research_object", "relationship"} <= matched or "method" not in differing
    ):
        return "inconsistent_problem_method"
    if overlap == "same_method_different_problem" and (
        "method" not in matched or not ({"research_object", "relationship"} & differing)
    ):
        return "inconsistent_method_problem"
    return None


def _next_queries(
    structure: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
    uncovered: set[str],
    failed: Sequence[Mapping[str, Any]],
) -> list[str]:
    base = _join_terms(structure["research_object"], structure["relationship"])
    values = []
    for dimension in sorted(uncovered):
        values.append(_join_terms(base, *_dimension_values(structure, dimension)))
    for row in rows:
        if row.get("assessment_status") == "assessed":
            for dimension in row.get("differing_dimensions") or []:
                values.append(_join_terms(base, *_dimension_values(structure, dimension), "comparison"))
    values.extend(str(item["query"]) for item in failed)
    result = []
    for value in values:
        value = _text(value, 1200)
        if value and value not in result:
            result.append(value)
    return result[:8]


def _model_json(
    client: OpenAICompatibleLLMClient, prompt: str, max_tokens: int, *, stage: str
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    response = client.chat_completion(
        [{"role": "user", "content": prompt}],
        temperature=0,
        response_format={"type": "json_object"},
        max_tokens=max_tokens,
    )
    if not 200 <= response.status_code < 300:
        raise HypothesisGroundingError(f"Grounding model request failed: HTTP {response.status_code}")
    try:
        value = json.loads(extract_chat_message_content(response.data))
    except json.JSONDecodeError as exc:
        raise HypothesisGroundingError("Grounding model response is not valid JSON.") from exc
    if not isinstance(value, dict):
        raise HypothesisGroundingError("Grounding model response must be an object.")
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


def _dimension_values(structure: Mapping[str, Any], name: str) -> list[str]:
    value = structure.get(name)
    if name in {"research_object", "relationship"}:
        return [_text(value, 800)] if _text(value, 800) else []
    return [_text(item, 500) for item in value or [] if _text(item, 500)]


def _first_terms(structure: Mapping[str, Any], names: Sequence[str]) -> list[str]:
    return [values[0] for name in names if (values := _dimension_values(structure, name))]


def _join_terms(*values: str) -> str:
    return " ".join(dict.fromkeys(_text(value, 1200) for value in values if _text(value, 1200)))


def _text(value: Any, maximum: int) -> str:
    return " ".join(str(value or "").split())[:maximum]


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _year(paper: Mapping[str, Any]) -> Optional[int]:
    publication = paper.get("publication") if isinstance(paper.get("publication"), Mapping) else {}
    try:
        return int(publication.get("year")) if publication.get("year") else None
    except (TypeError, ValueError):
        return None


def _locator(item: Mapping[str, Any]) -> str:
    paper = item.get("paper") if isinstance(item.get("paper"), Mapping) else {}
    return _text(paper.get("section_id") or paper.get("paper_id") or item.get("url"), 500)


def _safe_url(value: str) -> str:
    parts = urlsplit(str(value or ""))
    return urlunsplit((parts.scheme, parts.hostname or "", parts.path, "", ""))


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
