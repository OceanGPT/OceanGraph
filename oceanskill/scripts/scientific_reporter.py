#!/usr/bin/env python3
"""Deterministic report-package and save helpers for OceanSkill."""

import json
import math
import os
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, Optional


VARIABLE_ALIASES = {
    "sst": ["SST", "sea surface temperature"],
    "thetao": ["THETAO", "upper-ocean temperature", "potential temperature"],
    "so": ["salinity", "surface salinity"],
    "zos": ["ZOS", "sea surface height", "model sea surface height"],
    "uo": ["UO", "zonal current", "zonal surface current"],
    "vo": ["VO", "meridional current", "meridional surface current"],
    "surface_current_speed": ["surface current speed", "current speed"],
}

REQUESTED_VARIABLE_MAP = {
    "sea surface temperature": ["sst"],
    "sst": ["sst"],
    "subsurface temperature": ["thetao"],
    "upper-ocean temperature": ["thetao"],
    "potential temperature": ["thetao"],
    "thetao": ["thetao"],
    "salinity": ["so"],
    "surface salinity": ["so"],
    "so": ["so"],
    "sea surface height": ["zos"],
    "ssh": ["zos"],
    "zos": ["zos"],
    "surface currents": ["surface_current_speed", "uo", "vo"],
    "surface current": ["surface_current_speed", "uo", "vo"],
    "current speed": ["surface_current_speed"],
    "surface current speed": ["surface_current_speed"],
    "zonal current": ["uo"],
    "meridional current": ["vo"],
    "uo": ["uo"],
    "vo": ["vo"],
}

VARIABLE_ORDER = ["sst", "thetao", "so", "zos", "surface_current_speed", "uo", "vo"]
NUMBER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?(?![A-Za-z0-9_])"
)


def resolve_report_output_dir() -> Path:
    """Resolve and create the OceanSkill report output directory."""
    report_dir = Path(os.environ.get(
        "OCEAN_FORECAST_REPORTS_DIR",
        str(Path.cwd() / "reports"),
    ))
    report_dir.mkdir(parents=True, exist_ok=True)
    return report_dir


def validate_date_format(date_str: str) -> bool:
    """Return True when date_str is YYYY-MM-DD."""
    try:
        datetime.strptime(str(date_str), "%Y-%m-%d")
        return True
    except (TypeError, ValueError):
        return False


def _sanitize_evidence_context_for_public_report(evidence_context: str) -> str:
    """Remove internal product labels from report-facing evidence context."""
    replacements = [
        (r"\bOceanGraph\s+Knowledge\s+Background\b", "Ocean-Domain Knowledge Background"),
        (r"\bOceanGraph\s+evidence\b", "scientific evidence"),
        (r"\bOceanGraph\b", "the ocean-domain evidence system"),
    ]
    text = str(evidence_context or "")
    for pattern, replacement in replacements:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text.strip()


def _sanitize_public_report_text(report_text: str) -> str:
    """Remove internal product labels before saving public report Markdown."""
    replacements = [
        (r"\bOceanGraph\s+Knowledge\s+Background\b", "ocean-domain knowledge background"),
        (r"\bOceanGraph\s+evidence\b", "scientific evidence"),
        (r"\bOceanGraph\b", "the ocean-domain evidence system"),
        (r"OceanGraph知识背景", "海洋领域知识背景"),
        (r"OceanGraph证据", "科学证据"),
        (r"OceanGraph", "海洋领域证据系统"),
    ]
    text = str(report_text or "")
    for pattern, replacement in replacements:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text.strip()


def _load_json_like(value: Any, *, label: str) -> Dict[str, Any]:
    """Load a JSON object from a dict, JSON string, or file path."""
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, Path):
        return json.loads(value.read_text(encoding="utf-8"))
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError(f"{label} is empty.")
        if not stripped.startswith(("{", "[")):
            possible_path = Path(stripped)
            if possible_path.exists() and possible_path.is_file():
                return json.loads(possible_path.read_text(encoding="utf-8"))
        return json.loads(stripped)
    raise TypeError(f"{label} must be a dict, JSON string, or JSON file path.")


