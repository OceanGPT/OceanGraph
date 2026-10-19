from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional
from uuid import uuid4


WORKSPACE_SCHEMA_VERSION = "1.0"
EVIDENCE_LEDGER_SCHEMA_VERSION = "1.0"
WORKSPACE_EXPORT_SCHEMA_VERSION = "1.0"
MAIN_BRANCH = "main"
EVIDENCE_STATES = {"unreviewed", "pinned", "rejected"}
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class WorkspaceError(ValueError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def new_workspace_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"WS-{stamp}-{uuid4().hex[:8]}"


def stable_evidence_id(item: Mapping[str, Any]) -> str:
    provenance = item.get("provenance")
    provenance = provenance if isinstance(provenance, Mapping) else {}
    paper = item.get("paper")
    paper = paper if isinstance(paper, Mapping) else {}
    news = item.get("news")
    news = news if isinstance(news, Mapping) else {}
    raw = item.get("raw")
    raw = raw if isinstance(raw, Mapping) else {}
    raw_id = str(
        provenance.get("raw_id")
        or paper.get("section_id")
        or paper.get("paper_id")
        or news.get("article_id")
        or news.get("event_id")
        or raw.get("id")
        or item.get("url")
        or ""
    ).strip()
    identity = {
        "provider": str(provenance.get("provider") or ""),
        "source": str(item.get("source") or ""),
        "raw_id": raw_id,
        "title": "" if raw_id else str(item.get("title") or ""),
        "summary": "" if raw_id else str(item.get("summary") or ""),
    }
    payload = json.dumps(
        identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]
    return f"E-{digest}"


class WorkspaceStore:
    def __init__(self, root: Path):
        self.root = Path(root)

    def create(
        self,
        *,
        goal: str,
        constraints: Optional[Mapping[str, Any]] = None,
        open_questions: Optional[Iterable[str]] = None,
        workspace_id: Optional[str] = None,
    ) -> Path:
        goal = str(goal).strip()
        if not goal:
            raise WorkspaceError("Workspace goal must not be empty.")
        workspace_id = workspace_id or new_workspace_id()
        _validate_identifier(workspace_id, label="workspace ID")
        workspace_dir = self.root / workspace_id
        if workspace_dir.exists():
            raise WorkspaceError(f"Workspace already exists: {workspace_id}")
        workspace_dir.mkdir(parents=True, exist_ok=False)
        now = utc_now_iso()
        initial_constraints = _normalized_mapping(constraints or {})
        workspace = {
            "schema_version": WORKSPACE_SCHEMA_VERSION,
            "workspace_id": workspace_id,
            "goal": goal,
            "status": "active",
            "created_at": now,
            "updated_at": now,
            "current_branch_id": MAIN_BRANCH,
            "branches": {
                MAIN_BRANCH: {
                    "branch_id": MAIN_BRANCH,
                    "parent_branch_id": None,
                    "created_from_run_id": None,
                    "created_at": now,
                    "head_run_id": None,
                    "constraints": initial_constraints,
                }
            },
            "runs": [],
            "summary": {
                "run_count": 0,
                "evidence_count": 0,
                "pinned_count": 0,
                "rejected_count": 0,
                "annotation_count": 0,
            },
            "artifacts": {
                "events": "events.jsonl",
                "queries": "queries.jsonl",
                "evidence_ledger": "evidence-ledger.json",
                "open_questions": "open-questions.json",
                "claims": "claims.jsonl",
                "claim_evidence_links": "claim-evidence-links.jsonl",
                "graph_nodes": "graph-nodes.jsonl",
                "graph_edges": "graph-edges.jsonl",
            },
        }
        ledger = {
            "schema_version": EVIDENCE_LEDGER_SCHEMA_VERSION,
            "workspace_id": workspace_id,
            "updated_at": now,
            "items": {},
        }
        questions = {
            "schema_version": "1.0",
            "workspace_id": workspace_id,
            "updated_at": now,
            "items": [
                {
                    "question_id": f"Q-{index:04d}",
                    "text": question,
                    "status": "open",
                    "created_at": now,
                }
                for index, question in enumerate(
                    _nonempty_strings(open_questions or []), start=1
                )
            ],
        }
        _write_json(workspace_dir / "workspace.json", workspace)
        _write_json(workspace_dir / "evidence-ledger.json", ledger)
        _write_json(workspace_dir / "open-questions.json", questions)
        (workspace_dir / "queries.jsonl").write_text("", encoding="utf-8")
        (workspace_dir / "events.jsonl").write_text("", encoding="utf-8")
        (workspace_dir / "claims.jsonl").write_text("", encoding="utf-8")
        (workspace_dir / "claim-evidence-links.jsonl").write_text("", encoding="utf-8")
        (workspace_dir / "graph-nodes.jsonl").write_text("", encoding="utf-8")
        (workspace_dir / "graph-edges.jsonl").write_text("", encoding="utf-8")
        self._append_event(
            workspace_dir,
            "workspace_created",
            {
                "goal": goal,
                "branch_id": MAIN_BRANCH,
                "constraints": initial_constraints,
            },
        )
        return workspace_dir

    def list(self) -> List[Dict[str, Any]]:
        if not self.root.exists():
            return []
        workspaces: List[Dict[str, Any]] = []
        for child in self.root.iterdir():
            if not child.is_dir() or not (child / "workspace.json").exists():
                continue
            workspace = self.load(child.name)
            workspace["_path"] = str(child)
            workspaces.append(workspace)
        return sorted(
            workspaces,
            key=lambda value: str(value.get("updated_at") or ""),
            reverse=True,
        )

    def load(self, workspace_id: str) -> Dict[str, Any]:
        workspace_dir = self._workspace_dir(workspace_id)
        workspace = _read_json(workspace_dir / "workspace.json")
        self._validate_workspace(workspace, workspace_id)
        self.read_events(workspace_id)
        self.read_queries(workspace_id)
        self.read_evidence_ledger(workspace_id)
        return workspace

    def read_events(self, workspace_id: str) -> List[Dict[str, Any]]:
        return _read_jsonl(self._workspace_dir(workspace_id) / "events.jsonl")

    def read_queries(self, workspace_id: str) -> List[Dict[str, Any]]:
        return _read_jsonl(self._workspace_dir(workspace_id) / "queries.jsonl")

    def read_evidence_ledger(self, workspace_id: str) -> Dict[str, Any]:
        ledger = _read_json(
            self._workspace_dir(workspace_id) / "evidence-ledger.json"
        )
        if ledger.get("workspace_id") != workspace_id:
            raise WorkspaceError(
                f"Evidence ledger workspace mismatch: expected {workspace_id}."
            )
        if not isinstance(ledger.get("items"), dict):
            raise WorkspaceError("Evidence ledger items must be an object.")
        for evidence_id, item in ledger["items"].items():
            if not isinstance(item, dict) or item.get("evidence_id") != evidence_id:
                raise WorkspaceError(f"Invalid evidence ledger entry: {evidence_id}")
            if item.get("state") not in EVIDENCE_STATES:
                raise WorkspaceError(
                    f"Invalid evidence state for {evidence_id}: {item.get('state')}"
                )
        return ledger

    def workspace_dir(self, workspace_id: str) -> Path:
        return self._workspace_dir(workspace_id)

    def append_event(
        self, workspace_id: str, event_type: str, data: Mapping[str, Any]
    ) -> None:
        self.load(workspace_id)
        self._append_event(self._workspace_dir(workspace_id), event_type, data)

    def register_artifacts(
        self, workspace_id: str, artifacts: Mapping[str, str]
    ) -> Dict[str, Any]:
        workspace = self.load(workspace_id)
        workspace_artifacts = workspace.setdefault("artifacts", {})
        for key, value in artifacts.items():
            key = str(key).strip()
            value = str(value).strip()
            if not key or not value:
                raise WorkspaceError("Workspace artifact names and paths must not be empty.")
            workspace_artifacts[key] = value
        workspace["updated_at"] = utc_now_iso()
        _write_json(self._workspace_dir(workspace_id) / "workspace.json", workspace)
        return workspace

    def prepare_run(
        self,
        workspace_id: str,
        *,
        branch_id: Optional[str] = None,
        new_branch: Optional[str] = None,
        parent_run_id: Optional[str] = None,
        constraint_updates: Optional[Mapping[str, Any]] = None,
        trigger: str = "user_followup",
    ) -> Dict[str, Any]:
        workspace = self.load(workspace_id)
        workspace_dir = self._workspace_dir(workspace_id)
        if workspace.get("status") != "active":
            raise WorkspaceError(
                f"Workspace is {workspace.get('status')}; resume it before continuing."
            )
        if branch_id and new_branch:
            raise WorkspaceError("Use either --branch or --new-branch, not both.")
        source_branch_id = branch_id or str(workspace["current_branch_id"])
        if source_branch_id not in workspace["branches"]:
            raise WorkspaceError(f"Workspace branch not found: {source_branch_id}")
        selected_branch_id = source_branch_id
        if new_branch:
            selected_branch_id = _normalize_branch_id(new_branch)
            if selected_branch_id in workspace["branches"]:
                raise WorkspaceError(
                    f"Workspace branch already exists: {selected_branch_id}"
                )
            source_branch = workspace["branches"][source_branch_id]
            branch_parent = parent_run_id or source_branch.get("head_run_id")
            self._validate_parent(workspace, branch_parent)
            now = utc_now_iso()
            workspace["branches"][selected_branch_id] = {
                "branch_id": selected_branch_id,
                "parent_branch_id": source_branch_id,
                "created_from_run_id": branch_parent,
                "created_at": now,
                "head_run_id": branch_parent,
                "constraints": deepcopy(source_branch.get("constraints") or {}),
            }
            workspace["current_branch_id"] = selected_branch_id
            workspace["updated_at"] = now
            _write_json(workspace_dir / "workspace.json", workspace)
            self._append_event(
                workspace_dir,
                "branch_created",
                {
                    "branch_id": selected_branch_id,
                    "parent_branch_id": source_branch_id,
                    "created_from_run_id": branch_parent,
                },
            )
        branch = workspace["branches"][selected_branch_id]
        if (
            not new_branch
            and parent_run_id
            and branch.get("head_run_id")
            and parent_run_id != branch.get("head_run_id")
        ):
            raise WorkspaceError(
                "Parent run does not match the branch head; use --new-branch to fork."
            )
        parent_run_id = parent_run_id or branch.get("head_run_id")
        self._validate_parent(workspace, parent_run_id)
        updates = _normalized_mapping(constraint_updates or {})
        effective_constraints = deepcopy(branch.get("constraints") or {})
        effective_constraints.update(updates)
        return {
            "workspace_id": workspace_id,
            "parent_run_id": parent_run_id,
            "branch_id": selected_branch_id,
            "trigger": str(trigger or "user_followup"),
            "inherited_constraints": effective_constraints,
            "constraint_updates": updates,
        }

    def set_status(self, workspace_id: str, status: str) -> Dict[str, Any]:
        if status not in {"active", "paused"}:
            raise WorkspaceError(f"Unsupported workspace status: {status}")
        workspace = self.load(workspace_id)
        workspace_dir = self._workspace_dir(workspace_id)
        previous_status = str(workspace.get("status") or "active")
        if previous_status == status:
            return workspace
        workspace["status"] = status
        workspace["updated_at"] = utc_now_iso()
        _write_json(workspace_dir / "workspace.json", workspace)
        self._append_event(
            workspace_dir,
            "workspace_status_changed",
            {"previous_status": previous_status, "status": status},
        )
        return workspace

    def record_run(self, workspace_id: str, run_dir: Path) -> None:
        workspace = self.load(workspace_id)
        workspace_dir = self._workspace_dir(workspace_id)
        run_dir = Path(run_dir)
        metadata = _read_json(run_dir / "metadata.json")
        evidence = _read_json(run_dir / "evidence.json")
        run_id = str(metadata.get("run_id") or run_dir.name)
        if metadata.get("workspace_id") != workspace_id:
            raise WorkspaceError(
                f"Run {run_id} is not linked to workspace {workspace_id}."
            )
        if any(run.get("run_id") == run_id for run in workspace["runs"]):
            raise WorkspaceError(f"Run already recorded in workspace: {run_id}")
        branch_id = str(metadata.get("branch_id") or MAIN_BRANCH)
        if branch_id not in workspace["branches"]:
            raise WorkspaceError(f"Workspace branch not found: {branch_id}")
        parent_run_id = metadata.get("parent_run_id")
        self._validate_parent(workspace, parent_run_id)
        now = utc_now_iso()
        workspace["runs"].append(
            {
                "run_id": run_id,
                "parent_run_id": parent_run_id,
                "branch_id": branch_id,
                "query": str(metadata.get("query") or ""),
                "command": str(metadata.get("command") or ""),
                "status": str(metadata.get("status") or "unknown"),
                "created_at": metadata.get("created_at"),
                "run_dir": str(run_dir.resolve()),
                "plan_id": metadata.get("plan_id"),
                "action_id": metadata.get("action_id"),
            }
        )
        branch = workspace["branches"][branch_id]
        branch["head_run_id"] = run_id
        branch["constraints"] = deepcopy(
            metadata.get("inherited_constraints") or branch.get("constraints") or {}
        )
        workspace["current_branch_id"] = branch_id
        workspace["updated_at"] = now

        ledger = self.read_evidence_ledger(workspace_id)
        for item in evidence.get("items", []):
            if not isinstance(item, Mapping):
                continue
            evidence_id = stable_evidence_id(item)
            entry = ledger["items"].setdefault(
                evidence_id,
                _new_ledger_entry(evidence_id, item, now),
            )
            occurrence = {
                "run_id": run_id,
                "rank": item.get("rank"),
                "source": item.get("source"),
            }
            if occurrence not in entry["occurrences"]:
                entry["occurrences"].append(occurrence)
            entry["last_seen_at"] = now
        ledger["updated_at"] = now
        _refresh_summary(workspace, ledger)

        query_record = {
            "query_id": f"QRY-{uuid4().hex[:12]}",
            "workspace_id": workspace_id,
            "run_id": run_id,
            "parent_run_id": parent_run_id,
            "branch_id": branch_id,
            "query": metadata.get("query"),
            "command": metadata.get("command"),
            "trigger": metadata.get("trigger"),
            "constraints": deepcopy(metadata.get("inherited_constraints") or {}),
            "status": metadata.get("status"),
            "created_at": metadata.get("created_at") or now,
            "plan_id": metadata.get("plan_id"),
            "action_id": metadata.get("action_id"),
        }
        _write_json(workspace_dir / "workspace.json", workspace)
        _write_json(workspace_dir / "evidence-ledger.json", ledger)
        _append_jsonl(workspace_dir / "queries.jsonl", query_record)
        self._append_event(
            workspace_dir,
            "run_recorded",
            {
                "run_id": run_id,
                "parent_run_id": parent_run_id,
                "branch_id": branch_id,
                "status": metadata.get("status"),
                "evidence_count": len(evidence.get("items", [])),
            },
        )
        self._append_run_audit_event(workspace_dir, metadata)

    def set_evidence_state(
        self,
        workspace_id: str,
        evidence_id: str,
        *,
        state: str,
        note: str = "",
    ) -> Dict[str, Any]:
        if state not in EVIDENCE_STATES:
            raise WorkspaceError(f"Unsupported evidence state: {state}")
        workspace = self.load(workspace_id)
        workspace_dir = self._workspace_dir(workspace_id)
        ledger = self.read_evidence_ledger(workspace_id)
        try:
            entry = ledger["items"][evidence_id]
        except KeyError as exc:
            raise WorkspaceError(f"Evidence not found in workspace: {evidence_id}") from exc
        now = utc_now_iso()
        previous_state = entry.get("state", "unreviewed")
        entry["state"] = state
        entry["state_updated_at"] = now
        if note.strip():
            entry["annotations"].append(
                {
                    "annotation_id": f"ANN-{uuid4().hex[:12]}",
                    "text": note.strip(),
                    "created_at": now,
                    "action": state,
                }
            )
        ledger["updated_at"] = now
        workspace["updated_at"] = now
        _refresh_summary(workspace, ledger)
        _write_json(workspace_dir / "evidence-ledger.json", ledger)
        _write_json(workspace_dir / "workspace.json", workspace)
        self._append_event(
            workspace_dir,
            "evidence_state_changed",
            {
                "evidence_id": evidence_id,
                "previous_state": previous_state,
                "state": state,
                "note": note.strip(),
            },
        )
        return deepcopy(entry)

    def annotate_evidence(
        self, workspace_id: str, evidence_id: str, *, note: str
    ) -> Dict[str, Any]:
        note = note.strip()
        if not note:
            raise WorkspaceError("Annotation text must not be empty.")
        workspace = self.load(workspace_id)
        workspace_dir = self._workspace_dir(workspace_id)
        ledger = self.read_evidence_ledger(workspace_id)
        try:
            entry = ledger["items"][evidence_id]
        except KeyError as exc:
            raise WorkspaceError(f"Evidence not found in workspace: {evidence_id}") from exc
        now = utc_now_iso()
        annotation = {
            "annotation_id": f"ANN-{uuid4().hex[:12]}",
            "text": note,
            "created_at": now,
            "action": "annotate",
        }
        entry["annotations"].append(annotation)
        ledger["updated_at"] = now
        workspace["updated_at"] = now
        _refresh_summary(workspace, ledger)
        _write_json(workspace_dir / "evidence-ledger.json", ledger)
        _write_json(workspace_dir / "workspace.json", workspace)
        self._append_event(
            workspace_dir,
            "evidence_annotated",
            {"evidence_id": evidence_id, "annotation_id": annotation["annotation_id"]},
        )
        return deepcopy(entry)

    def export(self, workspace_id: str, output_path: Path) -> Path:
        output_path = Path(output_path)
        if output_path.exists():
            raise WorkspaceError(f"Refusing to overwrite existing export: {output_path}")
        workspace = self.load(workspace_id)
        bundle = {
            "schema_version": WORKSPACE_EXPORT_SCHEMA_VERSION,
            "exported_at": utc_now_iso(),
            "workspace": workspace,
            "events": self.read_events(workspace_id),
            "queries": self.read_queries(workspace_id),
            "evidence_ledger": self.read_evidence_ledger(workspace_id),
            "open_questions": _read_json(
                self._workspace_dir(workspace_id) / "open-questions.json"
            ),
        }
        for key, filename in (
            ("research_plan", "research-plan.json"),
            ("followup_queries", "followup-queries.json"),
            ("workflow_profile", "workflow-profile.json"),
            ("retrieval_checkpoint", "retrieval-checkpoint.json"),
            ("coverage", "coverage.json"),
        ):
            artifact_path = self._workspace_dir(workspace_id) / filename
            if artifact_path.exists():
                bundle[key] = _read_json(artifact_path)
        retrieval_trace_path = self._workspace_dir(workspace_id) / "retrieval-trace.jsonl"
        if retrieval_trace_path.exists():
            bundle["retrieval_trace"] = _read_jsonl(retrieval_trace_path)
        for key, filename in (
            ("claims", "claims.jsonl"),
            ("claim_evidence_links", "claim-evidence-links.jsonl"),
            ("graph_nodes", "graph-nodes.jsonl"),
            ("graph_edges", "graph-edges.jsonl"),
        ):
            artifact_path = self._workspace_dir(workspace_id) / filename
            bundle[key] = _read_jsonl(artifact_path) if artifact_path.exists() else []
        output_path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(output_path, bundle)
        self._append_event(
            self._workspace_dir(workspace_id),
            "workspace_exported",
            {"output": str(output_path.resolve())},
        )
        return output_path

    def _workspace_dir(self, workspace_id: str) -> Path:
        _validate_identifier(workspace_id, label="workspace ID")
        workspace_dir = self.root / workspace_id
        if not workspace_dir.exists():
            raise FileNotFoundError(f"Workspace not found: {workspace_id}")
        return workspace_dir

    def _validate_workspace(
        self, workspace: Mapping[str, Any], expected_workspace_id: str
    ) -> None:
        if workspace.get("schema_version") != WORKSPACE_SCHEMA_VERSION:
            raise WorkspaceError(
                f"Unsupported workspace schema: {workspace.get('schema_version')!r}."
            )
        if workspace.get("workspace_id") != expected_workspace_id:
            raise WorkspaceError(
                f"Workspace ID mismatch: expected {expected_workspace_id}."
            )
        if not isinstance(workspace.get("runs"), list):
            raise WorkspaceError("Workspace runs must be an array.")
        branches = workspace.get("branches")
        if not isinstance(branches, dict) or not branches:
            raise WorkspaceError("Workspace branches must be a non-empty object.")
        run_id_list = [
            str(run.get("run_id"))
            for run in workspace["runs"]
            if isinstance(run, Mapping) and run.get("run_id")
        ]
        if len(run_id_list) != len(workspace["runs"]):
            raise WorkspaceError("Every workspace run must be an object with run_id.")
        if len(run_id_list) != len(set(run_id_list)):
            raise WorkspaceError("Workspace contains duplicate run IDs.")
        run_ids = set(run_id_list)
        for run in workspace["runs"]:
            parent = run.get("parent_run_id")
            if parent is not None and str(parent) not in run_ids:
                raise WorkspaceError(
                    f"Workspace run {run.get('run_id')} references missing parent: {parent}"
                )
        if workspace.get("current_branch_id") not in branches:
            raise WorkspaceError(
                f"Current workspace branch is missing: {workspace.get('current_branch_id')}"
            )
        for branch_id, branch in branches.items():
            if not isinstance(branch, Mapping):
                raise WorkspaceError(f"Workspace branch is invalid: {branch_id}")
            head = branch.get("head_run_id")
            if head is not None and str(head) not in run_ids:
                raise WorkspaceError(
                    f"Workspace branch {branch_id} references missing head run: {head}"
                )

    def _validate_parent(
        self, workspace: Mapping[str, Any], parent_run_id: Optional[str]
    ) -> None:
        if not parent_run_id:
            return
        run_ids = {
            str(run.get("run_id"))
            for run in workspace.get("runs", [])
            if isinstance(run, Mapping)
        }
        if parent_run_id not in run_ids:
            raise WorkspaceError(
                f"Parent run is not recorded in workspace: {parent_run_id}"
            )

    def _append_event(
        self, workspace_dir: Path, event_type: str, data: Mapping[str, Any]
    ) -> None:
        event = {
            "event_id": f"EVT-{uuid4().hex[:12]}",
            "timestamp": utc_now_iso(),
            "type": event_type,
            "data": deepcopy(dict(data)),
        }
        _append_jsonl(workspace_dir / "events.jsonl", event)

    def _append_run_audit_event(
        self, workspace_dir: Path, metadata: Mapping[str, Any]
    ) -> None:
        from .audit import (
            append_operation_event,
            checkpoint_reference,
            load_operation_events,
            operation_event_from_run_metadata,
        )

        checkpoint = checkpoint_reference(workspace_dir)
        probe = operation_event_from_run_metadata(metadata, checkpoint=checkpoint)
        operation_id = probe["data"]["operation_id"]
        prior_attempts = [
            event["data"]["attempt"]
            for event in load_operation_events(workspace_dir)
            if event["data"]["operation_id"] == operation_id
        ]
        event = operation_event_from_run_metadata(
            metadata,
            attempt=max(prior_attempts, default=0) + 1,
            checkpoint=checkpoint,
        )
        append_operation_event(workspace_dir, event)


def _new_ledger_entry(
    evidence_id: str, item: Mapping[str, Any], now: str
) -> Dict[str, Any]:
    provenance = item.get("provenance")
    provenance = provenance if isinstance(provenance, Mapping) else {}
    return {
        "evidence_id": evidence_id,
        "state": "unreviewed",
        "state_updated_at": now,
        "title": str(item.get("title") or ""),
        "source": str(item.get("source") or ""),
        "type": str(item.get("type") or ""),
        "url": str(item.get("url") or ""),
        "provider": str(provenance.get("provider") or ""),
        "raw_id": str(provenance.get("raw_id") or ""),
        "first_seen_at": now,
        "last_seen_at": now,
        "occurrences": [],
        "annotations": [],
    }


def _refresh_summary(
    workspace: Dict[str, Any], ledger: Mapping[str, Any]
) -> None:
    entries = list((ledger.get("items") or {}).values())
    workspace["summary"] = {
        "run_count": len(workspace.get("runs", [])),
        "evidence_count": len(entries),
        "pinned_count": sum(1 for item in entries if item.get("state") == "pinned"),
        "rejected_count": sum(
            1 for item in entries if item.get("state") == "rejected"
        ),
        "annotation_count": sum(
            len(item.get("annotations") or []) for item in entries
        ),
    }


def _validate_identifier(value: str, *, label: str) -> None:
    if not _SAFE_ID.fullmatch(str(value or "")):
        raise WorkspaceError(f"Invalid {label}: {value!r}")


def _normalize_branch_id(value: str) -> str:
    value = str(value or "").strip()
    if not value:
        raise WorkspaceError("Branch name must not be empty.")
    branch_id = value if value.startswith("branch-") else f"branch-{value}"
    _validate_identifier(branch_id, label="branch ID")
    return branch_id


def _normalized_mapping(value: Mapping[str, Any]) -> Dict[str, Any]:
    normalized: Dict[str, Any] = {}
    for key, item in value.items():
        key = str(key).strip()
        if not key:
            raise WorkspaceError("Constraint name must not be empty.")
        normalized[key] = deepcopy(item)
    return normalized


def _nonempty_strings(values: Iterable[str]) -> List[str]:
    return [str(value).strip() for value in values if str(value).strip()]


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise WorkspaceError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise WorkspaceError(f"Expected JSON object in {path}.")
    return value


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8-sig").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise WorkspaceError(
                f"Invalid JSONL in {path} at line {line_number}: {exc}"
            ) from exc
        if not isinstance(value, dict):
            raise WorkspaceError(
                f"Expected JSON object in {path} at line {line_number}."
            )
        records.append(value)
    return records


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _append_jsonl(path: Path, value: Mapping[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")
