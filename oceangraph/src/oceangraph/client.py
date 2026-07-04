from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

import requests

from .config import OceanGraphConfig


class OceanGraphClientError(RuntimeError):
    pass


@dataclass
class OceanGraphResponse:
    status_code: int
    data: Any


class OceanGraphClient:
    def __init__(self, config: OceanGraphConfig):
        self.config = config

    def health(self) -> OceanGraphResponse:
        url = f"{self.config.api_base_url}/api/health"
        response = requests.get(url, timeout=self.config.timeout)
        return OceanGraphResponse(response.status_code, _decode_response(response))

    def search_papers(self, query: str, top_k: int) -> OceanGraphResponse:
        return self._post_search("/v1/search", query, top_k)

    def search_events(self, query: str, top_k: int) -> OceanGraphResponse:
        return self._post_search("/v1/search/news", query, top_k)

    def _post_search(self, endpoint: str, query: str, top_k: int) -> OceanGraphResponse:
        if not self.config.has_api_key:
            raise OceanGraphClientError(
                "OCEANGRAPH_API_KEY is required for search commands."
            )
        url = f"{self.config.api_base_url}{endpoint}"
        body: Dict[str, Any] = {"query": query, "top_k": int(top_k)}
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        response = requests.post(url, json=body, headers=headers, timeout=self.config.timeout)
        return OceanGraphResponse(response.status_code, _decode_response(response))


def _decode_response(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return {"text": response.text}

