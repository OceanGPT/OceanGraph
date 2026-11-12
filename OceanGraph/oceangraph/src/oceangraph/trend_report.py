from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from .retrieval import stable_document_id
from .workspace import WorkspaceStore, stable_evidence_id


TREND_SCHEMA_VERSION = "1.0"
TREND_SKILL_ID = "ocean-trend-report"
TREND_LAYERS_FILE = "trend-layers.json"
PHASE_MAP_FILE = "phase-map.json"
ANALYSIS_REF_FILE = "analysis-ref.json"
TREND_REPORT_FILE = "report-ocean-trend.md"
TREND_REPORT_FILES = (
    TREND_LAYERS_FILE,
    PHASE_MAP_FILE,
    ANALYSIS_REF_FILE,
    TREND_REPORT_FILE,
)

_ANALYSIS_REQUIRED = {
    "schema_version", "analysis_id", "status", "variable", "unit",
    "time_window", "spatial_scope", "method", "sample", "result",
    "dataset_ids", "observation_ids", "code_reference",
    "environment_reference", "provenance",
}
_METHOD_MARKERS = {
    "remote_sensing": ("remote sensing", "satellite", "遥感", "卫星"),
    "field_survey": ("field survey", "field surveys", "in situ", "transect", "现场调查"),
    "time_series": ("time series", "long-term", "long term", "monitoring", "时间序列", "长期监测"),
    "modeling": ("modeling", "modelling", "simulation", "projection", "模型", "模拟"),
    "experiment": ("experiment", "laboratory", "mesocosm", "实验", "实验室"),
    "imaging": ("drone", "imagery", "photogrammetry", "orthomosaic", "无人机", "影像"),
    "omics": ("genomic", "transcriptomic", "metagenomic", "eDNA", "environmental dna", "基因组"),
}


class TrendReportError(ValueError):
    pass


def build_trend_report(
    workspace_store: WorkspaceStore,
    workspace_id: str,
    *,
    branch_id: Optional[str] = None,
    analysis_artifact: Optional[Path] = None,
) -> Dict[str, Any]:
    """Build the deterministic, three-layer trend report from a Workspace."""
    root = workspace_store.workspace_dir(workspace_id)
    existing = [name for name in TREND_REPORT_FILES if (root / name).exists()]
    if existing:
        raise TrendReportError(
            "Refusing to overwrite existing ocean-trend-report artifacts: "
            + ", ".join(existing)
        )
    package = assemble_trend_report(
        workspace_store,
        workspace_id,
        branch_id=branch_id,
        analysis_artifact=analysis_artifact,
    )
    report = render_trend_report(package)
    validate_trend_report_package(package, report=report)

    temporary = root / f".og205-{uuid4().hex}.tmp"
    temporary.mkdir(parents=False, exist_ok=False)
    try:
        _write_json(temporary / TREND_LAYERS_FILE, package["trend_layers"])
        _write_json(temporary / PHASE_MAP_FILE, package["phase_map"])
        _write_json(temporary / ANALYSIS_REF_FILE, package["analysis_ref"])
        (temporary / TREND_REPORT_FILE).write_text(report, encoding="utf-8")
        for name in TREND_REPORT_FILES:
            (temporary / name).replace(root / name)
    finally:
        if temporary.exists():
            for child in temporary.iterdir():
                child.unlink()
            temporary.rmdir()

    workspace_store.register_artifacts(
        workspace_id,
        {
            "trend_layers": TREND_LAYERS_FILE,
            "trend_phase_map": PHASE_MAP_FILE,
            "trend_analysis_ref": ANALYSIS_REF_FILE,
            "ocean_trend_report": TREND_REPORT_FILE,
        },
    )
    layers = package["trend_layers"]
    workspace_store.append_event(
        workspace_id,
        "ocean_trend_report_built",
        {
            "branch_id": layers["branch_id"],
            "status": layers["status"],
            "files": list(TREND_REPORT_FILES),
            "source_requests": 0,
            "client_model_calls": 0,
        },
    )
    return package


