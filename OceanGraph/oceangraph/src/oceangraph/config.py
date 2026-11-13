from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Mapping, Optional


DEFAULT_API_BASE_URL = ""
DEFAULT_EVIDENCE_SOURCE = "hosted"
DEFAULT_OFFLINE_EVIDENCE_SOURCE = "local-fixture"
DEFAULT_NETWORK_POLICY = "online"
DEFAULT_RUNS_DIR = "./runs"
DEFAULT_WORKSPACES_DIR = "./workspaces"
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_LLM_BASE_URL = ""
DEFAULT_LLM_MODEL = ""
DEFAULT_LLM_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class OceanGraphConfig:
    api_base_url: str
    api_key: str
    evidence_source: str
    network_policy: str
    runs_dir: Path
    workspaces_dir: Path
    timeout: int
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_timeout: int
    llm_response_format: str = "json_object"
    llm_thinking: str = "default"
    session_summary: bool = True
    session_summary_retries: int = 2

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key.strip())

    @property
    def masked_api_key(self) -> str:
        return mask_token(self.api_key)

    @property
    def has_llm_api_key(self) -> bool:
        return bool(self.llm_api_key.strip())

    @property
    def allows_network(self) -> bool:
        return self.network_policy == "online"

    @property
    def offline(self) -> bool:
        return not self.allows_network

    @property
    def can_call_llm(self) -> bool:
        return self.allows_network and not self.missing_llm_settings

    @property
    def missing_llm_settings(self):
        required = {
            "OCEANGRAPH_LLM_BASE_URL": self.llm_base_url,
            "OCEANGRAPH_LLM_API_KEY": self.llm_api_key,
            "OCEANGRAPH_LLM_MODEL": self.llm_model,
        }
        return tuple(name for name, value in required.items() if not value.strip())

    @property
    def masked_llm_api_key(self) -> str:
        return mask_token(self.llm_api_key)


def _parse_timeout(value: Optional[str], *, default: int = DEFAULT_TIMEOUT_SECONDS) -> int:
    if value is None or not str(value).strip():
        return default
    try:
        timeout = int(float(str(value)))
    except ValueError:
        return default
    return max(1, timeout)


def mask_token(token: Optional[str]) -> str:
    token = (token or "").strip()
    if not token:
        return ""
    if len(token) <= 10:
        return token[:2] + "..." + token[-2:]
    if token.startswith("og_live_") and len(token) > 15:
        return "og_live_..." + token[-4:]
    return token[:6] + "..." + token[-4:]


def load_config(
    env: Optional[Mapping[str, str]] = None,
    *,
    api_base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    evidence_source: Optional[str] = None,
    offline: Optional[bool] = None,
    runs_dir: Optional[str] = None,
    workspaces_dir: Optional[str] = None,
    timeout: Optional[int] = None,
    llm_base_url: Optional[str] = None,
    llm_api_key: Optional[str] = None,
    llm_model: Optional[str] = None,
    llm_timeout: Optional[int] = None,
) -> OceanGraphConfig:
    environment = env if env is not None else os.environ
    base_url = (
        api_base_url
        or environment.get("OCEANGRAPH_API_BASE_URL")
        or environment.get("OCEANGRAPH_BASE_URL")
        or DEFAULT_API_BASE_URL
    ).rstrip("/")
    key = api_key if api_key is not None else (environment.get("OCEANGRAPH_API_KEY") or environment.get("OCEANGRAPH_TOKEN", ""))
    if offline is not None:
        network_policy = "offline" if offline else "online"
    else:
        network_policy = (
            environment.get("OCEANGRAPH_NETWORK_POLICY") or DEFAULT_NETWORK_POLICY
        ).strip().lower()
    if network_policy not in {"online", "offline"}:
        raise ValueError(
            "OCEANGRAPH_NETWORK_POLICY must be either 'online' or 'offline'."
        )
    if evidence_source:
        selected_source = evidence_source
    elif offline is True:
        selected_source = DEFAULT_OFFLINE_EVIDENCE_SOURCE
    elif environment.get("OCEANGRAPH_SOURCE"):
        selected_source = environment["OCEANGRAPH_SOURCE"]
    elif network_policy == "offline":
        selected_source = DEFAULT_OFFLINE_EVIDENCE_SOURCE
    else:
        selected_source = DEFAULT_EVIDENCE_SOURCE
    runs = runs_dir or environment.get("OCEANGRAPH_RUNS_DIR") or DEFAULT_RUNS_DIR
    workspaces = (
        workspaces_dir
        or environment.get("OCEANGRAPH_WORKSPACES_DIR")
        or DEFAULT_WORKSPACES_DIR
    )
    timeout_value = timeout if timeout is not None else _parse_timeout(environment.get("OCEANGRAPH_TIMEOUT"))
    llm_url = (
        llm_base_url
        or environment.get("OCEANGRAPH_LLM_BASE_URL")
        or DEFAULT_LLM_BASE_URL
    ).rstrip("/")
    llm_key = llm_api_key if llm_api_key is not None else environment.get("OCEANGRAPH_LLM_API_KEY", "")
    model = llm_model or environment.get("OCEANGRAPH_LLM_MODEL") or DEFAULT_LLM_MODEL
    llm_timeout_value = (
        llm_timeout
        if llm_timeout is not None
        else _parse_timeout(environment.get("OCEANGRAPH_LLM_TIMEOUT"), default=DEFAULT_LLM_TIMEOUT_SECONDS)
    )
    response_format = (environment.get("OCEANGRAPH_LLM_RESPONSE_FORMAT") or "json_object").strip().lower()
    if response_format not in {"json_object", "prompt"}:
        raise ValueError("OCEANGRAPH_LLM_RESPONSE_FORMAT must be json_object or prompt.")
    thinking = (environment.get("OCEANGRAPH_LLM_THINKING") or "default").strip().lower()
    if thinking not in {"default", "enabled", "disabled"}:
        raise ValueError("OCEANGRAPH_LLM_THINKING must be default, enabled, or disabled.")
    summary_setting = (environment.get("OCEANGRAPH_SESSION_SUMMARY") or "true").strip().lower()
    if summary_setting not in {"1", "0", "true", "false", "yes", "no", "on", "off"}:
        raise ValueError("OCEANGRAPH_SESSION_SUMMARY must be true or false.")
    try:
        summary_retries = int(environment.get("OCEANGRAPH_SESSION_SUMMARY_RETRIES", "2"))
    except (ValueError, TypeError) as exc:
        raise ValueError("OCEANGRAPH_SESSION_SUMMARY_RETRIES must be 0, 1, or 2.") from exc
    if summary_retries not in {0, 1, 2}:
        raise ValueError("OCEANGRAPH_SESSION_SUMMARY_RETRIES must be 0, 1, or 2.")
    return OceanGraphConfig(
        api_base_url=base_url,
        api_key=key.strip(),
        evidence_source=selected_source.strip().lower(),
        network_policy=network_policy,
        runs_dir=Path(runs),
        workspaces_dir=Path(workspaces),
        timeout=int(timeout_value),
        llm_base_url=llm_url,
        llm_api_key=llm_key.strip(),
        llm_model=model.strip(),
        llm_timeout=int(llm_timeout_value),
        llm_response_format=response_format,
        llm_thinking=thinking,
        session_summary=summary_setting in {"1", "true", "yes", "on"},
        session_summary_retries=summary_retries,
    )
