from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


RESOURCE_SCHEMA_VERSION = "1.0"

SECTION_SPECS: Dict[str, Dict[str, Any]] = {
    "evidence": {
        "prefix": "E-",
        "kind": "evidence",
        "required": ("evidence_type", "source", "title", "summary"),
    },
    "entities": {
        "prefix": "N-",
        "kind": "entity",
        "required": ("entity_type", "label"),
    },
    "relations": {
        "prefix": "R-",
        "kind": "relation",
        "required": ("source_id", "target_id", "relation_type", "relation_origin"),
    },
    "claims": {
        "prefix": "C-",
        "kind": "claim",
        "required": ("statement", "claim_type", "evidence_ids"),
    },
    "datasets": {
        "prefix": "D-",
        "kind": "dataset",
        "required": ("name", "version", "variables"),
    },
    "observations": {
        "prefix": "O-",
        "kind": "observation",
        "required": ("dataset_id", "variable"),
    },
    "analyses": {
        "prefix": "A-",
        "kind": "analysis",
        "required": ("method", "result", "claim_ids", "dataset_ids", "observation_ids"),
    },
}

TOP_LEVEL_REQUIRED = (
    "schema_version",
    "resource_id",
    "question",
    "created_at",
    "provenance",
    *SECTION_SPECS.keys(),
)

PROVENANCE_REQUIRED = ("source_type", "source_id", "created_at")
RELATION_ORIGINS = {"extracted", "curated", "computed", "inferred"}
CLAIM_TYPES = {"quoted", "normalized", "synthesized"}


@dataclass(frozen=True)
class ValidationIssue:
    path: str
    code: str
    message: str

    def to_dict(self) -> Dict[str, str]:
        return asdict(self)


class ResourceValidationError(ValueError):
    def __init__(self, issues: Sequence[ValidationIssue]):
        self.issues = list(issues)
        summary = "; ".join(
            f"{issue.path}: {issue.message}" for issue in self.issues[:5]
        )
        if len(self.issues) > 5:
            summary += f"; and {len(self.issues) - 5} more issue(s)"
        super().__init__(f"Research resource validation failed: {summary}")


def validate_resource(resource: Any) -> None:
    issues = collect_validation_issues(resource)
    if issues:
        raise ResourceValidationError(issues)


def collect_validation_issues(resource: Any) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    if not isinstance(resource, dict):
        return [
            ValidationIssue(
                path="$",
                code="type_error",
                message="Resource must be a JSON object.",
            )
        ]

    _require_fields(resource, TOP_LEVEL_REQUIRED, "$", issues)
    if resource.get("schema_version") != RESOURCE_SCHEMA_VERSION:
        issues.append(
            ValidationIssue(
                path="$.schema_version",
                code="unsupported_schema_version",
                message=f"Expected schema_version {RESOURCE_SCHEMA_VERSION!r}.",
            )
        )
    _validate_identifier(resource.get("resource_id"), "RES-", "$.resource_id", issues)
    _require_nonempty_string(resource.get("question"), "$.question", issues)
    _require_nonempty_string(resource.get("created_at"), "$.created_at", issues)
    _validate_provenance(resource.get("provenance"), "$.provenance", issues)

    records_by_section: Dict[str, List[Mapping[str, Any]]] = {}
    ids_by_section: Dict[str, set[str]] = {}
    global_ids: Dict[str, str] = {}

    for section, spec in SECTION_SPECS.items():
        value = resource.get(section)
        section_path = f"$.{section}"
        if not isinstance(value, list):
            issues.append(
                ValidationIssue(
                    path=section_path,
                    code="type_error",
                    message="Section must be an array.",
                )
            )
            records_by_section[section] = []
            ids_by_section[section] = set()
            continue
        valid_records: List[Mapping[str, Any]] = []
        section_ids: set[str] = set()
        for index, record in enumerate(value):
            path = f"{section_path}[{index}]"
            if not isinstance(record, dict):
                issues.append(
                    ValidationIssue(
                        path=path,
                        code="type_error",
                        message="Record must be an object.",
                    )
                )
                continue
            valid_records.append(record)
            _require_fields(
                record,
                ("id", "kind", "provenance", *spec["required"]),
                path,
                issues,
            )
            identifier = record.get("id")
            _validate_identifier(identifier, spec["prefix"], f"{path}.id", issues)
            if isinstance(identifier, str) and identifier:
                if identifier in global_ids:
                    issues.append(
                        ValidationIssue(
                            path=f"{path}.id",
                            code="duplicate_id",
                            message=(
                                f"ID {identifier!r} is already used at "
                                f"{global_ids[identifier]}."
                            ),
                        )
                    )
                else:
                    global_ids[identifier] = f"{path}.id"
                section_ids.add(identifier)
            if record.get("kind") != spec["kind"]:
                issues.append(
                    ValidationIssue(
                        path=f"{path}.kind",
                        code="invalid_kind",
                        message=f"Expected kind {spec['kind']!r}.",
                    )
                )
            _validate_provenance(record.get("provenance"), f"{path}.provenance", issues)
            _validate_section_record(section, record, path, issues)
        records_by_section[section] = valid_records
        ids_by_section[section] = section_ids

    _validate_references(records_by_section, ids_by_section, global_ids, issues)
    return issues


