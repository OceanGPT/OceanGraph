from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import json
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from uuid import uuid4

from .evidence_signals import (
    SIGNAL_REGISTRY_VERSION,
    join_normalized_evidence_text,
    match_role_signals,
)
from .literature_review import (
    LITERATURE_REVIEW_SKILL_ID,
    LITERATURE_REVIEW_STATUSES,
    LiteratureReviewError,
    _KNOWN_REGION_MARKERS,
    _METHOD_MARKERS,
    _ROLE_LABELS,
    _ROLE_ORDER,
    _action_pass_type,
    _branch_lineage,
    _collect_paper_records,
    _compact,
    _deduplicate,
    _integer_or_none,
    _mapping,
    _read_required_json,
    _score,
    _scope_regions,
    _url_value,
    _write_json,
)
from .planning import _build_query
from .workspace import WorkspaceStore


LITERATURE_REVIEW_V11_SCHEMA_VERSION = "1.1"
FOLLOWUP_QUERY_SCHEMA_VERSION = "1.0"
REVIEW_PLAN_V11_FILE = "review-plan-1.1.json"
PAPER_MAP_V11_FILE = "paper-map-1.1.json"
EVIDENCE_MATRIX_V11_FILE = "evidence-matrix-1.1.json"
FOLLOWUP_REVIEW_QUERIES_FILE = "followup-review-queries-1.0.json"
LITERATURE_REVIEW_V11_REPORT_FILE = "report-literature-review-1.1.md"
LITERATURE_REVIEW_V11_FILES = (
    REVIEW_PLAN_V11_FILE,
    PAPER_MAP_V11_FILE,
    EVIDENCE_MATRIX_V11_FILE,
    FOLLOWUP_REVIEW_QUERIES_FILE,
    "coverage.json",
    LITERATURE_REVIEW_V11_REPORT_FILE,
)

_REQUIRED_ROLES = (
    "foundation_mechanism",
    "methods_monitoring",
    "regional_context",
)
_COVERAGE_ROLE_MAP = {
    "core_relation": "core_question_evidence",
    "mechanism": "foundation_mechanism",
    "region": "regional_context",
    "conflict": "conflict_boundary",
}
_FOLLOWUP_FOCUS = {
    "foundation_mechanism": "mechanism pathway physiological causal process",
    "methods_monitoring": "longitudinal monitoring time series remote sensing field survey experiment",
    "regional_context": "regional evidence field observations",
    "conflict_boundary": "decoupling null result no effect contrary evidence boundary conditions moderators",
    "core_question_evidence": "core relationship direct evidence",
}
_DOCUMENT_TYPES = {
    "research_article",
    "review_article",
    "news_commentary",
    "peer_review",
    "unknown",
}


def build_literature_review_v11(
    workspace_store: WorkspaceStore,
    workspace_id: str,
    *,
    branch_id: Optional[str] = None,
) -> Dict[str, Any]:
    workspace_dir = workspace_store.workspace_dir(workspace_id)
    target_names = (
        REVIEW_PLAN_V11_FILE,
        PAPER_MAP_V11_FILE,
        EVIDENCE_MATRIX_V11_FILE,
        FOLLOWUP_REVIEW_QUERIES_FILE,
        LITERATURE_REVIEW_V11_REPORT_FILE,
    )
    existing = [name for name in target_names if (workspace_dir / name).exists()]
    if existing:
        raise LiteratureReviewError(
            "Refusing to overwrite existing literature-review v1.1 artifacts: "
            + ", ".join(existing)
        )

    package = assemble_literature_review_v11(
        workspace_store, workspace_id, branch_id=branch_id
    )
    report = render_literature_review_v11_report(package)
    validate_literature_review_v11_package(package, report=report)

    temporary = workspace_dir / f".og2031-{uuid4().hex}.tmp"
    temporary.mkdir(parents=False, exist_ok=False)
    try:
        _write_json(temporary / REVIEW_PLAN_V11_FILE, package["review_plan"])
        _write_json(temporary / PAPER_MAP_V11_FILE, package["paper_map"])
        _write_json(
            temporary / EVIDENCE_MATRIX_V11_FILE, package["evidence_matrix"]
        )
        _write_json(
            temporary / FOLLOWUP_REVIEW_QUERIES_FILE,
            package["followup_queries"],
        )
        (temporary / LITERATURE_REVIEW_V11_REPORT_FILE).write_text(
            report, encoding="utf-8"
        )
        for name in target_names:
            (temporary / name).replace(workspace_dir / name)
    finally:
        if temporary.exists():
            for child in temporary.iterdir():
                child.unlink()
            temporary.rmdir()

    workspace_store.register_artifacts(
        workspace_id,
        {
            "literature_review_plan_v11": REVIEW_PLAN_V11_FILE,
            "literature_paper_map_v11": PAPER_MAP_V11_FILE,
            "literature_evidence_matrix_v11": EVIDENCE_MATRIX_V11_FILE,
            "literature_followup_queries_v11": FOLLOWUP_REVIEW_QUERIES_FILE,
            "literature_review_report_v11": LITERATURE_REVIEW_V11_REPORT_FILE,
        },
    )
    workspace_store.append_event(
        workspace_id,
        "literature_review_v11_built",
        {
            "branch_id": package["review_plan"]["branch_id"],
            "status": package["review_plan"]["status"],
            "document_count": package["paper_map"]["counts"]["documents"],
            "files": list(LITERATURE_REVIEW_V11_FILES),
        },
    )
    return package


