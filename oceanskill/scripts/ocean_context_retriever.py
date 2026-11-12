#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ocean Knowledge Retriever - Paper/Wiki + News/Event evidence context."""

import calendar
import hashlib
import importlib.util
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


OCEANGRAPH_BASE_URL = ""
DEFAULT_TOP_K = 4
DEFAULT_NEWS_TOP_K = 6
MAX_NEWS_TOP_K = 8
DEFAULT_TIMEOUT = 500
DEFAULT_CONTEXT_CHAR_BUDGET = 20000
DEFAULT_TOPIC_CHAR_BUDGET = 2400
DEFAULT_PAPER_ITEMS_PER_TOPIC = 3
DEFAULT_NEWS_ITEMS_PER_TOPIC = 4
DEFAULT_QUERY_PLAN_TOP_K = 3
DEFAULT_INITIAL_PAPER_QUERY_LIMIT = 9
DEFAULT_INITIAL_BASELINE_QUERY_LIMIT = 1
DEFAULT_INITIAL_NEWS_QUERY_LIMIT = 2
DEFAULT_TARGETED_PAPER_QUERY_LIMIT = 4
DEFAULT_TARGETED_NEWS_QUERY_LIMIT = 2
DEFAULT_NEWS_FALLBACKS_PER_ZERO_QUERY = 0
DEFAULT_NEWS_RECOVERY_QUERY_LIMIT = 1
DEFAULT_SUPPLEMENTAL_QUERY_LIMIT = 2
DEFAULT_HTTP_MAX_RETRIES = 3
DEFAULT_HTTP_RETRY_BASE_SECONDS = 1.0
RETRIEVER_SCHEMA_VERSION = "oceangraph_retrieval_run.v6"
QUERY_CONTRACT_VERSION = "oceangraph_query_contract.v4"
CANDIDATE_INVENTORY_VERSION = "evidence_candidate_inventory.v3"
DEFAULT_OCEANSKILL_PROMPT_VERSION = "oceanskill.v1"

REQUESTED_QUERY_VARIABLE_MAP = {
    "sea surface temperature": ["sst"],
    "sst": ["sst"],
    "subsurface temperature": ["thetao"],
    "upper-ocean temperature": ["thetao"],
    "thetao": ["thetao"],
    "salinity": ["so"],
    "surface salinity": ["so"],
    "so": ["so"],
    "sea surface height": ["zos"],
    "ssh": ["zos"],
    "zos": ["zos"],
    "surface currents": ["surface_current_speed", "uo", "vo"],
    "surface current": ["surface_current_speed", "uo", "vo"],
    "surface current speed": ["surface_current_speed"],
    "current speed": ["surface_current_speed"],
    "zonal current": ["uo"],
    "meridional current": ["vo"],
    "uo": ["uo"],
    "vo": ["vo"],
}


