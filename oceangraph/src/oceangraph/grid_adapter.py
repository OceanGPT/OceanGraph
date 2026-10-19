from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence


GRID_DATASET_ID = "DATASET-NOAA-CRW-5KM-V3.1"
INSPECTION_SCHEMA_VERSION = "1.0"
RESULT_SCHEMA_VERSION = "1.0"

VARIABLES: Dict[str, Dict[str, Any]] = {
    "sst": {
        "canonical_name": "sea_surface_temperature",
        "source_name": "CRW_SST",
        "units": "degree_C",
        "semantic_type": "absolute_temperature",
        "definition": "Sea-surface temperature; an absolute thermal state variable.",
        "aliases": {"sst", "temperature", "sea_surface_temperature", "surface_temperature"},
    },
    "ssta": {
        "canonical_name": "sea_surface_temperature_anomaly",
        "source_name": "CRW_SSTA",
        "units": "degree_C",
        "semantic_type": "temperature_anomaly",
        "definition": "Sea-surface temperature departure from a product-defined climatology.",
        "aliases": {"ssta", "sst_anomaly", "sea_surface_temperature_anomaly", "temperature_anomaly"},
    },
    "hotspot": {
        "canonical_name": "coral_bleaching_hotspot",
        "source_name": "CRW_HOTSPOT",
        "units": "degree_C",
        "semantic_type": "instantaneous_heat_stress",
        "definition": "Positive thermal stress above the product bleaching threshold; not absolute SST.",
        "aliases": {"hotspot", "coral_bleaching_hotspot", "heat_stress_hotspot"},
    },
    "dhw": {
        "canonical_name": "degree_heating_week",
        "source_name": "CRW_DHW",
        "units": "degree_C_week",
        "semantic_type": "cumulative_heat_stress",
        "definition": "Accumulated coral heat stress over the product-defined rolling window.",
        "aliases": {"dhw", "degree_heating_week", "degree_heating_weeks", "accumulated_heat_stress"},
    },
}

COORDINATE_ALIASES = {
    "time": ("time", "TIME"),
    "latitude": ("lat", "latitude", "LATITUDE"),
    "longitude": ("lon", "longitude", "LONGITUDE"),
}


class GridAdapterError(ValueError):
    pass


class GriddedObservationSource(ABC):
    @abstractmethod
    def inspect(self) -> Dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def query(
        self,
        *,
        variables: Sequence[str],
        bbox: Optional[Sequence[float]] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        aggregation: str = "summary",
    ) -> Dict[str, Any]:
        raise NotImplementedError