def assemble_literature_review_v11(
    workspace_store: WorkspaceStore,
    workspace_id: str,
    *,
    branch_id: Optional[str] = None,
) -> Dict[str, Any]:
    workspace = workspace_store.load(workspace_id)
    selected_branch = branch_id or str(workspace["current_branch_id"])
    if selected_branch not in workspace["branches"]:
        raise LiteratureReviewError(f"Workspace branch not found: {selected_branch}")
    root = workspace_store.workspace_dir(workspace_id)
    plan = _read_required_json(root / "research-plan.json", "research plan")
    coverage = _read_required_json(root / "coverage.json", "coverage")
    _validate_inputs(workspace_id, selected_branch, plan, coverage)

    budget = _mapping(plan.get("budget"))
    try:
        max_requests = int(budget.get("max_requests"))
    except (TypeError, ValueError) as exc:
        raise LiteratureReviewError("ResearchPlan request budget is invalid.") from exc
    if not 1 <= max_requests <= 12:
        raise LiteratureReviewError(
            "Literature-review ResearchPlan max_requests must be between 1 and 12."
        )

    selected_runs = _branch_lineage(workspace, selected_branch)
    if not selected_runs:
        raise LiteratureReviewError(
            "Workspace branch has no retrieved runs; execute the ResearchPlan first."
        )
    ledger = workspace_store.read_evidence_ledger(workspace_id)
    rejected = {
        evidence_id
        for evidence_id, entry in ledger["items"].items()
        if entry.get("state") == "rejected"
    }
    pinned = {
        evidence_id
        for evidence_id, entry in ledger["items"].items()
        if entry.get("state") == "pinned"
    }
    records, source_failures, rejected_count = _collect_paper_records(
        selected_runs, rejected
    )
    run_provenance = _build_run_provenance(plan)
    cards = _build_paper_cards_v11(
        records,
        pinned=pinned,
        scope=_mapping(plan.get("scope")),
        run_provenance=run_provenance,
    )
    explicit_groups = _build_role_groups(cards, level="explicit_evidence")
    candidate_groups = _build_role_groups(cards, level="retrieval_candidate")
    explicit_roles = {
        assignment["role"]
        for card in cards
        for assignment in card["role_assignments"]
        if assignment["level"] == "explicit_evidence"
    }
    missing_roles = [role for role in _REQUIRED_ROLES if role not in explicit_roles]
    if len(cards) < 2:
        status = "insufficient_evidence"
    elif missing_roles or source_failures:
        status = "partial_completion"
    else:
        status = "success"

    coverage_alignment = _build_coverage_alignment(coverage, explicit_roles)
    review_plan = _build_review_plan_v11(
        workspace,
        plan,
        coverage,
        selected_branch=selected_branch,
        selected_runs=selected_runs,
        status=status,
        source_failures=source_failures,
        missing_roles=missing_roles,
        coverage_alignment=coverage_alignment,
    )
    paper_map = {
        "schema_version": LITERATURE_REVIEW_V11_SCHEMA_VERSION,
        "skill_id": LITERATURE_REVIEW_SKILL_ID,
        "status": status,
        "workspace_id": workspace_id,
        "branch_id": selected_branch,
        "counts": {
            "source_runs": len(selected_runs),
            "documents": len(cards),
            "sections": sum(card["section_count"] for card in cards),
            "rejected_sections_excluded": rejected_count,
        },
        "groups": explicit_groups,
        "candidate_groups": candidate_groups,
        "documents": cards,
        "reading_path": [
            group["group_id"]
            for role in _ROLE_ORDER
            for group in explicit_groups
            if group["role"] == role
        ],
        "unknown_fields": [
            {"evidence_id": card["evidence_id"], "fields": card["unknown_fields"]}
            for card in cards
            if card["unknown_fields"]
        ],
    }
    evidence_matrix = _build_evidence_matrix_v11(
        workspace_id,
        selected_branch,
        status,
        cards,
        coverage,
        missing_roles,
    )
    followup_queries = _build_followup_queries(
        workspace_id,
        selected_branch,
        plan,
        coverage,
        explicit_roles,
        missing_roles,
    )
    package = {
        "review_plan": review_plan,
        "paper_map": paper_map,
        "evidence_matrix": evidence_matrix,
        "followup_queries": followup_queries,
        "coverage": deepcopy(coverage),
    }
    validate_literature_review_v11_package(package)
    return package


