from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import resources
import json
from typing import Any, Dict, Mapping, Optional, Protocol, Tuple

import requests

from .client import OceanGraphClient
from .evidence import EVIDENCE_SCHEMA_VERSION, NEWS_SOURCE, PAPER_SOURCE, normalize_evidence


PAPER_SEARCH = "papers"
EVENT_SEARCH = "events"
SUPPORTED_SEARCH_KINDS = (PAPER_SEARCH, EVENT_SEARCH)
PACKAGED_FIXTURE_SOURCE = "local-fixture"
PACKAGED_FIXTURE_SNAPSHOT = "packaged-demo-v1"


@dataclass(frozen=True)
class SearchRequest:
    query: str
    kind: str
    top_k: int = 5
    filters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("Search query must not be empty.")
        if self.kind not in SUPPORTED_SEARCH_KINDS:
            raise ValueError(f"Unsupported search kind: {self.kind}")
        if int(self.top_k) < 1:
            raise ValueError("top_k must be at least 1.")


@dataclass(frozen=True)
class SourceError:
    code: str
    message: str
    retryable: bool = False
    details: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SourceCapabilities:
    name: str
    search_kinds: Tuple[str, ...]
    fetch_by_id: bool
    health_check: bool
    local: bool
    requires_api_key: bool
    source_version: str

    def supports_search(self, kind: str) -> bool:
        return kind in self.search_kinds


@dataclass
class SourceResult:
    provider: str
    logical_source: str
    status: str
    raw_response: Any
    evidence: Dict[str, Any]
    provenance: Dict[str, Any]
    http_status: Optional[int] = None
    error: Optional[SourceError] = None
    provider_request_id: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.status == "success" and self.error is None


class EvidenceSource(Protocol):
    name: str

    def search(self, request: SearchRequest) -> SourceResult:
        ...

    def fetch(self, identifier: str) -> SourceResult:
        ...

    def health(self) -> SourceResult:
        ...

    def capabilities(self) -> SourceCapabilities:
        ...


class HostedOceanGraphSource:
    name = "hosted"
    source_version = "v1"

    def __init__(self, client: OceanGraphClient):
        self.client = client

    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(
            name=self.name,
            search_kinds=SUPPORTED_SEARCH_KINDS,
            fetch_by_id=False,
            health_check=True,
            local=False,
            requires_api_key=True,
            source_version=self.source_version,
        )

    def search(self, request: SearchRequest) -> SourceResult:
        logical_source = _logical_source(request.kind)
        retrieved_at = _utc_now_iso()
        try:
            if request.kind == PAPER_SEARCH:
                response = self.client.search_papers(
                    request.query,
                    request.top_k,
                    extra_body=dict(request.filters),
                )
                response_field = "evidence"
            else:
                response = self.client.search_events(
                    request.query,
                    request.top_k,
                    extra_body=dict(request.filters),
                )
                response_field = "news"
        except requests.Timeout as exc:
            return self._request_error(
                logical_source,
                retrieved_at,
                code="timeout",
                message=str(exc),
                retryable=True,
            )
        except requests.ConnectionError as exc:
            return self._request_error(
                logical_source,
                retrieved_at,
                code="connection_error",
                message=str(exc),
                retryable=True,
            )
        except requests.RequestException as exc:
            return self._request_error(
                logical_source,
                retrieved_at,
                code="request_error",
                message=str(exc),
                retryable=False,
            )

        provenance = self._provenance(logical_source, retrieved_at)
        if not 200 <= response.status_code < 300:
            message = f"HTTP {response.status_code}"
            return SourceResult(
                provider=self.name,
                logical_source=logical_source,
                status="error",
                raw_response=response.data,
                evidence=_empty_evidence(),
                http_status=response.status_code,
                error=SourceError(
                    code=f"http_{response.status_code}",
                    message=message,
                    retryable=response.status_code == 429 or response.status_code >= 500,
                    details={
                        "provider_request_id": getattr(response, "request_id", None),
                        "provider_request_id_status": "provided" if getattr(response, "request_id", None) else "not_returned",
                    },
                ),
                provenance=provenance,
                provider_request_id=getattr(response, "request_id", None),
            )

        evidence = normalize_evidence(response.data, logical_source)
        _attach_item_provenance(
            evidence,
            provenance=provenance,
            response_field=response_field,
        )
        return SourceResult(
            provider=self.name,
            logical_source=logical_source,
            status="success",
            raw_response=response.data,
            evidence=evidence,
            http_status=response.status_code,
            provenance=provenance,
            provider_request_id=getattr(response, "request_id", None),
        )

    def fetch(self, identifier: str) -> SourceResult:
        return _unsupported_result(
            provider=self.name,
            logical_source="document",
            source_version=self.source_version,
            operation="fetch",
            message="The hosted OceanGraph source does not expose fetch-by-id.",
        )

    def health(self) -> SourceResult:
        retrieved_at = _utc_now_iso()
        provenance = self._provenance("service", retrieved_at)
        try:
            response = self.client.health()
        except requests.RequestException as exc:
            return self._request_error(
                "service",
                retrieved_at,
                code="request_error",
                message=str(exc),
                retryable=True,
            )
        ok = 200 <= response.status_code < 300
        return SourceResult(
            provider=self.name,
            logical_source="service",
            status="success" if ok else "error",
            raw_response=response.data,
            evidence=_empty_evidence(),
            http_status=response.status_code,
            error=None
            if ok
            else SourceError(
                code=f"http_{response.status_code}",
                message=f"HTTP {response.status_code}",
                retryable=response.status_code == 429 or response.status_code >= 500,
                details={
                    "provider_request_id": getattr(response, "request_id", None),
                    "provider_request_id_status": "provided" if getattr(response, "request_id", None) else "not_returned",
                },
            ),
            provenance=provenance,
            provider_request_id=getattr(response, "request_id", None),
        )

    def _request_error(
        self,
        logical_source: str,
        retrieved_at: str,
        *,
        code: str,
        message: str,
        retryable: bool,
    ) -> SourceResult:
        return SourceResult(
            provider=self.name,
            logical_source=logical_source,
            status="error",
            raw_response={"error": message},
            evidence=_empty_evidence(),
            http_status=None,
            error=SourceError(
                code=code,
                message=message,
                retryable=retryable,
                details={
                    "provider_request_id": None,
                    "provider_request_id_status": "unavailable_before_headers",
                },
            ),
            provenance=self._provenance(logical_source, retrieved_at),
        )

    def _provenance(self, logical_source: str, retrieved_at: str) -> Dict[str, Any]:
        return {
            "provider": self.name,
            "logical_source": logical_source,
            "source_version": self.source_version,
            "snapshot": None,
            "retrieved_at": retrieved_at,
        }


