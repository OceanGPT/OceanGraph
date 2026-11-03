"""Conservative delivery checks; execution success is not research sufficiency.

These checks use saved evidence and existing assessments, never retrieval score.
They are not a substitute for reviewing original sources or scientific claims.
"""
from __future__ import annotations

from collections import Counter
import json
from importlib import resources
from pathlib import Path
import re
from typing import Any, Mapping
from urllib.parse import urlsplit
from .evidence_requirements import method_comparison

VERSION = "1.0"
_ROLE_SET = {"foundation_mechanism", "methods_monitoring", "regional_context"}
_AUTOMATIC_SKILLS = {"ocean-quick-evidence", "ocean-literature-review", "ocean-claim-verifier", "ocean-hypothesis-grounding"}


def acceptance_rules() -> dict:
    return json.loads(resources.files("oceangraph").joinpath("data/workflow/task-acceptance-1.0.json").read_text())


def source_quality(item: Mapping[str, Any]) -> dict:
    """Classify explicit metadata; source names such as paper_wiki are not proof."""
    title = str(item.get("title") or "")
    paper = item.get("paper") if isinstance(item.get("paper"), Mapping) else {}
    raw = item.get("raw") if isinstance(item.get("raw"), Mapping) else {}
    citation = str(item.get("doi_or_url") or item.get("url") or paper.get("paper_id") or "")
    raw_type = str(item.get("type") or raw.get("type") or "").lower()
    try:
        parts = urlsplit(citation)
        host = (parts.hostname or "").lower()
    except ValueError:
        parts = urlsplit("")
        host = ""
    citable = bool(parts.scheme in {"http", "https"} and host and not host.endswith(("example.test", "example.com", "example.org"))) or bool(re.match(r"(?:doi:)?10\.\d{4,9}/\S+", citation))
    provenance = item.get("provenance") or {}
    synthetic = provenance.get("provider") in {"fixture", "local-fixture"} or host.endswith(("example.test", "example.com", "example.org"))
    if "peer review" in title.lower() or raw_type in {"peer_review", "review_report"}:
        kind = "peer_review"
    elif "wikipedia.org" in host or raw_type in {"wiki", "wiki_section", "wiki_entity", "entity"}:
        kind = "reference"
    elif item.get("news") or raw_type in {"news", "news_article", "event_article"} or item.get("source") == "news_wiki":
        kind = "news"
    elif raw_type == "review_article" or re.search(r"\b(?:systematic|scoping|literature) review\b", title, re.I):
        kind = "review_article"
    elif raw_type in {"paper", "paper_section", "research_article", "article"} or host in {"openalex.org", "doi.org", "dx.doi.org", "pubmed.ncbi.nlm.nih.gov"}:
        kind = "research_article"
    else:
        kind = "unknown"
    return {"kind": kind, "citation": citation, "citable": citable,
            "synthetic": synthetic, "scientific": kind in {"research_article", "review_article"} and citable and not synthetic,
            "identity": str(item.get("document_id") or citation.split("#")[0] or title)}