def validate_literature_review_v11_package(
    package: Any, *, report: Optional[str] = None
) -> None:
    if not isinstance(package, Mapping):
        raise LiteratureReviewError("Literature-review v1.1 package must be an object.")
    required = {
        "review_plan",
        "paper_map",
        "evidence_matrix",
        "followup_queries",
        "coverage",
    }
    missing = required - set(package)
    if missing:
        raise LiteratureReviewError(
            "Literature-review v1.1 package is missing: "
            + ", ".join(sorted(missing))
        )
    plan = _mapping(package["review_plan"])
    paper_map = _mapping(package["paper_map"])
    matrix = _mapping(package["evidence_matrix"])
    followup = _mapping(package["followup_queries"])
    for name, value in (
        ("review plan", plan),
        ("paper map", paper_map),
        ("evidence matrix", matrix),
    ):
        if value.get("schema_version") != LITERATURE_REVIEW_V11_SCHEMA_VERSION:
            raise LiteratureReviewError(f"Unsupported v1.1 {name} schema version.")
        if value.get("skill_id") != LITERATURE_REVIEW_SKILL_ID:
            raise LiteratureReviewError(f"Invalid v1.1 {name} Skill ID.")
        if value.get("status") not in LITERATURE_REVIEW_STATUSES:
            raise LiteratureReviewError(f"Invalid v1.1 {name} status.")
    if followup.get("schema_version") != FOLLOWUP_QUERY_SCHEMA_VERSION:
        raise LiteratureReviewError("Unsupported follow-up query schema version.")
    if followup.get("skill_id") != LITERATURE_REVIEW_SKILL_ID:
        raise LiteratureReviewError("Invalid follow-up query Skill ID.")
    if len({plan["status"], paper_map["status"], matrix["status"]}) != 1:
        raise LiteratureReviewError("Literature-review v1.1 statuses do not match.")

    documents = paper_map.get("documents")
    rows = matrix.get("rows")
    if not isinstance(documents, list) or not isinstance(rows, list):
        raise LiteratureReviewError("Paper-map documents and matrix rows must be arrays.")
    identifiers = [
        card.get("evidence_id") for card in documents if isinstance(card, Mapping)
    ]
    if len(identifiers) != len(documents) or len(identifiers) != len(set(identifiers)):
        raise LiteratureReviewError("Paper-map evidence IDs must be present and unique.")
    if paper_map.get("counts", {}).get("documents") != len(documents):
        raise LiteratureReviewError("Paper-map document count does not match documents.")
    if {row.get("evidence_id") for row in rows if isinstance(row, Mapping)} != set(
        identifiers
    ):
        raise LiteratureReviewError("Evidence-matrix rows do not match paper-map IDs.")

    explicit_members = defaultdict(set)
    candidate_members = defaultdict(set)
    for card in documents:
        if card.get("document_type") not in _DOCUMENT_TYPES:
            raise LiteratureReviewError("Invalid document type in paper map.")
        for assignment in card.get("role_assignments", []):
            role = assignment.get("role")
            level = assignment.get("level")
            if role not in _ROLE_ORDER or level not in {
                "explicit_evidence",
                "retrieval_candidate",
            }:
                raise LiteratureReviewError("Invalid role assignment in paper map.")
            target = explicit_members if level == "explicit_evidence" else candidate_members
            target[role].add(card["evidence_id"])
    for key, expected, prefix in (
        ("groups", explicit_members, "GROUP-"),
        ("candidate_groups", candidate_members, "CANDIDATE-"),
    ):
        for group in paper_map.get(key, []):
            if not str(group.get("group_id") or "").startswith(prefix):
                raise LiteratureReviewError("Invalid paper group identifier.")
            if set(group.get("member_evidence_ids", [])) != expected[group["role"]]:
                raise LiteratureReviewError("Paper group membership is inconsistent.")
    group_ids = {group["group_id"] for group in paper_map.get("groups", [])}
    if not set(paper_map.get("reading_path", [])) <= group_ids:
        raise LiteratureReviewError("Reading path references a missing explicit group.")

    remaining = int(followup.get("remaining_request_budget") or 0)
    queries = followup.get("queries")
    if not isinstance(queries, list) or len(queries) > remaining:
        raise LiteratureReviewError("Follow-up queries exceed the remaining request budget.")
    if any(item.get("requires_user_execution") is not True for item in queries):
        raise LiteratureReviewError("Follow-up queries must require user execution.")
    if report is not None:
        cited = set(re.findall(r"\[(LR\d+)\]", report))
        if not cited <= set(identifiers):
            raise LiteratureReviewError("Report references an unknown evidence ID.")


