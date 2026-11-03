/* Live input for the same persistent Session engine used by the CLI. */
"use strict";
const $ = (id) => document.getElementById(id);
const state = {sessions: [], current: null, busy: false, polling: false};
const key = "oceangraphChatSession";
const savedName = () => { try { return localStorage.getItem(key); } catch { return null; } };
const remember = (name) => { try { localStorage.setItem(key, name); } catch { /* Storage is optional. */ } };
const node = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; };
function notice(message) { $("notice").textContent = message || ""; $("notice").hidden = !message; }
function errorText(error) {
  const message = String(error.message || error);
  return /[\u2e80-\u9fff]/.test(message) ? "The request could not be completed. Check the server and your configuration before retrying." : message;
}
async function api(path, payload) {
  const options = payload === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)};
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
  return data;
}
function busy(value) {
  state.busy = value;
  $("question").disabled = value || !state.current;
  $("send").disabled = value || !state.current;
  $("send").textContent = value ? "Working…" : "Send ↑";
  for (const id of ["new-session", "delete-session", "save-settings", "mode", "budget"]) $(id).disabled = value || (id !== "new-session" && !state.current);
  document.querySelectorAll("#sessions button").forEach(b => { b.disabled = value; });
}
function safeLink(url, text) {
  try { const u = new URL(url); if (!["http:", "https:"].includes(u.protocol)) return node("span", text); }
  catch { return node("span", text); }
  const a = node("a", text); a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer"; return a;
}
function questionBubble(question) {
  const section = node("div", null, "user"); section.append(node("div", "You", "role"), node("div", question, "bubble")); return section;
}
function assistantShell() {
  const row = node("div", null, "assistant"), body = node("div", null, "answer");
  row.append(node("div", "OG", "avatar"), body); body.append(node("div", "OceanGraph", "role")); return {row, body};
}
const checks = {met: "Passed current delivery checks", needs_more_evidence: "Needs more evidence", needs_review: "Needs human review", needs_input: "Needs additional input", execution_failed: "Execution failed", not_evaluated: "Not automatically assessed"};
function renderTurn(turn) {
  const article = node("article", null, "turn"); article.dataset.turnId = turn.turn_id;
  article.append(questionBubble(turn.question));
  const {row, body} = assistantShell();
  const statusLabels = {partial: "Partial", failed: "Failed", clarification: "Clarification", awaiting_input: "Needs input", awaiting_approval: "Needs approval", blocked: "Blocked"};
  const status = turn.mode === "history" ? "Saved result" : statusLabels[turn.status] || "Complete";
  body.querySelector(".role").append(node("span", status, "badge"));
  body.append(node("p", turn.answer || turn.conclusion || "No conclusion was returned."));
  if (turn.evidence?.length) {
    body.append(node("h3", "Evidence")); const list = node("ol", null, "evidence");
    for (const item of turn.evidence) {
      const li = node("li"); li.append(node("p", item.summary || item.relation || "Recorded evidence."));
      const title = item.title || "Recorded source";
      li.append(item.url ? safeLink(item.url, title) : node("span", title, "source"));
      if (item.quote) { const d = node("details"); d.append(node("summary", "Source passage"), node("blockquote", item.quote)); li.append(d); }
      list.append(li);
    }
    body.append(list);
  }
  const allLimits = [...new Set([...(turn.limitations || []), ...(turn.presentation_limitations || [])])];
  if (allLimits.length) {
    const limits = node("div", null, "limits"), ul = node("ul"); limits.append(node("strong", "Limits"));
    for (const text of allLimits) ul.append(node("li", text)); limits.append(ul); body.append(limits);
  }
  if (turn.next_question) body.append(node("p", "Explore next: " + turn.next_question, "next"));
  const details = node("details"); details.append(node("summary", "Conclusion & workflow"));
  details.append(node("p", turn.conclusion || "No conclusion returned."));
  details.append(node("div", `Workflow: ${turn.workflow || "local history"} · Status: ${turn.status || "unknown"}`));
  details.append(node("div", checks[turn.acceptance] || "Not automatically assessed")); body.append(details);
  const budget = turn.budget || {}, models = (budget.model_calls_used || 0) + (turn.presentation_model_calls || 0);
  body.append(node("div", `${budget.api_requests_used || 0} retrieval requests · ${models} model calls · ${turn.reused_documents || 0} reused sources`, "counts"));
  article.append(row); return article;
}
function renderSession(detail) {
  state.current = detail; remember(detail.name); $("title").textContent = detail.display_name;
  $("subtitle").textContent = `${detail.turns.length} turns · Saved automatically · Shared with terminal Sessions`;
  $("journal").href = detail.journal_url; $("journal").hidden = false;
  $("delete-session").hidden = false;
  $("mode").value = detail.settings.workflow_mode;
  $("budget").value = detail.settings.max_requests ?? "";
  $("settings-summary").textContent = `${detail.settings.workflow_mode} · Retrieval ceiling: ${detail.settings.max_requests ?? "workflow default"} / turn`;
  $("messages").replaceChildren(...detail.turns.map(renderTurn));
  if (!detail.turns.length) {
    const welcome = node("div", null, "welcome"); welcome.append(node("h2", "Where would you like to begin?"), node("p", "Ask a question below. Follow-up questions will reuse this session’s research context."));
    const example = node("button", "Try a coral survival claim");
    example.addEventListener("click", () => { $("question").value = "Claim: Marine heatwaves will cause all corals to die."; $("question").focus(); }); welcome.append(example); $("messages").append(welcome);
  }
  renderList(); busy(state.busy);
  $("messages").scrollTop = $("messages").scrollHeight;
}
function renderList() {
  $("sessions").replaceChildren(...state.sessions.map(s => {
    const b = node("button", null, s.name === state.current?.name ? "active" : "");
    b.append(node("span", s.display_name), node("small", `${s.turn_count} turns${s.active_job_id ? " · Working…" : ""}`));
    b.disabled = state.busy; b.addEventListener("click", () => openSession(s.name).catch(e => notice(errorText(e)))); return b;
  }));
}
async function refreshList() {
  const data = await api("/api/sessions"); state.sessions = data.sessions; renderList();
  $("connection").textContent = data.offline ? "Offline configuration · Saved sessions available" : data.api_configured && data.model_configured ? "Retrieval API + research model configured" : "Configuration incomplete · Check server environment";
}
async function openSession(name) {
  if (state.busy) return;
  busy(true); notice("");
  try {
    const detail = await api("/api/session?name=" + encodeURIComponent(name)); renderSession(detail);
    if (detail.active_job_id) { await poll(detail.active_job_id); return; }
  } finally { busy(false); }
  $("question").focus();
}
function pending(question) {
  if ($("pending")) return; // Polling must not repeatedly steal the reader's scroll position.
  const article = node("article", null, "turn"); article.id = "pending";
  const last = state.current.turns.at(-1);
  if (question && question !== last?.question) article.append(questionBubble(question));
  const {row, body} = assistantShell(); body.append(node("p", "Researching your question. You can safely refresh this page; the task continues on the server.", "pending")); article.append(row); $("messages").append(article); article.scrollIntoView({block: "end"});
}
async function poll(jobId) {
  state.polling = true; busy(true);
  try {
    let failures = 0;
    while (true) {
      let job;
      try { job = await api("/api/jobs/" + encodeURIComponent(jobId)); failures = 0; }
      catch (e) {
        if (++failures >= 3) throw new Error("Task status is unavailable. The server may have restarted. Reopen the session to inspect saved results; your message was not automatically resent.");
        await new Promise(resolve => setTimeout(resolve, 1500)); continue;
      }
      if (["completed", "failed"].includes(job.status)) {
        const detail = await api("/api/session?name=" + encodeURIComponent(state.current.name)); renderSession(detail); await refreshList();
        if (job.status === "failed") notice(errorText(new Error(job.error || "The task failed. Review the saved conversation before retrying.")));
        else if (job.result?.error) notice(errorText(new Error(job.result.error)));
        break;
      }
      pending(job.request);
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
  } finally { state.polling = false; busy(false); $("pending")?.remove(); }
}
$("composer").addEventListener("submit", async (event) => {
  event.preventDefault(); const question = $("question").value.trim(); if (!question || state.busy || !state.current) return;
  busy(true); notice("");
  try {
    const job = await api("/api/session-jobs", {name: state.current.name, request: question, confirmed: true});
    $("question").value = ""; pending(question); await poll(job.job_id);
  } catch (e) {
    // A lost POST response is ambiguous: never resend automatically or claim it was rejected.
    notice(errorText(e) + " Reopen this session to check its task status before sending again.");
  } finally { busy(false); $("question").focus(); }
});
$("question").addEventListener("keydown", event => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); $("composer").requestSubmit(); } });
function showCreate() { if (state.busy) return; $("create-error").textContent = ""; $("session-dialog").showModal(); $("session-name").focus(); }
$("new-session").addEventListener("click", showCreate); $("welcome-create").addEventListener("click", showCreate);
$("cancel-create").addEventListener("click", () => $("session-dialog").close());
$("delete-session").addEventListener("click", () => {
  if (state.busy || !state.current) return;
  $("delete-name").textContent = state.current.display_name;
  $("delete-error").textContent = "";
  $("delete-dialog").showModal();
  $("cancel-delete").focus();
});
$("cancel-delete").addEventListener("click", () => $("delete-dialog").close());
$("delete-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (state.busy || !state.current) return;
  const name = state.current.name;
  busy(true); event.submitter.disabled = true;
  try {
    await api("/api/session-delete", {name, confirmed: true});
    $("delete-dialog").close(); state.current = null;
    try { localStorage.removeItem(key); } catch { /* Storage is optional. */ }
    $("title").textContent = "OceanGraph";
    $("subtitle").textContent = "One conversation. A growing body of evidence.";
    $("journal").hidden = true; $("delete-session").hidden = true;
    $("question").value = "";
    $("settings-summary").textContent = "Create or reopen a session to begin.";
    $("settings").open = false;
    const empty = node("div", null, "welcome");
    empty.append(node("h2", "Session deleted. Research files kept."), node("p", "Choose a saved session or start a new conversation."));
    const start = node("button", "Start a conversation"); start.addEventListener("click", showCreate); empty.append(start);
    $("messages").replaceChildren(empty);
    notice("Conversation history moved to local trash. Research files are still available in the workbench.");
    await refreshList();
  } catch (e) { $("delete-error").textContent = errorText(e); }
  finally { busy(false); event.submitter.disabled = false; }
});
$("create-form").addEventListener("submit", async event => {
  event.preventDefault(); const button = event.submitter; if (button.disabled) return; button.disabled = true;
  try {
    // The server applies defaults only to newly named Sessions, even if this list is stale.
    const name = $("session-name").value.trim();
    await api("/api/sessions", {name}); $("session-dialog").close(); await refreshList(); await openSession(name);
  } catch (e) { $("create-error").textContent = errorText(e); } finally { button.disabled = false; }
});
$("save-settings").addEventListener("click", async () => {
  if (!state.current || state.busy) return;
  const raw = $("budget").value;
  if (raw === "" || !Number.isInteger(Number(raw)) || Number(raw) < 0 || Number(raw) > 20) { notice("Enter a retrieval ceiling between 0 and 20."); return; }
  busy(true);
  try { const detail = await api("/api/sessions", {name: state.current.name, workflow_mode: $("mode").value, max_requests: Number(raw)}); renderSession(detail); notice("Session settings saved for future turns."); }
  catch (e) { notice(errorText(e)); } finally { busy(false); }
});
(async () => { try { await refreshList(); const name = savedName(); if (name && state.sessions.some(s => s.name === name)) await openSession(name); else busy(false); } catch (e) { notice(errorText(e)); $("connection").textContent = "Local server unavailable"; } })();
