from __future__ import annotations

from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from .evidence_signals import (
    SIGNAL_REGISTRY_VERSION,
    join_normalized_evidence_text,
    match_role_signals,
)
from .retrieval import stable_document_id
from .workspace import WorkspaceStore, stable_evidence_id


EVENT_INVESTIGATION_SCHEMA_VERSION = "1.0"
EVENT_INVESTIGATION_SKILL_ID = "ocean-event-investigator"
EVENT_FILE = "event.json"
EVENT_TIMELINE_FILE = "event-timeline.json"
SOURCE_TABLE_FILE = "source-table.json"
MECHANISM_EVIDENCE_FILE = "mechanism-evidence.json"
EVENT_INVESTIGATION_REPORT_FILE = "report-event-investigation.md"
EVENT_INVESTIGATION_FILES = (
    EVENT_FILE,
    EVENT_TIMELINE_FILE,
    SOURCE_TABLE_FILE,
    MECHANISM_EVIDENCE_FILE,
    EVENT_INVESTIGATION_REPORT_FILE,
)

_WORD_RE = re.compile(r"[\w]+", re.UNICODE)
_STOPWORDS = {
    "a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or",
    "the", "to", "with", "after", "amid", "as", "into", "new", "report",
    "reports", "says", "study", "update", "事件", "报道", "新闻", "最新",
}


class EventInvestigationError(ValueError):
    pass


def build_event_investigation(
    workspace_store: WorkspaceStore,
    workspace_id: str,
    *,
    branch_id: Optional[str] = None,
    event_name: Optional[str] = None,
    aliases: Sequence[str] = (),
) -> Dict[str, Any]:
    root = workspace_store.workspace_dir(workspace_id)
    existing = [name for name in EVENT_INVESTIGATION_FILES if (root / name).exists()]
    if existing:
        raise EventInvestigationError(
            "Refusing to overwrite existing event-investigation artifacts: "
            + ", ".join(existing)
        )
    package = assemble_event_investigation(
        workspace_store,
        workspace_id,
        branch_id=branch_id,
        event_name=event_name,
        aliases=aliases,
    )
    report = render_event_investigation_report(package)
    validate_event_investigation_package(package, report=report)

    temporary = root / f".og204-{uuid4().hex}.tmp"
    temporary.mkdir(parents=False, exist_ok=False)
    try:
        for filename, key in (
            (EVENT_FILE, "event"),
            (EVENT_TIMELINE_FILE, "event_timeline"),
            (SOURCE_TABLE_FILE, "source_table"),
            (MECHANISM_EVIDENCE_FILE, "mechanism_evidence"),
        ):
            _write_json(temporary / filename, package[key])
        (temporary / EVENT_INVESTIGATION_REPORT_FILE).write_text(report, encoding="utf-8")
        for filename in EVENT_INVESTIGATION_FILES:
            (temporary / filename).replace(root / filename)
    finally:
        if temporary.exists():
            for child in temporary.iterdir():
                child.unlink()
            temporary.rmdir()

    workspace_store.register_artifacts(
        workspace_id,
        {
            "event_investigation": EVENT_FILE,
            "event_timeline": EVENT_TIMELINE_FILE,
            "event_source_table": SOURCE_TABLE_FILE,
            "event_mechanism_evidence": MECHANISM_EVIDENCE_FILE,
            "event_investigation_report": EVENT_INVESTIGATION_REPORT_FILE,
        },
    )
    workspace_store.append_event(
        workspace_id,
        "event_investigation_built",
        {
            "branch_id": package["event"]["branch_id"],
            "status": package["event"]["status"],
            "news_occurrences": package["event"]["counts"]["news_occurrences"],
            "canonical_source_groups": package["event"]["counts"]["canonical_source_groups"],
            "files": list(EVENT_INVESTIGATION_FILES),
        },
    )
    return package


