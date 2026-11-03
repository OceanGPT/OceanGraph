from __future__ import annotations

from datetime import datetime, timezone
from importlib import resources
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from .claim_ledger import ClaimLedger
from .llm import OpenAICompatibleLLMClient, extract_chat_message_content
from .query_strategy import AdaptiveSearch, QueryOptionsExhausted
from .quotes import source_quote
from .retrieval import stable_document_id
from .sources import EvidenceSource, PAPER_SEARCH, SearchRequest, SourceResult
from .workspace import WorkspaceStore, stable_evidence_id


SCHEMA_VERSION = "1.0"
SKILL_ID = "ocean-claim-verifier"
QUERY_ROLES = ("support", "conflict", "condition")
RELATIONS = {"supports", "contradicts", "qualifies", "related_only", "insufficient"}
DECISIVE_RELATIONS = {"supports", "contradicts", "qualifies"}
MODE_REQUESTS = {"flash": 1, "standard": 3, "full": 5}
PLAN_FILE = "claim-verification-plan.json"
MATRIX_FILE = "claim-evidence-matrix.json"
RESULT_FILE = "claim-verification.json"
REPORT_FILE = "report-claim-verification.md"
ARTIFACT_FILES = (PLAN_FILE, MATRIX_FILE, RESULT_FILE, REPORT_FILE, "retrieval-progress.json")
DECOMPOSER_PROMPT_FILE = "claim-decomposer-v2.prompt.txt"
ADJUDICATOR_PROMPT_FILE = "evidence-adjudicator-v2.prompt.txt"


