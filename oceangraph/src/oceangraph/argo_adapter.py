from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


ARGO_DATASET_ID = "DATASET-ARGO-GDAC-CORE-PROFILES"
INSPECTION_SCHEMA_VERSION = "1.0"
RESULT_SCHEMA_VERSION = "1.0"
DEFAULT_ACCEPTED_QC = ("1", "2")

VARIABLES: Dict[str, Dict[str, Any]] = {
    "temperature": {
        "canonical_name": "sea_water_temperature",
        "raw": "TEMP",
        "adjusted": "TEMP_ADJUSTED",
        "units": "degree_C",
        "aliases": {"temperature", "temp", "sea_water_temperature", "ocean_temperature"},
    },
    "salinity": {
        "canonical_name": "sea_water_practical_salinity",
        "raw": "PSAL",
        "adjusted": "PSAL_ADJUSTED",
        "units": "1e-3",
        "aliases": {"salinity", "psal", "sea_water_practical_salinity", "practical_salinity"},
    },
    "pressure": {
        "canonical_name": "sea_water_pressure",
        "raw": "PRES",
        "adjusted": "PRES_ADJUSTED",
        "units": "dbar",
        "aliases": {"pressure", "pres", "sea_water_pressure"},
    },
}

REQUIRED_VARIABLES = {
    "LATITUDE",
    "LONGITUDE",
    "JULD",
    "POSITION_QC",
    "JULD_QC",
    "PRES",
    "PRES_QC",
}


class ArgoAdapterError(ValueError):
    pass


def inspect_argo_file(path: Path) -> Dict[str, Any]:
    source_path = _validate_source_path(path)
    np, netcdf_file = _scientific_dependencies()
    source = _source_record(source_path)
    with netcdf_file(str(source_path), "r", mmap=False) as dataset:
        _validate_dataset(dataset)
        latitude = _numeric_array(np, dataset.variables["LATITUDE"])
        longitude = _numeric_array(np, dataset.variables["LONGITUDE"])
        juld = _numeric_array(np, dataset.variables["JULD"])
        times = [
            _juld_to_datetime(value, getattr(dataset.variables["JULD"], "units", b""))
            for value in juld
            if _finite(value)
        ]
        normalized_lon = [_normalize_longitude(float(value)) for value in longitude if _finite(value)]
        valid_lat = [float(value) for value in latitude if _finite(value)]
        dimensions = {
            str(name): int(size) if size is not None else 0
            for name, size in dataset.dimensions.items()
        }
        variables = sorted(str(name) for name in dataset.variables)
        profile_count = int(dimensions["N_PROF"])
        level_count = int(dimensions["N_LEVELS"])
    return {
        "schema_version": INSPECTION_SCHEMA_VERSION,
        "dataset_id": ARGO_DATASET_ID,
        "source": source,
        "dimensions": dimensions,
        "variables": variables,
        "summary": {
            "profile_count": profile_count,
            "level_count": level_count,
            "latitude_min": min(valid_lat) if valid_lat else None,
            "latitude_max": max(valid_lat) if valid_lat else None,
            "longitude_min_normalized": min(normalized_lon) if normalized_lon else None,
            "longitude_max_normalized": max(normalized_lon) if normalized_lon else None,
            "time_start": min(times).isoformat().replace("+00:00", "Z") if times else None,
            "time_end": max(times).isoformat().replace("+00:00", "Z") if times else None,
        },
    }


