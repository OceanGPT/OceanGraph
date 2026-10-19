from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, BinaryIO, Dict, Mapping, Sequence
from uuid import uuid4

from .simple_mode import SimpleModeError, classify_input
from .workspace import WorkspaceStore


MAX_UPLOAD_BYTES = 128 * 1024 * 1024
MAX_UPLOADS_PER_REQUEST = 8
SUPPORTED_SUFFIXES = {".pdf", ".xml", ".tei", ".json", ".jsonl", ".nc", ".cdf"}
_UPLOAD_ID = re.compile(r"^UP-[a-f0-9]{20}$")


class WebUploadError(ValueError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class WorkspaceUploadStore:
    def __init__(self, store: WorkspaceStore):
        self.store = store

    def save(
        self,
        workspace_id: str,
        filename: str,
        stream: BinaryIO,
        content_length: int,
    ) -> Dict[str, Any]:
        self.store.load(workspace_id)
        original_name = str(filename or "").strip()
        if not original_name or Path(original_name).name != original_name or len(original_name) > 180:
            raise WebUploadError("上传文件名无效。")
        suffix = Path(original_name).suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            raise WebUploadError("仅支持 PDF、XML/TEI、JSON/JSONL、NetCDF/CDF 文件。")
        try:
            size = int(content_length)
        except (TypeError, ValueError) as exc:
            raise WebUploadError("上传 Content-Length 无效。") from exc
        if size <= 0 or size > MAX_UPLOAD_BYTES:
            raise WebUploadError(f"上传文件必须大于 0 且不超过 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB。")

        upload_id = f"UP-{uuid4().hex[:20]}"
        safe_stem = re.sub(r"[^\w.-]+", "_", Path(original_name).stem, flags=re.UNICODE).strip("._")
        safe_name = f"{safe_stem[:100] or 'input'}{suffix}"
        upload_root = self.store.workspace_dir(workspace_id) / "uploads" / upload_id
        upload_root.mkdir(parents=True, exist_ok=False)
        path = upload_root / safe_name
        digest = hashlib.sha256()
        remaining = size
        try:
            with path.open("xb") as handle:
                while remaining:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise WebUploadError("上传内容早于 Content-Length 结束。")
                    if not isinstance(chunk, bytes) or len(chunk) > remaining:
                        raise WebUploadError("上传内容与 Content-Length 不一致。")
                    handle.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
            try:
                binding = classify_input(path)
            except SimpleModeError as exc:
                raise WebUploadError(str(exc)) from exc
            manifest = {
                "schema_version": "1.0",
                "upload_id": upload_id,
                "workspace_id": workspace_id,
                "original_name": original_name,
                "stored_name": safe_name,
                "relative_path": str(path.relative_to(self.store.workspace_dir(workspace_id))),
                "kind": binding["kind"],
                "sha256": digest.hexdigest(),
                "size": size,
                "created_at": _utc_now(),
            }
            (upload_root / "upload.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            self.store.append_event(
                workspace_id,
                "web_input_uploaded",
                {
                    "upload_id": upload_id,
                    "name": original_name,
                    "kind": binding["kind"],
                    "size": size,
                    "sha256": digest.hexdigest(),
                },
            )
            return manifest
        except Exception:
            if path.exists():
                path.unlink()
            manifest_path = upload_root / "upload.json"
            if manifest_path.exists():
                manifest_path.unlink()
            if upload_root.exists():
                upload_root.rmdir()
            raise

    def list(self, workspace_id: str) -> list[Dict[str, Any]]:
        self.store.load(workspace_id)
        root = self.store.workspace_dir(workspace_id) / "uploads"
        values = []
        if root.is_dir():
            for manifest_path in root.glob("UP-*/upload.json"):
                value = self._load_manifest(workspace_id, manifest_path.parent.name)
                values.append(value)
        values.sort(key=lambda value: (value["created_at"], value["upload_id"]), reverse=True)
        return values

    def resolve(self, workspace_id: str, upload_ids: Sequence[Any]) -> list[str]:
        values = [str(value) for value in upload_ids]
        if len(values) > MAX_UPLOADS_PER_REQUEST:
            raise WebUploadError(f"一次任务最多绑定 {MAX_UPLOADS_PER_REQUEST} 个上传文件。")
        if len(values) != len(set(values)):
            raise WebUploadError("同一个上传文件不能重复绑定。")
        paths = []
        for upload_id in values:
            manifest = self._load_manifest(workspace_id, upload_id)
            root = self.store.workspace_dir(workspace_id).resolve()
            path = (root / manifest["relative_path"]).resolve()
            try:
                path.relative_to(root)
            except ValueError as exc:
                raise WebUploadError("上传文件路径逃逸 Workspace。") from exc
            if not path.is_file():
                raise WebUploadError(f"上传文件缺失：{upload_id}")
            if path.stat().st_size != int(manifest["size"]):
                raise WebUploadError(f"上传文件大小已变化：{upload_id}")
            if self._sha256(path) != manifest["sha256"]:
                raise WebUploadError(f"上传文件内容已变化：{upload_id}")
            paths.append(str(path))
        return paths

    def _load_manifest(self, workspace_id: str, upload_id: str) -> Dict[str, Any]:
        if not _UPLOAD_ID.fullmatch(str(upload_id)):
            raise WebUploadError(f"上传 ID 无效：{upload_id}")
        root = self.store.workspace_dir(workspace_id).resolve()
        path = (root / "uploads" / str(upload_id) / "upload.json").resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise WebUploadError("上传 manifest 逃逸 Workspace。") from exc
        if not path.is_file():
            raise WebUploadError(f"上传记录不存在：{upload_id}")
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise WebUploadError(f"上传记录无法读取：{upload_id}") from exc
        if not isinstance(value, Mapping) or value.get("workspace_id") != workspace_id or value.get("upload_id") != upload_id:
            raise WebUploadError(f"上传记录 ownership 无效：{upload_id}")
        stored_name = value.get("stored_name")
        relative_path = value.get("relative_path")
        sha256 = value.get("sha256")
        try:
            size = int(value.get("size"))
        except (TypeError, ValueError) as exc:
            raise WebUploadError(f"上传记录大小无效：{upload_id}") from exc
        expected_path = str(Path("uploads") / upload_id / str(stored_name))
        if (
            not isinstance(stored_name, str)
            or not stored_name
            or Path(stored_name).name != stored_name
            or relative_path != expected_path
            or not isinstance(sha256, str)
            or re.fullmatch(r"[a-f0-9]{64}", sha256) is None
            or size <= 0
            or size > MAX_UPLOAD_BYTES
        ):
            raise WebUploadError(f"上传记录格式无效：{upload_id}")
        return dict(value)

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