class LocalNetCDFGridSource(GriddedObservationSource):
    def __init__(self, path: Path):
        self.path = _validate_source_path(path)

    def inspect(self) -> Dict[str, Any]:
        np, netcdf_file = _scientific_dependencies()
        source = _source_record(self.path)
        with netcdf_file(str(self.path), "r", mmap=False) as dataset:
            coordinate_names = _coordinate_names(dataset)
            crs = _validate_crs(dataset)
            time_variable = dataset.variables[coordinate_names["time"]]
            times = _decode_time_coordinate(np, time_variable)
            latitudes = _coordinate_values(np, dataset.variables[coordinate_names["latitude"]])
            longitudes = _coordinate_values(np, dataset.variables[coordinate_names["longitude"]])
            _validate_coordinate(latitudes, "latitude")
            _validate_coordinate(longitudes, "longitude")
            normalized_longitudes = [_normalize_longitude(value) for value in longitudes]
            available = _available_variable_definitions(dataset)
            _validate_requested_variables(
                dataset,
                [item["key"] for item in available],
                expected_dimensions=(
                    coordinate_names["time"],
                    coordinate_names["latitude"],
                    coordinate_names["longitude"],
                ),
            )
            dimensions = {
                str(name): int(size) if size is not None else 0
                for name, size in dataset.dimensions.items()
            }
        return {
            "schema_version": INSPECTION_SCHEMA_VERSION,
            "dataset_id": GRID_DATASET_ID,
            "source": source,
            "crs": crs,
            "dimensions": dimensions,
            "coordinates": {
                "time": {
                    "name": coordinate_names["time"],
                    "count": len(times),
                    "orientation": _orientation([item.timestamp() for item in times]),
                    "start": _iso(times[0]),
                    "end": _iso(times[-1]),
                },
                "latitude": {
                    "name": coordinate_names["latitude"],
                    "count": len(latitudes),
                    "orientation": _orientation(latitudes),
                    "minimum": min(latitudes),
                    "maximum": max(latitudes),
                },
                "longitude": {
                    "name": coordinate_names["longitude"],
                    "count": len(longitudes),
                    "orientation": _orientation(longitudes),
                    "minimum_original": min(longitudes),
                    "maximum_original": max(longitudes),
                    "minimum_normalized": min(normalized_longitudes),
                    "maximum_normalized": max(normalized_longitudes),
                },
            },
            "variables": available,
        }

    def query(
        self,
        *,
        variables: Sequence[str],
        bbox: Optional[Sequence[float]] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        aggregation: str = "summary",
    ) -> Dict[str, Any]:
        query = _normalize_query(
            variables=variables,
            bbox=bbox,
            start_date=start_date,
            end_date=end_date,
            aggregation=aggregation,
        )
        np, netcdf_file = _scientific_dependencies()
        source = _source_record(self.path)
        records: List[Dict[str, Any]] = []
        per_variable: List[Dict[str, Any]] = []

        with netcdf_file(str(self.path), "r", mmap=False) as dataset:
            coordinate_names = _coordinate_names(dataset)
            crs = _validate_crs(dataset)
            time_name = coordinate_names["time"]
            latitude_name = coordinate_names["latitude"]
            longitude_name = coordinate_names["longitude"]
            times = _decode_time_coordinate(np, dataset.variables[time_name])
            latitudes = _coordinate_values(np, dataset.variables[latitude_name])
            longitudes = _coordinate_values(np, dataset.variables[longitude_name])
            _validate_coordinate(latitudes, "latitude")
            _validate_coordinate(longitudes, "longitude")
            normalized_longitudes = [_normalize_longitude(value) for value in longitudes]
            resolved = [_resolve_variable(value) for value in query["variables"]]
            _validate_requested_variables(
                dataset,
                resolved,
                expected_dimensions=(time_name, latitude_name, longitude_name),
            )

            start_boundary = _query_boundary(query["start_date"], end_of_day=False)
            end_boundary = _query_boundary(query["end_date"], end_of_day=True)
            time_indices = [
                index
                for index, observed_at in enumerate(times)
                if (start_boundary is None or observed_at >= start_boundary)
                and (end_boundary is None or observed_at <= end_boundary)
            ]
            latitude_indices = [
                index
                for index, latitude in enumerate(latitudes)
                if query["bbox"] is None
                or query["bbox"][1] <= latitude <= query["bbox"][3]
            ]
            longitude_indices = [
                index
                for index, longitude in enumerate(normalized_longitudes)
                if query["bbox"] is None
                or _longitude_in_bbox(longitude, query["bbox"][0], query["bbox"][2])
            ]

            candidate_per_variable = (
                len(time_indices) * len(latitude_indices) * len(longitude_indices)
            )
            for variable_key in resolved:
                spec = VARIABLES[variable_key]
                variable = dataset.variables[spec["source_name"]]
                values = _decode_grid_variable(np, variable)
                precision = max(
                    _decimal_places(_attribute_float(variable, "scale_factor", 1.0)),
                    _decimal_places(_attribute_float(variable, "add_offset", 0.0)),
                )
                valid_values: List[float] = []
                missing = 0
                for time_index in time_indices:
                    for latitude_index in latitude_indices:
                        for longitude_index in longitude_indices:
                            value = _finite_float(
                                values[time_index, latitude_index, longitude_index]
                            )
                            if value is None:
                                missing += 1
                                continue
                            valid_values.append(value)
                            observed_at = times[time_index]
                            latitude = latitudes[latitude_index]
                            longitude = normalized_longitudes[longitude_index]
                            longitude_original = longitudes[longitude_index]
                            records.append(
                                {
                                    "cell_id": _stable_id(
                                        "GRID-CELL",
                                        source["sha256"],
                                        spec["source_name"],
                                        time_index,
                                        latitude_index,
                                        longitude_index,
                                    ),
                                    "record_kind": "source_product_value",
                                    "variable": spec["canonical_name"],
                                    "source_variable": spec["source_name"],
                                    "semantic_type": spec["semantic_type"],
                                    "definition": spec["definition"],
                                    "value": value,
                                    "units": spec["units"],
                                    "observed_at": _iso(observed_at),
                                    "latitude": latitude,
                                    "longitude": longitude,
                                    "longitude_original": longitude_original,
                                    "source_indices": {
                                        "time": time_index,
                                        "latitude": latitude_index,
                                        "longitude": longitude_index,
                                    },
                                    "crs": crs,
                                    "source_sha256": source["sha256"],
                                }
                            )
                valid_count = len(valid_values)
                statistics = None
                if query["aggregation"] == "summary" and valid_values:
                    statistics = {
                        "minimum": min(valid_values),
                        "maximum": max(valid_values),
                        "mean": round(math.fsum(valid_values) / valid_count, precision),
                    }
                per_variable.append(
                    {
                        "variable": spec["canonical_name"],
                        "source_variable": spec["source_name"],
                        "semantic_type": spec["semantic_type"],
                        "definition": spec["definition"],
                        "units": spec["units"],
                        "candidate_cells": candidate_per_variable,
                        "valid_cells": valid_count,
                        "missing_cells": missing,
                        "coverage_fraction": (
                            valid_count / candidate_per_variable
                            if candidate_per_variable
                            else 0.0
                        ),
                        "statistics": statistics,
                    }
                )

        total_candidates = sum(item["candidate_cells"] for item in per_variable)
        total_valid = sum(item["valid_cells"] for item in per_variable)
        total_missing = sum(item["missing_cells"] for item in per_variable)
        return {
            "schema_version": RESULT_SCHEMA_VERSION,
            "dataset_id": GRID_DATASET_ID,
            "status": "success",
            "source": source,
            "query": query,
            "subset_reference": {
                "backend": "scipy.io.netcdf_file",
                "format": "NetCDF3",
                "xarray_compatible": True,
                "path": source["path"],
                "source_sha256": source["sha256"],
                "dimension_order": [time_name, latitude_name, longitude_name],
                "coordinate_names": coordinate_names,
                "selected_indices": {
                    "time": time_indices,
                    "latitude": latitude_indices,
                    "longitude": longitude_indices,
                },
                "selected_coordinates": {
                    "time": [_iso(times[index]) for index in time_indices],
                    "latitude": [latitudes[index] for index in latitude_indices],
                    "longitude": [
                        normalized_longitudes[index] for index in longitude_indices
                    ],
                    "longitude_original": [
                        longitudes[index] for index in longitude_indices
                    ],
                },
            },
            "summary": {
                "time_steps_selected": len(time_indices),
                "latitude_cells_selected": len(latitude_indices),
                "longitude_cells_selected": len(longitude_indices),
                "spatial_cells_selected": len(latitude_indices) * len(longitude_indices),
                "candidate_values": total_candidates,
                "valid_values": total_valid,
                "missing_values": total_missing,
                "coverage_fraction": total_valid / total_candidates if total_candidates else 0.0,
                "records_returned": len(records),
            },
            "per_variable": per_variable,
            "records": records,
            "limitations": [
                "The result covers only the supplied local file and selected cells.",
                "Heat-stress products are not coral ecological response observations.",
                "The subset summary does not establish a causal relationship.",
            ],
        }


