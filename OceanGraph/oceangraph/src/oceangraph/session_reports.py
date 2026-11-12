"""English-only Session projections. Canonical research artifacts are read-only."""
from __future__ import annotations

from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

from .conversation import _artifact, _write

VERDICTS = {
    "not_supported_by_current_evidence": "The retrieved evidence does not support this claim.",
    "supported_with_limits": "The retrieved evidence supports this claim within the stated limits.",
    "mixed": "The retrieved evidence is mixed or depends on the conditions.",
    "insufficient": "The retrieved evidence is insufficient for a conclusion.",
    "direct_precedent_found": "A directly related precedent was found.",
    "overlap_risk_found": "Related prior work may overlap with this idea.",
    "no_direct_precedent_found_within_scope": "No direct precedent was found within this search; novelty is not established.",
    "indeterminate": "The available evidence does not establish a conclusion.",
}
STATUSES = {
    "met": "Passed the current delivery checks",
    "needs_more_evidence": "Needs further evidence or assessment",
    "needs_review": "Needs human review",
    "needs_input": "Needs additional input",
    "execution_failed": "Execution failed",
    "not_evaluated": "Not automatically assessed",
}
CHECKS = {
    "requested_document_count": "requested number of papers",
    "scientific_sources": "traceable scientific sources",
    "review_role_coverage": "review evidence coverage",
    "direct_quoted_scientific_evidence": "direct scientific evidence and quotations",
    "semantic_assessment_valid": "valid evidence assessments",
    "method_comparison": "specific method comparisons",
    "manual_acceptance": "human review",
}
REASONS = {
    "unknown_evidence_id": "an unknown evidence identifier",
    "quote_not_exact": "a quotation that did not exactly match its source",
    "duplicate_assessment": "a duplicate assessment",
    "invalid_relation": "an invalid relation label",
    "quote_too_long": "a quotation exceeding the length limit",
}


def english(value, fallback=""):
    """Do not silently present untranslatable text as an English translation."""
    text = str(value or "").strip()
    if re.search(r"[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff]", text):
        return fallback
    return text


def safe_url(value):
    text = str(value or "")
    try:
        parsed = urlsplit(text)
    except ValueError:
        return ""
    return text if parsed.scheme.lower() in {"http", "https"} and parsed.netloc else ""


def display_name(session):
    return english(session.name, "Research session " + session.root.name[:8])


def artifacts(session, payload):
    result = payload.get("result") or {}
    wid = result.get("workspace_id") or session.state["workspace_id"]
    if not wid:
        return []
    root = session.store.workspace_dir(wid)
    paths = []
    for raw in result.get("artifacts", []):
        try:
            path = _artifact(root, raw)
        except (OSError, ValueError, KeyError):
            path = None
        if path and path.suffix == ".json":
            paths.append(path)
    return paths


def _read_artifacts(session, payload):
    found = {}
    for path in artifacts(session, payload):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            found[path.name] = data
    return found


def _question(record, mode):
    original = record["question"]
    if english(original):
        return original, "original"
    if mode == "history":
        if re.search(r"论文|文献", original):
            return "Which papers have we found?", "local_history_label"
        if re.search(r"缺|不足", original):
            return "What evidence is still missing?", "local_history_label"
        return "What is the current conclusion?", "local_history_label"
    return "Question entered in another language; an English translation is not available.", "unavailable"


def _retrieval_snippets(row):
    """Read display excerpts across card versions without treating them as quotes."""
    snippets = row.get("match_snippets") or row.get("snippets") or []
    if isinstance(snippets, str):
        return snippets
    if isinstance(snippets, list):
        return " ".join(item for item in snippets if isinstance(item, str))
    return ""