def query_argo_file(
    path: Path,
    *,
    variables: Sequence[str],
    bbox: Optional[Sequence[float]] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    min_depth_m: Optional[float] = None,
    max_depth_m: Optional[float] = None,
    accepted_qc: Sequence[str] = DEFAULT_ACCEPTED_QC,
) -> Dict[str, Any]:
    source_path = _validate_source_path(path)
    normalized_query = _normalize_query(
        variables=variables,
        bbox=bbox,
        start_date=start_date,
        end_date=end_date,
        min_depth_m=min_depth_m,
        max_depth_m=max_depth_m,
        accepted_qc=accepted_qc,
    )
    np, netcdf_file = _scientific_dependencies()
    source = _source_record(source_path)
    profiles: List[Dict[str, Any]] = []
    observations: List[Dict[str, Any]] = []
    counters = {
        "profiles_scanned": 0,
        "profiles_matched": 0,
        "profiles_excluded_position": 0,
        "profiles_excluded_time": 0,
        "profiles_excluded_profile_qc": 0,
        "levels_scanned": 0,
        "levels_excluded_missing_pressure": 0,
        "levels_excluded_pressure_qc": 0,
        "levels_excluded_depth": 0,
        "values_scanned": 0,
        "values_excluded_missing": 0,
        "values_excluded_qc": 0,
        "observations_returned": 0,
    }

    with netcdf_file(str(source_path), "r", mmap=False) as dataset:
        _validate_dataset(dataset)
        resolved = [_resolve_variable(value) for value in normalized_query["variables"]]
        _validate_requested_variables(dataset, resolved)
        n_prof = int(dataset.dimensions["N_PROF"])
        n_levels = int(dataset.dimensions["N_LEVELS"])
        latitudes = _numeric_array(np, dataset.variables["LATITUDE"])
        longitudes = _numeric_array(np, dataset.variables["LONGITUDE"])
        julds = _numeric_array(np, dataset.variables["JULD"])
        juld_units = getattr(dataset.variables["JULD"], "units", b"")
        position_qc = _char_array(np, dataset.variables["POSITION_QC"])
        time_qc = _char_array(np, dataset.variables["JULD_QC"])
        platform = _optional_char_matrix(np, dataset, "PLATFORM_NUMBER", n_prof)
        cycles = _optional_numeric(np, dataset, "CYCLE_NUMBER", n_prof)
        data_modes = _optional_char_array(np, dataset, "DATA_MODE", n_prof)

        arrays = _load_measurement_arrays(np, dataset, resolved)
        pressure_spec = VARIABLES["pressure"]
        accepted = set(normalized_query["accepted_qc"])
        start_dt = _query_boundary(normalized_query["start_date"], end_of_day=False)
        end_dt = _query_boundary(normalized_query["end_date"], end_of_day=True)

        for profile_index in range(n_prof):
            counters["profiles_scanned"] += 1
            lat = _finite_float(latitudes[profile_index])
            raw_lon = _finite_float(longitudes[profile_index])
            if lat is None or raw_lon is None:
                counters["profiles_excluded_position"] += 1
                continue
            lon = _normalize_longitude(raw_lon)
            if _qc_at(position_qc, profile_index) not in accepted:
                counters["profiles_excluded_profile_qc"] += 1
                continue
            if normalized_query["bbox"] is not None and not _in_bbox(
                lon, lat, normalized_query["bbox"]
            ):
                counters["profiles_excluded_position"] += 1
                continue
            juld = _finite_float(julds[profile_index])
            if juld is None:
                counters["profiles_excluded_time"] += 1
                continue
            if _qc_at(time_qc, profile_index) not in accepted:
                counters["profiles_excluded_profile_qc"] += 1
                continue
            observed_at = _juld_to_datetime(juld, juld_units)
            if start_dt is not None and observed_at < start_dt:
                counters["profiles_excluded_time"] += 1
                continue
            if end_dt is not None and observed_at > end_dt:
                counters["profiles_excluded_time"] += 1
                continue

            platform_number = platform[profile_index] or "unknown"
            cycle_number = int(cycles[profile_index]) if cycles[profile_index] is not None else None
            profile_id = _stable_id(
                "ARGO-PROFILE",
                source["sha256"],
                platform_number,
                cycle_number,
                observed_at.isoformat(),
            )
            profile = {
                "profile_id": profile_id,
                "platform_number": platform_number,
                "cycle_number": cycle_number,
                "data_mode": data_modes[profile_index] or "unknown",
                "observed_at": observed_at.isoformat().replace("+00:00", "Z"),
                "latitude": lat,
                "longitude": lon,
                "longitude_original": raw_lon,
                "position_qc": _qc_at(position_qc, profile_index),
                "time_qc": _qc_at(time_qc, profile_index),
            }
            profiles.append(profile)
            counters["profiles_matched"] += 1

            for level_index in range(n_levels):
                counters["levels_scanned"] += 1
                pressure = _selected_value(
                    arrays["pressure"], pressure_spec, profile_index, level_index
                )
                if pressure is None:
                    counters["levels_excluded_missing_pressure"] += 1
                    continue
                pressure_value, pressure_qc, pressure_source = pressure
                if pressure_qc not in accepted:
                    counters["levels_excluded_pressure_qc"] += 1
                    continue
                depth_m = _pressure_to_depth_m(pressure_value, lat)
                if not _depth_matches(depth_m, normalized_query):
                    counters["levels_excluded_depth"] += 1
                    continue

                for variable_key in resolved:
                    counters["values_scanned"] += 1
                    spec = VARIABLES[variable_key]
                    selected = _selected_value(
                        arrays[variable_key], spec, profile_index, level_index
                    )
                    if selected is None:
                        counters["values_excluded_missing"] += 1
                        continue
                    value, qc, source_variable = selected
                    if qc not in accepted:
                        counters["values_excluded_qc"] += 1
                        continue
                    observation_id = _stable_id(
                        "OBS-ARGO",
                        profile_id,
                        spec["canonical_name"],
                        level_index,
                        source_variable,
                    )
                    observations.append(
                        {
                            "observation_id": observation_id,
                            "profile_id": profile_id,
                            "platform_number": platform_number,
                            "cycle_number": cycle_number,
                            "data_mode": profile["data_mode"],
                            "level_index": level_index,
                            "variable": spec["canonical_name"],
                            "value": value,
                            "units": spec["units"],
                            "qc": qc,
                            "source_variable": source_variable,
                            "pressure_dbar": pressure_value,
                            "pressure_source_variable": pressure_source,
                            "depth_m": depth_m,
                            "depth_method": "unesco_1983_pressure_to_depth",
                            "observed_at": profile["observed_at"],
                            "latitude": lat,
                            "longitude": lon,
                            "source_sha256": source["sha256"],
                        }
                    )

    counters["observations_returned"] = len(observations)
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "dataset_id": ARGO_DATASET_ID,
        "status": "success",
        "source": source,
        "query": normalized_query,
        "summary": counters,
        "profiles": profiles,
        "observations": observations,
        "limitations": [
            "The result covers only the supplied local file.",
            "Pressure-to-depth conversion uses the recorded UNESCO 1983 method.",
            "Accepted QC flags do not replace scientific review of sampling coverage.",
        ],
    }