def assemble_trend_report(
    workspace_store: WorkspaceStore,
    workspace_id: str,
    *,
    branch_id: Optional[str] = None,
    analysis_artifact: Optional[Path] = None,
) -> Dict[str, Any]:
    workspace = workspace_store.load(workspace_id)
    selected_branch = branch_id or str(workspace["current_branch_id"])
    if selected_branch not in workspace["branches"]:
        raise TrendReportError(f"Workspace branch not found: {selected_branch}")
    root = workspace_store.workspace_dir(workspace_id)
    plan = _read_json(root / "research-plan.json", "research plan")
    coverage = _read_json(root / "coverage.json", "coverage")
    for label, value in (("Research plan", plan), ("Coverage", coverage)):
        if value.get("workspace_id") != workspace_id:
            raise TrendReportError(f"{label} belongs to a different Workspace.")
        if value.get("branch_id") != selected_branch:
            raise TrendReportError(f"{label} belongs to a different branch.")

    lineage = _branch_lineage(workspace, selected_branch)
    ledger = workspace_store.read_evidence_ledger(workspace_id)
    rejected = {key for key, value in ledger["items"].items() if value.get("state") == "rejected"}
    pinned = {key for key, value in ledger["items"].items() if value.get("state") == "pinned"}
    records, failures, rejected_count = _collect_records(
        lineage, rejected, workspace_id=workspace_id
    )
    records["news_wiki"] = _deduplicate_news_records(records["news_wiki"])
    documents = _build_documents(records["paper_wiki"], pinned)
    news = _build_news(records["news_wiki"], pinned)
    phase_map = _build_phase_map(
        workspace_id, selected_branch, documents, rejected_count
    )
    analysis_ref, observation = _build_analysis_ref(analysis_artifact)

    research_assessed = bool(phase_map["phases"])
    recent_assessed = bool(news)
    observation_assessed = observation["status"] == "assessed"
    if research_assessed and recent_assessed and observation_assessed and not failures:
        status = "success"
    elif not research_assessed and not recent_assessed and not observation_assessed and not failures:
        status = "insufficient_evidence"
    else:
        status = "partial_completion"

    event_groups: Dict[str, List[str]] = defaultdict(list)
    for item in news:
        if item["event_id"]:
            event_groups[item["event_id"]].append(item["news_id"])
    recent = {
        "status": "assessed" if recent_assessed else "not_assessed",
        "basis": "Deduplicated normalized news records from the selected Workspace branch lineage.",
        "counts": {
            "records": len(news),
            "occurrences": sum(len(item["occurrences"]) for item in news),
            "event_groups": len(event_groups),
        },
        "records": news,
        "event_groups": [
            {"event_id": key, "news_ids": sorted(value, key=_id_key), "report_count": len(value)}
            for key, value in sorted(event_groups.items())
        ],
        "supported_interpretation": "Which recent public or event signals were retrieved and how their dates were reported.",
        "prohibited_interpretations": [
            "Event frequency or intensity from retrieved report counts.",
            "A long-term ecological trend from news publication time.",
        ],
    }
    research = {
        "status": "assessed" if research_assessed else "not_assessed",
        "basis": "Deduplicated papers grouped only by explicit publication year.",
        "counts": {
            "documents": len(documents),
            "known_publication_year_documents": sum(item["publication_year"] is not None for item in documents),
            "unknown_publication_year_documents": sum(item["publication_year"] is None for item in documents),
            "phases": len(phase_map["phases"]),
        },
        "phase_ids": [phase["phase_id"] for phase in phase_map["phases"]],
        "supported_interpretation": "How topics and methods are distributed across publication years in this retrieved set.",
        "prohibited_interpretations": [
            "Field-wide publication growth from retrieved document counts.",
            "A physical or ecological variable trend from literature volume.",
        ],
    }
    gaps = []
    if not research_assessed:
        gaps.append("No deduplicated paper with a known publication year is available.")
    if not recent_assessed:
        gaps.append("No deduplicated news record is available.")
    if not observation_assessed:
        gaps.append("No valid successful observation analysis is available; the physical trend is not assessed.")
    gaps.extend(f"Source failure: {value}" for value in failures)
    layers = {
        "schema_version": TREND_SCHEMA_VERSION,
        "skill_id": TREND_SKILL_ID,
        "status": status,
        "workspace_id": workspace_id,
        "branch_id": selected_branch,
        "question": str(workspace.get("goal") or ""),
        "scope": plan.get("scope") if isinstance(plan.get("scope"), Mapping) else {},
        "research_evolution": research,
        "recent_public_signals": recent,
        "observation_trend": observation,
        "gaps": gaps,
        "source_failures": failures,
        "open_questions": _open_questions(root),
        "artifact_refs": {
            "phase_map": PHASE_MAP_FILE,
            "analysis_ref": ANALYSIS_REF_FILE,
            "report": TREND_REPORT_FILE,
        },
        "generation": {"source_requests": 0, "network_requests": 0, "client_model_calls": 0},
    }
    package = {"trend_layers": layers, "phase_map": phase_map, "analysis_ref": analysis_ref}
    validate_trend_report_package(package)
    return package