def _evidence(data):
    rows = []
    if "claim-evidence-matrix.json" in data:
        rows = [row for row in data["claim-evidence-matrix.json"].get("items", [])
                if row.get("assessment_status") == "assessed" and row.get("relation") in {"supports", "contradicts", "qualifies"}]
    elif "prior-art-matrix.json" in data:
        rows = [row for row in data["prior-art-matrix.json"].get("documents", [])
                if row.get("assessment_status") == "assessed"]
    elif "quick-evidence.json" in data:
        rows = data["quick-evidence.json"].get("evidence", [])
    else:
        for name in ("paper-map-1.1.json", "paper-map.json"):
            if name in data:
                rows = data[name].get("documents", data[name].get("papers", []))
                break
    selected, seen = [], set()
    for row in rows:
        identity = str(row.get("document_id") or row.get("evidence_id") or row.get("title"))
        if identity in seen:
            continue
        seen.add(identity)
        quote = row.get("quote") or ""
        if not quote and row.get("evidence_quotes"):
            quote = row["evidence_quotes"][0].get("quote", "")
        snippets = row.get("match_snippets") or []
        if not quote and snippets:
            quote = snippets[0]
        rationale = row.get("rationale") or row.get("match_reason") or quote or _retrieval_snippets(row)
        selected.append({
            "source_id": str(row.get("evidence_id") or row.get("document_id") or identity),
            "title": english(row.get("title"), "Source title unavailable in English"),
            "url": safe_url(row.get("doi_or_url") or row.get("url")),
            "relation": english(row.get("relation") or row.get("overlap_type") or "retrieved", "retrieved"),
            "summary": english(rationale, "An accepted source was recorded; its explanation is not available in English.")[:550],
            "quote": english(quote)[:500],
        })
        if len(selected) == 3:
            break
    return selected


