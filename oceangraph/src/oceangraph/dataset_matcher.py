from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .dataset_catalog import REGIONS, load_catalog, validate_catalog


SCHEMA_VERSION = "1.0"
ROLES = ("predictor", "outcome", "covariate")
MATCH_STRENGTH = {"none": 0, "proxy": 1, "direct": 2}
AVAILABILITY_SCORES = {
    "discoverable": 0.25,
    "metadata_cached": 0.5,
    "partially_downloaded": 0.75,
    "locally_available": 1.0,
}

CONCEPTS: Dict[str, Dict[str, Any]] = {
    "degree_heating_week": {
        "aliases": {"dhw", "degree heating week", "degree heating weeks"},
        "direct": ["degree_heating_week"],
        "proxy": ["coral_bleaching_hotspot", "sea_surface_temperature_anomaly"],
        "unit_family": "temperature_time",
    },
    "coral_bleaching_hotspot": {
        "aliases": {"hotspot", "coral bleaching hotspot", "bleaching hotspot"},
        "direct": ["coral_bleaching_hotspot"],
        "proxy": ["sea_surface_temperature_anomaly", "degree_heating_week"],
        "unit_family": "temperature_difference",
    },
    "thermal_stress": {
        "aliases": {"heat stress", "thermal stress", "marine heat stress", "ocean heat stress"},
        "direct": [
            "degree_heating_week",
            "coral_bleaching_hotspot",
            "sea_surface_temperature_anomaly",
        ],
        "proxy": ["sea_surface_temperature", "sea_water_temperature"],
        "unit_family": "derived_heat_stress",
    },
    "sea_surface_temperature_anomaly": {
        "aliases": {"ssta", "sst anomaly", "sea surface temperature anomaly", "temperature anomaly"},
        "direct": ["sea_surface_temperature_anomaly"],
        "proxy": ["sea_surface_temperature"],
        "unit_family": "temperature_difference",
    },
    "sea_surface_temperature": {
        "aliases": {"sst", "sea surface temperature", "surface temperature"},
        "direct": ["sea_surface_temperature"],
        "proxy": ["sea_water_temperature"],
        "unit_family": "temperature",
    },
    "ocean_temperature": {
        "aliases": {"ocean temperature", "water temperature", "temperature"},
        "direct": ["sea_water_temperature", "sea_surface_temperature"],
        "proxy": ["sea_surface_temperature_anomaly"],
        "unit_family": "temperature",
    },
    "salinity": {
        "aliases": {"salinity", "practical salinity", "ocean salinity"},
        "direct": ["sea_water_practical_salinity"],
        "proxy": [],
        "unit_family": "salinity",
    },
    "pressure": {
        "aliases": {"pressure", "sea pressure", "ocean pressure"},
        "direct": ["sea_water_pressure"],
        "proxy": [],
        "unit_family": "pressure",
    },
    "ocean_ph": {
        "aliases": {"ph", "ocean ph", "seawater ph", "ocean acidity", "acidification"},
        "direct": ["sea_water_ph_reported_on_total_scale"],
        "proxy": [],
        "unit_family": "acidity",
    },
    "calcification": {
        "aliases": {"calcification", "calcification rate"},
        "direct": ["calcification_rate"],
        "proxy": [],
        "unit_family": "biological_rate",
    },
    "coral_bleaching_response": {
        "aliases": {
            "coral bleaching",
            "bleaching response",
            "bleaching prevalence",
            "bleaching risk",
            "bleached coral",
        },
        "direct": ["coral_bleaching_response"],
        "proxy": [],
        "unit_family": "ecological_response",
    },
}


class DatasetMatcherError(ValueError):
    pass