def _sha256_json(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_oceangraph_config() -> dict[str, Any]:
    """Load OceanGraph config from retriever_config.py or environment."""
    local_config = None
    config_path = Path(__file__).resolve().parent / "retriever_config.py"
    if config_path.exists():
        spec = importlib.util.spec_from_file_location("ocean_context_retriever_config", config_path)
        if spec is not None and spec.loader is not None:
            local_config = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(local_config)

    def value(attr: str, env_name: str, default: str = "") -> str:
        if local_config is not None and hasattr(local_config, attr):
            item = getattr(local_config, attr)
            if item not in (None, ""):
                return str(item)
        item = os.getenv(env_name)
        if item not in (None, ""):
            return item
        return default

    return {
        "base_url": value("OCEANGRAPH_BASE_URL", "OCEANGRAPH_BASE_URL", OCEANGRAPH_BASE_URL),
        "token": value("OCEANGRAPH_TOKEN", "OCEANGRAPH_TOKEN", ""),
        "name": value("OCEANGRAPH_NAME", "OCEANGRAPH_NAME", "OceanSkill Forecast"),
        "email": value("OCEANGRAPH_EMAIL", "OCEANGRAPH_EMAIL", ""),
        "organization": value("OCEANGRAPH_ORGANIZATION", "OCEANGRAPH_ORGANIZATION", "OceanSkill"),
        "use_case": value("OCEANGRAPH_USE_CASE", "OCEANGRAPH_USE_CASE", "Paper and news RAG search for ocean forecast reports"),
        "email_code": value("OCEANGRAPH_EMAIL_CODE", "OCEANGRAPH_EMAIL_CODE", ""),
        "auto_send_code": value("OCEANGRAPH_AUTO_SEND_CODE", "OCEANGRAPH_AUTO_SEND_CODE", "false").lower() in ("1", "true", "yes", "on"),
        "timeout": int(value("OCEANGRAPH_TIMEOUT_SECONDS", "OCEANGRAPH_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT))),
        "http_max_retries": int(value("OCEANGRAPH_HTTP_MAX_RETRIES", "OCEANGRAPH_HTTP_MAX_RETRIES", str(DEFAULT_HTTP_MAX_RETRIES))),
        "http_retry_base_seconds": float(value("OCEANGRAPH_HTTP_RETRY_BASE_SECONDS", "OCEANGRAPH_HTTP_RETRY_BASE_SECONDS", str(DEFAULT_HTTP_RETRY_BASE_SECONDS))),
        "context_char_budget": int(value("OCEAN_CONTEXT_CHAR_BUDGET", "OCEAN_CONTEXT_CHAR_BUDGET", str(DEFAULT_CONTEXT_CHAR_BUDGET))),
        "topic_char_budget": int(value("OCEAN_CONTEXT_TOPIC_CHAR_BUDGET", "OCEAN_CONTEXT_TOPIC_CHAR_BUDGET", str(DEFAULT_TOPIC_CHAR_BUDGET))),
        "compact_paper_items": int(value("OCEAN_CONTEXT_PAPER_ITEMS_PER_TOPIC", "OCEAN_CONTEXT_PAPER_ITEMS_PER_TOPIC", str(DEFAULT_PAPER_ITEMS_PER_TOPIC))),
        "compact_news_items": int(value("OCEAN_CONTEXT_NEWS_ITEMS_PER_TOPIC", "OCEAN_CONTEXT_NEWS_ITEMS_PER_TOPIC", str(DEFAULT_NEWS_ITEMS_PER_TOPIC))),
    }


REGION_QUERY_NAMES = {
    "黑潮延伸体": "Kuroshio Extension",
    "赤道太平洋": "Equatorial Pacific",
    "Niño3.4 区": "Niño 3.4 region",
    "西太平洋暖池": "Western Pacific Warm Pool",
    "南海": "South China Sea",
    "东海": "East China Sea",
    "黄海": "Yellow Sea",
    "日本以东": "east of Japan",
    "北印度洋": "North Indian Ocean",
    "阿拉伯海": "Arabian Sea",
    "孟加拉湾": "Bay of Bengal",
    "自定义区域": "custom regional ocean domain",
}


@dataclass(frozen=True)
class EvidenceTopic:
    """One OceanGraph search topic."""

    title: str
    query: str
    endpoint: str
    time_range: Optional[str] = None
    top_k: int = DEFAULT_TOP_K
    purpose: Optional[str] = None
    query_role: Optional[str] = None
    event_class: Optional[str] = None
    support_anchor_groups: tuple[tuple[str, ...], ...] = ()
    required_year: Optional[str] = None


@dataclass(frozen=True)
class TopicResult:
    """Formatted raw and candidate result for one topic."""

    raw_markdown: str
    candidate_markdown: str
    compact_markdown: str
    raw_count: int
    candidate_count: int
    failed: bool = False
    status: str = "usable"
    recovery_queries: tuple[str, ...] = ()
    fallback_details: tuple[dict[str, Any], ...] = ()
    api_call_count: int = 1
    query_fingerprint: Optional[str] = None
    response_sha256: Optional[str] = None
    snapshot_path: Optional[str] = None
    snapshot_reused: bool = False
    candidate_records: tuple[dict[str, Any], ...] = ()
    direct_usable_count: int = 0
    context_usable_count: int = 0


class OceanGraphClient:
    """Minimal OceanGraph API client using stdlib HTTP."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout: Optional[int] = None,
        token: Optional[str] = None,
        name: Optional[str] = None,
        email: Optional[str] = None,
        organization: Optional[str] = None,
        use_case: Optional[str] = None,
        email_code: Optional[str] = None,
        auto_send_code: Optional[bool] = None,
        max_retries: Optional[int] = None,
        retry_base_seconds: Optional[float] = None,
    ):
        config = _load_oceangraph_config()
        self.base_url = (base_url or config.get("base_url") or OCEANGRAPH_BASE_URL).rstrip("/")
        self.timeout = int(timeout or config.get("timeout") or DEFAULT_TIMEOUT)
        self._token: Optional[str] = token or config.get("token") or None
        self.name = name or config.get("name") or "OceanSkill Forecast"
        self.email = email or config.get("email") or ""
        self.organization = organization or config.get("organization") or "OceanSkill"
        self.use_case = use_case or config.get("use_case") or "Paper and news RAG search for ocean forecast reports"
        self.email_code = email_code or config.get("email_code") or ""
        self.auto_send_code = bool(config.get("auto_send_code")) if auto_send_code is None else bool(auto_send_code)
        self.max_retries = max(1, int(max_retries or config.get("http_max_retries") or DEFAULT_HTTP_MAX_RETRIES))
        self.retry_base_seconds = max(
            0.0,
            float(retry_base_seconds or config.get("http_retry_base_seconds") or DEFAULT_HTTP_RETRY_BASE_SECONDS),
        )

    def _post_json(self, path: str, payload: dict[str, Any], token: Optional[str] = None) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}{path}", data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")

        raw = ""
        for attempt in range(self.max_retries):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8", errors="replace")
                break
            except urllib.error.HTTPError as exc:
                error_raw = exc.read().decode("utf-8", errors="replace")
                try:
                    error_payload = json.loads(error_raw)
                except json.JSONDecodeError:
                    error_payload = {"raw": error_raw[:500]}
                retryable = exc.code in {429, 500, 502, 503, 504}
                if retryable and attempt + 1 < self.max_retries:
                    time.sleep(self.retry_base_seconds * (2 ** attempt))
                    continue
                raise RuntimeError(f"OceanGraph HTTP {exc.code}: {error_payload}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt + 1 < self.max_retries:
                    time.sleep(self.retry_base_seconds * (2 ** attempt))
                    continue
                raise RuntimeError(f"OceanGraph connection failed: {exc}") from exc

        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"OceanGraph returned non-JSON response: {raw[:500]}") from exc

    def get_token(self) -> str:
        if self._token:
            return self._token
        if not self.email:
            raise RuntimeError(
                "OceanGraph token is not configured. Set OCEANGRAPH_TOKEN, or set "
                "OCEANGRAPH_EMAIL and OCEANGRAPH_EMAIL_CODE to create a token."
            )
        if not self.email_code:
            if self.auto_send_code:
                self.send_email_code()
                raise RuntimeError(
                    f"OceanGraph verification code sent to {self.email}. Set "
                    "OCEANGRAPH_EMAIL_CODE in retriever_config.py and rerun."
                )
            raise RuntimeError(
                "OceanGraph email verification code is required. Call "
                "send_oceangraph_email_code() first, then set OCEANGRAPH_EMAIL_CODE."
            )

        payload = self._post_json("/api/auth/token", {
            "name": self.name,
            "email": self.email,
            "organization": self.organization,
            "useCase": self.use_case,
            "emailCode": self.email_code,
        })
        token = payload.get("token")
        if not token:
            raise RuntimeError("OceanGraph token response did not include token")
        self._token = token
        return token

    def send_email_code(self) -> dict[str, Any]:
        """Request an OceanGraph email verification code."""
        if not self.email:
            raise RuntimeError("OCEANGRAPH_EMAIL is required before sending an OceanGraph verification code")
        return self._post_json("/api/auth/send-code", {"email": self.email})

    def search_paper(self, query: str, top_k: int = DEFAULT_TOP_K, time_range: Optional[str] = None) -> dict[str, Any]:
        return self._search("/v1/search", query=query, top_k=top_k, time_range=time_range)

    def search_news(self, query: str, top_k: int = DEFAULT_TOP_K, time_range: Optional[str] = None) -> dict[str, Any]:
        return self._search("/v1/search/news", query=query, top_k=top_k, time_range=time_range)

    def _search(self, endpoint: str, query: str, top_k: int, time_range: Optional[str]) -> dict[str, Any]:
        query = (query or "").strip()
        if not query:
            raise ValueError("OceanGraph query must be non-empty")
        payload: dict[str, Any] = {"query": query, "top_k": int(top_k)}
        if time_range:
            payload["time_range"] = str(time_range)
        return self._post_json(endpoint, payload, token=self.get_token())

    def search(self, query: str) -> dict[str, Any]:
        """Legacy paper/Wiki search helper."""
        return self.search_paper(query)


class OceanContextRetriever:
    REGION_MECHANISM_TERMS = {
        "western north pacific": [
            "Kuroshio western boundary current separation eddies",
            "subtropical gyre evaporation salinity tongue",
            "Yangtze Changjiang river plume precipitation freshening",
            "tropical warm pool trade-wind equatorial currents",
        ],
        "gulf stream and northwest atlantic": [
            "Gulf Stream Cape Hatteras separation front current shear eddies",
            "shelf freshwater river plume salinity stratification",
            "dynamic height geostrophic current sea level gradient",
            "SST front atmospheric stability fog weather pathway",
        ],
        "south china sea": [
            "monsoon transition wind stress Ekman transport basin gyre",
            "coastal upwelling vertical mixing warm advection",
            "river discharge precipitation freshwater plume salinity",
            "South China Sea Monsoon Experiment SCSMEX",
        ],
        "baltic sea": [
            "permanent halocline river runoff brackish stratification",
            "Danish Straits saline inflow basin exchange",
            "wind-driven sea level geostrophic cyclonic circulation",
            "winter stratification coastal sea ice mixing",
        ],
        "barents sea": [
            "Atlantic Water Arctic Water Polar Front salinity contrast",
            "sea ice melt river runoff surface freshening stratification",
            "shelf break topographic steering cyclonic circulation",
            "Atlantic heat transport ice-free southern Barents Sea",
        ],
        "equatorial pacific": [
            "trade winds cold tongue equatorial upwelling thermocline",
            "Kelvin waves Rossby waves sea surface height adjustment",
            "barrier layer precipitation evaporation salinity",
            "ENSO warm water accumulation zonal current reversal",
        ],
        "eastern tropical indian ocean": [
            "positive Indian Ocean Dipole east-west SST gradient",
            "equatorial Kelvin waves monsoon currents upwelling",
            "river discharge precipitation salinity stratification",
            "seasonal clear-sky heating vertical mixing",
        ],
        "mediterranean sea": [
            "evaporation salinity eastern western basin exchange",
            "winter heat loss deep convection mixed layer",
            "Atlantic inflow freshwater input coastal salinity",
            "steric sea level atmospheric pressure wind coastal pathway",
        ],
    }
    REGION_VARIABLE_MECHANISMS = {
        "western north pacific": {
            "sst": "Kuroshio warm pool poleward heat advection seasonal heating",
            "so": "Yangtze Changjiang river plume precipitation subtropical evaporation salinity tongue",
            "zos": "subtropical gyre dynamic height Kuroshio recirculation",
            "current": "Kuroshio separation western boundary current shear eddies trade-wind currents",
        },
        "gulf stream and northwest atlantic": {
            "sst": "Gulf Stream front warm advection cross-current temperature gradient",
            "so": "warm saline subtropical water shelf freshwater plume stratification",
            "zos": "dynamic height pressure gradient geostrophic Gulf Stream circulation",
            "current": "Cape Hatteras separation current shear meanders eddies",
        },
        "south china sea": {
            "sst": "monsoon transition solar heating coastal upwelling vertical mixing warm advection",
            "so": "river discharge precipitation freshwater plume saline advection",
            "zos": "monsoon wind stress Ekman pumping basin gyre dynamic height",
            "current": "monsoon wind stress Ekman transport basin-scale cyclonic gyre",
        },
        "baltic sea": {
            "sst": "seasonal heating cooling winter stratification vertical mixing",
            "so": "river runoff permanent halocline Danish Straits saline inflow",
            "zos": "wind-driven sea level pressure gradient geostrophic cyclonic circulation",
            "current": "wind forcing sea-level gradients gyres Danish Straits exchange",
        },
        "barents sea": {
            "sst": "Atlantic Water heat transport Arctic Water sea ice Polar Front",
            "so": "Atlantic Arctic salinity contrast ice melt river runoff freshening",
            "zos": "shelf-break dynamic height topographic steering cyclonic circulation",
            "current": "Atlantic inflow shelf-break current topographic steering Polar Front",
        },
        "equatorial pacific": {
            "sst": "cold tongue thermocline equatorial upwelling ENSO warm water accumulation",
            "so": "barrier layer precipitation evaporation freshwater stratification",
            "zos": "Kelvin Rossby wave adjustment thermocline tilt dynamic height",
            "current": "trade winds equatorial currents Kelvin waves zonal current reversal",
        },
        "eastern tropical indian ocean": {
            "sst": "positive Indian Ocean Dipole east-west SST gradient upwelling clear-sky heating",
            "so": "river discharge precipitation evaporation salinity stratification",
            "zos": "equatorial Kelvin waves IOD thermocline dynamic height",
            "current": "monsoon currents equatorial jets Kelvin wave adjustment",
        },
        "mediterranean sea": {
            "sst": "air-sea heat flux summer heating winter heat loss deep convection",
            "so": "evaporation freshwater input Atlantic inflow eastern western basin exchange",
            "zos": "steric height atmospheric pressure wind basin circulation",
            "current": "basin exchange geostrophic currents mesoscale eddies wind forcing",
        },
    }

    REGION_VARIABLE_QUERY_TAILS = {
        "western north pacific": {
            "sst": "sea surface temperature Kuroshio heat advection vertical mixing",
            "so": "surface salinity river plume evaporation advection",
            "zos": "sea surface height Kuroshio geostrophic adjustment",
            "current": "surface currents Kuroshio wind stress eddies",
        },
        "gulf stream and northwest atlantic": {
            "sst": "sea surface temperature Gulf Stream heat advection front",
            "so": "surface salinity subtropical water freshwater plume stratification",
            "zos": "sea surface height Gulf Stream geostrophic adjustment",
            "current": "surface currents Gulf Stream separation eddies",
        },
        "south china sea": {
            "sst": "sea surface temperature advection vertical entrainment",
            "so": "surface salinity freshwater advection vertical mixing",
            "zos": "sea surface height monsoon geostrophic adjustment",
            "current": "surface currents monsoon wind stress Ekman transport",
        },
        "baltic sea": {
            "sst": "sea surface temperature seasonal cooling vertical mixing",
            "so": "surface salinity river runoff halocline saline inflow",
            "zos": "sea surface height wind stress geostrophic adjustment",
            "current": "surface currents wind forcing Danish Straits exchange",
        },
        "barents sea": {
            "sst": "sea surface temperature Atlantic Water advection vertical mixing",
            "so": "surface salinity Arctic Water sea ice melt stratification",
            "zos": "sea surface height shelf break geostrophic adjustment",
            "current": "surface currents Atlantic inflow topographic steering",
        },
        "equatorial pacific": {
            "sst": "sea surface temperature equatorial upwelling thermocline",
            "so": "surface salinity precipitation barrier layer mixing",
            "zos": "sea surface height Kelvin Rossby wave adjustment",
            "current": "surface currents trade winds Kelvin waves",
        },
        "eastern tropical indian ocean": {
            "sst": "sea surface temperature upwelling heat advection",
            "so": "surface salinity precipitation evaporation stratification",
            "zos": "sea surface height Kelvin wave thermocline adjustment",
            "current": "surface currents monsoon equatorial jets",
        },
        "mediterranean sea": {
            "sst": "sea surface temperature air sea heat flux vertical mixing",
            "so": "surface salinity evaporation Atlantic inflow mixing",
            "zos": "sea surface height steric geostrophic adjustment",
            "current": "surface currents basin exchange wind forcing",
        },
    }

    VARIABLE_PRIMARY_QUERY_TAILS = {
        "sst": "sea surface temperature heat advection vertical mixing",
        "thetao": "upper ocean temperature heat advection vertical mixing",
        "so": "surface salinity freshwater advection mixing",
        "zos": "sea surface height geostrophic adjustment",
        "current": "surface currents wind stress geostrophic circulation",
    }

    VARIABLE_ORTHOGONAL_QUERY_TAILS = {
        "sst": "sea surface temperature air sea heat flux mixed layer",
        "thetao": "upper ocean temperature stratification entrainment mixed layer",
        "so": "surface salinity freshwater flux stratification",
        "zos": "sea surface height wind forcing steric response",
        "current": "surface currents topographic steering eddies",
    }

    REGION_SEASONAL_QUERY_TERMS = {
        "western north pacific": "seasonal monsoon Kuroshio warm pool PDO ocean response",
        "gulf stream and northwest atlantic": "seasonal air-sea heat flux NAO Gulf Stream ocean response",
        "south china sea": "northeast southwest monsoon transition wind forcing ocean response",
        "baltic sea": "seasonal heating cooling river runoff winter sea ice basin exchange",
        "barents sea": "Atlantic inflow seasonal sea ice Polar Front ocean response",
        "equatorial pacific": "ENSO trade winds thermocline equatorial wave adjustment",
        "eastern tropical indian ocean": "monsoon Indian Ocean Dipole Kelvin waves upwelling",
        "mediterranean sea": "seasonal heat flux evaporation winter mixing basin exchange",
    }

    NEWS_EVENT_QUERY_CATALOG = {
        "baltic sea": {
            "event_class": "baltic_ocean_monitoring",
            "queries": (
                "Baltic Sea marine monitoring {year} SST salinity currents SMHI HELCOM",
                "Baltic Sea seasonal ice ocean conditions SMHI FMI",
            ),
            "anchors": (
                ("baltic",),
                ("temperature", "salinity", "ice", "current", "ocean"),
                ("monitoring", "cruise", "report", "bulletin"),
            ),
            "recovery": "Baltic Sea {year} SMHI HELCOM marine monitoring",
        },
        "eastern tropical indian ocean": {
            "event_class": "indian_ocean_dipole",
            "queries": (
                "Bureau of Meteorology Indian Ocean Dipole {target_year} eastern tropical Indian Ocean",
            ),
            "anchors": (("indian ocean dipole", " iod "), ("positive",)),
            "recovery": "Bureau of Meteorology Indian Ocean Dipole {target_year}",
        },
        "equatorial pacific": {
            "event_class": "el_nino",
            "queries": ("NOAA CPC ENSO equatorial Pacific {target_year}",),
            "anchors": (("el nino", "el niño"),),
            "recovery": "equatorial Pacific ENSO NOAA CPC {target_year}",
        },
        "gulf stream and northwest atlantic": {
            "event_class": "north_atlantic_record_warmth",
            "queries": (
                "North Atlantic SST record marine heatwave Copernicus NOAA",
            ),
            "anchors": (
                ("north atlantic", "northeast atlantic"),
                ("temperature", "warm", "heat"),
                ("record", "unprecedented"),
            ),
            "recovery": "Atlantic ocean heat {context_year}",
        },
        "mediterranean sea": {
            "event_class": "mediterranean_record_warmth",
            "queries": ("Mediterranean Sea marine heatwave record SST Copernicus",),
            "anchors": (
                ("mediterranean",),
                ("sea", "ocean", "water"),
                ("temperature", "warm", "heat"),
                ("record", "highest", "all-time"),
            ),
            "recovery": "Mediterranean ocean heat {context_year}",
        },
        "barents sea": {
            "event_class": "barents_warm_anomaly",
            "queries": ("Barents Sea warm surface anomalies SST sea ice NOAA",),
            "anchors": (("barents",), ("temperature", "warm", "heat")),
            "recovery": "Barents Sea warming {context_year}",
        },
        "western north pacific": {
            "event_class": "western_north_pacific_event",
            "queries": (
                "Japan surrounding seas SST current monitoring JMA",
                "western Pacific typhoon {year}",
            ),
            "anchors": (
                ("japan", "western north pacific", "northwest pacific", "western pacific"),
                ("ocean", "sea", "water", "typhoon"),
                ("temperature", "warm", "heat", "typhoon"),
            ),
            "recovery": "western North Pacific ocean heat {context_year}",
        },
        "south china sea": {
            "event_class": "south_china_sea_public_conditions",
            "queries": (
                "South China Sea monsoon ENSO ocean conditions {target_year} official monitoring",
                "South China Sea typhoon SST currents {target_year} CMA PAGASA JMA",
            ),
            "anchors": (
                ("south china sea", "south china"),
                ("monsoon", "enso", "typhoon", "temperature", "ocean"),
            ),
            "recovery": "South China Sea {target_year} official marine monitoring",
        },
    }

    PAPER_PUBLIC_CONTEXT_CATALOG = {
        "baltic sea": {
            "event_class": "baltic_ice_season",
            "query": "Baltic Sea ice season climatology monitoring Finland",
            "anchors": (("baltic",), ("ice",)),
            "required_year": None,
            "recovery": "Baltic Sea ice climatology Finnish Meteorological Institute winter",
        },
        "barents sea": {
            "event_class": "barents_warm_observations",
            "query": "Barents Sea {context_year} sea surface temperature anomaly observations",
            "anchors": (("barents",), ("temperature", "warm", "heat")),
            "recovery": "Barents Sea warm observations Atlantic inflow sea ice",
        },
        "mediterranean sea": {
            "event_class": "mediterranean_record_observations",
            "query": "Mediterranean {context_year} sea surface temperature record observations",
            "anchors": (
                ("mediterranean",),
                ("sea", "ocean", "water"),
                ("temperature", "warm", "heat"),
                ("record", "highest", "all-time"),
            ),
            "recovery": "Mediterranean record sea surface temperature observations Copernicus",
        },
        "south china sea": {
            "event_class": "scsmex",
            "query": "South China Sea Monsoon Experiment SCSMEX 1998 monsoon winds surface currents mixing thermal structure",
            "anchors": (
                ("scsmex", "south china sea monsoon experiment"),
                ("monsoon",),
                ("wind",),
            ),
            "required_year": "1998",
            "recovery": "SCSMEX 1998 South China Sea summer monsoon surface wind observations",
        },
    }

    """Retrieve English scientific and news/event context for forecast reports."""

    def __init__(
        self,
        client: Optional[OceanGraphClient] = None,
        max_evidence_items: int = 4,
        evidence_chars: int = 2400,
        context_char_budget: Optional[int] = None,
        topic_char_budget: Optional[int] = None,
        compact_paper_items: Optional[int] = None,
        compact_news_items: Optional[int] = None,
    ):
        config = _load_oceangraph_config()
        self.client = client or OceanGraphClient()
        self.max_evidence_items = max_evidence_items
        self.evidence_chars = evidence_chars
        self.context_char_budget = int(context_char_budget or config.get("context_char_budget") or DEFAULT_CONTEXT_CHAR_BUDGET)
        self.topic_char_budget = int(topic_char_budget or config.get("topic_char_budget") or DEFAULT_TOPIC_CHAR_BUDGET)
        self.compact_paper_items = int(compact_paper_items or config.get("compact_paper_items") or DEFAULT_PAPER_ITEMS_PER_TOPIC)
        self.compact_news_items = int(compact_news_items or config.get("compact_news_items") or DEFAULT_NEWS_ITEMS_PER_TOPIC)
        self.latest_output_paths: dict[str, str] = {}

    @staticmethod
    def parse_date(target_date: str) -> datetime:
        try:
            return datetime.strptime(target_date, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(f"Invalid date: {target_date}; expected YYYY-MM-DD") from exc

    @staticmethod
    def _region_for_search(forecast_scope: Optional[dict]) -> Optional[tuple[str, str]]:
        if not forecast_scope or forecast_scope.get("scope_type") != "regional":
            return None
        region_name = forecast_scope.get("region_name") or "custom regional ocean domain"
        query_name = forecast_scope.get("region_query_name") or REGION_QUERY_NAMES.get(region_name, region_name)
        return region_name, query_name

    @staticmethod
    def _paper_time_range(date_obj: datetime) -> str:
        return f"2000/{date_obj.year}"

    @staticmethod
    def _normalize_requested_variables(requested_variables: Optional[list]) -> list[str]:
        normalized: list[str] = []
        for raw_value in requested_variables or []:
            key = " ".join(str(raw_value or "").casefold().split())
            mapped = REQUESTED_QUERY_VARIABLE_MAP.get(key)
            if mapped is None and key in {"sst", "thetao", "so", "zos", "surface_current_speed", "uo", "vo"}:
                mapped = [key]
            if mapped is None:
                raise ValueError(f"Unsupported requested ocean variable: {raw_value}")
            for variable in mapped:
                if variable not in normalized:
                    normalized.append(variable)
        return normalized

    @staticmethod
    def _news_time_range(date_obj: datetime) -> str:
        return f"{date_obj.year}/{date_obj.year}"

    @classmethod
    def _paper_topics_for(cls, date_obj: datetime, forecast_scope: Optional[dict]) -> list[EvidenceTopic]:
        year = date_obj.year
        month_name = calendar.month_name[date_obj.month]
        time_range = cls._paper_time_range(date_obj)
        region = cls._region_for_search(forecast_scope)
        if region:
            region_name, query_name = region
            return [
                EvidenceTopic(
                    f"{region_name} circulation and surface-current forcing",
                    f"{query_name} ocean circulation surface currents seasonal wind forcing",
                    "paper",
                    time_range,
                    purpose="regional circulation and surface-current mechanism",
                ),
                EvidenceTopic(
                    f"{region_name} SST salinity stratification",
                    f"{query_name} sea surface temperature salinity stratification vertical mixing",
                    "paper",
                    time_range,
                    purpose="SST, salinity, stratification, and mixing mechanism",
                ),
                EvidenceTopic(
                    f"{region_name} salinity source and freshwater exchange",
                    f"{query_name} salinity source sink freshwater exchange estuarine stratification",
                    "paper",
                    time_range,
                    purpose="salinity source/sink and density-structure context",
                ),
                EvidenceTopic(
                    f"{region_name} sea level and dynamic-height pathway",
                    f"{query_name} sea level dynamic height ocean circulation coastal risk pathway",
                    "paper",
                    time_range,
                    purpose="dynamic-height and risk-relevant physical pathway",
                ),
                EvidenceTopic(
                    f"{region_name} seasonal ocean forcing",
                    f"{query_name} {month_name} seasonal ocean forcing temperature salinity currents",
                    "paper",
                    time_range,
                    purpose="target-month seasonal forcing and regional contrast",
                ),
                EvidenceTopic(
                    f"{region_name} {year} ocean background",
                    f"{query_name} {year} ocean climate background monitoring physical conditions",
                    "paper",
                    time_range,
                    purpose="target-year regional ocean background",
                ),
            ]
        return [
            EvidenceTopic(
                "Global SST salinity and current mechanisms",
                "global ocean sea surface temperature salinity surface currents stratification mixing mechanisms",
                "paper",
                time_range,
                purpose="global SST, salinity, and current mechanism coverage",
            ),
            EvidenceTopic(
                "Seasonal forcing and circulation pathways",
                f"{month_name} ocean seasonal forcing wind stress circulation stratification salinity",
                "paper",
                time_range,
                purpose="seasonal forcing, mixing, and circulation pathway",
            ),
            EvidenceTopic(
                "ENSO and basin-scale climate modes",
                "ENSO PDO IOD ocean temperature salinity circulation impacts",
                "paper",
                time_range,
                purpose="basin-scale climate-mode interpretation",
            ),
            EvidenceTopic(
                f"{year} ocean climate variability",
                f"{year} ocean climate variability marine heat ocean circulation salinity",
                "paper",
                time_range,
                purpose="target-year background variability",
            ),
            EvidenceTopic(
                "Marine heat and sea-level risk pathway",
                "marine heatwave sea level surface currents coastal ocean risk pathway",
                "paper",
                time_range,
                purpose="risk-relevant physical interpretation",
            ),
            EvidenceTopic(
                "Boundary current and surface-current forcing",
                "boundary currents surface current wind forcing ocean forecast operational interpretation",
                "paper",
                time_range,
                purpose="surface-current and operational interpretation mechanism",
            ),
        ]

    @staticmethod
    def _event_query_years(date_obj: datetime) -> tuple[int, int]:
        """Return a cutoff-aware primary year and prior context year."""
        if date_obj.month <= 3:
            return date_obj.year - 1, date_obj.year - 1
        if date_obj.month <= 6:
            return date_obj.year, date_obj.year - 1
        return date_obj.year, date_obj.year - 1

    @classmethod
    def _region_variable_query_tail(cls, region_name: str, variable: str, fallback_index: int) -> str:
        slot = "current" if variable in {"surface_current_speed", "uo", "vo"} else variable
        region_key = region_name.casefold()
        tailored = cls.REGION_VARIABLE_QUERY_TAILS.get(region_key, {}).get(slot)
        if tailored:
            return tailored
        return cls.VARIABLE_PRIMARY_QUERY_TAILS.get(
            slot, "regional circulation mixing"
        )

    @classmethod
    def _orthogonal_variable_query_tail(cls, variable: str) -> str:
        slot = "current" if variable in {"surface_current_speed", "uo", "vo"} else variable
        return cls.VARIABLE_ORTHOGONAL_QUERY_TAILS.get(
            slot, "regional forcing transport mixing"
        )

    @classmethod
    def _public_context_paper_topics_for(
        cls,
        date_obj: datetime,
        forecast_scope: Optional[dict],
    ) -> list[EvidenceTopic]:
        region = cls._region_for_search(forecast_scope)
        if not region:
            return []
        region_name, _ = region
        entry = cls.PAPER_PUBLIC_CONTEXT_CATALOG.get(region_name.casefold())
        if not entry:
            return []
        year, context_year = cls._event_query_years(date_obj)
        query = str(entry["query"]).format(year=year, context_year=context_year)
        required_year = entry.get("required_year")
        if required_year is None and "{context_year}" in str(entry["query"]):
            required_year = str(context_year)
        return [EvidenceTopic(
            title=f"{region_name} public context from Paper/Wiki",
            query=query,
            endpoint="paper",
            time_range=cls._paper_time_range(date_obj),
            top_k=3,
            purpose="recover a bounded historical or observational public-context fact when News coverage is weak",
            query_role="paper_public_context",
            event_class=str(entry.get("event_class") or "paper_public_context"),
            support_anchor_groups=tuple(tuple(group) for group in entry.get("anchors") or ()),
            required_year=str(required_year) if required_year else None,
        )]

    @classmethod
    def build_forecast_condition_query_plan(
        cls,
        target_date: str,
        forecast_scope: Optional[dict],
        ocean_field_summary: Any,
        *,
        requested_variables: Optional[list] = None,
        retrieval_id: str = "forecast_conditions",
    ) -> dict[str, Any]:
        """Build budgeted mechanism queries from requested forecast variables."""
        date_obj = cls.parse_date(target_date)
        if isinstance(ocean_field_summary, (str, Path)):
            summary_path = Path(ocean_field_summary)
            summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else json.loads(str(ocean_field_summary))
        elif isinstance(ocean_field_summary, dict):
            summary = dict(ocean_field_summary)
        else:
            raise TypeError("ocean_field_summary must be a dict, JSON string, or JSON file path.")

        region = cls._region_for_search(forecast_scope)
        region_name, query_name = region if region else ("Global", "global ocean")
        variables = summary.get("variables") if isinstance(summary.get("variables"), dict) else {}
        normalized_requested = cls._normalize_requested_variables(requested_variables)
        if requested_variables is not None and not normalized_requested:
            raise ValueError("requested_variables must resolve to at least one supported ocean variable.")
        condition_records: list[tuple[str, str]] = []
        variable_labels = {
            "sst": "sea surface temperature",
            "thetao": "upper-ocean temperature",
            "so": "surface salinity",
            "zos": "sea surface height dynamic height",
            "surface_current_speed": "surface current speed",
            "uo": "zonal surface current",
            "vo": "meridional surface current",
        }
        if normalized_requested:
            requested_groups: list[str] = []
            if "sst" in normalized_requested:
                requested_groups.append("sst")
            if "thetao" in normalized_requested:
                requested_groups.append("thetao")
            if "so" in normalized_requested:
                requested_groups.append("so")
            if "zos" in normalized_requested:
                requested_groups.append("zos")
            if any(variable in normalized_requested for variable in ("surface_current_speed", "uo", "vo")):
                requested_groups.append(
                    "surface_current_speed"
                    if "surface_current_speed" in variables
                    else ("uo" if "uo" in variables else "vo")
                )
        else:
            requested_groups = ["sst", "so", "zos", "surface_current_speed"]

        for variable in requested_groups:
            data = variables.get(variable)
            if not isinstance(data, dict):
                raise ValueError(f"ocean_field_summary is missing requested query variable: {variable}")
            quadrants = data.get("quadrants") if isinstance(data.get("quadrants"), dict) else {}
            means = {
                str(name): values.get("mean")
                for name, values in quadrants.items()
                if isinstance(values, dict) and isinstance(values.get("mean"), (int, float))
            }
            if means:
                highest = max(means, key=means.get)
                lowest = min(means, key=means.get)
                condition_records.append((variable, f"{highest} high {lowest} low {variable_labels.get(variable, variable)}"))

        base_terms = condition_records or [("general", "seasonal spatial gradients temperature salinity currents sea level")]

        queries: list[dict[str, Any]] = []
        mechanism_gap_queries: list[dict[str, Any]] = []
        for index, (variable, condition) in enumerate(base_terms, start=1):
            mechanism = cls._region_variable_query_tail(region_name, variable, index - 1)
            queries.append({
                "title": f"{region_name} forecast-condition mechanism {index}",
                "query": f"{query_name} {mechanism}",
                "endpoint": "paper",
                "time_range": cls._paper_time_range(date_obj),
                "top_k": 4,
                "purpose": f"explain forecast spatial condition: {condition}",
                "retrieval_id": retrieval_id,
                "forecast_condition": condition,
                "query_role": "requested_variable_mechanism",
                "requested_variable": variable,
                "query_strategy": "concise_mechanism_primary",
            })
            mechanism_gap_queries.append({
                "title": f"{region_name} orthogonal mechanism gap {index}",
                "query": (
                    f"{query_name} {cls._orthogonal_variable_query_tail(variable)}"
                ),
                "endpoint": "paper",
                "time_range": cls._paper_time_range(date_obj),
                "top_k": 4,
                "purpose": (
                    "use only when the primary result lacks a physically distinct, "
                    f"complete mechanism for {variable}"
                ),
                "retrieval_id": f"{retrieval_id}_mechanism_gap",
                "forecast_condition": condition,
                "query_role": "requested_variable_mechanism_gap",
                "requested_variable": variable,
                "query_strategy": "orthogonal_gap_only",
            })

            if region_name.casefold() == "equatorial pacific" and variable == "zos":
                queries.append({
                    "title": f"{region_name} forecast-condition mechanism {index}b",
                    "query": f"{query_name} sea surface height Kelvin Rossby wave adjustment thermocline tilt",
                    "endpoint": "paper",
                    "time_range": cls._paper_time_range(date_obj),
                    "top_k": 3,
                    "purpose": "split dynamic-height wave adjustment from the broader forecast-condition query",
                    "retrieval_id": retrieval_id,
                    "forecast_condition": condition,
                    "query_role": "requested_variable_mechanism",
                    "requested_variable": variable,
                })

        queries.append({
            "title": f"{region_name} canonical regional oceanography",
            "query": (
                f"{query_name} circulation bathymetry coastal geometry fronts stratification"
            ),
            "endpoint": "paper",
            "time_range": cls._paper_time_range(date_obj),
            "top_k": 3,
            "purpose": "retrieve canonical region-specific mechanisms and geographic controls",
            "retrieval_id": retrieval_id,
            "query_role": "regional_canonical",
        })

        queries.append({
            "title": f"{region_name} seasonal and climate-mode controls",
            "query": (
                f"{query_name} {calendar.month_name[date_obj.month]} "
                f"{cls.REGION_SEASONAL_QUERY_TERMS.get(region_name.casefold(), 'seasonal circulation mixing ocean response')}"
            ),
            "endpoint": "paper",
            "time_range": cls._paper_time_range(date_obj),
            "top_k": 3,
            "purpose": "cover seasonal forcing and relevant basin-scale climate modes",
            "retrieval_id": retrieval_id,
            "query_role": "seasonal_climate_mode",
        })

        coupling_labels = [variable_labels.get(variable, variable) for variable in requested_groups]
        if len(requested_groups) > 1:
            queries.append({
                "title": f"{region_name} cross-variable coupling",
                "query": f"{query_name} {' '.join(coupling_labels)} advection mixing wind stress geostrophic coupling",
                "endpoint": "paper",
                "time_range": cls._paper_time_range(date_obj),
                "top_k": 3,
                "purpose": "retrieve mechanisms that jointly explain multiple requested forecast fields",
                "retrieval_id": retrieval_id,
                "query_role": "cross_variable_coupling",
            })

        scalar_labels = [
            variable_labels[variable]
            for variable in requested_groups
            if variable in {"sst", "thetao", "so"}
        ]
        if scalar_labels:
            queries.append({
                "title": f"{region_name} target-month seasonal baseline",
                "query": (
                    f"{query_name} {calendar.month_name[date_obj.month]} "
                    f"{' '.join(scalar_labels)} seasonal climatology observed range"
                ),
                "endpoint": "paper",
                "time_range": cls._paper_time_range(date_obj),
                "top_k": 3,
                "purpose": "regional seasonal baseline for model-magnitude plausibility review",
                "retrieval_id": retrieval_id,
                "query_role": "seasonal_baseline",
            })

        for topic in cls._public_context_paper_topics_for(date_obj, forecast_scope):
            queries.append({
                "title": topic.title,
                "query": topic.query,
                "endpoint": topic.endpoint,
                "time_range": topic.time_range,
                "top_k": topic.top_k,
                "purpose": topic.purpose,
                "retrieval_id": retrieval_id,
                "query_role": topic.query_role,
                "event_class": topic.event_class,
                "support_anchor_groups": [list(group) for group in topic.support_anchor_groups],
                "required_year": topic.required_year,
            })

        for topic in cls._news_topics_for(date_obj, forecast_scope):
            queries.append({
                "title": topic.title,
                "query": topic.query,
                "endpoint": "news",
                "time_range": topic.time_range,
                "top_k": topic.top_k,
                "purpose": topic.purpose,
                "retrieval_id": retrieval_id,
                "query_role": topic.query_role,
                "event_class": topic.event_class,
                "support_anchor_groups": [list(group) for group in topic.support_anchor_groups],
                "required_year": topic.required_year,
            })
        return {
            "retrieval_id": retrieval_id,
            "target_date": target_date,
            "region": region_name,
            "requested_variables": normalized_requested,
            "requested_query_groups": requested_groups,
            "forecast_conditions": [condition for _, condition in condition_records],
            "query_budget": {
                "requested_variable_mechanisms": len(base_terms),
                "regional_canonical": 1,
                "seasonal_climate_mode": 1,
                "cross_variable_coupling": 1 if len(requested_groups) > 1 else 0,
                "seasonal_baselines": 1 if scalar_labels else 0,
                "paper_public_context": len(cls._public_context_paper_topics_for(date_obj, forecast_scope)),
                "news_lanes": len(cls._news_topics_for(date_obj, forecast_scope)),
                "mechanism_gap_queries_available": len(mechanism_gap_queries),
                "mechanism_gap_queries_initially_executed": 0,
            },
            "query_contract_version": QUERY_CONTRACT_VERSION,
            "mechanism_gap_queries": mechanism_gap_queries,
            "queries": queries,
        }

    @classmethod
    def _news_topics_for(cls, date_obj: datetime, forecast_scope: Optional[dict]) -> list[EvidenceTopic]:
        year, context_year = cls._event_query_years(date_obj)
        target_year = date_obj.year
        region = cls._region_for_search(forecast_scope)
        if region:
            region_name, _ = region
            entry = cls.NEWS_EVENT_QUERY_CATALOG.get(region_name.casefold())
            if not entry:
                return []
            topics = []
            seen: set[str] = set()
            for index, template in enumerate(entry.get("queries") or (), start=1):
                query = str(template).format(
                    year=year,
                    context_year=context_year,
                    target_year=target_year,
                )
                normalized = " ".join(query.casefold().split())
                if normalized in seen:
                    continue
                seen.add(normalized)
                if "{target_year}" in str(template):
                    required_year = str(target_year)
                elif "{context_year}" in str(template):
                    required_year = str(context_year)
                elif "{year}" in str(template):
                    required_year = str(year)
                else:
                    required_year = None
                topics.append(EvidenceTopic(
                    title=f"{region_name} event query {index}",
                    query=query,
                    endpoint="news",
                    time_range=f"{min(year, context_year, target_year)}/{max(year, context_year, target_year)}",
                    top_k=DEFAULT_NEWS_TOP_K,
                    purpose="retrieve a concise named event or basin-state fact available before the information cutoff",
                    query_role=f"news_event_{index}",
                    event_class=str(entry.get("event_class") or "regional_event"),
                    support_anchor_groups=tuple(tuple(group) for group in entry.get("anchors") or ()),
                    required_year=required_year,
                ))
            return topics[:DEFAULT_INITIAL_NEWS_QUERY_LIMIT]
        return [
            EvidenceTopic(
                "Global ocean temperature record",
                f"global ocean temperature record {context_year}",
                "news",
                f"{context_year}/{year}",
                DEFAULT_NEWS_TOP_K,
                purpose="global ocean-temperature record context",
                query_role="news_event_1",
                event_class="global_ocean_temperature_record",
                support_anchor_groups=(
                    ("global", "world"), ("ocean", "sea"),
                    ("temperature", "warm", "heat"), ("record", "highest", "unprecedented"),
                ),
                required_year=str(context_year),
            ),
            EvidenceTopic(
                "Global ocean heat record",
                f"{context_year} record ocean heat",
                "news",
                f"{context_year}/{year}",
                DEFAULT_NEWS_TOP_K,
                purpose="independent global record-ocean-heat query",
                query_role="news_event_2",
                event_class="global_ocean_temperature_record",
                support_anchor_groups=(
                    ("global", "world"), ("ocean", "sea"),
                    ("temperature", "warm", "heat"), ("record", "highest", "unprecedented"),
                ),
                required_year=str(context_year),
            ),
        ]

    @staticmethod
    def _is_initial_retrieval_id(retrieval_id: Optional[str]) -> bool:
        safe = OceanContextRetriever._safe_id(retrieval_id, "initial")
        return safe in {"initial", "forecast_conditions"} or safe.endswith("_initial")

    @staticmethod
    def _region_aliases_for_news(forecast_scope: Optional[dict]) -> list[str]:
        region = OceanContextRetriever._region_for_search(forecast_scope)
        if not region:
            return ["global ocean", "global marine", "world ocean"]
        region_name, query_name = region
        aliases = [
            query_name,
            str(query_name).replace(" Sea", "").strip(),
            str(region_name),
        ]
        lower_query = str(query_name).lower()
        if "mediterranean" in lower_query:
            aliases.extend(["Mediterranean", "Mediterranean basin", "Europe Mediterranean"])
        if "baltic" in lower_query:
            aliases.extend(["Baltic", "Baltic region", "Baltic Sea region"])
        if "south china" in lower_query:
            aliases.extend(["South China Sea region", "SCS", "western Pacific South China Sea"])
        if "north sea" in lower_query:
            aliases.extend(["North Sea region", "European North Sea"])
        if "arabian" in lower_query:
            aliases.extend(["Arabian Sea region", "northwestern Indian Ocean"])
        if "bay of bengal" in lower_query:
            aliases.extend(["Bay of Bengal region", "northeastern Indian Ocean"])

        seen = set()
        unique_aliases = []
        for alias in aliases:
            alias = " ".join(str(alias or "").split())
            key = alias.lower()
            if alias and key not in seen:
                seen.add(key)
                unique_aliases.append(alias)
        return unique_aliases or ["regional ocean domain"]

    @staticmethod
    def _region_event_queries_for_news(
        date_obj: datetime,
        forecast_scope: Optional[dict],
        existing_queries: set[str],
    ) -> list[EvidenceTopic]:
        year = date_obj.year
        region = OceanContextRetriever._region_for_search(forecast_scope)
        if not region:
            return []
        region_name, query_name = region
        lower = f"{region_name} {query_name}".lower()
        variants: list[tuple[str, str, str]] = []

        if "indian ocean" in lower:
            variants.extend([
                (
                    "Indian Ocean Dipole public monitoring",
                    f"Indian Ocean Dipole positive {year} Bureau of Meteorology WMO Indian Ocean",
                    "target-year IOD event context; OceanGraph regional monitoring queries often miss this",
                ),
                (
                    "Eastern Indian Ocean IOD SST gradient",
                    f"positive Indian Ocean Dipole {year} eastern tropical Indian Ocean sea surface temperature gradient",
                    "IOD mechanism/event bridge for east-west SST gradient interpretation",
                ),
            ])
        if "south china" in lower:
            variants.extend([
                (
                    "South China Sea monsoon observation program",
                    "South China Sea Monsoon Experiment SCSMEX monitoring campaign ocean observations",
                    "historical monitoring campaign; use Paper/Wiki if News/Event is empty",
                ),
                (
                    "South China Sea monsoon public monitoring",
                    f"South China Sea monsoon {year} official bulletin marine monitoring",
                    "target-year South China Sea monsoon and marine monitoring context",
                ),
            ])
        if "barents" in lower:
            variants.extend([
                (
                    "Barents Sea summer warmth context",
                    f"Barents Sea August {year} exceptional sea surface temperature warmth marine heatwave",
                    "target-year Barents Sea warmth or marine-heatwave context",
                ),
                (
                    "Barents Sea Atlantic Arctic water mechanism",
                    "Barents Sea Atlantic Water Arctic Water freshwater runoff ice melt salinity contrast",
                    "mechanism fallback when event news is unavailable",
                ),
            ])
        if "mediterranean" in lower:
            variants.extend([
                (
                    "Mediterranean record SST public monitoring",
                    f"Mediterranean Sea July {year} monthly sea surface temperature record Copernicus Marine",
                    "Mediterranean record SST or marine heatwave context",
                ),
                (
                    "Mediterranean marine heatwave official context",
                    f"Mediterranean Sea {year} marine heatwave sea surface temperature record official monitoring",
                    "official or agency event background for Mediterranean heat",
                ),
            ])
        if "gulf stream" in lower or "northwest atlantic" in lower or "north atlantic" in lower:
            variants.extend([
                (
                    "North Atlantic record SST public monitoring",
                    f"North Atlantic record high sea surface temperatures {year} Copernicus NOAA WMO",
                    "North Atlantic record-warm SST context",
                ),
                (
                    "Gulf Stream public monitoring",
                    f"Gulf Stream warming shifting closer to shore {year} WHOI NOAA",
                    "Gulf Stream public/event context",
                ),
            ])
        if "western north pacific" in lower or "kuroshio" in lower or "north-west pacific" in lower:
            variants.extend([
                (
                    "Western North Pacific warm ocean public monitoring",
                    f"western North Pacific unusually warm sea surface temperature {year} official monitoring",
                    "western North Pacific warm-ocean event context",
                ),
                (
                    "Western North Pacific typhoon ocean observations",
                    f"western North Pacific {year} typhoon ocean observations warm ocean conditions",
                    "tropical cyclone and warm-ocean situational context",
                ),
            ])

        topics: list[EvidenceTopic] = []
        for title, query, purpose in variants:
            key = query.lower()
            if key in existing_queries:
                continue
            existing_queries.add(key)
            topics.append(EvidenceTopic(
                title=title,
                query=query,
                endpoint="news",
                time_range=OceanContextRetriever._news_time_range(date_obj),
                top_k=DEFAULT_TOP_K,
                purpose=purpose,
            ))
        return topics

    @classmethod
    def _news_quality_flags(
        cls,
        compact_markdown: str,
        forecast_scope: Optional[dict],
        topic: EvidenceTopic,
    ) -> list[str]:
        """Detect obvious OceanGraph News candidates that need another OceanGraph pass."""
        text = compact_markdown.lower()
        if "news candidates retained:" not in text:
            return []
        flags: list[str] = []
        region = cls._region_for_search(forecast_scope)
        region_text = f"{region[0]} {region[1]}".lower() if region else "global"

        wrong_basin_terms = {
            "western north pacific": ["north atlantic", "gulf stream", "mediterranean", "barents sea"],
            "kuroshio": ["north atlantic", "gulf stream", "mediterranean", "barents sea"],
            "south china": ["north atlantic", "gulf stream", "mediterranean", "barents sea"],
            "indian ocean": ["north atlantic", "gulf stream", "mediterranean", "barents sea", "western north pacific"],
            "mediterranean": ["north atlantic", "gulf stream", "barents sea", "western north pacific"],
            "barents": ["mediterranean", "gulf stream", "western north pacific", "indian ocean"],
            "gulf stream": ["western north pacific", "mediterranean", "indian ocean", "barents sea"],
            "northwest atlantic": ["western north pacific", "mediterranean", "indian ocean", "barents sea"],
        }
        for region_key, terms in wrong_basin_terms.items():
            if region_key in region_text and any(term in text for term in terms):
                flags.append("possible_wrong_basin")
                break

        query = topic.query.lower()
        if ("iod" in query or "indian ocean dipole" in query) and not (
            "iod" in text or "indian ocean dipole" in text
        ):
            flags.append("missing_named_climate_mode")
        if "scsmex" in query and "scsmex" not in text and "south china sea monsoon experiment" not in text:
            flags.append("missing_named_monitoring_campaign")
        if "record" in query and "record" not in text:
            flags.append("missing_record_context")
        if "air quality" in text or "mangrove" in text or "greenhouse gases in oceans are altered" in text:
            flags.append("likely_off_topic")
        return flags

    @classmethod
    def _supplemental_oceangraph_queries_for(
        cls,
        date_obj: datetime,
        forecast_scope: Optional[dict],
        audit_topics: list[dict[str, Any]],
        max_queries: int = DEFAULT_SUPPLEMENTAL_QUERY_LIMIT,
    ) -> list[dict[str, str]]:
        """Suggest a small orthogonal OceanGraph-only batch for unresolved gaps."""
        year, context_year = cls._event_query_years(date_obj)
        region = cls._region_for_search(forecast_scope)
        region_name = region[0] if region else "Global"
        event_entry = cls.NEWS_EVENT_QUERY_CATALOG.get(region_name.casefold()) if region else None
        tried = {
            " ".join(str(item.get("query") or "").casefold().split())
            for item in audit_topics
        }
        variants: list[tuple[str, str, str, str]] = []
        if event_entry and event_entry.get("recovery"):
            variants.append((
                "event_recovery",
                "news",
                str(event_entry["recovery"]).format(
                    year=year,
                    context_year=context_year,
                    target_year=date_obj.year,
                ),
                "One orthogonal event-led OceanGraph News retry after direct-support validation failed.",
            ))
        elif not region:
            variants.append((
                "global_record_recovery",
                "news",
                f"global ocean heat record {context_year}",
                "One orthogonal global record-event OceanGraph News retry.",
            ))

        paper_entry = cls.PAPER_PUBLIC_CONTEXT_CATALOG.get(region_name.casefold()) if region else None
        for topic in cls._public_context_paper_topics_for(date_obj, forecast_scope):
            paper_query = str((paper_entry or {}).get("recovery") or topic.query).format(
                year=year,
                context_year=context_year,
            )
            variants.append((
                "paper_public_context",
                "paper",
                paper_query,
                "OceanGraph Paper/Wiki public-context fallback when strict News evidence is unavailable.",
            ))

        seen: set[str] = set()
        suggestions: list[dict[str, str]] = []
        for tag, endpoint, query, reason in variants:
            key = query.lower()
            if key in seen or key in tried:
                continue
            seen.add(key)
            suggestions.append({"tag": tag, "endpoint": endpoint, "query": query, "reason": reason})
            if len(suggestions) >= max_queries:
                break
        return suggestions

    @staticmethod
    def _supplemental_oceangraph_retrieval_is_recommended(
        audit_topics: list[dict[str, Any]],
        public_direct_usable_total: int,
    ) -> bool:
        news_items = [item for item in audit_topics if item.get("endpoint") == "news"]
        public_paper_items = [
            item for item in audit_topics
            if item.get("query_role") == "paper_public_context"
        ]
        if not news_items and not public_paper_items:
            return False
        zero_or_failed = sum(
            1 for item in news_items
            if item.get("status") in {
                "zero_candidates", "request_failed", "candidates_filtered_out",
                "returned_but_not_directly_usable",
            }
        )
        quality_flagged = sum(1 for item in news_items if item.get("quality_flags"))
        return public_direct_usable_total == 0 or (
            bool(news_items)
            and (zero_or_failed >= max(1, len(news_items) // 2) or quality_flagged > 0)
        )

    @classmethod
    def _news_fallback_topics_for(
        cls,
        topic: EvidenceTopic,
        date_obj: datetime,
        forecast_scope: Optional[dict],
        max_topics: int = DEFAULT_NEWS_FALLBACKS_PER_ZERO_QUERY,
    ) -> list[EvidenceTopic]:
        if max_topics <= 0:
            return []
        year = date_obj.year
        month_name = calendar.month_name[date_obj.month]
        aliases = cls._region_aliases_for_news(forecast_scope)
        primary = aliases[0]
        broader = aliases[1] if len(aliases) > 1 else primary
        variants = [
            (
                f"{topic.title} - relaxed regional news",
                f"{primary} {year} ocean temperature salinity currents sea level marine conditions news",
                "relaxed regional and variable query after zero news candidates",
            ),
            (
                f"{topic.title} - event background",
                f"{broader} {year} marine heatwave sea level storm surge ocean temperature anomaly",
                "event-oriented fallback after zero news candidates",
            ),
            (
                f"{topic.title} - target-month public context",
                f"{primary} {month_name} {year} marine monitoring ocean conditions coastal bulletin",
                "target-month public context fallback after zero news candidates",
            ),
        ]
        topics = []
        original_query = topic.query.strip().lower()
        seen = {original_query}
        for title, query, purpose in variants:
            key = query.lower()
            if key in seen:
                continue
            seen.add(key)
            topics.append(EvidenceTopic(
                title=title,
                query=query,
                endpoint="news",
                time_range=topic.time_range or cls._news_time_range(date_obj),
                top_k=DEFAULT_TOP_K,
                purpose=purpose,
            ))
            if len(topics) >= max_topics:
                break
        return topics

    @classmethod
    def _news_recovery_topics_for(
        cls,
        date_obj: datetime,
        forecast_scope: Optional[dict],
        existing_queries: set[str],
    ) -> list[EvidenceTopic]:
        if DEFAULT_NEWS_RECOVERY_QUERY_LIMIT <= 0:
            return []
        year, context_year = cls._event_query_years(date_obj)
        region = cls._region_for_search(forecast_scope)
        if not region:
            query = f"NOAA global sea surface temperature {context_year}"
            anchors = (
                ("global", "world"), ("ocean", "sea"),
                ("temperature", "warm", "heat"), ("record", "highest", "unprecedented"),
            )
            event_class = "global_ocean_temperature_record"
        else:
            region_name, _ = region
            entry = cls.NEWS_EVENT_QUERY_CATALOG.get(region_name.casefold())
            if not entry or not entry.get("recovery"):
                return []
            recovery_template = str(entry["recovery"])
            query = recovery_template.format(
                year=year,
                context_year=context_year,
                target_year=date_obj.year,
            )
            anchors = tuple(tuple(group) for group in entry.get("anchors") or ())
            event_class = str(entry.get("event_class") or "regional_event")
            if "{target_year}" in recovery_template:
                recovery_required_year = str(date_obj.year)
            elif "{context_year}" in recovery_template:
                recovery_required_year = str(context_year)
            elif "{year}" in recovery_template:
                recovery_required_year = str(year)
            else:
                recovery_required_year = None
        key = " ".join(query.casefold().split())
        if key in existing_queries:
            return []
        existing_queries.add(key)
        return [EvidenceTopic(
            title="News recovery - orthogonal event query",
            query=query,
            endpoint="news",
            time_range=f"{min(year, context_year, date_obj.year)}/{max(year, context_year, date_obj.year)}",
            top_k=DEFAULT_NEWS_TOP_K,
            purpose="one orthogonal event-led fallback after the initial concise queries lack direct support",
            query_role="news_event_recovery",
            event_class=event_class,
            support_anchor_groups=anchors,
            required_year=(
                str(context_year)
                if not region
                else recovery_required_year
            ),
        )]

    @staticmethod
    def _source_title(item: dict[str, Any]) -> str:
        paper = item.get("paper") if isinstance(item.get("paper"), dict) else {}
        section = item.get("section") if isinstance(item.get("section"), dict) else {}
        title = (
            paper.get("title")
            or item.get("paper_title")
            or item.get("title")
            or item.get("source_id")
            or "Untitled source"
        )
        section_title = section.get("title") or item.get("section_title")
        if section_title and section_title != title:
            return f"{title} - {section_title}"
        return str(title)

    @staticmethod
    def _item_text(item: dict[str, Any]) -> str:
        paper = item.get("paper") if isinstance(item.get("paper"), dict) else {}
        section = item.get("section") if isinstance(item.get("section"), dict) else {}
        entity = item.get("entity") if isinstance(item.get("entity"), dict) else {}
        parts = [
            paper.get("title"),
            section.get("title"),
            section.get("summary"),
            entity.get("name"),
            entity.get("description"),
            item.get("paper_title"),
            item.get("title"),
            item.get("section_title"),
            item.get("summary"),
            item.get("content"),
            item.get("text"),
            item.get("chunk_text"),
            item.get("abstract"),
        ]
        return " ".join(str(part) for part in parts if part).lower()

    @staticmethod
    def _news_text(item: dict[str, Any]) -> str:
        parts = [
            item.get("title"),
            item.get("summary"),
            item.get("news_source"),
            item.get("event_name"),
            item.get("event_summary"),
        ]
        return " ".join(str(part) for part in parts if part).lower()

    @classmethod
    def _candidate_identity(cls, item: dict[str, Any]) -> tuple[str, str]:
        title = re.sub(r"[^a-z0-9]+", " ", cls._source_title(item).casefold()).strip()
        date_value = item.get("date") or item.get("publication_date") or item.get("published_at") or ""
        parsed = cls._parse_date_string(date_value)
        date_key = parsed.date().isoformat() if parsed else str(date_value)[:10]
        return title, date_key

    @classmethod
    def _select_candidates(cls, items: list[dict[str, Any]], max_items: int) -> list[dict[str, Any]]:
        """Keep API score ranking with deterministic title/date tie-breaking."""
        indexed_items = list(enumerate(items or []))

        def ranking_key(pair: tuple[int, dict[str, Any]]) -> tuple[Any, ...]:
            index, item = pair
            score = item.get("score")
            identity = cls._candidate_identity(item)
            if isinstance(score, (int, float)):
                return (0, -float(score), identity[0], identity[1], index)
            return (1, index, identity[0], identity[1])

        selected: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for _, item in sorted(indexed_items, key=ranking_key):
            identity = cls._candidate_identity(item)
            if identity in seen:
                continue
            seen.add(identity)
            selected.append(item)
            if len(selected) >= max_items:
                break
        return selected

    @staticmethod
    def _clean_text(value: Any) -> str:
        text = " ".join(str(value or "").replace("\n", " ").split())
        return text.strip()

    @classmethod
    def _short_text(cls, value: Any, limit: int) -> str:
        text = cls._clean_text(value)
        if len(text) <= limit:
            return text
        return text[: max(0, limit - 1)].rstrip() + "…"

    @staticmethod
    def _parse_date_string(value: Any) -> Optional[datetime]:
        if not value:
            return None
        text = str(value)
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            pass
        if len(text) >= 10:
            try:
                return datetime.strptime(text[:10], "%Y-%m-%d")
            except ValueError:
                return None
        return None

    @staticmethod
    def _candidate_use_guidance(topic: EvidenceTopic) -> str:
        if topic.endpoint == "news":
            return (
                "Usage guidance: treat these as candidate public/event context. "
                "Use only if the content is regionally or thematically useful; do not use as quantitative proof of the forecast."
            )
        return (
            "Usage guidance: treat these as candidate scientific/background evidence. "
            "Use only when it helps explain mechanisms, regional oceanography, or interpretation of the forecast fields."
        )

    def _compact_paper_topic(self, topic: EvidenceTopic, response: dict[str, Any]) -> str:
        route = response.get("route", "unknown")
        evidence = response.get("evidence") if isinstance(response.get("evidence"), list) else []
        meta = response.get("meta") if isinstance(response.get("meta"), dict) else {}
        selected_count = int(meta.get("selected_count") or len(evidence) or 0)
        if response.get("route") != "selected_evidence" or not evidence:
            reason = meta.get("coverage_failure_reason") or "no selected evidence"
            lines = [
                f"### {topic.title}",
                f"- Query: `{topic.query}`",
                f"- Status: no selected scientific evidence ({reason})",
            ]
            if topic.purpose:
                lines.append(f"- Purpose: {topic.purpose}")
            return "\n".join(lines)

        lines = [
            f"### {topic.title}",
            f"- Query: `{topic.query}`",
            f"- Scientific candidates retained: {min(len(evidence), self.compact_paper_items)}/{selected_count}; route={route}",
        ]
        if topic.purpose:
            lines.append(f"- Purpose: {topic.purpose}")
        for idx, item in enumerate(evidence[: self.compact_paper_items], start=1):
            title = self._source_title(item)
            paper = item.get("paper") if isinstance(item.get("paper"), dict) else {}
            section = item.get("section") if isinstance(item.get("section"), dict) else {}
            content = (
                item.get("summary")
                or section.get("summary")
                or item.get("content")
                or item.get("text")
                or item.get("chunk_text")
                or item.get("abstract")
                or ""
            )
            year = paper.get("year") or item.get("year")
            score = item.get("score")
            score_text = f"; score={float(score):.3f}" if isinstance(score, (int, float)) else ""
            year_text = f"; year={year}" if year else ""
            lines.append(f"- [{idx}] {self._short_text(title, 160)}{year_text}{score_text}")
            if content:
                lines.append(f"  Key point: {self._short_text(content, 420)}")
        compact = "\n".join(lines)
        return self._short_text(compact, self.topic_char_budget)

    def _compact_news_topic(self, topic: EvidenceTopic, response: dict[str, Any]) -> str:
        route = response.get("route", "unknown")
        news = response.get("news") if isinstance(response.get("news"), list) else []
        meta = response.get("meta") if isinstance(response.get("meta"), dict) else {}
        selected_count = int(meta.get("selected_count") or len(news) or 0)
        if not news:
            lines = [
                f"### {topic.title}",
                f"- Query: `{topic.query}`",
                "- Status: no news/event candidates returned",
            ]
            if topic.purpose:
                lines.append(f"- Purpose: {topic.purpose}")
            return "\n".join(lines)

        lines = [
            f"### {topic.title}",
            f"- Query: `{topic.query}`",
            f"- News candidates retained: {min(len(news), self.compact_news_items)}/{selected_count}; route={route}",
        ]
        if topic.purpose:
            lines.append(f"- Purpose: {topic.purpose}")
        for idx, item in enumerate(news[: self.compact_news_items], start=1):
            title = item.get("title") or item.get("event_name") or "Untitled news item"
            date_note = ""
            if item.get("date"):
                item_date = self._parse_date_string(item.get("date"))
                cutoff_date = getattr(self, "_active_information_cutoff_date", None)
                if item_date and cutoff_date and item_date.date() > cutoff_date.date():
                    date_note = "; after information cutoff, hard reject"
                elif item_date and cutoff_date and item_date.date() == cutoff_date.date():
                    date_note = "; same as information cutoff"
                elif item_date and cutoff_date:
                    date_note = "; before information cutoff"
            source = item.get("news_source") or item.get("source") or ""
            source_text = f"; source={source}" if source else ""
            score = item.get("score")
            score_text = f"; score={float(score):.3f}" if isinstance(score, (int, float)) else ""
            summary = item.get("summary") or item.get("event_summary") or ""
            lines.append(f"- [{idx}] {self._short_text(title, 160)}")
            if item.get("date") or source_text or score_text or date_note:
                lines.append(f"  Metadata: date={item.get('date') or 'not returned'}{date_note}{source_text}{score_text}")
            if summary:
                lines.append(f"  Key point: {self._short_text(summary, 360)}")
        compact = "\n".join(lines)
        return self._short_text(compact, self.topic_char_budget)

    def _compress_context_sections(self, header: list[str], compact_sections: list[str]) -> str:
        preface = [
            "\n".join(header).strip(),
            "## Compressed Evidence Context",
            "",
            "This file is a compact, report-ready evidence context generated from the raw OceanGraph API outputs.",
            "Raw and candidate files are saved separately for audit. Use these notes as optional background evidence, not as quantitative forecast proof.",
            "",
        ]
        body_sections = [section.strip() for section in compact_sections if section and section.strip()]
        rules = [
            "## Use Rules",
            "",
            "- Use scientific items for mechanisms, regional oceanography, and interpretation only when relevant to the forecast fields.",
            "- Use news items only as public/event background; do not use them as quantitative proof of forecast conditions.",
            "- Retrieval scores are search-ranking signals, not forecast confidence.",
            "- Omit weak, generic, redundant, or post-target-date news from the public report when it does not help the narrative.",
        ]
        text = "\n\n".join(preface + body_sections + ["\n".join(rules)]).strip()
        if len(text) <= self.context_char_budget:
            return text

        trimmed_sections = []
        remaining = max(0, self.context_char_budget - len("\n\n".join(preface + ["\n".join(rules)])) - 200)
        for section in body_sections:
            if remaining <= 0:
                break
            if len(section) <= remaining:
                trimmed_sections.append(section)
                remaining -= len(section) + 2
            else:
                trimmed_sections.append(self._short_text(section, remaining))
                break
        return "\n\n".join(preface + trimmed_sections + ["\n".join(rules)]).strip()

    def _format_paper_items_as_evidence_text(self, items: list[dict[str, Any]]) -> str:
        lines = ["Candidate Scientific Evidence:"]
        for idx, item in enumerate(items, start=1):
            title = self._source_title(item)
            paper = item.get("paper") if isinstance(item.get("paper"), dict) else {}
            section = item.get("section") if isinstance(item.get("section"), dict) else {}
            content = (
                item.get("summary")
                or section.get("summary")
                or item.get("content")
                or item.get("text")
                or item.get("chunk_text")
                or item.get("abstract")
                or ""
            )
            year = paper.get("year") or item.get("year")
            doi = paper.get("doi") or item.get("doi")
            lines.extend(["", f"[{idx}] Paper/Wiki Evidence", f'Source: "{title}"'])
            if year:
                lines.append(f"Year: {year}")
            if doi:
                lines.append(f"DOI: {doi}")
            if content:
                lines.append(f"Content: {str(content).strip()}")
        return "\n".join(lines).strip()

    def _format_news_items(self, items: list[dict[str, Any]]) -> str:
        lines = ["Candidate News/Event Items:"]
        for idx, item in enumerate(items, start=1):
            title = item.get("title") or item.get("event_name") or "Untitled news item"
            lines.extend(["", f"[{idx}] News/Event Evidence", f'Title: "{title}"'])
            if item.get("date"):
                lines.append(f"Date: {item.get('date')}")
                item_date = self._parse_date_string(item.get("date"))
                cutoff_date = getattr(self, "_active_information_cutoff_date", None)
                if item_date and cutoff_date:
                    if item_date.date() > cutoff_date.date():
                        lines.append("Date note: after information cutoff; reject for a forecast report.")
                    elif item_date.date() == cutoff_date.date():
                        lines.append("Date note: same as information cutoff.")
                    else:
                        lines.append("Date note: before information cutoff.")
            else:
                lines.append("Date note: no explicit publication date returned; decide whether to use it.")
            if item.get("news_source"):
                lines.append(f"Source: {item.get('news_source')}")
            if item.get("url"):
                lines.append(f"URL: {item.get('url')}")
            if item.get("event_name") and item.get("event_name") != title:
                lines.append(f"Event: {item.get('event_name')}")
            if item.get("summary"):
                lines.append(f"Summary: {str(item.get('summary')).strip()}")
            if item.get("event_summary") and item.get("event_summary") != item.get("summary"):
                lines.append(f"Event Summary: {str(item.get('event_summary')).strip()}")
            score = item.get("score")
            if isinstance(score, (int, float)):
                lines.append(f"Ranking score: {float(score):.3f} (internal ranking score, not confidence)")
        return "\n".join(lines).strip()

    @staticmethod
    def _support_group_matches(text: str, group: tuple[str, ...]) -> bool:
        normalized = " ".join(str(text or "").casefold().replace("ñ", "n").split())
        return any(
            " ".join(str(anchor or "").casefold().replace("ñ", "n").split()) in normalized
            for anchor in group
            if str(anchor or "").strip()
        )

    @classmethod
    def _candidate_public_support(cls, topic: EvidenceTopic, item: dict[str, Any]) -> dict[str, Any]:
        groups = tuple(topic.support_anchor_groups or ())
        if not groups:
            return {
                "applicable": False,
                "status": "not_assessed",
                "direct_support": False,
                "context_support": False,
                "rich_support": False,
                "groups_required": 0,
                "document_groups_matched": 0,
                "sentence_groups_matched": 0,
                "year_matched": True,
            }
        if topic.endpoint == "news":
            values = [
                item.get("title"), item.get("summary"),
                item.get("event_name"), item.get("event_summary"),
            ]
            publication_value = item.get("date") or item.get("publication_date")
        else:
            paper = item.get("paper") if isinstance(item.get("paper"), dict) else {}
            section = item.get("section") if isinstance(item.get("section"), dict) else {}
            values = [
                paper.get("title"), section.get("title"), section.get("summary"),
                item.get("paper_title"), item.get("title"), item.get("summary"),
                item.get("content"), item.get("text"), item.get("chunk_text"), item.get("abstract"),
            ]
            publication_value = item.get("publication_date") or item.get("date") or paper.get("date") or paper.get("year")
        full_text = " ".join(str(value or "") for value in values)
        sentences = [
            sentence.strip()
            for value in values
            for sentence in re.split(r"(?<=[.!?])\s+|\s*[|]\s*", str(value or ""))
            if sentence.strip()
        ]
        document_groups = sum(cls._support_group_matches(full_text, group) for group in groups)
        sentence_groups = max(
            (sum(cls._support_group_matches(sentence, group) for group in groups) for sentence in sentences),
            default=0,
        )
        required_year = str(topic.required_year or "")
        body_year_matched = not required_year or required_year in full_text
        publication_year_matched = bool(required_year and required_year in str(publication_value or ""))
        year_matched = body_year_matched or publication_year_matched
        content_chars = len(" ".join(str(value or "") for value in values[1:]).strip())
        normalized_full_text = " ".join(full_text.casefold().split())
        likely_off_topic = topic.endpoint == "news" and any(
            phrase in normalized_full_text
            for phrase in (
                "air quality", "ozone extremes", "heat and ozone",
                "greenhouse gases in oceans are altered", "microbial communities",
                "mangrove",
            )
        )
        direct = bool(
            not likely_off_topic
            and sentence_groups == len(groups)
            and body_year_matched
            and content_chars >= 80
        )
        partial = document_groups >= max(1, len(groups) - 1) and content_chars >= 80
        context_support = bool(
            not likely_off_topic
            and year_matched
            and document_groups == len(groups)
            and content_chars >= 120
        )
        explicit_context_years = sorted(set(re.findall(r"\b(?:19|20)\d{2}\b", full_text)))
        return {
            "applicable": True,
            "status": "direct" if direct else "contextual" if context_support else "partial" if partial else "not_supported",
            "direct_support": direct,
            "context_support": context_support,
            "rich_support": direct and content_chars >= 300,
            "groups_required": len(groups),
            "document_groups_matched": document_groups,
            "sentence_groups_matched": sentence_groups,
            "required_year": topic.required_year,
            "year_matched": year_matched,
            "body_year_matched": body_year_matched,
            "publication_year_matched": publication_year_matched,
            "explicit_context_years": explicit_context_years,
            "likely_off_topic": likely_off_topic,
            "content_chars": content_chars,
        }

    def _candidate_inventory_records(
        self,
        topic: EvidenceTopic,
        items: list[dict[str, Any]],
        selected_items: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], ...]:
        """Create stable, candidate-level provenance records without judging utility."""
        selected_ids = {id(item) for item in selected_items}
        cutoff = getattr(self, "_active_information_cutoff_date", None)
        records: list[dict[str, Any]] = []
        for rank, item in enumerate(items, start=1):
            paper = item.get("paper") if isinstance(item.get("paper"), dict) else {}
            section = item.get("section") if isinstance(item.get("section"), dict) else {}
            entity = item.get("entity") if isinstance(item.get("entity"), dict) else {}
            title = self._source_title(item) if topic.endpoint == "paper" else str(
                item.get("title") or item.get("event_name") or "Untitled item"
            )
            summary = str(
                item.get("summary") or item.get("event_summary") or item.get("content")
                or item.get("text") or item.get("abstract") or section.get("summary")
                or section.get("text") or entity.get("description") or ""
            ).strip()
            region_aliases = self._region_aliases_for_news(
                getattr(self, "_active_forecast_scope", None)
            )
            region_text = f"{title} {summary}".casefold()
            region_relevance = (
                "global"
                if self._region_for_search(getattr(self, "_active_forecast_scope", None)) is None
                else "target_region_direct"
                if any(alias.casefold() in region_text for alias in region_aliases)
                else "region_unverified"
            )
            date_value = item.get("date") or item.get("publication_date") or paper.get("date") or paper.get("year")
            parsed_date = self._parse_date_string(date_value)
            rejection_code = None
            hard_filter_status = "hard_safe"
            if parsed_date and cutoff and parsed_date.date() > cutoff.date():
                hard_filter_status = "hard_rejected"
                rejection_code = "post_cutoff"
            elif not parsed_date:
                hard_filter_status = "needs_date_review"
            source_id = (
                item.get("id") or item.get("news_id") or item.get("event_id")
                or paper.get("id") or item.get("doi") or paper.get("doi") or item.get("url")
            )
            candidate_id = "candidate_" + _sha256_json({
                "endpoint": topic.endpoint,
                "title": title,
                "date": str(date_value or ""),
                "source_id": str(source_id or ""),
            })[:16]
            public_support = self._candidate_public_support(topic, item)
            records.append({
                "candidate_id": candidate_id,
                "endpoint": topic.endpoint,
                "query": topic.query,
                "query_role": topic.query_role,
                "event_class": topic.event_class,
                "query_fingerprint": self._query_fingerprint(topic),
                "rank": rank,
                "api_selected_after_dedup": id(item) in selected_ids,
                "source_id": source_id,
                "source_title": title,
                "publication_date": str(date_value or "") or None,
                "source_url": item.get("url"),
                "source_name": item.get("news_source") or paper.get("journal"),
                "ranking_score": item.get("score"),
                "summary": summary,
                "region_relevance": region_relevance,
                "hard_filter_status": hard_filter_status,
                "hard_rejection_code": rejection_code,
                "selection_status": "unreviewed",
                "utility_score": None,
                "public_support_assessment": public_support,
            })
        return tuple(records)

    def _format_paper_topic(self, topic: EvidenceTopic, response: dict[str, Any]) -> str:
        route = response.get("route", "unknown")
        evidence = response.get("evidence") if isinstance(response.get("evidence"), list) else []
        meta = response.get("meta") if isinstance(response.get("meta"), dict) else {}
        selected_count = int(meta.get("selected_count") or len(evidence) or 0)
        evidence_text = (response.get("evidence_text") or "").strip()

        lines = [
            f"### {topic.title}",
            "",
            f"- Query: `{topic.query}`",
            f"- Endpoint: `/v1/search`",
            f"- Time range: `{topic.time_range or 'none'}`",
            f"- Route: `{route}`",
            f"- Candidate evidence count: {selected_count}",
            f"- {self._candidate_use_guidance(topic)}",
        ]
        if topic.purpose:
            lines.append(f"- Purpose: {topic.purpose}")

        if not evidence_text or selected_count == 0 or route != "selected_evidence":
            reason = meta.get("coverage_failure_reason") or "no selected evidence"
            lines.extend(["", f"No scientific evidence was returned for this topic. Coverage note: {reason}"])
            return "\n".join(lines)

        lines.extend(["", "Evidence summary:", "", evidence_text[: self.evidence_chars].strip()])
        if evidence:
            lines.extend(["", "Source titles:"])
            for item in evidence[: self.max_evidence_items]:
                rank = item.get("rank", "?")
                score = item.get("score")
                score_text = f", ranking_score={float(score):.3f}" if isinstance(score, (int, float)) else ""
                lines.append(f"- [{rank}] {self._source_title(item)}{score_text}")
        return "\n".join(lines)

    def _format_news_topic(self, topic: EvidenceTopic, response: dict[str, Any]) -> str:
        route = response.get("route", "unknown")
        news = response.get("news") if isinstance(response.get("news"), list) else []
        meta = response.get("meta") if isinstance(response.get("meta"), dict) else {}
        selected_count = int(meta.get("selected_count") or len(news) or 0)
        lines = [
            f"### {topic.title}",
            "",
            f"- Query: `{topic.query}`",
            f"- Endpoint: `/v1/search/news`",
            f"- Time range: `{topic.time_range or 'none'}`",
            f"- Route: `{route}`",
            f"- Candidate news count: {selected_count}",
            f"- {self._candidate_use_guidance(topic)}",
        ]
        if topic.purpose:
            lines.append(f"- Purpose: {topic.purpose}")
        if selected_count == 0 or not news:
            compact_markdown = self._compact_news_topic(topic, response)
            return "\n".join(lines)
        lines.extend(["", self._format_news_items(news[: self.max_evidence_items])])
        return "\n".join(lines)

    def _format_topic_pair(self, topic: EvidenceTopic, response: dict[str, Any]) -> TopicResult:
        if topic.endpoint == "news":
            news = response.get("news") if isinstance(response.get("news"), list) else []
            raw_markdown = self._format_news_topic(topic, response)
            candidates = self._select_candidates(news, self.max_evidence_items)
            inventory_records = self._candidate_inventory_records(topic, news, candidates)
            if not candidates:
                status = "zero_candidates" if not news else "candidates_filtered_out"
                compact_markdown = self._compact_news_topic(topic, response)
                return TopicResult(
                    raw_markdown, "", compact_markdown, len(news), 0,
                    status=status, candidate_records=inventory_records,
                )
            candidate_response = dict(response)
            candidate_response["news"] = candidates
            candidate_response["meta"] = dict(response.get("meta") or {})
            candidate_response["meta"]["selected_count"] = len(candidates)
            compact_markdown = self._compact_news_topic(topic, candidate_response)
            direct_usable_count = sum(
                1 for record in inventory_records
                if record.get("api_selected_after_dedup")
                and record.get("hard_filter_status") == "hard_safe"
                and (record.get("public_support_assessment") or {}).get("direct_support") is True
            )
            context_usable_count = sum(
                1 for record in inventory_records
                if record.get("api_selected_after_dedup")
                and record.get("hard_filter_status") == "hard_safe"
                and (record.get("public_support_assessment") or {}).get("context_support") is True
            )
            return TopicResult(
                raw_markdown,
                self._format_news_topic(topic, candidate_response),
                compact_markdown,
                len(news),
                len(candidates),
                status=("usable_news" if (direct_usable_count or context_usable_count) else "returned_but_not_directly_usable"),
                candidate_records=inventory_records,
                direct_usable_count=direct_usable_count,
                context_usable_count=context_usable_count,
            )

        evidence = response.get("evidence") if isinstance(response.get("evidence"), list) else []
        raw_markdown = self._format_paper_topic(topic, response)
        candidates = self._select_candidates(evidence, self.max_evidence_items)
        inventory_records = self._candidate_inventory_records(topic, evidence, candidates)
        if response.get("route") != "selected_evidence" or not evidence:
            compact_markdown = self._compact_paper_topic(topic, response)
            status = "zero_candidates" if not evidence else "candidates_filtered_out"
            return TopicResult(
                raw_markdown, raw_markdown, compact_markdown, len(evidence), len(evidence),
                status=status, candidate_records=inventory_records,
            )
        candidate_response = dict(response)
        candidate_response["evidence"] = candidates
        candidate_response["evidence_text"] = self._format_paper_items_as_evidence_text(candidates)
        candidate_response["meta"] = dict(response.get("meta") or {})
        candidate_response["meta"]["selected_count"] = len(candidates)
        compact_markdown = self._compact_paper_topic(topic, candidate_response)
        direct_usable_count = sum(
            1 for record in inventory_records
            if record.get("api_selected_after_dedup")
            and record.get("hard_filter_status") != "hard_rejected"
            and (record.get("public_support_assessment") or {}).get("direct_support") is True
        )
        context_usable_count = sum(
            1 for record in inventory_records
            if record.get("api_selected_after_dedup")
            and record.get("hard_filter_status") != "hard_rejected"
            and (record.get("public_support_assessment") or {}).get("context_support") is True
        )
        return TopicResult(
            raw_markdown,
            self._format_paper_topic(topic, candidate_response),
            compact_markdown,
            len(evidence),
            len(candidates),
            status="usable",
            candidate_records=inventory_records,
            direct_usable_count=direct_usable_count,
            context_usable_count=context_usable_count,
        )

    def _query_fingerprint(self, topic: EvidenceTopic) -> str:
        return _sha256_json({
            "endpoint": topic.endpoint,
            "query": topic.query,
            "time_range": topic.time_range,
            "top_k": topic.top_k,
            "base_url": getattr(self.client, "base_url", ""),
        })

    def _retrieve_topic_response(self, topic: EvidenceTopic) -> tuple[dict[str, Any], dict[str, Any]]:
        fingerprint = self._query_fingerprint(topic)
        snapshot_dir = getattr(self, "_active_snapshot_dir", None)
        snapshot_path = Path(snapshot_dir) / f"{fingerprint}.json" if snapshot_dir else None
        reuse = os.getenv("OCEANGRAPH_REUSE_SNAPSHOTS", "true").casefold() in {"1", "true", "yes", "on"}
        response: Optional[dict[str, Any]] = None
        snapshot_reused = False
        if reuse and snapshot_path and snapshot_path.exists():
            try:
                loaded = json.loads(snapshot_path.read_text(encoding="utf-8"))
                response = loaded.get("response") if isinstance(loaded, dict) else None
                snapshot_reused = isinstance(response, dict)
            except (OSError, json.JSONDecodeError):
                response = None

        if response is None:
            if topic.endpoint == "news":
                response = self.client.search_news(topic.query, top_k=topic.top_k, time_range=topic.time_range)
            else:
                response = self.client.search_paper(topic.query, top_k=topic.top_k, time_range=topic.time_range)
            if snapshot_path:
                snapshot_path.parent.mkdir(parents=True, exist_ok=True)
                payload = {
                    "schema_version": RETRIEVER_SCHEMA_VERSION,
                    "query_fingerprint": fingerprint,
                    "retrieved_at": datetime.now().isoformat(),
                    "topic": {
                        "title": topic.title,
                        "query": topic.query,
                        "endpoint": topic.endpoint,
                        "time_range": topic.time_range,
                        "top_k": topic.top_k,
                        "purpose": topic.purpose,
                        "query_role": topic.query_role,
                    },
                    "response": response,
                }
                temporary = snapshot_path.with_suffix(".json.tmp")
                temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                temporary.replace(snapshot_path)

        return response, {
            "query_fingerprint": fingerprint,
            "response_sha256": _sha256_json(response),
            "snapshot_path": str(snapshot_path) if snapshot_path else None,
            "snapshot_reused": snapshot_reused,
        }

    def _retrieve_topic(self, topic: EvidenceTopic, index: int, total: int) -> TopicResult:
        endpoint_label = "news" if topic.endpoint == "news" else "paper"
        print(f"[{index}/{total}] {topic.title}: OceanGraph {endpoint_label} search...", flush=True)
        try:
            response, snapshot_metadata = self._retrieve_topic_response(topic)
        except Exception as exc:
            print(f"[{index}/{total}] {topic.title}: failed ({type(exc).__name__})", flush=True)
            markdown = "\n".join([
                f"### {topic.title}",
                "",
                f"- Query: `{topic.query}`",
                f"- Endpoint: `{'/v1/search/news' if topic.endpoint == 'news' else '/v1/search'}`",
                "- Route: request_failed",
                "- Candidate evidence count: 0",
                "",
                f"No evidence was returned for this topic. Error: {type(exc).__name__}: {str(exc)[:180]}",
            ])
            compact = "\n".join([
                f"### {topic.title}",
                f"- Query: `{topic.query}`",
                f"- Status: request failed ({type(exc).__name__})",
            ])
            return TopicResult(
                markdown,
                "" if topic.endpoint == "news" else markdown,
                compact,
                0,
                0,
                failed=True,
                status="request_failed",
                query_fingerprint=self._query_fingerprint(topic),
            )
        print(f"[{index}/{total}] {topic.title}: done", flush=True)
        return replace(self._format_topic_pair(topic, response), **snapshot_metadata)

    def _retrieve_news_topic_with_fallbacks(
        self,
        topic: EvidenceTopic,
        index: int,
        total: int,
        date_obj: datetime,
        forecast_scope: Optional[dict],
    ) -> TopicResult:
        result = self._retrieve_topic(topic, index, total)
        if result.failed or result.raw_count > 0:
            return result

        fallback_topics = self._news_fallback_topics_for(topic, date_obj, forecast_scope)
        if not fallback_topics:
            return result

        raw_parts = [result.raw_markdown]
        candidate_parts = [result.candidate_markdown] if result.candidate_markdown else []
        compact_parts = [result.compact_markdown]
        recovery_queries: list[str] = []
        fallback_details: list[dict[str, Any]] = []
        best_result = result

        for fallback_index, fallback_topic in enumerate(fallback_topics, start=1):
            print(
                f"[{index}/{total}] {topic.title}: zero news candidates; "
                f"fallback {fallback_index}/{len(fallback_topics)}",
                flush=True,
            )
            fallback_result = self._retrieve_topic(fallback_topic, index, total)
            recovery_queries.append(fallback_topic.query)
            fallback_details.append({
                "title": fallback_topic.title,
                "query": fallback_topic.query,
                "query_fingerprint": fallback_result.query_fingerprint,
                "response_sha256": fallback_result.response_sha256,
                "snapshot_path": fallback_result.snapshot_path,
                "snapshot_reused": fallback_result.snapshot_reused,
                "raw_count": fallback_result.raw_count,
                "candidate_count": fallback_result.candidate_count,
                "status": fallback_result.status,
                "failed": fallback_result.failed,
            })
            raw_parts.append(fallback_result.raw_markdown)
            if fallback_result.candidate_markdown:
                candidate_parts.append(fallback_result.candidate_markdown)
            compact_parts.append(fallback_result.compact_markdown)
            if fallback_result.candidate_count > 0:
                best_result = fallback_result
                break

        status = best_result.status
        if best_result.candidate_count == 0 and any(query for query in recovery_queries):
            status = "zero_candidates"
        return TopicResult(
            raw_markdown="\n\n".join(part for part in raw_parts if part),
            candidate_markdown="\n\n".join(part for part in candidate_parts if part),
            compact_markdown="\n\n".join(part for part in compact_parts if part),
            raw_count=best_result.raw_count,
            candidate_count=best_result.candidate_count,
            failed=best_result.failed,
            status=status,
            recovery_queries=tuple(recovery_queries),
            fallback_details=tuple(fallback_details),
            api_call_count=1 + len(fallback_details),
            query_fingerprint=result.query_fingerprint,
            response_sha256=result.response_sha256,
            snapshot_path=result.snapshot_path,
            snapshot_reused=result.snapshot_reused,
            candidate_records=best_result.candidate_records,
            direct_usable_count=best_result.direct_usable_count,
            context_usable_count=best_result.context_usable_count,
        )

    @staticmethod
    def _safe_id(value: Optional[str], default: str = "initial") -> str:
        text = str(value or default).strip().lower().replace(" ", "_").replace("-", "_")
        safe = "".join(ch for ch in text if ch.isalnum() or ch == "_").strip("_")
        return safe or default

    @classmethod
    def _resolve_retrieval_id(cls, retrieval_id: Optional[str] = None) -> str:
        """Resolve the retrieval batch identifier."""
        if retrieval_id not in (None, ""):
            return cls._safe_id(retrieval_id)
        return cls._safe_id("initial")

    @staticmethod
    def _query_plan_items(query_plan: Optional[Any]) -> list[dict[str, Any]]:
        if query_plan is None:
            return []
        if isinstance(query_plan, list):
            return [item for item in query_plan if isinstance(item, dict)]
        if isinstance(query_plan, dict):
            for key in ("queries", "items", "query_plan", "retrieval_queries"):
                items = query_plan.get(key)
                if isinstance(items, list):
                    return [item for item in items if isinstance(item, dict)]
        raise ValueError("query_plan must be a list of query items or a dict containing a query item list.")

    @classmethod
    def _complete_public_query_metadata(
        cls,
        *,
        query: str,
        endpoint: str,
        retrieval_id: str,
        date_obj: Optional[datetime],
        forecast_scope: Optional[dict],
        query_role: Optional[str],
        event_class: Optional[str],
        support_anchor_groups: tuple[tuple[str, ...], ...],
        required_year: Optional[str],
    ) -> tuple[Optional[str], Optional[str], tuple[tuple[str, ...], ...], Optional[str]]:
        """Restore typed metadata that agents commonly omit from supplemental plans."""
        if date_obj is None:
            return query_role, event_class, support_anchor_groups, required_year
        region = cls._region_for_search(forecast_scope)
        region_name = region[0].casefold() if region else ""
        news_entry = cls.NEWS_EVENT_QUERY_CATALOG.get(region_name)
        paper_entry = cls.PAPER_PUBLIC_CONTEXT_CATALOG.get(region_name)
        normalized_query = " ".join(query.casefold().split())
        normalized_batch = cls._safe_id(retrieval_id)
        years = re.findall(r"\b(?:19|20)\d{2}\b", query)
        event_year, context_year = cls._event_query_years(date_obj)

        if endpoint == "news" and news_entry:
            query_role = query_role or (
                "news_event_recovery"
                if normalized_query == " ".join(str(news_entry.get("recovery") or "").format(
                    year=event_year,
                    context_year=context_year,
                    target_year=date_obj.year,
                ).casefold().split())
                else "supplemental_public_context"
            )
            event_class = event_class or str(news_entry.get("event_class") or "regional_event")
            support_anchor_groups = support_anchor_groups or tuple(
                tuple(group) for group in news_entry.get("anchors") or ()
            )
            required_year = required_year or (years[-1] if years else None)

        paper_queries = set()
        if paper_entry:
            for key in ("query", "recovery"):
                value = str(paper_entry.get(key) or "").format(
                    year=date_obj.year,
                    context_year=date_obj.year - 1,
                )
                if value:
                    paper_queries.add(" ".join(value.casefold().split()))
        paper_is_public = bool(
            endpoint == "paper"
            and paper_entry
            and (
                query_role == "paper_public_context"
                or "public" in normalized_batch
                or normalized_query in paper_queries
            )
        )
        if paper_is_public:
            query_role = query_role or "paper_public_context"
            event_class = event_class or str(paper_entry.get("event_class") or "paper_public_context")
            support_anchor_groups = support_anchor_groups or tuple(
                tuple(group) for group in paper_entry.get("anchors") or ()
            )
            catalog_year = paper_entry.get("required_year")
            required_year = required_year or (str(catalog_year) if catalog_year else None)

        return query_role, event_class, support_anchor_groups, required_year

    @classmethod
    def _topics_from_query_plan(
        cls,
        query_plan: Optional[Any],
        retrieval_id: str,
        default_time_range: str,
        date_obj: Optional[datetime] = None,
        forecast_scope: Optional[dict] = None,
    ) -> list[EvidenceTopic]:
        items = cls._query_plan_items(query_plan)
        if not items:
            return []

        has_item_retrieval_ids = any(item.get("retrieval_id") for item in items)
        selected_items = []
        for item in items:
            item_id = item.get("retrieval_id")
            item_retrieval_id = cls._safe_id(item_id, retrieval_id) if item_id else None
            same_initial_batch = bool(
                item_retrieval_id
                and cls._is_initial_retrieval_id(item_retrieval_id)
                and cls._is_initial_retrieval_id(retrieval_id)
            )
            if (
                has_item_retrieval_ids
                and item_retrieval_id
                and item_retrieval_id != retrieval_id
                and not same_initial_batch
            ):
                continue
            if has_item_retrieval_ids and item_retrieval_id is None:
                continue
            selected_items.append(item)

        safe_retrieval_id = cls._safe_id(retrieval_id)
        is_initial = cls._is_initial_retrieval_id(safe_retrieval_id)
        paper_limit = DEFAULT_INITIAL_PAPER_QUERY_LIMIT if is_initial else DEFAULT_TARGETED_PAPER_QUERY_LIMIT
        baseline_limit = DEFAULT_INITIAL_BASELINE_QUERY_LIMIT if is_initial else 0
        news_limit = DEFAULT_INITIAL_NEWS_QUERY_LIMIT if is_initial else DEFAULT_TARGETED_NEWS_QUERY_LIMIT
        paper_count = 0
        baseline_count = 0
        news_count = 0
        topics = []
        for index, item in enumerate(selected_items, start=1):
            query = str(item.get("query") or "").strip()
            if not query:
                continue
            endpoint = str(item.get("endpoint") or "paper").strip().lower()
            endpoint = "news" if endpoint in ("news", "/v1/search/news", "event", "events") else "paper"
            query_role = str(item.get("query_role") or "").strip() or None
            event_class = str(item.get("event_class") or "").strip() or None
            support_anchor_groups = tuple(
                tuple(str(anchor) for anchor in group if str(anchor or "").strip())
                for group in (item.get("support_anchor_groups") or [])
                if isinstance(group, (list, tuple))
            )
            required_year = str(item.get("required_year") or "").strip() or None
            query_role, event_class, support_anchor_groups, required_year = cls._complete_public_query_metadata(
                query=query,
                endpoint=endpoint,
                retrieval_id=retrieval_id,
                date_obj=date_obj,
                forecast_scope=forecast_scope,
                query_role=query_role,
                event_class=event_class,
                support_anchor_groups=support_anchor_groups,
                required_year=required_year,
            )
            if endpoint == "news":
                if news_count >= news_limit:
                    continue
                news_count += 1
            else:
                if query_role == "seasonal_baseline":
                    if baseline_count >= baseline_limit:
                        continue
                    baseline_count += 1
                else:
                    if paper_count >= paper_limit:
                        continue
                    paper_count += 1
            try:
                default_top_k = DEFAULT_NEWS_TOP_K if endpoint == "news" else DEFAULT_QUERY_PLAN_TOP_K
                top_k = int(item.get("top_k") or default_top_k)
            except (TypeError, ValueError):
                top_k = DEFAULT_NEWS_TOP_K if endpoint == "news" else DEFAULT_QUERY_PLAN_TOP_K
            top_k = max(1, min(top_k, MAX_NEWS_TOP_K if endpoint == "news" else DEFAULT_TOP_K))
            title = str(item.get("title") or f"{retrieval_id} query {index}").strip()
            topics.append(EvidenceTopic(
                title=title,
                query=query,
                endpoint=endpoint,
                time_range=str(item.get("time_range") or default_time_range),
                top_k=top_k,
                purpose=str(item.get("purpose") or "").strip() or None,
                query_role=query_role,
                event_class=event_class,
                support_anchor_groups=support_anchor_groups,
                required_year=required_year,
            ))
        return topics

    @classmethod
    def _ensure_initial_query_contract(
        cls,
        topics: list[EvidenceTopic],
        date_obj: datetime,
        forecast_scope: Optional[dict],
    ) -> tuple[list[EvidenceTopic], dict[str, Any]]:
        """Inject bounded OceanGraph-only lanes omitted by a custom initial plan."""
        completed = list(topics)
        existing_roles = {str(topic.query_role or "") for topic in completed}
        existing_queries = {" ".join(topic.query.casefold().split()) for topic in completed}
        injected_roles: list[str] = []

        region = cls._region_for_search(forecast_scope)
        region_name, query_name = region if region else ("Global", "global ocean")
        required_paper_topics = [
            EvidenceTopic(
                f"{region_name} canonical regional oceanography",
                f"{query_name} circulation bathymetry coastal geometry fronts stratification",
                "paper",
                cls._paper_time_range(date_obj),
                DEFAULT_QUERY_PLAN_TOP_K,
                "canonical region-specific mechanisms and geographic controls",
                "regional_canonical",
            ),
            EvidenceTopic(
                f"{region_name} seasonal and climate-mode controls",
                f"{query_name} {calendar.month_name[date_obj.month]} "
                f"{cls.REGION_SEASONAL_QUERY_TERMS.get(region_name.casefold(), 'seasonal circulation mixing ocean response')}",
                "paper",
                cls._paper_time_range(date_obj),
                DEFAULT_QUERY_PLAN_TOP_K,
                "seasonal forcing and relevant basin-scale climate modes",
                "seasonal_climate_mode",
            ),
        ]
        required_topics = (
            required_paper_topics
            + cls._public_context_paper_topics_for(date_obj, forecast_scope)
            + cls._news_topics_for(date_obj, forecast_scope)
        )
        for topic in required_topics:
            role = str(topic.query_role or "")
            normalized_query = " ".join(topic.query.casefold().split())
            if role in existing_roles or normalized_query in existing_queries:
                continue
            completed.append(topic)
            existing_roles.add(role)
            existing_queries.add(normalized_query)
            injected_roles.append(role)

        required_roles = [
            "regional_canonical",
            "seasonal_climate_mode",
        ]
        required_roles.extend(
            str(topic.query_role)
            for topic in required_topics
            if topic.query_role and str(topic.query_role) not in required_roles
        )
        return completed, {
            "schema_version": QUERY_CONTRACT_VERSION,
            "required_roles": required_roles,
            "satisfied_roles": sorted(role for role in required_roles if role in existing_roles),
            "injected_roles": injected_roles,
            "complete": all(role in existing_roles for role in required_roles),
        }

    @staticmethod
    def _context_output_paths(target_date: str, forecast_scope: Optional[dict], retrieval_id: Optional[str] = None) -> dict[str, Path]:
        reports_dir = Path(os.environ.get(
            "OCEAN_FORECAST_REPORTS_DIR",
            str(Path.cwd() / "reports"),
        )) / "context"
        reports_dir.mkdir(parents=True, exist_ok=True)
        slug = "global"
        if forecast_scope and forecast_scope.get("scope_type") == "regional":
            slug = forecast_scope.get("region_slug") or str(forecast_scope.get("region_name") or "regional").lower().replace(" ", "_")
        prefix = f"OceanContext_{target_date}_{slug}"
        if retrieval_id:
            prefix = f"{prefix}_{OceanContextRetriever._safe_id(retrieval_id)}"
        return {
            "paper_raw": reports_dir / f"{prefix}_paper_raw.md",
            "paper_candidates": reports_dir / f"{prefix}_paper_candidates.md",
            "news_raw": reports_dir / f"{prefix}_news_raw.md",
            "news_candidates": reports_dir / f"{prefix}_news_candidates.md",
            "context": reports_dir / f"{prefix}_evidence_context.md",
            "curated_context": reports_dir / f"{prefix}_curated_evidence_context.md",
            "query_audit": reports_dir / f"{prefix}_query_audit.json",
            "candidate_inventory": reports_dir / f"{prefix}_candidate_inventory.json",
        }

    @classmethod
    def merge_retrieval_artifacts(
        cls,
        candidate_inventory_paths: list[Any],
        query_audit_paths: list[Any],
        output_candidate_inventory_path: Any,
        output_query_audit_path: Any,
    ) -> dict[str, str]:
        """Merge every retrieval batch into one deterministic report-facing view."""
        inventories = []
        for path_value in candidate_inventory_paths:
            path = Path(path_value)
            if path.exists():
                inventories.append((path, json.loads(path.read_text(encoding="utf-8"))))
        audits = []
        for path_value in query_audit_paths:
            path = Path(path_value)
            if path.exists():
                audits.append((path, json.loads(path.read_text(encoding="utf-8"))))
        if not inventories or not audits:
            raise ValueError("At least one candidate inventory and query audit are required for merging.")

        context_ids = {str(data.get("context_run_id") or "") for _, data in inventories + audits}
        target_dates = {str(data.get("target_date") or "") for _, data in inventories + audits}
        cutoff_dates = {str(data.get("information_cutoff_date") or "") for _, data in inventories + audits}
        if len(context_ids) != 1 or len(target_dates) != 1 or len(cutoff_dates) != 1:
            raise ValueError("Retrieval artifacts must share context_run_id, target_date, and information cutoff.")

        target_date = next(iter(target_dates))
        date_obj = cls.parse_date(target_date)
        forecast_scope = next((data.get("forecast_scope") for _, data in audits if data.get("forecast_scope")), {})
        topic_by_fingerprint: dict[str, dict[str, Any]] = {}
        merged_topics: list[dict[str, Any]] = []
        seen_topics: set[tuple[str, str]] = set()
        for _, audit in audits:
            retrieval_id = str(audit.get("retrieval_id") or "default")
            for raw_topic in audit.get("topics") or []:
                topic = dict(raw_topic)
                role, event_class, anchors, required_year = cls._complete_public_query_metadata(
                    query=str(topic.get("query") or ""),
                    endpoint=str(topic.get("endpoint") or "paper"),
                    retrieval_id=retrieval_id,
                    date_obj=date_obj,
                    forecast_scope=forecast_scope,
                    query_role=str(topic.get("query_role") or "").strip() or None,
                    event_class=str(topic.get("event_class") or "").strip() or None,
                    support_anchor_groups=tuple(tuple(group) for group in topic.get("support_anchor_groups") or ()),
                    required_year=str(topic.get("required_year") or "").strip() or None,
                )
                topic.update({
                    "retrieval_id": retrieval_id,
                    "query_role": role,
                    "event_class": event_class,
                    "support_anchor_groups": [list(group) for group in anchors],
                    "required_year": required_year,
                })
                fingerprint = str(topic.get("query_fingerprint") or "")
                if fingerprint:
                    topic_by_fingerprint[fingerprint] = topic
                topic_key = (fingerprint, retrieval_id)
                if topic_key not in seen_topics:
                    merged_topics.append(topic)
                    seen_topics.add(topic_key)

        def candidate_quality(candidate: dict[str, Any]) -> tuple[int, int, int, int]:
            support = candidate.get("public_support_assessment") or {}
            return (
                int(support.get("direct_support") is True),
                int(support.get("context_support") is True),
                int(bool(candidate.get("query_role"))),
                len(str(candidate.get("summary") or "")),
            )

        merged_candidates: dict[tuple[str, str, str], dict[str, Any]] = {}
        for _, inventory in inventories:
            retrieval_id = str(inventory.get("retrieval_id") or "default")
            for raw_candidate in inventory.get("candidates") or []:
                candidate = dict(raw_candidate)
                fingerprint = str(candidate.get("query_fingerprint") or "")
                topic = topic_by_fingerprint.get(fingerprint) or {}
                for field in ("query_role", "event_class"):
                    if not candidate.get(field) and topic.get(field):
                        candidate[field] = topic[field]
                candidate["support_anchor_groups"] = candidate.get("support_anchor_groups") or topic.get("support_anchor_groups") or []
                candidate["required_year"] = candidate.get("required_year") or topic.get("required_year")
                candidate["retrieval_id"] = retrieval_id
                if (
                    candidate.get("query_role")
                    and candidate.get("support_anchor_groups")
                    and str(candidate.get("summary") or "").strip()
                ):
                    support_topic = EvidenceTopic(
                        title=str(candidate.get("source_title") or "Merged public-context candidate"),
                        query=str(candidate.get("query") or topic.get("query") or ""),
                        endpoint=str(candidate.get("endpoint") or topic.get("endpoint") or "paper"),
                        query_role=str(candidate.get("query_role") or "") or None,
                        event_class=str(candidate.get("event_class") or "") or None,
                        support_anchor_groups=tuple(
                            tuple(group) for group in candidate.get("support_anchor_groups") or ()
                        ),
                        required_year=str(candidate.get("required_year") or "") or None,
                    )
                    candidate["public_support_assessment"] = cls._candidate_public_support(
                        support_topic,
                        {
                            "title": candidate.get("source_title"),
                            "summary": candidate.get("summary"),
                            "date": candidate.get("publication_date"),
                            "publication_date": candidate.get("publication_date"),
                        },
                    )
                    support = candidate["public_support_assessment"]
                    if support.get("direct_support") is True:
                        candidate["public_context_eligibility"] = "direct_candidate"
                        candidate["minimum_utility_score"] = 0.65
                    elif support.get("context_support") is True:
                        candidate["public_context_eligibility"] = "contextual_candidate"
                        candidate["minimum_utility_score"] = 0.60
                    else:
                        candidate["public_context_eligibility"] = "not_supported"
                key = (
                    str(candidate.get("endpoint") or ""),
                    str(candidate.get("source_id") or candidate.get("source_title") or "").casefold(),
                    str(candidate.get("publication_date") or ""),
                )
                existing = merged_candidates.get(key)
                if existing is None or candidate_quality(candidate) > candidate_quality(existing):
                    primary, secondary = candidate, existing
                else:
                    primary, secondary = existing, candidate
                if secondary:
                    primary["retrieval_ids"] = sorted(set(
                        list(primary.get("retrieval_ids") or [primary.get("retrieval_id")])
                        + list(secondary.get("retrieval_ids") or [secondary.get("retrieval_id")])
                    ))
                    primary["query_fingerprints"] = sorted(set(
                        list(primary.get("query_fingerprints") or [primary.get("query_fingerprint")])
                        + list(secondary.get("query_fingerprints") or [secondary.get("query_fingerprint")])
                    ))
                else:
                    primary["retrieval_ids"] = [retrieval_id]
                    primary["query_fingerprints"] = [fingerprint] if fingerprint else []
                merged_candidates[key] = primary

        output_candidate = Path(output_candidate_inventory_path)
        output_audit = Path(output_query_audit_path)
        output_candidate.parent.mkdir(parents=True, exist_ok=True)
        generated_at = datetime.now().isoformat()
        merged_inventory = {
            "schema_version": CANDIDATE_INVENTORY_VERSION,
            "generated_at": generated_at,
            "context_run_id": next(iter(context_ids)),
            "retrieval_id": "merged",
            "retrieval_complete": True,
            "retrieval_batch_count": len(inventories),
            "target_date": target_date,
            "information_cutoff_date": next(iter(cutoff_dates)),
            "query_audit_path": str(output_audit),
            "source_paths": [str(path) for path, _ in inventories],
            "hard_rejection_codes": [
                "wrong_region", "post_cutoff", "unsupported_fact", "duplicate", "unusable_content",
            ],
            "selection_policy": {
                "minimum_public_utility_score": 0.65,
                "minimum_contextual_public_utility_score": 0.60,
                "allow_pre_cutoff_historical_context": True,
                "maximum_targeted_supplemental_rounds": 2,
            },
            "candidates": sorted(
                merged_candidates.values(),
                key=lambda item: (
                    str(item.get("endpoint") or ""),
                    str(item.get("source_title") or "").casefold(),
                    str(item.get("publication_date") or ""),
                ),
            ),
        }
        public_candidates = [
            item for item in merged_inventory["candidates"]
            if (
                item.get("endpoint") == "news"
                or item.get("query_role") == "paper_public_context"
            )
            and item.get("hard_filter_status") != "hard_rejected"
        ]
        direct_public_candidates = [
            item for item in public_candidates
            if (item.get("public_support_assessment") or {}).get("direct_support") is True
        ]
        contextual_public_candidates = [
            item for item in public_candidates
            if (
                (item.get("public_support_assessment") or {}).get("direct_support") is True
                or (item.get("public_support_assessment") or {}).get("context_support") is True
            )
        ]
        public_context_direct_usable_count = len(direct_public_candidates)
        public_context_usable_count = len(contextual_public_candidates)
        supplemental_queries = []
        seen_supplemental_queries = set()
        for _, audit in audits:
            for item in audit.get("supplemental_oceangraph_queries") or []:
                key = (
                    str(item.get("endpoint") or ""),
                    str(item.get("query") or "").casefold(),
                )
                if key in seen_supplemental_queries:
                    continue
                seen_supplemental_queries.add(key)
                supplemental_queries.append(item)
        merged_audit = {
            "schema_version": RETRIEVER_SCHEMA_VERSION,
            "generated_at": generated_at,
            "context_run_id": next(iter(context_ids)),
            "retrieval_id": "merged",
            "retrieval_complete": True,
            "retrieval_batch_count": len(audits),
            "target_date": target_date,
            "information_cutoff_date": next(iter(cutoff_dates)),
            "forecast_scope": forecast_scope,
            "source_paths": [str(path) for path, _ in audits],
            "public_context_direct_usable_count": public_context_direct_usable_count,
            "public_context_usable_count": public_context_usable_count,
            "eligible_public_candidate_ids": [
                item.get("candidate_id") for item in contextual_public_candidates
                if item.get("candidate_id")
            ],
            "supplemental_oceangraph_retrieval_recommended": public_context_usable_count == 0,
            "supplemental_oceangraph_queries": (
                supplemental_queries if public_context_usable_count == 0 else []
            ),
            "topics": merged_topics,
            "failed_queries": [item for _, audit in audits for item in (audit.get("failed_queries") or [])],
        }
        output_candidate.write_text(json.dumps(merged_inventory, ensure_ascii=False, indent=2), encoding="utf-8")
        output_audit.write_text(json.dumps(merged_audit, ensure_ascii=False, indent=2), encoding="utf-8")
        return {
            "candidate_inventory": str(output_candidate),
            "query_audit": str(output_audit),
        }

    def _refresh_merged_retrieval_artifacts(
        self,
        target_date: str,
        forecast_scope: Optional[dict],
        context_run_id: Optional[str],
    ) -> dict[str, str]:
        merged_paths = self._context_output_paths(target_date, forecast_scope, retrieval_id="merged")
        directory = merged_paths["candidate_inventory"].parent
        inventories = []
        audits = []
        for path in directory.glob(f"OceanContext_{target_date}_*_candidate_inventory.json"):
            if path == merged_paths["candidate_inventory"]:
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if str(data.get("context_run_id") or "") == str(context_run_id or ""):
                inventories.append(path)
        for path in directory.glob(f"OceanContext_{target_date}_*_query_audit.json"):
            if path == merged_paths["query_audit"]:
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if str(data.get("context_run_id") or "") == str(context_run_id or ""):
                audits.append(path)
        return self.merge_retrieval_artifacts(
            sorted(inventories),
            sorted(audits),
            merged_paths["candidate_inventory"],
            merged_paths["query_audit"],
        )

    def _retrieve_topics_to_files(
        self,
        *,
        target_date: str,
        forecast_scope: Optional[dict],
        paper_topics: list[EvidenceTopic],
        news_topics: list[EvidenceTopic],
        retrieval_id: Optional[str] = None,
        query_contract: Optional[dict[str, Any]] = None,
    ) -> str:
        date_obj = self.parse_date(target_date)
        self._active_target_date = date_obj
        self._active_forecast_scope = forecast_scope or {}
        cutoff_value = (
            (forecast_scope or {}).get("information_cutoff_date")
            or (forecast_scope or {}).get("init_date")
            or target_date
        )
        try:
            self._active_information_cutoff_date = self.parse_date(str(cutoff_value))
        except ValueError:
            self._active_information_cutoff_date = date_obj
        generated_at = datetime.now().isoformat()
        context_run_id = None
        if forecast_scope:
            context_run_id = forecast_scope.get("context_run_id") or forecast_scope.get("sample_id")
        paths = self._context_output_paths(target_date, forecast_scope, retrieval_id=retrieval_id)
        snapshot_scope = self._safe_id(str(context_run_id or "shared"))
        snapshot_batch = self._safe_id(retrieval_id or "default")
        self._active_snapshot_dir = paths["query_audit"].parent / "snapshots" / snapshot_scope / snapshot_batch
        self._active_snapshot_dir.mkdir(parents=True, exist_ok=True)
        year = date_obj.year
        month_name = calendar.month_name[date_obj.month]
        region = self._region_for_search(forecast_scope)
        all_topics = paper_topics + news_topics

        header = [
            "# Ocean-Domain Context Package",
            "",
            f"**Generated At:** {generated_at}",
            f"**Context Run ID:** {context_run_id or 'not provided'}",
            f"**Target Date:** {target_date}",
            f"**Month:** {month_name} {year}",
            f"**Scope:** {'regional - ' + region[1] if region else 'global'}",
            f"**Retrieval ID:** {retrieval_id or 'default'}",
            "**Language:** English",
            "**Scientific Evidence Source:** Paper/Wiki `/v1/search`",
            "**News/Event Evidence Source:** News/Wiki `/v1/search/news`",
            "",
        ]
        paper_raw_sections = header + ["## Scientific Evidence Context", ""]
        paper_candidate_sections = header + ["## Candidate Scientific Evidence", ""]
        news_raw_sections = header + ["## News and Event Context", ""]
        news_candidate_sections = header + ["## Candidate News and Event Context", ""]
        compact_sections = []
        failed_queries = []
        audit_topics: list[dict[str, Any]] = []
        candidate_inventory_records: list[dict[str, Any]] = []

        paper_public_direct_usable_total = 0
        paper_public_context_usable_total = 0
        for index, topic in enumerate(paper_topics, start=1):
            result = self._retrieve_topic(topic, index, len(all_topics))
            candidate_inventory_records.extend(result.candidate_records)
            paper_raw_sections.extend([result.raw_markdown, ""])
            paper_candidate_sections.extend([result.candidate_markdown, ""])
            compact_sections.append(result.compact_markdown)
            if topic.query_role == "paper_public_context":
                paper_public_direct_usable_total += result.direct_usable_count
                paper_public_context_usable_total += result.context_usable_count
            audit_topics.append({
                "retrieval_id": retrieval_id or "default",
                "title": topic.title,
                "endpoint": "paper",
                "query": topic.query,
                "time_range": topic.time_range,
                "top_k": topic.top_k,
                "purpose": topic.purpose,
                "query_role": topic.query_role,
                "event_class": topic.event_class,
                "support_anchor_groups": [list(group) for group in topic.support_anchor_groups],
                "required_year": topic.required_year,
                "query_fingerprint": result.query_fingerprint,
                "response_sha256": result.response_sha256,
                "snapshot_path": result.snapshot_path,
                "snapshot_reused": result.snapshot_reused,
                "raw_count": result.raw_count,
                "candidate_count": result.candidate_count,
                "direct_usable_count": result.direct_usable_count,
                "context_usable_count": result.context_usable_count,
                "status": result.status,
                "api_call_count": result.api_call_count,
                "compact_chars": len(result.compact_markdown or ""),
                "failed": result.failed,
            })
            if result.failed:
                failed_queries.append({"title": topic.title, "query": topic.query, "endpoint": topic.endpoint})

        news_candidate_total = 0
        news_direct_usable_total = 0
        news_context_usable_total = 0
        existing_news_queries = {topic.query.lower() for topic in news_topics}
        for offset, topic in enumerate(news_topics, start=len(paper_topics) + 1):
            result = self._retrieve_news_topic_with_fallbacks(topic, offset, len(all_topics), date_obj, forecast_scope)
            candidate_inventory_records.extend(result.candidate_records)
            news_raw_sections.extend([result.raw_markdown, ""])
            if result.candidate_markdown:
                news_candidate_sections.extend([result.candidate_markdown, ""])
            compact_sections.append(result.compact_markdown)
            news_candidate_total += result.candidate_count
            news_direct_usable_total += result.direct_usable_count
            news_context_usable_total += result.context_usable_count
            existing_news_queries.update(query.lower() for query in result.recovery_queries)
            quality_flags = self._news_quality_flags(result.compact_markdown or "", forecast_scope, topic)
            audit_topics.append({
                "retrieval_id": retrieval_id or "default",
                "title": topic.title,
                "endpoint": "news",
                "query": topic.query,
                "time_range": topic.time_range,
                "top_k": topic.top_k,
                "purpose": topic.purpose,
                "query_role": topic.query_role,
                "event_class": topic.event_class,
                "support_anchor_groups": [list(group) for group in topic.support_anchor_groups],
                "required_year": topic.required_year,
                "query_fingerprint": result.query_fingerprint,
                "response_sha256": result.response_sha256,
                "snapshot_path": result.snapshot_path,
                "snapshot_reused": result.snapshot_reused,
                "raw_count": result.raw_count,
                "candidate_count": result.candidate_count,
                "direct_usable_count": result.direct_usable_count,
                "context_usable_count": result.context_usable_count,
                "status": result.status,
                "fallback_attempted": bool(result.recovery_queries),
                "fallback_queries": list(result.recovery_queries),
                "fallback_results": list(result.fallback_details),
                "api_call_count": result.api_call_count,
                "compact_chars": len(result.compact_markdown or ""),
                "quality_flags": quality_flags,
                "failed": result.failed,
            })
            if result.failed:
                failed_queries.append({"title": topic.title, "query": topic.query, "endpoint": topic.endpoint})

        recovery_topic_count = 0
        if news_topics and news_direct_usable_total == 0 and news_context_usable_total == 0:
            recovery_topics = self._news_recovery_topics_for(date_obj, forecast_scope, existing_news_queries)
            recovery_topic_count = len(recovery_topics)
            for recovery_index, topic in enumerate(recovery_topics, start=1):
                offset = len(paper_topics) + len(news_topics) + recovery_index
                print(
                    f"[{offset}/{len(all_topics) + len(recovery_topics)}] "
                    f"{topic.title}: news recovery search...",
                    flush=True,
                )
                result = self._retrieve_topic(topic, offset, len(all_topics) + len(recovery_topics))
                candidate_inventory_records.extend(result.candidate_records)
                news_raw_sections.extend([result.raw_markdown, ""])
                if result.candidate_markdown:
                    news_candidate_sections.extend([result.candidate_markdown, ""])
                compact_sections.append(result.compact_markdown)
                news_candidate_total += result.candidate_count
                news_direct_usable_total += result.direct_usable_count
                news_context_usable_total += result.context_usable_count
                quality_flags = self._news_quality_flags(result.compact_markdown or "", forecast_scope, topic)
                audit_topics.append({
                    "retrieval_id": retrieval_id or "default",
                    "title": topic.title,
                    "endpoint": "news",
                    "query": topic.query,
                    "time_range": topic.time_range,
                    "top_k": topic.top_k,
                    "purpose": topic.purpose,
                    "query_role": topic.query_role,
                    "event_class": topic.event_class,
                    "support_anchor_groups": [list(group) for group in topic.support_anchor_groups],
                    "required_year": topic.required_year,
                    "query_fingerprint": result.query_fingerprint,
                    "response_sha256": result.response_sha256,
                    "snapshot_path": result.snapshot_path,
                    "snapshot_reused": result.snapshot_reused,
                    "raw_count": result.raw_count,
                    "candidate_count": result.candidate_count,
                    "direct_usable_count": result.direct_usable_count,
                    "context_usable_count": result.context_usable_count,
                    "status": result.status,
                    "fallback_attempted": False,
                    "fallback_results": [],
                    "api_call_count": result.api_call_count,
                    "recovery_batch": True,
                    "compact_chars": len(result.compact_markdown or ""),
                    "quality_flags": quality_flags,
                    "failed": result.failed,
                })
                if result.failed:
                    failed_queries.append({"title": topic.title, "query": topic.query, "endpoint": topic.endpoint})
                if result.direct_usable_count > 0 or result.context_usable_count > 0:
                    break

        rules = [
            "## Evidence Selection Guidance",
            "",
            "- The items above are candidates, not pre-approved report content.",
            "- Decide which Paper/Wiki items support mechanism, regional oceanography, or interpretation of forecast fields.",
            "- Decide which News/Event items are useful as public or operational context.",
            "- News/Event items must not be used as quantitative evidence for the forecast diagnosis.",
            "- Reject News/Event items published or occurring after the information cutoff date; they cannot be used even as forecast background.",
            "- Ranking scores are internal retrieval scores, not confidence or probability.",
        ]

        paper_raw = "\n".join(paper_raw_sections).strip()
        paper_candidates = "\n".join(paper_candidate_sections).strip()
        news_raw = "\n".join(news_raw_sections).strip()
        news_candidates = "\n".join(news_candidate_sections).strip()
        context_text = self._compress_context_sections(header, compact_sections)
        total_api_call_count = sum(int(item.get("api_call_count") or 1) for item in audit_topics)
        supplemental_oceangraph_retrieval_recommended = self._supplemental_oceangraph_retrieval_is_recommended(
            audit_topics,
            news_context_usable_total + paper_public_context_usable_total,
        )
        supplemental_oceangraph_queries = (
            self._supplemental_oceangraph_queries_for(date_obj, forecast_scope, audit_topics)
            if supplemental_oceangraph_retrieval_recommended
            else []
        )
        if supplemental_oceangraph_queries:
            supplemental_lines = [
                "## Supplemental OceanGraph Retrieval Recommended",
                "",
                "OceanGraph News/Event context was sparse, generic, wrong-basin, or unstable. Run an additional targeted OceanGraph retrieval batch with the queries below and merge useful Paper/Wiki or News/Event items into the evidence notes.",
                "",
            ]
            for item in supplemental_oceangraph_queries:
                supplemental_lines.append(f"- `{item['endpoint']}` `{item['query']}` — {item['reason']}")
            context_text = f"{context_text.rstrip()}\n\n" + "\n".join(supplemental_lines)
        query_audit = {
            "schema_version": RETRIEVER_SCHEMA_VERSION,
            "generated_at": generated_at,
            "context_run_id": context_run_id,
            "target_date": target_date,
            "retrieval_id": retrieval_id or "default",
            "information_cutoff_date": self._active_information_cutoff_date.strftime("%Y-%m-%d"),
            "query_contract": query_contract or {
                "schema_version": QUERY_CONTRACT_VERSION,
                "required_roles": [],
                "satisfied_roles": sorted({str(topic.query_role) for topic in all_topics if topic.query_role}),
                "injected_roles": [],
                "complete": True,
            },
            "query_plan_sha256": _sha256_json([
                {
                    "title": topic.title,
                    "query": topic.query,
                    "endpoint": topic.endpoint,
                    "time_range": topic.time_range,
                    "top_k": topic.top_k,
                    "purpose": topic.purpose,
                    "query_role": topic.query_role,
                    "event_class": topic.event_class,
                    "support_anchor_groups": [list(group) for group in topic.support_anchor_groups],
                    "required_year": topic.required_year,
                }
                for topic in all_topics
            ]),
            "skill_version": RETRIEVER_SCHEMA_VERSION,
            "retriever_sha256": _sha256_file(Path(__file__).resolve()),
            "prompt_version": (
                (forecast_scope or {}).get("prompt_version")
                or os.getenv("OCEANSKILL_PROMPT_VERSION")
                or DEFAULT_OCEANSKILL_PROMPT_VERSION
            ),
            "snapshot_reuse_enabled": os.getenv("OCEANGRAPH_REUSE_SNAPSHOTS", "true").casefold() in {"1", "true", "yes", "on"},
            "snapshot_reused_count": sum(1 for item in audit_topics if item.get("snapshot_reused")),
            "snapshot_dir": str(self._active_snapshot_dir),
            "scope": "regional" if region else "global",
            "forecast_scope": forecast_scope or {},
            "region_query_name": region[1] if region else None,
            "paper_query_count": len(paper_topics),
            "news_query_count": len(news_topics),
            "logical_topic_count": len(audit_topics),
            "news_total_candidate_count": news_candidate_total,
            "news_direct_usable_count": news_direct_usable_total,
            "news_context_usable_count": news_context_usable_total,
            "paper_public_direct_usable_count": paper_public_direct_usable_total,
            "paper_public_context_usable_count": paper_public_context_usable_total,
            "public_context_direct_usable_count": news_direct_usable_total + paper_public_direct_usable_total,
            "public_context_usable_count": (
                news_context_usable_total + paper_public_context_usable_total
            ),
            "news_status_counts": {
                status: sum(
                    1 for item in audit_topics
                    if item.get("endpoint") == "news" and item.get("status") == status
                )
                for status in (
                    "zero_candidates", "candidates_filtered_out", "returned_but_not_directly_usable",
                    "usable_news", "request_failed",
                )
            },
            "supplemental_oceangraph_retrieval_recommended": supplemental_oceangraph_retrieval_recommended,
            "supplemental_oceangraph_queries": supplemental_oceangraph_queries,
            "total_query_count": total_api_call_count,
            "total_api_call_count": total_api_call_count,
            "context_char_budget": self.context_char_budget,
            "topic_char_budget": self.topic_char_budget,
            "compact_paper_items_per_topic": self.compact_paper_items,
            "compact_news_items_per_topic": self.compact_news_items,
            "topics": audit_topics,
            "failed_queries": failed_queries,
        }

        candidate_inventory = {
            "schema_version": CANDIDATE_INVENTORY_VERSION,
            "generated_at": generated_at,
            "context_run_id": context_run_id,
            "retrieval_id": retrieval_id or "default",
            "target_date": target_date,
            "information_cutoff_date": self._active_information_cutoff_date.strftime("%Y-%m-%d"),
            "query_audit_path": str(paths["query_audit"]),
            "hard_rejection_codes": [
                "wrong_region", "post_cutoff", "unsupported_fact", "duplicate", "unusable_content",
            ],
            "selection_policy": {
                "minimum_public_utility_score": 0.65,
                "minimum_contextual_public_utility_score": 0.60,
                "allow_pre_cutoff_historical_context": True,
                "review_soft_candidates_before_concluding_no_public_context": True,
                "maximum_targeted_supplemental_rounds": 2,
            },
            "candidates": candidate_inventory_records,
        }

        paths["paper_raw"].write_text(paper_raw, encoding="utf-8")
        paths["paper_candidates"].write_text(paper_candidates, encoding="utf-8")
        paths["news_raw"].write_text(news_raw, encoding="utf-8")
        paths["news_candidates"].write_text(news_candidates, encoding="utf-8")
        paths["context"].write_text(context_text, encoding="utf-8")
        paths["curated_context"].write_text(context_text, encoding="utf-8")
        paths["query_audit"].write_text(json.dumps(query_audit, ensure_ascii=False, indent=2), encoding="utf-8")
        paths["candidate_inventory"].write_text(json.dumps(candidate_inventory, ensure_ascii=False, indent=2), encoding="utf-8")
        self.latest_output_paths = {key: str(path) for key, path in paths.items()}
        merged_output_paths = self._refresh_merged_retrieval_artifacts(
            target_date,
            forecast_scope,
            context_run_id,
        )
        self.latest_output_paths.update({
            "merged_candidate_inventory": merged_output_paths["candidate_inventory"],
            "merged_query_audit": merged_output_paths["query_audit"],
        })
        self.latest_query_count = total_api_call_count
        self.latest_failed_queries = failed_queries
        print(f"Scientific evidence raw saved: {paths['paper_raw']}", flush=True)
        print(f"Scientific evidence candidates saved: {paths['paper_candidates']}", flush=True)
        print(f"News/event raw saved: {paths['news_raw']}", flush=True)
        print(f"News/event candidates saved: {paths['news_candidates']}", flush=True)
        print(f"Evidence context saved: {paths['context']}", flush=True)
        print(f"Curated evidence context saved: {paths['curated_context']}", flush=True)
        print(f"Query audit saved: {paths['query_audit']}", flush=True)
        print(f"Candidate inventory saved: {paths['candidate_inventory']}", flush=True)
        print(f"Merged candidate inventory saved: {merged_output_paths['candidate_inventory']}", flush=True)
        print(f"Merged query audit saved: {merged_output_paths['query_audit']}", flush=True)
        return context_text

    def retrieve(self, target_date: str, forecast_scope: Optional[dict] = None) -> str:
        date_obj = self.parse_date(target_date)
        topics, query_contract = self._ensure_initial_query_contract(
            self._paper_topics_for(date_obj, forecast_scope)
            + self._news_topics_for(date_obj, forecast_scope),
            date_obj,
            forecast_scope,
        )
        paper_topics = [topic for topic in topics if topic.endpoint != "news"]
        news_topics = [topic for topic in topics if topic.endpoint == "news"]
        return self._retrieve_topics_to_files(
            target_date=target_date,
            forecast_scope=forecast_scope,
            paper_topics=paper_topics,
            news_topics=news_topics,
            query_contract=query_contract,
        )

    def retrieve_with_query_plan(
        self,
        target_date: str,
        forecast_scope: Optional[dict] = None,
        query_plan: Optional[Any] = None,
        retrieval_id: Optional[str] = None,
        enforce_query_contract: bool = True,
        information_cutoff_date: Optional[str] = None,
    ) -> dict[str, Any]:
        date_obj = self.parse_date(target_date)
        effective_scope = dict(forecast_scope or {})
        if information_cutoff_date:
            self.parse_date(information_cutoff_date)
            effective_scope["information_cutoff_date"] = information_cutoff_date
        safe_retrieval_id = self._resolve_retrieval_id(retrieval_id)
        default_time_range = self._paper_time_range(date_obj)
        topics = self._topics_from_query_plan(
            query_plan,
            safe_retrieval_id,
            default_time_range,
            date_obj=date_obj,
            forecast_scope=effective_scope,
        )
        if query_plan is not None and self._query_plan_items(query_plan) and not topics:
            raise ValueError(
                f"query_plan contains items, but none match retrieval_id={safe_retrieval_id!r}. "
                "Use the plan retrieval_id or a recognized initial-batch alias."
            )
        query_contract = None
        if topics:
            if enforce_query_contract and self._is_initial_retrieval_id(safe_retrieval_id):
                topics, query_contract = self._ensure_initial_query_contract(
                    topics, date_obj, effective_scope
                )
            paper_topics = [topic for topic in topics if topic.endpoint != "news"]
            news_topics = [topic for topic in topics if topic.endpoint == "news"]
        else:
            default_topics, query_contract = self._ensure_initial_query_contract(
                self._paper_topics_for(date_obj, effective_scope)
                + self._news_topics_for(date_obj, effective_scope),
                date_obj,
                effective_scope,
            )
            paper_topics = [topic for topic in default_topics if topic.endpoint != "news"]
            news_topics = [topic for topic in default_topics if topic.endpoint == "news"]
        evidence_context = self._retrieve_topics_to_files(
            target_date=target_date,
            forecast_scope=effective_scope,
            paper_topics=paper_topics,
            news_topics=news_topics,
            retrieval_id=safe_retrieval_id,
            query_contract=query_contract,
        )
        return {
            "evidence_context": evidence_context,
            "output_paths": dict(self.latest_output_paths),
            "query_count": getattr(self, "latest_query_count", len(paper_topics) + len(news_topics)),
            "failed_queries": list(getattr(self, "latest_failed_queries", [])),
            "retrieval_id": safe_retrieval_id,
            "query_contract": query_contract,
        }


def retrieve_ocean_context(target_date: str, forecast_scope: Optional[dict] = None) -> str:
    """Public entrypoint used by Forecast Orchestrator and Scientific Reporter workflows."""
    return OceanContextRetriever().retrieve(target_date, forecast_scope=forecast_scope)


def retrieve_ocean_context_with_metadata(target_date: str, forecast_scope: Optional[dict] = None) -> dict[str, Any]:
    """Return evidence context text plus generated context file paths."""
    retriever = OceanContextRetriever()
    evidence_context = retriever.retrieve(target_date, forecast_scope=forecast_scope)
    return {
        "evidence_context": evidence_context,
        "output_paths": dict(retriever.latest_output_paths),
    }


def retrieve_ocean_context_with_query_plan(
    target_date: str,
    forecast_scope: Optional[dict] = None,
    query_plan: Optional[Any] = None,
    retrieval_id: Optional[str] = None,
    enforce_query_contract: bool = True,
    information_cutoff_date: Optional[str] = None,
) -> dict[str, Any]:
    """Return evidence context for a custom query plan and retrieval batch."""
    return OceanContextRetriever().retrieve_with_query_plan(
        target_date=target_date,
        forecast_scope=forecast_scope,
        query_plan=query_plan,
        retrieval_id=retrieval_id,
        enforce_query_contract=enforce_query_contract,
        information_cutoff_date=information_cutoff_date,
    )


def build_forecast_condition_query_plan(
    target_date: str,
    forecast_scope: Optional[dict],
    ocean_field_summary: Any,
    requested_variables: Optional[list] = None,
    retrieval_id: str = "forecast_conditions",
) -> dict[str, Any]:
    """Public helper for forecast-condition-aware OceanGraph query planning."""
    return OceanContextRetriever.build_forecast_condition_query_plan(
        target_date=target_date,
        forecast_scope=forecast_scope,
        ocean_field_summary=ocean_field_summary,
        requested_variables=requested_variables,
        retrieval_id=retrieval_id,
    )


def send_oceangraph_email_code(email: Optional[str] = None) -> dict[str, Any]:
    """Public helper for the OceanGraph email-code token flow."""
    return OceanGraphClient(email=email).send_email_code()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--send-code":
        result = send_oceangraph_email_code(sys.argv[2])
        print(result.get("message") or "OceanGraph verification code requested.")
        raise SystemExit(0)
    if len(sys.argv) != 2:
        print("Ocean Knowledge Retriever is designed for skill orchestration. Import retrieve_ocean_context() in your workflow.")
        raise SystemExit(1)
    print(retrieve_ocean_context(sys.argv[1]))
