const state = { bootstrap: null, workspaceId: null, workspace: null, pending: null, viewKind: null, viewRequest: 0, attachedUploads: [], activeJob: null, lastJobPayload: null };
const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`);
  return body;
}

function toast(message, error = false) {
  const node = $("toast");
  node.textContent = message;
  node.className = `toast show${error ? " error" : ""}`;
  window.setTimeout(() => node.className = "toast", 2800);
}

function setBusy(button, busy, label) {
  button.disabled = busy;
  button.setAttribute("aria-busy", String(busy));
  if (!button.dataset.label) button.dataset.label = button.textContent;
  button.textContent = busy ? label : button.dataset.label;
}

async function initialize() {
  try {
    state.bootstrap = await api("/api/bootstrap");
    renderConnection();
    renderExamples();
    renderWorkspaces();
    if (state.bootstrap.workspaces.length) await selectWorkspace(state.bootstrap.workspaces[0].workspace_id);
    await restoreActiveJob();
  } catch (error) { toast(error.message, true); }
}

function renderConnection() {
  const online = state.bootstrap.network_policy === "online";
  $("connection-dot").classList.toggle("online", online);
  $("connection-label").textContent = online ? "托管检索已启用" : "离线研究模式";
  $("connection-detail").textContent = `${state.bootstrap.evidence_source} · API ${state.bootstrap.api_configured ? "已配置" : "未配置"} · 模型 ${state.bootstrap.model_configured ? "已配置" : "未配置"}`;
  $("mode-pill").textContent = online ? "ONLINE" : "OFFLINE";
}

function renderExamples() {
  $("example-list").replaceChildren(...state.bootstrap.examples.map(text => {
    const button = document.createElement("button");
    button.className = "example";
    button.textContent = text;
    button.addEventListener("click", () => { $("question").value = text; $("question").focus(); });
    return button;
  }));
}

function renderWorkspaces() {
  const nodes = state.bootstrap.workspaces.map(item => {
    const button = document.createElement("button");
    button.className = `workspace-item${item.workspace_id === state.workspaceId ? " active" : ""}`;
    const content = document.createElement("span");
    content.textContent = item.goal;
    const small = document.createElement("small");
    small.textContent = `${item.evidence_count} evidence · ${item.run_count} runs`;
    content.appendChild(small);
    button.appendChild(content);
    button.addEventListener("click", () => selectWorkspace(item.workspace_id));
    return button;
  });
  if (!nodes.length) {
    const empty = document.createElement("p"); empty.className = "muted"; empty.textContent = "还没有 Workspace"; nodes.push(empty);
  }
  $("workspace-list").replaceChildren(...nodes);
}

async function refreshBootstrap() {
  state.bootstrap = await api("/api/bootstrap");
  renderConnection(); renderWorkspaces();
}

async function selectWorkspace(workspaceId) {
  if (state.workspaceId !== workspaceId) state.attachedUploads = [];
  state.workspaceId = workspaceId;
  state.viewKind = null;
  state.viewRequest += 1;
  state.workspace = await api(`/api/workspaces/${encodeURIComponent(workspaceId)}`);
  renderWorkspaces(); renderWorkspace();
}

function renderWorkspace() {
  const info = state.workspace;
  $("workspace-title").textContent = info.workspace.goal;
  $("metric-evidence").textContent = info.evidence_counts.total;
  $("metric-runs").textContent = info.workspace.run_count;
  $("metric-artifacts").textContent = info.workspace.artifacts_count;
  $("metric-branches").textContent = info.branches.length;
  $("artifact-count").textContent = info.artifacts.length;
  const artifacts = info.artifacts.filter(item => item.exists).slice().reverse().slice(0, 12).map(item => {
    const button = document.createElement("button");
    button.className = "artifact";
    button.disabled = !item.previewable;
    const strong = document.createElement("strong"); strong.textContent = item.name;
    const small = document.createElement("small"); small.textContent = item.path;
    button.append(strong, small);
    if (item.previewable) button.addEventListener("click", () => previewArtifact(item.name));
    return button;
  });
  if (!artifacts.length) { const p = document.createElement("p"); p.className = "muted"; p.textContent = "尚无可预览产物。"; artifacts.push(p); }
  $("artifact-list").replaceChildren(...artifacts);
  const timeline = info.events.slice().reverse().slice(0, 10).map(event => {
    const row = document.createElement("div"); row.className = "timeline-item";
    const title = document.createElement("strong"); title.textContent = String(event.type || event.event_type || "event").replaceAll("_", " ");
    const time = document.createElement("span"); time.textContent = event.created_at || event.timestamp || "";
    row.append(document.createElement("span"), title, time);
    return row;
  });
  if (!timeline.length) { const p = document.createElement("p"); p.className = "muted"; p.textContent = "Workspace 已建立，等待第一个任务。"; timeline.push(p); }
  $("timeline").replaceChildren(...timeline);
  renderUploads();
  renderCheckpoint();
  renderResearchTabs();
}

function renderUploads() {
  const values = state.workspace?.uploads || [];
  const valid = new Set(values.map(item => item.upload_id));
  state.attachedUploads = state.attachedUploads.filter(id => valid.has(id));
  const nodes = values.slice(0, 16).map(item => {
    const label = document.createElement("label");
    label.className = "upload-item";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = state.attachedUploads.includes(item.upload_id);
    checkbox.setAttribute("aria-label", `绑定 ${item.original_name}`);
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) state.attachedUploads = [...new Set([...state.attachedUploads, item.upload_id])];
      else state.attachedUploads = state.attachedUploads.filter(id => id !== item.upload_id);
      renderCheckpoint();
    });
    const name = document.createElement("span"); name.textContent = item.original_name;
    const kind = document.createElement("small"); kind.textContent = item.kind;
    label.append(checkbox, name, kind);
    return label;
  });
  $("upload-list").replaceChildren(...nodes);
}

async function uploadFiles(event) {
  const files = [...event.target.files];
  event.target.value = "";
  if (!files.length) return;
  if (!state.workspaceId) return toast("请先创建或选择 Workspace", true);
  if (files.length > 8) return toast("一次最多添加 8 个文件", true);
  const askCard = document.querySelector(".ask-card");
  askCard.setAttribute("aria-busy", "true");
  const added = [];
  try {
    for (const file of files) {
      const response = await fetch(`/api/uploads?workspace_id=${encodeURIComponent(state.workspaceId)}&filename=${encodeURIComponent(file.name)}`, {
        method: "POST",
        headers: { "Content-Type": file.type || "application/octet-stream" },
        body: file,
      });
      const value = await response.json();
      if (!response.ok) throw new Error(value.error || `HTTP ${response.status}`);
      added.push(value.upload_id);
    }
    state.attachedUploads = [...new Set([...state.attachedUploads, ...added])];
    state.workspace = await api(`/api/workspaces/${encodeURIComponent(state.workspaceId)}`);
    renderWorkspace();
    toast(`已添加 ${added.length} 个研究文件`);
  } catch (error) {
    toast(error.message, true);
  } finally {
    askCard.setAttribute("aria-busy", "false");
  }
}

function renderCheckpoint() {
  const panel = $("checkpoint-panel");
  const checkpoint = state.workspace?.task_checkpoint;
  if (!checkpoint) { panel.classList.add("hidden"); return; }
  panel.classList.remove("hidden");
  const labels = { awaiting_input: "任务正在等待文件", awaiting_approval: "任务正在等待批准", partial: "任务可以继续", failed: "任务执行失败", running: "发现未完成任务" };
  $("checkpoint-title").textContent = labels[checkpoint.status] || "任务等待继续";
  $("checkpoint-detail").textContent = `${checkpoint.workflow_id} · ${checkpoint.request}`;
  $("checkpoint-requirements").replaceChildren(...(checkpoint.pending_requirements || []).map(item => {
    const node = document.createElement("span"); node.textContent = item.message || item.role; return node;
  }));
  const button = $("checkpoint-button");
  if (checkpoint.action === "approve") {
    button.textContent = `我已审阅，批准 ${checkpoint.checkpoint_id}`;
    button.disabled = !checkpoint.checkpoint_id;
  } else if (checkpoint.action === "provide_input") {
    button.textContent = "用已选文件继续";
    button.disabled = state.attachedUploads.length === 0;
  } else {
    button.textContent = "恢复未完成任务";
    button.disabled = false;
  }
}

async function continueCheckpoint() {
  const checkpoint = state.workspace?.task_checkpoint;
  if (!checkpoint) return;
  if (checkpoint.action === "provide_input" && !state.attachedUploads.length) return toast("请先添加并选中所需文件", true);
  const payload = {
    request: checkpoint.request,
    workspace_id: state.workspaceId,
    workflow_mode: "auto",
    max_requests: null,
    action: "execute",
    confirmed: true,
    uploads: checkpoint.action === "provide_input" ? [...state.attachedUploads] : [],
    approve: checkpoint.action === "approve" ? checkpoint.checkpoint_id : null,
    resume: checkpoint.action === "resume",
  };
  await startJob(payload);
}

function renderResearchTabs() {
  const labels = { evidence: "证据与主张", graph: "研究图", gaps: "空白地图", hypotheses: "假设卡", observations: "观测计划" };
  const availability = state.workspace.research_views || {};
  const kinds = Object.keys(labels);
  const nodes = kinds.map(kind => {
    const button = document.createElement("button");
    button.className = `research-tab${state.viewKind === kind ? " active" : ""}`;
    button.id = `research-tab-${kind}`;
    button.setAttribute("role", "tab");
    button.setAttribute("aria-controls", "research-view");
    button.setAttribute("aria-selected", String(state.viewKind === kind));
    button.textContent = labels[kind];
    button.disabled = !availability[kind];
    button.addEventListener("click", () => loadResearchView(kind));
    return button;
  });
  $("research-tabs").replaceChildren(...nodes);
  const first = kinds.find(kind => availability[kind]);
  if (!first) {
    state.viewKind = null;
    $("research-view").className = "research-view empty-state";
    $("research-view").innerHTML = `<div class="empty-icon">⌬</div><strong>尚无科研视图</strong><p>执行检索、Claim、Gap Map、假设或观测计划后，这里会自动出现对应视图。</p>`;
    return;
  }
  if (!state.viewKind || !availability[state.viewKind]) loadResearchView(first);
}

async function loadResearchView(kind) {
  if (!state.workspaceId) return;
  const workspaceId = state.workspaceId;
  const requestId = ++state.viewRequest;
  state.viewKind = kind;
  [...$("research-tabs").children].forEach((button, index) => {
    const active = ["evidence", "graph", "gaps", "hypotheses", "observations"][index] === kind;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", String(active));
  });
  $("research-view").setAttribute("aria-labelledby", `research-tab-${kind}`);
  $("research-view").className = "research-view empty-state";
  $("research-view").innerHTML = `<div class="empty-icon">◌</div><strong>正在生成视图…</strong>`;
  try {
    const view = await api(`/api/views/${kind}?workspace_id=${encodeURIComponent(workspaceId)}`);
    if (requestId !== state.viewRequest || workspaceId !== state.workspaceId) return;
    renderResearchView(view);
  } catch (error) {
    if (requestId !== state.viewRequest || workspaceId !== state.workspaceId) return;
    $("research-view").innerHTML = `<div class="empty-icon">!</div><strong>视图加载失败</strong><p>${escapeHtml(error.message)}</p>`;
  }
}

function renderResearchView(view) {
  const renderers = { evidence: renderEvidenceView, graph: renderGraphView, gaps: renderGapView, hypotheses: renderHypothesisView, observations: renderObservationView };
  const root = $("research-view");
  root.className = "research-view";
  if (view.status === "empty") {
    root.className = "research-view empty-state";
    root.innerHTML = `<div class="empty-icon">⌬</div><strong>${escapeHtml(view.title)}</strong><p>${escapeHtml(view.limitations?.[0] || "暂无数据")}</p>`;
    return;
  }
  root.innerHTML = viewHeader(view) + `<div id="science-view-body"></div>` + provenance(view.provenance) + limitations(view.limitations);
  renderers[view.kind](view, $("science-view-body"));
}

function viewHeader(view) {
  const stats = Object.entries(view.summary || {}).filter(([, value]) => ["string", "number"].includes(typeof value)).slice(0, 5);
  return `<div class="view-topline"><div><h2>${escapeHtml(view.title)}</h2><p>保留 provenance、未知状态和适用边界</p></div><div class="view-stats">${stats.map(([key, value]) => `<div class="view-stat"><small>${escapeHtml(key.replaceAll("_", " "))}</small><strong>${escapeHtml(value)}</strong></div>`).join("")}</div></div>`;
}

function limitations(items = []) {
  if (!items.length) return "";
  return `<div class="limitations"><strong>解释边界</strong><br>${items.map(item => `• ${escapeHtml(item)}`).join("<br>")}</div>`;
}

function provenance(value = {}) {
  if (!Object.keys(value).length) return "";
  return `<details class="provenance"><summary>查看 provenance</summary><pre>${escapeHtml(JSON.stringify(value, null, 2))}</pre></details>`;
}

function renderEvidenceView(view, root) {
  const evidence = view.data.evidence || [];
  const claims = view.data.claims || [];
  const links = view.data.links || [];
  root.innerHTML = `<div class="view-columns"><section class="view-column"><h3>Evidence · ${evidence.length}</h3><div class="view-list">${evidence.map(item => `<div class="view-row"><strong>${escapeHtml(item.title)}</strong><p>${escapeHtml(item.evidence_id)} · ${escapeHtml(item.source)} · seen ${item.occurrence_count}</p><div class="chips"><span class="chip ${item.state === "pinned" ? "aqua" : item.state === "rejected" ? "danger" : ""}">${escapeHtml(item.state)}</span><span class="chip">${escapeHtml(item.provider)}</span></div></div>`).join("") || `<div class="view-row"><p>暂无 Evidence</p></div>`}</div></section><section class="view-column"><h3>Claims · ${claims.length}</h3><div class="view-list">${claims.map(item => { const claimLinks = links.filter(link => link.claim_id === item.claim_id); return `<div class="view-row"><strong>${escapeHtml(item.statement)}</strong><p>${escapeHtml(item.subject)} → ${escapeHtml(item.predicate)} → ${escapeHtml(item.object)}</p><div class="chips"><span class="chip aqua">${escapeHtml(item.modality)}</span><span class="chip">${escapeHtml(item.review_status)}</span>${claimLinks.map(link => `<span class="chip">${escapeHtml(link.relation)} · ${escapeHtml(link.source_id)}</span>`).join("") || item.source_ids.map(sourceId => `<span class="chip">source · ${escapeHtml(sourceId)}</span>`).join("")}</div></div>`; }).join("") || `<div class="view-row"><p>暂无 Claim</p></div>`}</div></section></div>`;
}

function renderGraphView(view, root) {
  const nodes = view.data.nodes || [];
  const edges = view.data.edges || [];
  if (!nodes.length) { root.innerHTML = `<div class="empty-state"><strong>研究图为空</strong></div>`; return; }
  root.innerHTML = `<div class="graph-wrap"><svg class="graph-canvas" viewBox="0 0 800 390" role="img" aria-label="Workspace research graph"></svg><div class="legend-list" id="graph-legend"></div></div>`;
  const svg = root.querySelector("svg");
  const namespace = "http://www.w3.org/2000/svg";
  const palette = { claim: "#72e1ce", evidence: "#5aaeea", evidence_span: "#74a8d0", variable: "#f4bd69", dataset: "#a88ee8", observation: "#ed8bb1", event: "#ff857d", document: "#8bc6a4", entity: "#9bb1b4" };
  const positions = new Map(nodes.map((node, index) => {
    const angle = (Math.PI * 2 * index / Math.max(nodes.length, 1)) - Math.PI / 2;
    const radius = Math.min(145, 55 + nodes.length * 4);
    return [node.node_id, { x: 400 + Math.cos(angle) * radius, y: 195 + Math.sin(angle) * radius }];
  }));
  edges.forEach(edge => {
    const a = positions.get(edge.source), b = positions.get(edge.target); if (!a || !b) return;
    const line = document.createElementNS(namespace, "line");
    line.setAttribute("x1", a.x); line.setAttribute("y1", a.y); line.setAttribute("x2", b.x); line.setAttribute("y2", b.y);
    line.setAttribute("class", `graph-edge${edge.origin === "inferred" ? " inferred" : ""}`);
    const title = document.createElementNS(namespace, "title"); title.textContent = `${edge.relation} · ${edge.origin}`; line.appendChild(title); svg.appendChild(line);
  });
  nodes.forEach(node => {
    const point = positions.get(node.node_id);
    const group = document.createElementNS(namespace, "g");
    const circle = document.createElementNS(namespace, "circle");
    circle.setAttribute("cx", point.x); circle.setAttribute("cy", point.y); circle.setAttribute("r", node.node_type === "claim" ? 13 : 9); circle.setAttribute("fill", palette[node.node_type] || "#9bb1b4"); circle.setAttribute("class", "graph-node");
    const title = document.createElementNS(namespace, "title"); title.textContent = `${node.label}\n${node.node_type} · ${node.origin}`; circle.appendChild(title); group.appendChild(circle);
    const label = document.createElementNS(namespace, "text"); label.setAttribute("x", point.x); label.setAttribute("y", point.y + 23); label.setAttribute("class", "graph-label"); label.textContent = node.label.length > 22 ? `${node.label.slice(0, 20)}…` : node.label; group.appendChild(label); svg.appendChild(group);
  });
  const types = [...new Set(nodes.map(node => node.node_type))];
  $("graph-legend").replaceChildren(...types.map(type => { const row = document.createElement("div"); row.className = "legend-item"; row.innerHTML = `<span class="legend-swatch" style="background:${palette[type] || "#9bb1b4"}"></span>${escapeHtml(type)} · ${nodes.filter(node => node.node_type === type).length}`; return row; }));
}

