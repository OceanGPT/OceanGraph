"""Bounded, auditable conversation context for the common ask entry point.

No extra model stage. User instructions resolve the next task; only saved source
passages can become evidence. Ambiguous references stop before any API call.
"""
from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
from uuid import uuid4

from .workspace import WorkspaceStore

STATE_FILE = "conversation-state.json"
_PREFIX = {"ocean-hypothesis-grounding": "研究想法查重：", "ocean-claim-verifier": "核验主张：",
           "ocean-literature-review": "文献综述：", "ocean-quick-evidence": "查找论文证据：",
           "ocean-event-investigator": "调查海洋事件：", "ocean-trend-report": "研究趋势："}
_FOLLOWUP = re.compile(r"^(?:那|那么|这个|这篇|这项|该|它|上[一轮次]|再|继续|接着|还有|进一步|换成|改成|把|将|replace |第[一二三四五六七八九十\d]+篇|what about|and |continue|now |then |also |the (?:second|first|third) paper)", re.I)
_REFERENCE = re.compile(r"第([一二三四五六七八九十\d]+)篇|\bthe (first|second|third|fourth|fifth) paper\b", re.I)
_NUMBERS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
            "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
_METRICS = ("夜间海表温度恢复速度", "夜间海温恢复速度", "海表温度恢复速度", "海温恢复速度", "温度恢复速度", "恢复速度",
            "夜间冷却速度", "夜间冷却速率", "冷却速度", "冷却速率", "nighttime cooling rate", "temperature recovery rate")


def _replacement_terms(request):
    """Return an explicit old/new pair; casual edits require quoted terms."""
    text = request.strip()
    match = re.fullmatch(r"(?:把|将)(.+?)(?:替换为|换成|改成|改为)(.+?)[？?。！!]*", text)
    if match is None:
        match = re.fullmatch(r"replace (.+?) with (.+?)[?.!]*", text, re.I)
    if match:
        return tuple(part.strip() for part in match.groups())
    quoted = r'''(?:"[^"\r\n]+"|'[^'\r\n]+'|“[^”\r\n]+”|‘[^’\r\n]+’)'''
    match = re.fullmatch(
        r"(?:(?:actually|okay|ok),?\s+)?(?:could we|can we|let['’]s)\s+say\s+(?P<new>"
        + quoted + r")\s+instead of\s+(?P<old>" + quoted + r")[?.!]*", text, re.I,
    )
    return (match['old'], match['new']) if match else None


def _replace_requested_term(goal, old, new):
    """Unquote literal terms; preserve infinitives for quantifier-only edits."""
    def unquote(text):
        text = text.strip()
        pairs = {'"': '"', "'": "'", "“": "”", "‘": "’"}
        if len(text) >= 2 and pairs.get(text[0]) == text[-1]:
            text = text[1:-1].strip()
        return text

    old, new = unquote(old), unquote(new)
    if not old or not new:
        return None
    if old.isascii() and new.isascii() and re.search(r"[a-z]", old, re.I):
        def clause(text):
            words = text.split()
            if len(words) > 3 and words[-2].casefold() == "to":
                words = words[:-2] + words[-1:]
            return words
        before, after = clause(old), clause(new)
        quantifiers = {"all", "every", "each", "some", "any", "no"}
        if (len(before) >= 3 and len(before) == len(after)
                and before[0].casefold() in quantifiers and after[0].casefold() in quantifiers
                and [word.casefold() for word in before[1:]] == [word.casefold() for word in after[1:]]):
            phrase = r"\s+".join(re.escape(word) for word in before[:-1])
            pattern = r"(?<!\w)" + phrase + r"\s+(?:to\s+)?" + re.escape(before[-1]) + r"(?!\w)"
            matches = list(re.finditer(pattern, goal, re.I))
            if len(matches) != 1:
                return None
            match = matches[0]
            replacement = re.sub(r"^\S+", lambda _: after[0], match.group(), count=1)
            return goal[:match.start()] + replacement + goal[match.end():]
        pattern = r"(?<!\w)" + r"\s+".join(re.escape(word) for word in old.split()) + r"(?!\w)"
        matches = list(re.finditer(pattern, goal, re.I))
    else:
        matches = list(re.finditer(re.escape(old), goal))
    if len(matches) != 1:
        return None
    match = matches[0]
    return goal[:match.start()] + new + goal[match.end():]


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _inside(root, raw):
    path = Path(raw)
    for candidate in ([path] if path.is_absolute() else [path, root / path]):
        resolved = candidate.resolve()
        if resolved.is_relative_to(root.resolve()) and resolved.is_file():
            return resolved
    return None