def render_literature_review_v11_report(package: Mapping[str, Any]) -> str:
    validate_literature_review_v11_package(package)
    plan = package["review_plan"]
    paper_map = package["paper_map"]
    matrix = package["evidence_matrix"]
    followup = package["followup_queries"]
    coverage = package["coverage"]
    lines = [
        "# Ocean Literature Review Package v1.1",
        "",
        f"- Question: {plan['question']}",
        f"- Status: {plan['status']}",
        f"- Workspace: `{plan['workspace_id']}`",
        f"- Branch: `{plan['branch_id']}`",
        f"- Requests used/budget: {plan['request_budget']['used_requests']}/{plan['request_budget']['max_requests']}",
        f"- Documents/sections: {paper_map['counts']['documents']}/{paper_map['counts']['sections']}",
        "",
        "## Explicit evidence role map",
        "",
    ]
    if not paper_map["groups"]:
        lines.append("No explicit evidence role group could be formed.")
    for group in paper_map["groups"]:
        members = ", ".join(f"[{value}]" for value in group["member_evidence_ids"])
        lines.extend([f"### {group['label']}", "", f"{group['rationale']} Members: {members}.", ""])

    lines.extend(["## Retrieval candidates requiring review", ""])
    if not paper_map["candidate_groups"]:
        lines.append("No candidate-only role assignment remains.")
    for group in paper_map["candidate_groups"]:
        members = ", ".join(f"[{value}]" for value in group["member_evidence_ids"])
        lines.append(f"- {group['label']}: {members}. {group['rationale']}")

    lines.extend(["", "## Paper map", ""])
    for card in paper_map["documents"]:
        assignments = "; ".join(
            f"{item['role']} ({item['level']})"
            for item in card["role_assignments"]
        ) or "none"
        flags = ", ".join(card["quality_flags"]) or "none"
        lines.extend(
            [
                f"### [{card['evidence_id']}] {card['title']}",
                "",
                f"- Document type: {card['document_type']}",
                f"- Document type basis: {', '.join(card['document_type_basis']) or 'unknown'}",
                f"- Quality flags: {flags}",
                f"- Publication year: {card['publication_year'] or 'unknown'}",
                f"- Role assignments: {assignments}",
                f"- Methods explicitly mentioned: {', '.join(card['methods']) or 'unknown'}",
                f"- Regions explicitly mentioned: {', '.join(card['regions']) or 'unknown'}",
                f"- Matching sections: {card['section_count']}",
                f"- Source runs: {', '.join(card['source_run_ids'])}",
                f"- URL: {card['url'] or 'unknown'}",
                "- Returned section excerpts:",
            ]
        )
        lines.extend(f"  - {snippet}" for snippet in card["snippets"])
        lines.append("")

    lines.extend(["## Reading path", ""])
    groups = {group["group_id"]: group for group in paper_map["groups"]}
    if paper_map["reading_path"]:
        for index, group_id in enumerate(paper_map["reading_path"], start=1):
            group = groups[group_id]
            members = ", ".join(f"[{value}]" for value in group["member_evidence_ids"])
            lines.append(f"{index}. {group['label']}: {members}")
    else:
        lines.append("No explicit-role reading path is available.")

    lines.extend(["", "## Coverage alignment", ""])
    mismatches = plan["coverage_alignment"]["mismatches"]
    if not mismatches:
        lines.append("- No mapped retrieval/review coverage mismatch was detected.")
    for mismatch in mismatches:
        lines.append(
            f"- **{mismatch['cell_id']} / {mismatch['role']}**: {mismatch['reason']}."
        )

    lines.extend(["", "## Evidence and coverage gaps", ""])
    for item in matrix["unfilled_dimensions"]:
        affected = ", ".join(f"[{value}]" for value in item["evidence_ids"])
        suffix = f" Affected evidence: {affected}." if affected else ""
        lines.append(f"- **{item['dimension']}**: {item['reason']}{suffix}")
    for cell in coverage.get("cells", []):
        if isinstance(cell, Mapping) and cell.get("status") != "covered":
            lines.append(
                f"- **coverage cell {cell.get('cell_id')}**: {cell.get('label')} remains {cell.get('status')}."
            )
    if not matrix["unfilled_dimensions"] and all(
        not isinstance(cell, Mapping) or cell.get("status") == "covered"
        for cell in coverage.get("cells", [])
    ):
        lines.append("- No configured coverage gap was detected.")

    lines.extend(["", "## Follow-up queries", ""])
    if not followup["queries"]:
        lines.append(f"- No executable query was generated: {followup['status']}.")
    for query in followup["queries"]:
        lines.append(
            f"- `{query['query_id']}` ({query['target_role']}): {query['query']}"
        )

    lines.extend(
        [
            "",
            "## Provenance and limits",
            "",
            "This package was assembled deterministically from saved normalized OceanGraph evidence. Explicit roles require matched signals in returned titles, summaries, or keywords. Retrieval-pass provenance creates candidate roles only. Document-type labels do not establish study quality, and unknown metadata remains unknown. Follow-up queries require explicit user execution. This package is a coverage-aware reading brief, not a systematic review, corpus-wide recall estimate, consensus assessment, causal conclusion, or meta-analysis.",
            "",
        ]
    )
    return "\n".join(lines)