def inspect_grid_file(path: Path) -> Dict[str, Any]:
    return LocalNetCDFGridSource(path).inspect()


def query_grid_file(
    path: Path,
    *,
    variables: Sequence[str],
    bbox: Optional[Sequence[float]] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    aggregation: str = "summary",
) -> Dict[str, Any]:
    return LocalNetCDFGridSource(path).query(
        variables=variables,
        bbox=bbox,
        start_date=start_date,
        end_date=end_date,
        aggregation=aggregation,
    )


def write_grid_result(path: Path, result: Mapping[str, Any]) -> Path:
    output = Path(path)
    if output.exists():
        raise GridAdapterError(f"Refusing to overwrite existing output: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    if temporary.exists():
        raise GridAdapterError(f"Temporary output already exists: {temporary}")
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
        raise GridAdapterError(
            "Grid NetCDF support requires the optional observations dependencies; "
            "install oceangraph-cli[observations]."
        ) from exc
    return np, netcdf_file


def _validate_source_path(path: Path) -> Path:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"Grid NetCDF file not found: {source}")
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


def _coordinate_names(dataset: Any) -> Dict[str, str]:
    names: Dict[str, str] = {}
    for role, aliases in COORDINATE_ALIASES.items():
        matches = [name for name in aliases if name in dataset.variables]
        if not matches:
            raise GridAdapterError(f"Grid file is missing a {role} coordinate variable.")
        names[role] = matches[0]
        if tuple(dataset.variables[matches[0]].dimensions) != (matches[0],):
            raise GridAdapterError(
                f"Coordinate {matches[0]!r} must use its matching one-dimensional axis."
            )
    return names