def assemble_event_investigation(
    workspace_store: WorkspaceStore,
    workspace_id: str,
    *,
    branch_id: Optional[str] = None,
    event_name: Optional[str] = None,
    aliases: Sequence[str] = (),
) -> Dict[str, Any]:
    workspace = workspace_store.load(workspace_id)
    selected_branch = branch_id or str(workspace["current_branch_id"])
    if selected_branch not in workspace["branches"]:
        raise EventInvestigationError(f"Workspace branch not found: {selected_branch}")
    root = workspace_store.workspace_dir(workspace_id)
    plan = _read_json(root / "research-plan.json", "research plan")
    coverage = _read_json(root / "coverage.json", "coverage")
    for label, value in (("Research plan", plan), ("Coverage", coverage)):
        if value.get("workspace_id") != workspace_id:
            raise EventInvestigationError(f"{label} belongs to a different Workspace.")
        if value.get("branch_id") != selected_branch:
            raise EventInvestigationError(f"{label} belongs to a different branch.")
    lineage = _branch_lineage(workspace, selected_branch)
    if not lineage:
        raise EventInvestigationError(
            "Workspace branch has no retrieved runs; execute the ResearchPlan first."
        )
    ledger = workspace_store.read_evidence_ledger(workspace_id)
    rejected = {
        evidence_id for evidence_id, entry in ledger["items"].items()
        if entry.get("state") == "rejected"
    }
    pinned = {
        evidence_id for evidence_id, entry in ledger["items"].items()
        if entry.get("state") == "pinned"
    }
    records, source_failures, rejected_count = _collect_records(
        lineage, rejected, workspace_id=workspace_id
    )
    news = _build_news_records(records.get("news_wiki", {}), pinned)
    papers = _build_mechanism_records(records.get("paper_wiki", {}), pinned)
    source_table = _build_source_table(workspace_id, selected_branch, news)
    timeline = _build_timeline(workspace_id, selected_branch, news)
    mechanism = _build_mechanism_artifact(workspace_id, selected_branch, papers)

    article_groups = source_table["counts"]["canonical_article_groups"]
    event_dates = timeline["counts"]["reported_event_dates"]
    explicit_mechanisms = mechanism["counts"]["explicit_background_mechanisms"]
    if not news:
        status = "insufficient_evidence"
    elif article_groups < 1 or event_dates < 1 or not papers or source_failures:
        status = "partial_completion"
    elif explicit_mechanisms < 1:
        status = "partial_completion"
    else:
        status = "success"
    verification_state = (
        "reported_time_conflict" if timeline["conflicts"] else
        "reported_time_consistent" if event_dates else "reported_time_unknown"
    )
    resolved_name = str(event_name or "").strip() or str(workspace.get("goal") or "").strip()
    resolved_aliases = _deduplicate(aliases)
    unresolved = []
    if not news:
        unresolved.append("No non-rejected news evidence is available.")
    if not source_table["counts"]["article_occurrences"]:
        unresolved.append("No article-like news evidence is available.")
    if not event_dates:
        unresolved.append("No explicit reported event date is available.")
    if not papers:
        unresolved.append("No mechanism-paper evidence is available.")
    if not explicit_mechanisms and papers:
        unresolved.append("No paper contains an explicit mechanism signal in bounded fields.")
    unresolved.extend(f"Source failure: {value}" for value in source_failures)
    event = {
        "schema_version": EVENT_INVESTIGATION_SCHEMA_VERSION,
        "skill_id": EVENT_INVESTIGATION_SKILL_ID,
        "status": status,
        "workspace_id": workspace_id,
        "branch_id": selected_branch,
        "identity": {
            "goal": str(workspace.get("goal") or ""),
            "event_name": resolved_name,
            "aliases": resolved_aliases,
        },
        "scope": plan.get("scope") if isinstance(plan.get("scope"), Mapping) else {},
        "counts": {
            "news_evidence_records": len(news),
            "news_occurrences": sum(len(item["occurrences"]) for item in news),
            "article_occurrences": source_table["counts"]["article_occurrences"],
            "article_variants": source_table["counts"]["article_variants"],
            "canonical_source_groups": source_table["counts"]["canonical_article_groups"],
            "event_only_records": source_table["counts"]["event_only_records"],
            "mechanism_documents": mechanism["counts"]["documents"],
            "rejected_records_excluded": rejected_count,
            "source_failures": len(source_failures),
        },
        "event_clusters": timeline["event_clusters"],
        "unassigned_news_evidence_ids": timeline["unassigned_news_evidence_ids"],
        "verification_state": verification_state,
        "unresolved": unresolved,
        "open_questions": _open_questions(root),
        "observation_assessment": {
            "status": "not_assessed",
            "reason": "No observation artifact is part of the OG-204 input contract.",
            "intensity": None,
            "area": None,
            "duration": None,
            "trend": None,
        },
        "generation": {
            "source_requests": 0,
            "network_requests": 0,
            "client_model_calls": 0,
        },
    }
    package = {
        "event": event,
        "event_timeline": timeline,
        "source_table": source_table,
        "mechanism_evidence": mechanism,
    }
    validate_event_investigation_package(package)
    return package


