from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
import io
from importlib import resources
import json
from pathlib import Path
import threading
from typing import Any, Dict, Mapping, Optional
from urllib.parse import parse_qs, unquote, urlsplit
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import OceanGraphConfig
from .web_jobs import WebJobError, WebJobManager
from .web_uploads import WebUploadError, WorkspaceUploadStore
from .web_views import ResearchViewBuilder, ResearchViewError
from .workspace import WorkspaceStore
from .web_sessions import WebSessions


MAX_BODY_BYTES = 1_000_000
MAX_ARTIFACT_BYTES = 2_000_000
_ASK_LOCK = threading.Lock()


class WebWorkbenchError(ValueError):
    pass


class OceanGraphWebWorkbench:
    def __init__(self, config: OceanGraphConfig):
        self.config = config
        self.store = WorkspaceStore(config.workspaces_dir)
        self.views = ResearchViewBuilder(self.store)
        self.uploads = WorkspaceUploadStore(self.store)
        self.sessions = WebSessions(config, self.store, _ASK_LOCK)

    def execute_job(self, payload):
        if payload.get("_channel") == "session":
            return self.sessions.execute(payload)
        return self.ask(payload)

    def bootstrap(self) -> Dict[str, Any]:
        return {
            "product": "OceanGraph Research Workbench",
            "network_policy": self.config.network_policy,
            "evidence_source": self.config.evidence_source,
            "api_configured": self.config.has_api_key,
            "model_configured": self.config.can_call_llm,
            "workspaces": [self._workspace_summary(item) for item in self.store.list()],
            "examples": [
                "快速查找珊瑚白化的关键证据",
                "生成当前主题的研究空白地图",
                "基于当前证据提出三个可检验假设",
                "为当前假设生成观测计划",
            ],
        }

    def create_workspace(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        goal = str(payload.get("goal") or "").strip()
        if not goal:
            raise WebWorkbenchError("研究目标不能为空。")
        path = self.store.create(goal=goal)
        return self.workspace(path.name)

    def workspace(self, workspace_id: str) -> Dict[str, Any]:
        workspace = self.store.load(workspace_id)
        ledger = self.store.read_evidence_ledger(workspace_id)
        events = self.store.read_events(workspace_id)
        questions_path = self.store.workspace_dir(workspace_id) / "open-questions.json"
        questions = json.loads(questions_path.read_text(encoding="utf-8"))
        artifacts = []
        for name, raw_path in sorted((workspace.get("artifacts") or {}).items()):
            path = self._workspace_artifact_path(workspace_id, str(raw_path))
            artifacts.append(
                {
                    "name": name,
                    "path": str(raw_path),
                    "exists": bool(path and path.is_file()),
                    "previewable": bool(
                        path and path.is_file() and path.suffix.lower() in {".json", ".jsonl", ".md", ".txt"}
                    ),
                }
            )
        return {
            "workspace": self._workspace_summary(workspace),
            "branches": list((workspace.get("branches") or {}).values()),
            "artifacts": artifacts,
            "events": events[-30:],
            "open_questions": questions.get("items") or [],
            "evidence_counts": {
                "total": len(ledger.get("items") or {}),
                "pinned": sum(1 for item in (ledger.get("items") or {}).values() if item.get("state") == "pinned"),
                "rejected": sum(1 for item in (ledger.get("items") or {}).values() if item.get("state") == "rejected"),
            },
            "research_views": self.views.availability(workspace_id),
            "uploads": self.uploads.list(workspace_id),
            "task_checkpoint": self._task_checkpoint(workspace_id, workspace),
        }

    def research_view(self, workspace_id: str, kind: str) -> Dict[str, Any]:
        return self.views.build(workspace_id, kind)

    def ask(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = str(payload.get("request") or "").strip()
        if not request:
            raise WebWorkbenchError("请输入研究问题。")
        action = str(payload.get("action") or "plan")
        if action not in {"plan", "execute"}:
            raise WebWorkbenchError("action 必须是 plan 或 execute。")
        if action == "execute" and payload.get("confirmed") is not True:
            raise WebWorkbenchError("执行前需要明确确认当前计划与预算。")
        workspace_id = str(payload.get("workspace_id") or "").strip() or None
        if workspace_id:
            self.store.load(workspace_id)
        upload_ids = payload.get("uploads") or []
        if not isinstance(upload_ids, list):
            raise WebWorkbenchError("uploads 必须是上传 ID 数组。")
        if upload_ids and not workspace_id:
            raise WebWorkbenchError("绑定上传文件前请先选择 Workspace。")
        input_paths = self.uploads.resolve(workspace_id, upload_ids) if upload_ids else []
        workflow_mode = str(payload.get("workflow_mode") or "auto")
        if workflow_mode not in {"auto", "flash", "standard", "full"}:
            raise WebWorkbenchError("不支持的 workflow_mode。")
        max_requests = payload.get("max_requests")
        if max_requests in (None, ""):
            parsed_max_requests = None
        else:
            try:
                parsed_max_requests = int(max_requests)
            except (TypeError, ValueError) as exc:
                raise WebWorkbenchError("max_requests 必须是整数。") from exc
            if parsed_max_requests < 0 or parsed_max_requests > 20:
                raise WebWorkbenchError("max_requests 必须在 0 到 20 之间。")
        approve = str(payload.get("approve") or "").strip() or None
        resume = payload.get("resume") is True
        if approve and input_paths:
            raise WebWorkbenchError("审批 checkpoint 时不能同时绑定新上传文件。")
        args = argparse.Namespace(
            base_url=self.config.api_base_url,
            api_key=self.config.api_key,
            source=self.config.evidence_source,
            offline=self.config.offline,
            runs_dir=str(self.config.runs_dir),
            workspaces_dir=str(self.config.workspaces_dir),
            timeout=self.config.timeout,
            llm_base_url=self.config.llm_base_url,
            llm_api_key=self.config.llm_api_key,
            llm_model=self.config.llm_model,
            llm_timeout=self.config.llm_timeout,
            request=request,
            workspace_id=workspace_id,
            workflow_mode=workflow_mode,
            max_requests=parsed_max_requests,
            plan_only=action == "plan",
            resume=resume,
            input=input_paths,
            approve=approve,
            analysis_artifact=None,
            output=None,
            json=True,
        )
        from .cli import cmd_ask

        stdout = io.StringIO()
        stderr = io.StringIO()
        with _ASK_LOCK, redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = cmd_ask(args)
        raw = stdout.getvalue().strip()
        try:
            result = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            result = {"message": raw}
        selected_workspace = self._result_workspace_id(result) or workspace_id
        return {
            "action": action,
            "exit_code": exit_code,
            "ok": exit_code == 0,
            "network_policy": self.config.network_policy,
            "evidence_source": self.config.evidence_source,
            "result": result,
            "stderr": stderr.getvalue().strip(),
            "workspace_id": selected_workspace,
        }

    def upload(
        self,
        workspace_id: str,
        filename: str,
        stream: Any,
        content_length: int,
    ) -> Dict[str, Any]:
        return self.uploads.save(workspace_id, filename, stream, content_length)

    def artifact(self, workspace_id: str, artifact_name: str) -> Dict[str, Any]:
        workspace = self.store.load(workspace_id)
        raw_path = (workspace.get("artifacts") or {}).get(artifact_name)
        if not raw_path:
            raise WebWorkbenchError(f"Workspace artifact 不存在：{artifact_name}")
        path = self._workspace_artifact_path(workspace_id, str(raw_path))
        if path is None or not path.is_file():
            raise WebWorkbenchError("该 artifact 不在 Workspace 可读取范围内。")
        if path.stat().st_size > MAX_ARTIFACT_BYTES:
            raise WebWorkbenchError("artifact 超过页面预览上限。")
        suffix = path.suffix.lower()
        if suffix == ".json":
            content: Any = json.loads(path.read_text(encoding="utf-8"))
            kind = "json"
        elif suffix == ".jsonl":
            content = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
            kind = "json"
        elif suffix in {".md", ".txt"}:
            content = path.read_text(encoding="utf-8")
            kind = "text"
        else:
            raise WebWorkbenchError("该 artifact 类型不支持页面预览。")
        return {"name": artifact_name, "path": str(raw_path), "kind": kind, "content": content}

    @staticmethod
    def _workspace_summary(workspace: Mapping[str, Any]) -> Dict[str, Any]:
        summary = workspace.get("summary") or {}
        return {
            "workspace_id": workspace.get("workspace_id"),
            "goal": workspace.get("goal"),
            "status": workspace.get("status"),
            "updated_at": workspace.get("updated_at"),
            "current_branch_id": workspace.get("current_branch_id"),
            "run_count": summary.get("run_count", 0),
            "evidence_count": summary.get("evidence_count", 0),
            "artifacts_count": len(workspace.get("artifacts") or {}),
        }

    def _workspace_artifact_path(self, workspace_id: str, raw_path: str) -> Optional[Path]:
        root = self.store.workspace_dir(workspace_id).resolve()
        path = Path(raw_path)
        resolved = (path if path.is_absolute() else root / path).resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            return None
        return resolved

    def _task_checkpoint(
        self, workspace_id: str, workspace: Mapping[str, Any]
    ) -> Optional[Dict[str, Any]]:
        latest = (workspace.get("artifacts") or {}).get("latest_simple_task")
        if latest:
            task_root = self._workspace_artifact_path(workspace_id, str(latest))
            if task_root and task_root.is_dir():
                plan = self._read_owned_json(
                    task_root / "orchestration-plan.json",
                    workspace_id,
                    ownership_optional=True,
                )
                state = self._read_owned_json(task_root / "orchestration-state.json", workspace_id)
                result = self._read_owned_json(task_root / "task-result.json", workspace_id)
                status = str(state.get("status") or result.get("status") or "unknown")
                if status in {"awaiting_input", "awaiting_approval"}:
                    return {
                        "kind": "simple",
                        "status": status,
                        "action": "approve" if status == "awaiting_approval" else "provide_input",
                        "request": str(plan.get("request") or ""),
                        "workflow_id": str(plan.get("workflow_id") or result.get("workflow_id") or ""),
                        "pending_requirements": list(state.get("pending_requirements") or []),
                        "checkpoint_id": state.get("resume_token"),
                        "updated_at": state.get("updated_at"),
                    }

        root = self.store.workspace_dir(workspace_id)
        plan_path = root / "orchestration-plan.json"
        state_path = root / "orchestration-state.json"
        if plan_path.is_file() and state_path.is_file():
            plan = self._read_owned_json(plan_path, workspace_id, ownership_optional=True)
            state = self._read_owned_json(state_path, workspace_id)
            status = str(state.get("status") or "unknown")
            if status in {"running", "partial", "failed"}:
                return {
                    "kind": "orchestration",
                    "status": status,
                    "action": "resume",
                    "request": str(plan.get("request") or ""),
                    "workflow_id": "ocean-research-orchestration",
                    "pending_requirements": [],
                    "checkpoint_id": None,
                    "updated_at": state.get("updated_at"),
                }
        return None

    @staticmethod
    def _read_owned_json(
        path: Path, workspace_id: str, *, ownership_optional: bool = False
    ) -> Dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise WebWorkbenchError(f"任务状态无法读取：{path.name}") from exc
        if not isinstance(value, dict):
            raise WebWorkbenchError(f"任务状态格式无效：{path.name}")
        owner = value.get("workspace_id")
        if not ownership_optional and owner != workspace_id:
            raise WebWorkbenchError(f"任务状态 ownership 无效：{path.name}")
        if ownership_optional and owner not in {None, workspace_id}:
            raise WebWorkbenchError(f"任务状态 ownership 无效：{path.name}")
        return value

    @staticmethod
    def _result_workspace_id(value: Any) -> Optional[str]:
        if not isinstance(value, Mapping):
            return None
        for key in ("result", "state", "plan"):
            nested = value.get(key)
            if isinstance(nested, Mapping):
                found = nested.get("workspace_id")
                if found:
                    return str(found)
                strategy = nested.get("workspace_strategy")
                if isinstance(strategy, Mapping) and strategy.get("workspace_id"):
                    return str(strategy["workspace_id"])
        return str(value["workspace_id"]) if value.get("workspace_id") else None


def build_handler(workbench: OceanGraphWebWorkbench, jobs: WebJobManager):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OceanGraphWorkbench/1.0"

        def do_GET(self) -> None:  # noqa: N802
            try:
                path = urlsplit(self.path)
                if path.path == "/api/sessions":
                    self._json(200, workbench.sessions.list())
                    return
                if path.path in {"/api/session", "/api/session-journal"}:
                    name = (parse_qs(path.query).get("name") or [""])[0]
                    if path.path == "/api/session":
                        self._json(200, workbench.sessions.detail(name))
                    else:
                        data = workbench.sessions.journal(name).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
                        self.end_headers()
                        self.wfile.write(data)
                    return
                if path.path == "/api/bootstrap":
                    self._json(200, workbench.bootstrap())
                    return
                if path.path == "/api/uploads":
                    query = parse_qs(path.query)
                    workspace_id = (query.get("workspace_id") or [""])[0]
                    self._json(200, {"uploads": workbench.uploads.list(workspace_id)})
                    return
                if path.path.startswith("/api/jobs/"):
                    job_id = unquote(path.path.removeprefix("/api/jobs/"))
                    self._json(200, jobs.get(job_id))
                    return
                if path.path.startswith("/api/workspaces/"):
                    workspace_id = unquote(path.path.removeprefix("/api/workspaces/"))
                    self._json(200, workbench.workspace(workspace_id))
                    return
                if path.path == "/api/artifact":
                    query = parse_qs(path.query)
                    workspace_id = (query.get("workspace_id") or [""])[0]
                    name = (query.get("name") or [""])[0]
                    self._json(200, workbench.artifact(workspace_id, name))
                    return
                if path.path.startswith("/api/views/"):
                    kind = unquote(path.path.removeprefix("/api/views/"))
                    query = parse_qs(path.query)
                    workspace_id = (query.get("workspace_id") or [""])[0]
                    self._json(200, workbench.research_view(workspace_id, kind))
                    return
                self._static(path.path)
            except (WebWorkbenchError, WebJobError, WebUploadError, ResearchViewError, ValueError, OSError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})

        def do_POST(self) -> None:  # noqa: N802
            try:
                path = urlsplit(self.path)
                if path.path in {"/api/sessions", "/api/session-jobs", "/api/session-delete"}:
                    origin = self.headers.get("Origin")
                    if origin and origin != "http://" + self.headers.get("Host", ""):
                        raise ValueError("Cross-origin Session writes are not allowed.")
                    if self.headers.get("Content-Type", "").split(";", 1)[0] != "application/json":
                        raise ValueError("Session writes require application/json.")
                    payload = self._body()
                    if path.path == "/api/sessions":
                        self._json(201, workbench.sessions.create(payload))
                    elif path.path == "/api/session-delete":
                        self._json(200, workbench.sessions.delete(payload))
                    else:
                        self._json(202, workbench.sessions.submit(jobs, payload))
                    return
                if path.path == "/api/uploads":
                    query = parse_qs(path.query)
                    workspace_id = (query.get("workspace_id") or [""])[0]
                    filename = (query.get("filename") or [""])[0]
                    length = self._content_length()
                    self._json(
                        201,
                        workbench.upload(workspace_id, filename, self.rfile, length),
                    )
                    return
                payload = self._body()
                if path.path == "/api/workspaces":
                    self._json(201, workbench.create_workspace(payload))
                    return
                if path.path == "/api/ask":
                    self._json(200, workbench.ask(payload))
                    return
                if path.path == "/api/jobs":
                    if "_channel" in payload:
                        raise ValueError("Use the Session message endpoint for Session tasks.")
                    self._json(202, jobs.submit(payload))
                    return
                self._json(404, {"error": "Not found"})
            except (WebWorkbenchError, WebJobError, WebUploadError, ResearchViewError, ValueError, OSError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _body(self) -> Dict[str, Any]:
            length = self._content_length()
            if length > MAX_BODY_BYTES:
                raise WebWorkbenchError("请求正文为空或过大。")
            value = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(value, dict):
                raise WebWorkbenchError("请求正文必须是 JSON object。")
            return value

        def _content_length(self) -> int:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as exc:
                raise WebWorkbenchError("Invalid Content-Length.") from exc
            if length <= 0:
                raise WebWorkbenchError("请求正文为空。")
            return length

        def _static(self, path: str) -> None:
            name = "index.html" if path in {"", "/"} else path.lstrip("/")
            if path in {"/chat", "/chat/"}:
                name = "chat.html"
            if name not in {"index.html", "app.js", "styles.css", "chat.html", "chat.js", "chat.css"}:
                self._json(404, {"error": "Not found"})
                return
            resource = resources.files("oceangraph").joinpath("web", name)
            data = resource.read_bytes()
            content_type = {
                ".html": "text/html; charset=utf-8",
                ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8",
            }[Path(name).suffix]
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(data)

        def _json(self, status: int, value: Any) -> None:
            data = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

    return Handler


class WorkbenchHTTPServer(ThreadingHTTPServer):
    def __init__(self, address: Any, handler: Any, jobs: WebJobManager):
        self.jobs = jobs
        self._jobs_closed = False
        super().__init__(address, handler)

    def server_close(self) -> None:
        super().server_close()
        if not self._jobs_closed:
            self.jobs.close()
            self._jobs_closed = True


def create_server(
    config: OceanGraphConfig, *, host: str = "127.0.0.1", port: int = 8765
) -> ThreadingHTTPServer:
    if not 0 <= int(port) <= 65535:
        raise WebWorkbenchError("port 必须在 0 到 65535 之间。")
    workbench = OceanGraphWebWorkbench(config)
    jobs = WebJobManager(workbench.execute_job)
    return WorkbenchHTTPServer((host, int(port)), build_handler(workbench, jobs), jobs)


def serve(
    config: OceanGraphConfig,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
    allow_remote: bool = False,
) -> None:
    if host not in {"127.0.0.1", "localhost", "::1"} and not allow_remote:
        raise WebWorkbenchError("非本机地址需要显式使用 --allow-remote。")
    server = create_server(config, host=host, port=port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}/"
    print(f"OceanGraph Workbench: {url}")
    print(f"OceanGraph Session Chat: {url}chat")
    print(f"Network policy: {config.network_policy}; source: {config.evidence_source}")
    print("Press Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nOceanGraph Workbench stopped.")
    finally:
        server.server_close()