def _validate_inputs(
    workspace_id: str,
    selected_branch: str,
    plan: Mapping[str, Any],
    coverage: Mapping[str, Any],
) -> None:
    if plan.get("workspace_id") != workspace_id:
        raise LiteratureReviewError("Research plan belongs to a different Workspace.")
    if plan.get("branch_id") != selected_branch:
        raise LiteratureReviewError(
            "Research plan belongs to a different branch; create or select the branch plan first."
        )
    if coverage.get("workspace_id") != workspace_id:
        raise LiteratureReviewError("Coverage belongs to a different Workspace.")
    if coverage.get("branch_id") != selected_branch:
        raise LiteratureReviewError("Coverage belongs to a different branch.")


def _build_run_provenance(plan: Mapping[str, Any]) -> Dict[str, Dict[str, List[str]]]:
    cells = {
        str(cell["cell_id"]): cell
        for cell in plan.get("coverage_cells", [])
        if isinstance(cell, Mapping) and cell.get("cell_id")
    }
    result: Dict[str, Dict[str, List[str]]] = {}
    for action in plan.get("actions", []):
        if not isinstance(action, Mapping):
            continue
        cell_ids = [str(value) for value in action.get("coverage_cell_ids", [])]
        roles = _deduplicate(
            _COVERAGE_ROLE_MAP.get(str(cells[cell_id].get("kind") or ""), "")
            for cell_id in cell_ids
            if cell_id in cells
        )
        for execution in action.get("executions", []):
            if not isinstance(execution, Mapping) or not execution.get("run_id"):
                continue
            run_id = str(execution["run_id"])
            result[run_id] = {
                "action_ids": [str(action.get("action_id") or "")],
                "cell_ids": cell_ids,
                "candidate_roles": roles,
            }
    return result