def _collect_records(
    lineage: Sequence[Mapping[str, Any]], rejected: set[str], *, workspace_id: str
) -> Tuple[Dict[str, Dict[str, Dict[str, Any]]], List[str], int]:
    records: Dict[str, Dict[str, Dict[str, Any]]] = {
        "news_wiki": {}, "paper_wiki": {}
    }
    failures: List[str] = []
    rejected_count = 0
    for run in lineage:
        run_id = str(run.get("run_id") or "")
        run_dir = Path(str(run.get("run_dir") or ""))
        metadata = _read_json(run_dir / "metadata.json", f"metadata for {run_id}")
        evidence = _read_json(run_dir / "evidence.json", f"evidence for {run_id}")
        if metadata.get("workspace_id") != workspace_id:
            raise EventInvestigationError(f"Run metadata ownership mismatch: {run_id}")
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
            key = evidence_id if source == "news_wiki" else stable_document_id(item)
            record = records[source].setdefault(
                key,
                {"key": key, "items": [], "occurrences": []},
            )
            record["items"].append(dict(item))
            occurrence = {
                "run_id": run_id,
                "action_id": run.get("action_id") or metadata.get("action_id"),
                "rank": item.get("rank"),
            }
            if occurrence not in record["occurrences"]:
                record["occurrences"].append(occurrence)
    return records, _deduplicate(failures), rejected_count


def _build_news_records(
    records: Mapping[str, Mapping[str, Any]], pinned: set[str]
) -> List[Dict[str, Any]]:
    ordered = sorted(
        records.values(),
        key=lambda record: (
            0 if str(record["key"]) in pinned else 1,
            -max((_score(item) for item in record["items"]), default=0.0),
            str(record["key"]),
        ),
    )
    result = []
    for index, record in enumerate(ordered, start=1):
        representative = sorted(
            record["items"], key=lambda item: (-_score(item), str(item.get("title") or ""))
        )[0]
        news = _mapping(representative.get("news"))
        article_id = _plain(news.get("article_id"))
        event_id = _plain(news.get("event_id"))
        url = _url(representative.get("url"))
        publisher = _plain(news.get("publisher") or representative.get("publisher"))
        item_type = _plain(representative.get("type"))
        is_article = bool(article_id or item_type == "news_article" or (url and publisher))
        result.append({
            "news_evidence_id": f"N{index}",
            "stable_evidence_id": str(record["key"]),
            "title": _plain(representative.get("title")),
            "summary": _plain(representative.get("summary")),
            "url": url,
            "url_canonical": _canonical_url(url),
            "url_hostname": _hostname(url),
            "publisher": publisher,
            "outlet_key": (publisher.casefold() if publisher else _hostname(url)),
            "article_id": article_id,
            "event_id": event_id,
            "record_kind": "article" if is_article else "event_only",
            "score": max((_score(item) for item in record["items"]), default=0.0),
            "pinned": str(record["key"]) in pinned,
            "event_date": _time_value(news.get("event_date")),
            "published_at": _time_value(news.get("published_at")),
            "occurrences": sorted(record["occurrences"], key=_occurrence_key),
        })
    return result