def _collect_records(
    lineage: Sequence[Mapping[str, Any]], rejected: set[str], *, workspace_id: str
) -> Tuple[Dict[str, Dict[str, Dict[str, Any]]], List[str], int]:
    records: Dict[str, Dict[str, Dict[str, Any]]] = {"paper_wiki": {}, "news_wiki": {}}
    failures: List[str] = []
    rejected_count = 0
    for run in lineage:
        run_id = str(run.get("run_id") or "")
        run_dir = Path(str(run.get("run_dir") or ""))
        metadata = _read_json(run_dir / "metadata.json", f"metadata for {run_id}")
        evidence = _read_json(run_dir / "evidence.json", f"evidence for {run_id}")
        if metadata.get("workspace_id") != workspace_id:
            raise TrendReportError(f"Run metadata ownership mismatch: {run_id}")
        status = str(metadata.get("status") or run.get("status") or "unknown")
        if status not in {"success", "partial_success", "completed"}:
            failures.append(f"{run_id}: {status}")
        for source, error in _mapping(metadata.get("errors_by_source")).items():
            if error:
                failures.append(f"{run_id}/{source}: {error}")
        for item in evidence.get("items", []):
            if not isinstance(item, Mapping):
                continue
            source = str(item.get("source") or "")
            if source not in records:
                continue
            evidence_id = stable_evidence_id(item)
            if evidence_id in rejected:
                rejected_count += 1
                continue
            key = stable_document_id(item) if source == "paper_wiki" else _news_key(item)
            record = records[source].setdefault(key, {"key": key, "items": [], "occurrences": []})
            record["items"].append(dict(item))
            occurrence = {
                "run_id": run_id,
                "action_id": run.get("action_id") or metadata.get("action_id"),
                "rank": item.get("rank"),
                "evidence_id": evidence_id,
            }
            if occurrence not in record["occurrences"]:
                record["occurrences"].append(occurrence)
    return records, _deduplicate(failures), rejected_count


def _build_documents(
    records: Mapping[str, Mapping[str, Any]], pinned: set[str]
) -> List[Dict[str, Any]]:
    result = []
    for record in sorted(records.values(), key=lambda value: str(value["key"])):
        items = sorted(record["items"], key=lambda item: (-_score(item), str(item.get("title") or "")))
        representative = items[0]
        paper = _mapping(representative.get("paper"))
        publication = _mapping(paper.get("publication"))
        years = [_integer(_mapping(_mapping(item.get("paper")).get("publication")).get("year")) for item in items]
        years = [value for value in years if value is not None]
        periods = []
        for item in items:
            period = _mapping(_mapping(item.get("paper")).get("study_period"))
            start, end = _integer(period.get("start_year")), _integer(period.get("end_year"))
            if start is not None or end is not None:
                value = {"start_year": start, "end_year": end, "provenance": _plain(period.get("provenance"))}
                if value not in periods:
                    periods.append(value)
        keywords = _deduplicate(
            keyword for item in items for keyword in (item.get("keywords") or [])
        )
        bounded_text = " ".join(
            [_plain(representative.get("title")), *[_plain(item.get("summary")) for item in items], *keywords]
        ).casefold()
        section_ids = sorted({stable_evidence_id(item) for item in items})
        result.append({
            "document_id": str(record["key"]),
            "title": _plain(representative.get("title")),
            "url": _canonical_url(_plain(representative.get("url"))),
            "paper_id": _plain(paper.get("paper_id")),
            "publication_year": min(years) if years else _integer(publication.get("year")),
            "study_periods": periods,
            "keywords": sorted(keywords, key=str.casefold),
            "method_signals": sorted(
                label for label, markers in _METHOD_MARKERS.items() if any(marker.casefold() in bounded_text for marker in markers)
            ),
            "section_evidence_ids": section_ids,
            "section_count": len(section_ids),
            "occurrences": sorted(record["occurrences"], key=_occurrence_key),
            "retrieval_score": max((_score(item) for item in items), default=0.0),
            "pinned": any(value in pinned for value in section_ids),
        })
    return result