def _validate_crs(dataset: Any) -> str:
    raw_value = getattr(dataset, "geospatial_bounds_crs", None)
    if raw_value is None:
        raise GridAdapterError("Grid file is missing geospatial_bounds_crs.")
    value = _decode_attribute(raw_value)
    normalized = value.upper().replace(" ", "")
    if normalized not in {"EPSG:4326", "OGC:CRS84"}:
        raise GridAdapterError(f"Unsupported grid CRS: {value!r}.")
    return value


def _available_variable_definitions(dataset: Any) -> List[Dict[str, Any]]:
    available = []
    for key, spec in VARIABLES.items():
        source_name = spec["source_name"]
        if source_name not in dataset.variables:
            continue
        variable = dataset.variables[source_name]
        available.append(
            {
                "key": key,
                "canonical_name": spec["canonical_name"],
                "source_name": source_name,
                "semantic_type": spec["semantic_type"],
                "definition": spec["definition"],
                "units": spec["units"],
                "source_units": _decode_attribute(getattr(variable, "units", "")),
                "scale_factor": _attribute_float(variable, "scale_factor", 1.0),
                "add_offset": _attribute_float(variable, "add_offset", 0.0),
            }
        )
    if not available:
        raise GridAdapterError("Grid file contains none of the supported product variables.")
    return available


def _normalize_query(
    *,
    variables: Sequence[str],
    bbox: Optional[Sequence[float]],
    start_date: Optional[str],
    end_date: Optional[str],
    aggregation: str,
) -> Dict[str, Any]:
    if not variables:
        raise GridAdapterError("At least one variable is required.")
    normalized_variables: List[str] = []
    for value in variables:
        key = _resolve_variable(value)
        canonical = VARIABLES[key]["canonical_name"]
        if canonical not in normalized_variables:
            normalized_variables.append(canonical)
    normalized_bbox = None
    if bbox is not None:
        if len(bbox) != 4:
            raise GridAdapterError("bbox must contain west south east north.")
        normalized_bbox = [float(value) for value in bbox]
        west, south, east, north = normalized_bbox
        if not (-180 <= west <= 180 and -180 <= east <= 180):
            raise GridAdapterError("bbox longitude must be between -180 and 180.")
        if not (-90 <= south <= north <= 90):
            raise GridAdapterError("bbox latitude bounds are invalid.")
    start = _parse_query_date(start_date, "start_date") if start_date else None
    end = _parse_query_date(end_date, "end_date") if end_date else None
    if start and end and start > end:
        raise GridAdapterError("start_date must be on or before end_date.")
    if aggregation not in {"summary", "none"}:
        raise GridAdapterError("aggregation must be summary or none.")
    return {
        "variables": normalized_variables,
        "bbox": normalized_bbox,
        "start_date": start.isoformat() if start else None,
        "end_date": end.isoformat() if end else None,
        "aggregation": aggregation,
    }


def _resolve_variable(value: str) -> str:
    normalized = _normalize_token(value)
    for key, spec in VARIABLES.items():
        candidates = set(spec["aliases"]) | {
            key,
            spec["canonical_name"],
            spec["source_name"],
        }
        if normalized in {_normalize_token(candidate) for candidate in candidates}:
            return key
    raise GridAdapterError(
        f"Unsupported grid variable {value!r}; choose sst, ssta, hotspot, or dhw."
    )