def _build_source_table(
    workspace_id: str, branch_id: str, news: Sequence[Mapping[str, Any]]
) -> Dict[str, Any]:
    articles = [dict(item) for item in news if item["record_kind"] == "article"]
    groups: List[Dict[str, Any]] = []
    for article in articles:
        match = None
        for group in groups:
            relation, basis, similarity = _duplicate_relation(article, group["_representative"])
            if relation:
                match = (group, relation, basis, similarity)
                break
        if match is None:
            group = {
                "source_group_id": f"SRC{len(groups) + 1}",
                "canonical_news_evidence_id": article["news_evidence_id"],
                "duplicate_assessment": "canonical",
                "variants": [],
                "_representative": article,
            }
            groups.append(group)
            relation, basis, similarity = "canonical", ["first_stable_record"], {}
        else:
            group, relation, basis, similarity = match
        group["variants"].append(_source_variant(article, relation, basis, similarity))
    relationships = []
    for left_index, left in enumerate(groups):
        left_variants = left["variants"]
        if _has_cross_outlet_pair(left_variants) and any(v["dedup_relation"] == "near_duplicate" for v in left_variants):
            left["duplicate_assessment"] = "cross_outlet_republication_candidate"
        elif len(left["variants"]) > 1:
            left["duplicate_assessment"] = "duplicate_group"
        for right in groups[left_index + 1:]:
            outlet_relation = _group_outlet_relation(left_variants, right["variants"])
            if outlet_relation == "different":
                status = "independent_reporting_candidate"
                basis = "different canonical content and disjoint known outlets"
            elif outlet_relation == "same":
                status = "same_outlet"
                basis = "canonical groups share an outlet identity"
            else:
                status = "unknown"
                basis = "publisher or hostname is missing"
            relationships.append({
                "left_source_group_id": left["source_group_id"],
                "right_source_group_id": right["source_group_id"],
                "status": status,
                "basis": basis,
            })
    for group in groups:
        group.pop("_representative", None)
    event_only = [_source_variant(item, "not_applicable", [], {}) for item in news if item["record_kind"] == "event_only"]
    unknown_publisher = sorted(
        [str(item["news_evidence_id"]) for item in news if not item.get("publisher")],
        key=_id_key,
    )
    unknown_url = sorted(
        [str(item["news_evidence_id"]) for item in news if not item.get("url")],
        key=_id_key,
    )
    return {
        "schema_version": EVENT_INVESTIGATION_SCHEMA_VERSION,
        "skill_id": EVENT_INVESTIGATION_SKILL_ID,
        "workspace_id": workspace_id,
        "branch_id": branch_id,
        "counts": {
            "news_evidence_records": len(news),
            "news_occurrences": sum(len(item["occurrences"]) for item in news),
            "article_variants": len(articles),
            "article_occurrences": sum(len(item["occurrences"]) for item in articles),
            "canonical_article_groups": len(groups),
            "event_only_records": len(event_only),
            "independent_reporting_candidate_pairs": sum(
                value["status"] == "independent_reporting_candidate" for value in relationships
            ),
        },
        "canonical_article_groups": groups,
        "event_only_records": event_only,
        "independence_assessments": relationships,
        "unknowns": {
            "publisher_news_evidence_ids": unknown_publisher,
            "url_news_evidence_ids": unknown_url,
        },
        "boundaries": [
            "Duplicate groups do not count as independent reports.",
            "Cross-outlet near duplicates are republication candidates, not independent confirmation.",
            "Independent reporting candidate is a conservative source relation, not truth verification.",
        ],
    }


def _duplicate_relation(
    item: Mapping[str, Any], representative: Mapping[str, Any]
) -> Tuple[str, List[str], Dict[str, float]]:
    bases = []
    if item.get("article_id") and item.get("article_id") == representative.get("article_id"):
        bases.append("same_article_id")
    if item.get("url_canonical") and item.get("url_canonical") == representative.get("url_canonical"):
        bases.append("same_canonical_url")
    title_a, title_b = _tokens(item.get("title")), _tokens(representative.get("title"))
    summary_a, summary_b = _tokens(item.get("summary")), _tokens(representative.get("summary"))
    if title_a and title_a == title_b and summary_a and summary_a == summary_b:
        bases.append("same_normalized_title_and_summary")
    if bases:
        return "exact_duplicate", bases, {"title_jaccard": 1.0, "summary_jaccard": 1.0}
    title_score = _jaccard(title_a, title_b)
    summary_score = _jaccard(summary_a, summary_b)
    if len(title_a) >= 4 and len(title_b) >= 4 and len(summary_a) >= 8 and len(summary_b) >= 8 and title_score >= .80 and summary_score >= .65:
        return "near_duplicate", ["bounded_token_jaccard_thresholds"], {
            "title_jaccard": round(title_score, 6),
            "summary_jaccard": round(summary_score, 6),
        }
    return "", [], {"title_jaccard": round(title_score, 6), "summary_jaccard": round(summary_score, 6)}


def _source_variant(
    item: Mapping[str, Any], relation: str, basis: Sequence[str], similarity: Mapping[str, float]
) -> Dict[str, Any]:
    return {
        key: item.get(key) for key in (
            "news_evidence_id", "stable_evidence_id", "record_kind", "title", "summary",
            "article_id", "event_id", "publisher", "url", "url_canonical", "url_hostname",
            "outlet_key", "event_date", "published_at", "occurrences", "pinned",
        )
    } | {
        "dedup_relation": relation,
        "dedup_basis": list(basis),
        "similarity": dict(similarity),
    }