def _build_paper_cards_v11(
    records: Mapping[str, Mapping[str, Mapping[str, Any]]],
    *,
    pinned: set[str],
    scope: Mapping[str, Any],
    run_provenance: Mapping[str, Mapping[str, List[str]]],
) -> List[Dict[str, Any]]:
    prepared = []
    scope_regions = _scope_regions(scope)
    for document_id, section_records in records.items():
        sections = list(section_records.items())
        sections.sort(key=lambda value: (-_score(value[1]["item"]), value[0]))
        representative = sections[0][1]["item"]
        items = [record["item"] for _, record in sections]
        text = join_normalized_evidence_text(items)
        explicit_signals = {
            "foundation_mechanism": match_role_signals(
                text,
                "foundation_mechanism",
                extra_terms=scope.get("mechanisms", []),
            ),
            "conflict_boundary": match_role_signals(text, "conflict_boundary"),
        }
        methods, method_signals = _match_methods(text)
        if methods:
            explicit_signals["methods_monitoring"] = method_signals
        regions = _matched_markers(
            text, tuple(_deduplicate((*scope_regions, *_KNOWN_REGION_MARKERS)))
        )
        if regions:
            explicit_signals["regional_context"] = regions

        section_ids = [section_id for section_id, _ in sections]
        source_run_ids = _deduplicate(
            occurrence["run_id"]
            for _, record in sections
            for occurrence in record["occurrences"]
        )
        all_action_ids = _deduplicate(
            action_id
            for run_id in source_run_ids
            for action_id in run_provenance.get(run_id, {}).get("action_ids", [])
        )
        candidate_action_ids: Dict[str, List[str]] = defaultdict(list)
        for run_id in source_run_ids:
            provenance = run_provenance.get(run_id, {})
            for role in provenance.get("candidate_roles", []):
                candidate_action_ids[role].extend(provenance.get("action_ids", []))

        assignments = []
        for role in _ROLE_ORDER:
            signals = explicit_signals.get(role, [])
            if signals:
                assignments.append(
                    {
                        "role": role,
                        "level": "explicit_evidence",
                        "matched_signals": _deduplicate(signals),
                        "source_action_ids": all_action_ids,
                    }
                )
            elif candidate_action_ids.get(role):
                assignments.append(
                    {
                        "role": role,
                        "level": "retrieval_candidate",
                        "matched_signals": [],
                        "source_action_ids": _deduplicate(candidate_action_ids[role]),
                    }
                )

        paper = _mapping(representative.get("paper"))
        publication = _mapping(paper.get("publication"))
        study_period = _mapping(paper.get("study_period"))
        raw = _mapping(representative.get("raw"))
        raw_paper = _mapping(raw.get("paper"))
        year = _integer_or_none(publication.get("year") or raw_paper.get("year"))
        publisher = str(paper.get("publisher") or "")
        document_type, type_basis, type_from_text = _classify_document_type(
            representative, text
        )
        quality_flags = []
        if document_type in {"news_commentary", "peer_review"}:
            quality_flags.append("non_primary_record")
        if not publisher:
            quality_flags.append("missing_publisher")
        if type_from_text:
            quality_flags.append("text_inferred_document_type")
        unknown_fields = []
        if not methods:
            unknown_fields.append("methods")
        if not regions:
            unknown_fields.append("regions")
        if not study_period:
            unknown_fields.append("study_period")
        if year is None:
            unknown_fields.append("publication_year")
        if document_type == "unknown":
            unknown_fields.append("document_type")
        snippets = _deduplicate(
            _compact(str(record["item"].get("summary") or ""))
            for _, record in sections
        )[:4]
        prepared.append(
            {
                "document_id": document_id,
                "source": "paper_wiki",
                "title": str(
                    raw_paper.get("title")
                    or representative.get("title")
                    or "Untitled returned paper"
                ),
                "publication_year": year,
                "publisher": publisher,
                "url": _url_value(representative.get("url")),
                "score": _score(representative),
                "raw_paper_id": str(
                    paper.get("paper_id") or raw_paper.get("id") or ""
                ),
                "section_count": len(sections),
                "section_evidence_ids": section_ids,
                "source_run_ids": source_run_ids,
                "source_action_ids": all_action_ids,
                "snippets": snippets,
                "role_assignments": assignments,
                "methods": methods,
                "regions": regions,
                "study_period": {
                    key: study_period[key]
                    for key in ("start_year", "end_year")
                    if study_period.get(key) is not None
                },
                "document_type": document_type,
                "document_type_basis": type_basis,
                "quality_flags": quality_flags,
                "unknown_fields": unknown_fields,
                "pinned": any(section_id in pinned for section_id in section_ids),
            }
        )
    prepared.sort(
        key=lambda card: (
            not card["pinned"],
            -card["score"],
            -(card["publication_year"] or 0),
            card["document_id"],
        )
    )
    for index, card in enumerate(prepared, start=1):
        card["evidence_id"] = f"LR{index}"
    return prepared


def _build_role_groups(
    cards: Sequence[Mapping[str, Any]], *, level: str
) -> List[Dict[str, Any]]:
    groups = []
    prefix = "GROUP" if level == "explicit_evidence" else "CANDIDATE"
    for index, role in enumerate(_ROLE_ORDER, start=1):
        members = [
            card["evidence_id"]
            for card in cards
            if any(
                item["role"] == role and item["level"] == level
                for item in card["role_assignments"]
            )
        ]
        if not members:
            continue
        groups.append(
            {
                "group_id": f"{prefix}-{index:02d}",
                "role": role,
                "label": _ROLE_LABELS[role],
                "member_evidence_ids": members,
                "rationale": (
                    "Membership requires an explicit signal recorded on each paper card."
                    if level == "explicit_evidence"
                    else "Membership records targeted retrieval provenance and does not satisfy an evidence gap."
                ),
            }
        )
    return groups


def _build_coverage_alignment(
    coverage: Mapping[str, Any], explicit_roles: set[str]
) -> Dict[str, Any]:
    checks = []
    mismatches = []
    for cell in coverage.get("cells", []):
        if not isinstance(cell, Mapping):
            continue
        kind = str(cell.get("kind") or "")
        role = _COVERAGE_ROLE_MAP.get(kind)
        if role not in {
            "foundation_mechanism",
            "regional_context",
            "conflict_boundary",
        }:
            continue
        saved_covered = cell.get("status") == "covered"
        explicit_present = role in explicit_roles
        check = {
            "cell_id": str(cell.get("cell_id") or ""),
            "kind": kind,
            "role": role,
            "saved_coverage_status": str(cell.get("status") or "unknown"),
            "explicit_role_present": explicit_present,
        }
        checks.append(check)
        if saved_covered != explicit_present:
            reason = (
                "saved coverage is covered but no v1.1 explicit role signal is present"
                if saved_covered
                else "v1.1 explicit role evidence exists while the saved cell is not covered"
            )
            mismatches.append({**check, "reason": reason})
    return {"checks": checks, "mismatches": mismatches}


