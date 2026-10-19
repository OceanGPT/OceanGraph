from __future__ import annotations

from datetime import date
from importlib import resources
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple


CATALOG_SCHEMA_VERSION = "1.0"
QUERY_SCHEMA_VERSION = "1.0"
CATALOG_RESOURCE = "data/catalog/dataset-catalog-1.0.json"
AVAILABILITY_STATES = {
    "discoverable",
    "metadata_cached",
    "partially_downloaded",
    "locally_available",
}
DATASET_TYPES = {"profile", "gridded_satellite"}
MATCH_STATUSES = {"full_match", "partial_match", "excluded"}
DIMENSION_STATUSES = {"full", "partial", "none", "not_requested"}
REGIONS: Dict[str, Tuple[float, float, float, float]] = {
    "global": (-180.0, -90.0, 180.0, 90.0),
    "north-pacific": (120.0, 0.0, -100.0, 66.0),
    "tropical-pacific": (120.0, -30.0, -70.0, 30.0),
    "south-pacific": (140.0, -66.0, -70.0, 0.0),
    "north-atlantic": (-100.0, 0.0, 20.0, 66.0),
    "tropical-atlantic": (-100.0, -30.0, 20.0, 30.0),
    "indian-ocean": (20.0, -60.0, 120.0, 30.0),
    "arctic": (-180.0, 66.0, 180.0, 90.0),
    "southern-ocean": (-180.0, -90.0, 180.0, -45.0),
}


class DatasetCatalogError(ValueError):
    pass


def load_catalog(path: Optional[Path] = None) -> Dict[str, Any]:
    if path is None:
        resource = resources.files("oceangraph").joinpath(CATALOG_RESOURCE)
        payload = json.loads(resource.read_text(encoding="utf-8"))
    else:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_catalog(payload)
    return payload


def validate_catalog(catalog: Any) -> None:
    if not isinstance(catalog, Mapping):
        raise DatasetCatalogError("Dataset catalog must be a JSON object.")
    _require_fields(
        catalog,
        ("schema_version", "catalog_id", "catalog_version", "checked_at", "entries"),
        "$",
    )
    if catalog["schema_version"] != CATALOG_SCHEMA_VERSION:
        raise DatasetCatalogError(
            f"Unsupported catalog schema_version {catalog['schema_version']!r}."
        )
    _nonempty(catalog["catalog_id"], "$.catalog_id")
    _nonempty(catalog["catalog_version"], "$.catalog_version")
    _parse_date(catalog["checked_at"], "$.checked_at")
    entries = catalog["entries"]
    if not isinstance(entries, list) or not entries:
        raise DatasetCatalogError("$.entries must be a non-empty array.")
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        path = f"$.entries[{index}]"
        if not isinstance(entry, Mapping):
            raise DatasetCatalogError(f"{path} must be an object.")
        _validate_entry(entry, path)
        dataset_id = str(entry["dataset_id"])
        if dataset_id in seen:
            raise DatasetCatalogError(f"Duplicate dataset_id {dataset_id!r}.")
        seen.add(dataset_id)


def list_datasets(catalog: Mapping[str, Any]) -> List[Dict[str, Any]]:
    validate_catalog(catalog)
    return [dict(entry) for entry in catalog["entries"]]


def get_dataset(catalog: Mapping[str, Any], dataset_id: str) -> Dict[str, Any]:
    validate_catalog(catalog)
    wanted = str(dataset_id).strip()
    for entry in catalog["entries"]:
        if entry["dataset_id"] == wanted:
            return dict(entry)
    raise DatasetCatalogError(f"Unknown dataset_id {wanted!r}.")