def _build_timeline(
    workspace_id: str, branch_id: str, news: Sequence[Mapping[str, Any]]
) -> Dict[str, Any]:
    clusters: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)
    unassigned = []
    reported, publications, unknown = [], [], []
    for item in news:
        event_id = str(item.get("event_id") or "")
        if event_id:
            clusters[event_id].append(item)
        else:
            unassigned.append(str(item["news_evidence_id"]))
        if item.get("event_date"):
            reported.append(_timeline_entry(item, "event_date"))
        else:
            unknown.append(str(item["news_evidence_id"]))
        if item.get("published_at"):
            publications.append(_timeline_entry(item, "published_at"))
    event_clusters, conflicts = [], []
    for index, (event_id, members) in enumerate(sorted(clusters.items()), start=1):
        dates = sorted({entry["normalized_date"] for entry in (_timeline_entry(m, "event_date") for m in members) if entry["normalized_date"]})
        state = "event_time_conflict" if len(dates) >= 2 else ("reported_time_consistent" if dates else "reported_time_unknown")
        cluster = {
            "event_cluster_id": f"EVT{index}",
            "explicit_event_id": event_id,
            "news_evidence_ids": sorted((str(m["news_evidence_id"]) for m in members), key=_id_key),
            "normalized_event_dates": dates,
            "verification_state": state,
        }
        event_clusters.append(cluster)
        if state == "event_time_conflict":
            conflicts.append({
                "event_cluster_id": cluster["event_cluster_id"],
                "explicit_event_id": event_id,
                "normalized_event_dates": dates,
                "news_evidence_ids": cluster["news_evidence_ids"],
            })
    cluster_ids = {
        cluster["explicit_event_id"]: cluster["event_cluster_id"]
        for cluster in event_clusters
    }
    for entry in (*reported, *publications):
        entry["event_cluster_id"] = cluster_ids.get(entry["explicit_event_id"])
    return {
        "schema_version": EVENT_INVESTIGATION_SCHEMA_VERSION,
        "skill_id": EVENT_INVESTIGATION_SKILL_ID,
        "workspace_id": workspace_id,
        "branch_id": branch_id,
        "counts": {
            "reported_event_dates": len(reported),
            "article_publication_times": len(publications),
            "explicit_event_clusters": len(event_clusters),
            "event_time_conflicts": len(conflicts),
            "unknown_event_times": len(unknown),
        },
        "reported_event_timeline": sorted(reported, key=_timeline_key),
        "article_publication_timeline": sorted(publications, key=_timeline_key),
        "event_clusters": event_clusters,
        "unassigned_news_evidence_ids": sorted(unassigned, key=_id_key),
        "conflicts": conflicts,
        "unknown_event_time_news_evidence_ids": sorted(unknown, key=_id_key),
        "time_semantics": {
            "reported_event_time": "Only normalized news.event_date values; reported and unverified.",
            "article_publication_time": "Only normalized news.published_at values; never substituted for event time.",
            "ordering": "Sorted display does not establish a causal sequence.",
        },
    }


def _build_mechanism_records(
    records: Mapping[str, Mapping[str, Any]], pinned: set[str]
) -> List[Dict[str, Any]]:
    ordered = sorted(records.values(), key=lambda r: (
        0 if any(stable_evidence_id(i) in pinned for i in r["items"]) else 1,
        -max((_score(i) for i in r["items"]), default=0.0),
        str(r["key"]),
    ))
    result = []
    for index, record in enumerate(ordered, start=1):
        items = sorted(record["items"], key=lambda i: (-_score(i), stable_evidence_id(i)))
        representative = items[0]
        signals = match_role_signals(join_normalized_evidence_text(items), "foundation_mechanism")
        paper = _mapping(representative.get("paper"))
        publication = _mapping(paper.get("publication"))
        study = _mapping(paper.get("study_period"))
        sections = []
        seen = set()
        for item in items:
            sid = stable_evidence_id(item)
            if sid in seen:
                continue
            seen.add(sid)
            p = _mapping(item.get("paper"))
            sections.append({
                "evidence_id": sid,
                "section_id": _plain(p.get("section_id")),
                "title": _plain(item.get("title")),
                "summary": _plain(item.get("summary")),
            })
        result.append({
            "mechanism_evidence_id": f"MP{index}",
            "stable_document_id": str(record["key"]),
            "title": _plain(representative.get("title")),
            "url": _url(representative.get("url")),
            "publication_year": _integer(publication.get("year") or representative.get("publication_year")),
            "study_period": _format_study_period(study),
            "classification": "explicit_background_mechanism" if signals else "retrieval_candidate",
            "matched_signals": signals,
            "signal_registry_version": SIGNAL_REGISTRY_VERSION,
            "sections": sections,
            "occurrences": sorted(record["occurrences"], key=_occurrence_key),
            "relation_to_event": "background_only",
            "event_occurrence_support": False,
            "event_causality_status": "not_established",
        })
    return result