class FixtureEvidenceSource:
    name = "fixture"
    source_version = "fixture-v1"

    def __init__(
        self,
        fixtures: Mapping[str, Any],
        *,
        documents: Optional[Mapping[str, Any]] = None,
        name: str = "fixture",
        snapshot: str = "test-snapshot",
        citable: Optional[bool] = None,
        purpose: str = "",
        unavailable_reason: str = "",
    ):
        self.name = name
        self._fixtures = dict(fixtures)
        self._documents = dict(documents or {})
        self._snapshot = snapshot
        self._citable = citable
        self._purpose = purpose
        self._unavailable_reason = unavailable_reason

    def capabilities(self) -> SourceCapabilities:
        search_kinds = tuple(
            kind for kind in SUPPORTED_SEARCH_KINDS if kind in self._fixtures
        )
        return SourceCapabilities(
            name=self.name,
            search_kinds=search_kinds,
            fetch_by_id=bool(self._documents),
            health_check=True,
            local=True,
            requires_api_key=False,
            source_version=self.source_version,
        )

    def search(self, request: SearchRequest) -> SourceResult:
        logical_source = _logical_source(request.kind)
        retrieved_at = _utc_now_iso()
        provenance = self._provenance(logical_source, retrieved_at)
        if request.kind not in self._fixtures:
            return SourceResult(
                provider=self.name,
                logical_source=logical_source,
                status="error",
                raw_response={},
                evidence=_empty_evidence(),
                error=SourceError(
                    code="capability_unavailable",
                    message=self._unavailable_reason or f"Fixture source does not support {request.kind} search.",
                ),
                provenance=provenance,
            )
        raw_response = self._fixtures[request.kind]
        evidence = normalize_evidence(raw_response, logical_source)
        evidence["items"] = evidence.get("items", [])[: request.top_k]
        _attach_item_provenance(
            evidence,
            provenance=provenance,
            response_field="evidence" if request.kind == PAPER_SEARCH else "news",
        )
        return SourceResult(
            provider=self.name,
            logical_source=logical_source,
            status="success",
            raw_response=raw_response,
            evidence=evidence,
            http_status=None,
            provenance=provenance,
        )

    def fetch(self, identifier: str) -> SourceResult:
        retrieved_at = _utc_now_iso()
        provenance = self._provenance("document", retrieved_at)
        if not self._documents:
            return _unsupported_result(
                provider=self.name,
                logical_source="document",
                source_version=self.source_version,
                operation="fetch",
                message="Fixture source has no document collection.",
                snapshot=self._snapshot,
                retrieved_at=retrieved_at,
            )
        if identifier not in self._documents:
            return SourceResult(
                provider=self.name,
                logical_source="document",
                status="error",
                raw_response={},
                evidence=_empty_evidence(),
                error=SourceError(
                    code="not_found",
                    message=f"Fixture document not found: {identifier}",
                ),
                provenance=provenance,
            )
        return SourceResult(
            provider=self.name,
            logical_source="document",
            status="success",
            raw_response=self._documents[identifier],
            evidence=_empty_evidence(),
            provenance=provenance,
        )

    def health(self) -> SourceResult:
        if self._unavailable_reason:
            return _unsupported_result(
                provider=self.name, logical_source="service", source_version=self.source_version,
                operation="health", message=self._unavailable_reason, snapshot=self._snapshot,
            )
        provenance = self._provenance("service", _utc_now_iso())
        return SourceResult(
            provider=self.name,
            logical_source="service",
            status="success",
            raw_response={"status": "ok", "local": True},
            evidence=_empty_evidence(),
            provenance=provenance,
        )

    def _provenance(self, logical_source: str, retrieved_at: str) -> Dict[str, Any]:
        provenance = {
            "provider": self.name,
            "logical_source": logical_source,
            "source_version": self.source_version,
            "snapshot": self._snapshot,
            "retrieved_at": retrieved_at,
        }
        if self._citable is not None:
            provenance["citable"] = self._citable
        if self._purpose:
            provenance["purpose"] = self._purpose
        return provenance