def _normalize_token(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _validate_requested_variables(
    dataset: Any,
    resolved: Sequence[str],
    *,
    expected_dimensions: Sequence[str],
) -> None:
    for key in resolved:
        spec = VARIABLES[key]
        name = spec["source_name"]
        if name not in dataset.variables:
            raise GridAdapterError(f"Grid file cannot provide {key}; missing {name}.")
        variable = dataset.variables[name]
        if tuple(variable.dimensions) != tuple(expected_dimensions):
            raise GridAdapterError(
                f"{name} dimensions must be {tuple(expected_dimensions)!r}; "
                f"found {tuple(variable.dimensions)!r}."
            )
        source_units = _decode_attribute(getattr(variable, "units", ""))
        if _normalize_token(source_units) != _normalize_token(spec["units"]):
            raise GridAdapterError(
                f"{name} units {source_units!r} do not match expected {spec['units']!r}."
            )


def _coordinate_values(np: Any, variable: Any) -> List[float]:
    values = np.asarray(variable[:], dtype=float)
    if values.ndim != 1:
        raise GridAdapterError(f"Coordinate {variable._name!r} must be one-dimensional.")
    result = [_finite_float(value) for value in values]
    if any(value is None for value in result):
        raise GridAdapterError(f"Coordinate {variable._name!r} contains missing values.")
    return [float(value) for value in result]


def _validate_coordinate(values: Sequence[float], name: str) -> None:
    if not values:
        raise GridAdapterError(f"{name} coordinate is empty.")
    _orientation(values)
    if name == "latitude" and any(value < -90 or value > 90 for value in values):
        raise GridAdapterError("latitude coordinate is outside -90..90.")
    if name == "longitude" and any(value < -180 or value > 360 for value in values):
        raise GridAdapterError("longitude coordinate is outside -180..360.")


def _orientation(values: Sequence[float]) -> str:
    if len(values) < 2:
        return "single"
    if all(left < right for left, right in zip(values, values[1:])):
        return "ascending"
    if all(left > right for left, right in zip(values, values[1:])):
        return "descending"
    raise GridAdapterError("Coordinate values must be strictly monotonic.")


def _decode_time_coordinate(np: Any, variable: Any) -> List[datetime]:
    calendar = _decode_attribute(getattr(variable, "calendar", "standard")).lower()
    if calendar not in {"standard", "gregorian", "proleptic_gregorian"}:
        raise GridAdapterError(f"Unsupported time calendar: {calendar!r}.")
    units = _decode_attribute(getattr(variable, "units", ""))
    match = re.search(
        r"^(days|hours)\s+since\s+(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}:\d{2}))?",
        units,
        flags=re.IGNORECASE,
    )
    if not match:
        raise GridAdapterError(f"Unsupported time units: {units!r}.")
    clock = match.group(3) or "00:00:00"
    origin = datetime.fromisoformat(f"{match.group(2)}T{clock}").replace(tzinfo=timezone.utc)
    multiplier = 86400 if match.group(1).lower() == "days" else 3600
    values = _coordinate_values(np, variable)
    decoded = [origin + timedelta(seconds=value * multiplier) for value in values]
    _orientation([value.timestamp() for value in decoded])
    return decoded


def _decode_grid_variable(np: Any, variable: Any):
    raw = np.asarray(variable[:])
    if raw.ndim != 3:
        raise GridAdapterError(f"Grid variable {variable._name!r} must be three-dimensional.")
    numeric = raw.astype(float)
    valid = np.isfinite(numeric)
    for attribute in ("_FillValue", "missing_value"):
        missing = getattr(variable, attribute, None)
        if missing is not None:
            valid &= ~np.isclose(numeric, float(missing), equal_nan=False)
    valid_min = getattr(variable, "valid_min", None)
    valid_max = getattr(variable, "valid_max", None)
    if valid_min is not None:
        valid &= numeric >= float(valid_min)
    if valid_max is not None:
        valid &= numeric <= float(valid_max)
    scale = _attribute_float(variable, "scale_factor", 1.0)
    offset = _attribute_float(variable, "add_offset", 0.0)
    precision = max(_decimal_places(scale), _decimal_places(offset))
    decoded = np.round(numeric * scale + offset, precision)
    decoded[~valid] = np.nan
    return decoded


def _decode_attribute(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("ascii", errors="ignore")
    return str(value)


def _attribute_float(variable: Any, name: str, default: float) -> float:
    value = getattr(variable, name, default)
    return float(_decode_attribute(value))


def _decimal_places(value: float) -> int:
    return max(0, -Decimal(str(value)).as_tuple().exponent)


def _parse_query_date(value: str, name: str):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise GridAdapterError(f"{name} must use YYYY-MM-DD.") from exc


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


def _longitude_in_bbox(longitude: float, west: float, east: float) -> bool:
    return west <= longitude <= east if west <= east else longitude >= west or longitude <= east


def _finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _finite_float(value: Any) -> Optional[float]:
    return float(value) if _finite(value) else None


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _stable_id(prefix: str, *parts: Any) -> str:
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"{prefix}-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]}"