def _build_phase_map(
    workspace_id: str,
    branch_id: str,
    documents: Sequence[Mapping[str, Any]],
    rejected_count: int,
) -> Dict[str, Any]:
    known = sorted(
        (dict(item) for item in documents if item.get("publication_year") is not None),
        key=lambda item: (int(item["publication_year"]), str(item["document_id"])),
    )
    groups: List[List[Dict[str, Any]]] = []
    previous_year: Optional[int] = None
    for item in known:
        year = int(item["publication_year"])
        if not groups or (previous_year is not None and year - previous_year >= 5):
            groups.append([])
        groups[-1].append(item)
        previous_year = year
    phases = []
    prior_terms: set[str] = set()
    latest_candidates: List[Dict[str, Any]] = []
    latest_weak: List[Dict[str, Any]] = []
    for index, group in enumerate(groups, start=1):
        term_docs: Dict[str, set[str]] = defaultdict(set)
        methods = Counter()
        for item in group:
            for keyword in item["keywords"]:
                term_docs[keyword.casefold()].add(str(item["document_id"]))
            methods.update(item["method_signals"])
        representatives = sorted(
            group,
            key=lambda item: (
                0 if item["pinned"] else 1,
                -int(item["section_count"]),
                -float(item["retrieval_score"]),
                str(item["document_id"]),
            ),
        )[:2]
        start, end = int(group[0]["publication_year"]), int(group[-1]["publication_year"])
        boundary = "first_known_publication_year" if index == 1 else f"publication_year_gap={start - int(groups[index - 2][-1]['publication_year'])}"
        phase = {
            "phase_id": f"PHASE-{index:02d}",
            "name": f"retrieved_publication_phase_{index}",
            "start_publication_year": start,
            "end_publication_year": end,
            "boundary_basis": boundary,
            "document_ids": [str(item["document_id"]) for item in group],
            "document_count": len(group),
            "section_count": sum(int(item["section_count"]) for item in group),
            "term_profile": [
                {"term": term, "document_support": len(ids), "document_ids": sorted(ids)}
                for term, ids in sorted(term_docs.items(), key=lambda pair: (-len(pair[1]), pair[0]))
            ],
            "method_profile": [
                {"method": method, "document_support": count}
                for method, count in sorted(methods.items(), key=lambda pair: (-pair[1], pair[0]))
            ],
            "representative_documents": [
                {
                    "document_id": str(item["document_id"]),
                    "selection_basis": {
                        "pinned": bool(item["pinned"]),
                        "section_count": int(item["section_count"]),
                        "retrieval_score_navigation_only": float(item["retrieval_score"]),
                    },
                }
                for item in representatives
            ],
        }
        phases.append(phase)
        if index == len(groups):
            for term, ids in sorted(term_docs.items()):
                if term not in prior_terms:
                    target = latest_candidates if len(ids) >= 2 else latest_weak
                    target.append({"term": term, "document_support": len(ids), "document_ids": sorted(ids)})
        prior_terms.update(term_docs)
    unknown = sorted(
        [str(item["document_id"]) for item in documents if item.get("publication_year") is None]
    )
    return {
        "schema_version": TREND_SCHEMA_VERSION,
        "skill_id": TREND_SKILL_ID,
        "workspace_id": workspace_id,
        "branch_id": branch_id,
        "counts": {
            "documents": len(documents),
            "known_publication_year_documents": len(known),
            "unknown_publication_year_documents": len(unknown),
            "sections": sum(int(item["section_count"]) for item in documents),
            "phases": len(phases),
            "rejected_records_excluded": rejected_count,
        },
        "documents": list(documents),
        "phases": phases,
        "retrieved_emerging_term_candidates": latest_candidates,
        "weak_single_document_signals": latest_weak,
        "unknown_publication_year_documents": unknown,
        "boundaries": [
            "Phases describe this retrieved literature set and are not a field-wide history.",
            "Publication year alone determines phase assignment; study periods are retained separately.",
            "Retrieval score is used only for navigation among representatives and is not a quality measure.",
            "Counts do not establish publication growth or a physical ocean trend.",
        ],
    }


def _build_news(
    records: Mapping[str, Mapping[str, Any]], pinned: set[str]
) -> List[Dict[str, Any]]:
    result = []
    for index, record in enumerate(sorted(records.values(), key=lambda value: str(value["key"])), start=1):
        items = sorted(record["items"], key=lambda item: (-_score(item), str(item.get("title") or "")))
        representative = items[0]
        news = _mapping(representative.get("news"))
        evidence_ids = sorted({stable_evidence_id(item) for item in items})
        event_date = _time_value(news.get("event_date"))
        published_at = _time_value(news.get("published_at"))
        result.append({
            "news_id": f"TN{index}",
            "stable_record_id": str(record["key"]),
            "title": _plain(representative.get("title")),
            "summary": _plain(representative.get("summary")),
            "url": _canonical_url(_plain(representative.get("url"))),
            "publisher": _plain(news.get("publisher")),
            "article_id": _plain(news.get("article_id")),
            "event_id": _plain(news.get("event_id")),
            "event_date": event_date,
            "published_at": published_at,
            "time_status": "event_dated" if event_date else ("publication_only" if published_at else "unknown"),
            "evidence_ids": evidence_ids,
            "occurrences": sorted(record["occurrences"], key=_occurrence_key),
            "pinned": any(value in pinned for value in evidence_ids),
        })
    return result


