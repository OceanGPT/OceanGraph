from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from uuid import uuid4

from .retrieval import stable_document_id
from .workspace import WorkspaceStore, stable_evidence_id


LITERATURE_REVIEW_SCHEMA_VERSION = "1.0"
LITERATURE_REVIEW_SKILL_ID = "ocean-literature-review"
REVIEW_PLAN_FILE = "review-plan.json"
PAPER_MAP_FILE = "paper-map.json"
EVIDENCE_MATRIX_FILE = "evidence-matrix.json"
LITERATURE_REVIEW_REPORT_FILE = "report-literature-review.md"
LITERATURE_REVIEW_FILES = (
    REVIEW_PLAN_FILE,
    PAPER_MAP_FILE,
    EVIDENCE_MATRIX_FILE,
    "coverage.json",
    LITERATURE_REVIEW_REPORT_FILE,
)
LITERATURE_REVIEW_STATUSES = {
    "success",
    "partial_completion",
    "insufficient_evidence",
}

_ROLE_LABELS = {
    "foundation_mechanism": "Foundational mechanisms",
    "methods_monitoring": "Methods and monitoring",
    "regional_context": "Regional and applied evidence",
    "conflict_boundary": "Conflicts and boundary conditions",
    "core_question_evidence": "Other scoped evidence",
}
_ROLE_ORDER = tuple(_ROLE_LABELS)
_ROLE_MARKERS = {
    "foundation_mechanism": (
        "mechanism",
        "pathway",
        "physiological",
        "causal process",
        "driver",
        "机制",
        "路径",
        "生理",
        "驱动",
    ),
    "methods_monitoring": (
        "long-term monitoring",
        "long term monitoring",
        "time series",
        "remote sensing",
        "satellite",
        "field survey",
        "experiment",
        "modelling",
        "modeling",
        "长期监测",
        "时间序列",
        "遥感",
        "卫星",
        "现场调查",
        "实验",
        "模型",
    ),
    "conflict_boundary": (
        "no effect",
        "null result",
        "not significant",
        "non-significant",
        "contrary",
        "contradict",
        "boundary condition",
        "limited to",
        "does not",
        "无显著",
        "无影响",
        "相反",
        "边界条件",
    ),
}
_METHOD_MARKERS = {
    "long-term monitoring": ("long-term monitoring", "long term monitoring", "长期监测"),
    "time series": ("time series", "时间序列"),
    "remote sensing": ("remote sensing", "遥感"),
    "satellite observation": ("satellite", "卫星"),
    "field survey": ("field survey", "field surveys", "现场调查"),
    "experiment": ("experiment", "experimental", "实验"),
    "modeling": ("modelling", "modeling", "simulation model", "模型"),
}
_KNOWN_REGION_MARKERS = (
    "great barrier reef",
    "tropical pacific",
    "western pacific",
    "eastern pacific",
    "north atlantic",
    "south atlantic",
    "indian ocean",
    "southern ocean",
    "arctic ocean",
    "mediterranean",
    "caribbean",
    "south china sea",
    "coral sea",
    "大堡礁",
    "热带太平洋",
    "西太平洋",
    "东太平洋",
    "北大西洋",
    "南大西洋",
    "印度洋",
    "南大洋",
    "北冰洋",
    "地中海",
    "加勒比海",
    "南海",
    "珊瑚海",
)


class LiteratureReviewError(ValueError):
    pass