def migrate_evidence_v2(
    evidence: Mapping[str, Any],
    *,
    question: str,
    resource_id: Optional[str] = None,
    source_run_id: str = "",
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    if not isinstance(evidence, Mapping):
        raise ValueError("Evidence v2 payload must be an object.")
    if evidence.get("schema_version") != "2.0":
        raise ValueError("Expected OceanGraph evidence schema_version '2.0'.")
    items = evidence.get("items")
    if not isinstance(items, list):
        raise ValueError("Evidence v2 payload must contain an items array.")
    if not str(question).strip():
        raise ValueError("question must not be empty.")

    timestamp = created_at or _utc_now_iso()
    rid = resource_id or _resource_id(question, source_run_id)
    migrated: List[Dict[str, Any]] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, Mapping):
            raise ValueError(f"Evidence item {index} must be an object.")
        evidence_id = f"E-{index:04d}"
        raw_id = _v2_raw_id(item)
        record: Dict[str, Any] = {
            "id": evidence_id,
            "kind": "evidence",
            "evidence_type": str(item.get("type") or "unknown"),
            "source": str(item.get("source") or "unknown"),
            "title": str(item.get("title") or ""),
            "summary": str(item.get("summary") or ""),
            "score": _as_number(item.get("score")),
            "url": str(item.get("url") or ""),
            "keywords": _string_list(item.get("keywords")),
            "graph_path": item.get("graph_path")
            if isinstance(item.get("graph_path"), list)
            else [],
            "raw_id": raw_id,
            "raw": item.get("raw"),
            "time": _v2_time_semantics(item),
            "provenance": {
                "source_type": "oceangraph_evidence_v2",
                "source_id": raw_id or source_run_id or evidence_id,
                "source_run_id": source_run_id or None,
                "created_at": timestamp,
                "migration": "migrate_evidence_v2",
            },
        }
        migrated.append(record)

    resource: Dict[str, Any] = {
        "schema_version": RESOURCE_SCHEMA_VERSION,
        "resource_id": rid,
        "question": str(question).strip(),
        "created_at": timestamp,
        "provenance": {
            "source_type": "oceangraph_run",
            "source_id": source_run_id or "unrecorded-run",
            "created_at": timestamp,
            "migration": "migrate_evidence_v2",
        },
        "evidence": migrated,
        "entities": [],
        "relations": [],
        "claims": [],
        "datasets": [],
        "observations": [],
        "analyses": [],
    }
    validate_resource(resource)
    return resource