def _deduplicate_news_records(
    records: Mapping[str, Mapping[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Merge article records sharing an explicit article ID or canonical URL."""
    groups: List[Dict[str, Any]] = []
    for record in sorted(records.values(), key=lambda value: str(value["key"])):
        article_ids = {
            _plain(_mapping(item.get("news")).get("article_id")).casefold()
            for item in record["items"]
            if _plain(_mapping(item.get("news")).get("article_id"))
        }
        urls = {
            _canonical_url(_plain(item.get("url")))
            for item in record["items"]
            if _canonical_url(_plain(item.get("url")))
        }
        matches = [
            group for group in groups
            if (article_ids & group["article_ids"]) or (urls & group["urls"])
        ]
        if matches:
            target = matches[0]
            for duplicate in matches[1:]:
                target["items"].extend(duplicate["items"])
                target["occurrences"].extend(duplicate["occurrences"])
                target["article_ids"].update(duplicate["article_ids"])
                target["urls"].update(duplicate["urls"])
                groups.remove(duplicate)
            target["items"].extend(record["items"])
            target["occurrences"].extend(record["occurrences"])
            target["article_ids"].update(article_ids)
            target["urls"].update(urls)
            target["keys"].add(str(record["key"]))
        else:
            groups.append({
                "keys": {str(record["key"])},
                "items": list(record["items"]),
                "occurrences": list(record["occurrences"]),
                "article_ids": set(article_ids),
                "urls": set(urls),
            })
    result: Dict[str, Dict[str, Any]] = {}
    for group in groups:
        key = sorted(group["keys"])[0]
        occurrences = []
        for item in sorted(group["occurrences"], key=_occurrence_key):
            if item not in occurrences:
                occurrences.append(item)
        result[key] = {"key": key, "items": group["items"], "occurrences": occurrences}
    return result


def validate_trend_analysis(value: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TrendReportError("Trend analysis must be a JSON object.")
    keys = set(value)
    if keys - (_ANALYSIS_REQUIRED | {"reason"}):
        raise TrendReportError("Trend analysis contains unsupported fields: " + ", ".join(sorted(keys - (_ANALYSIS_REQUIRED | {"reason"}))))
    missing = _ANALYSIS_REQUIRED - keys
    if missing:
        raise TrendReportError("Trend analysis is missing required fields: " + ", ".join(sorted(missing)))
    if value.get("schema_version") != TREND_SCHEMA_VERSION:
        raise TrendReportError("Trend analysis schema_version must be 1.0.")
    if not re.fullmatch(r"A-[A-Za-z0-9._-]+", _plain(value.get("analysis_id"))):
        raise TrendReportError("Trend analysis analysis_id must start with A-.")
    status = value.get("status")
    if status not in {"success", "insufficient_data", "failed"}:
        raise TrendReportError("Trend analysis status is invalid.")
    for name in ("time_window", "spatial_scope", "method", "sample", "result", "provenance"):
        if not isinstance(value.get(name), Mapping):
            raise TrendReportError(f"Trend analysis {name} must be an object.")
    for name in ("dataset_ids", "observation_ids"):
        if not isinstance(value.get(name), list) or any(not isinstance(item, str) or not item.strip() for item in value[name]):
            raise TrendReportError(f"Trend analysis {name} must be an array of non-empty strings.")
    window, sample, result, method = value["time_window"], value["sample"], value["result"], value["method"]
    if set(window) != {"start", "end"}:
        raise TrendReportError("Trend analysis time_window must contain only start and end.")
    try:
        start, end = date.fromisoformat(str(window["start"])), date.fromisoformat(str(window["end"]))
    except (TypeError, ValueError) as exc:
        raise TrendReportError("Trend analysis time_window must contain ISO dates.") from exc
    if start > end:
        raise TrendReportError("Trend analysis time_window start must not follow end.")
    if set(method) != {"name", "parameters"} or not isinstance(method.get("parameters"), Mapping):
        raise TrendReportError("Trend analysis method must contain name and parameters only.")
    if set(sample) != {"total", "valid", "excluded", "quality_control"} or not isinstance(sample.get("quality_control"), Mapping):
        raise TrendReportError("Trend analysis sample structure is invalid.")
    for name in ("total", "valid", "excluded"):
        if isinstance(sample.get(name), bool) or not isinstance(sample.get(name), int) or sample[name] < 0:
            raise TrendReportError(f"Trend analysis sample.{name} must be a non-negative integer.")
    if sample["valid"] + sample["excluded"] > sample["total"]:
        raise TrendReportError("Trend analysis valid + excluded must not exceed total.")
    required_result = {"direction", "slope", "slope_unit", "confidence_interval", "p_value"}
    if set(result) != required_result:
        raise TrendReportError("Trend analysis result structure is invalid.")
    if result["direction"] not in {"increasing", "decreasing", "stable", "undetermined"}:
        raise TrendReportError("Trend analysis result.direction is invalid.")
    for name in ("slope", "p_value"):
        if result[name] is not None and (isinstance(result[name], bool) or not isinstance(result[name], (int, float))):
            raise TrendReportError(f"Trend analysis result.{name} must be numeric or null.")
    interval = result["confidence_interval"]
    if interval is not None and (
        not isinstance(interval, list) or len(interval) != 2 or
        any(isinstance(item, bool) or not isinstance(item, (int, float)) for item in interval)
    ):
        raise TrendReportError("Trend analysis confidence_interval must be null or two numbers.")
    if status == "success":
        if not _plain(value.get("variable")) or not _plain(value.get("unit")) or not _plain(method.get("name")):
            raise TrendReportError("Successful trend analysis requires variable, unit, and method.name.")
        if sample["valid"] <= 1 or result["slope"] is None or not _plain(result.get("slope_unit")):
            raise TrendReportError("Successful trend analysis requires valid > 1, numeric slope, and slope_unit.")
    elif not _plain(value.get("reason")):
        raise TrendReportError("Non-success trend analysis requires a reason.")
    return dict(value)


def _build_analysis_ref(path: Optional[Path]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    if path is None:
        ref = {
            "schema_version": TREND_SCHEMA_VERSION, "skill_id": TREND_SKILL_ID,
            "status": "not_provided", "input_path": None, "input_sha256": None,
            "analysis_id": None, "analysis_status": None, "summary": None,
            "reason": "No trend analysis artifact was provided.", "provenance": None,
        }
        return ref, _not_assessed_observation(ref["reason"])
    analysis_path = Path(path)
    raw = analysis_path.read_bytes()
    try:
        value = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TrendReportError(f"Invalid trend analysis JSON: {analysis_path}") from exc
    analysis = validate_trend_analysis(value)
    success = analysis["status"] == "success"
    summary = {
        "variable": analysis["variable"], "unit": analysis["unit"],
        "time_window": analysis["time_window"], "spatial_scope": analysis["spatial_scope"],
        "method": analysis["method"], "sample": analysis["sample"],
        "result": analysis["result"] if success else None,
        "dataset_ids": analysis["dataset_ids"], "observation_ids": analysis["observation_ids"],
        "code_reference": analysis["code_reference"], "environment_reference": analysis["environment_reference"],
    }
    reason = None if success else _plain(analysis.get("reason"))
    ref = {
        "schema_version": TREND_SCHEMA_VERSION, "skill_id": TREND_SKILL_ID,
        "status": "validated" if success else "not_assessed",
        "input_path": str(analysis_path), "input_sha256": hashlib.sha256(raw).hexdigest(),
        "analysis_id": analysis["analysis_id"], "analysis_status": analysis["status"],
        "summary": summary, "reason": reason, "provenance": analysis["provenance"],
    }
    if not success:
        return ref, _not_assessed_observation(reason or "Analysis did not complete successfully.", analysis["analysis_id"])
    result = analysis["result"]
    observation = {
        "status": "assessed",
        "basis": "A validated successful trend-analysis artifact.",
        "analysis_id": analysis["analysis_id"],
        "variable": analysis["variable"], "unit": analysis["unit"],
        "time_window": analysis["time_window"], "spatial_scope": analysis["spatial_scope"],
        "method": analysis["method"], "sample": analysis["sample"],
        "direction": result["direction"], "slope": result["slope"],
        "slope_unit": result["slope_unit"], "confidence_interval": result["confidence_interval"],
        "p_value": result["p_value"], "reason": None,
        "artifact_ref": ANALYSIS_REF_FILE,
        "interpretation_boundary": "The reported direction is copied from the validated analysis; OG-205 does not reclassify it from slope or p-value.",
    }
    return ref, observation


def _not_assessed_observation(reason: str, analysis_id: Optional[str] = None) -> Dict[str, Any]:
    return {
        "status": "not_assessed", "basis": "No validated successful trend analysis is available.",
        "analysis_id": analysis_id, "variable": None, "unit": None,
        "time_window": None, "spatial_scope": None, "method": None, "sample": None,
        "direction": None, "slope": None, "slope_unit": None,
        "confidence_interval": None, "p_value": None, "reason": reason,
        "artifact_ref": ANALYSIS_REF_FILE,
        "interpretation_boundary": "Paper and news evidence cannot substitute for an observation analysis.",
    }


def render_trend_report(package: Mapping[str, Any]) -> str:
    validate_trend_report_package(package)
    layers, phase_map, analysis_ref = package["trend_layers"], package["phase_map"], package["analysis_ref"]
    lines = [
        "# Ocean trend report", "", "## Scope and status", "",
        f"- Question: {layers['question']}", f"- Workspace: `{layers['workspace_id']}` / `{layers['branch_id']}`",
        f"- Overall status: `{layers['status']}`", "",
        "## Research evolution", "",
        f"Status: `{layers['research_evolution']['status']}`. This layer maps retrieved publications; it does not establish a physical ocean trend.", "",
    ]
    for phase in phase_map["phases"]:
        reps = ", ".join(f"[{item['document_id']}]" for item in phase["representative_documents"]) or "none"
        terms = ", ".join(item["term"] for item in phase["term_profile"][:8]) or "none"
        lines.extend([
            f"### {phase['name']} ({phase['start_publication_year']}–{phase['end_publication_year']})", "",
            f"Boundary: `{phase['boundary_basis']}`. Documents: {phase['document_count']}; sections: {phase['section_count']}. Representatives: {reps}.", "",
            f"Retrieved terms: {terms}.", "",
        ])
    candidates = phase_map["retrieved_emerging_term_candidates"]
    weak = phase_map["weak_single_document_signals"]
    lines.extend([
        "Latest-phase candidates: " + (", ".join(f"{item['term']} ({item['document_support']} documents)" for item in candidates) or "none") + ".",
        "", "Single-document latest-phase signals: " + (", ".join(item["term"] for item in weak) or "none") + ".", "",
        "## Recent public/event signals", "",
        f"Status: `{layers['recent_public_signals']['status']}`. Report counts describe only the retrieved set.", "",
    ])
    for item in layers["recent_public_signals"]["records"]:
        event_date = _mapping(item.get("event_date")).get("normalized_date") or "unknown"
        published = _mapping(item.get("published_at")).get("normalized_date") or "unknown"
        lines.append(f"- [{item['news_id']}] {item['title']} — event date: {event_date}; publication: {published}; time status: `{item['time_status']}`.")
    lines.extend(["", "## Observation trend", ""])
    observation = layers["observation_trend"]
    if observation["status"] == "assessed":
        lines.extend([
            f"[{observation['analysis_id']}] reports `{observation['direction']}` for `{observation['variable']}` over {observation['time_window']['start']} to {observation['time_window']['end']}.", "",
            f"Slope: {observation['slope']} {observation['slope_unit']}; method: {observation['method']['name']}. The direction is copied from the validated analysis and is not reclassified here.", "",
        ])
    else:
        lines.extend([f"Status: `not_assessed`. {observation['reason']}", "", "Direction, slope, interval, and p-value remain null.", ""])
    lines.extend([
        "## Cross-layer interpretation limits", "",
        "Publication phases, recent reports, and observation trends answer different questions. Retrieved document or article counts cannot be used as a proxy for event frequency, ecological intensity, or a physical variable trend.", "",
        "## Evidence gaps", "",
    ])
    lines.extend([f"- {gap}" for gap in layers["gaps"]] or ["- No additional gap recorded."])
    lines.extend(["", "## Evidence index", ""])
    for item in phase_map["documents"]:
        lines.append(f"- [{item['document_id']}] {item['title']} (publication year: {item['publication_year'] if item['publication_year'] is not None else 'unknown'}).")
    for item in layers["recent_public_signals"]["records"]:
        lines.append(f"- [{item['news_id']}] {item['title']}.")
    if analysis_ref["analysis_id"]:
        lines.append(f"- [{analysis_ref['analysis_id']}] Analysis input SHA-256: `{analysis_ref['input_sha256']}`.")
    lines.extend([
        "", "## Provenance", "",
        f"Artifacts: `{PHASE_MAP_FILE}`, `{ANALYSIS_REF_FILE}`, `{TREND_LAYERS_FILE}`.", "",
        "Generation used 0 source requests, 0 network requests, and 0 client-side model calls.", "",
    ])
    return "\n".join(lines)


def validate_trend_report_package(package: Mapping[str, Any], *, report: Optional[str] = None) -> None:
    if set(package) != {"trend_layers", "phase_map", "analysis_ref"}:
        raise TrendReportError("Trend report package must contain exactly three JSON artifacts.")
    layers, phase_map, analysis_ref = package["trend_layers"], package["phase_map"], package["analysis_ref"]
    for name, value in package.items():
        if not isinstance(value, Mapping) or value.get("schema_version") != TREND_SCHEMA_VERSION or value.get("skill_id") != TREND_SKILL_ID:
            raise TrendReportError(f"Invalid {name} artifact identity.")
    identity = (layers.get("workspace_id"), layers.get("branch_id"))
    if (phase_map.get("workspace_id"), phase_map.get("branch_id")) != identity:
        raise TrendReportError("Cross-artifact Workspace or branch reference mismatch.")
    document_ids = {item["document_id"] for item in phase_map.get("documents", [])}
    for phase in phase_map.get("phases", []):
        for document_id in phase.get("document_ids", []):
            if document_id not in document_ids:
                raise TrendReportError(f"Phase references missing document: {document_id}")
    observation = layers.get("observation_trend", {})
    if observation.get("status") == "assessed":
        if analysis_ref.get("status") != "validated" or observation.get("analysis_id") != analysis_ref.get("analysis_id"):
            raise TrendReportError("Observation layer does not reference a validated analysis.")
    else:
        for name in ("direction", "slope", "slope_unit", "confidence_interval", "p_value"):
            if observation.get(name) is not None:
                raise TrendReportError(f"Unassessed observation field must be null: {name}")
    if report is not None:
        for item in phase_map.get("documents", []):
            if f"[{item['document_id']}]" not in report:
                raise TrendReportError(f"Report omits document reference: {item['document_id']}")
        for item in layers.get("recent_public_signals", {}).get("records", []):
            if f"[{item['news_id']}]" not in report:
                raise TrendReportError(f"Report omits news reference: {item['news_id']}")
        if analysis_ref.get("analysis_id") and f"[{analysis_ref['analysis_id']}]" not in report:
            raise TrendReportError("Report omits analysis reference.")


def _branch_lineage(workspace: Mapping[str, Any], branch_id: str) -> List[Mapping[str, Any]]:
    runs = {str(run["run_id"]): run for run in workspace.get("runs", []) if isinstance(run, Mapping) and run.get("run_id")}
    current = str(workspace["branches"][branch_id].get("head_run_id") or "")
    lineage, seen = [], set()
    while current:
        if current in seen:
            raise TrendReportError(f"Run lineage contains a cycle at: {current}")
        if current not in runs:
            raise TrendReportError(f"Run lineage references a missing run: {current}")
        seen.add(current)
        lineage.append(runs[current])
        current = str(runs[current].get("parent_run_id") or "")
    lineage.reverse()
    return lineage


def _news_key(item: Mapping[str, Any]) -> str:
    news = _mapping(item.get("news"))
    article_id = _plain(news.get("article_id"))
    url = _canonical_url(_plain(item.get("url")))
    event_id = _plain(news.get("event_id"))
    if article_id:
        return "ARTICLE:" + article_id.casefold()
    if url:
        return "URL:" + url
    if event_id:
        return "EVENT:" + event_id.casefold()
    return stable_evidence_id(item)


def _canonical_url(value: str) -> str:
    if not value:
        return ""
    parts = urlsplit(value)
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit((parts.scheme.casefold(), parts.netloc.casefold(), path, "", ""))


def _time_value(value: Any) -> Optional[Dict[str, Any]]:
    if isinstance(value, Mapping):
        raw, provenance = _plain(value.get("value")), _plain(value.get("provenance"))
    else:
        raw, provenance = _plain(value), ""
    if not raw:
        return None
    normalized = None
    try:
        normalized = date.fromisoformat(raw[:10]).isoformat()
    except ValueError:
        pass
    return {"raw_value": raw, "normalized_date": normalized, "provenance": provenance}


def _open_questions(root: Path) -> List[str]:
    path = root / "open-questions.json"
    if not path.exists():
        return []
    value = _read_json(path, "open questions")
    return [str(item.get("text")) for item in value.get("items", []) if isinstance(item, Mapping) and item.get("status") == "open" and item.get("text")]


def _read_json(path: Path, label: str) -> Dict[str, Any]:
    if not path.exists():
        raise TrendReportError(f"Required {label} artifact not found: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise TrendReportError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise TrendReportError(f"Expected JSON object in {path}.")
    return value


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _plain(value: Any) -> str:
    return " ".join(str(value or "").split())


def _score(value: Mapping[str, Any]) -> float:
    try:
        return float(value.get("score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _integer(value: Any) -> Optional[int]:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _deduplicate(values: Iterable[Any]) -> List[str]:
    result, seen = [], set()
    for value in values:
        text = _plain(value)
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            result.append(text)
    return result


def _occurrence_key(value: Mapping[str, Any]) -> Tuple[str, str, int, str]:
    return (
        str(value.get("run_id") or ""), str(value.get("action_id") or ""),
        _integer(value.get("rank")) or 0, str(value.get("evidence_id") or ""),
    )


def _id_key(value: str) -> Tuple[str, int]:
    match = re.match(r"([A-Z]+)(\d+)$", value)
    return (match.group(1), int(match.group(2))) if match else (value, 0)
