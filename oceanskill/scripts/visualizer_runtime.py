#!/usr/bin/env python3
"""Local SSH helpers for this OceanSkill module."""

import importlib.util
import os
import subprocess
from pathlib import Path
from typing import Any, Optional


def _load_config() -> Any:
    path = Path(__file__).resolve().parent / "visualizer_config.py"
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location(f"{Path(__file__).stem}_config", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _config_value(config: Any, attr: str, env_name: str, default: str = None) -> str:
    if config is not None and hasattr(config, attr):
        value = getattr(config, attr)
        if value not in (None, ""):
            return str(value)
    value = os.getenv(env_name)
    if value not in (None, ""):
        return value
    return default


def get_ssh_config() -> dict:
    config = _load_config()
    return {
        "host": _config_value(config, "OFR_SSH_HOST", "OFR_SSH_HOST", ""),
        "port": _config_value(config, "OFR_SSH_PORT", "OFR_SSH_PORT", "22"),
        "user": _config_value(config, "OFR_SSH_USER", "OFR_SSH_USER", ""),
        "key_path": _config_value(config, "OFR_SSH_KEY", "OFR_SSH_KEY", ""),
    }


class SSHClient:
    """Small SSH/SCP client local to the skill."""

    def __init__(self, host: str = None, port: str = None, user: str = None, key_path: str = None):
        cfg = get_ssh_config()
        self.host = host or cfg["host"]
        if not self.host:
            raise ValueError("OFR_SSH_HOST is not configured. See SETUP.en.md or SETUP.zh-CN.md.")
        self.port = str(port or cfg["port"])
        self.user = user or cfg["user"]
        key = key_path or cfg["key_path"]
        self.key_path = Path(key).expanduser() if key else None
        self._use_ssh_config = not any(c in self.host for c in [".", ":"]) and not self.host.replace(".", "").replace(":", "").isdigit()
        if not self._use_ssh_config and (self.key_path is None or not self.key_path.exists()):
            raise FileNotFoundError(f"SSH key not found: {self.key_path}")
        if self._use_ssh_config:
            self.ssh_prefix = f"ssh -o StrictHostKeyChecking=no -o ServerAliveInterval=60 -o ServerAliveCountMax=30 {self.host}"
            self.scp_prefix = "scp -o StrictHostKeyChecking=no"
        else:
            self.ssh_prefix = f"ssh -i {self.key_path} -p {self.port} -o StrictHostKeyChecking=no -o ServerAliveInterval=60 -o ServerAliveCountMax=30 {self.user}@{self.host}"
            self.scp_prefix = f"scp -i {self.key_path} -P {self.port} -o StrictHostKeyChecking=no"

    def exec(self, command: str, timeout: int = 300) -> str:
        result = subprocess.run(f"{self.ssh_prefix} '{command}'", shell=True, capture_output=True, text=True, timeout=timeout)
        if result.returncode != 0 and result.stderr:
            print(f"⚠️  remote command warning: {result.stderr[:200]}")
        return result.stdout.strip()

    def upload(self, local_path: str, remote_path: str) -> bool:
        local = Path(local_path).expanduser()
        if not local.exists():
            print(f"local file not found: {local}")
            return False
        remote = f"{self.host}:{remote_path}" if self._use_ssh_config else f"{self.user}@{self.host}:{remote_path}"
        upload_timeout = int(os.getenv("OCEAN_SKILL_SCP_TIMEOUT", "180"))
        result = subprocess.run(f"{self.scp_prefix} {local} {remote}", shell=True, capture_output=True, text=True, timeout=upload_timeout)
        if result.returncode != 0:
            print(f"upload failed: {result.stderr}")
            return False
        return True

    def download(self, remote_path: str, local_path: str) -> bool:
        remote = f"{self.host}:{remote_path}" if self._use_ssh_config else f"{self.user}@{self.host}:{remote_path}"
        result = subprocess.run(f"{self.scp_prefix} {remote} {local_path}", shell=True, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            print(f"download failed: {result.stderr}")
            return False
        return True

    def test(self) -> bool:
        try:
            return "SSH_OK" in self.exec("echo SSH_OK", timeout=30)
        except Exception:
            return False