function renderGapView(view, root) {
  const axes = view.data.axes || [];
  const records = view.data.records || [];
  const candidates = view.data.candidate_gaps || [];
  root.innerHTML = `<div class="gap-grid"><table class="gap-table"><thead><tr>${axes.map(axis => `<th>${escapeHtml(axis)}</th>`).join("")}<th>status</th><th>claims</th><th>evidence</th><th>queries</th><th>datasets</th></tr></thead><tbody>${records.slice(0, 80).map(row => `<tr><td class="status-cell ${escapeHtml(row.status)}">${escapeHtml(row[axes[0]] || "—")}</td>${axes.slice(1).map(axis => `<td>${escapeHtml(row[axis] || "—")}</td>`).join("")}<td>${escapeHtml(row.status)}</td><td>${escapeHtml(row.claim_count)}</td><td>${escapeHtml(row.evidence_count)}</td><td>${escapeHtml(row.query_count)}</td><td>${escapeHtml(row.dataset_count)}</td></tr>`).join("")}</tbody></table></div>${candidates.length ? `<h3>候选研究机会</h3><div class="cards-grid">${candidates.map(item => `<article class="science-card"><div class="chips"><span class="chip amber">candidate gap</span><span class="chip">${escapeHtml(item.status)}</span></div><h3>${escapeHtml(Object.values(item.dimensions).join(" · "))}</h3><p>${escapeHtml(item.reason)}</p><p>${item.dataset_ids.length} datasets · ${item.evidence_ids.length} neighboring evidence</p></article>`).join("")}</div>` : ""}`;
}