def write_query_result(path: Path, result: Mapping[str, Any]) -> Path:
    output = Path(path)
    if output.exists():
        raise ArgoAdapterError(f"Refusing to overwrite existing output: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    if temporary.exists():
        raise ArgoAdapterError(f"Temporary output already exists: {temporary}")
    temporary.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(output)
    return output


def _scientific_dependencies():
    try:
        import numpy as np
        from scipy.io import netcdf_file
    except ImportError as exc:
        raise ArgoAdapterError(
            "Argo NetCDF support requires the optional observations dependencies; "
            "install oceangraph-cli[observations]."
        ) from exc
    return np, netcdf_file


def _validate_source_path(path: Path) -> Path:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"Argo NetCDF file not found: {source}")
    return source.resolve()


def _source_record(path: Path) -> Dict[str, Any]:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return {
        "path": str(path),
        "file_name": path.name,
        "size": path.stat().st_size,
        "sha256": digest.hexdigest(),
        "format": "NetCDF",
    }


def _validate_dataset(dataset: Any) -> None:
    dimensions = set(dataset.dimensions)
    missing_dimensions = sorted({"N_PROF", "N_LEVELS"} - dimensions)
    if missing_dimensions:
        raise ArgoAdapterError(
            f"Argo file is missing required dimensions: {', '.join(missing_dimensions)}."
        )
    missing_variables = sorted(REQUIRED_VARIABLES - set(dataset.variables))
    if missing_variables:
        raise ArgoAdapterError(
            f"Argo file is missing required variables: {', '.join(missing_variables)}."
        )