def _load(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    return value if isinstance(value, dict) else {}


def assess_task(request: str, result: Mapping[str, Any], *, workspace_dir: Path | None = None) -> dict:
    skill = str(result.get("workflow_id") or "")
    skill = {"ocean-observation-validation": "ocean-data-validation"}.get(skill, skill)
    documents: dict[str, dict] = {}
    artifacts = {}
    for raw_path in result.get("artifacts") or []:
        path = Path(raw_path)
        if path.suffix == ".json" and path.is_file():
            artifacts[path.name] = _load(path)
    # Evidence explicitly attached to this result, not arbitrary other Workspace runs.
    for name, value in artifacts.items():
        rows = value.get("documents", []) if name.startswith(("paper-map", "prior-art-matrix")) else []
        if name == "claim-evidence-matrix.json":
            rows = value.get("items", [])
        elif name == "quick-evidence.json":
            rows = value.get("evidence", [])
        for row in rows:
            # Review cards preserve their own URL and explicit document type.
            item = dict(row)
            if isinstance(row.get("document_type"), str):
                item["type"] = row["document_type"]
            quality = source_quality(item)
            identity = quality["identity"]
            documents.setdefault(identity, quality)
    checks = []

    def check(name: str, passed: bool, detail: str):
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    scientific = {key for key, value in documents.items() if value["scientific"]}
    traceable = {key for key, value in documents.items() if value["citable"] and not value["synthetic"]}
    missing_input = result.get("status") in {"awaiting_input", "awaiting_approval", "ready"}
    supported = skill in acceptance_rules()["skills"]
    if skill == "ocean-quick-evidence":
        count_match = re.search(r"(?:找|find\s+)([一二三四五六七八九十]|\d+|three|two|one)", request, re.I)
        numbers = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "one": 1, "two": 2, "three": 3}
        token = count_match[1].lower() if count_match else "1"
        required = int(token) if token.isdigit() else numbers[token]
        paper_request = bool(re.search(r"论文|文献|papers?|literature", request, re.I))
        eligible = scientific if paper_request else traceable
        check("requested_document_count", len(eligible) >= required, f"Requested {required} distinct traceable {'scientific ' if paper_request else ''}documents; found {len(eligible)}.")
    elif skill == "ocean-literature-review":
        cards = next((value.get("documents", []) for name, value in artifacts.items() if name.startswith("paper-map")), [])
        roles = {assignment["role"] for card in cards for assignment in card.get("role_assignments", [])
                 if assignment.get("level") == "explicit_evidence" and source_quality(card)["scientific"]}
        required_roles = _ROLE_SET | ({"conflict_boundary"} if re.search(r"反例|反向|争议|反证|conflict|contrar", request, re.I) else set())
        check("scientific_sources", len(scientific) >= 2, f"At least two traceable scientific documents required; found {len(scientific)}.")
        check("review_role_coverage", required_roles <= roles, "Missing evidenced roles: " + (", ".join(sorted(required_roles - roles)) or "none"))
    elif skill == "ocean-claim-verifier":
        matrix = artifacts.get("claim-evidence-matrix.json", {})
        decisive = [row for row in matrix.get("items", []) if source_quality(row)["scientific"]
                    and row.get("assessment_status") == "assessed" and row.get("relation") in {"supports", "contradicts"}
                    and row.get("quote") and row["quote"] in row.get("text", "")]
        check("direct_quoted_scientific_evidence", bool(decisive), f"Found {len(decisive)} direct quoted scientific tests; background and scope qualifications do not suffice.")
        check("semantic_assessment_valid", bool(matrix.get("items")) and not matrix.get("invalid_assessments"), "Assessments must exist and pass evidence validation.")
    elif skill == "ocean-hypothesis-grounding":
        matrix = artifacts.get("prior-art-matrix.json", {})
        structure = artifacts.get("idea-structure.json", {}).get("structure", {})
        decisions = [(row, method_comparison(row, request, structure)) for row in matrix.get("documents", [])
                     if source_quality(row)["scientific"]]
        compared = [row for row, (passed, _) in decisions if passed]
        rejected = Counter(reason for _, (passed, reason) in decisions if not passed)
        check("scientific_sources", bool(scientific), f"Found {len(scientific)} traceable scientific sources; reference/unknown records cannot establish method precedents.")
        check("method_comparison", bool(compared), f"Found {len(compared)} specific method comparisons; excluded={dict(rejected)}. Shared prediction tasks alone do not establish shared methods. No novelty is inferred from missing results.")
        check("semantic_assessment_valid", bool(matrix.get("documents")) and not matrix.get("invalid_assessments"), "Comparisons must exist and pass evidence validation.")
    elif supported:
        required = acceptance_rules()["skills"][skill]["required_checks"]
        check("manual_acceptance", False, "Automatic acceptance is not implemented for this Skill in this phase. Review: " + ", ".join(required))
    failed = result.get("status") in {"failed", "blocked"}
    if failed:
        status = "execution_failed"
    elif missing_input:
        status = "needs_input"
    elif not supported:
        status = "not_evaluated"
    elif checks and all(item["passed"] for item in checks):
        status = "met"
    elif skill not in _AUTOMATIC_SKILLS:
        status = "needs_review"
    else:
        status = "needs_more_evidence"
    from .query_strategy import decompose_request
    return {"schema_version": VERSION, "skill_id": skill, "request": request, "question_plan": decompose_request(request),
            "execution_status": result.get("status"), "task_status": status,
            "evidence_status": "sufficient" if status == "met" else ("limited" if documents else "none"),
            "checks": checks, "unmet_checks": [item["check"] for item in checks if not item["passed"]],
            "source_counts": dict(Counter(value["kind"] for value in documents.values())),
            "scientific_documents": len(scientific), "traceable_documents": len(traceable),
            "sources": list(documents.values()),
            "boundary": "Automatic delivery checks are not independent verification of scientific truth."}


def save_acceptance(request: str, result: dict, output: Path, *, workspace_dir: Path | None = None) -> dict:
    assessment = assess_task(request, result, workspace_dir=workspace_dir)
    output.mkdir(parents=True, exist_ok=True)
    path = output / "task-acceptance.json"
    path.write_text(json.dumps(assessment, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = output / "report-task-acceptance.md"
    lines = ["# OceanGraph task acceptance", "", f"- Execution: {assessment['execution_status']}", f"- Task acceptance: {assessment['task_status']}", f"- Scientific documents: {assessment['scientific_documents']}", ""]
    lines += [f"- {'PASS' if item['passed'] else 'MISSING'} `{item['check']}`: {item['detail']}" for item in assessment["checks"]]
    lines += ["", assessment["boundary"], ""]
    report.write_text("\n".join(lines), encoding="utf-8")
    result.setdefault("summary", {})["task_acceptance"] = {"status": assessment["task_status"], "unmet_checks": assessment["unmet_checks"], "report": str(report), "assessment": str(path)}
    return assessment
