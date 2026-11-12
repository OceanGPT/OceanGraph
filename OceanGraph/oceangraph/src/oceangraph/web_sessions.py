"""Browser adapter for the persistent Session engine; no second conversation store."""
from __future__ import annotations

import argparse
import json
import threading
from urllib.parse import urlencode

from .session_reports import build_view, display_name, english, render_html, view_path
from .sessions import NamedSession


class WebSessions:
    def __init__(self, config, store, execution_lock):
        self.config, self.store, self.execution_lock = config, store, execution_lock
        self._lock = threading.Lock()
        self._active = {}

    def _read(self, name):
        session = NamedSession(self.store, name)
        if not session.path.is_file():
            raise ValueError("Session not found. Create it first.")
        session._load(None)  # Read-only: do not acquire a writer lock or update timestamps.
        return session

    def _summary(self, session):
        state = session.state
        with self._lock:
            active = self._active.get(session.name)
        return {"name": session.name, "display_name": display_name(session),
                "workspace_id": state["workspace_id"], "settings": dict(state["settings"]),
                "turn_count": len(state["turns"]), "updated_at": state["updated_at"],
                "active_job_id": active, "journal_url": "/api/session-journal?" + urlencode({"name": session.name})}

    def list(self):
        sessions = []
        for path in (self.store.root / ".sessions").glob("*/session.json"):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
                session = self._read(state["name"])
                if session.path.resolve() == path.resolve():
                    sessions.append(self._summary(session))
            except (OSError, ValueError, KeyError, TypeError):
                continue  # One damaged legacy Session should not hide the others.
        return {"sessions": sorted(sessions, key=lambda s: s["updated_at"], reverse=True),
                "api_configured": self.config.has_api_key, "model_configured": self.config.can_call_llm,
                "offline": self.config.offline}

    @staticmethod
    def _settings(payload):
        mode, budget = payload.get("workflow_mode"), payload.get("max_requests")
        if mode is not None and (not isinstance(mode, str) or mode not in {"auto", "flash", "standard", "full"}):
            raise ValueError("Unknown workflow mode.")
        if budget is not None and (type(budget) is not int or not 0 <= budget <= 20):
            raise ValueError("The retrieval budget must be an integer between 0 and 20.")
        return mode, budget

    def create(self, payload):
        name = payload.get("name")
        if not isinstance(name, str):
            raise ValueError("A Session name must be a string.")
        session = NamedSession(self.store, name)
        mode, budget = self._settings(payload)
        if not session.path.exists():
            mode = mode or "standard"
            budget = 3 if budget is None else budget
        with self._lock:
            if session.name in self._active:
                raise ValueError("This Session has a pending task. Wait for it to finish.")
        with session.opened(workflow_mode=mode, max_requests=budget):
            pass
        return self.detail(session.name)

    def detail(self, name):
        session = self._read(name)
        views = []
        for turn_id in session.state["turns"]:
            path = view_path(session, turn_id)
            if path.is_file():
                view = json.loads(path.read_text(encoding="utf-8"))
            else:
                previous = next((v for v in reversed(views) if v["mode"] != "history"), None)
                view = build_view(session, session.turn(turn_id), previous)
            # Expose the presentation, never the raw request, task payload or model audit.
            allowed = {"turn_id", "created_at", "question", "mode", "workflow", "status", "acceptance",
                       "verdict", "conclusion", "answer", "evidence", "limitations", "next_question",
                       "budget", "presentation_model_calls", "presentation_status", "reused_documents"}
            allowed.add("presentation_limitations")
            views.append({k: v for k, v in view.items() if k in allowed})
        return {**self._summary(session), "turns": views}

    def delete(self, payload):
        if payload.get("confirmed") is not True:
            raise ValueError("Confirm before deleting a Session.")
        name = payload.get("name")
        if not isinstance(name, str):
            raise ValueError("A Session name must be a string.")
        session = self._read(name)
        with self._lock:
            if session.name in self._active:
                raise ValueError("This Session has a pending task. Wait before deleting it.")
            return session.delete()

    def journal(self, name):
        detail = self.detail(name)
        return render_html(detail["display_name"], detail["turns"])

    def submit(self, jobs, payload):
        if payload.get("confirmed") is not True:
            raise ValueError("Sending a message requires explicit confirmation.")
        session = self._read(str(payload.get("name") or ""))
        question = payload.get("request")
        if not isinstance(question, str) or not question.strip() or len(question) > 20_000:
            raise ValueError("Enter a question of 1 to 20,000 characters.")
        # Only whitelisted inputs reach the task runner; browser clients cannot supply paths or keys.
        task = {"action": "execute", "confirmed": True, "_channel": "session",
                "name": session.name, "request": question.strip(),
                "workspace_id": session.state["workspace_id"]}
        with self._lock:
            if session.name in self._active:
                raise ValueError("This Session already has a pending task. It was not sent again.")
            # Probe the exact same lock used by the terminal before reserving the task.
            with session.opened():
                pass
            job = jobs.submit(task)
            self._active[session.name] = job["job_id"]
        return {"job_id": job["job_id"], "status": job["status"]}

    def execute(self, payload):
        from .cli import make_session_console
        session = NamedSession(self.store, payload["name"])
        try:
            with self.execution_lock, session.opened():
                console = make_session_console(argparse.Namespace(), self.config, session, emit=lambda _: None)
                _, code, error = console.send(payload["request"])
            return {"workspace_id": session.state["workspace_id"], "exit_code": code,
                    "ok": code == 0, "error": english(error, "The task failed. Review the saved response before retrying.") if error else None,
                    "status": "completed" if code == 0 else "partial", "session": self.detail(session.name)}
        finally:
            with self._lock:
                self._active.pop(session.name, None)
