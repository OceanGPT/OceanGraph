from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests

from .config import OceanGraphConfig


class OceanGraphLLMError(RuntimeError):
    pass


@dataclass
class LLMResponse:
    status_code: int
    data: Any


class OpenAICompatibleLLMClient:
    def __init__(self, config: OceanGraphConfig):
        self.config = config

    def chat_completion(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.2,
        response_format: Optional[Dict[str, str]] = None,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        if not self.config.allows_network:
            raise OceanGraphLLMError(
                "Network access is disabled by the OceanGraph offline policy."
            )
        if not self.config.has_llm_api_key:
            raise OceanGraphLLMError(
                "OCEANGRAPH_LLM_API_KEY is required for LLM synthesis."
            )
        if not self.config.llm_base_url.strip():
            raise OceanGraphLLMError(
                "OCEANGRAPH_LLM_BASE_URL is required for LLM synthesis."
            )
        if not self.config.llm_model.strip():
            raise OceanGraphLLMError(
                "OCEANGRAPH_LLM_MODEL is required for LLM synthesis."
            )
        body: Dict[str, Any] = {
            "model": self.config.llm_model,
            "messages": messages,
            "temperature": temperature,
        }
        if response_format:
            body["response_format"] = response_format
        if max_tokens is not None:
            body["max_tokens"] = int(max_tokens)
        response = requests.post(
            f"{self.config.llm_base_url}/chat/completions",
            json=body,
            headers=self._headers(),
            timeout=self.config.llm_timeout,
        )
        return LLMResponse(response.status_code, _decode_response(response))

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.config.llm_api_key}",
            "Content-Type": "application/json",
        }


def build_literature_chat_request(
    *,
    model: str,
    messages: List[Dict[str, str]],
    temperature: float = 0.2,
) -> Dict[str, Any]:
    return {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }


def extract_chat_message_content(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, dict):
        return ""
    message = first.get("message")
    if isinstance(message, dict):
        return str(message.get("content") or "")
    return str(first.get("text") or "")


def _decode_response(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return {"text": response.text}
