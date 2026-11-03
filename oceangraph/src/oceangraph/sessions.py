"""Named, persistent terminal sessions around the existing ask workflow.

Opening, local commands and closing never invoke a model. The caller supplies
the existing task runner; this module changes neither prompts nor routing.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import unicodedata
from uuid import uuid4

from .conversation import ConversationStore, _artifact, _write
from .workspace import WorkspaceStore
from .session_reports import console_lines, display_name, english, journal_views, view_path, write_journal


def session_name(value: str) -> str:
    name = unicodedata.normalize("NFC", value.strip())
    if not name or len(name) > 80 or name in {".", ".."} or any(ch in name for ch in "/\\") or not name.isprintable():
        raise ValueError("Session names must contain 1 to 80 printable characters and no path separators.")
    return name


class NamedSession:
    def __init__(self, store: WorkspaceStore, name: str):
        self.store = store
        self.name = session_name(name)
        identity = hashlib.sha256(self.name.encode("utf-8")).hexdigest()[:24]
        self.root = store.root / ".sessions" / identity
        self.path = self.root / "session.json"
        self.state = None

    @contextmanager
    def opened(self, *, workspace_id=None, workflow_mode=None, max_requests=None):
        if workflow_mode is not None and workflow_mode not in {"auto", "flash", "standard", "full"}:
            raise ValueError("Unknown workflow mode.")
        if max_requests is not None and max_requests < 0:
            raise ValueError("max_requests must be non-negative.")
        if workspace_id:
            self.store.load(workspace_id)
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / ".lock").open("a") as lock:
            try:
                import fcntl
            except ImportError:
                fcntl = None
            if fcntl:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise ValueError("This Session is already open in another terminal or browser task. Close it there or wait for the task to finish.") from exc
            try:
                self._load(workspace_id)
                if workflow_mode is not None:
                    self.state["settings"]["workflow_mode"] = workflow_mode
                if max_requests is not None:
                    self.state["settings"]["max_requests"] = max_requests
                self.save()
                yield self
            finally:
                if fcntl:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    def _load(self, workspace_id):
        if self.path.exists():
            state = json.loads(self.path.read_text(encoding="utf-8"))
            required = {"schema_version", "name", "workspace_id", "workspace_history", "created_at", "updated_at", "settings", "pending_inputs", "turns"}
            if not isinstance(state, dict) or set(state) != required or state.get("schema_version") != "1.0" or state.get("name") != self.name:
                raise ValueError("Session version or name mismatch. The original file was preserved.")
            settings = state["settings"]
            if (not isinstance(settings, dict) or set(settings) != {"workflow_mode", "max_requests"}
                    or settings["workflow_mode"] not in {"auto", "flash", "standard", "full"}
                    or settings["max_requests"] is not None and (type(settings["max_requests"]) is not int or settings["max_requests"] < 0)
                    or state["workspace_id"] is not None and not isinstance(state["workspace_id"], str)
                    or any(not isinstance(state[key], list) or any(not isinstance(item, str) for item in state[key])
                           for key in ("workspace_history", "pending_inputs", "turns"))):
                raise ValueError("Session state is invalid. The original file was preserved.")
            if workspace_id and state.get("workspace_id") not in {None, workspace_id}:
                raise ValueError("This Session is bound to another Workspace; use a different Session name.")
            self.state = state
            if self.state["workspace_id"]:
                self.store.load(self.state["workspace_id"])
            elif workspace_id:
                self.bind(workspace_id)
        else:
            now = datetime.now(timezone.utc).isoformat()
            self.state = {"schema_version": "1.0", "name": self.name, "workspace_id": workspace_id,
                          "workspace_history": [workspace_id] if workspace_id else [], "created_at": now, "updated_at": now,
                          "settings": {"workflow_mode": "auto", "max_requests": None}, "pending_inputs": [], "turns": []}

    def save(self):
        self.state["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write(self.path, self.state)

    def delete(self):
        """Atomically move only this Session to local trash under its writer lock."""
        if not self.path.is_file():
            raise ValueError("Session not found. Nothing was deleted.")
        with self.opened():
            workspace_id = self.state["workspace_id"]
            trash = self.root.parent / ".trash"
            trash.mkdir(exist_ok=True)
            target = trash / (self.root.name + "-" + uuid4().hex)
            # Rename preserves the held lock inode and all history together. No research
            # Workspace or external attachment is removed, even if shared with another Session.
            self.root.rename(target)
        self.state = None
        return {"deleted": True, "name": self.name, "workspace_id": workspace_id,
                "research_files_kept": True}

    def bind(self, workspace_id):
        self.store.load(workspace_id)
        self.state["workspace_id"] = workspace_id
        if workspace_id not in self.state["workspace_history"]:
            self.state["workspace_history"].append(workspace_id)
        self.save()

    def ensure_workspace(self, question):
        if not self.state["workspace_id"]:
            self.bind(self.store.create(goal=question).name)
        self.store.load(self.state["workspace_id"])
        return self.state["workspace_id"]

    def append(self, question, payload, exit_code, error=None):
        turn_id = "ST-" + uuid4().hex
        path = self.root / "turns" / f"{turn_id}.json"
        record = {"schema_version": "1.0", "turn_id": turn_id, "question": question,
                  "created_at": datetime.now(timezone.utc).isoformat(), "workspace_id": self.state["workspace_id"],
                  "payload": payload, "exit_code": exit_code, "error": error}
        _write(path, record)
        self.state["turns"].append(turn_id)
        self.save()
        return record

    def latest(self):
        if not self.state["turns"]:
            return None
        return self.turn(self.state["turns"][-1])

    def turn(self, turn_id):
        if not turn_id.startswith("ST-") or any(ch not in "ST-0123456789abcdef" for ch in turn_id):
            raise ValueError("Invalid Session turn ID.")
        return json.loads((self.root / "turns" / f"{turn_id}.json").read_text(encoding="utf-8"))


HELP = """Enter a research question and press Return. Reopen the same name to continue.
/status          Show the Session, Workspace and requested search ceiling
/history         Show the last 10 questions in English
/papers          List the current papers
/report          Show the concise answer and HTML journal link
/html            Show the updated HTML journal link
/budget N        Set the per-question retrieval ceiling; workflow caps still apply
/mode MODE       Choose auto, flash, standard or full
/attach PATH     Attach a local file to the next question
/approve ID      Approve a pending checkpoint
/help            Show this help
/exit            Save and exit; Ctrl-D also exits
Each answer includes its evidence summary and an updated HTML journal."""


class SessionConsole:
    def __init__(self, session: NamedSession, runner, *, emit=print, presenter=None):
        self.session, self.runner, self.emit = session, runner, emit
        self.presenter = presenter
        self.report = write_journal(session)

    def send(self, question, *, approve=None):
        workspace_id = self.session.ensure_workspace(question)
        inputs = [] if approve else list(self.session.state["pending_inputs"])
        if not approve:
            self.session.state["pending_inputs"] = []
            self.session.save()
        try:
            payload, code, error = self.runner(question, workspace_id, dict(self.session.state["settings"]), inputs, approve)
        except KeyboardInterrupt:
            self.session.append(question, {}, 130, "The task was interrupted. No automatic retry was made.")
            self.report = write_journal(self.session)
            raise
        returned_id = (payload.get("result") or {}).get("workspace_id")
        if returned_id and returned_id != workspace_id:
            self.session.bind(returned_id)
        record = self.session.append(question, payload, code, error)
        try:
            if self.presenter is not None:
                view = journal_views(self.session)[-1]
                self.presenter.enrich(self.session, record, view)
        finally:
            self.report = write_journal(self.session)
        payload["session_report"] = self.report
        latest = journal_views(self.session)[-1]
        payload["session_report"].update(
            summary_json=str(view_path(self.session, record["turn_id"]).resolve()),
            presentation_status=latest.get("presentation_status", "not_called"),
            presentation_model_calls=latest.get("presentation_model_calls", 0),
        )
        return payload, code, error

    def _artifact_values(self, payload):
        result = payload.get("result") or {}
        workspace_id = result.get("workspace_id") or self.session.state["workspace_id"]
        if not workspace_id:
            return []
        root = self.session.store.workspace_dir(workspace_id)
        values = []
        for raw in result.get("artifacts", []):
            path = _artifact(root, raw)
            if path:
                values.append(path)
        return values

    def display(self, payload, code, error):
        views = journal_views(self.session)
        if views:
            for line in console_lines(views[-1]):
                self.emit(line)
        elif error:
            self.emit("This turn did not complete: " + english(error, "See the saved diagnostic."))
        else:
            self.emit("No research results are available yet.")
        self.emit("HTML journal: " + Path(self.report["html"]).as_uri())

    def command(self, text):
        words = shlex.split(text)
        command, args = words[0].lower(), words[1:]
        if command in {"/exit", "/quit"}:
            return False
        if command == "/help" and not args:
            self.emit(HELP)
        elif command == "/status" and not args:
            settings = self.session.state["settings"]
            self.emit(f"Session: {display_name(self.session)}\nWorkspace: {self.session.state['workspace_id'] or 'created after the first question'}\n"
                      f"Saved questions: {len(self.session.state['turns'])}\nMode: {settings['workflow_mode']}\n"
                      f"Requested search ceiling: {settings['max_requests'] if settings['max_requests'] is not None else 'workflow default'}")
            self.emit("Workflow modes may impose a lower retrieval ceiling.")
            self.emit("HTML journal: " + Path(self.report["html"]).as_uri())
        elif command == "/history" and not args:
            turns = self.session.state["turns"]
            if not turns:
                self.emit("No questions have been asked yet.")
            for index, view in list(enumerate(journal_views(self.session), 1))[-10:]:
                self.emit(f"{index}. {view['question']}")
        elif command == "/papers" and not args:
            wid = self.session.state["workspace_id"]
            docs = ConversationStore(self.session.store, wid).load()["active"]["documents"] if wid else []
            if not docs:
                self.emit("No papers are available yet.")
            for number, doc in enumerate(docs, 1):
                self.emit(f"{number}. {english(doc['title'], 'Source title unavailable in English')}\n   {english(doc['doi_or_url'])}")
        elif command == "/report" and not args:
            self.display({}, 0, None)
        elif command == "/html" and not args:
            self.report = write_journal(self.session)
            self.emit("HTML journal: " + Path(self.report["html"]).as_uri())
        elif command == "/budget" and len(args) == 1:
            limit = int(args[0])
            if limit < 0:
                raise ValueError("The retrieval ceiling cannot be negative.")
            self.session.state["settings"]["max_requests"] = limit
            self.session.save()
            self.emit(f"Requested retrieval ceiling: {limit} per question. Workflow caps still apply; this does not limit model calls.")
        elif command == "/mode" and len(args) == 1 and args[0] in {"auto", "flash", "standard", "full"}:
            self.session.state["settings"]["workflow_mode"] = args[0]
            self.session.save()
            self.emit("Research mode: " + args[0])
        elif command == "/attach" and len(args) == 1:
            path = Path(args[0]).expanduser().resolve()
            if not path.exists():
                raise ValueError("File or directory does not exist: " + path.as_uri())
            if str(path) not in self.session.state["pending_inputs"]:
                self.session.state["pending_inputs"].append(str(path))
            self.session.save()
            self.emit("Attached to the next question: " + path.as_uri())
        elif command == "/approve" and len(args) == 1:
            if not self.session.state["workspace_id"]:
                raise ValueError("Submit a research task first.")
            self.display(*self.send("Approve the analysis plan.", approve=args[0]))
        else:
            self.emit("Invalid command or arguments. Enter /help for help.")
        return True

    def interact(self, read=None):
        read = read or input
        self.emit(f"OceanGraph Session: {display_name(self.session)}")
        self.emit("Enter a research question. Use /exit to save and exit, or /help for help.")
        self.emit("HTML journal: " + Path(self.report["html"]).as_uri())
        while True:
            try:
                text = read(f"[{display_name(self.session)}] > ").strip()
            except (EOFError, KeyboardInterrupt):
                self.emit("Session saved.")
                return 0
            if not text:
                continue
            if text.lower() in {"exit", "quit"} or text == "退出":
                self.emit("Session saved.")
                return 0
            try:
                if text.startswith("/"):
                    if not self.command(text):
                        self.emit("Session saved.")
                        return 0
                else:
                    self.display(*self.send(text))
            except KeyboardInterrupt:
                self.emit("This turn was interrupted. The Session is saved; reopen the same name to continue.")
                return 130
            except (ValueError, FileNotFoundError) as exc:
                self.emit("Unable to complete: " + english(exc, "See the saved diagnostic for details."))
