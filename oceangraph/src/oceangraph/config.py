from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Mapping, Optional


DEFAULT_API_BASE_URL = "http://111.228.56.206:8688"
DEFAULT_RUNS_DIR = "./runs"
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_LLM_BASE_URL = ""
DEFAULT_LLM_MODEL = ""
DEFAULT_LLM_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class OceanGraphConfig:
    api_base_url: str
    api_key: str
    runs_dir: Path
    timeout: int
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_timeout: int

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
    runs_dir: Optional[str] = None,
    timeout: Optional[int] = None,
    llm_base_url: Optional[str] = None,
    llm_api_key: Optional[str] = None,
    llm_model: Optional[str] = None,
    llm_timeout: Optional[int] = None,
) -> OceanGraphConfig:
    source = env if env is not None else os.environ
    base_url = (
        api_base_url
        or source.get("OCEANGRAPH_API_BASE_URL")
        or DEFAULT_API_BASE_URL
    ).rstrip("/")
    key = api_key if api_key is not None else source.get("OCEANGRAPH_API_KEY", "")
    runs = runs_dir or source.get("OCEANGRAPH_RUNS_DIR") or DEFAULT_RUNS_DIR
    timeout_value = timeout if timeout is not None else _parse_timeout(source.get("OCEANGRAPH_TIMEOUT"))
    llm_url = (
        llm_base_url
        or source.get("OCEANGRAPH_LLM_BASE_URL")
        or DEFAULT_LLM_BASE_URL
    ).rstrip("/")
    llm_key = llm_api_key if llm_api_key is not None else source.get("OCEANGRAPH_LLM_API_KEY", "")
    model = llm_model or source.get("OCEANGRAPH_LLM_MODEL") or DEFAULT_LLM_MODEL
    llm_timeout_value = (
        llm_timeout
        if llm_timeout is not None
        else _parse_timeout(source.get("OCEANGRAPH_LLM_TIMEOUT"), default=DEFAULT_LLM_TIMEOUT_SECONDS)
    )
    return OceanGraphConfig(
        api_base_url=base_url,
        api_key=key.strip(),
        runs_dir=Path(runs),
        timeout=int(timeout_value),
        llm_base_url=llm_url,
        llm_api_key=llm_key.strip(),
        llm_model=model.strip(),
        llm_timeout=int(llm_timeout_value),
    )