def query_catalog(
    catalog: Mapping[str, Any],
    *,
    variable: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    min_depth_m: Optional[float] = None,
    max_depth_m: Optional[float] = None,
    dataset_type: Optional[str] = None,
    availability: Optional[str] = None,
    region: Optional[str] = None,
    bbox: Optional[Sequence[float]] = None,
    include_excluded: bool = False,
) -> Dict[str, Any]:
    validate_catalog(catalog)
    query = _normalize_query(
        variable=variable,
        start_date=start_date,
        end_date=end_date,
        min_depth_m=min_depth_m,
        max_depth_m=max_depth_m,
        dataset_type=dataset_type,
        availability=availability,
        region=region,
        bbox=bbox,
    )
    candidates = [_assess_entry(entry, query) for entry in catalog["entries"]]
    candidates.sort(
        key=lambda item: (
            {"full_match": 0, "partial_match": 1, "excluded": 2}[item["match_status"]],
            item["dataset_id"],
        )
    )
    returned = [
        item for item in candidates if include_excluded or item["match_status"] != "excluded"
    ]
    counts = {status: 0 for status in sorted(MATCH_STATUSES)}
    for item in candidates:
        counts[item["match_status"]] += 1
    return {
        "schema_version": QUERY_SCHEMA_VERSION,
        "catalog_id": catalog["catalog_id"],
        "catalog_version": catalog["catalog_version"],
        "catalog_checked_at": catalog["checked_at"],
        "query": query,
        "counts": counts,
        "include_excluded": bool(include_excluded),
        "matches": returned,
    }