def _validate_section_record(
    section: str,
    record: Mapping[str, Any],
    path: str,
    issues: List[ValidationIssue],
) -> None:
    if section == "evidence":
        _require_nonempty_string(record.get("evidence_type"), f"{path}.evidence_type", issues)
        _require_nonempty_string(record.get("source"), f"{path}.source", issues)
        if not isinstance(record.get("title"), str):
            _type_issue(f"{path}.title", "string", issues)
        if not isinstance(record.get("summary"), str):
            _type_issue(f"{path}.summary", "string", issues)
    elif section == "entities":
        _require_nonempty_string(record.get("entity_type"), f"{path}.entity_type", issues)
        _require_nonempty_string(record.get("label"), f"{path}.label", issues)
    elif section == "relations":
        for key in ("source_id", "target_id", "relation_type"):
            _require_nonempty_string(record.get(key), f"{path}.{key}", issues)
        if record.get("relation_origin") not in RELATION_ORIGINS:
            issues.append(
                ValidationIssue(
                    path=f"{path}.relation_origin",
                    code="invalid_enum",
                    message=f"Expected one of {sorted(RELATION_ORIGINS)}.",
                )
            )
    elif section == "claims":
        _require_nonempty_string(record.get("statement"), f"{path}.statement", issues)
        if record.get("claim_type") not in CLAIM_TYPES:
            issues.append(
                ValidationIssue(
                    path=f"{path}.claim_type",
                    code="invalid_enum",
                    message=f"Expected one of {sorted(CLAIM_TYPES)}.",
                )
            )
        _require_string_list(record.get("evidence_ids"), f"{path}.evidence_ids", issues)
    elif section == "datasets":
        _require_nonempty_string(record.get("name"), f"{path}.name", issues)
        _require_nonempty_string(record.get("version"), f"{path}.version", issues)
        _require_string_list(record.get("variables"), f"{path}.variables", issues)
    elif section == "observations":
        _require_nonempty_string(record.get("dataset_id"), f"{path}.dataset_id", issues)
        _require_nonempty_string(record.get("variable"), f"{path}.variable", issues)
        if "value" not in record and "data_reference" not in record:
            issues.append(
                ValidationIssue(
                    path=path,
                    code="missing_field",
                    message="Observation requires value or data_reference.",
                )
            )
    elif section == "analyses":
        _require_nonempty_string(record.get("method"), f"{path}.method", issues)
        if not isinstance(record.get("result"), Mapping):
            _type_issue(f"{path}.result", "object", issues)
        for key in ("claim_ids", "dataset_ids", "observation_ids"):
            _require_string_list(record.get(key), f"{path}.{key}", issues)


def _validate_references(
    records: Mapping[str, Sequence[Mapping[str, Any]]],
    ids: Mapping[str, set[str]],
    global_ids: Mapping[str, str],
    issues: List[ValidationIssue],
) -> None:
    graph_node_ids = set(global_ids) - ids.get("relations", set())
    for index, relation in enumerate(records.get("relations", [])):
        for field_name in ("source_id", "target_id"):
            reference = relation.get(field_name)
            if isinstance(reference, str) and reference not in graph_node_ids:
                _dangling_reference(
                    f"$.relations[{index}].{field_name}", reference, issues
                )

    for index, claim in enumerate(records.get("claims", [])):
        _validate_reference_list(
            claim.get("evidence_ids"),
            ids.get("evidence", set()),
            f"$.claims[{index}].evidence_ids",
            issues,
        )
        for field_name in ("subject_id", "object_id"):
            reference = claim.get(field_name)
            if reference is not None and (
                not isinstance(reference, str)
                or reference not in ids.get("entities", set())
            ):
                _dangling_reference(
                    f"$.claims[{index}].{field_name}", str(reference), issues
                )

    for index, observation in enumerate(records.get("observations", [])):
        reference = observation.get("dataset_id")
        if isinstance(reference, str) and reference not in ids.get("datasets", set()):
            _dangling_reference(
                f"$.observations[{index}].dataset_id", reference, issues
            )

    for index, analysis in enumerate(records.get("analyses", [])):
        for field_name, section in (
            ("claim_ids", "claims"),
            ("dataset_ids", "datasets"),
            ("observation_ids", "observations"),
        ):
            _validate_reference_list(
                analysis.get(field_name),
                ids.get(section, set()),
                f"$.analyses[{index}].{field_name}",
                issues,
            )