def match_claim_to_datasets(
    claim: Mapping[str, Any],
    catalog: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    _validate_claim(claim)
    selected_catalog = dict(catalog) if catalog is not None else load_catalog()
    validate_catalog(selected_catalog)
    requirements = _extract_requirements(claim)
    dataset_matches = [
        _match_dataset(entry, requirements)
        for entry in selected_catalog["entries"]
    ]
    dataset_matches.sort(
        key=lambda item: (
            {"recommended": 0, "partial": 1, "excluded": 2}[item["match_status"]],
            -item["score"],
            item["dataset_id"],
        )
    )
    role_coverage, missing = _summarize_requirement_coverage(
        requirements["variables"], dataset_matches
    )
    status = _overall_status(requirements["variables"], role_coverage)
    fingerprint = str(claim["fingerprint_sha256"])
    match_id = _stable_id(
        "DM",
        claim["claim_id"],
        claim.get("revision", 1),
        fingerprint,
        selected_catalog["catalog_version"],
    )
    assumptions = list(requirements["assumptions"])
    if any(item["availability"] != "locally_available" for item in dataset_matches):
        assumptions.append(
            "Catalog availability is metadata only; discoverable datasets must be acquired before analysis."
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "match_id": match_id,
        "claim": {
            "claim_id": claim["claim_id"],
            "revision": int(claim.get("revision", 1)),
            "fingerprint_sha256": fingerprint,
            "normalized_claim": str(claim.get("normalized_claim") or claim["quoted_claim"]),
            "modality": claim["modality"],
        },
        "catalog": {
            "catalog_id": selected_catalog["catalog_id"],
            "catalog_version": selected_catalog["catalog_version"],
            "checked_at": selected_catalog["checked_at"],
        },
        "requirements": requirements,
        "overall_status": status,
        "role_coverage": role_coverage,
        "recommendations": [
            item for item in dataset_matches if item["match_status"] == "recommended"
        ],
        "partial_matches": [
            item for item in dataset_matches if item["match_status"] == "partial"
        ],
        "excluded": [
            item for item in dataset_matches if item["match_status"] == "excluded"
        ],
        "missing_requirements": missing,
        "assumptions": _deduplicate(assumptions),
        "limitations": [
            "A dataset match identifies a candidate measurement source, not a valid causal design.",
            "Catalog coverage is nominal metadata and does not guarantee valid observations for every requested cell or date.",
            "Proxy variables cannot be interpreted as direct measurements of the requested outcome.",
        ],
    }


def load_claim(path: Path) -> Dict[str, Any]:
    claim = json.loads(Path(path).read_text(encoding="utf-8"))
    _validate_claim(claim)
    return claim


def write_dataset_match(path: Path, result: Mapping[str, Any]) -> Path:
    output = Path(path)
    if output.exists():
        raise DatasetMatcherError(f"Refusing to overwrite existing output: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    if temporary.exists():
        raise DatasetMatcherError(f"Temporary output already exists: {temporary}")
    temporary.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(output)
    return output


def _validate_claim(claim: Any) -> None:
    if not isinstance(claim, Mapping):
        raise DatasetMatcherError("Claim must be a JSON object.")
    required = (
        "claim_id",
        "fingerprint_sha256",
        "quoted_claim",
        "subject",
        "predicate",
        "object",
        "modality",
        "scope",
    )
    missing = [name for name in required if name not in claim]
    if missing:
        raise DatasetMatcherError(f"Claim is missing required fields: {', '.join(missing)}.")
    if not re.fullmatch(r"C-[a-f0-9]{20}", str(claim["claim_id"])):
        raise DatasetMatcherError("claim_id has an invalid format.")
    if not re.fullmatch(r"[a-f0-9]{64}", str(claim["fingerprint_sha256"])):
        raise DatasetMatcherError("fingerprint_sha256 has an invalid format.")
    for name in ("quoted_claim", "subject", "predicate", "object", "modality"):
        if not isinstance(claim[name], str) or not claim[name].strip():
            raise DatasetMatcherError(f"Claim field {name} must be a non-empty string.")
    if claim.get("review_status") == "rejected":
        raise DatasetMatcherError("Rejected Claims cannot be matched to datasets.")
    scope = claim["scope"]
    if not isinstance(scope, Mapping):
        raise DatasetMatcherError("Claim scope must be an object.")
    for name in ("region", "time", "depth", "variables", "conditions"):
        if name not in scope:
            raise DatasetMatcherError(f"Claim scope is missing {name}.")
    if not isinstance(scope["variables"], list) or not isinstance(scope["conditions"], list):
        raise DatasetMatcherError("Claim scope variables and conditions must be arrays.")


def _extract_requirements(claim: Mapping[str, Any]) -> Dict[str, Any]:
    scope = claim["scope"]
    requirements: List[Dict[str, Any]] = []
    seen: set[Tuple[str, str]] = set()
    _append_concepts(requirements, seen, str(claim["subject"]), "predictor", "subject")
    _append_concepts(requirements, seen, str(claim["object"]), "outcome", "object")
    classified_concepts = {item["concept_id"] for item in requirements}
    for value in scope.get("variables") or []:
        added = _append_concepts(
            requirements,
            seen,
            str(value),
            "covariate",
            "scope.variables",
            skip_concepts=classified_concepts,
        )
        classified_concepts.update(added)

    region = _parse_region(str(scope.get("region") or ""))
    temporal = _parse_time(str(scope.get("time") or ""))
    depth = _parse_depth(str(scope.get("depth") or ""))
    conditions = [str(value) for value in scope.get("conditions") or []]
    resolution = _parse_resolution(" ".join(conditions))
    all_text = " ".join(
        [
            str(claim.get("normalized_claim") or claim["quoted_claim"]),
            str(claim["predicate"]),
            " ".join(conditions),
        ]
    )
    baseline_required = any(
        phrase in _normalized_text(all_text)
        for phrase in ("trend", "long term", "longterm", "anomaly", "change over time")
    )
    assumptions: List[str] = []
    if str(scope.get("region") or "").strip() and region["region_id"] is None:
        assumptions.append("Region text was not mapped to a supported catalog region and needs confirmation.")
    if str(scope.get("time") or "").strip() and temporal["start_date"] is None:
        assumptions.append("Time text was not converted into an exact date range and needs confirmation.")
    if str(scope.get("depth") or "").strip() and depth["kind"] == "unknown":
        assumptions.append("Depth text was not converted into numeric bounds and needs confirmation.")
    if not requirements:
        assumptions.append("No controlled measurable variable was recognized in the structured Claim.")
    return {
        "variables": requirements,
        "region": region,
        "temporal": temporal,
        "depth": depth,
        "resolution": resolution,
        "baseline": {
            "required": baseline_required,
            "reason": (
                "Trend or anomaly language requires an explicit baseline or climatology."
                if baseline_required
                else "No explicit trend or anomaly baseline requirement was detected."
            ),
        },
        "assumptions": assumptions,
    }


def _append_concepts(
    output: List[Dict[str, Any]],
    seen: set[Tuple[str, str]],
    text: str,
    role: str,
    source_field: str,
    *,
    skip_concepts: Optional[set[str]] = None,
) -> List[str]:
    added: List[str] = []
    for concept_id in _concepts_in_text(text):
        if skip_concepts and concept_id in skip_concepts:
            continue
        key = (concept_id, role)
        if key in seen:
            continue
        seen.add(key)
        concept = CONCEPTS[concept_id]
        output.append(
            {
                "requirement_id": _stable_id("REQ", concept_id, role, source_field),
                "role": role,
                "source_field": source_field,
                "source_term": text.strip(),
                "concept_id": concept_id,
                "direct_variables": list(concept["direct"]),
                "proxy_variables": list(concept["proxy"]),
                "unit_family": concept["unit_family"],
            }
        )
        added.append(concept_id)
    return added


def _concepts_in_text(text: str) -> List[str]:
    normalized = f" {_normalized_text(text)} "
    matches: List[str] = []
    occupied: List[Tuple[int, int]] = []
    candidates: List[Tuple[int, int, str]] = []
    for concept_id, concept in CONCEPTS.items():
        for alias in concept["aliases"]:
            token = _normalized_text(alias)
            for found in re.finditer(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", normalized):
                candidates.append((found.start(), found.end(), concept_id))
    candidates.sort(key=lambda item: (-(item[1] - item[0]), item[0], item[2]))
    for start, end, concept_id in candidates:
        if any(start < right and end > left for left, right in occupied):
            continue
        occupied.append((start, end))
        if concept_id not in matches:
            matches.append(concept_id)
    return matches


def _parse_region(text: str) -> Dict[str, Any]:
    normalized = _normalized_text(text)
    region_id = None
    for candidate in REGIONS:
        if normalized == candidate.replace("-", " ") or candidate.replace("-", " ") in normalized:
            region_id = candidate
            break
    bbox = list(REGIONS[region_id]) if region_id else None
    return {
        "source_text": text,
        "region_id": region_id,
        "bbox": bbox,
        "needs_confirmation": bool(text.strip() and region_id is None),
    }


def _parse_time(text: str) -> Dict[str, Any]:
    exact_dates = sorted(set(re.findall(r"\b(?:19|20)\d{2}-\d{2}-\d{2}\b", text)))
    if exact_dates:
        try:
            parsed = [date.fromisoformat(value) for value in exact_dates]
        except ValueError:
            return {
                "source_text": text,
                "start_date": None,
                "end_date": None,
                "needs_confirmation": True,
            }
        if parsed:
            return {
                "source_text": text,
                "start_date": min(parsed).isoformat(),
                "end_date": max(parsed).isoformat(),
                "needs_confirmation": False,
            }
    years = [int(value) for value in re.findall(r"\b(?:19|20)\d{2}\b", text)]
    start_date = end_date = None
    if len(years) == 1:
        start_date, end_date = f"{years[0]:04d}-01-01", f"{years[0]:04d}-12-31"
    elif len(years) >= 2:
        first, last = min(years), max(years)
        start_date, end_date = f"{first:04d}-01-01", f"{last:04d}-12-31"
    return {
        "source_text": text,
        "start_date": start_date,
        "end_date": end_date,
        "needs_confirmation": bool(text.strip() and start_date is None),
    }


def _parse_depth(text: str) -> Dict[str, Any]:
    normalized = _normalized_text(text)
    if not normalized:
        return {"source_text": text, "kind": "not_requested", "min_m": None, "max_m": None, "needs_confirmation": False}
    if "surface" in normalized:
        return {"source_text": text, "kind": "surface", "min_m": 0.0, "max_m": 0.0, "needs_confirmation": False}
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|to|–)\s*(\d+(?:\.\d+)?)\s*m", normalized)
    if match:
        minimum, maximum = float(match.group(1)), float(match.group(2))
        return {"source_text": text, "kind": "range", "min_m": minimum, "max_m": maximum, "needs_confirmation": False}
    return {"source_text": text, "kind": "unknown", "min_m": None, "max_m": None, "needs_confirmation": True}


def _parse_resolution(text: str) -> Dict[str, Any]:
    normalized = _normalized_text(text)
    for value in ("daily", "monthly", "weekly", "annual"):
        if value in normalized:
            return {"temporal": value, "needs_confirmation": False}
    return {"temporal": None, "needs_confirmation": False}


def _match_dataset(entry: Mapping[str, Any], requirements: Mapping[str, Any]) -> Dict[str, Any]:
    available = {item["canonical_name"] for item in entry["variables"]}
    requirement_matches = []
    for requirement in requirements["variables"]:
        direct = sorted(available.intersection(requirement["direct_variables"]))
        proxy = sorted(available.intersection(requirement["proxy_variables"]))
        kind = "direct" if direct else ("proxy" if proxy else "none")
        requirement_matches.append(
            {
                "requirement_id": requirement["requirement_id"],
                "role": requirement["role"],
                "concept_id": requirement["concept_id"],
                "match_kind": kind,
                "matched_variables": direct if direct else proxy,
            }
        )
    variable_score = _variable_score(requirement_matches)
    coverage = _coverage(entry, requirements)
    coverage_score = _coverage_score(coverage)
    method = _method_compatibility(entry, requirements, variable_score)
    availability = str(entry["availability"]["state"])
    availability_score = AVAILABILITY_SCORES[availability]
    score = round(
        0.45 * variable_score
        + 0.25 * coverage_score
        + 0.1 * availability_score
        + 0.2 * {"full": 1.0, "partial": 0.5, "none": 0.0}[method],
        3,
    )
    hard_coverage_failure = any(value == "none" for value in coverage.values())
    has_direct = any(item["match_kind"] == "direct" for item in requirement_matches)
    if variable_score == 0 or hard_coverage_failure or method == "none":
        match_status = "excluded"
    elif has_direct and all(
        item["match_kind"] == "direct" for item in requirement_matches
    ) and method == "full" and all(value in {"full", "not_requested"} for value in coverage.values()):
        match_status = "recommended"
    else:
        match_status = "partial"
    reasons = []
    exclusion_reasons = []
    direct_count = sum(item["match_kind"] == "direct" for item in requirement_matches)
    proxy_count = sum(item["match_kind"] == "proxy" for item in requirement_matches)
    missing_count = sum(item["match_kind"] == "none" for item in requirement_matches)
    if direct_count:
        reasons.append(f"Directly matches {direct_count} requirement(s).")
    if proxy_count:
        reasons.append(f"Provides proxy variables for {proxy_count} requirement(s).")
    if missing_count:
        reasons.append(f"Does not measure {missing_count} requirement(s).")
    if variable_score == 0:
        exclusion_reasons.append("No requested variable or accepted proxy is present.")
    for dimension, value in coverage.items():
        if value == "none":
            exclusion_reasons.append(f"{dimension} coverage does not meet the Claim requirement.")
    if method == "none":
        exclusion_reasons.append("Dataset method is incompatible with the requested depth or geometry.")
    assumptions = []
    if method == "partial":
        assumptions.append("Method compatibility is partial and requires scientific review.")
    if requirements["region"]["needs_confirmation"]:
        assumptions.append("Spatial coverage could not be checked against an exact region.")
    return {
        "dataset_id": entry["dataset_id"],
        "title": entry["title"],
        "dataset_type": entry["dataset_type"],
        "availability": availability,
        "match_status": match_status,
        "score": score,
        "score_components": {
            "variable": round(variable_score, 3),
            "coverage": round(coverage_score, 3),
            "availability": availability_score,
            "method": {"full": 1.0, "partial": 0.5, "none": 0.0}[method],
        },
        "requirement_matches": requirement_matches,
        "coverage": coverage,
        "method_compatibility": method,
        "reasons": reasons,
        "exclusion_reasons": exclusion_reasons,
        "assumptions": assumptions,
    }


def _variable_score(matches: Sequence[Mapping[str, Any]]) -> float:
    if not matches:
        return 0.0
    return sum({"direct": 1.0, "proxy": 0.5, "none": 0.0}[item["match_kind"]] for item in matches) / len(matches)


def _coverage(entry: Mapping[str, Any], requirements: Mapping[str, Any]) -> Dict[str, str]:
    temporal = "not_requested"
    requested_time = requirements["temporal"]
    if requested_time["start_date"] is not None:
        dataset_time = entry["coverage"]["temporal"]
        dataset_start = date.fromisoformat(dataset_time["start"])
        dataset_end = date.fromisoformat(dataset_time["end"]) if dataset_time["end"] else date.max
        requested_start = date.fromisoformat(requested_time["start_date"])
        requested_end = date.fromisoformat(requested_time["end_date"])
        temporal = "full" if dataset_start <= requested_start and dataset_end >= requested_end else (
            "partial" if dataset_start <= requested_end and dataset_end >= requested_start else "none"
        )
    spatial = "not_requested"
    if requirements["region"]["region_id"] is not None:
        dataset_spatial = entry["coverage"]["spatial"]
        requested_bbox = requirements["region"]["bbox"]
        dataset_bbox = [
            dataset_spatial["west"],
            dataset_spatial["south"],
            dataset_spatial["east"],
            dataset_spatial["north"],
        ]
        if dataset_spatial["global"] or _bbox_contains(dataset_bbox, requested_bbox):
            spatial = "full"
        elif _bbox_overlaps(dataset_bbox, requested_bbox):
            spatial = "partial"
        else:
            spatial = "none"
    depth_requirement = requirements["depth"]
    depth = "not_requested"
    if depth_requirement["kind"] == "surface":
        depth = "full" if entry["coverage"]["depth"]["kind"] == "surface" else "partial"
    elif depth_requirement["kind"] == "range":
        dataset_depth = entry["coverage"]["depth"]
        depth = "full" if dataset_depth["min_m"] <= depth_requirement["min_m"] and dataset_depth["max_m"] >= depth_requirement["max_m"] else (
            "partial" if dataset_depth["max_m"] >= depth_requirement["min_m"] else "none"
        )
    resolution = "not_requested"
    requested_resolution = requirements["resolution"]["temporal"]
    if requested_resolution:
        dataset_resolution = _normalized_text(entry["resolution"]["temporal"])
        resolution = "full" if requested_resolution in dataset_resolution else "partial"
    return {"temporal": temporal, "spatial": spatial, "depth": depth, "resolution": resolution}


def _coverage_score(coverage: Mapping[str, str]) -> float:
    requested = [value for value in coverage.values() if value != "not_requested"]
    if not requested:
        return 1.0
    return sum({"full": 1.0, "partial": 0.5, "none": 0.0}[value] for value in requested) / len(requested)


def _bbox_contains(container: Sequence[float], target: Sequence[float]) -> bool:
    return (
        float(container[1]) <= float(target[1])
        and float(container[3]) >= float(target[3])
        and all(
            any(left <= target_left and right >= target_right for left, right in _longitude_intervals(container[0], container[2]))
            for target_left, target_right in _longitude_intervals(target[0], target[2])
        )
    )


def _bbox_overlaps(first: Sequence[float], second: Sequence[float]) -> bool:
    latitude_overlap = float(first[1]) <= float(second[3]) and float(first[3]) >= float(second[1])
    longitude_overlap = any(
        first_left <= second_right and first_right >= second_left
        for first_left, first_right in _longitude_intervals(first[0], first[2])
        for second_left, second_right in _longitude_intervals(second[0], second[2])
    )
    return latitude_overlap and longitude_overlap


def _longitude_intervals(west: float, east: float) -> List[Tuple[float, float]]:
    west_value, east_value = float(west), float(east)
    if west_value <= east_value:
        return [(west_value, east_value)]
    return [(west_value, 180.0), (-180.0, east_value)]


def _method_compatibility(
    entry: Mapping[str, Any],
    requirements: Mapping[str, Any],
    variable_score: float,
) -> str:
    if variable_score == 0:
        return "none"
    depth_kind = requirements["depth"]["kind"]
    if depth_kind == "range" and requirements["depth"]["max_m"] > 0:
        return "full" if entry["dataset_type"] == "profile" else "none"
    if depth_kind == "surface":
        return "full" if entry["dataset_type"] == "gridded_satellite" else "partial"
    return "full"


def _summarize_requirement_coverage(
    requirements: Sequence[Mapping[str, Any]],
    matches: Sequence[Mapping[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    by_requirement: Dict[str, str] = {}
    for requirement in requirements:
        kinds = []
        for dataset in matches:
            if dataset["match_status"] == "excluded":
                continue
            match = next(
                item for item in dataset["requirement_matches"]
                if item["requirement_id"] == requirement["requirement_id"]
            )
            kinds.append(match["match_kind"])
        by_requirement[requirement["requirement_id"]] = max(
            kinds or ["none"], key=lambda value: MATCH_STRENGTH[value]
        )
    role_coverage = []
    for role in ROLES:
        selected = [item for item in requirements if item["role"] == role]
        if not selected:
            status = "not_requested"
        else:
            kinds = [by_requirement[item["requirement_id"]] for item in selected]
            status = "direct" if all(value == "direct" for value in kinds) else (
                "missing" if all(value == "none" for value in kinds) else "partial_or_proxy"
            )
        role_coverage.append(
            {
                "role": role,
                "status": status,
                "requirement_ids": [item["requirement_id"] for item in selected],
            }
        )
    missing = [
        {
            "requirement_id": item["requirement_id"],
            "role": item["role"],
            "concept_id": item["concept_id"],
            "best_available_match": by_requirement[item["requirement_id"]],
        }
        for item in requirements
        if by_requirement[item["requirement_id"]] != "direct"
    ]
    return role_coverage, missing


def _overall_status(
    requirements: Sequence[Mapping[str, Any]],
    role_coverage: Sequence[Mapping[str, Any]],
) -> str:
    if not requirements:
        return "needs_human_confirmation"
    statuses = {item["role"]: item["status"] for item in role_coverage}
    requested = [item for item in role_coverage if item["status"] != "not_requested"]
    if requested and all(item["status"] == "missing" for item in requested):
        return "no_validation_dataset"
    required_roles = {
        item["role"] for item in requirements if item["role"] in {"predictor", "outcome"}
    }
    if required_roles and all(statuses[role] == "direct" for role in required_roles) and all(
        item["status"] in {"direct", "not_requested"} for item in role_coverage
    ):
        return "full_validation_candidate"
    return "partial_validation_only"


def _normalized_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def _stable_id(prefix: str, *parts: Any) -> str:
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"{prefix}-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]}"


def _deduplicate(values: Sequence[str]) -> List[str]:
    return list(dict.fromkeys(value for value in values if value))
