from __future__ import annotations

import threading
import time

import pytest

from oceangraph.web_jobs import WebJobError, WebJobManager


def _wait(manager, job_id, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = manager.get(job_id)
        if job["status"] in {"completed", "failed"}:
            return job
        time.sleep(0.01)
    raise AssertionError("job did not finish")


def test_confirmed_job_reports_running_then_completed():
    release = threading.Event()
    started = threading.Event()

    def execute(payload):
        started.set()
        release.wait(timeout=3)
        return {"workspace_id": "WS-job", "ok": True, "payload": dict(payload)}

    manager = WebJobManager(execute)
    try:
        submitted = manager.submit(
            {"action": "execute", "confirmed": True, "request": "run", "workspace_id": "WS-job"}
        )
        assert submitted["status"] in {"queued", "running"}
        assert started.wait(timeout=1)
        assert manager.get(submitted["job_id"])["status"] == "running"
        release.set()
        completed = _wait(manager, submitted["job_id"])
        assert completed["status"] == "completed"
        assert completed["result"]["ok"] is True
        assert completed["completed_at"]
        assert completed["audit_event"]["data"]["stage"] == "web_job"
        assert completed["audit_event"]["data"]["status"] == "success"
    finally:
        release.set()
        manager.close()


def test_job_requires_confirmation_and_failures_are_not_retried():
    attempts = 0

    def execute(_):
        nonlocal attempts
        attempts += 1
        raise RuntimeError("fixture failure")

    manager = WebJobManager(execute)
    try:
        with pytest.raises(WebJobError, match="明确确认"):
            manager.submit({"action": "execute", "confirmed": False, "request": "run"})
        first = manager.submit({"action": "execute", "confirmed": True, "request": "run"})
        failed = _wait(manager, first["job_id"])
        assert failed["status"] == "failed"
        assert failed["error"] == "fixture failure"
        assert failed["audit_event"]["data"]["status"] == "failed"
        assert failed["audit_event"]["data"]["error"]["class"] == "unknown"
        assert failed["audit_event"]["data"]["recovery"]["decision"] == "manual_action"
        assert attempts == 1
        second = manager.submit({"action": "execute", "confirmed": True, "request": "run"})
        assert second["job_id"] != first["job_id"]
        _wait(manager, second["job_id"])
        assert attempts == 2
    finally:
        manager.close()