function renderHypothesisView(view, root) {
  const cards = view.data.cards || [];
  root.innerHTML = `<div class="cards-grid">${cards.map(card => `<article class="science-card"><div class="chips"><span class="chip aqua">${escapeHtml(card.status)}</span><span class="chip">${escapeHtml(card.generation_path)}</span><span class="chip ${card.novelty_risk === "high" || card.novelty_risk === "critical" ? "danger" : "amber"}">novelty ${escapeHtml(card.novelty_risk)}</span></div><h3>${escapeHtml(card.statement)}</h3><p><strong>可检验预测</strong><br>${escapeHtml(card.prediction)}</p><p><strong>证伪条件</strong><br>${escapeHtml(card.disconfirmation_condition)}</p><div class="mechanism">${card.mechanism_chain.map((item, index) => `${index ? "→ " : ""}${escapeHtml(item)}`).join(" ")}</div><p>${card.evidence_ids.length} evidence · data ${escapeHtml(card.data_feasibility)}</p></article>`).join("")}</div>`;
}

function renderObservationView(view, root) {
  const variables = view.data.variables || [];
  const hypothesis = view.data.hypothesis || {};
  root.innerHTML = `<article class="science-card"><div class="chips"><span class="chip amber">${escapeHtml(view.summary.status)}</span></div><h3>${escapeHtml(hypothesis.statement || "Observation plan")}</h3><p><strong>预测</strong> ${escapeHtml(hypothesis.prediction || "")}</p></article><h3>变量与数据覆盖</h3><div class="observation-table">${variables.map(item => { const depth = item.required_depth_m || {}; const depthText = depth.min != null || depth.max != null ? `${depth.min ?? "?"}–${depth.max ?? "?"} m` : "depth pending"; return `<div class="observation-row"><strong>${escapeHtml(item.observable)}<small>${escapeHtml(depthText)} · ${escapeHtml(item.sampling_frequency)}</small></strong><span>${escapeHtml(item.role)}</span><span class="chip ${item.availability === "existing" ? "aqua" : item.availability === "missing" ? "danger" : "amber"}">${escapeHtml(item.availability)}</span><span>${escapeHtml(item.dataset_ids.join(", ") || "需要新增观测")}${item.limitations.length ? `<small>${escapeHtml(item.limitations.join(" · "))}</small>` : ""}</span></div>`; }).join("")}</div><div class="view-columns"><section class="view-column"><h3>最小方案</h3><div class="view-list">${(view.data.minimum_plan?.steps || []).map(step => `<div class="view-row"><p>${escapeHtml(step)}</p></div>`).join("")}</div></section><section class="view-column"><h3>专家审批</h3><div class="view-list">${(view.data.approvals || []).map(step => `<div class="view-row"><p>${escapeHtml(step)}</p></div>`).join("")}</div></section></div>`;
}