def _build_mechanism_artifact(
    workspace_id: str, branch_id: str, papers: Sequence[Mapping[str, Any]]
) -> Dict[str, Any]:
    return {
        "schema_version": EVENT_INVESTIGATION_SCHEMA_VERSION,
        "skill_id": EVENT_INVESTIGATION_SKILL_ID,
        "workspace_id": workspace_id,
        "branch_id": branch_id,
        "counts": {
            "documents": len(papers),
            "explicit_background_mechanisms": sum(p["classification"] == "explicit_background_mechanism" for p in papers),
            "retrieval_candidates": sum(p["classification"] == "retrieval_candidate" for p in papers),
        },
        "documents": list(papers),
        "causal_boundary": [
            "Papers provide background mechanisms only.",
            "Paper evidence does not establish that the investigated event occurred.",
            "Paper evidence does not establish event-specific causality.",
            "Paper publication years and study periods are not event times.",
        ],
    }


def render_event_investigation_report(package: Mapping[str, Any]) -> str:
    event = package["event"]
    timeline = package["event_timeline"]
    sources = package["source_table"]
    mechanisms = package["mechanism_evidence"]
    lines = [
        "# Ocean Event Investigation",
        "",
        f"- Event: {event['identity']['event_name']}",
        f"- Status: `{event['status']}`",
        f"- Verification state: `{event['verification_state']}`",
        f"- Workspace / branch: `{event['workspace_id']}` / `{event['branch_id']}`",
        "",
        "## Source findings",
        "",
        f"The workspace contains {event['counts']['news_evidence_records']} unique news evidence records across {event['counts']['news_occurrences']} run occurrences, grouped into {event['counts']['canonical_source_groups']} canonical article groups.",
    ]
    for group in sources["canonical_article_groups"]:
        variants = ", ".join(f"[{v['news_evidence_id']}]" for v in group["variants"])
        title = group["variants"][0]["title"] or "Untitled report"
        lines.append(f"- `{group['source_group_id']}` {title}: {variants}; `{group['duplicate_assessment']}`.")
        summary = group["variants"][0]["summary"]
        if summary:
            lines.append(f"  - Reported content: {summary}")
    if sources["unknowns"]["publisher_news_evidence_ids"]:
        lines.append("- Unknown publisher: " + ", ".join(f"[{v}]" for v in sources["unknowns"]["publisher_news_evidence_ids"]) + ".")
    if sources["unknowns"]["url_news_evidence_ids"]:
        lines.append("- Unknown URL: " + ", ".join(f"[{v}]" for v in sources["unknowns"]["url_news_evidence_ids"]) + ".")
    if sources["independence_assessments"]:
        lines.extend(["", "### Source independence", ""])
        for value in sources["independence_assessments"]:
            lines.append(f"- `{value['left_source_group_id']}` ↔ `{value['right_source_group_id']}`: `{value['status']}` ({value['basis']}).")
    lines.extend(["", "## Reported event time", ""])
    for entry in timeline["reported_event_timeline"]:
        lines.append(f"- {entry['normalized_date'] or entry['raw_value']}: [{entry['news_evidence_id']}] ({entry['provenance'] or 'unknown provenance'}).")
    if not timeline["reported_event_timeline"]:
        lines.append("- No explicit reported event date is available.")
    lines.extend(["", "## Article publication time", ""])
    for entry in timeline["article_publication_timeline"]:
        lines.append(f"- {entry['normalized_date'] or entry['raw_value']}: [{entry['news_evidence_id']}] ({entry['provenance'] or 'unknown provenance'}).")
    lines.extend(["", "## Time conflicts and unknowns", ""])
    for conflict in timeline["conflicts"]:
        refs = ", ".join(f"[{value}]" for value in conflict["news_evidence_ids"])
        lines.append(f"- `{conflict['event_cluster_id']}` reports conflicting event dates {', '.join(conflict['normalized_event_dates'])}: {refs}.")
    if timeline["unknown_event_time_news_evidence_ids"]:
        lines.append("- Missing reported event time: " + ", ".join(f"[{v}]" for v in timeline["unknown_event_time_news_evidence_ids"]) + ".")
    lines.extend(["", "## Background mechanism evidence", ""])
    for paper in mechanisms["documents"]:
        lines.append(f"- [{paper['mechanism_evidence_id']}] {paper['title'] or 'Untitled paper'}: `{paper['classification']}`; event relation is `background_only`; causality is `not_established`.")
    if not mechanisms["documents"]:
        lines.append("- No mechanism-paper evidence is available.")
    lines.extend([
        "", "## Boundaries and next evidence needs", "",
        "- Publication time is kept separate from reported event time.",
        "- Similar text, shared retrieval, and shared event IDs do not establish truth or causality.",
        "- Mechanism papers provide background only and do not prove event occurrence, scale, or event-specific causation.",
        "- Observation status is `not_assessed`; intensity, area, duration, and trend require an observation artifact.",
    ])
    for unresolved in event["unresolved"]:
        lines.append(f"- Unresolved: {unresolved}")
    lines.extend(["", "## Evidence reference", ""])
    for group in sources["canonical_article_groups"]:
        for variant in group["variants"]:
            lines.append(f"- [{variant['news_evidence_id']}] {variant['title'] or 'Untitled news record'} — {variant['url'] or 'no URL'}")
    for variant in sources["event_only_records"]:
        lines.append(f"- [{variant['news_evidence_id']}] {variant['title'] or 'Untitled event record'} — event-only record")
    for paper in mechanisms["documents"]:
        lines.append(f"- [{paper['mechanism_evidence_id']}] {paper['title'] or 'Untitled paper'} — {paper['url'] or 'no URL'}")
    return "\n".join(lines).rstrip() + "\n"