def _normalize_query(
    *,
    variables: Sequence[str],
    bbox: Optional[Sequence[float]],
    start_date: Optional[str],
    end_date: Optional[str],
    min_depth_m: Optional[float],
    max_depth_m: Optional[float],
    accepted_qc: Sequence[str],
) -> Dict[str, Any]:
    if not variables:
        raise ArgoAdapterError("At least one variable is required.")
    normalized_variables: List[str] = []
    for value in variables:
        key = _resolve_variable(value)
        canonical = VARIABLES[key]["canonical_name"]
        if canonical not in normalized_variables:
            normalized_variables.append(canonical)
    normalized_bbox = None
    if bbox is not None:
        if len(bbox) != 4:
            raise ArgoAdapterError("bbox must contain west south east north.")
        normalized_bbox = [float(value) for value in bbox]
        west, south, east, north = normalized_bbox
        if not (-180 <= west <= 180 and -180 <= east <= 180):
            raise ArgoAdapterError("bbox longitude must be between -180 and 180.")
        if not (-90 <= south <= north <= 90):
            raise ArgoAdapterError("bbox latitude bounds are invalid.")
    start = _parse_query_date(start_date, "start_date") if start_date else None
    end = _parse_query_date(end_date, "end_date") if end_date else None
    if start and end and start > end:
        raise ArgoAdapterError("start_date must be on or before end_date.")
    if min_depth_m is not None and float(min_depth_m) < 0:
        raise ArgoAdapterError("min_depth_m must be non-negative.")
    if max_depth_m is not None and float(max_depth_m) < 0:
        raise ArgoAdapterError("max_depth_m must be non-negative.")
    if min_depth_m is not None and max_depth_m is not None and min_depth_m > max_depth_m:
        raise ArgoAdapterError("min_depth_m must not exceed max_depth_m.")
    normalized_qc = sorted({str(value).strip() for value in accepted_qc})
    if not normalized_qc or any(not re.fullmatch(r"[0-9A-Z]", value) for value in normalized_qc):
        raise ArgoAdapterError("accepted_qc must contain one-character Argo QC flags.")
    return {
        "variables": normalized_variables,
        "bbox": normalized_bbox,
        "start_date": start.isoformat() if start else None,
        "end_date": end.isoformat() if end else None,
        "min_depth_m": float(min_depth_m) if min_depth_m is not None else None,
        "max_depth_m": float(max_depth_m) if max_depth_m is not None else None,
        "accepted_qc": normalized_qc,
    }