function askPayload(action, confirmed = false) {
  const value = $("max-requests").value;
  return {
    request: $("question").value.trim(),
    workspace_id: state.workspaceId,
    workflow_mode: $("workflow-mode").value,
    max_requests: value === "" ? null : Number(value),
    action,
    confirmed,
    uploads: [...state.attachedUploads],
  };
}

async function planTask() {
  const button = $("plan-button");
  if (!$("question").value.trim()) return toast("请先输入研究问题", true);
  setBusy(button, true, "正在规划…");
  try {
    state.pending = askPayload("plan");
    const response = await api("/api/ask", { method: "POST", body: JSON.stringify(state.pending) });
    state.pending.plan = response;
    renderPlan(response);
  } catch (error) { toast(error.message, true); }
  finally { setBusy(button, false, ""); }
}

function renderPlan(response) {
  $("plan-panel").classList.remove("hidden");
  const result = response.result || {};
  const plan = result.plan || result;
  const workflow = result.result?.workflow_id || plan.tasks?.map(item => item.skill_id).join(" → ") || "等待路由";
  const budget = result.result?.budget || { api_requests_used: 0, model_calls_used: 0 };
  $("plan-summary").innerHTML = `<div class="result-grid"><div><small>工作流</small><strong>${escapeHtml(workflow)}</strong></div><div><small>API 预算</small><strong>${budget.api_requests_used ?? plan.total_request_budget ?? 0}</strong></div><div><small>网络策略</small><strong>${escapeHtml(response.network_policy)}</strong></div></div><pre>${escapeHtml(JSON.stringify(result, null, 2))}</pre>`;
  $("plan-panel").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function executeTask() {
  if (!state.pending) return;
  const payload = { ...state.pending, action: "execute", confirmed: true };
  delete payload.plan;
  await startJob(payload);
}

function setTaskControls(busy) {
  for (const id of ["plan-button", "execute-button", "checkpoint-button", "file-input"]) {
    const node = $(id); if (!node) continue; node.disabled = busy; node.setAttribute("aria-busy", String(busy));
  }
}

async function startJob(payload) {
  state.lastJobPayload = { ...payload };
  $("retry-job").classList.add("hidden");
  setTaskControls(true);
  try {
    const job = await api("/api/jobs", { method: "POST", body: JSON.stringify(payload) });
    state.activeJob = job.job_id;
    sessionStorage.setItem("oceangraphActiveJob", job.job_id);
    renderJob(job);
    await pollJob(job.job_id);
  } catch (error) {
    showJobFailure(error.message);
    await refreshCurrentWorkspace();
  } finally {
    setTaskControls(false);
    renderCheckpoint();
  }
}

async function pollJob(jobId) {
  while (state.activeJob === jobId) {
    const job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
    renderJob(job);
    if (job.status === "completed" || job.status === "failed") {
      state.activeJob = null;
      sessionStorage.removeItem("oceangraphActiveJob");
      if (job.status === "failed") { showJobFailure(job.error || "任务失败"); await refreshCurrentWorkspace(); return; }
      await finishJob(job.result);
      return;
    }
    await new Promise(resolve => window.setTimeout(resolve, 800));
  }
}

function renderJob(job) {
  $("job-panel").classList.remove("hidden");
  const labels = { queued: "任务排队中", running: "任务执行中", completed: "任务已完成", failed: "任务失败" };
  $("job-title").textContent = labels[job.status] || job.status;
  $("job-detail").textContent = `${job.operation} · ${job.job_id}${job.started_at ? ` · started ${job.started_at}` : ""}`;
  document.querySelector(".job-spinner").classList.toggle("hidden", ["completed", "failed"].includes(job.status));
}

async function finishJob(response) {
  renderResult(response);
  $("job-panel").classList.add("hidden");
  $("plan-panel").classList.add("hidden");
  state.pending = null;
  state.attachedUploads = [];
  await refreshBootstrap();
  if (response.workspace_id) await selectWorkspace(response.workspace_id);
  else if (state.workspaceId) await selectWorkspace(state.workspaceId);
  const status = response.result?.result?.status || response.result?.status;
  toast(status === "completed" ? "任务已完成" : `任务状态：${status || "已返回"}`);
}

function showJobFailure(message) {
  state.activeJob = null;
  sessionStorage.removeItem("oceangraphActiveJob");
  $("job-panel").classList.add("hidden");
  $("result-status").textContent = "failed";
  $("result-content").className = "result-block";
  $("result-content").innerHTML = `<div class="limitations"><strong>任务失败</strong><br>${escapeHtml(message)}</div>`;
  $("retry-job").classList.toggle("hidden", !state.lastJobPayload);
  $("result-panel").focus();
  toast(message, true);
}

async function refreshCurrentWorkspace() {
  if (!state.workspaceId) return;
  try {
    state.workspace = await api(`/api/workspaces/${encodeURIComponent(state.workspaceId)}`);
    renderWorkspace();
  } catch (_) { /* The original job error remains the user-facing failure. */ }
}

async function restoreActiveJob() {
  const jobId = sessionStorage.getItem("oceangraphActiveJob");
  if (!jobId) return;
  state.activeJob = jobId;
  setTaskControls(true);
  try {
    await pollJob(jobId);
  } catch (error) {
    state.activeJob = null;
    sessionStorage.removeItem("oceangraphActiveJob");
    $("job-panel").classList.add("hidden");
    toast("后台服务已重启，请从 Workspace checkpoint 继续", true);
  } finally {
    setTaskControls(false);
  }
}

function renderResult(response) {
  const result = response.result?.result || response.result || {};
  const status = result.status || (response.ok ? "completed" : "partial");
  $("result-status").textContent = status;
  const summary = result.summary || {};
  $("result-content").className = "result-block";
  const detail = ["awaiting_input", "awaiting_approval", "partial", "failed"].includes(status) ? response.result : (Object.keys(summary).length ? summary : response.result);
  $("result-content").innerHTML = `<div class="result-grid"><div><small>工作流</small><strong>${escapeHtml(result.workflow_id || "orchestration")}</strong></div><div><small>API 请求</small><strong>${escapeHtml(result.budget?.api_requests_used ?? "—")}</strong></div><div><small>模型调用</small><strong>${escapeHtml(result.budget?.model_calls_used ?? "—")}</strong></div></div><pre>${escapeHtml(JSON.stringify(detail, null, 2))}</pre>`;
  $("result-panel").focus();
}

async function createWorkspace(event) {
  event.preventDefault();
  const button = $("create-workspace"); setBusy(button, true, "创建中…");
  try {
    const detail = await api("/api/workspaces", { method: "POST", body: JSON.stringify({ goal: $("workspace-goal").value }) });
    $("workspace-dialog").close(); $("workspace-goal").value = "";
    await refreshBootstrap(); await selectWorkspace(detail.workspace.workspace_id); toast("Workspace 已创建");
  } catch (error) { toast(error.message, true); }
  finally { setBusy(button, false, ""); }
}

async function previewArtifact(name) {
  try {
    const value = await api(`/api/artifact?workspace_id=${encodeURIComponent(state.workspaceId)}&name=${encodeURIComponent(name)}`);
    $("artifact-title").textContent = name;
    $("artifact-preview").textContent = value.kind === "json" ? JSON.stringify(value.content, null, 2) : value.content;
    $("artifact-dialog").showModal();
  } catch (error) { toast(error.message, true); }
}

function escapeHtml(value) { const node = document.createElement("div"); node.textContent = String(value); return node.innerHTML; }

$("plan-button").addEventListener("click", planTask);
$("execute-button").addEventListener("click", executeTask);
$("file-input").addEventListener("change", uploadFiles);
$("checkpoint-button").addEventListener("click", continueCheckpoint);
$("retry-job").addEventListener("click", () => state.lastJobPayload && startJob(state.lastJobPayload));
$("research-tabs").addEventListener("keydown", event => {
  if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
  const tabs = [...$("research-tabs").querySelectorAll('[role="tab"]:not(:disabled)')];
  const current = tabs.indexOf(document.activeElement);
  if (current < 0 || !tabs.length) return;
  event.preventDefault();
  const delta = event.key === "ArrowRight" ? 1 : -1;
  const next = tabs[(current + delta + tabs.length) % tabs.length];
  next.focus(); next.click();
});
$("new-workspace").addEventListener("click", () => $("workspace-dialog").showModal());
$("workspace-form").addEventListener("submit", createWorkspace);
$("artifact-close").addEventListener("click", () => $("artifact-dialog").close());
initialize();