def _validate_reference_list(
    references: Any,
    valid_ids: set[str],
    path: str,
    issues: List[ValidationIssue],
) -> None:
    if not isinstance(references, list):
        return
    for index, reference in enumerate(references):
        if isinstance(reference, str) and reference not in valid_ids:
            _dangling_reference(f"{path}[{index}]", reference, issues)


def _dangling_reference(
    path: str,
    reference: str,
    issues: List[ValidationIssue],
) -> None:
    issues.append(
        ValidationIssue(
            path=path,
            code="dangling_reference",
            message=f"Referenced ID does not exist: {reference!r}.",
        )
    )


def _validate_provenance(
    value: Any,
    path: str,
    issues: List[ValidationIssue],
) -> None:
    if not isinstance(value, Mapping):
        _type_issue(path, "object", issues)
        return
    _require_fields(value, PROVENANCE_REQUIRED, path, issues)
    for key in PROVENANCE_REQUIRED:
        _require_nonempty_string(value.get(key), f"{path}.{key}", issues)


def _require_fields(
    value: Mapping[str, Any],
    fields: Iterable[str],
    path: str,
    issues: List[ValidationIssue],
) -> None:
    for field_name in fields:
        if field_name not in value:
            issues.append(
                ValidationIssue(
                    path=f"{path}.{field_name}",
                    code="missing_field",
                    message="Required field is missing.",
                )
            )


def _validate_identifier(
    value: Any,
    prefix: str,
    path: str,
    issues: List[ValidationIssue],
) -> None:
    if not isinstance(value, str) or not value.strip():
        _type_issue(path, f"non-empty string beginning with {prefix!r}", issues)
        return
    if not value.startswith(prefix):
        issues.append(
            ValidationIssue(
                path=path,
                code="invalid_id_prefix",
                message=f"ID must begin with {prefix!r}.",
            )
        )


def _require_nonempty_string(
    value: Any,
    path: str,
    issues: List[ValidationIssue],
) -> None:
    if not isinstance(value, str) or not value.strip():
        _type_issue(path, "non-empty string", issues)


def _require_string_list(
    value: Any,
    path: str,
    issues: List[ValidationIssue],
) -> None:
    if not isinstance(value, list):
        _type_issue(path, "array of strings", issues)
        return
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            _type_issue(f"{path}[{index}]", "non-empty string", issues)


def _type_issue(path: str, expected: str, issues: List[ValidationIssue]) -> None:
    issues.append(
        ValidationIssue(
            path=path,
            code="type_error",
            message=f"Expected {expected}.",
        )
    )


def _v2_raw_id(item: Mapping[str, Any]) -> str:
    paper = item.get("paper") if isinstance(item.get("paper"), Mapping) else {}
    news = item.get("news") if isinstance(item.get("news"), Mapping) else {}
    raw = item.get("raw") if isinstance(item.get("raw"), Mapping) else {}
    return str(
        paper.get("section_id")
        or paper.get("paper_id")
        or news.get("article_id")
        or news.get("event_id")
        or raw.get("id")
        or ""
    )


def _v2_time_semantics(item: Mapping[str, Any]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    paper = item.get("paper") if isinstance(item.get("paper"), Mapping) else {}
    news = item.get("news") if isinstance(item.get("news"), Mapping) else {}
    publication = paper.get("publication")
    if isinstance(publication, Mapping) and publication.get("year") is not None:
        result["publication_time"] = {
            "year": publication.get("year"),
            "provenance": publication.get("provenance"),
        }
    study_period = paper.get("study_period")
    if isinstance(study_period, Mapping):
        result["study_period"] = dict(study_period)
    event_date = news.get("event_date")
    if isinstance(event_date, Mapping):
        result["event_time"] = dict(event_date)
    published_at = news.get("published_at")
    if isinstance(published_at, Mapping):
        result["news_publication_time"] = dict(published_at)
    return result


def _string_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _as_number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _resource_id(question: str, source_run_id: str) -> str:
    payload = f"{question.strip()}\n{source_run_id.strip()}".encode("utf-8")
    return "RES-" + hashlib.sha256(payload).hexdigest()[:12]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
