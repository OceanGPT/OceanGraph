from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from itertools import product
import json
from pathlib import Path
import re
from typing import Any, Dict, Mapping, Optional, Sequence

from .claim_ledger import ClaimLedger
from .dataset_catalog import load_catalog
from .workspace import WorkspaceStore


SCHEMA_VERSION = "1.0"
SKILL_ID = "ocean-research-gap-map"
GAP_MAP_FILE = "gap-map.json"
VIEW_FILE = "gap-map-view.json"
REPORT_FILE = "report-gap-map.md"
ALLOWED_DIMENSIONS = (
    "region",
    "time",
    "population_or_object",
    "stressor",
    "variable",
    "method",
)
CELL_STATUSES = {
    "covered",
    "sparse",
    "searched_no_result",
    "not_searched",
    "metadata_unknown",
}
MAX_CELLS = 500


class GapMapError(ValueError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def load_dimension_config(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GapMapError(f"Cannot read dimension config: {path}") from exc
    return validate_dimension_config(value)


def validate_dimension_config(value: Any) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        raise GapMapError("Dimension config must be an object.")
    allowed = {"schema_version", "dimensions", "covered_threshold"}
    if set(value) != allowed or value.get("schema_version") != SCHEMA_VERSION:
        raise GapMapError("Dimension config fields or schema_version are invalid.")
    dimensions = value.get("dimensions")
    if not isinstance(dimensions, list) or not 1 <= len(dimensions) <= 6:
        raise GapMapError("Dimension config requires one to six dimensions.")
    normalized = []
    seen = set()
    cells = 1
    for raw in dimensions:
        if not isinstance(raw, Mapping) or set(raw) != {"name", "values"}:
            raise GapMapError("Each dimension requires only name and values.")
        name = str(raw.get("name") or "")
        values = _unique_texts(raw.get("values") or [])
        if name not in ALLOWED_DIMENSIONS or name in seen or not values:
            raise GapMapError(f"Invalid or duplicate coverage dimension: {name!r}")
        if len(values) > 12 or "__unknown__" in values:
            raise GapMapError("Dimension values are invalid or exceed twelve values.")
        cells *= len(values)
        seen.add(name)
        normalized.append({"name": name, "values": values, "source": "user_config"})
    if cells > MAX_CELLS:
        raise GapMapError(f"Dimension grid exceeds the {MAX_CELLS}-cell ceiling.")
    threshold = value.get("covered_threshold")
    if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold < 1:
        raise GapMapError("covered_threshold must be a positive integer.")
    return {
        "schema_version": SCHEMA_VERSION,
        "dimensions": normalized,
        "covered_threshold": threshold,
    }


def infer_dimension_config(claims: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    dimensions = []
    for name in ALLOWED_DIMENSIONS:
        values = []
        for claim in claims:
            values.extend(_claim_dimension_values(claim, name))
        unique = _unique_texts(values)[:6]
        if unique:
            dimensions.append({"name": name, "values": unique, "source": "claim_inferred"})
    # Keep the inferred grid bounded and interpretable. Variables are retained first
    # because they can connect directly to the Dataset Catalog.
    priority = {"region": 0, "time": 1, "population_or_object": 2, "variable": 3, "stressor": 4, "method": 5}
    dimensions.sort(key=lambda item: priority[item["name"]])
    selected = []
    cell_count = 1
    for dimension in dimensions:
        next_count = cell_count * len(dimension["values"])
        if next_count <= 120 and len(selected) < 4:
            selected.append(dimension)
            cell_count = next_count
    if not selected:
        raise GapMapError(
            "No coverage dimensions can be inferred; provide a dimension config."
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "dimensions": selected,
        "covered_threshold": 2,
    }


def build_gap_map(
    *,
    store: WorkspaceStore,
    workspace_id: str,
    dimension_config: Optional[Mapping[str, Any]] = None,
    gap_map_id: Optional[str] = None,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    workspace = store.load(workspace_id)
    claims = [
        value
        for _, value in sorted(ClaimLedger(store).current_claims(workspace_id).items())
        if value.get("review_status") != "rejected"
    ]
    if not claims:
        raise GapMapError("Research Gap Map requires at least one accepted Claim.")
    if dimension_config is not None:
        # Public loaders return a normalized form with a provenance field. Strip
        # that derived field before validating again so the API is idempotent.
        raw_dimensions = [
            {"name": item.get("name"), "values": item.get("values")}
            for item in dimension_config.get("dimensions") or []
        ] if isinstance(dimension_config, Mapping) else []
        config = validate_dimension_config(
            {
                "schema_version": dimension_config.get("schema_version") if isinstance(dimension_config, Mapping) else None,
                "dimensions": raw_dimensions,
                "covered_threshold": dimension_config.get("covered_threshold") if isinstance(dimension_config, Mapping) else None,
            }
        )
    else:
        config = infer_dimension_config(claims)
    queries = store.read_queries(workspace_id)
    ledger = store.read_evidence_ledger(workspace_id)
    evidence = {
        key: value
        for key, value in (ledger.get("items") or {}).items()
        if value.get("state") != "rejected"
    }
    catalog = load_catalog()
    now = created_at or utc_now_iso()
    identity = {
        "workspace_id": workspace_id,
        "dimensions": config["dimensions"],
        "covered_threshold": config["covered_threshold"],
        "claims": [
            {"claim_id": value["claim_id"], "revision_id": value.get("revision_id")}
            for value in claims
        ],
        "evidence": [
            {
                "evidence_id": key,
                "state": value.get("state"),
                "run_ids": sorted(
                    str(item.get("run_id") or "")
                    for item in value.get("occurrences") or []
                    if item.get("run_id")
                ),
            }
            for key, value in sorted(evidence.items())
        ],
        "queries": [
            {
                "query_id": value.get("query_id"),
                "run_id": value.get("run_id"),
                "query": value.get("query"),
                "constraints": value.get("constraints") or {},
                "status": value.get("status"),
            }
            for value in queries
        ],
        "catalog_version": catalog["catalog_version"],
    }
    selected_id = gap_map_id or f"GAPMAP-{_digest(identity)[:20]}"
    run_to_evidence: Dict[str, set[str]] = {}
    for evidence_id, item in evidence.items():
        for occurrence in item.get("occurrences") or []:
            run_id = str(occurrence.get("run_id") or "")
            if run_id:
                run_to_evidence.setdefault(run_id, set()).add(evidence_id)
    cells = []
    names = [item["name"] for item in config["dimensions"]]
    value_lists = [item["values"] for item in config["dimensions"]]
    for values in product(*value_lists):
        coordinates = dict(zip(names, values))
        claim_ids = [
            claim["claim_id"]
            for claim in claims
            if _record_matches_claim(claim, coordinates)
        ]
        evidence_ids = sorted(
            {
                ref["evidence_id"]
                for claim in claims
                if claim["claim_id"] in claim_ids
                for ref in claim.get("source_refs") or []
                if ref.get("evidence_id") in evidence
            }
        )
        matched_queries = [q for q in queries if _query_matches(q, coordinates)]
        query_ids = sorted(str(q["query_id"]) for q in matched_queries)
        query_evidence = {
            evidence_id
            for query in matched_queries
            for evidence_id in run_to_evidence.get(str(query.get("run_id") or ""), set())
        }
        evidence_ids = sorted(set(evidence_ids) | query_evidence)
        status = _cell_status(
            claim_count=len(claim_ids),
            evidence_count=len(evidence_ids),
            searched=bool(matched_queries),
            threshold=config["covered_threshold"],
        )
        dataset_ids = _matching_datasets(coordinates, catalog)
        cells.append(
            _cell(
                coordinates=coordinates,
                status=status,
                claim_ids=claim_ids,
                evidence_ids=evidence_ids,
                query_ids=query_ids,
                dataset_ids=dataset_ids,
            )
        )
    unknown_records = _unknown_records(claims, names)
    for record in unknown_records:
        coordinates = {
            name: (
                record["known_coordinates"].get(name) or "__unknown__"
            )
            for name in names
        }
        claim = next(value for value in claims if value["claim_id"] == record["record_id"])
        evidence_ids = sorted(
            ref["evidence_id"]
            for ref in claim.get("source_refs") or []
            if ref.get("evidence_id") in evidence
        )
        cells.append(
            _cell(
                coordinates=coordinates,
                status="metadata_unknown",
                claim_ids=[claim["claim_id"]],
                evidence_ids=evidence_ids,
                query_ids=[],
                dataset_ids=[],
            )
        )
    cells = _deduplicate_cells(cells)
    candidate_gaps = []
    for cell in cells:
        if cell["status"] not in {"sparse", "searched_no_result"} or not cell["dataset_ids"]:
            continue
        adjacent_evidence = _adjacent_evidence_ids(cell, cells)
        candidate_gaps.append(
            {
                "cell_id": cell["cell_id"],
                "status": cell["status"],
                "gap_statement": _gap_statement(cell),
                "dimensions": deepcopy(cell["coordinates"]),
                "claim_ids": list(cell["claim_ids"]),
                "evidence_ids": adjacent_evidence,
                "dataset_ids": list(cell["dataset_ids"]),
                "reason": "dataset_available_but_research_coverage_limited",
            }
        )
    status_counts = {key: 0 for key in sorted(CELL_STATUSES)}
    for cell in cells:
        status_counts[cell["status"]] += 1
    limitations = [
        "Cell status describes this Workspace and configured search space, not the global literature.",
        "Dataset Catalog availability does not prove local files, quality, or exact spatiotemporal observations are available.",
    ]
    if dimension_config is None:
        limitations.append(
            "Dimensions were inferred from accepted Claims; unobserved alternatives are outside the denominator until explicitly configured."
        )
    artifact = {
        "schema_version": SCHEMA_VERSION,
        "gap_map_id": selected_id,
        "workspace_id": workspace_id,
        "status": "success" if cells else "insufficient_evidence",
        "dimensions": config["dimensions"],
        "covered_threshold": config["covered_threshold"],
        "cells": cells,
        "candidate_gaps": candidate_gaps,
        "unknown_records": unknown_records,
        "counts": {
            "claims": len(claims),
            "evidence": len(evidence),
            "queries": len(queries),
            "cells": len(cells),
            "candidate_gaps": len(candidate_gaps),
            "by_status": status_counts,
        },
        "source_scope": {
            "workspace_goal": str(workspace.get("goal") or ""),
            "catalog_id": catalog["catalog_id"],
            "catalog_version": catalog["catalog_version"],
            "query_matching": "normalized literal match over query text and explicit constraints",
            "claim_projection": "exact normalized value match against structured Claim fields",
            "deduplication": "stable Claim, Evidence, Query, Dataset, and cell IDs",
        },
        "limitations": limitations,
        "created_at": now,
    }
    validate_gap_map(artifact)
    return artifact


def build_gap_map_view(gap_map: Mapping[str, Any]) -> Dict[str, Any]:
    validate_gap_map(gap_map)
    records = []
    for cell in gap_map["cells"]:
        records.append(
            {
                "cell_id": cell["cell_id"],
                **cell["coordinates"],
                "status": cell["status"],
                "claim_count": len(cell["claim_ids"]),
                "evidence_count": len(cell["evidence_ids"]),
                "query_count": len(cell["query_ids"]),
                "dataset_count": len(cell["dataset_ids"]),
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "gap_map_id": gap_map["gap_map_id"],
        "workspace_id": gap_map["workspace_id"],
        "axes": [item["name"] for item in gap_map["dimensions"]],
        "legend": [
            {"status": "covered", "meaning": "evidence or Claim count meets the configured threshold"},
            {"status": "sparse", "meaning": "some mapped material exists below the threshold"},
            {"status": "searched_no_result", "meaning": "a matching query ran but returned no mapped evidence"},
            {"status": "not_searched", "meaning": "no matching Workspace query was recorded"},
            {"status": "metadata_unknown", "meaning": "a Claim cannot be projected because required metadata is missing"},
        ],
        "records": records,
        "created_at": gap_map["created_at"],
    }


def run_gap_map(
    *,
    store: WorkspaceStore,
    workspace_id: str,
    dimension_config: Optional[Mapping[str, Any]] = None,
    gap_map_id: Optional[str] = None,
    created_at: Optional[str] = None,
) -> tuple[Dict[str, Any], Dict[str, Any], Path]:
    artifact = build_gap_map(
        store=store,
        workspace_id=workspace_id,
        dimension_config=dimension_config,
        gap_map_id=gap_map_id,
        created_at=created_at,
    )
    view = build_gap_map_view(artifact)
    output = write_gap_map(store, workspace_id, artifact, view)
    return artifact, view, output


def validate_gap_map(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise GapMapError("Gap Map must be an object.")
    required = {
        "schema_version", "gap_map_id", "workspace_id", "status", "dimensions",
        "covered_threshold", "cells", "candidate_gaps", "unknown_records",
        "counts", "source_scope", "limitations", "created_at",
    }
    if set(value) != required or value.get("schema_version") != SCHEMA_VERSION:
        raise GapMapError("Gap Map shape or schema_version is invalid.")
    if value.get("status") not in {"success", "insufficient_evidence"}:
        raise GapMapError("Gap Map status is invalid.")
    ids = set()
    for cell in value.get("cells") or []:
        if cell.get("status") not in CELL_STATUSES or cell.get("cell_id") in ids:
            raise GapMapError("Gap Map cell status or identity is invalid.")
        expected = f"GAPCELL-{_digest(cell['coordinates'])[:20]}"
        if cell.get("cell_id") != expected:
            raise GapMapError("Gap Map cell ID is unstable.")
        ids.add(cell["cell_id"])


def write_gap_map(
    store: WorkspaceStore,
    workspace_id: str,
    artifact: Mapping[str, Any],
    view: Mapping[str, Any],
) -> Path:
    relative = Path("gap-maps") / str(artifact["gap_map_id"])
    output = store.workspace_dir(workspace_id) / relative
    if output.exists():
        raise GapMapError(f"Refusing to overwrite Gap Map: {artifact['gap_map_id']}")
    output.mkdir(parents=True, exist_ok=False)
    _write_json(output / GAP_MAP_FILE, artifact)
    _write_json(output / VIEW_FILE, view)
    (output / REPORT_FILE).write_text(render_report(artifact), encoding="utf-8")
    store.register_artifacts(
        workspace_id,
        {
            "latest_gap_map": str(relative / GAP_MAP_FILE),
            "latest_gap_map_view": str(relative / VIEW_FILE),
            "latest_gap_map_report": str(relative / REPORT_FILE),
        },
    )
    store.append_event(
        workspace_id,
        "research_gap_map_completed",
        {
            "gap_map_id": artifact["gap_map_id"],
            "status": artifact["status"],
            "cell_count": len(artifact["cells"]),
            "candidate_gap_count": len(artifact["candidate_gaps"]),
            "artifact_dir": str(relative),
        },
    )
    return output


def render_report(artifact: Mapping[str, Any]) -> str:
    counts = artifact["counts"]
    lines = [
        "# OceanGraph Research Gap Map",
        "",
        f"- Status: `{artifact['status']}`",
        f"- Dimensions: {', '.join(item['name'] for item in artifact['dimensions'])}",
        f"- Cells: {counts['cells']}",
        f"- Candidate gaps: {counts['candidate_gaps']}",
        f"- Queries inspected: {counts['queries']}",
        "- OceanGraph API requests: 0",
        "- Client model calls: 0",
        "",
        "## Coverage status",
        "",
    ]
    for status, count in counts["by_status"].items():
        lines.append(f"- `{status}`: {count}")
    lines.extend(["", "## Candidate gaps", ""])
    if artifact["candidate_gaps"]:
        for gap in artifact["candidate_gaps"]:
            lines.append(
                f"- `{gap['cell_id']}` ({gap['status']}): {gap['gap_statement']} "
                f"Datasets: {', '.join(gap['dataset_ids'])}."
            )
    else:
        lines.append("- None. Empty unsearched cells are follow-up search targets, not scientific gaps.")
    lines.extend(["", "## Limits", ""])
    lines.extend(f"- {value}" for value in artifact["limitations"])
    lines.append("")
    return "\n".join(lines)


def _cell(*, coordinates: Mapping[str, str], status: str, claim_ids: Sequence[str], evidence_ids: Sequence[str], query_ids: Sequence[str], dataset_ids: Sequence[str]) -> Dict[str, Any]:
    basis = {
        "covered": "mapped material meets the configured threshold",
        "sparse": "mapped material exists below the configured threshold",
        "searched_no_result": "at least one matching query ran without mapped evidence",
        "not_searched": "no matching query or mapped material was found",
        "metadata_unknown": "required Claim metadata is missing",
    }[status]
    follow_up = {
        "covered": "inspect evidence quality and conflicting Claims",
        "sparse": "run a targeted retrieval and inspect adjacent evidence",
        "searched_no_result": "broaden or reformulate the recorded query",
        "not_searched": "run a first targeted query before calling this a gap",
        "metadata_unknown": "complete structured Claim metadata before comparison",
    }[status]
    return {
        "cell_id": f"GAPCELL-{_digest(coordinates)[:20]}",
        "coordinates": deepcopy(dict(coordinates)),
        "status": status,
        "claim_ids": sorted(set(claim_ids)),
        "evidence_ids": sorted(set(evidence_ids)),
        "query_ids": sorted(set(query_ids)),
        "dataset_ids": sorted(set(dataset_ids)),
        "basis": basis,
        "follow_up": follow_up,
    }


def _cell_status(*, claim_count: int, evidence_count: int, searched: bool, threshold: int) -> str:
    if max(claim_count, evidence_count) >= threshold:
        return "covered"
    if claim_count or evidence_count:
        return "sparse"
    if searched:
        return "searched_no_result"
    return "not_searched"


def _claim_dimension_values(claim: Mapping[str, Any], name: str) -> list[str]:
    scope = claim.get("scope") if isinstance(claim.get("scope"), Mapping) else {}
    if name == "region": return _unique_texts([scope.get("region")])
    if name == "time": return _unique_texts([scope.get("time")])
    if name == "population_or_object": return _unique_texts([scope.get("population_or_object")])
    if name == "variable": return _unique_texts(scope.get("variables") or [])
    if name == "stressor": return _unique_texts([claim.get("subject"), *(scope.get("conditions") or [])])
    if name == "method": return _unique_texts([claim.get("modality")])
    return []


def _record_matches_claim(claim: Mapping[str, Any], coordinates: Mapping[str, str]) -> bool:
    return all(
        any(_equivalent(value, wanted) for value in _claim_dimension_values(claim, name))
        for name, wanted in coordinates.items()
    )


def _query_matches(query: Mapping[str, Any], coordinates: Mapping[str, str]) -> bool:
    searchable = " ".join(
        [str(query.get("query") or ""), json.dumps(query.get("constraints") or {}, ensure_ascii=False)]
    )
    normalized = _normalize(searchable)
    return all(_normalize(value) in normalized for value in coordinates.values())


def _matching_datasets(coordinates: Mapping[str, str], catalog: Mapping[str, Any]) -> list[str]:
    variable = coordinates.get("variable")
    if not variable or variable == "__unknown__":
        return []
    result = []
    for entry in catalog.get("entries") or []:
        names = []
        for item in entry.get("variables") or []:
            names.extend([item.get("canonical_name"), *(item.get("source_names") or []), *(item.get("aliases") or [])])
        if any(_equivalent(variable, name) for name in names if name):
            result.append(str(entry["dataset_id"]))
    return sorted(set(result))


def _unknown_records(claims: Sequence[Mapping[str, Any]], dimensions: Sequence[str]) -> list[Dict[str, Any]]:
    result = []
    for claim in claims:
        missing = [name for name in dimensions if not _claim_dimension_values(claim, name)]
        if not missing:
            continue
        known = {
            name: _claim_dimension_values(claim, name)[0]
            for name in dimensions
            if _claim_dimension_values(claim, name)
        }
        result.append({
            "record_type": "claim",
            "record_id": str(claim["claim_id"]),
            "missing_dimensions": missing,
            "known_coordinates": known,
        })
    return result


def _deduplicate_cells(cells: Sequence[Mapping[str, Any]]) -> list[Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}
    for raw in cells:
        cell = deepcopy(dict(raw))
        key = cell["cell_id"]
        if key not in result:
            result[key] = cell
            continue
        existing = result[key]
        for field in ("claim_ids", "evidence_ids", "query_ids", "dataset_ids"):
            existing[field] = sorted(set(existing[field]) | set(cell[field]))
        if cell["status"] == "metadata_unknown":
            existing["status"] = "metadata_unknown"
            existing["basis"] = cell["basis"]
            existing["follow_up"] = cell["follow_up"]
    return [result[key] for key in sorted(result)]


def _gap_statement(cell: Mapping[str, Any]) -> str:
    rendered = ", ".join(f"{key}={value}" for key, value in cell["coordinates"].items())
    return f"Coverage is {cell['status']} for {rendered} within this Workspace search space."


def _adjacent_evidence_ids(
    target: Mapping[str, Any], cells: Sequence[Mapping[str, Any]]
) -> list[str]:
    result = list(target.get("evidence_ids") or [])
    coordinates = target["coordinates"]
    ranked = []
    for cell in cells:
        if cell.get("cell_id") == target.get("cell_id"):
            continue
        shared = sum(
            cell.get("coordinates", {}).get(name) == value
            for name, value in coordinates.items()
        )
        if shared and cell.get("evidence_ids"):
            ranked.append((-shared, str(cell["cell_id"]), cell))
    for _, _, cell in sorted(ranked):
        result.extend(cell["evidence_ids"])
        result = _unique_texts(result)
        if len(result) >= 4:
            break
    return sorted(set(result))[:4]


def _unique_texts(values: Sequence[Any]) -> list[str]:
    result = []
    seen = set()
    for raw in values:
        value = str(raw or "").strip()
        key = _normalize(value)
        if value and key not in seen:
            result.append(value)
            seen.add(key)
    return result


def _equivalent(left: Any, right: Any) -> bool:
    return _normalize(left) == _normalize(right)


def _normalize(value: Any) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", str(value or "").lower()).strip()


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