def build_view(session, record, previous=None):
    payload = record.get("payload") or {}
    result = payload.get("result") or {}
    summary = result.get("summary") or {}
    context = summary.get("conversation") or {}
    mode = context.get("mode", "research")
    question, question_source = _question(record, mode)
    data = _read_artifacts(session, payload)
    canonical = data.get("claim-verification.json") or data.get("prior-art-matrix.json") or {}
    acceptance = summary.get("task_acceptance") or {}
    verdict = canonical.get("verdict") or canonical.get("conclusion")
    error = record.get("error") or payload.get("error")
    status = result.get("status") or ("failed" if error else "clarification")
    conclusion = VERDICTS.get(verdict, "")
    if canonical.get("model_used") is False:
        conclusion = "Sources were retrieved, but no model assessment was run."
    evidence = _evidence(data)
    limitations = []
    invalid = (data.get("claim-evidence-matrix.json") or data.get("prior-art-matrix.json") or {}).get("invalid_assessments") or []
    if invalid:
        details = sorted({REASONS.get(row.get("reason"), "an invalid assessment") for row in invalid})
        limitations.append(f"{len(invalid)} assessment(s) were excluded: " + "; ".join(details) + ".")
    unmet = acceptance.get("unmet_checks") or []
    if unmet:
        limitations.append("Outstanding checks: " + ", ".join(CHECKS.get(item, item.replace("_", " ")) for item in unmet) + ".")
    if error:
        conclusion = "This turn did not complete. No new research conclusion was established."
        if "finish_reason=length" in str(error) or "not valid JSON" in str(error):
            limitations = ["The model did not return a complete, valid JSON response. The failed output was not used as evidence."]
        else:
            limitations = [english(error, "The workflow failed; see the saved diagnostic.")[:450]]
        evidence = []
    elif not result:
        conclusion = english(payload.get("clarification_question") or payload.get("clarification"),
                             "Please specify the research topic and the task you want to perform.")
        evidence = []
    elif mode == "history":
        if previous:
            conclusion = previous["conclusion"]
            verdict = previous.get("verdict")
            evidence = previous["evidence"]
            limitations = previous["limitations"][:]
            acceptance = {"status": previous.get("acceptance")}
        else:
            conclusion = english(summary.get("conversation_response", {}).get("answer"),
                                 "No English research summary is available yet.")
        limitations.append("This is a saved result; no new search or scientific assessment was performed.")
    elif not conclusion:
        synthesis = data.get("quick-evidence.json", {}).get("synthesis", {})
        sentences = [english(item) for item in synthesis.get("sentences", [])]
        conclusion = " ".join(item for item in sentences if item)[:700]
        if not conclusion:
            answer = summary.get("conversation_response", {}).get("answer")
            conclusion = english(answer, "The workflow saved its results. The available summary is shown below.")
        if not evidence:
            evidence = _generic_highlights(data)
    if not limitations and verdict:
        limitations = ["The conclusion is limited to the retrieved source passages and the stated research scope."]
    budget = dict(result.get("budget") or {"api_requests_used": 0, "model_calls_used": 0})
    if error and session.state.get("workspace_id"):
        # Only the diagnostic explicitly referenced by this failure is eligible.
        ws = session.store.workspace_dir(session.state["workspace_id"])
        for p in (ws / "model-failures").glob("CF-*.json"):
            if str(p.resolve()) in str(error):
                try:
                    budget = json.loads(p.read_text()).get("budget", budget)
                except (OSError, ValueError):
                    pass
                break
    effective = None
    settings = session.state["settings"]
    skill = result.get("workflow_id")
    if settings["workflow_mode"] != "auto" and skill and skill != "ocean-conversation":
        from .workflow_profiles import resolve_workflow_profile, WorkflowProfileError
        try:
            effective = resolve_workflow_profile(skill, settings["workflow_mode"],
                                                 max_requests=settings["max_requests"])["effective_max_requests"]
        except WorkflowProfileError:
            pass
    view = {
        "schema_version": "1.0", "turn_id": record["turn_id"], "created_at": record["created_at"],
        "question": question, "question_source": question_source, "mode": mode, "workflow": skill or "clarification",
        "status": status, "acceptance": acceptance.get("status", "not_evaluated"), "verdict": verdict,
        "conclusion": english(conclusion, "No English summary is available for this result."),
        "evidence": evidence, "limitations": limitations[:3], "next_question": "",
        "budget": budget, "presentation_model_calls": 0, "reused_documents": context.get("reused_documents", 0),
        "requested_search_ceiling": settings["max_requests"], "effective_search_ceiling": effective,
        "summary_source": "saved_workflow_results", "workspace_id": record.get("workspace_id"),
    }
    if mode == "history" and previous:
        view["answer"] = previous.get("answer", "")
        view["presentation_limitations"] = previous.get("presentation_limitations", [])
        view["summary_source"] = "cached_research_summary"
    return view


def _generic_highlights(data):
    """Other workflows expose bounded English findings without dumping reports."""
    selected = []
    for name, value in data.items():
        if name in {"analysis-result.json", "hypothesis-cards.json", "gap-map.json", "data-validation.json",
                    "trend-analysis.json", "observation-plan.json", "event-timeline.json", "mechanism-evidence.json"}:
            for key in ("findings", "cards", "gaps", "events", "recommendations"):
                for row in (value.get(key) or [])[:3]:
                    if not isinstance(row, dict):
                        row = {"summary": row}
                    text = english(row.get("summary") or row.get("description") or row.get("hypothesis") or row.get("title"))
                    if text:
                        selected.append({"source_id": str(row.get("id") or key), "title": english(row.get("title"), "Recorded finding"),
                                         "url": "", "relation": "recorded", "summary": text[:550], "quote": ""})
            if selected:
                return selected[:3]
    return []


def view_path(session, turn_id):
    return session.root / "views" / (turn_id + ".json")


def journal_views(session):
    views = []
    for turn_id in session.state["turns"]:
        path = view_path(session, turn_id)
        if path.exists():
            view = json.loads(path.read_text(encoding="utf-8"))
        else:
            previous = next((v for v in reversed(views) if v["mode"] != "history"), None)
            view = build_view(session, session.turn(turn_id), previous)
            _write(path, view)
        views.append(view)
    return views