def _resolve_variable(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")
    for key, spec in VARIABLES.items():
        candidates = set(spec["aliases"]) | {
            key,
            spec["canonical_name"],
            spec["raw"].lower(),
            spec["adjusted"].lower(),
        }
        normalized_candidates = {
            re.sub(r"[^a-z0-9]+", "_", candidate.lower()).strip("_")
            for candidate in candidates
        }
        if normalized in normalized_candidates:
            return key
    raise ArgoAdapterError(
        f"Unsupported Argo variable {value!r}; choose temperature, salinity, or pressure."
    )


def _validate_requested_variables(dataset: Any, resolved: Iterable[str]) -> None:
    for key in resolved:
        raw = VARIABLES[key]["raw"]
        qc = f"{raw}_QC"
        missing = [name for name in (raw, qc) if name not in dataset.variables]
        if missing:
            raise ArgoAdapterError(
                f"Argo file cannot provide {key}; missing {', '.join(missing)}."
            )


def _load_measurement_arrays(np: Any, dataset: Any, resolved: Sequence[str]) -> Dict[str, Any]:
    keys = list(dict.fromkeys(["pressure", *resolved]))
    result: Dict[str, Any] = {}
    for key in keys:
        spec = VARIABLES[key]
        raw = spec["raw"]
        adjusted = spec["adjusted"]
        result[key] = {
            "raw": _numeric_array(np, dataset.variables[raw]),
            "raw_qc": _char_array(np, dataset.variables[f"{raw}_QC"]),
            "adjusted": (
                _numeric_array(np, dataset.variables[adjusted])
                if adjusted in dataset.variables
                else None
            ),
            "adjusted_qc": (
                _char_array(np, dataset.variables[f"{adjusted}_QC"])
                if f"{adjusted}_QC" in dataset.variables
                else None
            ),
        }
    return result


def _selected_value(
    arrays: Mapping[str, Any],
    spec: Mapping[str, Any],
    profile_index: int,
    level_index: int,
) -> Optional[Tuple[float, str, str]]:
    adjusted = arrays["adjusted"]
    if adjusted is not None:
        value = _finite_float(adjusted[profile_index, level_index])
        if value is not None:
            qc = _qc_at(arrays["adjusted_qc"], profile_index, level_index)
            return value, qc, str(spec["adjusted"])
    value = _finite_float(arrays["raw"][profile_index, level_index])
    if value is None:
        return None
    qc = _qc_at(arrays["raw_qc"], profile_index, level_index)
    return value, qc, str(spec["raw"])


def _numeric_array(np: Any, variable: Any):
    value = np.asarray(variable[:], dtype=float)
    fill = getattr(variable, "_FillValue", None)
    if fill is not None:
        try:
            value[np.isclose(value, float(fill), equal_nan=False)] = np.nan
        except (TypeError, ValueError):
            pass
    value[~np.isfinite(value)] = np.nan
    return value


def _char_array(np: Any, variable: Any):
    return np.asarray(variable[:])


def _optional_char_matrix(np: Any, dataset: Any, name: str, count: int) -> List[str]:
    if name not in dataset.variables:
        return [""] * count
    array = np.asarray(dataset.variables[name][:])
    if array.ndim == 1:
        return [_decode_char(value) for value in array]
    return ["".join(_decode_char(value) for value in row).strip(" \x00") for row in array]


def _optional_char_array(np: Any, dataset: Any, name: str, count: int) -> List[str]:
    if name not in dataset.variables:
        return [""] * count
    array = np.asarray(dataset.variables[name][:])
    return [_decode_char(array[index]) for index in range(count)]


def _optional_numeric(np: Any, dataset: Any, name: str, count: int) -> List[Optional[float]]:
    if name not in dataset.variables:
        return [None] * count
    array = _numeric_array(np, dataset.variables[name])
    return [_finite_float(array[index]) for index in range(count)]


def _decode_char(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("ascii", errors="ignore")
    if hasattr(value, "tobytes"):
        return value.tobytes().decode("ascii", errors="ignore")
    return str(value)


def _qc_at(array: Any, *indices: int) -> str:
    if array is None:
        return ""
    return _decode_char(array[indices]).strip(" \x00")


def _juld_to_datetime(value: float, units: Any) -> datetime:
    text = units.decode("ascii", errors="ignore") if isinstance(units, bytes) else str(units)
    match = re.search(
        r"days\s+since\s+(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}:\d{2}))?",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        raise ArgoAdapterError(f"Unsupported JULD units: {text!r}.")
    clock = match.group(2) or "00:00:00"
    origin = datetime.fromisoformat(f"{match.group(1)}T{clock}").replace(tzinfo=timezone.utc)
    return origin + timedelta(days=float(value))


def _parse_query_date(value: str, name: str):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ArgoAdapterError(f"{name} must use YYYY-MM-DD.") from exc


def _query_boundary(value: Optional[str], *, end_of_day: bool) -> Optional[datetime]:
    if value is None:
        return None
    suffix = "T23:59:59.999999+00:00" if end_of_day else "T00:00:00+00:00"
    return datetime.fromisoformat(value + suffix)


def _normalize_longitude(value: float) -> float:
    normalized = ((float(value) + 180.0) % 360.0) - 180.0
    if math.isclose(normalized, -180.0) and value > 0:
        return 180.0
    return normalized


def _in_bbox(longitude: float, latitude: float, bbox: Sequence[float]) -> bool:
    west, south, east, north = (float(value) for value in bbox)
    longitude_match = west <= longitude <= east if west <= east else longitude >= west or longitude <= east
    return longitude_match and south <= latitude <= north


def _depth_matches(depth_m: float, query: Mapping[str, Any]) -> bool:
    if query["min_depth_m"] is not None and depth_m < query["min_depth_m"]:
        return False
    if query["max_depth_m"] is not None and depth_m > query["max_depth_m"]:
        return False
    return True


def _pressure_to_depth_m(pressure_dbar: float, latitude: float) -> float:
    sine_squared = math.sin(math.radians(latitude)) ** 2
    gravity = 9.780318 * (1.0 + (5.2788e-3 + 2.36e-5 * sine_squared) * sine_squared)
    gravity += 1.092e-6 * pressure_dbar
    numerator = (
        (((-1.82e-15 * pressure_dbar + 2.279e-10) * pressure_dbar - 2.2512e-5)
        * pressure_dbar + 9.72659)
        * pressure_dbar
    )
    return round(numerator / gravity, 6)


def _finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _finite_float(value: Any) -> Optional[float]:
    return float(value) if _finite(value) else None


def _stable_id(prefix: str, *parts: Any) -> str:
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"{prefix}-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]}"