def _normalize_forecast_scope(forecast_scope: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not forecast_scope:
        return {
            "scope_type": "global",
            "region_name": "Global",
            "region_query_name": "Global Ocean",
            "region_slug": "global",
            "bbox": None,
        }
    scope = dict(forecast_scope)
    scope_type = str(scope.get("scope_type") or "global")
    region_name = scope.get("region_name") or (
        "Global" if scope_type == "global" else "custom regional domain"
    )
    region_slug = scope.get("region_slug")
    if not region_slug:
        region_slug = (
            re.sub(r"[^A-Za-z0-9]+", "_", str(region_name)).strip("_").lower()
            or "custom_region"
        )
    return {
        **scope,
        "scope_type": scope_type,
        "region_name": region_name,
        "region_query_name": scope.get("region_query_name") or region_name,
        "region_slug": region_slug,
        "bbox": scope.get("bbox"),
    }


def _single_day_report_stem(
    init_date: str,
    target_date: str,
    lead_days: Optional[int],
    scope: Dict[str, Any],
) -> str:
    init_clean = str(init_date or "initNA").replace("-", "")
    target_clean = str(target_date or "targetNA").replace("-", "")
    lead_text = f"lead{int(lead_days)}d" if lead_days is not None else "leadNA"
    scope_slug = scope.get("region_slug") or "global"
    return f"DeepResearch_{init_clean}_to_{target_clean}_{lead_text}_{scope_slug}"


def _multi_day_report_stem(init_date: str, target_dates: list, scope: Dict[str, Any]) -> str:
    first = str(target_dates[0]).replace("-", "") if target_dates else "startNA"
    last = str(target_dates[-1]).replace("-", "") if target_dates else "endNA"
    scope_slug = scope.get("region_slug") or "global"
    return f"DeepResearch_{str(init_date).replace('-', '')}_to_{first}_{last}_{scope_slug}"


def _scope_text(scope: Dict[str, Any]) -> Dict[str, str]:
    if scope.get("scope_type") == "regional":
        region = scope.get("region_name") or "custom regional domain"
        bbox = scope.get("bbox") or {}
        bbox_text = (
            f"lon {bbox.get('lon_min')}~{bbox.get('lon_max')}, "
            f"lat {bbox.get('lat_min')}~{bbox.get('lat_max')}"
        )
        return {
            "title": f"{region} Short-Range Ocean Forecast Assessment Report",
            "scope_line": f"{region} ({bbox_text})",
        }
    return {
        "title": "Global Short-Range Ocean Forecast Assessment Report",
        "scope_line": "Global Ocean",
    }


def _validate_single_day_inputs(
    *,
    target_date: str,
    evidence_context: str,
    forecast_highlights: str,
    image_paths: Dict[str, str],
    init_date: Optional[str],
    lead_days: Optional[int],
) -> None:
    if not target_date or not validate_date_format(target_date):
        raise ValueError(f"Invalid target_date: {target_date}. Use YYYY-MM-DD.")
    if init_date is not None and not validate_date_format(init_date):
        raise ValueError(f"Invalid init_date: {init_date}. Use YYYY-MM-DD.")
    if lead_days is not None and int(lead_days) <= 0:
        raise ValueError(f"Invalid lead_days: {lead_days}.")
    if not evidence_context or not str(evidence_context).strip():
        raise ValueError("evidence_context is required.")
    if not forecast_highlights or not str(forecast_highlights).strip():
        raise ValueError("forecast_highlights is required.")
    if not isinstance(image_paths, dict):
        raise ValueError("image_paths must be a dict.")
    for key in ("sst", "dynamics", "hazard"):
        if key not in image_paths or not image_paths[key]:
            raise ValueError(f"image_paths missing required key: {key}")


def _longitude_in_bbox(lon: float, lon_min: float, lon_max: float) -> bool:
    lon = ((float(lon) + 180.0) % 360.0) - 180.0
    lon_min = ((float(lon_min) + 180.0) % 360.0) - 180.0
    lon_max = ((float(lon_max) + 180.0) % 360.0) - 180.0
    if lon_min <= lon_max:
        return lon_min <= lon <= lon_max
    return lon >= lon_min or lon <= lon_max


def _load_ocean_field_summary(value: Any) -> Dict[str, Any]:
    summary = _load_json_like(value, label="ocean_field_summary")
    if summary.get("schema_version") != "ocean_field_summary.v1":
        raise ValueError(
            "ocean_field_summary.schema_version must be 'ocean_field_summary.v1'."
        )
    return summary


def validate_ocean_field_summary_integrity(ocean_field_summary: Any) -> Dict[str, Any]:
    """Validate statistical and spatial relationships in a field summary."""
    summary = _load_ocean_field_summary(ocean_field_summary)
    errors: list[str] = []
    warnings: list[str] = []
    bbox = ((summary.get("scope") or {}).get("bbox") or {})
    ordered = ["min", "p05", "p10", "p25", "p50", "p75", "p90", "p95", "max"]
    variables = summary.get("variables") if isinstance(summary.get("variables"), dict) else {}

    for variable, data in variables.items():
        if not isinstance(data, dict):
            errors.append(f"{variable}: variable payload must be an object")
            continue
        stats = data.get("statistics") if isinstance(data.get("statistics"), dict) else {}
        sequence = [(key, stats.get(key)) for key in ordered if isinstance(stats.get(key), (int, float))]
        for (left_key, left), (right_key, right) in zip(sequence, sequence[1:]):
            if float(left) > float(right):
                errors.append(f"{variable}: {left_key} exceeds {right_key}")
        if all(isinstance(stats.get(key), (int, float)) for key in ("min", "mean", "max")):
            if not float(stats["min"]) <= float(stats["mean"]) <= float(stats["max"]):
                errors.append(f"{variable}: mean lies outside min/max")
        if not stats.get("valid_count"):
            errors.append(f"{variable}: valid_count must be positive")

        for label, expected_key in (("maximum", "max"), ("minimum", "min")):
            point = data.get(label)
            if not isinstance(point, dict):
                continue
            if all(key in bbox for key in ("lon_min", "lon_max", "lat_min", "lat_max")):
                lon, lat = point.get("lon"), point.get("lat")
                if isinstance(lon, (int, float)) and not _longitude_in_bbox(
                    lon, bbox["lon_min"], bbox["lon_max"]
                ):
                    errors.append(f"{variable}: {label} longitude is outside bbox")
                if isinstance(lat, (int, float)) and not (
                    float(bbox["lat_min"]) <= float(lat) <= float(bbox["lat_max"])
                ):
                    errors.append(f"{variable}: {label} latitude is outside bbox")
            if isinstance(point.get("value"), (int, float)) and isinstance(
                stats.get(expected_key), (int, float)
            ):
                tolerance = max(1e-5, abs(float(stats[expected_key])) * 1e-4)
                if abs(float(point["value"]) - float(stats[expected_key])) > tolerance:
                    warnings.append(
                        f"{variable}: {label} point value differs from statistics.{expected_key}"
                    )

    return {
        "success": not errors,
        "errors": errors,
        "warnings": warnings,
        "variable_count": len(variables),
        "schema_version": summary.get("schema_version"),
    }


def _normalize_requested_variables(requested_variables: Optional[list]) -> list[str]:
    normalized: list[str] = []
    raw_values = list(requested_variables or [])
    for raw_value in raw_values:
        key = " ".join(str(raw_value or "").casefold().split())
        mapped = REQUESTED_VARIABLE_MAP.get(key)
        if mapped is None and key in VARIABLE_ALIASES:
            mapped = [key]
        for variable in mapped or []:
            if variable not in normalized:
                normalized.append(variable)
    if raw_values and not normalized:
        raise ValueError(f"Unsupported requested_variables: {raw_values}")
    return normalized


def _report_number(value: Any) -> str:
    try:
        return f"{float(value):.3g}"
    except (TypeError, ValueError):
        return str(value)


def _report_value(value: Any, unit: str) -> str:
    rendered = _report_number(value)
    return f"{rendered} {unit}" if unit else rendered


def _forecast_percentile_interval(stats: Dict[str, Any]) -> tuple[str, Any, str, Any]:
    for lower_key, upper_key in (("p10", "p90"), ("p05", "p95")):
        lower = stats.get(lower_key)
        upper = stats.get(upper_key)
        if lower is not None and upper is not None:
            return lower_key.upper(), lower, upper_key.upper(), upper
    return "MIN", stats.get("min"), "MAX", stats.get("max")


def _current_mean_direction(variable: str, value: Any) -> str:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return ""
    if variable == "uo":
        return "eastward" if numeric >= 0 else "westward"
    if variable == "vo":
        return "northward" if numeric >= 0 else "southward"
    return ""


def _build_requested_variable_summaries(
    ocean_field_summary: Dict[str, Any],
    requested_variables: list[str],
) -> list[Dict[str, Any]]:
    variables = ocean_field_summary.get("variables") or {}
    summaries: list[Dict[str, Any]] = []
    for variable in requested_variables:
        data = variables.get(variable)
        if not isinstance(data, dict) or not isinstance(data.get("statistics"), dict):
            raise ValueError(f"ocean_field_summary is missing requested variable: {variable}")
        stats = data["statistics"]
        if not stats.get("valid_count") or stats.get("mean") is None:
            raise ValueError(
                f"ocean_field_summary has no usable values for requested variable: {variable}"
            )
        quadrants = {
            str(name): values.get("mean")
            for name, values in (data.get("quadrants") or {}).items()
            if isinstance(values, dict) and isinstance(values.get("mean"), (int, float))
        }
        high_region = max(quadrants, key=quadrants.get) if quadrants else None
        low_region = min(quadrants, key=quadrants.get) if quadrants else None
        lower_label, lower, upper_label, upper = _forecast_percentile_interval(stats)
        unit = str(data.get("unit") or "").strip()
        display_name = VARIABLE_ALIASES.get(variable, [variable])[-1]
        mean_direction = _current_mean_direction(variable, stats.get("mean"))
        summaries.append({
            "variable": variable,
            "display_name": display_name,
            "unit": unit,
            "mean": stats.get("mean"),
            "mean_direction": mean_direction or None,
            "percentile_interval": {
                "lower_label": lower_label,
                "lower_value": lower,
                "upper_label": upper_label,
                "upper_value": upper,
            },
            "spatial_contrast": {
                "low_region": low_region,
                "low_value": quadrants.get(low_region) if low_region else None,
                "high_region": high_region,
                "high_value": quadrants.get(high_region) if high_region else None,
            },
            "report_sentence": (
                f"{display_name} has a mean of {_report_value(stats.get('mean'), unit)}"
                + (f" ({mean_direction})" if mean_direction else "")
                + (
                    f", with a {lower_label}-{upper_label} interval of "
                    f"{_report_value(lower, unit)} to {_report_value(upper, unit)}"
                    if lower is not None and upper is not None else ""
                )
                + (
                    f" and quadrant means ranging from {_report_value(quadrants[low_region], unit)} "
                    f"in the {low_region} to {_report_value(quadrants[high_region], unit)} "
                    f"in the {high_region}."
                    if low_region and high_region else "."
                )
            ),
        })
    return summaries


def _exact_number(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Expected a finite numeric value, got: {value!r}")
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        raise ValueError(f"Expected a finite numeric value, got: {value!r}")
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _exact_value(value: Any, unit: str) -> str:
    rendered = _exact_number(value)
    return f"{rendered} {unit}" if unit else rendered


def _build_required_quantitative_table(
    requested_variable_summaries: list[Dict[str, Any]],
) -> Dict[str, Any]:
    if not requested_variable_summaries:
        raise ValueError("At least one requested variable is required for the quantitative table.")
    rows: list[Dict[str, str]] = []
    markdown_rows = [
        "| Variable | Mean | Forecast interval | Lowest subregion | Highest subregion |",
        "|---|---:|---:|---:|---:|",
    ]
    for item in requested_variable_summaries:
        unit = str(item.get("unit") or "")
        interval = item.get("percentile_interval") or {}
        spatial = item.get("spatial_contrast") or {}
        lower_value = interval.get("lower_value")
        upper_value = interval.get("upper_value")
        low_value = spatial.get("low_value")
        high_value = spatial.get("high_value")
        if any(value is None for value in (item.get("mean"), lower_value, upper_value)):
            raise ValueError(
                f"Requested variable lacks exact table values: {item.get('variable')}"
            )
        interval_text = (
            f"{interval.get('lower_label')} {_exact_value(lower_value, unit)} to "
            f"{interval.get('upper_label')} {_exact_value(upper_value, unit)}"
        )
        low_text = (
            f"{spatial.get('low_region')}: {_exact_value(low_value, unit)}"
            if spatial.get("low_region") and low_value is not None
            else "NA"
        )
        high_text = (
            f"{spatial.get('high_region')}: {_exact_value(high_value, unit)}"
            if spatial.get("high_region") and high_value is not None
            else "NA"
        )
        row = {
            "variable": str(item.get("variable") or ""),
            "display_name": str(item.get("display_name") or item.get("variable") or ""),
            "mean": _exact_value(item.get("mean"), unit),
            "forecast_interval": interval_text,
            "lowest_subregion": low_text,
            "highest_subregion": high_text,
        }
        rows.append(row)
        markdown_rows.append(
            "| {display_name} (`{variable}`) | {mean} | {forecast_interval} | "
            "{lowest_subregion} | {highest_subregion} |".format(**row)
        )
    return {
        "precision_policy": "verbatim_values_from_ocean_field_summary",
        "rows": rows,
        "markdown": "\n".join(markdown_rows),
    }


def _normalize_historical_comparison(
    historical_comparison: Any,
    *,
    init_date: Optional[str],
) -> Dict[str, str]:
    if historical_comparison is None:
        raise ValueError("historical_comparison is required for a forecast report.")
    if not init_date or not validate_date_format(init_date):
        raise ValueError("A valid init_date is required for historical comparison cutoff checks.")
    comparison = _load_json_like(historical_comparison, label="historical_comparison")
    if not isinstance(comparison, dict):
        raise ValueError("historical_comparison must be a JSON object.")
    required = ("reference_period", "summary", "source_title", "source_date")
    missing = [key for key in required if not str(comparison.get(key) or "").strip()]
    if missing:
        raise ValueError(
            "historical_comparison missing required fields: " + ", ".join(missing)
        )
    source_date = str(comparison["source_date"]).strip()
    if not validate_date_format(source_date):
        raise ValueError("historical_comparison.source_date must use YYYY-MM-DD.")
    if datetime.strptime(source_date, "%Y-%m-%d") > datetime.strptime(init_date, "%Y-%m-%d"):
        raise ValueError(
            "historical_comparison.source_date must be on or before init_date."
        )
    return {
        "reference_period": str(comparison["reference_period"]).strip(),
        "summary": str(comparison["summary"]).strip(),
        "source_title": str(comparison["source_title"]).strip(),
        "source_date": source_date,
        "source_type": str(comparison.get("source_type") or "unspecified").strip(),
    }


def _historical_comparison_block(comparison: Dict[str, str]) -> str:
    return "\n".join([
        "### Historical Comparison",
        f"- Reference period or event: {comparison['reference_period']}",
        f"- Comparison: {comparison['summary']}",
        f"- Source: {comparison['source_title']}",
        f"- Source date: {comparison['source_date']}",
    ])


def _resolve_report_package_json_path(report_package_path: str) -> Path:
    path = Path(str(report_package_path or ""))
    if not path.exists() or not path.is_file():
        raise ValueError(f"Report package path does not exist: {report_package_path}")
    if path.suffix.casefold() == ".json":
        return path
    candidate = path.with_suffix(".json")
    if candidate.exists() and candidate.is_file():
        return candidate
    raise ValueError(
        "Grounding validation requires the report-package JSON path or its Markdown companion."
    )


def _normalized_number_token(token: str) -> str:
    try:
        value = Decimal(token)
    except InvalidOperation:
        return token
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


def _number_tokens(value: Any) -> set[str]:
    tokens: set[str] = set()

    def visit(item: Any) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                visit(str(key))
                visit(child)
        elif isinstance(item, (list, tuple)):
            for child in item:
                visit(child)
        elif item is not None:
            for token in NUMBER_TOKEN_RE.findall(str(item)):
                tokens.add(_normalized_number_token(token))

    visit(value)
    return tokens


def validate_report_grounding(
    report_markdown: str,
    report_package_path: str,
) -> Dict[str, Any]:
    """Validate product grounding requirements before a report is saved."""
    if not report_markdown or not str(report_markdown).strip():
        raise ValueError("report_markdown is required.")
    package_path = _resolve_report_package_json_path(report_package_path)
    package = json.loads(package_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    table = ((package.get("required_quantitative_table") or {}).get("markdown") or "").strip()
    history_block = str(package.get("required_historical_comparison_block") or "").strip()
    if not table or table not in report_markdown:
        errors.append("required quantitative table is missing or was changed")
    if not history_block or history_block not in report_markdown:
        errors.append("required historical comparison block is missing or was changed")

    allowed_numbers = _number_tokens({
        "init_date": package.get("init_date"),
        "target_date": package.get("target_date"),
        "target_dates": package.get("target_dates"),
        "lead_days": package.get("lead_days"),
        "forecast_scope": package.get("forecast_scope"),
        "requested_variable_summaries": package.get("requested_variable_summaries"),
        "required_quantitative_table": package.get("required_quantitative_table"),
        "historical_comparison": package.get("historical_comparison"),
        "evidence_context": package.get("evidence_context"),
        "forecast_highlights": package.get("forecast_highlights"),
        "ocean_field_summary": package.get("ocean_field_summary"),
        "daily_ocean_field_summaries": package.get("daily_ocean_field_summaries"),
        "figure_interpretation": package.get("figure_interpretation"),
        "writing_instructions": package.get("writing_instructions"),
    })
    report_numbers = _number_tokens(report_markdown)
    unmatched_numbers = sorted(report_numbers - allowed_numbers)
    if unmatched_numbers:
        errors.append(
            "report contains numerical values absent from the prepared package: "
            + ", ".join(unmatched_numbers)
        )
    return {
        "success": not errors,
        "errors": errors,
        "unmatched_numerical_tokens": unmatched_numbers,
        "report_package_json_path": str(package_path),
        "checks": {
            "quantitative_table_verbatim": bool(table and table in report_markdown),
            "historical_comparison_verbatim": bool(history_block and history_block in report_markdown),
            "numerical_values_from_package": not unmatched_numbers,
        },
    }


def _build_single_day_instructions(
    *,
    target_date: str,
    init_date: Optional[str],
    lead_days: Optional[int],
    image_paths: Dict[str, str],
    scope: Dict[str, Any],
    requested_variables: list[str],
    required_quantitative_table: str,
    required_historical_comparison_block: str,
) -> str:
    text = _scope_text(scope)
    init_text = init_date or "not provided"
    lead_text = f"{lead_days} days" if lead_days is not None else "not provided"
    requested_text = ", ".join(requested_variables) or "variables stated by the user"
    scope_rule = (
        "Treat the requested region as the analytical subject; use global values only when they provide useful comparison."
        if scope.get("scope_type") == "regional"
        else "Use global statistics and clearly identified regional contrasts when they improve interpretation."
    )
    return f"""# Report Writing Instructions

Write the final ocean forecast report from the prepared artifacts.

## Report Metadata

- Title: {text['title']}
- Initialization date: {init_text}
- Valid date: {target_date}
- Forecast lead: {lead_text}
- Forecast scope: {text['scope_line']}
- Requested variables: {requested_text}

## Default Structure

Unless the user requested another structure, use these six sections:

1. Executive Summary
2. Key Quantitative Forecast
3. Scientific Mechanism Interpretation
4. Dynamic Field and Spatial Diagnosis
5. Operational Areas of Attention
6. Actionable Recommendations

## Writing Rules

- {scope_rule}
- Use the Structured Ocean Field Summary as the authoritative source for forecast numbers and spatial contrasts.
- Reproduce the Required Quantitative Table below verbatim. Use its exact values and units whenever the same quantities appear in prose.
- Include the Required Historical Comparison block below verbatim in the scientific interpretation.
- Identify all numerical fields as XiHe or model forecasts. Do not describe them as observations.
- Use scientific evidence for mechanisms and regional background. Include only sources that materially improve the explanation.
- Use public or event information only when it was available by the initialization date and is relevant to the requested region or basin process.
- Do not use external reporting as proof of the target-date model field.
- Separate evidence-supported mechanisms from inference and use cautious wording when linking a general mechanism to the forecast pattern.
- Restrict factual claims, values, places, events, thresholds, hazards, risk levels, and actions to content present in this package.
- Treat isolated extrema and threshold exceedances as diagnostics; do not convert them into basin-wide or operational warnings without supporting areal evidence.
- Preserve the figure paths exactly and base figure interpretation on the Figure Interpretation Summary and structured JSON, not on visual inspection.
- Keep internal workflow labels out of the public report.

## Required Quantitative Table

{required_quantitative_table}

## Required Historical Comparison

{required_historical_comparison_block}

## Figures

- SST: `{image_paths.get('sst', '')}`
- SSH and surface currents: `{image_paths.get('dynamics', '')}`
- Threshold-focused diagnostic: `{image_paths.get('hazard', '')}`
"""


def build_report_package(
    *,
    target_date: str,
    evidence_context: str,
    forecast_highlights: str,
    image_paths: Dict[str, str],
    output_dir: Optional[str] = None,
    init_date: Optional[str] = None,
    lead_days: Optional[int] = None,
    forecast_scope: Optional[Dict[str, Any]] = None,
    evidence_context_path: Optional[str] = None,
    curated_evidence_context: Optional[str] = None,
    curated_evidence_context_path: Optional[str] = None,
    query_audit_path: Optional[str] = None,
    evidence_round_paths: Optional[Dict[str, Any]] = None,
    figure_interpretation: Optional[str] = None,
    figure_interpretation_path: Optional[str] = None,
    figure_paths: Optional[list] = None,
    ocean_field_summary: Optional[Any] = None,
    ocean_field_summary_path: Optional[str] = None,
    requested_variables: Optional[list] = None,
    evidence_candidate_inventory_path: Optional[str] = None,
    evidence_query_audit_path: Optional[str] = None,
    historical_comparison: Optional[Any] = None,
    historical_comparison_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Build the inputs and output paths for a single-day forecast report."""
    _validate_single_day_inputs(
        target_date=target_date,
        evidence_context=evidence_context,
        forecast_highlights=forecast_highlights,
        image_paths=image_paths,
        init_date=init_date,
        lead_days=lead_days,
    )
    scope = _normalize_forecast_scope(forecast_scope)
    normalized_variables = _normalize_requested_variables(requested_variables)
    field_summary = None
    field_summary_integrity = None
    requested_variable_summaries: list[Dict[str, Any]] = []

    if ocean_field_summary is None and not ocean_field_summary_path:
        raise ValueError("ocean_field_summary is required for the quantitative table.")
    field_summary = _load_ocean_field_summary(
        ocean_field_summary if ocean_field_summary is not None else ocean_field_summary_path
    )
    field_summary_integrity = validate_ocean_field_summary_integrity(field_summary)
    if not field_summary_integrity["success"]:
        raise ValueError(
            "ocean_field_summary integrity validation failed: "
            + "; ".join(field_summary_integrity["errors"])
        )
    if not normalized_variables:
        available = field_summary.get("variables") or {}
        normalized_variables = [name for name in VARIABLE_ORDER if name in available]
    requested_variable_summaries = _build_requested_variable_summaries(
        field_summary, normalized_variables
    )
    required_quantitative_table = _build_required_quantitative_table(
        requested_variable_summaries
    )
    normalized_historical_comparison = _normalize_historical_comparison(
        historical_comparison
        if historical_comparison is not None
        else historical_comparison_path,
        init_date=init_date,
    )
    required_historical_comparison_block = _historical_comparison_block(
        normalized_historical_comparison
    )

    report_dir = Path(output_dir) if output_dir else resolve_report_output_dir()
    report_dir.mkdir(parents=True, exist_ok=True)
    package_dir = report_dir / "packages"
    package_dir.mkdir(parents=True, exist_ok=True)
    report_stem = _single_day_report_stem(init_date or "initNA", target_date, lead_days, scope)
    primary_report_path = report_dir / f"{report_stem}.md"
    package_md_path = package_dir / f"{report_stem}_report_package.md"
    package_json_path = package_dir / f"{report_stem}_report_package.json"

    source_evidence = (
        curated_evidence_context
        if curated_evidence_context and str(curated_evidence_context).strip()
        else evidence_context
    )
    evidence_clean = _sanitize_evidence_context_for_public_report(source_evidence)
    instructions = _build_single_day_instructions(
        target_date=target_date,
        init_date=init_date,
        lead_days=lead_days,
        image_paths=image_paths,
        scope=scope,
        requested_variables=normalized_variables,
        required_quantitative_table=required_quantitative_table["markdown"],
        required_historical_comparison_block=required_historical_comparison_block,
    )
    output_paths = {
        "primary_report_path": str(primary_report_path),
        "report_package_md_path": str(package_md_path),
        "report_package_json_path": str(package_json_path),
    }
    source_artifacts = {
        "evidence_context_path": evidence_context_path,
        "curated_evidence_context_path": curated_evidence_context_path,
        "candidate_inventory_path": evidence_candidate_inventory_path,
        "query_audit_path": evidence_query_audit_path or query_audit_path,
        "evidence_round_paths": evidence_round_paths or {},
        "figure_interpretation_path": figure_interpretation_path,
        "ocean_field_summary_path": ocean_field_summary_path,
        "historical_comparison_path": historical_comparison_path,
    }
    package = {
        "package_type": "single_day_ocean_forecast_report",
        "generated_at": datetime.now().isoformat(),
        "init_date": init_date,
        "target_date": target_date,
        "lead_days": lead_days,
        "forecast_scope": scope,
        "requested_variables": normalized_variables,
        "requested_variable_summaries": requested_variable_summaries,
        "required_quantitative_table": required_quantitative_table,
        "historical_comparison": normalized_historical_comparison,
        "required_historical_comparison_block": required_historical_comparison_block,
        "image_paths": image_paths,
        "figure_paths": figure_paths or list(image_paths.values()),
        "source_artifacts": source_artifacts,
        "field_summary_integrity": field_summary_integrity,
        "evidence_context": evidence_clean,
        "forecast_highlights": str(forecast_highlights).strip(),
        "ocean_field_summary": field_summary,
        "figure_interpretation": str(figure_interpretation or "").strip(),
        "writing_instructions": instructions,
        "output_paths": output_paths,
    }
    package_md = f"""{instructions}

## Forecast Metadata

```json
{json.dumps({
    "init_date": init_date,
    "target_date": target_date,
    "lead_days": lead_days,
    "forecast_scope": scope,
    "requested_variables": normalized_variables,
    "image_paths": image_paths,
    "source_artifacts": source_artifacts,
    "output_paths": output_paths,
}, ensure_ascii=False, indent=2)}
```

## Requested Variable Summaries

```json
{json.dumps(requested_variable_summaries, ensure_ascii=False, indent=2)}
```

## Scientific and Situational Evidence

```markdown
{evidence_clean}
```

## XiHe Forecast Highlights

```markdown
{str(forecast_highlights).strip()}
```

## Structured Ocean Field Summary

```json
{json.dumps(field_summary or {}, ensure_ascii=False, indent=2)}
```

## Figure Interpretation Summary

```markdown
{str(figure_interpretation or '').strip()}
```
"""
    package_md_path.write_text(package_md, encoding="utf-8")
    package_json_path.write_text(
        json.dumps(package, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "success": True,
        "report_package_path": str(package_md_path),
        "report_package_json_path": str(package_json_path),
        "report_path": str(primary_report_path),
        "primary_report_path": str(primary_report_path),
        "output_paths": output_paths,
        "metadata": {
            "mode": "report_package",
            "target_date": target_date,
            "init_date": init_date,
            "lead_days": lead_days,
            "forecast_scope": scope,
            "requested_variables": normalized_variables,
            "requested_variable_summary_count": len(requested_variable_summaries),
            "quantitative_table_row_count": len(required_quantitative_table["rows"]),
            "historical_comparison_source": normalized_historical_comparison["source_title"],
            "generated_at": package["generated_at"],
        },
    }


def _build_multi_day_quantitative_fields(
    *,
    init_date: str,
    target_dates: list,
    daily_ocean_field_summaries: Any,
    requested_variables: Optional[list],
    historical_comparison: Any,
    forecast_scope: Dict[str, Any],
) -> Dict[str, Any]:
    if len(set(target_dates)) != len(target_dates):
        raise ValueError("target_dates must not contain duplicate dates.")
    if not isinstance(daily_ocean_field_summaries, dict):
        raise ValueError("daily_ocean_field_summaries must map each target date to a summary or JSON path.")
    if set(daily_ocean_field_summaries) != set(target_dates):
        raise ValueError("daily_ocean_field_summaries must match target_dates exactly; missing or extra dates are not allowed.")

    scope_type = forecast_scope["scope_type"]
    report_bbox = forecast_scope.get("bbox")
    bbox_keys = ("lon_min", "lon_max", "lat_min", "lat_max")
    if scope_type == "regional":
        if not isinstance(report_bbox, dict) or any(
            isinstance(report_bbox.get(key), bool)
            or not isinstance(report_bbox.get(key), (int, float))
            or not math.isfinite(report_bbox[key])
            for key in bbox_keys
        ):
            raise ValueError("Regional forecast_scope requires a finite numeric bbox.")
        if (
            not -90 <= report_bbox["lat_min"] < report_bbox["lat_max"] <= 90
            or not all(-180 <= report_bbox[key] <= 360 for key in ("lon_min", "lon_max"))
            or report_bbox["lon_min"] == report_bbox["lon_max"]
        ):
            raise ValueError("Regional forecast_scope requires a valid bbox.")
    elif scope_type != "global" or report_bbox is not None:
        raise ValueError("Global forecast_scope must have scope_type='global' and bbox=None.")

    normalized_variables = _normalize_requested_variables(requested_variables)
    daily_summaries = {}
    integrity = {}
    variable_summaries = []
    rows = []
    markdown_rows = [
        "| Date | Variable | Mean | Forecast interval | Lowest subregion | Highest subregion |",
        "|---|---|---:|---:|---:|---:|",
    ]
    init_dt = datetime.strptime(init_date, "%Y-%m-%d")
    for target_date in target_dates:
        summary = _load_ocean_field_summary(daily_ocean_field_summaries[target_date])
        lead_days = (datetime.strptime(target_date, "%Y-%m-%d") - init_dt).days
        if summary.get("target_date") != target_date:
            raise ValueError(f"Summary target_date does not match its target_dates key: {target_date}.")
        if summary.get("init_date") != init_date:
            raise ValueError(f"Summary init_date does not match the report for {target_date}.")
        if (
            lead_days <= 0
            or type(summary.get("lead_days")) is not int
            or summary["lead_days"] != lead_days
        ):
            raise ValueError(f"Summary lead_days must match its target_date and init_date for {target_date}.")
        summary_scope = summary.get("scope") or {}
        if not isinstance(summary_scope, dict) or summary_scope.get("type") != scope_type:
            raise ValueError(f"Summary scope.type does not match forecast_scope for {target_date}.")
        summary_bbox = summary_scope.get("bbox")
        if scope_type == "global":
            bbox_matches = summary_bbox is None
        else:
            bbox_matches = isinstance(summary_bbox, dict) and all(
                not isinstance(summary_bbox.get(key), bool)
                and isinstance(summary_bbox.get(key), (int, float))
                and summary_bbox[key] == report_bbox[key]
                for key in bbox_keys
            )
        if not bbox_matches:
            raise ValueError(f"Summary scope.bbox does not match forecast_scope for {target_date}.")
        result = validate_ocean_field_summary_integrity(summary)
        if not result["success"]:
            raise ValueError(
                f"ocean_field_summary integrity validation failed for {target_date}: "
                + "; ".join(result["errors"])
            )
        if not normalized_variables:
            available = summary.get("variables") or {}
            normalized_variables = [name for name in VARIABLE_ORDER if name in available]
        summaries = _build_requested_variable_summaries(summary, normalized_variables)
        daily_table = _build_required_quantitative_table(summaries)
        for row in daily_table["rows"]:
            row = {"target_date": target_date, **row}
            rows.append(row)
            markdown_rows.append(
                "| {target_date} | {display_name} (`{variable}`) | {mean} | {forecast_interval} | "
                "{lowest_subregion} | {highest_subregion} |".format(**row)
            )
        variable_summaries.extend({"target_date": target_date, **item} for item in summaries)
        daily_summaries[target_date] = summary
        integrity[target_date] = result

    comparison = _normalize_historical_comparison(historical_comparison, init_date=init_date)
    return {
        "requested_variables": normalized_variables,
        "requested_variable_summaries": variable_summaries,
        "required_quantitative_table": {
            "precision_policy": "verbatim_values_from_ocean_field_summary",
            "rows": rows,
            "markdown": "\n".join(markdown_rows),
        },
        "daily_ocean_field_summaries": daily_summaries,
        "field_summary_integrity": integrity,
        "historical_comparison": comparison,
        "required_historical_comparison_block": _historical_comparison_block(comparison),
    }


def build_multi_day_report_package(
    *,
    init_date: str,
    target_dates: list,
    evidence_context: str,
    forecast_highlights: str,
    image_paths: Dict[str, str],
    output_dir: Optional[str] = None,
    forecast_scope: Optional[Dict[str, Any]] = None,
    evidence_context_path: Optional[str] = None,
    curated_evidence_context: Optional[str] = None,
    curated_evidence_context_path: Optional[str] = None,
    query_audit_path: Optional[str] = None,
    evidence_round_paths: Optional[Dict[str, Any]] = None,
    figure_interpretation: Optional[str] = None,
    figure_interpretation_path: Optional[str] = None,
    daily_ocean_field_summaries: Optional[Dict[str, Any]] = None,
    requested_variables: Optional[list] = None,
    historical_comparison: Optional[Any] = None,
) -> Dict[str, Any]:
    """Build a multi-day package, optionally grounded in dated daily summaries.

    Passing any quantitative parameter requires one complete summary per target
    date and a historical comparison. Omitting all three preserves legacy package
    behavior and its global evolution-figure requirements.
    """
    if not init_date or not validate_date_format(init_date):
        raise ValueError(f"Invalid init_date: {init_date}. Use YYYY-MM-DD.")
    if not target_dates or any(not validate_date_format(date) for date in target_dates):
        raise ValueError("target_dates must contain YYYY-MM-DD values.")
    if not evidence_context or not str(evidence_context).strip():
        raise ValueError("evidence_context is required.")
    if not forecast_highlights or not str(forecast_highlights).strip():
        raise ValueError("forecast_highlights is required.")
    if not isinstance(image_paths, dict):
        raise ValueError("image_paths must be a dict.")
    scope = _normalize_forecast_scope(forecast_scope)
    quantitative_requested = any(value is not None for value in (
        daily_ocean_field_summaries, requested_variables, historical_comparison
    ))
    quantitative_fields = {}
    if quantitative_requested:
        quantitative_fields = _build_multi_day_quantitative_fields(
            init_date=init_date,
            target_dates=target_dates,
            daily_ocean_field_summaries=daily_ocean_field_summaries,
            requested_variables=requested_variables,
            historical_comparison=historical_comparison,
            forecast_scope=scope,
        )
    if quantitative_requested:
        if not image_paths or any(not isinstance(path, str) or not path.strip() for path in image_paths.values()):
            raise ValueError("image_paths must contain non-empty figure paths.")
    else:
        for key in ("hovmoller", "diff", "evolution"):
            if key not in image_paths or not image_paths[key]:
                raise ValueError(f"image_paths missing required key: {key}")

    report_dir = Path(output_dir) if output_dir else resolve_report_output_dir()
    report_dir.mkdir(parents=True, exist_ok=True)
    package_dir = report_dir / "packages"
    package_dir.mkdir(parents=True, exist_ok=True)
    report_stem = _multi_day_report_stem(init_date, target_dates, scope)
    primary_report_path = report_dir / f"{report_stem}.md"
    package_md_path = package_dir / f"{report_stem}_report_package.md"
    package_json_path = package_dir / f"{report_stem}_report_package.json"

    source_evidence = (
        curated_evidence_context
        if curated_evidence_context and str(curated_evidence_context).strip()
        else evidence_context
    )
    evidence_clean = _sanitize_evidence_context_for_public_report(source_evidence)
    instructions = f"""# Multi-Day Report Writing Instructions

Write a multi-day ocean forecast report for `{target_dates[0]}` through
`{target_dates[-1]}`, initialized on `{init_date}`.

- Use only the prepared XiHe highlights, scientific evidence, structured text summaries, and figure paths.
- Distinguish the evolution across target dates from seasonal or climatic trends.
- Preserve all figure paths exactly.
- Use public or event material only when available by the initialization date and never as proof of the forecast.
- Do not invent values, hazards, events, places, or risk levels.
"""
    if quantitative_fields:
        instructions += f"""
- Use the dated Structured Ocean Field Summaries as the authoritative numeric source.
- Reproduce the Required Quantitative Table and Required Historical Comparison block below verbatim.
- Identify all numerical fields as XiHe model forecasts and use text summaries rather than visual inspection of figures.

## Required Quantitative Table

{quantitative_fields['required_quantitative_table']['markdown']}

## Required Historical Comparison

{quantitative_fields['required_historical_comparison_block']}

## Figures

""" + "\n".join(f"- {key}: `{path}`" for key, path in image_paths.items()) + "\n"
    output_paths = {
        "primary_report_path": str(primary_report_path),
        "report_package_md_path": str(package_md_path),
        "report_package_json_path": str(package_json_path),
    }
    source_artifacts = {
        "evidence_context_path": evidence_context_path,
        "curated_evidence_context_path": curated_evidence_context_path,
        "query_audit_path": query_audit_path,
        "evidence_round_paths": evidence_round_paths or {},
        "figure_interpretation_path": figure_interpretation_path,
    }
    package = {
        "package_type": "multi_day_ocean_forecast_report",
        "generated_at": datetime.now().isoformat(),
        "init_date": init_date,
        "target_dates": target_dates,
        "forecast_scope": scope,
        "image_paths": image_paths,
        "source_artifacts": source_artifacts,
        "evidence_context": evidence_clean,
        "forecast_highlights": str(forecast_highlights).strip(),
        "figure_interpretation": str(figure_interpretation or "").strip(),
        "writing_instructions": instructions,
        "output_paths": output_paths,
        **quantitative_fields,
    }
    package_md = f"""{instructions}

## Forecast Metadata

```json
{json.dumps({
    "init_date": init_date,
    "target_dates": target_dates,
    "forecast_scope": scope,
    "image_paths": image_paths,
    "source_artifacts": source_artifacts,
    "output_paths": output_paths,
}, ensure_ascii=False, indent=2)}
```

## Scientific and Situational Evidence

```markdown
{evidence_clean}
```

## XiHe Multi-Day Forecast Highlights

```markdown
{str(forecast_highlights).strip()}
```

## Figure Interpretation Summary

```markdown
{str(figure_interpretation or '').strip()}
```
"""
    if quantitative_fields:
        package_md += "\n## Dated Structured Ocean Field Summaries\n\n```json\n" + json.dumps(
            quantitative_fields["daily_ocean_field_summaries"], ensure_ascii=False, indent=2
        ) + "\n```\n"
    package_md_path.write_text(package_md, encoding="utf-8")
    package_json_path.write_text(
        json.dumps(package, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "success": True,
        "report_package_path": str(package_md_path),
        "report_package_json_path": str(package_json_path),
        "report_path": str(primary_report_path),
        "primary_report_path": str(primary_report_path),
        "output_paths": output_paths,
        "metadata": {
            "mode": "multi_day_report_package",
            "init_date": init_date,
            "target_dates": target_dates,
            "forecast_scope": scope,
            "generated_at": package["generated_at"],
        },
    }


def save_report_outputs(
    *,
    primary_markdown: str,
    secondary_markdown: Optional[str] = None,
    primary_report_path: Optional[str] = None,
    secondary_report_path: Optional[str] = None,
    report_package_path: Optional[str] = None,
    output_dir: Optional[str] = None,
    report_stem: Optional[str] = None,
    enforce_grounding: bool = True,
) -> Dict[str, Any]:
    """Validate and save reports already written by Codex."""
    if not primary_markdown or not str(primary_markdown).strip():
        raise ValueError("primary_markdown is required.")
    grounding_validation = None
    if enforce_grounding:
        if not report_package_path:
            raise ValueError(
                "report_package_path is required when enforce_grounding=True."
            )
        grounding_validation = validate_report_grounding(
            primary_markdown,
            report_package_path,
        )
        if not grounding_validation["success"]:
            raise ValueError(
                "report grounding validation failed: "
                + "; ".join(grounding_validation["errors"])
            )
    report_dir = Path(output_dir) if output_dir else resolve_report_output_dir()
    report_dir.mkdir(parents=True, exist_ok=True)
    if not primary_report_path:
        stem = report_stem or f"DeepResearch_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        primary_report_path = str(report_dir / f"{stem}.md")
    if secondary_markdown and not secondary_report_path:
        stem = report_stem or Path(primary_report_path).stem
        secondary_report_path = str(report_dir / f"{stem}_secondary.md")

    primary_text = _sanitize_public_report_text(primary_markdown)
    Path(primary_report_path).parent.mkdir(parents=True, exist_ok=True)
    Path(primary_report_path).write_text(primary_text, encoding="utf-8")
    secondary_text = None
    if secondary_markdown:
        secondary_text = _sanitize_public_report_text(secondary_markdown)
        Path(secondary_report_path).parent.mkdir(parents=True, exist_ok=True)
        Path(secondary_report_path).write_text(secondary_text, encoding="utf-8")

    report_paths = [str(primary_report_path)]
    if secondary_report_path:
        report_paths.append(str(secondary_report_path))
    return {
        "success": True,
        "primary_report_path": str(primary_report_path),
        "report_path": str(primary_report_path),
        "secondary_report_path": str(secondary_report_path) if secondary_report_path else None,
        "report_paths": report_paths,
        "report_package_path": report_package_path,
        "grounding_validation": grounding_validation,
        "primary_report_size_chars": len(primary_text),
        "secondary_report_size_chars": len(secondary_text or ""),
        "metadata": {
            "mode": "saved_report",
            "saved_at": datetime.now().isoformat(),
        },
    }


def save_codex_report_outputs(
    *,
    english_markdown: str,
    chinese_markdown: Optional[str] = None,
    english_report_path: Optional[str] = None,
    chinese_report_path: Optional[str] = None,
    report_package_path: Optional[str] = None,
    output_dir: Optional[str] = None,
    report_stem: Optional[str] = None,
    enforce_grounding: bool = True,
) -> Dict[str, Any]:
    """Compatibility wrapper for earlier bilingual OceanSkill callers."""
    return save_report_outputs(
        primary_markdown=english_markdown,
        secondary_markdown=chinese_markdown,
        primary_report_path=english_report_path,
        secondary_report_path=chinese_report_path,
        report_package_path=report_package_path,
        output_dir=output_dir,
        report_stem=report_stem,
        enforce_grounding=enforce_grounding,
    )