def validate_event_investigation_package(
    package: Mapping[str, Any], *, report: Optional[str] = None
) -> None:
    required = {"event", "event_timeline", "source_table", "mechanism_evidence"}
    if set(package) != required:
        raise EventInvestigationError("Event-investigation package keys are invalid.")
    workspace_ids = {str(package[key].get("workspace_id")) for key in required}
    branch_ids = {str(package[key].get("branch_id")) for key in required}
    if len(workspace_ids) != 1 or len(branch_ids) != 1:
        raise EventInvestigationError("Event-investigation artifacts have cross-workspace or cross-branch references.")
    news_ids = []
    for group in package["source_table"].get("canonical_article_groups", []):
        news_ids.extend(v["news_evidence_id"] for v in group.get("variants", []))
    news_ids.extend(v["news_evidence_id"] for v in package["source_table"].get("event_only_records", []))
    if len(news_ids) != len(set(news_ids)):
        raise EventInvestigationError("Duplicate news evidence IDs are present.")
    known_news = set(news_ids)
    referenced = set(package["event_timeline"].get("unassigned_news_evidence_ids", []))
    referenced.update(package["event_timeline"].get("unknown_event_time_news_evidence_ids", []))
    for cluster in package["event_timeline"].get("event_clusters", []):
        referenced.update(cluster.get("news_evidence_ids", []))
    if not referenced.issubset(known_news):
        raise EventInvestigationError("Timeline references an unknown news evidence ID.")
    paper_ids = [value["mechanism_evidence_id"] for value in package["mechanism_evidence"].get("documents", [])]
    if len(paper_ids) != len(set(paper_ids)):
        raise EventInvestigationError("Duplicate mechanism evidence IDs are present.")
    if report is not None:
        for evidence_id in [*news_ids, *paper_ids]:
            if f"[{evidence_id}]" not in report:
                raise EventInvestigationError(f"Report omits evidence reference: {evidence_id}")


def _branch_lineage(workspace: Mapping[str, Any], branch_id: str) -> List[Mapping[str, Any]]:
    runs = {str(run["run_id"]): run for run in workspace.get("runs", []) if isinstance(run, Mapping) and run.get("run_id")}
    current = str(workspace["branches"][branch_id].get("head_run_id") or "")
    lineage, seen = [], set()
    while current:
        if current in seen:
            raise EventInvestigationError(f"Run lineage contains a cycle at: {current}")
        if current not in runs:
            raise EventInvestigationError(f"Run lineage references a missing run: {current}")
        seen.add(current)
        lineage.append(runs[current])
        current = str(runs[current].get("parent_run_id") or "")
    lineage.reverse()
    return lineage