def build_literature_review(
    workspace_store: WorkspaceStore,
    workspace_id: str,
    *,
    branch_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Build deterministic review artifacts from an existing retrieved Workspace."""
    workspace_dir = workspace_store.workspace_dir(workspace_id)
    target_names = (
        REVIEW_PLAN_FILE,
        PAPER_MAP_FILE,
        EVIDENCE_MATRIX_FILE,
        LITERATURE_REVIEW_REPORT_FILE,
    )
    existing = [name for name in target_names if (workspace_dir / name).exists()]
    if existing:
        raise LiteratureReviewError(
            "Refusing to overwrite existing literature-review artifacts: "
            + ", ".join(existing)
        )

    package = assemble_literature_review(
        workspace_store, workspace_id, branch_id=branch_id
    )
    report = render_literature_review_report(package)
    validate_literature_review_package(package, report=report)

    temporary = workspace_dir / f".og203-{uuid4().hex}.tmp"
    temporary.mkdir(parents=False, exist_ok=False)
    try:
        _write_json(temporary / REVIEW_PLAN_FILE, package["review_plan"])
        _write_json(temporary / PAPER_MAP_FILE, package["paper_map"])
        _write_json(temporary / EVIDENCE_MATRIX_FILE, package["evidence_matrix"])
        (temporary / LITERATURE_REVIEW_REPORT_FILE).write_text(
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
            "literature_review_plan": REVIEW_PLAN_FILE,
            "literature_paper_map": PAPER_MAP_FILE,
            "literature_evidence_matrix": EVIDENCE_MATRIX_FILE,
            "literature_review_report": LITERATURE_REVIEW_REPORT_FILE,
        },
    )
    workspace_store.append_event(
        workspace_id,
        "literature_review_built",
        {
            "branch_id": package["review_plan"]["branch_id"],
            "status": package["review_plan"]["status"],
            "document_count": package["paper_map"]["counts"]["documents"],
            "files": list(LITERATURE_REVIEW_FILES),
        },
    )
    return package


def assemble_literature_review(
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
    cards = _build_paper_cards(records, pinned=pinned, scope=plan.get("scope") or {})
    groups = _build_groups(cards)
    missing_roles = [
        role
        for role in ("foundation_mechanism", "methods_monitoring", "regional_context")
        if not any(role in card["roles"] for card in cards)
    ]
    if len(cards) < 2:
        status = "insufficient_evidence"
    elif missing_roles or source_failures:
        status = "partial_completion"
    else:
        status = "success"

    review_plan = _build_review_plan(
        workspace,
        plan,
        coverage,
        selected_branch=selected_branch,
        selected_runs=selected_runs,
        status=status,
        source_failures=source_failures,
        missing_roles=missing_roles,
    )
    paper_map = {
        "schema_version": LITERATURE_REVIEW_SCHEMA_VERSION,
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
        "groups": groups,
        "documents": cards,
        "reading_path": [
            group["group_id"]
            for role in _ROLE_ORDER
            for group in groups
            if group["role"] == role
        ],
        "unknown_fields": [
            {"evidence_id": card["evidence_id"], "fields": card["unknown_fields"]}
            for card in cards
            if card["unknown_fields"]
        ],
    }
    evidence_matrix = _build_evidence_matrix(
        workspace_id,
        selected_branch,
        status,
        cards,
        coverage,
        missing_roles,
    )
    package = {
        "review_plan": review_plan,
        "paper_map": paper_map,
        "evidence_matrix": evidence_matrix,
        "coverage": deepcopy(coverage),
    }
    validate_literature_review_package(package)
    return package


def validate_literature_review_package(
    package: Any, *, report: Optional[str] = None
) -> None:
    if not isinstance(package, Mapping):
        raise LiteratureReviewError("Literature-review package must be an object.")
    required = {"review_plan", "paper_map", "evidence_matrix", "coverage"}
    missing = required - set(package)
    if missing:
        raise LiteratureReviewError(
            "Literature-review package is missing: " + ", ".join(sorted(missing))
        )
    review_plan = _mapping(package["review_plan"])
    paper_map = _mapping(package["paper_map"])
    matrix = _mapping(package["evidence_matrix"])
    for name, value in (
        ("review plan", review_plan),
        ("paper map", paper_map),
        ("evidence matrix", matrix),
    ):
        if value.get("schema_version") != LITERATURE_REVIEW_SCHEMA_VERSION:
            raise LiteratureReviewError(f"Unsupported {name} schema version.")
        if value.get("skill_id") != LITERATURE_REVIEW_SKILL_ID:
            raise LiteratureReviewError(f"Invalid {name} Skill ID.")
        if value.get("status") not in LITERATURE_REVIEW_STATUSES:
            raise LiteratureReviewError(f"Invalid {name} status.")
    if len({review_plan["status"], paper_map["status"], matrix["status"]}) != 1:
        raise LiteratureReviewError("Literature-review artifact statuses do not match.")
    documents = paper_map.get("documents")
    rows = matrix.get("rows")
    if not isinstance(documents, list) or not isinstance(rows, list):
        raise LiteratureReviewError("Paper-map documents and matrix rows must be arrays.")
    identifiers = [card.get("evidence_id") for card in documents if isinstance(card, Mapping)]
    if len(identifiers) != len(documents) or len(identifiers) != len(set(identifiers)):
        raise LiteratureReviewError("Paper-map evidence IDs must be present and unique.")
    if paper_map.get("counts", {}).get("documents") != len(documents):
        raise LiteratureReviewError("Paper-map document count does not match documents.")
    if {row.get("evidence_id") for row in rows if isinstance(row, Mapping)} != set(identifiers):
        raise LiteratureReviewError("Evidence-matrix rows do not match paper-map IDs.")
    group_ids = {group.get("group_id") for group in paper_map.get("groups", [])}
    if not set(paper_map.get("reading_path", [])) <= group_ids:
        raise LiteratureReviewError("Reading path references a missing group.")
    for group in paper_map.get("groups", []):
        if not set(group.get("member_evidence_ids", [])) <= set(identifiers):
            raise LiteratureReviewError("Paper group references a missing evidence ID.")
    if report is not None:
        cited = set(re.findall(r"\[(LR\d+)\]", report))
        if not cited <= set(identifiers):
            raise LiteratureReviewError("Report references an unknown evidence ID.")


def render_literature_review_report(package: Mapping[str, Any]) -> str:
    validate_literature_review_package(package)
    plan = package["review_plan"]
    paper_map = package["paper_map"]
    matrix = package["evidence_matrix"]
    coverage = package["coverage"]
    lines = [
        "# Ocean Literature Review Package",
        "",
        f"- Question: {plan['question']}",
        f"- Status: {plan['status']}",
        f"- Workspace: `{plan['workspace_id']}`",
        f"- Branch: `{plan['branch_id']}`",
        f"- Depth: {plan['depth']}",
        f"- Requests used/budget: {plan['request_budget']['used_requests']}/{plan['request_budget']['max_requests']}",
        f"- Documents/sections: {paper_map['counts']['documents']}/{paper_map['counts']['sections']}",
        "",
        "## Topic and role map",
        "",
    ]
    if not paper_map["groups"]:
        lines.append("No paper group could be formed from the returned evidence.")
    for group in paper_map["groups"]:
        members = ", ".join(f"[{value}]" for value in group["member_evidence_ids"])
        lines.extend(
            [
                f"### {group['label']}",
                "",
                f"{group['rationale']} Members: {members}.",
                "",
            ]
        )

    lines.extend(["## Paper map", ""])
    for card in paper_map["documents"]:
        lines.extend(
            [
                f"### [{card['evidence_id']}] {card['title']}",
                "",
                f"- Publication year: {card['publication_year'] or 'unknown'}",
                f"- Roles: {', '.join(card['roles'])}",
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
    if paper_map["reading_path"]:
        groups = {group["group_id"]: group for group in paper_map["groups"]}
        for index, group_id in enumerate(paper_map["reading_path"], start=1):
            group = groups[group_id]
            members = ", ".join(f"[{value}]" for value in group["member_evidence_ids"])
            lines.append(f"{index}. {group['label']}: {members}")
    else:
        lines.append("No reading path is available because no paper group was formed.")

    lines.extend(["", "## Evidence and coverage gaps", ""])
    for item in matrix["unfilled_dimensions"]:
        affected = ", ".join(f"[{value}]" for value in item["evidence_ids"])
        suffix = f" Affected evidence: {affected}." if affected else ""
        lines.append(f"- **{item['dimension']}**: {item['reason']}{suffix}")
    for cell in coverage.get("cells", []):
        if isinstance(cell, Mapping) and cell.get("status") != "covered":
            lines.append(
                f"- **coverage cell {cell.get('cell_id')}**: "
                f"{cell.get('label')} remains {cell.get('status')}."
            )
    if not matrix["unfilled_dimensions"] and all(
        not isinstance(cell, Mapping) or cell.get("status") == "covered"
        for cell in coverage.get("cells", [])
    ):
        lines.append("- No configured coverage gap was detected.")

    lines.extend(
        [
            "",
            "## Provenance and limits",
            "",
            "This package was assembled deterministically from the saved OceanGraph paper sections in the selected Workspace branch. Group membership uses explicit terms in returned titles, snippets, keywords, and declared scope. Unknown method, region, and study-period fields remain unknown. The package is a coverage-aware reading brief, not a systematic review, corpus-wide recall estimate, consensus assessment, causal conclusion, or meta-analysis.",
            "",
        ]
    )
    return "\n".join(lines)


def _collect_paper_records(
    selected_runs: Sequence[Mapping[str, Any]], rejected: set[str]
) -> Tuple[
    Dict[str, Dict[str, Dict[str, Any]]], List[Dict[str, str]], int
]:
    records: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    failures: List[Dict[str, str]] = []
    rejected_count = 0
    for run in selected_runs:
        run_id = str(run.get("run_id") or "")
        run_status = str(run.get("status") or "unknown")
        if run_status not in {"success", "partial"}:
            failures.append({"run_id": run_id, "status": run_status})
        run_dir = Path(str(run.get("run_dir") or ""))
        evidence_path = run_dir / "evidence.json"
        if not evidence_path.exists():
            raise LiteratureReviewError(f"Run evidence artifact not found: {evidence_path}")
        evidence = _read_required_json(evidence_path, "run evidence")
        items = evidence.get("items")
        if not isinstance(items, list):
            raise LiteratureReviewError(f"Run evidence items must be an array: {run_id}")
        for item in items:
            if not isinstance(item, Mapping) or item.get("source") != "paper_wiki":
                continue
            section_id = stable_evidence_id(item)
            if section_id in rejected:
                rejected_count += 1
                continue
            document_id = stable_document_id(item)
            current = records[document_id].get(section_id)
            occurrence = {"run_id": run_id, "rank": item.get("rank")}
            if current is None:
                records[document_id][section_id] = {
                    "item": deepcopy(dict(item)),
                    "occurrences": [occurrence],
                }
            else:
                if occurrence not in current["occurrences"]:
                    current["occurrences"].append(occurrence)
                if _score(item) > _score(current["item"]):
                    current["item"] = deepcopy(dict(item))
    return records, failures, rejected_count


def _build_paper_cards(
    records: Mapping[str, Mapping[str, Mapping[str, Any]]],
    *,
    pinned: set[str],
    scope: Mapping[str, Any],
) -> List[Dict[str, Any]]:
    prepared = []
    scope_regions = _scope_regions(scope)
    for document_id, section_records in records.items():
        sections = list(section_records.items())
        sections.sort(
            key=lambda value: (-_score(value[1]["item"]), value[0])
        )
        representative = sections[0][1]["item"]
        text = " ".join(_searchable_text(value[1]["item"]) for value in sections)
        role_matches = {
            role: _matched_markers(text, markers)
            for role, markers in _ROLE_MARKERS.items()
        }
        regions = _matched_markers(
            text, tuple(_deduplicate((*scope_regions, *_KNOWN_REGION_MARKERS)))
        )
        if regions:
            role_matches["regional_context"] = regions
        roles = [role for role in _ROLE_ORDER if role_matches.get(role)]
        if not roles:
            roles = ["core_question_evidence"]
            role_matches["core_question_evidence"] = ["scoped retrieval result"]
        methods = [
            label
            for label, markers in _METHOD_MARKERS.items()
            if _matched_markers(text, markers)
        ]
        paper = _mapping(representative.get("paper"))
        publication = _mapping(paper.get("publication"))
        study_period = _mapping(paper.get("study_period"))
        raw = _mapping(representative.get("raw"))
        raw_paper = _mapping(raw.get("paper"))
        section_ids = [section_id for section_id, _ in sections]
        source_run_ids = _deduplicate(
            occurrence["run_id"]
            for _, record in sections
            for occurrence in record["occurrences"]
        )
        snippets = _deduplicate(
            _compact(str(record["item"].get("summary") or ""))
            for _, record in sections
        )[:4]
        year = _integer_or_none(publication.get("year") or raw_paper.get("year"))
        raw_paper_id = str(paper.get("paper_id") or raw_paper.get("id") or "")
        unknown_fields = []
        if not methods:
            unknown_fields.append("methods")
        if not regions:
            unknown_fields.append("regions")
        if not study_period:
            unknown_fields.append("study_period")
        if year is None:
            unknown_fields.append("publication_year")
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
                "publisher": str(paper.get("publisher") or ""),
                "url": _url_value(representative.get("url")),
                "score": _score(representative),
                "raw_paper_id": raw_paper_id,
                "section_count": len(sections),
                "section_evidence_ids": section_ids,
                "source_run_ids": source_run_ids,
                "snippets": snippets,
                "roles": roles,
                "methods": methods,
                "regions": regions,
                "study_period": {
                    key: study_period[key]
                    for key in ("start_year", "end_year")
                    if study_period.get(key) is not None
                },
                "support_type": (
                    "explicit_conflict_signal"
                    if "conflict_boundary" in roles
                    else "returned_relevant_section"
                ),
                "membership_rationale": [
                    {"role": role, "matched_terms": role_matches[role]}
                    for role in roles
                ],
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


def _build_groups(cards: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    groups = []
    for index, role in enumerate(_ROLE_ORDER, start=1):
        members = [card["evidence_id"] for card in cards if role in card["roles"]]
        if not members:
            continue
        groups.append(
            {
                "group_id": f"GROUP-{index:02d}",
                "role": role,
                "label": _ROLE_LABELS[role],
                "member_evidence_ids": members,
                "rationale": (
                    "Membership requires an explicit matched term recorded on each paper card."
                    if role != "core_question_evidence"
                    else "These returned papers match the scoped search but no specialized role marker."
                ),
            }
        )
    return groups


def _build_review_plan(
    workspace: Mapping[str, Any],
    plan: Mapping[str, Any],
    coverage: Mapping[str, Any],
    *,
    selected_branch: str,
    selected_runs: Sequence[Mapping[str, Any]],
    status: str,
    source_failures: Sequence[Mapping[str, str]],
    missing_roles: Sequence[str],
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
        "schema_version": LITERATURE_REVIEW_SCHEMA_VERSION,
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
        "stop_reason": coverage.get("stop_reason"),
        "source_failures": [deepcopy(dict(item)) for item in source_failures],
        "missing_required_roles": list(missing_roles),
        "generation": {
            "mode": "deterministic-v1",
            "client_model_calls": 0,
            "network_requests": 0,
        },
    }


def _build_evidence_matrix(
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
            "roles": list(card["roles"]),
            "methods": list(card["methods"]),
            "regions": list(card["regions"]),
            "publication_year": card["publication_year"],
            "study_period": deepcopy(card["study_period"]),
            "support_type": card["support_type"],
        }
        for card in cards
    ]
    unfilled = []
    for field in ("methods", "regions", "study_period"):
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
                    "reason": f"No explicit {field.replace('_', ' ')} metadata or marker was returned for these papers.",
                }
            )
    if missing_roles:
        unfilled.append(
            {
                "dimension": "research_roles",
                "evidence_ids": [],
                "reason": "No returned paper filled: "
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
        "schema_version": LITERATURE_REVIEW_SCHEMA_VERSION,
        "skill_id": LITERATURE_REVIEW_SKILL_ID,
        "status": status,
        "workspace_id": workspace_id,
        "branch_id": branch_id,
        "columns": [
            "roles",
            "methods",
            "regions",
            "publication_year",
            "study_period",
            "support_type",
        ],
        "rows": rows,
        "unfilled_dimensions": unfilled,
        "unfilled_coverage_cell_ids": unfilled_cells,
    }


def _branch_lineage(
    workspace: Mapping[str, Any], branch_id: str
) -> List[Mapping[str, Any]]:
    runs = {
        str(run["run_id"]): run
        for run in workspace.get("runs", [])
        if isinstance(run, Mapping) and run.get("run_id")
    }
    head = workspace["branches"][branch_id].get("head_run_id")
    lineage = []
    seen = set()
    current = str(head) if head else ""
    while current:
        if current in seen:
            raise LiteratureReviewError(f"Run lineage contains a cycle at: {current}")
        seen.add(current)
        if current not in runs:
            raise LiteratureReviewError(
                f"Run lineage references a missing run: {current}"
            )
        run = runs[current]
        lineage.append(run)
        current = str(run.get("parent_run_id") or "")
    lineage.reverse()
    return lineage


def _action_pass_type(
    action: Mapping[str, Any], cells: Mapping[str, Mapping[str, Any]]
) -> str:
    kinds = {
        str(cells[cell_id].get("kind") or "")
        for cell_id in action.get("coverage_cell_ids", [])
        if cell_id in cells
    }
    if "core_relation" in kinds:
        return "precision"
    if "conflict" in kinds:
        return "conflict"
    return "coverage"


def _scope_regions(scope: Mapping[str, Any]) -> List[str]:
    values = []
    hard = _mapping(scope.get("hard_constraints"))
    for source in (scope, hard):
        for key in ("region", "regions", "location", "locations", "area"):
            value = source.get(key)
            if isinstance(value, (list, tuple)):
                values.extend(str(item).strip() for item in value if str(item).strip())
            elif value not in (None, ""):
                values.append(str(value).strip())
    return _deduplicate(values)


def _searchable_text(item: Mapping[str, Any]) -> str:
    values = [
        str(item.get("title") or ""),
        str(item.get("summary") or ""),
        " ".join(str(value) for value in item.get("keywords", []) if value),
    ]
    raw = item.get("raw")
    if isinstance(raw, Mapping):
        values.append(json.dumps(raw, ensure_ascii=False, sort_keys=True))
    return " ".join(values)


def _matched_markers(text: str, markers: Iterable[str]) -> List[str]:
    folded = text.casefold()
    return _deduplicate(marker for marker in markers if marker.casefold() in folded)


def _read_required_json(path: Path, label: str) -> Dict[str, Any]:
    if not path.exists():
        raise LiteratureReviewError(f"Required {label} artifact not found: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise LiteratureReviewError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise LiteratureReviewError(f"Expected JSON object in {path}.")
    return value


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _score(item: Mapping[str, Any]) -> float:
    try:
        return float(item.get("score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _integer_or_none(value: Any) -> Optional[int]:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _compact(value: str, limit: int = 500) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _url_value(value: Any) -> str:
    value = str(value or "").strip()
    if value.startswith(("http://", "https://")):
        return value
    if value.lower().startswith("doi:"):
        return "https://doi.org/" + value[4:].strip()
    if value.startswith("10.") and "/" in value:
        return "https://doi.org/" + value
    return ""


def _deduplicate(values: Iterable[Any]) -> List[str]:
    result = []
    seen = set()
    for value in values:
        text = str(value or "").strip()
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return result
