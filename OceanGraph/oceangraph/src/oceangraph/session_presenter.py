"""Bounded English presentation attempts; never a scientific adjudicator."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from importlib import resources
import json
from pathlib import Path

from .conversation import _write
from .llm import extract_chat_message_content
from .session_reports import _read_artifacts, _retrieval_snippets, english, view_path

MAX_OUTPUT_TOKENS = 1200
TEMPERATURE = 0.2
PROMPT_VERSION = "english-summary-v2"


class PresentationError(ValueError):
    pass


def presentation_input(session, record, view):
    """Send bounded source content, never a whole report or transport diagnostic."""
    data = _read_artifacts(session, record.get("payload") or {})
    rows = []
    for artifact in data.values():
        rows.extend(row for key in ("items", "documents", "evidence", "papers")
                    for row in (artifact.get(key) or []) if isinstance(row, dict))
    evidence = []
    for number, selected in enumerate(view["evidence"], 1):
        original = next((row for row in rows
                         if str(row.get("evidence_id") or row.get("document_id")) == selected["source_id"]), {})
        text = original.get("text")
        if not text and isinstance(original.get("evidence"), list):
            text = " ".join(str(item.get("text") or "") for item in original["evidence"] if isinstance(item, dict))
        if not text:
            text = selected.get("quote") or _retrieval_snippets(original)
        assessment = original.get("rationale") or selected["summary"]
        if "snippets" in original and original.get("assessment_status") != "assessed":
            # A review excerpt is retrieval data, not an accepted model judgment.
            assessment = ""
        evidence.append({
            "source_id": f"S{number}",
            "title": str(original.get("title") or selected["title"])[:500],
            "passage": str(text or "")[:1400],
            "accepted_assessment": str(assessment)[:700],
            "relation": selected["relation"],
        })
    payload = record.get("payload") or {}
    clarification = payload.get("clarification_question") or payload.get("clarification")
    return {
        "question": str(record["question"])[:4000],
        "result": {"conclusion": view["conclusion"], "execution_status": view["status"],
                   "delivery_status": view["acceptance"], "limitations": view["limitations"],
                   "clarification": str(clarification or "")[:800]},
        "evidence": evidence,
    }


def validate_presentation(value, sources):
    if not isinstance(value, dict) or set(value) != {"question", "summary", "evidence", "limitations", "next_question"}:
        raise PresentationError("The English presentation returned unexpected fields.")

    def string(text, name, maximum, *, allow_empty=False, words=None):
        if not isinstance(text, str) or len(text) > maximum or not allow_empty and not text.strip():
            raise PresentationError(f"Invalid English presentation field: {name}.")
        if english(text, None) is None:
            raise PresentationError(f"The presentation field {name} is not in English.")
        if words is not None and len(text.split()) > words:
            raise PresentationError(f"The presentation field {name} exceeds its word limit.")
        return text.strip()

    string(value["question"], "question", 1500)
    string(value["summary"], "summary", 700, words=80)
    string(value["next_question"], "next_question", 250, allow_empty=True)
    limitations = value["limitations"]
    if not isinstance(limitations, list) or len(limitations) > 2:
        raise PresentationError("Invalid presentation limitations.")
    for item in limitations:
        string(item, "limitations", 300)
    rows = value["evidence"]
    if not isinstance(rows, list) or len(rows) != len(sources):
        raise PresentationError("The presentation changed the supplied source count.")
    for row, source in zip(rows, sources):
        if not isinstance(row, dict) or set(row) != {"source_id", "title", "summary"} or row["source_id"] != source["source_id"]:
            raise PresentationError("The presentation changed a supplied source identifier or order.")
        string(row["title"], "title", 500)
        string(row["summary"], "evidence summary", 350, words=35)
    return value


class SessionPresenter:
    def __init__(self, client, *, max_retries=None):
        self.client = client
        self.max_retries = client.config.session_summary_retries if max_retries is None else max_retries
        if type(self.max_retries) is not int or self.max_retries not in {0, 1, 2}:
            raise ValueError("Summary max_retries must be 0, 1, or 2.")

    def enrich(self, session, record, view):
        """Preserve canonical fields, original records, and failed model responses."""
        if view["mode"] == "history" or view["status"] == "failed" or record.get("error"):
            return view
        enriched = deepcopy(view)
        audit_path = session.root / "presentations" / (record["turn_id"] + ".json")
        if audit_path.exists():
            # A completed or failed attempt is not retried when a Session reopens.
            return view
        input_value = presentation_input(session, record, view)
        template = resources.files("oceangraph").joinpath("data", "session-presentation", PROMPT_VERSION + ".prompt.txt").read_text(encoding="utf-8")
        compact_input = json.dumps(input_value, ensure_ascii=False, separators=(",", ":"))
        prompt = template.replace("{{INPUT_JSON}}", compact_input)
        config = self.client.config
        audit = {
            "schema_version": "1.0", "stage": "session_english_presentation", "turn_id": record["turn_id"],
            "prompt_version": PROMPT_VERSION, "prompt_sha256": hashlib.sha256(template.encode()).hexdigest(),
            "input_sha256": hashlib.sha256(compact_input.encode()).hexdigest(),
            "model": config.llm_model, "provider_base_url": config.llm_base_url,
            "temperature": TEMPERATURE, "max_tokens": MAX_OUTPUT_TOKENS, "attempted_calls": 0,
            "max_retries": self.max_retries, "max_attempts": self.max_retries + 1,
            "retry_policy": "invalid_output_only", "attempts": [],
            "started_at": datetime.now(timezone.utc).isoformat(),
            "request_messages": [{"role": "user", "content": prompt}],
            "source_map": {f"S{i}": item["source_id"] for i, item in enumerate(view["evidence"], 1)},
            "source_passage_lengths": [len(item["passage"]) for item in input_value["evidence"]],
            "http_status": None, "status": "failed",
        }
        enriched["presentation_model_calls"] = 0
        enriched["presentation_audit"] = str(audit_path.resolve())

        def redact(item):
            if isinstance(item, str):
                for secret in (config.llm_api_key, config.api_key):
                    if secret:
                        item = item.replace(secret, "[REDACTED]")
                return item
            if isinstance(item, list):
                return [redact(value) for value in item]
            if isinstance(item, dict):
                return {redact(key): redact(value) for key, value in item.items()}
            return item

        def persist():
            audit["updated_at"] = datetime.now(timezone.utc).isoformat()
            _write(audit_path, redact(audit))
            _write(view_path(session, record["turn_id"]), enriched)

        try:
            for number in range(1, self.max_retries + 2):
                attempt = {"attempt": number, "status": "failed", "http_status": None,
                           "started_at": datetime.now(timezone.utc).isoformat(), "retryable": False}
                audit["attempts"].append(attempt)
                audit["attempted_calls"] = number
                enriched["presentation_model_calls"] = number
                value = None
                try:
                    response = self.client.chat_completion(
                        deepcopy(audit["request_messages"]), temperature=TEMPERATURE,
                        response_format={"type": "json_object"}, max_tokens=MAX_OUTPUT_TOKENS,
                    )
                    attempt.update(http_status=response.status_code, response=response.data,
                                   response_headers=getattr(response, "headers", {}),
                                   request_parameters=getattr(response, "request_parameters", {}))
                    if not 200 <= response.status_code < 300:
                        raise PresentationError(f"The English presentation request failed: HTTP {response.status_code}.")
                    value = json.loads(extract_chat_message_content(response.data))
                    value = validate_presentation(value, input_value["evidence"])
                except (Exception, KeyboardInterrupt) as exc:
                    attempt["error"] = {"type": type(exc).__name__, "message": str(exc)}
                    attempt["retryable"] = (attempt["http_status"] is not None
                                            and 200 <= attempt["http_status"] < 300
                                            and isinstance(exc, (json.JSONDecodeError, PresentationError)))
                    if isinstance(exc, KeyboardInterrupt):
                        attempt["retryable"] = False
                        raise
                else:
                    attempt["status"] = "success"
                    # Only display text can change. Canonical fields stay fixed.
                    enriched["question"] = record["question"] if english(record["question"]) else value["question"]
                    enriched["question_source"] = "original" if english(record["question"]) else "model_translation"
                    enriched["answer"] = value["summary"]
                    enriched["next_question"] = value["next_question"]
                    for target, source in zip(enriched["evidence"], value["evidence"]):
                        target["summary"], target["title"] = source["summary"], source["title"]
                    enriched["presentation_limitations"] = value["limitations"]
                    enriched["summary_source"] = "model_english_presentation"
                    enriched["presentation_status"] = "success"
                    audit.update(status="success", validated_output=value)
                finally:
                    attempt["finished_at"] = datetime.now(timezone.utc).isoformat()
                    # Preserve the latest response at the old location for readers
                    # of v1 audits; the attempts array retains every prior result.
                    for key in ("http_status", "response", "response_headers", "request_parameters", "error"):
                        audit.pop(key, None)
                        if key in attempt:
                            audit[key] = attempt[key]
                    persist()
                if attempt["status"] == "success" or not attempt["retryable"]:
                    break
        finally:
            if audit["status"] != "success":
                enriched["presentation_status"] = "failed"
                enriched["limitations"] = view["limitations"] + [
                    "The English rewrite was unavailable; the saved research result is shown."
                ]
            audit["finished_at"] = datetime.now(timezone.utc).isoformat()
            persist()
        return enriched


def presentation_attempts(audit):
    """Flatten new retries without double-counting the v1 latest-response mirror."""
    attempts = audit.get("attempts")
    if not isinstance(attempts, list):
        return [audit]
    shared = {key: audit[key] for key in ("stage", "model", "provider_base_url", "temperature", "max_tokens", "request_messages") if key in audit}
    return [{**shared, **attempt} for attempt in attempts]
