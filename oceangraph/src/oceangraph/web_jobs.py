from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import threading
from typing import Any, Callable, Dict, Mapping
from uuid import uuid4

from .audit import build_operation_event, classify_error


TERMINAL_JOB_STATUSES = {"completed", "failed"}


class WebJobError(ValueError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class WebJobManager:
    """Run confirmed Web tasks away from request threads and expose bounded status."""

    def __init__(self, execute: Callable[[Mapping[str, Any]], Dict[str, Any]], *, max_jobs: int = 100):
        self._execute = execute
        self._max_jobs = max(10, int(max_jobs))
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="oceangraph-web")

    def submit(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        if str(payload.get("action") or "") != "execute" or payload.get("confirmed") is not True:
            raise WebJobError("后台任务只接受已经明确确认的 execute 请求。")
        job_id = f"JOB-{uuid4().hex[:20]}"
        now = _utc_now()
        job = {
            "job_id": job_id,
            "status": "queued",
            "workspace_id": str(payload.get("workspace_id") or "") or None,
            "request": str(payload.get("request") or ""),
            "operation": (
                "approve"
                if payload.get("approve")
                else "resume"
                if payload.get("resume")
                else "execute"
            ),
            "created_at": now,
            "started_at": None,
            "completed_at": None,
            "result": None,
            "error": None,
            "audit_event": build_operation_event(
                operation_id=f"OP-{job_id}",
                workspace_id=str(payload.get("workspace_id") or "") or None,
                run_id=None,
                stage="web_job",
                source="web",
                action=("approve" if payload.get("approve") else "resume" if payload.get("resume") else "execute"),
                attempt=1,
                duration_seconds=None,
                required=True,
                status="started",
                evidence_usable=False,
            ),
        }
        with self._lock:
            self._prune_locked()
            if len(self._jobs) >= self._max_jobs:
                raise WebJobError("页面任务队列已满，请等待现有任务完成后重试。")
            self._jobs[job_id] = job
        self._executor.submit(self._run, job_id, deepcopy(dict(payload)))
        return self.get(job_id)

    def get(self, job_id: str) -> Dict[str, Any]:
        with self._lock:
            job = self._jobs.get(str(job_id))
            if job is None:
                raise WebJobError(f"页面任务不存在或服务已重启：{job_id}")
            return deepcopy(job)

    def close(self) -> None:
        self._executor.shutdown(wait=True, cancel_futures=False)

    def _run(self, job_id: str, payload: Dict[str, Any]) -> None:
        with self._lock:
            self._jobs[job_id]["status"] = "running"
            self._jobs[job_id]["started_at"] = _utc_now()
        try:
            result = self._execute(payload)
        except Exception as exc:  # The exception is converted into a user-visible job result.
            with self._lock:
                job = self._jobs[job_id]
                job["status"] = "failed"
                job["error"] = str(exc) or exc.__class__.__name__
                job["completed_at"] = _utc_now()
                job["audit_event"] = build_operation_event(
                    operation_id=f"OP-{job_id}",
                    workspace_id=job["workspace_id"],
                    run_id=None,
                    stage="web_job",
                    source="web",
                    action=job["operation"],
                    attempt=1,
                    duration_seconds=None,
                    required=True,
                    status="failed",
                    evidence_usable=False,
                    affected_scope=["web_job"],
                    error={
                        "class": classify_error(code=exc.__class__.__name__),
                        "code": exc.__class__.__name__,
                        "message": str(exc) or exc.__class__.__name__,
                        "retryable": False,
                        "http_status": None,
                        "provider_request_id": None,
                        "provider_request_id_status": "not_returned",
                    },
                    recovery={
                        "decision": "manual_action",
                        "reason": "Review the Web job error before retrying explicitly.",
                        "checkpoint": None,
                    },
                )
            return
        with self._lock:
            job = self._jobs[job_id]
            job["status"] = "completed"
            job["result"] = deepcopy(result)
            job["workspace_id"] = result.get("workspace_id") or job["workspace_id"]
            job["completed_at"] = _utc_now()
            result_status = str(result.get("status") or "completed")
            audit_status = "partial" if result_status == "partial" else "success"
            job["audit_event"] = build_operation_event(
                operation_id=f"OP-{job_id}",
                workspace_id=job["workspace_id"],
                run_id=None,
                stage="web_job",
                source="web",
                action=job["operation"],
                attempt=1,
                duration_seconds=None,
                required=True,
                status=audit_status,
                evidence_usable=audit_status in {"success", "partial"},
                affected_scope=[] if audit_status == "success" else ["web_job"],
            )

    def _prune_locked(self) -> None:
        if len(self._jobs) < self._max_jobs:
            return
        removable = [
            value
            for value in self._jobs.values()
            if value["status"] in TERMINAL_JOB_STATUSES
        ]
        removable.sort(key=lambda value: value["completed_at"] or value["created_at"])
        for job in removable[: max(1, len(self._jobs) - self._max_jobs + 1)]:
            self._jobs.pop(job["job_id"], None)