def _artifact(root, raw):
    path = _inside(root, raw)
    if path:
        return path
    candidate = Path(raw).resolve()
    if candidate.is_file():
        for run in _read(root / "workspace.json").get("runs", []):
            if run.get("run_dir") and candidate.is_relative_to(Path(run["run_dir"]).resolve()):
                return candidate
    return None


def documents_from_artifacts(root, artifacts):
    """Copy source content, never prior relation labels, rationales or verdicts."""
    found = {}
    for raw in artifacts:
        path = _artifact(root, raw)
        if path is None or path.name not in {"prior-art-matrix.json", "claim-evidence-matrix.json", "quick-evidence.json", "paper-map-1.1.json", "paper-map.json"}:
            continue
        value = _read(path)
        for row in value.get("documents", value.get("items", value.get("evidence", []))):
            identity = str(row.get("document_id") or row.get("doi_or_url") or row.get("url") or "")
            if not identity:
                continue
            document = found.setdefault(identity, {"document_id": identity, "title": str(row.get("title") or ""),
                "year": row.get("year"), "doi_or_url": str(row.get("doi_or_url") or row.get("url") or ""),
                "query_ids": [], "query_roles": ["workspace_reuse"], "evidence": [], "origin_artifact": str(path),
                "origin_sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
            units = row.get("evidence") or ([row] if row.get("text") else [])
            if not units:
                # Review/quick cards contain shortened display snippets. Load
                # their recorded source runs instead of treating those snippets
                # (or a review conclusion) as original evidence.
                from .retrieval import stable_document_id
                from .workspace import stable_evidence_id
                workspace = _read(root / "workspace.json")
                for run in workspace.get("runs", []):
                    evidence_path = Path(str(run.get("run_dir") or "")) / "evidence.json"
                    if not evidence_path.is_file():
                        continue
                    for item in _read(evidence_path).get("items", []):
                        if stable_document_id(item) == identity and item.get("summary"):
                            units.append({"evidence_id": stable_evidence_id(item), "locator": item.get("url", ""), "text": item["summary"]})
            for unit in units:
                if not isinstance(unit, dict) or not unit.get("evidence_id") or not unit.get("text"):
                    continue
                if unit["evidence_id"] not in {x["evidence_id"] for x in document["evidence"]}:
                    document["evidence"].append({"evidence_id": unit["evidence_id"], "locator": str(unit.get("locator") or document["doi_or_url"]),
                                                 "text": str(unit["text"])[:1200]})
    return [doc for doc in found.values() if doc["evidence"]][:20]


class ConversationStore:
    def __init__(self, store: WorkspaceStore, workspace_id: str):
        self.store, self.workspace_id = store, workspace_id
        self.root = store.workspace_dir(workspace_id)
        store.load(workspace_id)

    def load(self):
        path = self.root / STATE_FILE
        if path.is_file():
            state = _read(path)
            if state.get("schema_version") != "1.0" or state.get("workspace_id") != self.workspace_id:
                raise ValueError("Conversation state does not match this Workspace.")
            return state
        # Lazily adopt an existing Workspace; previewing never writes it.
        workspace = self.store.load(self.workspace_id)
        result = {}
        for key in ("simple_task_result", "task_result"):
            path = _inside(self.root, workspace.get("artifacts", {}).get(key, "missing"))
            if path:
                result = _read(path)
                break
        artifacts = list(result.get("artifacts", []))
        for key, raw in workspace.get("artifacts", {}).items():
            if key in {"latest_prior_art_matrix", "literature_paper_map"} and raw not in artifacts:
                artifacts.append(str(self.root / raw) if not Path(raw).is_absolute() else raw)
        goal = workspace["goal"]
        for raw in artifacts:
            path = _artifact(self.root, raw)
            if path and path.name == "idea-structure.json":
                goal = _read(path).get("structure", {}).get("normalized_idea") or goal
        return {"schema_version": "1.0", "workspace_id": self.workspace_id, "revision": 0,
                "active": {"goal": goal, "workflow_id": result.get("workflow_id", ""),
                           "documents": documents_from_artifacts(self.root, artifacts), "unresolved": [], "selected_document_id": None},
                "turns": []}

    def resolve(self, request: str, *, new_topic=False):
        state = self.load()
        active = state["active"]
        resolution = {"original_request": request, "resolved_request": request, "mode": "new_topic",
                      "base_revision": state["revision"], "parent_turn_id": state["turns"][-1]["turn_id"] if state["turns"] else None,
                      "selected_document_ids": [], "reused_documents": [], "clarification": None,
                      "research_goal": request, "previous_gaps": active.get("unresolved", [])}
        history_question = re.fullmatch(r"(?:目前|当前|现在)?(?:结论是什么|还缺什么(?:证据)?|有哪些论文|有哪些文献|为什么(?:还是)?证据不足)[？?。！!]*", request.strip())
        history_question = history_question or re.fullmatch(r"(?:what evidence is (?:still )?missing|what is the current conclusion|which papers (?:do we have|were found))[?.!]*", request.strip(), re.I)
        history_question = history_question or re.fullmatch(
            r"(?:so,?\s+)?what(?:['’]s| is) (?:the takeaway(?: so far)?|our current conclusion)[?.!]*",
            request.strip(), re.I,
        )
        if not new_topic and history_question:
            resolution.update(mode="history", research_goal=active["goal"], reused_documents=deepcopy(active.get("documents", [])))
            return resolution
        explicit_terms = _replacement_terms(request)
        followup = explicit_terms is not None or bool(_FOLLOWUP.search(request.strip())) or bool(_REFERENCE.search(request))
        requested_workflow = next((workflow for marker, workflow in (
            (r"综述|literature review", "ocean-literature-review"),
            (r"核验|验证主张|verify.*claim", "ocean-claim-verifier"),
            (r"查重|已有先例|prior art", "ocean-hypothesis-grounding"),
            (r"找.*(?:论文|证据)|find.*(?:paper|evidence)", "ocean-quick-evidence"),
        ) if re.search(marker, request, re.I)), None)
        if requested_workflow and len(request) < 80:
            from .query_strategy import decompose_request
            if not decompose_request(request)["scientific_terms"]:
                followup = True
        if new_topic or re.match(r"^(?:新问题|另一个问题|换个研究方向|new topic)[:：\s]", request, re.I) or not followup:
            return resolution
        resolution.update(mode="followup", research_goal=active["goal"])
        documents = deepcopy(active.get("documents", []))
        reference = _REFERENCE.search(request)
        selected_reference = False
        if reference and re.search(r"第[一二三四五六七八九十\d]+轮|最早|最初|first turn|earlier turn", request, re.I):
            resolution["clarification"] = "当前文献编号指最近一轮研究报告。对于更早轮次，请重述论文标题和研究问题，避免编号指向另一篇论文。"
            return resolution
        if reference:
            token = reference[1] or reference[2].lower()
            number = int(token) if token.isdigit() else _NUMBERS.get(token)
            if number is None or not 1 <= number <= len(documents):
                resolution["clarification"] = f"当前可引用文献有 {len(documents)} 篇；请提供有效编号或论文标题。"
                return resolution
            documents = [documents[number - 1]]
            selected_reference = True
        elif re.search(r"这篇|该论文|它(?:的|有|呢)|this paper|its method", request, re.I):
            selected = active.get("selected_document_id")
            choices = [doc for doc in documents if doc["document_id"] == selected] if selected else documents
            if len(choices) != 1:
                resolution["clarification"] = "请说明指的是第几篇论文，或提供论文标题。"
                return resolution
            documents = choices
            selected_reference = True
        if not active.get("goal"):
            resolution["clarification"] = "请先说明研究主题或完整问题。"
            return resolution
        prefix = _PREFIX.get(requested_workflow or active.get("workflow_id"), "查找论文证据：")
        goal = active["goal"]
        # One explicit metric can replace one known current metric. Ambiguous
        # substitutions are clarified instead of silently changing the study.
        replacement = re.match(r"^(?:那|那么|换成|改成|what about\s+)(.+?)(?:呢|怎么样|如何|\?)?[？?。！!]*$", request.strip(), re.I)
        if explicit_terms:
            old, metric = explicit_terms
            updated = _replace_requested_term(goal, old, metric)
            if updated is None:
                resolution["clarification"] = "请提供当前研究问题中唯一、完整的待替换词项。当前问题是：" + goal
                return resolution
            goal = updated
            resolution.update(research_goal=goal, mode="modify_metric")
        elif replacement and not reference:
            metric = replacement[1].strip(" ，,？?。")
            old = next((term for term in _METRICS if term in goal), None)
            if old and any(term in metric for term in _METRICS):
                replacement_metric = metric
                action = re.fullmatch(r"(?:夜间)?(冷却速度|冷却速率|恢复速度)", metric)
                old_action = re.search(r"(恢复速度|冷却速度|冷却速率)$", old)
                if action and old_action and any(word in old for word in ("海表温度", "海温")):
                    replacement_metric = old[:old_action.start()] + action[1]
                goal = goal.replace(old, replacement_metric, 1)
                resolution["research_goal"] = goal
                resolution["mode"] = "modify_metric"
            else:
                resolution["clarification"] = "请说明要替换哪个指标，以及新的指标名称；当前研究问题是：" + goal
                return resolution
        # Strip a previous task label to avoid accumulating workflow labels.
        goal = re.sub(r"^(?:研究想法查重|假设查重|核验主张|文献综述|查找论文证据)[：:]\s*", "", goal)
        resolved = prefix + goal
        if selected_reference:
            doc = documents[0]
            resolved += f"。本轮只比较这篇文献：{doc['title']}（{doc['document_id']}）。用户追问：{request}"
            resolution["selected_document_ids"] = [doc["document_id"]]
        elif resolution["mode"] != "modify_metric":
            resolved += "。本轮追问：" + request
        resolution.update(resolved_request=resolved, reused_documents=documents)
        return resolution

    def record(self, resolution, payload):
        state = self.load()
        if state["revision"] != resolution["base_revision"]:
            raise ValueError("Conversation changed during this task; result preserved, retry the follow-up with current context.")
        result = payload["result"]
        if state["turns"]:
            previous = _read(self.root / state["turns"][-1]["path"])
            if previous["result"].get("orchestration_id") == result.get("orchestration_id") and previous["result"].get("status") == "awaiting_input":
                resolution = {**resolution, "mode": "input_resume", "research_goal": previous["resolution"]["research_goal"]}
        turn_id = f"TURN-{uuid4().hex[:16]}"
        output = self.root / "conversation" / turn_id
        output.mkdir(parents=True, exist_ok=False)
        # Snapshot each turn's artifacts because legacy report paths are reused.
        snapshots = []
        for index, raw in enumerate(result.get("artifacts", [])):
            path = _artifact(self.root, raw)
            if path:
                destination = output / "artifacts" / f"{index:02d}" / path.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
                snapshots.append(str(destination))
        documents = documents_from_artifacts(self.root, snapshots)
        gaps = []
        for raw in result.get("artifacts", []):
            path = _inside(self.root, raw)
            if path and path.name == "retrieval-progress.json":
                gaps = _read(path).get("coverage", {}).get("missing_facets", [])
        summary = {"turn_id": turn_id, "turn_number": state["revision"] + 1,
                   "original_request": resolution["original_request"], "resolved_request": resolution["resolved_request"],
                   "mode": resolution["mode"], "selected_document_ids": resolution["selected_document_ids"],
                   "reused_documents": len(resolution.get("eligible_reused_document_ids", resolution["reused_documents"])), "unresolved": gaps,
                   "history": str(self.root / STATE_FILE), "turn": str(output / "turn.json")}
        result.setdefault("summary", {})["conversation"] = summary
        response = result["summary"].get("conversation_response", {})
        focused = next((doc for doc in documents + resolution["reused_documents"]
                        if doc["document_id"] in resolution["selected_document_ids"]), None)
        if focused:
            rationale = ""
            for raw in snapshots:
                if Path(raw).name == "prior-art-matrix.json":
                    row = next((row for row in _read(raw).get("documents", []) if row["document_id"] in resolution["selected_document_ids"]), {})
                    rationale = row.get("rationale", "")
            response = {"answer": "已定位文献《" + focused["title"] + "》。\n"
                        + ("本轮模型依据已保存片段给出的研究想法对比：" + rationale if rationale else "当前片段尚无可用的语义比较。")
                        + "\n这属于片段范围的比较；未提及某项方法不等于论文没有采用，也不足以完成整篇论文的局限性评审。"}
            result["summary"]["conversation_response"] = response
        report = output / "report-conversation.md"
        lines = ["# OceanGraph conversation turn", "", "- User: " + resolution["original_request"],
                 "- Resolved task: " + resolution["resolved_request"], f"- Reused source documents: {summary['reused_documents']}",
                 "- Unresolved evidence: " + (", ".join(gaps) or "See task acceptance; no additional lexical gap recorded."), ""]
        if response.get("answer"):
            lines += [response["answer"], ""]
        if documents:
            lines += ["## Documents in this turn", ""]
            lines += [f"{index}. {doc['title']} — {doc['doi_or_url']} ({doc['document_id']})" for index, doc in enumerate(documents, 1)]
        lines += ["", "Previous model judgments are not reused as source evidence. Reused passages retain their source identifiers; new judgments use the current question.", ""]
        report.write_text("\n".join(lines), encoding="utf-8")
        summary["report"] = str(report)
        result["artifacts"].append(str(report))
        turn = {"schema_version": "1.0", "turn_id": turn_id, "parent_turn_id": resolution["parent_turn_id"],
                "created_at": datetime.now(timezone.utc).isoformat(), "resolution": {k:v for k,v in resolution.items() if k != "reused_documents"},
                "result": deepcopy(result), "snapshot_artifacts": snapshots,
                "artifact_sha256": {str(Path(path).relative_to(self.root)): hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in snapshots}}
        _write(output / "turn.json", turn)
        state["revision"] += 1
        state["turns"].append({"turn_id": turn_id, "path": str((output / "turn.json").relative_to(self.root))})
        if result.get("status") in {"completed", "partial"} and resolution["mode"] != "history":
            previous = state["active"]
            state["active"] = {"goal": resolution["research_goal"], "workflow_id": result["workflow_id"],
                               "documents": documents or (previous.get("documents", []) if resolution["mode"] != "new_topic" else []),
                               "unresolved": gaps, "selected_document_id": next(iter(resolution["selected_document_ids"]), None)}
        _write(self.root / STATE_FILE, state)
        self.store.register_artifacts(self.workspace_id, {"conversation_state": STATE_FILE})
        self.store.append_event(self.workspace_id, "conversation_turn_completed", {"turn_id": turn_id, "mode": resolution["mode"]})
        return summary

    def history_response(self, resolution):
        state = self.load()
        active = state["active"]
        details = []
        latest = self.latest_research_turn(state)
        if latest:
            status = latest["result"].get("summary", {}).get("task_acceptance", {}).get("status", "not_evaluated")
            details.append(f"上一轮任务验收：{status}。")
            for raw in latest["snapshot_artifacts"]:
                path = Path(raw)
                if path.name in {"claim-verification.json", "prior-art-matrix.json"}:
                    value = _read(path)
                    details.append("上一轮记录的结论：" + str(value.get("verdict") or value.get("conclusion")) + "。")
        if re.search(r"论文|文献|papers", resolution["original_request"], re.I):
            details += [f"{index}. {doc['title']}（{doc['doi_or_url']}）" for index, doc in enumerate(active.get("documents", []), 1)]
        else:
            gaps = active.get("unresolved", [])
            details.append("尚缺的词汇证据：" + ("、".join(gaps) if gaps else "未记录；这不代表科学任务已经达标") + "。")
        details.append("这是读取已有研究记录，本轮未新增检索或重新判定。")
        result = {"schema_version": "2.0", "orchestration_id": "SM-history-" + uuid4().hex[:12], "workspace_id": self.workspace_id,
                  "workflow_id": "ocean-conversation", "status": "completed", "input_bindings": [], "artifacts": [],
                  "pending_requirements": [], "budget": {"api_requests_used": 0, "model_calls_used": 0}, "resume": None,
                  "summary": {"conversation_response": {"answer": "\n".join(details)}}, "next_workflows": []}
        return {"plan": {"request": resolution["original_request"]}, "state": None, "result": result}

    def latest_research_turn(self, state=None):
        for entry in reversed((state or self.load())["turns"]):
            candidate = _read(self.root / entry["path"])
            if candidate["result"]["workflow_id"] != "ocean-conversation":
                return candidate
        return None


def prior_documents(resolution, store, workspace_id):
    rejected = {key for key, value in store.read_evidence_ledger(workspace_id)["items"].items() if value.get("state") == "rejected"}
    documents = []
    for raw in resolution.get("reused_documents", []):
        origin = _inside(store.workspace_dir(workspace_id), raw.get("origin_artifact", "missing"))
        if not origin or hashlib.sha256(origin.read_bytes()).hexdigest() != raw.get("origin_sha256"):
            raise ValueError("A saved conversation source changed or is missing; restore it or start a new topic.")
        original = next((doc for doc in documents_from_artifacts(store.workspace_dir(workspace_id), [str(origin)])
                         if doc["document_id"] == raw["document_id"]), None)
        if original is None:
            raise ValueError("Conversation source document no longer exists.")
        raw = original
        doc = {key: deepcopy(raw[key]) for key in ("document_id", "title", "year", "doi_or_url", "query_ids", "query_roles", "evidence")}
        doc["evidence"] = [unit for unit in doc["evidence"] if unit["evidence_id"] not in rejected]
        if doc["evidence"]:
            documents.append(doc)
    return documents


@contextmanager
def conversation_lock(root):
    """Reject simultaneous writers rather than silently losing a turn."""
    try:
        import fcntl
    except ImportError:
        # The CLI is single-threaded; the web entry point also serializes asks.
        yield
        return
    with (Path(root) / ".conversation.lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("This Workspace already has an active ask; retry after it completes.") from exc
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def evidence_rows(documents):
    return [{"evidence_id": unit["evidence_id"], "document_id": doc["document_id"], "title": doc["title"],
             "year": doc["year"], "doi_or_url": doc["doi_or_url"], "text": unit["text"], "locator": unit["locator"],
             "query_roles": ["workspace_reuse"], "provenance": {"provider": "workspace"}}
            for doc in documents for unit in doc["evidence"]]


def seed_items(documents):
    return [{"document_id": doc["document_id"], "title": doc["title"], "url": doc["doi_or_url"], "summary": unit["text"]}
            for doc in documents for unit in doc["evidence"]]


def merge_documents(fresh, reused):
    merged = {doc["document_id"]: deepcopy(doc) for doc in fresh}
    for doc in reused:
        target = merged.setdefault(doc["document_id"], deepcopy(doc))
        ids = {unit["evidence_id"] for unit in target["evidence"]}
        target["evidence"].extend(deepcopy(unit) for unit in doc["evidence"] if unit["evidence_id"] not in ids)
    return list(merged.values())


def prepare_retrieval_turn(store, workspace_id):
    """Keep immutable copies before replacing per-task working files."""
    root = store.workspace_dir(workspace_id)
    names = {"research-plan.json", "retrieval-checkpoint.json", "retrieval-trace.jsonl", "coverage.json", "followup-queries.json"}
    from .literature_review_v11 import REVIEW_PLAN_V11_FILE, PAPER_MAP_V11_FILE, EVIDENCE_MATRIX_V11_FILE, FOLLOWUP_REVIEW_QUERIES_FILE, LITERATURE_REVIEW_V11_REPORT_FILE
    rebuild = {REVIEW_PLAN_V11_FILE, PAPER_MAP_V11_FILE, EVIDENCE_MATRIX_V11_FILE, FOLLOWUP_REVIEW_QUERIES_FILE, LITERATURE_REVIEW_V11_REPORT_FILE}
    existing = [root / name for name in names | rebuild if (root / name).is_file()]
    if not existing:
        return
    output = root / "conversation" / "retrieval-states" / uuid4().hex
    output.mkdir(parents=True)
    hashes = {}
    for path in existing:
        shutil.copy2(path, output / path.name)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if hashlib.sha256((output / path.name).read_bytes()).hexdigest() != digest:
            raise ValueError("Could not preserve previous retrieval state.")
        hashes[path.name] = digest
    _write(output / "manifest.json", {"workspace_id": workspace_id, "sha256": hashes})
    for path in existing:
        if path.name in rebuild | {"retrieval-checkpoint.json", "retrieval-trace.jsonl"}:
            path.unlink()
    store.append_event(workspace_id, "conversation_retrieval_state_saved", {"path": str(output.relative_to(root))})


def prepare_orchestration_turn(store, workspace_id):
    root = store.workspace_dir(workspace_id)
    names = ("orchestration-plan.json", "orchestration-state.json", "report-research-task.md", "task-result.json")
    files = [root / name for name in names if (root / name).is_file()]
    if not files:
        return
    output = root / "conversation" / "task-states" / uuid4().hex
    output.mkdir(parents=True)
    hashes = {}
    for path in files:
        shutil.copy2(path, output / path.name)
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        if hashlib.sha256((output / path.name).read_bytes()).hexdigest() != hashes[path.name]:
            raise ValueError("Could not preserve previous task state.")
    _write(output / "manifest.json", {"workspace_id": workspace_id, "sha256": hashes})
    for path in files:
        if path.name in {"orchestration-plan.json", "orchestration-state.json"}:
            path.unlink()
