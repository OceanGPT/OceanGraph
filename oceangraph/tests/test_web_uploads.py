from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path

import pytest

from oceangraph.web_uploads import MAX_UPLOAD_BYTES, WebUploadError, WorkspaceUploadStore
from oceangraph.workspace import WorkspaceStore


FIXTURES = Path(__file__).parent / "fixtures"
PACKAGE = Path(__file__).parents[1] / "src" / "oceangraph"


def _store(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = "WS-web-upload"
    store.create(goal="Test browser inputs", workspace_id=workspace_id)
    return store, workspace_id, WorkspaceUploadStore(store)


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        (FIXTURES / "document_ingest_v1.pdf", "document"),
        (FIXTURES / "document_ingest_tei_v1.xml", "document"),
        (FIXTURES / "document_ingest_structured_v1.json", "document"),
        (FIXTURES / "dataset_match_bleaching_claim_v1.json", "claim"),
        (PACKAGE / "data/grids/noaa_crw_grid_v1.nc", "netcdf"),
    ],
)
def test_browser_upload_uses_the_cli_input_classifier(tmp_path, source, kind):
    store, workspace_id, uploads = _store(tmp_path)
    raw = source.read_bytes()
    value = uploads.save(workspace_id, source.name, BytesIO(raw), len(raw))

    assert value["kind"] == kind
    assert value["size"] == len(raw)
    assert len(value["sha256"]) == 64
    assert uploads.list(workspace_id)[0]["upload_id"] == value["upload_id"]
    path = Path(uploads.resolve(workspace_id, [value["upload_id"]])[0])
    assert path.read_bytes() == raw
    event = store.read_events(workspace_id)[-1]
    assert event["type"] == "web_input_uploaded"
    assert event["data"]["kind"] == kind


def test_upload_rejects_unsafe_name_extension_and_size(tmp_path):
    _, workspace_id, uploads = _store(tmp_path)
    with pytest.raises(WebUploadError, match="文件名"):
        uploads.save(workspace_id, "../claim.json", BytesIO(b"{}"), 2)
    with pytest.raises(WebUploadError, match="仅支持"):
        uploads.save(workspace_id, "notes.txt", BytesIO(b"x"), 1)
    with pytest.raises(WebUploadError, match="不超过"):
        uploads.save(workspace_id, "large.json", BytesIO(b"{}"), MAX_UPLOAD_BYTES + 1)


def test_upload_rejects_invalid_json_and_removes_partial_directory(tmp_path):
    store, workspace_id, uploads = _store(tmp_path)
    with pytest.raises(WebUploadError):
        uploads.save(workspace_id, "broken.json", BytesIO(b"{"), 1)
    root = store.workspace_dir(workspace_id) / "uploads"
    assert not root.exists() or not list(root.iterdir())


@pytest.mark.parametrize(
    ("filename", "raw", "kind"),
    [
        ("candidates.jsonl", b'{"candidate": 1}\n', "claim_candidates"),
        ("observations.cdf", b"CDF fixture bytes", "netcdf"),
    ],
)
def test_upload_supports_jsonl_and_cdf_suffixes(tmp_path, filename, raw, kind):
    _, workspace_id, uploads = _store(tmp_path)
    value = uploads.save(workspace_id, filename, BytesIO(raw), len(raw))
    assert value["kind"] == kind


def test_resolve_rejects_duplicate_tampered_and_foreign_uploads(tmp_path):
    store, workspace_id, uploads = _store(tmp_path)
    raw = (FIXTURES / "dataset_match_bleaching_claim_v1.json").read_bytes()
    value = uploads.save(workspace_id, "claim.json", BytesIO(raw), len(raw))
    with pytest.raises(WebUploadError, match="重复"):
        uploads.resolve(workspace_id, [value["upload_id"], value["upload_id"]])

    path = Path(uploads.resolve(workspace_id, [value["upload_id"]])[0])
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(WebUploadError, match="大小已变化"):
        uploads.resolve(workspace_id, [value["upload_id"]])

    manifest = store.workspace_dir(workspace_id) / "uploads" / value["upload_id"] / "upload.json"
    payload = json.loads(manifest.read_text())
    payload["workspace_id"] = "WS-foreign"
    manifest.write_text(json.dumps(payload))
    with pytest.raises(WebUploadError, match="ownership"):
        uploads.list(workspace_id)


def test_resolve_rejects_tampered_manifest_path(tmp_path):
    store, workspace_id, uploads = _store(tmp_path)
    raw = (FIXTURES / "dataset_match_bleaching_claim_v1.json").read_bytes()
    value = uploads.save(workspace_id, "claim.json", BytesIO(raw), len(raw))
    manifest = store.workspace_dir(workspace_id) / "uploads" / value["upload_id"] / "upload.json"
    payload = json.loads(manifest.read_text())
    payload["relative_path"] = "../../outside.json"
    manifest.write_text(json.dumps(payload))
    with pytest.raises(WebUploadError, match="格式无效"):
        uploads.resolve(workspace_id, [value["upload_id"]])