def console_lines(view):
    lines = ["Question: " + view["question"], "Conclusion: " + view["conclusion"]]
    if view.get("answer"):
        lines.append("Summary: " + view["answer"])
    attempts = view.get("presentation_model_calls", 0)
    if attempts > 1:
        lines.append(f"English summary: valid output on attempt {attempts}." if view.get("presentation_status") == "success"
                     else f"English summary: no valid output after {attempts} attempts.")
    if view["evidence"]:
        lines.append("Evidence:")
        for index, item in enumerate(view["evidence"], 1):
            lines.append(f"  {index}. {_excerpt(item['summary'], 230)}")
            lines.append("     Source: " + _excerpt(item["title"], 95) + (" | " + item["url"] if item["url"] else ""))
    limits = list(dict.fromkeys(view["limitations"] + view.get("presentation_limitations", [])))
    lines.extend("Limit: " + item for item in limits[:3])
    if view["next_question"]:
        lines.append("Next question: " + view["next_question"])
    lines.append("Task checks: " + STATUSES.get(view["acceptance"], view["acceptance"].replace("_", " ")))
    budget = view["budget"]
    models = budget.get("model_calls_used", 0) + view.get("presentation_model_calls", 0)
    reused = view["reused_documents"]
    lines.append(f"Requests: {budget.get('api_requests_used', 0)} retrieval; {models} model. Reused sources: {reused}.")
    if view["requested_search_ceiling"] is not None and view["effective_search_ceiling"] is not None and view["requested_search_ceiling"] != view["effective_search_ceiling"]:
        lines.append(f"Effective search ceiling: {view['effective_search_ceiling']} (requested: {view['requested_search_ceiling'] if view['requested_search_ceiling'] is not None else 'workflow default'}).")
    return lines


def _excerpt(text, maximum):
    if len(text) <= maximum:
        return text
    candidate = text[:maximum].rsplit(" ", 1)[0]
    sentence = candidate.rfind(". ")
    return candidate[:sentence + 1] if sentence > maximum // 2 else candidate + "..."