def _time_value(value: Any) -> Optional[Dict[str, Any]]:
    if isinstance(value, Mapping):
        raw = _plain(value.get("value"))
        provenance = _plain(value.get("provenance"))
    else:
        raw, provenance = _plain(value), ""
    if not raw:
        return None
    return {"raw_value": raw, "normalized_date": _normalize_date(raw), "provenance": provenance}


def _normalize_date(value: str) -> Optional[str]:
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T\s].*)?$", value.strip())
    if not match:
        return None
    try:
        return datetime.strptime("-".join(match.groups()), "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None


def _timeline_entry(item: Mapping[str, Any], key: str) -> Dict[str, Any]:
    value = item.get(key) if isinstance(item.get(key), Mapping) else {}
    return {
        "news_evidence_id": item["news_evidence_id"],
        "event_cluster_id": None,
        "explicit_event_id": item.get("event_id") or None,
        "raw_value": value.get("raw_value"),
        "normalized_date": value.get("normalized_date"),
        "provenance": value.get("provenance"),
    }


def _canonical_url(value: str) -> str:
    if not value:
        return ""
    parts = urlsplit(value)
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit((parts.scheme.casefold(), parts.netloc.casefold(), path, "", ""))


def _hostname(value: str) -> str:
    return (urlsplit(value).hostname or "").casefold() if value else ""


def _tokens(value: Any) -> frozenset[str]:
    return frozenset(token for token in _WORD_RE.findall(_plain(value).casefold()) if token not in _STOPWORDS)


def _jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    return len(left & right) / len(left | right) if left and right else 0.0


def _same_outlet(left: Mapping[str, Any], right: Mapping[str, Any]) -> Optional[bool]:
    left_publisher = _plain(left.get("publisher")).casefold()
    right_publisher = _plain(right.get("publisher")).casefold()
    left_host = _plain(left.get("url_hostname")).casefold()
    right_host = _plain(right.get("url_hostname")).casefold()
    if (left_publisher and right_publisher and left_publisher == right_publisher) or (
        left_host and right_host and left_host == right_host
    ):
        return True
    if (left_publisher or left_host) and (right_publisher or right_host):
        return False
    return None


def _has_cross_outlet_pair(variants: Sequence[Mapping[str, Any]]) -> bool:
    return any(
        _same_outlet(left, right) is False
        for index, left in enumerate(variants)
        for right in variants[index + 1:]
    )


def _group_outlet_relation(
    left: Sequence[Mapping[str, Any]], right: Sequence[Mapping[str, Any]]
) -> str:
    relations = [_same_outlet(a, b) for a in left for b in right]
    if any(value is True for value in relations):
        return "same"
    if relations and all(value is False for value in relations):
        return "different"
    return "unknown"


def _format_study_period(value: Mapping[str, Any]) -> str:
    start = _integer(value.get("start_year"))
    end = _integer(value.get("end_year"))
    if start is not None and end is not None:
        return f"{start}-{end}"
    if start is not None:
        return f"from {start}"
    if end is not None:
        return f"through {end}"
    return ""


def _open_questions(root: Path) -> List[str]:
    path = root / "open-questions.json"
    if not path.exists():
        return []
    value = _read_json(path, "open questions")
    return [str(item.get("text")) for item in value.get("items", []) if isinstance(item, Mapping) and item.get("status") == "open" and item.get("text")]


def _read_json(path: Path, label: str) -> Dict[str, Any]:
    if not path.exists():
        raise EventInvestigationError(f"Required {label} artifact not found: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise EventInvestigationError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise EventInvestigationError(f"Expected JSON object in {path}.")
    return value


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _plain(value: Any) -> str:
    return " ".join(str(value or "").split())


def _url(value: Any) -> str:
    value = _plain(value)
    return value if value.startswith(("http://", "https://")) else ""


def _score(item: Mapping[str, Any]) -> float:
    try:
        return float(item.get("score") or 0.0)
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


def _id_key(value: str) -> Tuple[str, int]:
    match = re.match(r"([A-Z]+)(\d+)$", value)
    return (match.group(1), int(match.group(2))) if match else (value, 0)


def _occurrence_key(value: Mapping[str, Any]) -> Tuple[str, str, int]:
    return (str(value.get("run_id") or ""), str(value.get("action_id") or ""), _integer(value.get("rank")) or 0)


def _timeline_key(value: Mapping[str, Any]) -> Tuple[str, Tuple[str, int]]:
    return (str(value.get("normalized_date") or "9999-99-99"), _id_key(str(value.get("news_evidence_id") or "")))