class EvidenceSourceRegistry:
    def __init__(self) -> None:
        self._sources: Dict[str, EvidenceSource] = {}

    def register(self, source: EvidenceSource, *, replace: bool = False) -> None:
        if source.name in self._sources and not replace:
            raise ValueError(f"Evidence source already registered: {source.name}")
        self._sources[source.name] = source

    def get(self, name: str) -> EvidenceSource:
        try:
            return self._sources[name]
        except KeyError as exc:
            available = ", ".join(self.names()) or "none"
            raise ValueError(
                f"Unknown evidence source: {name}. Available sources: {available}."
            ) from exc

    def names(self) -> Tuple[str, ...]:
        return tuple(sorted(self._sources))

    def capabilities(self) -> Dict[str, SourceCapabilities]:
        return {name: self._sources[name].capabilities() for name in self.names()}


def build_packaged_fixture_source() -> FixtureEvidenceSource:
    data_root = resources.files("oceangraph").joinpath("data", "offline")
    if not all(data_root.joinpath(name).is_file() for name in ("paper_demo.json", "news_demo.json")):
        return FixtureEvidenceSource(
            {}, name=PACKAGED_FIXTURE_SOURCE, snapshot="not-packaged", citable=False,
            purpose="software-demonstration",
            unavailable_reason="Offline demonstration data is not included in this distribution. Use the hosted source for retrieval or --plan-only for a local preview.",
        )
    paper = json.loads(data_root.joinpath("paper_demo.json").read_text(encoding="utf-8"))
    news = json.loads(data_root.joinpath("news_demo.json").read_text(encoding="utf-8"))
    return FixtureEvidenceSource(
        {
            PAPER_SEARCH: paper,
            EVENT_SEARCH: news,
        },
        name=PACKAGED_FIXTURE_SOURCE,
        snapshot=PACKAGED_FIXTURE_SNAPSHOT,
        citable=False,
        purpose="software-demonstration",
    )


def _logical_source(kind: str) -> str:
    if kind == PAPER_SEARCH:
        return PAPER_SOURCE
    if kind == EVENT_SEARCH:
        return NEWS_SOURCE
    raise ValueError(f"Unsupported search kind: {kind}")


def _empty_evidence() -> Dict[str, Any]:
    return {"schema_version": EVIDENCE_SCHEMA_VERSION, "items": []}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _attach_item_provenance(
    evidence: Dict[str, Any],
    *,
    provenance: Mapping[str, Any],
    response_field: str,
) -> None:
    for index, item in enumerate(evidence.get("items", [])):
        item["provenance"] = {
            **dict(provenance),
            "raw_id": _raw_id(item),
            "raw_locator": f"{response_field}[{index}]",
        }


def _raw_id(item: Mapping[str, Any]) -> str:
    paper = item.get("paper") if isinstance(item.get("paper"), dict) else {}
    news = item.get("news") if isinstance(item.get("news"), dict) else {}
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    return str(
        paper.get("section_id")
        or paper.get("paper_id")
        or news.get("article_id")
        or news.get("event_id")
        or raw.get("id")
        or ""
    )


def _unsupported_result(
    *,
    provider: str,
    logical_source: str,
    source_version: str,
    operation: str,
    message: str,
    snapshot: Optional[str] = None,
    retrieved_at: Optional[str] = None,
) -> SourceResult:
    return SourceResult(
        provider=provider,
        logical_source=logical_source,
        status="error",
        raw_response={},
        evidence=_empty_evidence(),
        error=SourceError(code="capability_unavailable", message=message),
        provenance={
            "provider": provider,
            "logical_source": logical_source,
            "source_version": source_version,
            "snapshot": snapshot,
            "retrieved_at": retrieved_at or _utc_now_iso(),
            "operation": operation,
        },
    )