def _build_review_plan_v11(
    workspace: Mapping[str, Any],
    plan: Mapping[str, Any],
    coverage: Mapping[str, Any],
    *,
    selected_branch: str,
    selected_runs: Sequence[Mapping[str, Any]],
    status: str,
    source_failures: Sequence[Mapping[str, str]],
    missing_roles: Sequence[str],
    coverage_alignment: Mapping[str, Any],
) -> Dict[str, Any]:
    cells = {
        cell["cell_id"]: cell
        for cell in plan.get("coverage_cells", [])
        if isinstance(cell, Mapping) and cell.get("cell_id")
    }
    passes = []
    for pass_type in ("precision", "coverage", "conflict"):
        actions = [
            action
            for action in plan.get("actions", [])
            if isinstance(action, Mapping)
            and _action_pass_type(action, cells) == pass_type
        ]
        run_ids = _deduplicate(
            execution.get("run_id")
            for action in actions
            for execution in action.get("executions", [])
            if isinstance(execution, Mapping) and execution.get("run_id")
        )
        passes.append(
            {
                "pass_type": pass_type,
                "action_ids": [str(action["action_id"]) for action in actions],
                "run_ids": run_ids,
                "status": (
                    "not_planned"
                    if not actions
                    else "executed"
                    if run_ids
                    else "not_executed"
                ),
            }
        )
    budget = _mapping(plan.get("budget"))
    return {
        "schema_version": LITERATURE_REVIEW_V11_SCHEMA_VERSION,
        "skill_id": LITERATURE_REVIEW_SKILL_ID,
        "status": status,
        "workspace_id": str(workspace["workspace_id"]),
        "branch_id": selected_branch,
        "question": str(workspace["goal"]),
        "scope": deepcopy(dict(_mapping(plan.get("scope")))),
        "depth": str(_mapping(plan.get("scope")).get("depth") or "standard"),
        "request_budget": {
            "max_requests": int(budget.get("max_requests") or 0),
            "used_requests": int(budget.get("used_requests") or 0),
            "default_top_k": int(budget.get("default_top_k") or 0),
        },
        "passes": passes,
        "source_run_ids": [str(run["run_id"]) for run in selected_runs],
        "coverage_summary": deepcopy(dict(_mapping(coverage.get("summary")))),
        "coverage_alignment": deepcopy(dict(coverage_alignment)),
        "stop_reason": coverage.get("stop_reason"),
        "source_failures": [deepcopy(dict(item)) for item in source_failures],
        "missing_required_roles": list(missing_roles),
        "generation": {
            "mode": "deterministic-v1.1",
            "signal_registry_version": SIGNAL_REGISTRY_VERSION,
            "client_model_calls": 0,
            "network_requests": 0,
        },
    }


def _build_evidence_matrix_v11(
    workspace_id: str,
    branch_id: str,
    status: str,
    cards: Sequence[Mapping[str, Any]],
    coverage: Mapping[str, Any],
    missing_roles: Sequence[str],
) -> Dict[str, Any]:
    rows = [
        {
            "evidence_id": card["evidence_id"],
            "document_id": card["document_id"],
            "role_assignments": deepcopy(card["role_assignments"]),
            "methods": list(card["methods"]),
            "regions": list(card["regions"]),
            "publication_year": card["publication_year"],
            "study_period": deepcopy(card["study_period"]),
            "document_type": card["document_type"],
            "quality_flags": list(card["quality_flags"]),
        }
        for card in cards
    ]
    unfilled = []
    for field in ("methods", "regions", "study_period", "document_type"):
        affected = [
            card["evidence_id"]
            for card in cards
            if field in card["unknown_fields"]
        ]
        if affected:
            unfilled.append(
                {
                    "dimension": field,
                    "evidence_ids": affected,
                    "reason": f"No explicit {field.replace('_', ' ')} metadata or strong marker was returned for these papers.",
                }
            )
    if missing_roles:
        unfilled.append(
            {
                "dimension": "research_roles",
                "evidence_ids": [],
                "reason": "No returned paper supplied explicit evidence for: "
                + ", ".join(_ROLE_LABELS[role] for role in missing_roles)
                + ".",
            }
        )
    unfilled_cells = [
        str(cell.get("cell_id"))
        for cell in coverage.get("cells", [])
        if isinstance(cell, Mapping) and cell.get("status") != "covered"
    ]
    return {
        "schema_version": LITERATURE_REVIEW_V11_SCHEMA_VERSION,
        "skill_id": LITERATURE_REVIEW_SKILL_ID,
        "status": status,
        "workspace_id": workspace_id,
        "branch_id": branch_id,
        "columns": [
            "role_assignments",
            "methods",
            "regions",
            "publication_year",
            "study_period",
            "document_type",
            "quality_flags",
        ],
        "rows": rows,
        "unfilled_dimensions": unfilled,
        "unfilled_coverage_cell_ids": unfilled_cells,
    }