def _atomic_text(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name("." + path.name + "." + uuid4().hex + ".tmp")
    temporary.write_text(value, encoding="utf-8")
    temporary.replace(path)


def write_journal(session):
    views = journal_views(session)
    html = render_html(display_name(session), views)
    path = session.root / "summary.html"
    _atomic_text(path, html)
    snapshot = None
    if views:
        snapshot = session.root / "reports" / (views[-1]["turn_id"] + ".html")
        if not snapshot.exists():
            _atomic_text(snapshot, html)
    return {"html": str(path.resolve()), "snapshot": str(snapshot.resolve()) if snapshot else None,
            "turns": len(views)}


def render_html(name, views):
    e = lambda value: escape(str(value or ""), quote=True)
    cards, nav = [], []
    retrieval = sum(v["budget"].get("api_requests_used", 0) for v in views)
    models = sum(v["budget"].get("model_calls_used", 0) + v.get("presentation_model_calls", 0) for v in views)
    for number, view in enumerate(views, 1):
        kind = "history" if view["mode"] == "history" else "error" if view["status"] == "failed" else "research"
        badge = "Saved result" if kind == "history" else "Failed" if kind == "error" else {"partial": "Partial", "clarification": "Clarification", "blocked": "Blocked", "awaiting_input": "Awaiting input", "awaiting_approval": "Awaiting approval"}.get(view["status"], "Complete")
        nav.append(f'<a href="#turn-{number}"><span>{number:02d}</span>{e(view["question"][:85])}</a>')
        evidence = []
        for item in view["evidence"]:
            title = f'<a href="{e(safe_url(item["url"]))}" target="_blank" rel="noopener noreferrer">{e(item["title"])}</a>' if safe_url(item["url"]) else e(item["title"])
            quote = f'<details><summary>Source excerpt</summary><blockquote>{e(item["quote"])}</blockquote></details>' if item["quote"] else ""
            evidence.append(f'<li><p>{e(item["summary"])}</p><div class="source">{title}</div>{quote}</li>')
        all_limits = list(dict.fromkeys(view["limitations"] + view.get("presentation_limitations", [])))
        limits = "".join(f"<li>{e(text)}</li>" for text in all_limits)
        answer = view.get("answer") or view["conclusion"]
        next_q = f'<div class="next"><strong>Next question</strong><p>{e(view["next_question"])}</p></div>' if view["next_question"] else ""
        pipeline = ("Question", "Saved research", "Current conclusion") if kind == "history" else ("Question", "Research workflow", "Stopped") if kind == "error" else ("Question", "Clarification") if view["status"] == "clarification" else ("Question", "Research workflow", "Evidence review", "Result")
        if view.get("presentation_status") == "success" and kind == "research" and view["status"] != "clarification":
            pipeline = ("Question", "Research workflow", "Evidence review", "English summary", "Result")
        flow = '<span class="arrow" aria-hidden="true">&rarr;</span>'.join(f"<span>{step}</span>" for step in pipeline)
        costs = view["budget"]
        attempts = view.get("presentation_model_calls", 0)
        retry_note = f'<span>English summary: {attempts} attempts</span>' if attempts > 1 else ""
        canonical = f'<p class="canonical-conclusion"><strong>Recorded conclusion:</strong> {e(view["conclusion"])}</p>' if view.get("answer") else ""
        cards.append(f'''<article id="turn-{number}" data-kind="{kind}" aria-label="Turn {number}">
<section class="message message-user" aria-label="Your question">
<div class="message-heading user-heading"><span class="role-label">You</span><span class="turn-number">TURN {number:02d}</span></div>
<div class="question-bubble"><h2>{e(view["question"])}</h2></div>
</section>
<section class="message message-assistant" aria-label="OceanGraph answer">
<span class="assistant-avatar" aria-hidden="true">OG</span>
<div class="answer-body"><div class="message-heading"><span class="role-label">OceanGraph</span><span class="badge {kind}">{badge}</span></div>
<div class="agent-summary"><p>{e(answer)}</p></div>
{('<h3>Evidence highlights</h3><ol class="evidence">' + ''.join(evidence) + '</ol>') if evidence else ''}
{('<div class="limits"><strong>Limits and outstanding checks</strong><ul>' + limits + '</ul></div>') if limits else ''}
{next_q}<details class="workflow-details"><summary>Conclusion and workflow details</summary>{canonical}<div class="flow" aria-label="Workflow">{flow}</div><p>{e(STATUSES.get(view["acceptance"], "Not automatically assessed"))}</p><time>{e(view["created_at"])}</time></details>
<footer>{retry_note}<span>{costs.get("api_requests_used",0)} retrieval &middot; {costs.get("model_calls_used",0)+view.get("presentation_model_calls",0)} model &middot; {view["reused_documents"]} reused sources</span></footer></div>
</section></article>''')
    empty = '<div class="empty"><h2>Your research starts here</h2><p>Ask a question in the Session. Its answer and evidence will appear here.</p></div>'
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>OceanGraph Research Chat</title><style>
:root{{--ink:#202827;--muted:#68716f;--line:#e6eae8;--accent:#17685c;--sidebar:#f7f9f8;--bubble:#f0f2f1}}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}body{{margin:0;background:white;color:var(--ink);font:15px/1.65 system-ui,-apple-system,"Segoe UI",sans-serif}}a{{color:var(--accent);text-underline-offset:3px}}button,a,summary{{-webkit-tap-highlight-color:transparent}}:focus-visible{{outline:2px solid var(--accent);outline-offset:4px}}
header{{max-width:1220px;margin:auto;padding:26px 30px 22px;border-bottom:1px solid var(--line)}}.eyebrow{{font-size:10px;letter-spacing:.13em;font-weight:700;color:var(--muted)}}h1{{font-size:23px;line-height:1.35;font-weight:600;margin:7px 0}}header p{{font-size:13px;color:var(--muted);margin:5px 0;overflow-wrap:anywhere}}.stats{{display:flex;gap:24px;margin-top:16px;flex-wrap:wrap;align-items:center}}.stats>div{{display:flex;gap:7px;align-items:baseline}}.stats strong{{font-size:14px;font-weight:650}}.stats span{{font-size:9px;letter-spacing:.06em;color:var(--muted)}}
.layout{{display:grid;grid-template-columns:220px minmax(0,850px);gap:44px;max-width:1220px;margin:24px auto;padding:0 30px 40px}}aside{{position:sticky;top:22px;align-self:start;background:var(--sidebar);border:1px solid var(--line);border-radius:14px;padding:18px 16px}}nav{{margin-top:8px}}nav a{{display:flex;gap:9px;text-decoration:none;font-size:12px;padding:12px 0;border-bottom:1px solid var(--line);color:var(--ink);overflow-wrap:anywhere}}nav a:hover{{color:var(--accent)}}nav span{{color:var(--muted);font-size:10px;padding-top:2px;flex-shrink:0}}.tools{{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:28px}}button{{font:inherit;font-size:12px;background:white;border:1px solid var(--line);border-radius:20px;padding:6px 12px;color:var(--muted);cursor:pointer}}button:hover{{background:var(--bubble)}}button[aria-pressed="true"]{{background:var(--ink);border-color:var(--ink);color:white}}main{{min-width:0}}
article{{margin:0 0 38px;scroll-margin-top:22px}}.message{{min-width:0}}.message-user{{display:flex;flex-direction:column;align-items:flex-end;margin:0 0 26px;padding-left:18%}}.message-heading{{display:flex;align-items:center;gap:10px;min-height:28px;flex-wrap:wrap}}.role-label{{font-size:13px;font-weight:650}}.user-heading{{justify-content:flex-end;padding-right:14px;margin-bottom:6px}}.turn-number{{font-size:10px;color:var(--muted);letter-spacing:.07em}}.question-bubble{{max-width:100%;background:var(--bubble);border-radius:20px 20px 5px 20px;padding:13px 18px}}h2{{font-size:15px;line-height:1.65;font-weight:400;margin:0;white-space:pre-wrap;overflow-wrap:anywhere}}
.message-assistant{{display:grid;grid-template-columns:30px minmax(0,1fr);gap:12px;align-items:start}}.assistant-avatar{{display:flex;align-items:center;justify-content:center;width:30px;height:30px;background:var(--accent);color:white;border-radius:50%;font-size:10px;font-weight:750;margin-top:1px}}.answer-body{{min-width:0}}.agent-summary p{{font-size:16px;line-height:1.8;margin:12px 0 20px;white-space:pre-wrap;overflow-wrap:anywhere}}h3{{font-size:12px;letter-spacing:.02em;font-weight:650;margin:22px 0 10px}}.badge{{background:#e9f4ef;color:#27634e;border-radius:12px;padding:2px 8px;font-size:10px;font-weight:500}}.badge.error{{background:#fce8df;color:#a23b22}}article[data-kind="research"] .badge{{background:#edf2ef}}.badge.history{{background:#edf0f7;color:#4c5c7b}}
.evidence{{padding-left:19px;margin:0}}.evidence li{{padding:0 0 14px 5px;font-size:14px}}.evidence li::marker{{color:var(--muted);font-size:12px}}.evidence p{{margin:0 0 5px;overflow-wrap:anywhere}}.source{{font-size:12px;color:var(--muted);overflow-wrap:anywhere}}details{{font-size:12px;margin-top:8px}}summary{{cursor:pointer;color:var(--muted)}}summary:hover{{color:var(--accent)}}blockquote{{margin:10px 0;padding-left:13px;border-left:2px solid var(--line);color:var(--muted);overflow-wrap:anywhere}}.limits{{background:#fbf8ef;border-left:2px solid #d9bd74;border-radius:0 7px 7px 0;padding:10px 13px;font-size:12px;margin-top:10px;color:#665c40}}.limits strong{{font-weight:600}}.limits ul{{margin:4px 0;padding-left:17px}}.next{{margin-top:16px;font-size:13px}}.next p{{margin:4px 0}}.workflow-details{{margin-top:18px;color:var(--muted)}}.canonical-conclusion{{margin-bottom:8px}}.flow{{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:10px;margin:10px 0}}.flow span:not(.arrow){{border:1px solid var(--line);border-radius:5px;padding:3px 6px}}time{{font-size:10px;color:var(--muted)}}footer{{display:flex;gap:12px;flex-wrap:wrap;margin-top:12px;font-size:10px;color:var(--muted)}}.note{{font-size:11px;line-height:1.7;color:var(--muted);margin:20px 0 14px}}.empty{{padding:55px 20px;text-align:center;color:var(--muted)}}.empty h2{{font-size:23px;font-weight:550;color:var(--ink)}}[hidden]{{display:none!important}}
@media(max-width:800px){{header{{padding:20px}}.layout{{grid-template-columns:minmax(0,1fr);padding:0 20px 30px;gap:20px;margin-top:18px}}aside{{position:static;padding:12px 16px}}aside nav,aside .note{{display:none}}aside{{display:flex;align-items:center;justify-content:space-between;gap:10px}}.tools{{margin-bottom:24px}}.message-user{{padding-left:10%}}.message-assistant{{grid-template-columns:26px minmax(0,1fr);gap:9px}}.assistant-avatar{{width:26px;height:26px;font-size:9px}}.question-bubble{{padding:12px 15px}}.agent-summary p{{font-size:15px}}}}
@media(prefers-reduced-motion:reduce){{html{{scroll-behavior:auto}}}}@media print{{aside,.tools,button{{display:none}}.layout{{display:block;padding:0}}article{{break-inside:avoid}}header{{padding:15px}}.message-user{{padding-left:20%}}.question-bubble{{border:1px solid var(--line)}}.assistant-avatar{{color:var(--accent);background:white;border:1px solid var(--accent)}}}}
</style></head><body>
<header><div class="eyebrow">OCEANGRAPH / RESEARCH CHAT</div><h1>{e(english(name, "Research session"))}</h1>
<p>Your questions on the right. OceanGraph answers on the left.</p>
<div class="stats"><div><strong>{len(views)}</strong><span>CONVERSATION TURNS</span></div><div><strong>{retrieval}</strong><span>RETRIEVAL REQUESTS</span></div><div><strong>{models}</strong><span>MODEL REQUESTS</span></div></div></header>
<div class="layout"><aside><div class="eyebrow">CONVERSATION</div><nav>{''.join(nav)}</nav><p class="note">Refresh this file after asking another question. Each turn also has a saved HTML snapshot.</p><button onclick="window.print()">Print / Save as PDF</button></aside>
<main><div class="tools" aria-label="Filter turns"><button data-filter="all" aria-pressed="true">All turns</button><button data-filter="research" aria-pressed="false">Research</button><button data-filter="history" aria-pressed="false">Saved results</button><button data-filter="error" aria-pressed="false">Errors</button></div>
{''.join(cards) or empty}<p class="note">Delivery checks do not independently verify scientific truth. Conclusions are limited to the available source passages. Original research records are preserved separately.</p></main></div>
<script>document.querySelectorAll('[data-filter]').forEach(function(button){{button.addEventListener('click',function(){{var key=button.dataset.filter;document.querySelectorAll('article[data-kind]').forEach(function(card){{card.hidden=key!=='all'&&card.dataset.kind!==key;}});document.querySelectorAll('[data-filter]').forEach(function(item){{item.setAttribute('aria-pressed',String(item===button));}});}});}});</script></body></html>'''
