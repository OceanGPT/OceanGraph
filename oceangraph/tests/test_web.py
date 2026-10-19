from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
import threading
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

import pytest

from oceangraph import cli
from oceangraph.config import load_config
from oceangraph.web import (
    OceanGraphWebWorkbench,
    WebWorkbenchError,
    create_server,
    serve,
)


FIXTURES = Path(__file__).parent / "fixtures"
PACKAGE = Path(__file__).parents[1] / "src" / "oceangraph"


def _config(tmp_path):
    return load_config(
        env={},
        offline=True,
        runs_dir=str(tmp_path / "runs"),
        workspaces_dir=str(tmp_path / "workspaces"),
    )


def test_workbench_creates_workspace_plans_then_executes_without_calls(tmp_path):
    workbench = OceanGraphWebWorkbench(_config(tmp_path))
    created = workbench.create_workspace({"goal": "Export a traceable research resource"})
    workspace_id = created["workspace"]["workspace_id"]

    planned = workbench.ask(
        {
            "request": "把目前结果导出成研究资源",
            "workspace_id": workspace_id,
            "action": "plan",
        }
    )
    assert planned["result"]["result"]["status"] == "ready"
    assert planned["result"]["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }

    executed = workbench.ask(
        {
            "request": "把目前结果导出成研究资源",
            "workspace_id": workspace_id,
            "action": "execute",
            "confirmed": True,
        }
    )
    assert executed["ok"] is True
    assert executed["result"]["result"]["status"] == "completed"
    assert executed["result"]["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }
    detail = workbench.workspace(workspace_id)
    assert any(item["name"] == "simple_task_result" for item in detail["artifacts"])
    assert executed["result"]["result"]["artifacts"]


def test_execution_requires_explicit_confirmation(tmp_path):
    workbench = OceanGraphWebWorkbench(_config(tmp_path))
    with pytest.raises(WebWorkbenchError, match="明确确认"):
        workbench.ask({"request": "查找海洋热浪证据", "action": "execute"})


def test_artifact_preview_is_limited_to_workspace_root(tmp_path):
    workbench = OceanGraphWebWorkbench(_config(tmp_path))
    created = workbench.create_workspace({"goal": "Inspect artifacts safely"})
    workspace_id = created["workspace"]["workspace_id"]
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    workbench.store.register_artifacts(workspace_id, {"outside": str(outside)})
    with pytest.raises(WebWorkbenchError, match="可读取范围"):
        workbench.artifact(workspace_id, "outside")


def _upload(workbench, workspace_id, path):
    raw = path.read_bytes()
    return workbench.upload(workspace_id, path.name, BytesIO(raw), len(raw))


def test_uploaded_claim_and_netcdf_plan_pause_and_approve_through_same_ask(tmp_path):
    workbench = OceanGraphWebWorkbench(_config(tmp_path))
    workspace_id = workbench.create_workspace({"goal": "Validate bleaching observations"})["workspace"]["workspace_id"]
    claim = _upload(workbench, workspace_id, FIXTURES / "dataset_match_bleaching_claim_v1.json")
    grid = _upload(workbench, workspace_id, PACKAGE / "data/grids/noaa_crw_grid_v1.nc")
    payload = {
        "request": "用这些观测验证珊瑚白化假设",
        "workspace_id": workspace_id,
        "uploads": [claim["upload_id"], grid["upload_id"]],
    }

    planned = workbench.ask({**payload, "action": "plan"})
    assert planned["result"]["result"]["status"] == "ready"
    staged = workbench.ask({**payload, "action": "execute", "confirmed": True})
    assert staged["result"]["result"]["status"] == "awaiting_approval"
    checkpoint = workbench.workspace(workspace_id)["task_checkpoint"]
    assert checkpoint["action"] == "approve"
    assert checkpoint["checkpoint_id"].startswith("AP-")

    with pytest.raises(WebWorkbenchError, match="不能同时绑定"):
        workbench.ask(
            {
                "request": checkpoint["request"],
                "workspace_id": workspace_id,
                "uploads": [claim["upload_id"]],
                "approve": checkpoint["checkpoint_id"],
                "action": "execute",
                "confirmed": True,
            }
        )
    completed = workbench.ask(
        {
            "request": checkpoint["request"],
            "workspace_id": workspace_id,
            "approve": checkpoint["checkpoint_id"],
            "action": "execute",
            "confirmed": True,
        }
    )
    assert completed["result"]["result"]["status"] == "completed"
    assert completed["result"]["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }
    assert workbench.workspace(workspace_id)["task_checkpoint"] is None


def test_awaiting_input_checkpoint_survives_workbench_restart(tmp_path):
    config = _config(tmp_path)
    first = OceanGraphWebWorkbench(config)
    workspace_id = first.create_workspace({"goal": "Build a document Claim graph"})["workspace"]["workspace_id"]
    document = _upload(first, workspace_id, FIXTURES / "document_ingest_structured_v1.json")
    staged = first.ask(
        {
            "request": "读取这篇论文并构建 claim graph",
            "workspace_id": workspace_id,
            "uploads": [document["upload_id"]],
            "action": "execute",
            "confirmed": True,
        }
    )
    assert staged["result"]["result"]["status"] == "awaiting_input"

    reopened = OceanGraphWebWorkbench(config)
    checkpoint = reopened.workspace(workspace_id)["task_checkpoint"]
    assert checkpoint["status"] == "awaiting_input"
    assert checkpoint["action"] == "provide_input"
    assert checkpoint["pending_requirements"][0]["role"] == "claim_candidates"
    assert checkpoint["request"] == "读取这篇论文并构建 claim graph"

    document_path = Path(staged["result"]["result"]["artifacts"][0])
    document_value = json.loads(document_path.read_text())
    spans = [
        json.loads(line)
        for line in (document_path.parent / "spans.jsonl").read_text().splitlines()
        if line
    ]
    span = next(item for item in spans if item["eligible_for_claims"])
    candidates = {
        "candidates": [
            {
                "source_ref": {
                    "document_id": document_value["document_id"],
                    "span_id": span["span_id"],
                },
                "quoted_claim": span["text"],
                "normalized_claim": "Reduced pH was associated with lower pteropod calcification.",
                "subject": "reduced pH",
                "predicate": "was associated with lower",
                "object": "pteropod calcification",
                "polarity": "affirmed",
                "modality": "associated",
                "scope": {
                    "population_or_object": "pteropods",
                    "region": "",
                    "time": "",
                    "depth": "",
                    "variables": ["pH", "calcification"],
                    "conditions": [],
                },
            }
        ]
    }
    raw = json.dumps(candidates).encode()
    uploaded = reopened.upload(workspace_id, "claim-candidates.json", BytesIO(raw), len(raw))
    awaiting_approval = reopened.ask(
        {
            "request": checkpoint["request"],
            "workspace_id": workspace_id,
            "uploads": [uploaded["upload_id"]],
            "action": "execute",
            "confirmed": True,
        }
    )
    assert awaiting_approval["result"]["result"]["status"] == "awaiting_approval"
    approval = reopened.workspace(workspace_id)["task_checkpoint"]
    assert approval["checkpoint_id"].startswith("CR-")
    completed = reopened.ask(
        {
            "request": approval["request"],
            "workspace_id": workspace_id,
            "approve": approval["checkpoint_id"],
            "action": "execute",
            "confirmed": True,
        }
    )
    assert completed["result"]["result"]["status"] == "completed"
    assert completed["result"]["result"]["summary"]["accepted_claims"] == 1


def test_web_resume_reuses_persisted_orchestration_without_new_calls(tmp_path):
    workbench = OceanGraphWebWorkbench(_config(tmp_path))
    request = "快速找几篇海洋热浪影响珊瑚的论文"
    first = workbench.ask(
        {"request": request, "action": "execute", "confirmed": True}
    )
    workspace_id = first["workspace_id"]
    run_count = len(list((tmp_path / "runs").glob("*")))
    resumed = workbench.ask(
        {
            "request": request,
            "workspace_id": workspace_id,
            "resume": True,
            "action": "execute",
            "confirmed": True,
        }
    )
    assert resumed["result"]["result"] == first["result"]["result"]
    assert len(list((tmp_path / "runs").glob("*"))) == run_count
    assert resumed["result"]["result"]["budget"]["model_calls_used"] == 0


def test_http_server_serves_packaged_page_and_bootstrap(tmp_path):
    server = create_server(_config(tmp_path), port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        with urlopen(f"http://127.0.0.1:{port}/", timeout=3) as response:
            page = response.read().decode("utf-8")
            assert response.status == 200
            assert "OceanGraph Research Workbench" in page
            assert 'id="file-input"' in page
            assert 'id="checkpoint-panel"' in page
        with urlopen(f"http://127.0.0.1:{port}/app.js", timeout=3) as response:
            script = response.read().decode("utf-8")
            assert 'api("/api/jobs"' in script
            assert "oceangraphActiveJob" in script
        with urlopen(f"http://127.0.0.1:{port}/api/bootstrap", timeout=3) as response:
            payload = json.loads(response.read())
            assert payload["network_policy"] == "offline"
            assert payload["workspaces"] == []
        request = Request(
            f"http://127.0.0.1:{port}/api/workspaces",
            data=json.dumps({"goal": "Inspect scientific views"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=3) as response:
            workspace_id = json.loads(response.read())["workspace"]["workspace_id"]
        with urlopen(
            f"http://127.0.0.1:{port}/api/views/evidence?workspace_id={workspace_id}",
            timeout=3,
        ) as response:
            view = json.loads(response.read())
            assert view["kind"] == "evidence"
            assert view["status"] == "empty"
        upload_bytes = (FIXTURES / "document_ingest_structured_v1.json").read_bytes()
        upload = Request(
            f"http://127.0.0.1:{port}/api/uploads?workspace_id={workspace_id}&filename={quote('paper.json')}",
            data=upload_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(upload, timeout=3) as response:
            uploaded = json.loads(response.read())
            assert uploaded["kind"] == "document"
        job_request = Request(
            f"http://127.0.0.1:{port}/api/jobs",
            data=json.dumps(
                {
                    "request": "把目前结果导出成研究资源",
                    "workspace_id": workspace_id,
                    "action": "execute",
                    "confirmed": True,
                    "workflow_mode": "auto",
                    "uploads": [],
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(job_request, timeout=3) as response:
            job_id = json.loads(response.read())["job_id"]
        deadline = time.monotonic() + 3
        job = None
        while time.monotonic() < deadline:
            with urlopen(f"http://127.0.0.1:{port}/api/jobs/{job_id}", timeout=3) as response:
                job = json.loads(response.read())
            if job["status"] in {"completed", "failed"}:
                break
            time.sleep(0.01)
        assert job is not None and job["status"] == "completed"
        assert job["result"]["result"]["result"]["budget"] == {
            "api_requests_used": 0,
            "model_calls_used": 0,
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_web_cli_passes_configuration_without_starting_real_server(
    tmp_path, monkeypatch
):
    captured = {}

    def fake_serve(config, **kwargs):
        captured["config"] = config
        captured.update(kwargs)

    monkeypatch.setattr("oceangraph.web.serve", fake_serve)
    assert (
        cli.main(
            [
                "--offline",
                "--workspaces-dir",
                str(tmp_path / "workspaces"),
                "web",
                "--port",
                "9012",
                "--no-browser",
            ]
        )
        == 0
    )
    assert captured["config"].offline is True
    assert captured["port"] == 9012
    assert captured["open_browser"] is False


def test_web_server_stops_cleanly_on_keyboard_interrupt(tmp_path, monkeypatch, capsys):
    class FakeServer:
        server_address = ("127.0.0.1", 8765)
        closed = False

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            self.closed = True

    server = FakeServer()
    monkeypatch.setattr("oceangraph.web.create_server", lambda *args, **kwargs: server)
    serve(_config(tmp_path), open_browser=False)
    assert server.closed is True
    assert "Workbench stopped" in capsys.readouterr().out