class ClaimVerifierError(ValueError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def load_prompt(filename: str) -> str:
    path = resources.files("oceangraph").joinpath("data", "claim-verification", filename)
    try:
        value = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ClaimVerifierError(f"Packaged Claim Verifier prompt is missing: {filename}") from exc
    if value.count("{{INPUT_JSON}}") != 1:
        raise ClaimVerifierError(f"Prompt must contain exactly one input placeholder: {filename}")
    return value


def render_prompt(filename: str, value: Mapping[str, Any]) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return load_prompt(filename).replace("{{INPUT_JSON}}", payload)


def fallback_decomposition(claim_text: str) -> Dict[str, Any]:
    claim = _clean_text(claim_text, maximum=4000)
    if not claim:
        raise ClaimVerifierError("Claim text must not be empty.")
    return {
        "normalized_claim": claim,
        "subject": claim,
        "predicate": "unspecified",
        "object": "unspecified",
        "polarity": "uncertain",
        "modality": "unknown",
        "scope": {"population_or_object": "", "region": "", "time": "", "depth": "", "variables": [], "conditions": []},
        "falsifiable_prediction": claim,
        "queries": [
            {"role": "support", "query": f"{claim} supporting evidence"},
            {"role": "conflict", "query": f"{claim} contradictory evidence null result"},
            {"role": "condition", "query": f"{claim} boundary conditions limitations"},
        ],
    }


def validate_decomposition(value: Mapping[str, Any]) -> Dict[str, Any]:
    required = {"normalized_claim", "subject", "predicate", "object", "polarity", "modality", "scope", "falsifiable_prediction", "queries"}
    if set(value) != required:
        raise ClaimVerifierError("Claim decomposition has missing or unknown fields.")
    result = dict(value)
    for key in ("normalized_claim", "subject", "predicate", "object", "falsifiable_prediction"):
        result[key] = _clean_text(result.get(key), maximum=4000)
        if not result[key]:
            raise ClaimVerifierError(f"Claim decomposition field is empty: {key}")
    if result.get("polarity") not in {"affirmed", "negated", "uncertain"}:
        raise ClaimVerifierError("Invalid decomposition polarity.")
    if result.get("modality") not in {"observed", "associated", "causal", "projected", "hypothesized", "unknown"}:
        raise ClaimVerifierError("Invalid decomposition modality.")
    if not isinstance(result.get("scope"), Mapping):
        raise ClaimVerifierError("Claim decomposition scope must be an object.")
    queries = result.get("queries")
    if not isinstance(queries, list) or [q.get("role") for q in queries if isinstance(q, Mapping)] != list(QUERY_ROLES):
        raise ClaimVerifierError("Claim decomposition must contain support/conflict/condition queries in order.")
    result["queries"] = [{"role": role, "query": _required_query(query, role)} for role, query in zip(QUERY_ROLES, queries)]
    result["scope"] = _normalize_scope(result["scope"])
    return result


def collect_evidence(results: Sequence[tuple[str, SourceResult]], *, rejected_ids: Iterable[str] = (), max_items: int = 15) -> list[Dict[str, Any]]:
    rejected = set(rejected_ids)
    by_evidence: Dict[str, Dict[str, Any]] = {}
    for role, result in results:
        if role not in QUERY_ROLES or not result.ok:
            continue
        for item in result.evidence.get("items", []):
            if not isinstance(item, Mapping):
                continue
            evidence_id = stable_evidence_id(item)
            if evidence_id in rejected:
                continue
            text = _clean_text(item.get("summary"), maximum=1200)
            if not text:
                continue
            current = by_evidence.get(evidence_id)
            if current:
                if role not in current["query_roles"]:
                    current["query_roles"].append(role)
                continue
            paper = item.get("paper") if isinstance(item.get("paper"), Mapping) else {}
            provenance = item.get("provenance") if isinstance(item.get("provenance"), Mapping) else result.provenance
            by_evidence[evidence_id] = {
                "evidence_id": evidence_id,
                "document_id": stable_document_id(item),
                "query_roles": [role],
                "title": _clean_text(item.get("title"), maximum=500),
                "year": _paper_year(paper),
                "doi_or_url": _clean_text(item.get("url"), maximum=500),
                "text": text,
                "locator": _locator(item),
                "provenance": _safe_provenance(provenance),
            }
            if len(by_evidence) >= max_items:
                break
        if len(by_evidence) >= max_items:
            break
    values = list(by_evidence.values())
    while sum(len(v["text"]) for v in values) > 16000 and values:
        values.pop()
    return values


def adjudicator_input(claim: Mapping[str, Any], evidence: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    safe_evidence = []
    for item in evidence:
        safe_evidence.append({key: item.get(key) for key in ("evidence_id", "document_id", "query_roles", "title", "year", "doi_or_url", "text", "locator", "provenance")})
    return {"claim": dict(claim), "evidence": safe_evidence}


def validate_assessments(value: Mapping[str, Any], evidence: Sequence[Mapping[str, Any]]) -> tuple[list[Dict[str, Any]], list[Dict[str, Any]]]:
    raw = value.get("assessments")
    if not isinstance(raw, list):
        raise ClaimVerifierError("Adjudication output requires an assessments array.")
    evidence_by_id = {str(item["evidence_id"]): item for item in evidence}
    accepted, rejected, seen = [], [], set()
    for index, assessment in enumerate(raw):
        reason = None
        if not isinstance(assessment, Mapping):
            reason = "assessment_not_object"
            evidence_id = ""
        else:
            evidence_id = str(assessment.get("evidence_id") or "")
            relation = str(assessment.get("relation") or "")
            quote = str(assessment.get("quote") or "")
            matched_quote = source_quote(str(evidence_by_id.get(evidence_id, {}).get("text", "")), quote)
            if evidence_id not in evidence_by_id:
                reason = "unknown_evidence_id"
            elif evidence_id in seen:
                reason = "duplicate_assessment"
            elif relation not in RELATIONS:
                reason = "invalid_relation"
            elif relation in DECISIVE_RELATIONS and matched_quote is None:
                reason = "quote_not_exact"
            elif len(quote) > 500:
                reason = "quote_too_long"
        if reason:
            rejected.append({"index": index, "evidence_id": evidence_id, "reason": reason})
            continue
        seen.add(evidence_id)
        accepted.append({
            "evidence_id": evidence_id,
            "relation": relation,
            "quote": matched_quote if matched_quote is not None else quote,
            "scope_alignment": str(assessment.get("scope_alignment") or "unknown"),
            "rationale": _clean_text(assessment.get("rationale"), maximum=1000),
            "conditions": _string_items(assessment.get("conditions"), maximum=300),
        })
    return accepted, rejected


def deterministic_verdict(rows: Sequence[Mapping[str, Any]]) -> str:
    support_docs = {r["document_id"] for r in rows if r.get("relation") == "supports"}
    conflict_docs = {r["document_id"] for r in rows if r.get("relation") == "contradicts"}
    if support_docs and conflict_docs:
        return "mixed"
    if support_docs:
        return "supported_with_limits"
    if conflict_docs:
        return "not_supported_by_current_evidence"
    return "insufficient"


def assemble_package(*, workspace_id: str, claim_text: str, claim_id: Optional[str], mode: str, decomposition: Mapping[str, Any], evidence: Sequence[Mapping[str, Any]], adjudication: Optional[Mapping[str, Any]], verification_id: str, created_at: str, request_records: Sequence[Mapping[str, Any]], model_used: bool, model_audits: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    decomp = validate_decomposition(decomposition)
    if adjudication is None:
        accepted, invalid = [], []
    else:
        accepted, invalid = validate_assessments(adjudication, evidence)
    by_id = {a["evidence_id"]: a for a in accepted}
    rows = []
    for item in evidence:
        assessment = by_id.get(str(item["evidence_id"]))
        rows.append({**dict(item), "assessment_status": "assessed" if assessment else "not_assessed", "relation": assessment["relation"] if assessment else "insufficient", "quote": assessment["quote"] if assessment else "", "scope_alignment": assessment["scope_alignment"] if assessment else "unknown", "rationale": assessment["rationale"] if assessment else "", "conditions": assessment["conditions"] if assessment else []})
    verdict = deterministic_verdict(rows) if model_used else "insufficient"
    counts = {relation: sum(1 for row in rows if row["relation"] == relation) for relation in sorted(RELATIONS)}
    plan = {"schema_version": SCHEMA_VERSION, "verification_id": verification_id, "workspace_id": workspace_id, "claim_id": claim_id, "claim_text": claim_text, "workflow_mode": mode, "created_at": created_at, "decomposition": decomp, "request_budget": MODE_REQUESTS[mode], "model_call_budget": 2, "requests": [dict(x) for x in request_records], "model_audit_files": [f"model-stage-{index + 1}.json" for index, _ in enumerate(model_audits)]}
    matrix = {"schema_version": SCHEMA_VERSION, "verification_id": verification_id, "workspace_id": workspace_id, "items": rows, "invalid_assessments": invalid}
    status = "success" if mode != "flash" and model_used and rows and len(accepted) == len(rows) and not invalid else "partial_completion"
    result = {"schema_version": SCHEMA_VERSION, "verification_id": verification_id, "workspace_id": workspace_id, "claim_id": claim_id, "claim_text": claim_text, "status": status, "verdict": verdict, "verdict_method": "deterministic-v1", "model_used": model_used, "counts": {"evidence": len(rows), "documents": len({r["document_id"] for r in rows}), **counts}, "observation_needs": _observation_needs(decomp, rows), "limitations": _limitations(rows, invalid, model_used), "created_at": created_at}
    package = {"plan": plan, "matrix": matrix, "result": result, "model_audits": [dict(x) for x in model_audits]}
    validate_package(package)
    return package


def run_claim_verification(*, store: WorkspaceStore, source: EvidenceSource, workspace_id: str, claim_text: Optional[str] = None, claim_id: Optional[str] = None, mode: str = "standard", max_requests: Optional[int] = None, llm_client: Optional[OpenAICompatibleLLMClient] = None, verification_id: Optional[str] = None, created_at: Optional[str] = None, reused_documents=None, selected_document_ids=None) -> tuple[Dict[str, Any], Path]:
    if bool(claim_text) == bool(claim_id):
        raise ClaimVerifierError("Provide exactly one of claim_text or claim_id.")
    store.load(workspace_id)
    if claim_id:
        claim = ClaimLedger(store).show(workspace_id, claim_id)["claim"]
        if claim.get("review_status") == "rejected":
            raise ClaimVerifierError(f"Cannot verify a rejected Claim: {claim_id}")
        claim_text = str(claim.get("normalized_claim") or claim.get("quoted_claim") or "")
    claim_text = _clean_text(claim_text, maximum=4000)
    if mode not in MODE_REQUESTS:
        raise ClaimVerifierError(f"Unsupported workflow mode: {mode}")
    limit = MODE_REQUESTS[mode] if max_requests is None else int(max_requests)
    if not 0 <= limit <= MODE_REQUESTS[mode]:
        raise ClaimVerifierError(f"max_requests must be between 0 and {MODE_REQUESTS[mode]} for {mode} mode.")
    model_used = llm_client is not None
    model_audits = []
    results, request_records = [], []
    decomposition = None
    attempts = []

    def model_step(prompt, tokens, *, stage):
        record = {"stage": stage, "started_at": utc_now_iso(), "provider_base_url": _safe_url(llm_client.config.llm_base_url),
                  "model": llm_client.config.llm_model, "temperature": 0, "max_tokens": tokens,
                  "request_messages": [{"role": "user", "content": prompt}], "http_status": None}
        attempts.append(record)
        try:
            value, audit = _model_json(llm_client, prompt, tokens, stage=stage)
        except Exception as exc:
            record.update(getattr(exc, "model_audit", {}))
            record["finished_at"] = utc_now_iso()
            failure = {"schema_version": SCHEMA_VERSION, "kind": "claim_model_failure", "workspace_id": workspace_id,
                       "claim_text": claim_text, "failed_stage": stage, "created_at": utc_now_iso(),
                       "decomposition": decomposition, "search_requests": request_records, "model_attempts": attempts,
                       "budget": {"api_requests_used": sum(r.get("provider") == "hosted" for r in request_records), "model_calls_used": len(attempts)},
                       "error": {"type": type(exc).__name__, "message": str(exc)}}
            secrets = [getattr(llm_client.config, key, "") for key in ("llm_api_key", "api_key")]
            def redact(item):
                if isinstance(item, str):
                    for secret in secrets:
                        if secret:
                            item = item.replace(secret, "[REDACTED]")
                    return item
                if isinstance(item, list):
                    return [redact(value) for value in item]
                if isinstance(item, dict):
                    return {redact(key): redact(value) for key, value in item.items()}
                return item
            relative = Path("model-failures") / f"CF-{uuid4().hex}.json"
            path = store.workspace_dir(workspace_id) / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            _write_json(path, redact(failure))
            store.register_artifacts(workspace_id, {"latest_claim_model_failure": str(relative)})
            store.append_event(workspace_id, "claim_model_request_failed", {"stage": stage, "http_status": record["http_status"], "diagnostic": str(relative), "budget": failure["budget"]})
            exc.args = (f"{exc}; diagnostic: {path.resolve()}",)
            raise
        record.update(audit)
        record["finished_at"] = utc_now_iso()
        return value, audit

    if model_used:
        decomposition, audit = model_step(render_prompt(DECOMPOSER_PROMPT_FILE, {"claim_text": claim_text}), 1200, stage="claim_decomposition")
        model_audits.append(audit)
    else:
        decomposition = fallback_decomposition(claim_text)
    decomposition = validate_decomposition(decomposition)
    from .conversation import evidence_rows, seed_items
    search_policy = AdaptiveSearch(source, claim_text, structure=decomposition, prior_items=seed_items(reused_documents or []))
    stop_reason = "workspace_reuse_no_search" if limit == 0 else None
    if limit == 0:
        results = _workspace_evidence_results(store, workspace_id)
        request_records.append({"role": "workspace_reuse", "query": "", "status": "success" if results else "empty", "provider": "workspace", "http_status": None, "error_code": None})
    else:
        seen_documents: set[str] = set()
        for index, query in enumerate(_queries_for_mode(decomposition, mode)[:limit]):
            query = dict(query)
            strategy = "planned"
            if index == limit - 1 and results and all(result.ok and not result.evidence.get("items") for _, result in results):
                query["query"] = decomposition["subject"]
                strategy = "context_fallback"
            try:
                actual, response, decision = search_policy.run(SearchRequest(query=query["query"], kind=PAPER_SEARCH, top_k=5),
                                                             "context_fallback" if strategy == "context_fallback" else query["role"])
            except QueryOptionsExhausted as exc:
                store.append_event(workspace_id, "adaptive_search_stopped", {"reason": str(exc)})
                stop_reason = "authentication_failed" if search_policy.history[-1]["http_status"] in {401, 403} else "query_options_exhausted"
                break
            query["query"] = actual.query
            store.append_event(workspace_id, "adaptive_query_selected", decision)
            results.append((query["role"], response))
            request_records.append({"role": query["role"], "query": query["query"], "strategy": decision["reason"], "status": ("empty" if response.ok and not response.evidence.get("items") else response.status), "provider": response.provider, "http_status": response.http_status, "error_code": response.error.code if response.error else None})
            current_documents = {
                stable_document_id(item)
                for item in response.evidence.get("items", [])
                if isinstance(item, Mapping)
            }
            new_documents = current_documents - seen_documents
            seen_documents.update(current_documents)
            if mode == "full" and index >= 3 and not new_documents:
                stop_reason = "no_new_documents"
                break
    ledger = store.read_evidence_ledger(workspace_id)
    rejected = [key for key, item in ledger["items"].items() if item.get("state") == "rejected"]
    evidence = collect_evidence(results, rejected_ids=rejected)
    seen_ids = {row["evidence_id"] for row in evidence}
    evidence.extend(row for row in evidence_rows(reused_documents or []) if row["evidence_id"] not in seen_ids and row["evidence_id"] not in rejected)
    if selected_document_ids:
        evidence = [row for row in evidence if row["document_id"] in selected_document_ids]
    evidence = evidence[:15]
    while sum(len(row["text"]) for row in evidence) > 16000:
        evidence.pop()
    adjudication = None
    if model_used and evidence:
        prompt_input = adjudicator_input(decomposition, evidence)
        adjudication, audit = model_step(render_prompt(ADJUDICATOR_PROMPT_FILE, prompt_input), 5000, stage="evidence_adjudication")
        model_audits.append(audit)
    now = created_at or utc_now_iso()
    verification_id = verification_id or _new_verification_id(claim_text, now)
    package = assemble_package(workspace_id=workspace_id, claim_text=claim_text, claim_id=claim_id, mode=mode, decomposition=decomposition, evidence=evidence, adjudication=adjudication, verification_id=verification_id, created_at=now, request_records=request_records, model_used=model_used, model_audits=model_audits)
    output_dir = _write_package(store, workspace_id, package)
    progress = search_policy.save_progress(output_dir, budget=limit, stop_reason=stop_reason, report_file=REPORT_FILE)
    store.register_artifacts(workspace_id, {"latest_claim_retrieval_progress": str(progress.relative_to(store.workspace_dir(workspace_id)))})
    return package, output_dir


def render_report(package: Mapping[str, Any]) -> str:
    result, matrix = package["result"], package["matrix"]
    lines = ["# OceanGraph Claim Verification", "", f"- Claim: {result['claim_text']}", f"- Status: `{result['status']}`", f"- Verdict: `{result['verdict']}`", f"- Evidence: {result['counts']['evidence']} sections from {result['counts']['documents']} documents", "", "## Evidence matrix", ""]
    assessed = sum(row["assessment_status"] == "assessed" for row in matrix["items"])
    lines[6:6] = [f"- Sections assessed: {assessed}", f"- Rejected assessments: {len(matrix['invalid_assessments'])}"]
    if not matrix["items"]:
        lines.append("No usable evidence was retrieved.")
    for row in matrix["items"]:
        quote = row["quote"] or ("(not provided for this relation)" if row["assessment_status"] == "assessed" else "(not assessed)")
        lines.extend([f"### {row['title'] or row['evidence_id']}", "", f"- Relation: `{row['relation']}`", f"- Query roles: {', '.join(row['query_roles'])}", f"- Quote: {quote}", f"- Rationale: {row['rationale'] or '(not assessed)'}", ""])
    if matrix["invalid_assessments"]:
        lines.extend(["## Assessment diagnostics", ""])
        for invalid in matrix["invalid_assessments"]:
            lines.append(f"- `{invalid['evidence_id']}`: `{invalid['reason']}`.")
        lines.append("")
    lines.extend(["## Observation needs", ""] + [f"- {x}" for x in result["observation_needs"]] + ["", "## Limitations", ""] + [f"- {x}" for x in result["limitations"]])
    return "\n".join(lines).rstrip() + "\n"


def validate_package(package: Mapping[str, Any]) -> None:
    if set(package) != {"plan", "matrix", "result", "model_audits"}:
        raise ClaimVerifierError("Claim verification package shape is invalid.")
    ids = {package[key].get("verification_id") for key in ("plan", "matrix", "result")}
    if len(ids) != 1:
        raise ClaimVerifierError("Claim verification artifact IDs do not match.")
    expected = deterministic_verdict(package["matrix"]["items"]) if package["result"]["model_used"] else "insufficient"
    if package["result"]["verdict"] != expected:
        raise ClaimVerifierError("Claim verification verdict is inconsistent with evidence rows.")


def _write_package(store: WorkspaceStore, workspace_id: str, package: Mapping[str, Any]) -> Path:
    verification_id = package["result"]["verification_id"]
    relative_dir = Path("claim-verifications") / verification_id
    output = store.workspace_dir(workspace_id) / relative_dir
    if output.exists():
        raise ClaimVerifierError(f"Refusing to overwrite Claim Verification run: {verification_id}")
    output.mkdir(parents=True, exist_ok=False)
    _write_json(output / PLAN_FILE, package["plan"])
    _write_json(output / MATRIX_FILE, package["matrix"])
    _write_json(output / RESULT_FILE, package["result"])
    (output / REPORT_FILE).write_text(render_report(package), encoding="utf-8")
    for index, audit in enumerate(package["model_audits"], start=1):
        _write_json(output / f"model-stage-{index}.json", audit)
    prefix = f"claim_verification_{verification_id}"
    store.register_artifacts(workspace_id, {f"{prefix}_plan": str(relative_dir / PLAN_FILE), f"{prefix}_matrix": str(relative_dir / MATRIX_FILE), f"{prefix}_result": str(relative_dir / RESULT_FILE), f"{prefix}_report": str(relative_dir / REPORT_FILE), "latest_claim_verification": str(relative_dir)})
    store.append_event(workspace_id, "claim_verification_completed", {"verification_id": verification_id, "status": package["result"]["status"], "verdict": package["result"]["verdict"], "artifact_dir": str(relative_dir)})
    return output


def _model_json(client: OpenAICompatibleLLMClient, prompt: str, max_tokens: int, *, stage: str) -> tuple[Dict[str, Any], Dict[str, Any]]:
    response = client.chat_completion([{"role": "user", "content": prompt}], temperature=0, response_format={"type": "json_object"}, max_tokens=max_tokens)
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
        "response_headers": getattr(response, "headers", {}),
        "request_parameters": getattr(response, "request_parameters", {}),
    }
    try:
        if not 200 <= response.status_code < 300:
            raise ClaimVerifierError(f"Claim Verifier model request failed: HTTP {response.status_code}")
        content = extract_chat_message_content(response.data)
        try:
            value = json.loads(content)
        except json.JSONDecodeError as exc:
            data = response.data if isinstance(response.data, Mapping) else {}
            choices = data.get("choices") or []
            first = choices[0] if choices and isinstance(choices[0], Mapping) else {}
            finish_reason = first.get("finish_reason")
            audit["parse_error"] = {"message": exc.msg, "line": exc.lineno, "column": exc.colno,
                                    "position": exc.pos, "finish_reason": finish_reason}
            if finish_reason == "length":
                audit["failure_reason"] = "output_truncated"
                raise ClaimVerifierError(
                    f"Claim Verifier model response is not valid JSON: {stage} output was truncated "
                    f"at max_tokens={max_tokens} (finish_reason=length)."
                ) from exc
            audit["failure_reason"] = "invalid_json"
            raise ClaimVerifierError("Claim Verifier model response is not valid JSON.") from exc
        if not isinstance(value, dict):
            raise ClaimVerifierError("Claim Verifier model response must be a JSON object.")
    except Exception as exc:
        exc.model_audit = audit
        raise
    return value, audit


def _workspace_evidence_results(store: WorkspaceStore, workspace_id: str) -> list[tuple[str, SourceResult]]:
    workspace = store.load(workspace_id)
    items = []
    for run in workspace.get("runs", []):
        path = Path(str(run.get("run_dir") or "")) / "evidence.json"
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        items.extend(item for item in payload.get("items", []) if isinstance(item, Mapping))
    if not items:
        return []
    source_result = SourceResult(provider="workspace", logical_source="paper_wiki", status="success", raw_response={}, evidence={"schema_version": "2.0", "items": items}, provenance={"provider": "workspace", "logical_source": "paper_wiki", "source_version": "workspace-v1"})
    return [(role, source_result) for role in QUERY_ROLES]


def _queries_for_mode(decomposition: Mapping[str, Any], mode: str) -> list[Dict[str, str]]:
    queries = [dict(item) for item in decomposition["queries"]]
    if mode != "full":
        return queries
    prediction = _clean_text(decomposition.get("falsifiable_prediction"), maximum=700)
    scope = decomposition.get("scope") if isinstance(decomposition.get("scope"), Mapping) else {}
    scope_terms = " ".join(
        str(scope.get(key) or "") for key in ("population_or_object", "region", "time", "depth")
    ).strip()
    queries.extend([
        {"role": "support", "query": f"{prediction} independent replication".strip()},
        {"role": "condition", "query": f"{prediction} {scope_terms} moderators limitations".strip()},
    ])
    return queries


def _required_query(value: Mapping[str, Any], role: str) -> str:
    if not isinstance(value, Mapping) or value.get("role") != role:
        raise ClaimVerifierError(f"Invalid {role} query.")
    query = _clean_text(value.get("query"), maximum=1000)
    if not query:
        raise ClaimVerifierError(f"Empty {role} query.")
    return query


def _normalize_scope(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {"population_or_object": _clean_text(value.get("population_or_object"), maximum=500), "region": _clean_text(value.get("region"), maximum=500), "time": _clean_text(value.get("time"), maximum=500), "depth": _clean_text(value.get("depth"), maximum=500), "variables": _string_items(value.get("variables"), maximum=200), "conditions": _string_items(value.get("conditions"), maximum=300)}


def _string_items(value: Any, *, maximum: int) -> list[str]:
    # Preserve legacy scalar text as one item; never iterate it into characters.
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ClaimVerifierError("Scope variables, conditions and assessment conditions must contain strings.")
    return [_clean_text(item, maximum=maximum) for item in value if _clean_text(item, maximum=maximum)]


def _clean_text(value: Any, *, maximum: int) -> str:
    return " ".join(str(value or "").split())[:maximum]


def _paper_year(paper: Mapping[str, Any]) -> Optional[int]:
    publication = paper.get("publication") if isinstance(paper.get("publication"), Mapping) else {}
    try:
        return int(publication.get("year")) if publication.get("year") else None
    except (TypeError, ValueError):
        return None


def _locator(item: Mapping[str, Any]) -> str:
    paper = item.get("paper") if isinstance(item.get("paper"), Mapping) else {}
    return _clean_text(paper.get("section_id") or paper.get("paper_id") or item.get("url"), maximum=500)


def _safe_provenance(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: value.get(key) for key in ("provider", "logical_source", "source_version", "snapshot", "retrieved_at") if value.get(key) is not None}


def _observation_needs(decomp: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> list[str]:
    needs = []
    scope = decomp["scope"]
    for key, label in (("population_or_object", "population/object"), ("region", "region"), ("time", "time range"), ("depth", "depth")):
        if not scope.get(key):
            needs.append(f"Specify the claim's {label}.")
    if not any(row.get("relation") in {"supports", "contradicts"} for row in rows):
        needs.append("Retrieve a directly testing study with a measurable outcome.")
    return needs or ["Replicate the key relationship in an independent dataset."]


def _limitations(rows: Sequence[Mapping[str, Any]], invalid: Sequence[Mapping[str, Any]], model_used: bool) -> list[str]:
    values = []
    if not model_used:
        values.append("Evidence relations were not model-assessed; the retrieval-only result cannot establish support or contradiction.")
    if not rows:
        values.append("No usable paper section was available for assessment.")
    if invalid:
        values.append(f"{len(invalid)} invalid assessment(s) were excluded fail-closed.")
    return values or ["The verdict is limited to the retrieved evidence and declared claim scope."]


def _new_verification_id(claim_text: str, now: str) -> str:
    stamp = now.replace("-", "").replace(":", "").replace("Z", "")[:15]
    digest = hashlib.sha256(claim_text.encode("utf-8")).hexdigest()[:8]
    return f"CV-{stamp}-{digest}"


def _safe_url(value: str) -> str:
    parts = urlsplit(value)
    hostname = parts.hostname or ""
    if parts.port:
        hostname = f"{hostname}:{parts.port}"
    return urlunsplit((parts.scheme, hostname, parts.path, parts.query, ""))


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