def render_data_dictionary(catalog: Mapping[str, Any]) -> str:
    validate_catalog(catalog)
    lines = [
        "# OceanGraph Dataset Catalog",
        "",
        f"- Catalog version: `{catalog['catalog_version']}`",
        f"- Metadata checked: `{catalog['checked_at']}`",
        f"- Entries: {len(catalog['entries'])}",
        "",
    ]
    for entry in catalog["entries"]:
        depth = entry["coverage"]["depth"]
        temporal = entry["coverage"]["temporal"]
        lines.extend(
            [
                f"## {entry['title']}",
                "",
                f"- Dataset ID: `{entry['dataset_id']}`",
                f"- Provider: {entry['provider']}",
                f"- Type: `{entry['dataset_type']}`",
                f"- Version: {entry['version']}",
                f"- Availability: `{entry['availability']['state']}`",
                f"- Time: {temporal['start']} to {temporal['end'] or 'present/ongoing'}",
                (
                    f"- Depth support: {depth['kind']} "
                    f"({depth['min_m']:g}–{depth['max_m']:g} m)"
                ),
                "- Variables:",
            ]
        )
        for variable in entry["variables"]:
            lines.append(
                f"  - `{variable['canonical_name']}` ({variable['units']}): "
                f"source names {', '.join(variable['source_names'])}"
            )
        lines.extend(
            [
                f"- Access: {entry['source_metadata']['landing_page']}",
                f"- Citation: {entry['citation']}",
                "- Important limitations:",
            ]
        )
        for limitation in entry["limitations"]:
            lines.append(f"  - {limitation}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _validate_entry(entry: Mapping[str, Any], path: str) -> None:
    required = (
        "dataset_id",
        "provider",
        "title",
        "dataset_type",
        "summary",
        "version",
        "status",
        "variables",
        "coordinate_system",
        "coverage",
        "resolution",
        "quality_control",
        "license",
        "citation",
        "access_methods",
        "availability",
        "source_metadata",
        "suitability",
        "limitations",
    )
    _require_fields(entry, required, path)
    dataset_id = _nonempty(entry["dataset_id"], f"{path}.dataset_id")
    if not re.fullmatch(r"DATASET-[A-Z0-9][A-Z0-9._-]*", dataset_id):
        raise DatasetCatalogError(f"{path}.dataset_id has an invalid format.")
    for name in ("provider", "title", "summary", "version", "status", "citation"):
        _nonempty(entry[name], f"{path}.{name}")
    if entry["dataset_type"] not in DATASET_TYPES:
        raise DatasetCatalogError(f"{path}.dataset_type is unsupported.")
    variables = entry["variables"]
    if not isinstance(variables, list) or not variables:
        raise DatasetCatalogError(f"{path}.variables must be a non-empty array.")
    names: set[str] = set()
    for index, variable in enumerate(variables):
        variable_path = f"{path}.variables[{index}]"
        _require_fields(
            variable,
            ("canonical_name", "source_names", "aliases", "units"),
            variable_path,
        )
        name = _nonempty(variable["canonical_name"], f"{variable_path}.canonical_name")
        if name in names:
            raise DatasetCatalogError(f"Duplicate variable {name!r} at {path}.")
        names.add(name)
        for field in ("source_names", "aliases"):
            values = variable[field]
            if not isinstance(values, list) or not all(
                isinstance(value, str) and value.strip() for value in values
            ):
                raise DatasetCatalogError(f"{variable_path}.{field} must contain strings.")
        _nonempty(variable["units"], f"{variable_path}.units")
    coverage = entry["coverage"]
    _require_fields(coverage, ("temporal", "spatial", "depth"), f"{path}.coverage")
    temporal = coverage["temporal"]
    _require_fields(temporal, ("start", "end", "ongoing"), f"{path}.coverage.temporal")
    _parse_date(temporal["start"], f"{path}.coverage.temporal.start")
    if temporal["end"] is not None:
        _parse_date(temporal["end"], f"{path}.coverage.temporal.end")
    if not isinstance(temporal["ongoing"], bool):
        raise DatasetCatalogError(f"{path}.coverage.temporal.ongoing must be boolean.")
    spatial = coverage["spatial"]
    _require_fields(
        spatial,
        ("global", "west", "south", "east", "north"),
        f"{path}.coverage.spatial",
    )
    if not isinstance(spatial["global"], bool):
        raise DatasetCatalogError(f"{path}.coverage.spatial.global must be boolean.")
    for name, lower, upper in (
        ("west", -180.0, 180.0),
        ("east", -180.0, 180.0),
        ("south", -90.0, 90.0),
        ("north", -90.0, 90.0),
    ):
        value = spatial[name]
        if not isinstance(value, (int, float)) or not lower <= float(value) <= upper:
            raise DatasetCatalogError(f"{path}.coverage.spatial.{name} is invalid.")
    depth = coverage["depth"]
    _require_fields(depth, ("kind", "min_m", "max_m"), f"{path}.coverage.depth")
    if depth["kind"] not in {"surface", "profile"}:
        raise DatasetCatalogError(f"{path}.coverage.depth.kind is unsupported.")
    if not all(isinstance(depth[name], (int, float)) for name in ("min_m", "max_m")):
        raise DatasetCatalogError(f"{path}.coverage.depth bounds must be numeric.")
    if float(depth["min_m"]) < 0 or float(depth["min_m"]) > float(depth["max_m"]):
        raise DatasetCatalogError(f"{path}.coverage.depth bounds are invalid.")
    availability = entry["availability"]
    _require_fields(availability, ("state", "checked_at"), f"{path}.availability")
    if availability["state"] not in AVAILABILITY_STATES:
        raise DatasetCatalogError(f"{path}.availability.state is unsupported.")
    _parse_date(availability["checked_at"], f"{path}.availability.checked_at")
    source = entry["source_metadata"]
    _require_fields(source, ("landing_page", "metadata_url", "checked_at"), f"{path}.source_metadata")
    for name in ("landing_page", "metadata_url"):
        value = _nonempty(source[name], f"{path}.source_metadata.{name}")
        if not value.startswith("https://"):
            raise DatasetCatalogError(f"{path}.source_metadata.{name} must use HTTPS.")
    _parse_date(source["checked_at"], f"{path}.source_metadata.checked_at")
    for name in ("access_methods", "suitability", "limitations"):
        if not isinstance(entry[name], list) or not entry[name]:
            raise DatasetCatalogError(f"{path}.{name} must be a non-empty array.")


def _normalize_query(
    *,
    variable: Optional[str],
    start_date: Optional[str],
    end_date: Optional[str],
    min_depth_m: Optional[float],
    max_depth_m: Optional[float],
    dataset_type: Optional[str],
    availability: Optional[str],
    region: Optional[str],
    bbox: Optional[Sequence[float]],
) -> Dict[str, Any]:
    start = _parse_date(start_date, "start_date") if start_date else None
    end = _parse_date(end_date, "end_date") if end_date else None
    if start and end and start > end:
        raise DatasetCatalogError("start_date must be on or before end_date.")
    if min_depth_m is not None and float(min_depth_m) < 0:
        raise DatasetCatalogError("min_depth_m must be non-negative.")
    if max_depth_m is not None and float(max_depth_m) < 0:
        raise DatasetCatalogError("max_depth_m must be non-negative.")
    if min_depth_m is not None and max_depth_m is not None and min_depth_m > max_depth_m:
        raise DatasetCatalogError("min_depth_m must not exceed max_depth_m.")
    if dataset_type is not None and dataset_type not in DATASET_TYPES:
        raise DatasetCatalogError(f"Unsupported dataset_type {dataset_type!r}.")
    if availability is not None and availability not in AVAILABILITY_STATES:
        raise DatasetCatalogError(f"Unsupported availability {availability!r}.")
    normalized_region = str(region).strip().lower() if region else None
    if normalized_region and normalized_region not in REGIONS:
        raise DatasetCatalogError(
            f"Unknown region {region!r}; choose from {', '.join(sorted(REGIONS))}."
        )
    if bbox is not None and normalized_region:
        raise DatasetCatalogError("Use either region or bbox, not both.")
    normalized_bbox: Optional[List[float]] = None
    if bbox is not None:
        if len(bbox) != 4:
            raise DatasetCatalogError("bbox must contain west south east north.")
        normalized_bbox = [float(value) for value in bbox]
        west, south, east, north = normalized_bbox
        if not (-180 <= west <= 180 and -180 <= east <= 180):
            raise DatasetCatalogError("bbox longitude must be between -180 and 180.")
        if not (-90 <= south <= north <= 90):
            raise DatasetCatalogError("bbox latitude bounds are invalid.")
    elif normalized_region:
        normalized_bbox = list(REGIONS[normalized_region])
    return {
        "variable": _normalize_token(variable) if variable else None,
        "start_date": start.isoformat() if start else None,
        "end_date": end.isoformat() if end else None,
        "min_depth_m": float(min_depth_m) if min_depth_m is not None else None,
        "max_depth_m": float(max_depth_m) if max_depth_m is not None else None,
        "dataset_type": dataset_type,
        "availability": availability,
        "region": normalized_region,
        "bbox": normalized_bbox,
    }


def _assess_entry(entry: Mapping[str, Any], query: Mapping[str, Any]) -> Dict[str, Any]:
    dimensions: Dict[str, str] = {}
    reasons: List[str] = []
    matched_variables: List[str] = []

    if query["variable"] is None:
        dimensions["variable"] = "not_requested"
    else:
        for variable in entry["variables"]:
            candidates = {
                _normalize_token(variable["canonical_name"]),
                *(_normalize_token(value) for value in variable["source_names"]),
                *(_normalize_token(value) for value in variable["aliases"]),
            }
            if query["variable"] in candidates:
                matched_variables.append(variable["canonical_name"])
        dimensions["variable"] = "full" if matched_variables else "none"
        if not matched_variables:
            reasons.append("Requested variable is not declared by this dataset entry.")

    if query["dataset_type"] is None:
        dimensions["dataset_type"] = "not_requested"
    elif query["dataset_type"] == entry["dataset_type"]:
        dimensions["dataset_type"] = "full"
    else:
        dimensions["dataset_type"] = "none"
        reasons.append("Dataset type does not match the requested type.")

    dimensions["temporal"] = _temporal_match(entry["coverage"]["temporal"], query)
    if dimensions["temporal"] == "none":
        reasons.append("Requested time range is outside the declared temporal coverage.")
    elif dimensions["temporal"] == "partial":
        reasons.append("Only part of the requested time range is covered.")

    dimensions["spatial"] = _spatial_match(entry["coverage"]["spatial"], query["bbox"])
    if dimensions["spatial"] == "none":
        reasons.append("Requested bounding box does not overlap the declared spatial coverage.")
    elif dimensions["spatial"] == "partial":
        reasons.append("Only part of the requested bounding box is covered.")

    dimensions["depth"] = _depth_match(entry["coverage"]["depth"], query)
    if dimensions["depth"] == "none":
        reasons.append("Requested depth range does not overlap this dataset's depth support.")
    elif dimensions["depth"] == "partial":
        reasons.append("Dataset covers only part of the requested depth range.")

    if query["availability"] is None:
        dimensions["availability"] = "not_requested"
    elif query["availability"] == entry["availability"]["state"]:
        dimensions["availability"] = "full"
    else:
        dimensions["availability"] = "none"
        reasons.append(
            f"Availability is {entry['availability']['state']}, not {query['availability']}."
        )

    requested = [value for value in dimensions.values() if value != "not_requested"]
    if any(value == "none" for value in requested):
        status = "excluded"
    elif any(value == "partial" for value in requested):
        status = "partial_match"
    else:
        status = "full_match"
    if status == "full_match":
        reasons.append("All requested dimensions are covered by the catalog metadata.")
    return {
        "dataset_id": entry["dataset_id"],
        "title": entry["title"],
        "provider": entry["provider"],
        "dataset_type": entry["dataset_type"],
        "availability": entry["availability"]["state"],
        "match_status": status,
        "matched_variables": matched_variables,
        "dimension_matches": dimensions,
        "reasons": reasons,
        "source_metadata_url": entry["source_metadata"]["metadata_url"],
    }


def _temporal_match(coverage: Mapping[str, Any], query: Mapping[str, Any]) -> str:
    if query["start_date"] is None and query["end_date"] is None:
        return "not_requested"
    requested_start = date.fromisoformat(query["start_date"] or query["end_date"])
    requested_end = date.fromisoformat(query["end_date"] or query["start_date"])
    coverage_start = date.fromisoformat(coverage["start"])
    coverage_end = date.today() if coverage["ongoing"] else date.fromisoformat(coverage["end"])
    if requested_end < coverage_start or requested_start > coverage_end:
        return "none"
    if coverage_start <= requested_start and coverage_end >= requested_end:
        return "full"
    return "partial"


def _spatial_match(coverage: Mapping[str, Any], bbox: Optional[Sequence[float]]) -> str:
    if bbox is None:
        return "not_requested"
    if coverage["global"]:
        return "full"
    wanted_lon = _longitude_intervals(float(bbox[0]), float(bbox[2]))
    covered_lon = _longitude_intervals(float(coverage["west"]), float(coverage["east"]))
    lon_overlap = any(
        max(left_a, left_b) <= min(right_a, right_b)
        for left_a, right_a in wanted_lon
        for left_b, right_b in covered_lon
    )
    lat_overlap = max(float(bbox[1]), float(coverage["south"])) <= min(
        float(bbox[3]), float(coverage["north"])
    )
    if not lon_overlap or not lat_overlap:
        return "none"
    fully_covered = (
        _intervals_contained(wanted_lon, covered_lon)
        and float(coverage["south"]) <= float(bbox[1])
        and float(coverage["north"]) >= float(bbox[3])
    )
    return "full" if fully_covered else "partial"


def _depth_match(coverage: Mapping[str, Any], query: Mapping[str, Any]) -> str:
    if query["min_depth_m"] is None and query["max_depth_m"] is None:
        return "not_requested"
    requested_min = (
        query["min_depth_m"]
        if query["min_depth_m"] is not None
        else query["max_depth_m"]
    )
    requested_max = (
        query["max_depth_m"]
        if query["max_depth_m"] is not None
        else query["min_depth_m"]
    )
    covered_min = float(coverage["min_m"])
    covered_max = float(coverage["max_m"])
    if requested_max < covered_min or requested_min > covered_max:
        return "none"
    if covered_min <= requested_min and covered_max >= requested_max:
        return "full"
    return "partial"


def _longitude_intervals(west: float, east: float) -> List[Tuple[float, float]]:
    if west <= east:
        return [(west, east)]
    return [(west, 180.0), (-180.0, east)]


def _intervals_contained(
    wanted: Sequence[Tuple[float, float]], covered: Sequence[Tuple[float, float]]
) -> bool:
    return all(
        any(covered_left <= left and covered_right >= right for covered_left, covered_right in covered)
        for left, right in wanted
    )


def _normalize_token(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _parse_date(value: Any, path: str) -> date:
    if not isinstance(value, str):
        raise DatasetCatalogError(f"{path} must be an ISO date string.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise DatasetCatalogError(f"{path} must use YYYY-MM-DD.") from exc


def _require_fields(value: Mapping[str, Any], fields: Sequence[str], path: str) -> None:
    missing = [field for field in fields if field not in value]
    if missing:
        raise DatasetCatalogError(f"{path} is missing required fields: {', '.join(missing)}.")


def _nonempty(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DatasetCatalogError(f"{path} must be a non-empty string.")
    return value.strip()