def _build_followup_queries(
    workspace_id: str,
    branch_id: str,
    plan: Mapping[str, Any],
    coverage: Mapping[str, Any],
    explicit_roles: set[str],
    missing_roles: Sequence[str],
) -> Dict[str, Any]:
    cells_by_role: Dict[str, List[str]] = defaultdict(list)
    for cell in coverage.get("cells", []):
        if not isinstance(cell, Mapping) or cell.get("status") == "covered":
            continue
        role = _COVERAGE_ROLE_MAP.get(str(cell.get("kind") or ""))
        if role:
            cells_by_role[role].append(str(cell.get("cell_id") or ""))
    target_roles = list(missing_roles)
    if "conflict_boundary" not in explicit_roles:
        target_roles.append("conflict_boundary")
    target_roles.extend(cells_by_role)
    target_roles = _deduplicate(target_roles)

    budget = _mapping(plan.get("budget"))
    maximum = int(budget.get("max_requests") or 0)
    used = int(budget.get("used_requests") or 0)
    remaining = max(0, maximum - used)
    queries = []
    constraints = _mapping(_mapping(plan.get("scope")).get("hard_constraints"))
    for role in target_roles[:remaining]:
        query = _build_query(
            str(plan.get("goal") or ""), _FOLLOWUP_FOCUS[role], constraints
        )
        queries.append(
            {
                "query_id": f"FQ-{len(queries) + 1:04d}",
                "target_role": role,
                "target_coverage_cell_ids": _deduplicate(cells_by_role.get(role, [])),
                "purpose": f"Seek explicit evidence for {_ROLE_LABELS[role].lower()}.",
                "query": query,
                "endpoint": "papers",
                "top_k": int(budget.get("default_top_k") or 5),
                "basis": {
                    "missing_explicit_role": role not in explicit_roles,
                    "unfilled_coverage_cell_ids": _deduplicate(cells_by_role.get(role, [])),
                },
                "requires_user_execution": True,
            }
        )
    if not target_roles:
        status = "no_gaps"
    elif remaining == 0:
        status = "budget_exhausted"
    else:
        status = "ready"
    return {
        "schema_version": FOLLOWUP_QUERY_SCHEMA_VERSION,
        "skill_id": LITERATURE_REVIEW_SKILL_ID,
        "workspace_id": workspace_id,
        "branch_id": branch_id,
        "status": status,
        "remaining_request_budget": remaining,
        "unresolved_roles": target_roles,
        "queries": queries,
        "generation": {
            "mode": "deterministic-v1.1",
            "client_model_calls": 0,
            "network_requests": 0,
        },
    }


def _match_methods(text: str) -> Tuple[List[str], List[str]]:
    methods = []
    signals = []
    for label, markers in _METHOD_MARKERS.items():
        matched = _matched_markers(text, markers)
        if matched:
            methods.append(label)
            signals.extend(matched)
    return methods, _deduplicate(signals)


def _matched_markers(text: str, markers: Iterable[str]) -> List[str]:
    folded = text.casefold()
    return _deduplicate(
        marker for marker in markers if str(marker).casefold() in folded
    )


def _classify_document_type(
    representative: Mapping[str, Any], text: str
) -> Tuple[str, List[str], bool]:
    raw = _mapping(representative.get("raw"))
    raw_paper = _mapping(raw.get("paper"))
    paper = _mapping(representative.get("paper"))
    for source_name, source in (("paper", paper), ("raw.paper", raw_paper), ("raw", raw)):
        for key in ("document_type", "work_type", "type"):
            value = str(source.get(key) or "").strip().casefold()
            if not value:
                continue
            compact = value.replace("_", "-").replace(" ", "-")
            if compact in {"article", "journal-article", "research-article"}:
                return "research_article", [f"{source_name}.{key}:{value}"], False
            if compact in {"review", "review-article", "systematic-review", "meta-analysis"}:
                return "review_article", [f"{source_name}.{key}:{value}"], False
            if compact in {"peer-review", "review-report"}:
                return "peer_review", [f"{source_name}.{key}:{value}"], False
            if compact in {"news", "news-article", "commentary", "editorial"}:
                return "news_commentary", [f"{source_name}.{key}:{value}"], False

    title = str(raw_paper.get("title") or representative.get("title") or "")
    title_folded = title.casefold()
    text_folded = text.casefold()
    if "peer review" in title_folded:
        return "peer_review", ["title:peer review"], True
    if "news in focus" in text_folded:
        return "news_commentary", ["summary:news in focus"], True
    if any(marker in title_folded for marker in ("systematic review", "meta-analysis", "review of")):
        return "review_article", ["title:review marker"], True
    return "unknown", [], False
