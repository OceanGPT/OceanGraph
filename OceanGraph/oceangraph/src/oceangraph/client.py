from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

import requests
import time
from urllib.parse import urlsplit

from .config import OceanGraphConfig


class OceanGraphClientError(RuntimeError):
    pass


@dataclass
class OceanGraphResponse:
    status_code: int
    data: Any
    request_id: Optional[str] = None


class OceanGraphClient:
    def __init__(self, config: OceanGraphConfig):
        self.config = config
        self._session = requests.Session()
        self._session.trust_env = False

    def health(self) -> OceanGraphResponse:
        self._require_network()
        url = self._endpoint_url("/api/health")
        response = self._session.get(url, timeout=self.config.timeout)
        return OceanGraphResponse(response.status_code, _decode_response(response), _request_id(response))

    def auth_status(self) -> OceanGraphResponse:
        return self._get_authenticated("/api/auth/me")

    def auth_usage(self) -> OceanGraphResponse:
        return self._get_authenticated("/api/auth/usage")

    def search_papers(
        self,
        query: str,
        top_k: int,
        extra_body: Optional[Dict[str, Any]] = None,
    ) -> OceanGraphResponse:
        return self._post_search("/v1/search", query, top_k, extra_body=extra_body)

    def search_events(
        self,
        query: str,
        top_k: int,
        extra_body: Optional[Dict[str, Any]] = None,
    ) -> OceanGraphResponse:
        return self._post_search("/v1/search/news", query, top_k, extra_body=extra_body)

    def _get_authenticated(self, endpoint: str) -> OceanGraphResponse:
        self._require_network()
        if not self.config.has_api_key:
            raise OceanGraphClientError(
                "OCEANGRAPH_API_KEY is required for authenticated commands."
            )
        url = self._endpoint_url(endpoint)
        response = self._session.get(url, headers=self._auth_headers(), timeout=self.config.timeout)
        return OceanGraphResponse(response.status_code, _decode_response(response), _request_id(response))

    def _post_search(
        self,
        endpoint: str,
        query: str,
        top_k: int,
        *,
        extra_body: Optional[Dict[str, Any]] = None,
    ) -> OceanGraphResponse:
        self._require_network()
        if not self.config.has_api_key:
            raise OceanGraphClientError(
                "OCEANGRAPH_API_KEY is required for search commands."
            )
        body: Dict[str, Any] = {"query": query, "top_k": int(top_k)}
        if extra_body:
            body.update({key: value for key, value in extra_body.items() if value not in (None, "", [])})
        return self.post_json(endpoint, body, auth_token=self.config.api_key)

    def post_json(self, endpoint: str, body: Dict[str, Any], *, auth_token: Optional[str] = None,
                  max_retries: int = 1, retry_base_seconds: float = 1.0,
                  strict_json: bool = False) -> OceanGraphResponse:
        """Shared JSON transport for research searches and forecast context/auth."""
        self._require_network()
        url = self._endpoint_url(endpoint)
        headers = {"Content-Type": "application/json"}
        if auth_token:
            headers["Authorization"] = "Bearer " + auth_token
        attempts = max(1, int(max_retries))
        for attempt in range(attempts):
            try:
                response = self._session.post(url, json=body, headers=headers, timeout=self.config.timeout)
            except requests.RequestException:
                if attempt + 1 == attempts:
                    raise
            else:
                if response.status_code not in {429, 500, 502, 503, 504} or attempt + 1 == attempts:
                    try:
                        data = response.json()
                    except ValueError:
                        if strict_json:
                            raise OceanGraphClientError("OceanGraph returned a non-JSON response.")
                        data = {"text": response.text}
                    return OceanGraphResponse(response.status_code, data, _request_id(response))
            time.sleep(max(0.0, retry_base_seconds) * (2 ** attempt))

    def _require_network(self) -> None:
        if not self.config.allows_network:
            raise OceanGraphClientError(
                "Network access is disabled by the OceanGraph offline policy."
            )

    def _endpoint_url(self, endpoint: str) -> str:
        base = self.config.api_base_url.strip()
        parsed = urlsplit(base)
        if not base or parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise OceanGraphClientError(
                "Configure OCEANGRAPH_API_BASE_URL with the service URL before online commands."
            )
        return base.rstrip("/") + endpoint

    def _auth_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }


def _decode_response(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return {"text": response.text}


def _request_id(response: requests.Response) -> Optional[str]:
    headers = {
        str(key).lower(): value
        for key, value in getattr(response, "headers", {}).items()
    }
    for name in ("x-request-id", "x-trace-id", "request-id", "traceparent"):
        value = str(headers.get(name) or "").strip()
        if value:
            return value[:256]
    return None
