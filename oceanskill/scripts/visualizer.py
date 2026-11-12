#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ocean_Data_Visualizer - Server-side execution v3.0

Single-day mode: 3 academic charts (macro_ssta / dynamics_eke_ssh / hazard_warning)
Multi-day mode: 3 evolution charts (Hovmoller / difference / SSH keyframe evolution)
"""

import argparse
import json
import os
import shlex
import sys
import time
import re
from pathlib import Path
from datetime import datetime, timedelta

from visualizer_runtime import _load_config, _config_value

def _get_viz_server_paths() -> dict:
    config = _load_config()
    return {
        "data_dir": _config_value(config, "SERVER_DATA_DIR", "SERVER_DATA_DIR"),
        "python": _config_value(config, "SERVER_PYTHON", "SERVER_PYTHON"),
    }

_viz_paths = _get_viz_server_paths()
SERVER_DATA_DIR = _viz_paths["data_dir"]
SERVER_PYTHON = _viz_paths["python"]
LOCAL_FIGURES_DIR = Path(os.environ.get(
    "OCEAN_FORECAST_REPORTS_DIR",
    str(Path.cwd() / "reports"),
)) / "figures"
SINGLE_FIGURE_PREFIXES = ["macro_ssta", "dynamics_eke_ssh", "hazard_warning"]


def _safe_slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", str(value or "").strip()).strip("_").lower()
    return slug or "custom_region"


def _display_region_label(region_name: str, region_slug: str, is_regional: bool):
    if not is_regional:
        return "Global"
    if region_name and all(ord(ch) < 128 for ch in str(region_name)):
        return str(region_name)
    return (region_slug or "custom_region").replace("_", " ").title()


def _normalize_bbox_values(lon_min=None, lon_max=None, lat_min=None, lat_max=None):
    if None in (lon_min, lon_max, lat_min, lat_max):
        return None
    try:
        lon_min = float(lon_min)
        lon_max = float(lon_max)
        lat_min = float(lat_min)
        lat_max = float(lat_max)
    except (TypeError, ValueError):
        return None
    if lat_min > lat_max:
        lat_min, lat_max = lat_max, lat_min
    return {"lon_min": lon_min, "lon_max": lon_max, "lat_min": lat_min, "lat_max": lat_max}


def _padded_bbox(bbox, pad_ratio: float = 0.06):
    if not bbox:
        return None
    lon_span = abs(float(bbox["lon_max"]) - float(bbox["lon_min"]))
    lat_span = abs(float(bbox["lat_max"]) - float(bbox["lat_min"]))
    lon_pad = max(lon_span * pad_ratio, 0.5)
    lat_pad = max(lat_span * pad_ratio, 0.5)
    return {
        "lon_min": float(bbox["lon_min"]) - lon_pad,
        "lon_max": float(bbox["lon_max"]) + lon_pad,
        "lat_min": max(-90.0, float(bbox["lat_min"]) - lat_pad),
        "lat_max": min(90.0, float(bbox["lat_max"]) + lat_pad),
    }


def _subset_bbox(da, lon_name, lat_name, bbox):
    if not bbox:
        return da
    lon_min = bbox["lon_min"]
    lon_max = bbox["lon_max"]
    lat_min = bbox["lat_min"]
    lat_max = bbox["lat_max"]
    lon_vals = da[lon_name]
    lon_data_min = float(lon_vals.min())
    lon_data_max = float(lon_vals.max())
    if lon_data_max <= 180:
        if lon_min > 180:
            lon_min -= 360
        if lon_max > 180:
            lon_max -= 360
    elif lon_min < 0:
        lon_min = lon_min % 360
        lon_max = lon_max % 360
    if lon_min <= lon_max:
        da = da.sel({lon_name: slice(lon_min, lon_max)})
    else:
        first = da.sel({lon_name: slice(lon_min, lon_data_max)})
        second = da.sel({lon_name: slice(lon_data_min, lon_max)})
        da = first.combine_first(second)
    lat_vals = da[lat_name]
    if float(lat_vals[0]) <= float(lat_vals[-1]):
        return da.sel({lat_name: slice(lat_min, lat_max)})
    return da.sel({lat_name: slice(lat_max, lat_min)})


def _finite_values(da, np):
    values = np.asarray(da.values, dtype=float)
    return values[np.isfinite(values)]


def _require_nonempty(da, np, label: str):
    if any(size == 0 for size in da.shape):
        raise ValueError(f"{label} region crop is empty; check that bbox falls within the data range")
    if _finite_values(da, np).size == 0:
        raise ValueError(f"{label} region contains no valid values")


def _target_surface_field(data_array):
    field = data_array
    for time_name in ("time", "valid_time", "time_counter"):
        if time_name in field.dims:
            field = field.isel({time_name: -1})
            break
    for depth_name in ("depth", "deptho", "olevel", "lev", "st_ocean", "z"):
        if depth_name in field.dims:
            field = field.isel({depth_name: 0})
            break
    return field


def _open_dataset_with_fallback(path):
    """Open a NetCDF file using an explicit engine fallback order."""
    import xarray as xr

    errors = []
    for engine in ("netcdf4", "h5netcdf", "scipy", "zarr"):
        try:
            return xr.open_dataset(path, engine=engine)
        except Exception as exc:  # pragma: no cover - exercised on remote env variance
            errors.append(f"{engine}: {exc}")
    print("  ⚠️  open_dataset fallback errors:", " | ".join(errors[:4]))
    return xr.open_dataset(path)


def _set_extent(ax, ccrs, bbox):
    if bbox:
        ax.set_extent([bbox["lon_min"], bbox["lon_max"], bbox["lat_min"], bbox["lat_max"]], crs=ccrs.PlateCarree())
    else:
        ax.set_global()


def _map_projection(ccrs, bbox):
    if bbox:
        lon_min = float(bbox["lon_min"])
        lon_max = float(bbox["lon_max"])
        if lon_min > lon_max or lon_max > 180 or abs(lon_max - lon_min) > 180:
            return ccrs.PlateCarree(central_longitude=180)
    return ccrs.PlateCarree()


def _decorate_map(ax, ccrs, cfeature, bbox=None, coastline_width: float = 0.8):
    _set_extent(ax, ccrs, _padded_bbox(bbox) if bbox else None)
    ax.add_feature(cfeature.LAND, facecolor="#f5f5f5", zorder=1, edgecolor="black", linewidth=0.5)
    ax.add_feature(cfeature.COASTLINE, linewidth=coastline_width, zorder=2)
    gridlines = ax.gridlines(draw_labels=True, linewidth=0.45, color="gray", alpha=0.35, linestyle="--")
    gridlines.top_labels = False
    gridlines.right_labels = False
    gridlines.xlabel_style = {"size": 8}
    gridlines.ylabel_style = {"size": 8}
    return gridlines


def _cover_land(ax, cfeature, coastline_width: float = 0.8):
    ax.add_feature(cfeature.LAND, facecolor="#f5f5f5", zorder=24, edgecolor="black", linewidth=0.5)
    ax.add_feature(cfeature.COASTLINE, linewidth=coastline_width, zorder=25)


def _figure_name(prefix: str, target_date: str, region_slug: str = None):
    return f"{prefix}_{target_date}_{region_slug}.png" if region_slug else f"{prefix}_{target_date}.png"


def _interpretation_name(target_date: str, region_slug: str = None):
    return f"figure_interpretation_{target_date}_{region_slug}.md" if region_slug else f"figure_interpretation_{target_date}.md"


def _field_summary_name(target_date: str, region_slug: str = None):
    return f"ocean_field_summary_{target_date}_{region_slug}.json" if region_slug else f"ocean_field_summary_{target_date}.json"


def _plot_bounds(data, np, lower=2, upper=98):
    values = _finite_values(data, np)
    if values.size == 0:
        raise ValueError("No valid values available for plotting")
    vmin = float(np.nanpercentile(values, lower))
    vmax = float(np.nanpercentile(values, upper))
    if not np.isfinite(vmin) or not np.isfinite(vmax):
        vmin = float(np.nanmin(values))
        vmax = float(np.nanmax(values))
    if vmin == vmax:
        delta = max(abs(vmin) * 0.01, 0.1)
        vmin -= delta
        vmax += delta
    return vmin, vmax


def _basic_stats(da, np, digits: int = 3):
    values = _finite_values(da, np)
    if values.size == 0:
        return None
    return {
        "valid_count": int(values.size),
        "mean": round(float(np.nanmean(values)), digits),
        "min": round(float(np.nanmin(values)), digits),
        "p05": round(float(np.nanpercentile(values, 5)), digits),
        "p10": round(float(np.nanpercentile(values, 10)), digits),
        "p25": round(float(np.nanpercentile(values, 25)), digits),
        "p50": round(float(np.nanpercentile(values, 50)), digits),
        "p75": round(float(np.nanpercentile(values, 75)), digits),
        "p90": round(float(np.nanpercentile(values, 90)), digits),
        "p95": round(float(np.nanpercentile(values, 95)), digits),
        "max": round(float(np.nanmax(values)), digits),
    }


def _quadrant_stats(da, np, lon_name: str, lat_name: str, digits: int = 3):
    lon_values = np.asarray(da[lon_name].values, dtype=float)
    lat_values = np.asarray(da[lat_name].values, dtype=float)
    if lon_values.ndim != 1 or lat_values.ndim != 1:
        return {}
    lon_mid = float(np.nanmedian(lon_values))
    lat_mid = float(np.nanmedian(lat_values))
    quadrants = {
        "northwest": da.where(da[lat_name] >= lat_mid, drop=True).where(da[lon_name] <= lon_mid, drop=True),
        "northeast": da.where(da[lat_name] >= lat_mid, drop=True).where(da[lon_name] > lon_mid, drop=True),
        "southwest": da.where(da[lat_name] < lat_mid, drop=True).where(da[lon_name] <= lon_mid, drop=True),
        "southeast": da.where(da[lat_name] < lat_mid, drop=True).where(da[lon_name] > lon_mid, drop=True),
    }
    return {name: _basic_stats(field, np, digits=digits) for name, field in quadrants.items()}


def _variable_summary(da, np, lon_name: str, lat_name: str, unit: str, digits: int = 3):
    return {
        "unit": unit,
        "statistics": _basic_stats(da, np, digits=digits),
        "quadrants": _quadrant_stats(da, np, lon_name, lat_name, digits=digits),
        "maximum": _extreme_point(da, np, lon_name, lat_name, mode="max"),
        "minimum": _extreme_point(da, np, lon_name, lat_name, mode="min"),
    }


def _write_ocean_field_summary(
    output_dir,
    target_date,
    init_date,
    lead_days,
    region_label,
    region_slug,
    region_bbox,
    np,
    fields,
    lon_name,
    lat_name,
):
    speed = np.sqrt(fields["uo"] ** 2 + fields["vo"] ** 2)
    variables = {
        "sst": _variable_summary(fields["sst"], np, lon_name, lat_name, "degC", digits=4),
        "thetao": _variable_summary(fields["thetao"], np, lon_name, lat_name, "degC", digits=4),
        "so": _variable_summary(fields["so"], np, lon_name, lat_name, "PSU", digits=4),
        "zos": _variable_summary(fields["zos"], np, lon_name, lat_name, "m", digits=5),
        "uo": _variable_summary(fields["uo"], np, lon_name, lat_name, "m/s", digits=5),
        "vo": _variable_summary(fields["vo"], np, lon_name, lat_name, "m/s", digits=5),
        "surface_current_speed": _variable_summary(speed, np, lon_name, lat_name, "m/s", digits=5),
    }
    summary = {
        "schema_version": "ocean_field_summary.v1",
        "statistics_policy": "bbox_finite_values_without_display_mask",
        "depth_policy": "depth_index_0_for_thetao_so_uo_vo",
        "time_policy": "last_available_time_index",
        "init_date": init_date,
        "target_date": target_date,
        "lead_days": int(lead_days),
        "scope": {
            "type": "regional" if region_bbox else "global",
            "region": region_label,
            "region_slug": region_slug,
            "bbox": region_bbox,
        },
        "variables": variables,
        "threshold_coverage_percent": {
            "sst_gt_28": _threshold_percent(fields["sst"] > 28, np),
            "sst_gt_30": _threshold_percent(fields["sst"] > 30, np),
            "speed_gt_1_0": _threshold_percent(speed > 1.0, np),
            "speed_gt_1_5": _threshold_percent(speed > 1.5, np),
            "zos_gt_0_5": _threshold_percent(fields["zos"] > 0.5, np),
            "zos_lt_minus_0_5": _threshold_percent(fields["zos"] < -0.5, np),
        },
    }
    output_path = Path(output_dir) / _field_summary_name(target_date, region_slug)
    output_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  ✅ ocean_field_summary: {output_path.name}")
    return str(output_path), summary


def _threshold_percent(mask, np):
    values = np.asarray(mask.values, dtype=float)
    valid = np.isfinite(values)
    if not valid.any():
        return None
    return round(float((values[valid] > 0).sum() / valid.sum() * 100.0), 2)


def _fmt_stats(stats, unit: str):
    if not stats:
        return "not available"
    return (
        f"mean {stats['mean']} {unit}, min {stats['min']} {unit}, "
        f"P05/P50/P95 {stats['p05']}/{stats['p50']}/{stats['p95']} {unit}, "
        f"max {stats['max']} {unit}"
    )


def _fmt_point(point, unit: str, digits: int = 3):
    if not point:
        return "not available"
    return f"{point['value']:.{digits}f} {unit} at lon {point['lon']:.2f}, lat {point['lat']:.2f}"


def _write_single_figure_interpretation(
    output_dir,
    target_date,
    init_date,
    lead_days,
    region_label,
    region_slug,
    region_bbox,
    field_summary,
    max_sst,
    min_sst,
    max_zos,
    max_speed,
    sst_color_range,
    zos_color_range,
    speed_color_range,
):
    """Write a compact text summary for discussing figures without opening PNGs."""
    interpretation_path = Path(output_dir) / _interpretation_name(target_date, region_slug)
    scope_line = (
        f"Regional scope: {region_label}; bbox lon {region_bbox['lon_min']} to {region_bbox['lon_max']}, "
        f"lat {region_bbox['lat_min']} to {region_bbox['lat_max']}."
        if region_bbox
        else "Global scope."
    )
    variables = field_summary["variables"]
    sst_stats = variables["sst"]["statistics"]
    zos_stats = variables["zos"]["statistics"]
    speed_stats = variables["surface_current_speed"]["statistics"]
    thetao_stats = variables["thetao"]["statistics"]
    salinity_stats = variables["so"]["statistics"]
    uo_stats = variables["uo"]["statistics"]
    vo_stats = variables["vo"]["statistics"]
    thresholds = field_summary["threshold_coverage_percent"]
    threshold_rows = [
        ("SST > 28 degC", thresholds["sst_gt_28"]),
        ("SST > 30 degC", thresholds["sst_gt_30"]),
        ("Speed > 1.0 m/s", thresholds["speed_gt_1_0"]),
        ("Speed > 1.5 m/s", thresholds["speed_gt_1_5"]),
        ("ZOS > 0.5 m", thresholds["zos_gt_0_5"]),
        ("ZOS < -0.5 m", thresholds["zos_lt_minus_0_5"]),
    ]
    threshold_text = "\n".join(
        f"- {label}: {value if value is not None else 'NA'}%" for label, value in threshold_rows
    )
    text = f"""# Figure Interpretation Summary

This summary is generated from XiHe NetCDF statistics and plotting parameters. Use this text for figure captions and spatial-pattern discussion without opening or visually inspecting the PNG files.

## Forecast Metadata

- Initialization date: {init_date}
- Valid date: {target_date}
- Forecast lead: {lead_days} days
- {scope_line}

## Figure 1: Sea Surface Temperature

- Figure path: `{_figure_name('macro_ssta', target_date, region_slug)}`
- Variable: sea surface temperature (SST)
- Colorbar range used for rendering: {sst_color_range[0]:.3f} to {sst_color_range[1]:.3f} degC
- Regional/global statistics: {_fmt_stats(sst_stats, 'degC')}
- Maximum SST location: {_fmt_point(max_sst, 'degC', digits=2)}
- Minimum SST location: {_fmt_point(min_sst, 'degC', digits=2)}
- Report use: discuss target-date thermal structure and regional contrasts using these statistics, not visual pixel reading.

## Additional Forecast Fields

- Subsurface temperature / THETAO at depth index 0: {_fmt_stats(thetao_stats, 'degC')}
- Surface salinity / SO at depth index 0: {_fmt_stats(salinity_stats, 'PSU')}
- Zonal surface current / UO at depth index 0: {_fmt_stats(uo_stats, 'm/s')}
- Meridional surface current / VO at depth index 0: {_fmt_stats(vo_stats, 'm/s')}
- Structured summary: `{_field_summary_name(target_date, region_slug)}`
- Report use: use these fields whenever the visible report request names salinity, subsurface temperature, or current direction/components.

## Figure 2: Dynamic Height and Surface Current

- Figure path: `{_figure_name('dynamics_eke_ssh', target_date, region_slug)}`
- Variables: model sea surface height / ZOS and surface current vectors
- ZOS colorbar range used for rendering: {zos_color_range[0]:.4f} to {zos_color_range[1]:.4f} m
- ZOS statistics: {_fmt_stats(zos_stats, 'm')}
- Surface current speed statistics: {_fmt_stats(speed_stats, 'm/s')}
- Maximum ZOS location: {_fmt_point(max_zos, 'm', digits=4)}
- Maximum speed location: {_fmt_point(max_speed, 'm/s', digits=3)}
- Report use: discuss target-date dynamic-height-related structure and current-speed focus areas using these statistics.

## Figure 3: Threshold-focused Diagnostic Map

- Figure path: `{_figure_name('hazard_warning', target_date, region_slug)}`
- Base variable: surface current speed
- Speed colorbar range used for rendering: {speed_color_range[0]:.4f} to {speed_color_range[1]:.4f} m/s
- Threshold grid-cell coverage:
{threshold_text}
- Report use: discuss operationally relevant threshold coverage without assigning unsupported risk levels.
"""
    interpretation_path.write_text(text.strip() + "\n", encoding="utf-8")
    print(f"  ✅ figure_interpretation: {interpretation_path.name}")
    return str(interpretation_path)


def _color_kwargs(TwoSlopeNorm, data, np, vcenter=None):
    vmin, vmax = _plot_bounds(data, np)
    if vcenter is not None and vmin < vcenter < vmax:
        return {"norm": TwoSlopeNorm(vmin=vmin, vcenter=vcenter, vmax=vmax)}
    return {"vmin": vmin, "vmax": vmax}


def _quiver_skip(da):
    lon_len = int(da.sizes.get("longitude", da.sizes.get("lon", 1)))
    lat_len = int(da.sizes.get("latitude", da.sizes.get("lat", 1)))
    return max(1, min(lon_len, lat_len) // 24)


def _mask_has_hits(mask, np):
    values = np.asarray(mask.values, dtype=float)
    values = values[np.isfinite(values)]
    return bool(values.size and np.nanmax(values) > 0)


def _extreme_point(da, np, lon_name: str, lat_name: str, mode: str = "max"):
    values = np.asarray(da.values, dtype=float)
    if values.size == 0 or not np.isfinite(values).any():
        return None
    flat_idx = int(np.nanargmax(values) if mode == "max" else np.nanargmin(values))
    unraveled = np.unravel_index(flat_idx, values.shape)
    point = da.isel({dim: idx for dim, idx in zip(da.dims, unraveled)})
    return {
        "lon": float(point[lon_name]),
        "lat": float(point[lat_name]),
        "value": float(point.values),
    }


def _annotate_point(ax, ccrs, point, label: str, color: str, xytext=(8, 8)):
    if not point:
        return
    transform = ccrs.PlateCarree()
    ax.scatter(
        point["lon"],
        point["lat"],
        s=42,
        marker="o",
        facecolor=color,
        edgecolor="black",
        linewidth=0.7,
        transform=transform,
        zorder=30,
    )
    ax.annotate(
        label,
        xy=(point["lon"], point["lat"]),
        xycoords=transform._as_mpl_transform(ax),
        xytext=xytext,
        textcoords="offset points",
        fontsize=8,
        weight="bold",
        color="black",
        bbox={"boxstyle": "round,pad=0.25", "facecolor": "white", "edgecolor": color, "alpha": 0.86},
        arrowprops={"arrowstyle": "-", "color": color, "lw": 0.8},
        zorder=31,
    )


def _add_threshold_legend(ax, sst_hit: bool, zos_hit: bool, speed_hit: bool, extreme_speed_hit: bool):
    from matplotlib.patches import Patch

    handles = []
    if sst_hit:
        handles.append(Patch(facecolor="red", edgecolor="red", alpha=0.45, label="SST > 28°C"))
    if zos_hit:
        handles.append(Patch(facecolor="purple", edgecolor="purple", alpha=0.28, label="ZOS > 0.5 m"))
    if speed_hit:
        handles.append(Patch(facecolor="orange", edgecolor="orange", alpha=0.35, label="Speed > 1.0 m/s"))
    if extreme_speed_hit:
        handles.append(Patch(facecolor="gold", edgecolor="goldenrod", alpha=0.45, label="Speed > 1.5 m/s check"))
    if handles:
        ax.legend(handles=handles, loc="lower left", fontsize=8, frameon=True, framealpha=0.9)


def _threshold_title(scope_label: str, target_date: str, any_hit: bool) -> str:
    if any_hit:
        return f"{scope_label} Threshold Screening (exceedance areas highlighted) - {target_date}"
    return f"{scope_label} Threshold Screening (no exceedance grid cells) - {target_date}"


def _land_mask_for_grid(lon_values, lat_values, cfeature, np):
    """
    Return True for grid cells whose center falls on land according to
    Natural Earth land polygons. Keep failures non-fatal so plotting still works
    on environments without shapely vectorized helpers.
    """
    try:
        from shapely.geometry import Point
        from shapely.prepared import prep
    except Exception:
        return None

    try:
        land_geoms = [prep(geom) for geom in cfeature.NaturalEarthFeature("physical", "land", "10m").geometries()]
    except Exception:
        try:
            land_geoms = [prep(geom) for geom in cfeature.NaturalEarthFeature("physical", "land", "50m").geometries()]
        except Exception:
            return None

    mask = np.zeros((len(lat_values), len(lon_values)), dtype=bool)
    for y_index, lat in enumerate(lat_values):
        for x_index, lon in enumerate(lon_values):
            point = Point(float(lon), float(lat))
            if any(geom.contains(point) for geom in land_geoms):
                mask[y_index, x_index] = True
    return mask


def _apply_ocean_mask(da, lon_name, lat_name, cfeature, np):
    lon_values = np.asarray(da[lon_name].values, dtype=float)
    lat_values = np.asarray(da[lat_name].values, dtype=float)
    if lon_values.ndim != 1 or lat_values.ndim != 1:
        return da
    land_mask = _land_mask_for_grid(lon_values, lat_values, cfeature, np)
    if land_mask is None:
        return da
    return da.where(~land_mask)


def _normalize_region_text(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()
    return re.sub(r"\s+", " ", text)


def _marine_region_geometries(region_name, region_slug):
    """
    Try to find a named marine polygon in Natural Earth instead of treating a
    regional request as a plain rectangular bbox. This keeps the implementation
    generic: if the requested sea/bay/gulf exists in Natural Earth, we mask to
    that feature; otherwise the caller falls back to bbox + land masking.
    """
    terms = {
        _normalize_region_text(region_name),
        _normalize_region_text(str(region_slug or "").replace("_", " ")),
    }
    terms = {term for term in terms if term}
    if not terms:
        return []

    try:
        import cartopy.io.shapereader as shpreader
    except Exception:
        return []

    selected = []
    for resolution in ("10m", "50m"):
        try:
            path = shpreader.natural_earth(
                resolution=resolution,
                category="physical",
                name="geography_marine_polys",
            )
            reader = shpreader.Reader(path)
        except Exception:
            continue

        for record in reader.records():
            attributes = record.attributes or {}
            names = []
            for key, value in attributes.items():
                if value is None:
                    continue
                key_text = str(key).lower()
                if "name" in key_text or key_text in {"featurecla", "label"}:
                    names.append(_normalize_region_text(value))
            names = [name for name in names if name]
            if any(term == name or term in name or name in term for term in terms for name in names):
                selected.append(record.geometry)

        if selected:
            break

    return selected


def _marine_region_mask_for_grid(lon_values, lat_values, region_name, region_slug, np):
    try:
        from shapely.geometry import Point
        from shapely.prepared import prep
    except Exception:
        return None

    geometries = _marine_region_geometries(region_name, region_slug)
    if not geometries:
        return None

    prepared = [prep(geom) for geom in geometries if geom is not None and not geom.is_empty]
    if not prepared:
        return None

    mask = np.zeros((len(lat_values), len(lon_values)), dtype=bool)
    for y_index, lat in enumerate(lat_values):
        for x_index, lon in enumerate(lon_values):
            point = Point(float(lon), float(lat))
            if any(geom.intersects(point) for geom in prepared):
                mask[y_index, x_index] = True
    if not mask.any():
        return None
    return mask


def _largest_connected_component_mask(valid_mask, np):
    valid_mask = np.asarray(valid_mask, dtype=bool)
    if valid_mask.ndim != 2 or not valid_mask.any():
        return None

    height, width = valid_mask.shape
    visited = np.zeros_like(valid_mask, dtype=bool)
    best_component = []

    for y_start in range(height):
        for x_start in range(width):
            if visited[y_start, x_start] or not valid_mask[y_start, x_start]:
                continue

            stack = [(y_start, x_start)]
            visited[y_start, x_start] = True
            component = []

            while stack:
                y_index, x_index = stack.pop()
                component.append((y_index, x_index))
                for y_next in range(max(0, y_index - 1), min(height, y_index + 2)):
                    for x_next in range(max(0, x_index - 1), min(width, x_index + 2)):
                        if visited[y_next, x_next] or not valid_mask[y_next, x_next]:
                            continue
                        visited[y_next, x_next] = True
                        stack.append((y_next, x_next))

            if len(component) > len(best_component):
                best_component = component

    if not best_component or len(best_component) == int(valid_mask.sum()):
        return None

    component_mask = np.zeros_like(valid_mask, dtype=bool)
    for y_index, x_index in best_component:
        component_mask[y_index, x_index] = True
    return component_mask


def _keep_largest_ocean_component(da, np):
    values = np.asarray(da.values, dtype=float)
    valid_mask = np.isfinite(values)
    component_mask = _largest_connected_component_mask(valid_mask, np)
    if component_mask is None:
        return da
    component_values = da.where(component_mask)
    if _finite_values(component_values, np).size == 0:
        return da
    return component_values


def _named_region_refinement_mask(lon_values, lat_values, region_name, region_slug, np):
    region_terms = {
        _normalize_region_text(region_name),
        _normalize_region_text(str(region_slug or "").replace("_", " ")),
    }

    lon_grid, lat_grid = np.meshgrid(lon_values, lat_values)

    if "baltic sea" in region_terms:
        # The Baltic Sea bbox often includes small North Sea/Norwegian-coast
        # fragments through the Skagerrak edge. Keep the Baltic basin and Danish
        # straits, but remove those remote fragments so labels and color scaling
        # are not driven by outside-basin cells.
        outside_norwegian_coast = (lat_grid > 62.5) & (lon_grid < 16.0)
        outside_north_sea_edge = (lat_grid < 58.8) & (lon_grid < 10.7)
        outside_western_skagerrak = (lat_grid >= 58.8) & (lat_grid <= 62.5) & (lon_grid < 11.0)
        return ~(outside_norwegian_coast | outside_north_sea_edge | outside_western_skagerrak)

    return None


def _apply_region_mask(da, lon_name, lat_name, region_name, region_slug, cfeature, np):
    ocean_masked = _apply_ocean_mask(da, lon_name, lat_name, cfeature, np)
    lon_values = np.asarray(da[lon_name].values, dtype=float)
    lat_values = np.asarray(da[lat_name].values, dtype=float)
    if lon_values.ndim != 1 or lat_values.ndim != 1:
        return _keep_largest_ocean_component(ocean_masked, np)

    refinement_mask = _named_region_refinement_mask(lon_values, lat_values, region_name, region_slug, np)
    if refinement_mask is not None:
        refined = ocean_masked.where(refinement_mask)
        if _finite_values(refined, np).size > 0:
            ocean_masked = refined

    marine_mask = _marine_region_mask_for_grid(lon_values, lat_values, region_name, region_slug, np)
    if marine_mask is None:
        return _keep_largest_ocean_component(ocean_masked, np)

    marine_masked = ocean_masked.where(marine_mask)
    if _finite_values(marine_masked, np).size == 0:
        return _keep_largest_ocean_component(ocean_masked, np)
    return marine_masked


def _load_plotting_modules():
    """Import heavy plotting libraries only on the server render path."""
    import xarray as xr
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import cartopy.crs as ccrs
    import cartopy.feature as cfeature
    import numpy as np
    from matplotlib.colors import TwoSlopeNorm

    return xr, plt, ccrs, cfeature, np, TwoSlopeNorm


def setup_nature_style(ax, title: str, fontsize: int = 12):
    """Apply Nature-style chart formatting."""
    ax.tick_params(labelsize=fontsize - 2)
    for spine in ax.spines.values():
        spine.set_linewidth(1.2)
    ax.set_title(title, fontsize=fontsize, weight='bold', pad=10)


def _render_ocean_data_single(init_date, lead_days, target_date,
                              data_dir=SERVER_DATA_DIR,
                              output_dir=None,
                              region_name=None,
                              region_bbox=None,
                              region_slug=None):
    """Read NetCDF data and produce 3 academic charts."""
    xr, plt, ccrs, cfeature, np, TwoSlopeNorm = _load_plotting_modules()

    if output_dir is None:
        output_dir = f"/tmp/xihe_figs_{target_date}"
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    
    file_pattern = f"{init_date.replace('-','')}_lead{lead_days}d_{target_date.replace('-','')}"
    
    print(f"🎨 Ocean_Data_Visualizer starting...")
    print(f"   File pattern: {file_pattern}")
    print(f"   Output directory: {output_dir}")
    is_regional = bool(region_bbox)
    region_label = region_name or "Global"
    region_slug = region_slug or (_safe_slug(region_label) if is_regional else None)
    scope_label = _display_region_label(region_label, region_slug, is_regional)
    
    try:
        sst = _open_dataset_with_fallback(Path(data_dir) / f"{file_pattern}_sst.nc")
        thetao = _open_dataset_with_fallback(Path(data_dir) / f"{file_pattern}_thetao.nc")
        so = _open_dataset_with_fallback(Path(data_dir) / f"{file_pattern}_so.nc")
        zos = _open_dataset_with_fallback(Path(data_dir) / f"{file_pattern}_zos.nc")
        uo = _open_dataset_with_fallback(Path(data_dir) / f"{file_pattern}_uo.nc")
        vo = _open_dataset_with_fallback(Path(data_dir) / f"{file_pattern}_vo.nc")
        print("  ✅ Data loaded successfully")
    except Exception as e:
        print(f"  ❌ Data loading failed: {e}")
        return {"success": False}
    
    sst_var = _target_surface_field(sst["sst"])
    thetao_var = _target_surface_field(thetao["thetao"])
    so_var = _target_surface_field(so["so"])
    zos_var = _target_surface_field(zos["zos"])
    uo_var = _target_surface_field(uo["uo"])
    vo_var = _target_surface_field(vo["vo"])
    
    lon_name = "longitude" if "longitude" in sst_var.dims else "lon"
    lat_name = "latitude" if "latitude" in sst_var.dims else "lat"
    statistics_fields = {
        "sst": _subset_bbox(sst_var, lon_name, lat_name, region_bbox),
        "thetao": _subset_bbox(thetao_var, lon_name, lat_name, region_bbox),
        "so": _subset_bbox(so_var, lon_name, lat_name, region_bbox),
        "zos": _subset_bbox(zos_var, lon_name, lat_name, region_bbox),
        "uo": _subset_bbox(uo_var, lon_name, lat_name, region_bbox),
        "vo": _subset_bbox(vo_var, lon_name, lat_name, region_bbox),
    }
    for field_name, field in statistics_fields.items():
        _require_nonempty(field, np, field_name.upper())
    field_summary_path, field_summary = _write_ocean_field_summary(
        output_dir=output_dir,
        target_date=target_date,
        init_date=init_date,
        lead_days=lead_days,
        region_label=region_label,
        region_slug=region_slug,
        region_bbox=region_bbox,
        np=np,
        fields=statistics_fields,
        lon_name=lon_name,
        lat_name=lat_name,
    )

    sst_plot = statistics_fields["sst"]
    zos_plot = statistics_fields["zos"]
    uo_plot = statistics_fields["uo"]
    vo_plot = statistics_fields["vo"]
    if region_bbox:
        sst_plot = _apply_region_mask(sst_plot, lon_name, lat_name, region_label, region_slug, cfeature, np)
        zos_plot = _apply_region_mask(zos_plot, lon_name, lat_name, region_label, region_slug, cfeature, np)
        uo_plot = _apply_region_mask(uo_plot, lon_name, lat_name, region_label, region_slug, cfeature, np)
        vo_plot = _apply_region_mask(vo_plot, lon_name, lat_name, region_label, region_slug, cfeature, np)
    try:
        _require_nonempty(sst_plot, np, "SST")
        _require_nonempty(zos_plot, np, "ZOS")
        _require_nonempty(uo_plot, np, "UO")
        _require_nonempty(vo_plot, np, "VO")
    except ValueError as e:
        print(f"  ❌ Regional data check failed: {e}")
        sst.close(); thetao.close(); so.close(); zos.close(); uo.close(); vo.close()
        return {"success": False, "error": str(e), "figures": []}
    max_sst = _extreme_point(sst_plot, np, lon_name, lat_name, mode="max")
    min_sst = _extreme_point(sst_plot, np, lon_name, lat_name, mode="min")
    sst_color_range = _plot_bounds(sst_plot, np)
    zos_color_range = _plot_bounds(zos_plot, np)
    speed_full_focus = np.sqrt(uo_plot**2 + vo_plot**2)
    speed_color_range = _plot_bounds(speed_full_focus, np)
    max_zos_focus = _extreme_point(zos_plot, np, lon_name, lat_name, mode="max")
    max_speed_focus = _extreme_point(speed_full_focus, np, lon_name, lat_name, mode="max")
    
    # Figure 1
    print(f"\nPlotting Figure 1: {region_label if is_regional else 'Global'} SST...")
    try:
        fig1 = plt.figure(figsize=(14, 7), dpi=150)
        ax1 = plt.axes(projection=_map_projection(ccrs, region_bbox))
        _decorate_map(ax1, ccrs, cfeature, region_bbox)
        sst_kwargs = _color_kwargs(TwoSlopeNorm, sst_plot, np, vcenter=17.0)
        mesh1 = sst_plot.plot.pcolormesh(
            ax=ax1,
            transform=ccrs.PlateCarree(),
            cmap="RdBu_r",
            add_colorbar=False,
            infer_intervals=False,
            **sst_kwargs,
        )
        cbar1 = plt.colorbar(mesh1, ax=ax1, orientation="horizontal", pad=0.05, shrink=0.78, aspect=32)
        cbar1.set_label("Sea Surface Temperature (°C)", fontsize=10, weight="bold")
        _cover_land(ax1, cfeature)
        _annotate_point(ax1, ccrs, max_sst, f"Max SST {max_sst['value']:.1f}°C" if max_sst else "Max SST", "#d62728")
        _annotate_point(ax1, ccrs, min_sst, f"Min SST {min_sst['value']:.1f}°C" if min_sst else "Min SST", "#1f77b4", xytext=(8, -16))
        ax1.set_title(
            f"{scope_label} Sea Surface Temperature - {target_date}"
            + (f" | lon {region_bbox['lon_min']}~{region_bbox['lon_max']}, lat {region_bbox['lat_min']}~{region_bbox['lat_max']}" if region_bbox else ""),
            fontsize=13,
            weight="bold",
            pad=10,
        )
        fig1.savefig(f"{output_dir}/{_figure_name('macro_ssta', target_date, region_slug)}", dpi=300, bbox_inches="tight")
        plt.close(fig1)
        print("  ✅ macro_ssta")
    except Exception as e:
        print(f"  ❌ Figure 1 failed: {e}")
    
    # Figure 2
    print(f"\nPlotting Figure 2: {region_label if is_regional else 'Kuroshio'} dynamics...")
    try:
        fig2 = plt.figure(figsize=(12, 9), dpi=150)
        ax2 = plt.axes(projection=_map_projection(ccrs, region_bbox))
        if region_bbox:
            _decorate_map(ax2, ccrs, cfeature, region_bbox, coastline_width=1.0)
        else:
            ax2.set_extent([120, 160, 20, 45], crs=ccrs.PlateCarree())
            ax2.add_feature(cfeature.LAND, facecolor="#f5f5f5", zorder=1, edgecolor="black", linewidth=0.8)
            ax2.add_feature(cfeature.COASTLINE, linewidth=1.0, zorder=2)
            gridlines = ax2.gridlines(draw_labels=True, linewidth=0.45, color="gray", alpha=0.35, linestyle="--")
            gridlines.top_labels = False
            gridlines.right_labels = False
            gridlines.xlabel_style = {"size": 8}
            gridlines.ylabel_style = {"size": 8}
        if region_bbox:
            zos_region = zos_plot
            u_region = uo_plot
            v_region = vo_plot
        else:
            zos_region = zos_var.sel({lon_name: slice(120, 160), lat_name: slice(20, 45)})
            u_region = uo_var.sel({lon_name: slice(120, 160), lat_name: slice(20, 45)})
            v_region = vo_var.sel({lon_name: slice(120, 160), lat_name: slice(20, 45)})
        zos_kwargs = _color_kwargs(TwoSlopeNorm, zos_region, np, vcenter=0.0)
        mesh2 = zos_region.plot.pcolormesh(
            ax=ax2,
            transform=ccrs.PlateCarree(),
            cmap="Spectral_r",
            add_colorbar=False,
            infer_intervals=False,
            **zos_kwargs,
        )
        cbar2 = plt.colorbar(mesh2, ax=ax2, orientation="horizontal", pad=0.05, shrink=0.78, aspect=32)
        cbar2.set_label("Sea Surface Height / ZOS (m)", fontsize=10, weight="bold")
        skip = _quiver_skip(u_region)
        u_q = u_region.isel({lon_name: slice(None, None, skip), lat_name: slice(None, None, skip)})
        v_q = v_region.isel({lon_name: slice(None, None, skip), lat_name: slice(None, None, skip)})
        speed = np.sqrt(u_q**2 + v_q**2)
        lon_q = np.asarray(u_q[lon_name].values, dtype=float)
        lat_q = np.asarray(u_q[lat_name].values, dtype=float)
        u_q_vals = np.asarray(u_q.values, dtype=float)
        v_q_vals = np.asarray(v_q.values, dtype=float)
        speed_q_vals = np.asarray(speed.values, dtype=float)
        ax2.quiver(
            lon_q,
            lat_q,
            u_q_vals,
            v_q_vals,
            speed_q_vals,
            transform=ccrs.PlateCarree(),
            cmap="YlOrRd",
            scale=45 if region_bbox else 50,
            width=0.003,
            alpha=0.85,
            zorder=10,
        )
        speed_region = np.sqrt(u_region**2 + v_region**2)
        max_zos = _extreme_point(zos_region, np, lon_name, lat_name, mode="max")
        max_speed = _extreme_point(speed_region, np, lon_name, lat_name, mode="max")
        _cover_land(ax2, cfeature, coastline_width=1.0)
        _annotate_point(ax2, ccrs, max_zos, f"Max ZOS {max_zos['value']:.3f} m" if max_zos else "Max ZOS", "#6a3d9a")
        _annotate_point(ax2, ccrs, max_speed, f"Max Speed {max_speed['value']:.2f}m/s" if max_speed else "Max Speed", "#e66101", xytext=(8, -16))
        ax2.set_title(f"{scope_label}: SSH & Surface Current - {target_date}", fontsize=13, weight="bold", pad=10)
        fig2.savefig(f"{output_dir}/{_figure_name('dynamics_eke_ssh', target_date, region_slug)}", dpi=300, bbox_inches="tight")
        plt.close(fig2)
        print("  ✅ dynamics_eke_ssh")
    except Exception as e:
        print(f"  ❌ Figure 2 failed: {e}")
    
    # Figure 3
    print(f"\nPlotting Figure 3: {region_label if is_regional else 'Global'} threshold focus areas...")
    try:
        fig3 = plt.figure(figsize=(14, 7), dpi=150)
        ax3 = plt.axes(projection=_map_projection(ccrs, region_bbox))
        _decorate_map(ax3, ccrs, cfeature, region_bbox)
        speed_full = speed_full_focus
        speed_kwargs = _color_kwargs(TwoSlopeNorm, speed_full, np)
        mesh3 = speed_full.plot.pcolormesh(
            ax=ax3,
            transform=ccrs.PlateCarree(),
            cmap="YlGnBu",
            add_colorbar=False,
            alpha=0.45,
            infer_intervals=False,
            **speed_kwargs,
        )
        cbar3 = plt.colorbar(mesh3, ax=ax3, orientation="horizontal", pad=0.05, shrink=0.78, aspect=32)
        cbar3.set_label("Surface Current Speed (m/s)", fontsize=10, weight="bold")
        high_sst = sst_plot.where(sst_plot > 28)
        sst_mask = sst_plot > 28
        sst_hit = _mask_has_hits(sst_mask, np)
        if sst_hit:
            ax3.pcolormesh(high_sst[lon_name], high_sst[lat_name], high_sst, cmap="Reds", vmin=28, vmax=32, alpha=0.6, transform=ccrs.PlateCarree(), shading="auto")
        high_zos = zos_plot.where(zos_plot > 0.5)
        zos_mask = zos_plot > 0.5
        zos_hit = _mask_has_hits(zos_mask, np)
        if zos_hit:
            ax3.pcolormesh(high_zos[lon_name], high_zos[lat_name], high_zos, cmap="Purples", vmin=0.5, vmax=max(1.0, float(np.nanmax(_finite_values(high_zos, np)))), alpha=0.32, transform=ccrs.PlateCarree(), shading="auto")
        high_speed = speed_full.where(speed_full > 1.0)
        speed_mask = speed_full > 1.0
        speed_hit = _mask_has_hits(speed_mask, np)
        if speed_hit:
            ax3.pcolormesh(high_speed[lon_name], high_speed[lat_name], high_speed, cmap="Oranges", vmin=1.0, vmax=max(1.5, float(np.nanmax(_finite_values(high_speed, np)))), alpha=0.45, transform=ccrs.PlateCarree(), shading="auto")
        extreme_speed_hit = _mask_has_hits(speed_full > 1.5, np)
        _cover_land(ax3, cfeature)
        _annotate_point(ax3, ccrs, max_sst, f"Max SST {max_sst['value']:.1f}°C" if max_sst else "Max SST", "#d62728")
        _annotate_point(ax3, ccrs, max_zos_focus, f"Max ZOS {max_zos_focus['value']:.3f} m" if max_zos_focus else "Max ZOS", "#6a3d9a", xytext=(8, -16))
        _annotate_point(ax3, ccrs, max_speed_focus, f"Max Speed {max_speed_focus['value']:.2f} m/s" if max_speed_focus else "Max Speed", "#e66101", xytext=(8, 18))
        _add_threshold_legend(ax3, sst_hit, zos_hit, speed_hit, extreme_speed_hit)
        ax3.set_title(_threshold_title(scope_label, target_date, sst_hit or zos_hit or speed_hit), fontsize=13, weight="bold", pad=10)
        fig3.savefig(f"{output_dir}/{_figure_name('hazard_warning', target_date, region_slug)}", dpi=300, bbox_inches="tight")
        plt.close(fig3)
        print("  ✅ hazard_warning")
    except Exception as e:
        print(f"  ❌ Figure 3 failed: {e}")
    
    interpretation_path = _write_single_figure_interpretation(
        output_dir=output_dir,
        target_date=target_date,
        init_date=init_date,
        lead_days=lead_days,
        region_label=region_label,
        region_slug=region_slug,
        region_bbox=region_bbox,
        field_summary=field_summary,
        max_sst=max_sst,
        min_sst=min_sst,
        max_zos=max_zos_focus,
        max_speed=max_speed_focus,
        sst_color_range=sst_color_range,
        zos_color_range=zos_color_range,
        speed_color_range=speed_color_range,
    )
    
    sst.close(); thetao.close(); so.close(); zos.close(); uo.close(); vo.close()

    expected = [Path(output_dir) / _figure_name(prefix, target_date, region_slug) for prefix in SINGLE_FIGURE_PREFIXES]
    figures = [str(path) for path in expected if path.exists() and path.stat().st_size > 0]
    success = len(figures) == len(expected)

    if success:
        print(f"\n✅ Plotting complete!")
    else:
        missing = [path.name for path in expected if not path.exists() or path.stat().st_size <= 0]
        print(f"\n❌ Plotting output incomplete: {', '.join(missing)}")

    return {
        "success": success,
        "output_dir": output_dir,
        "figures": figures,
        "figure_interpretation_path": interpretation_path,
        "ocean_field_summary_path": field_summary_path,
    }


def _render_ocean_data_multi_day(
    init_date: str,
    target_dates: list = None,
    data_root: str = None,
    output_dir: str = None,
) -> str:
    """
    Multi-day continuous plotting (supports 2-10 day variable-length windows).

    Outputs:
    1. Hovmoller diagram (equatorial SST evolution)
    2. Difference map (Day N - Day 1 SST change)
    3. Current field keyframe evolution (SSH)
    """
    xr, plt, ccrs, cfeature, np, _ = _load_plotting_modules()

    print(f"🎨 Starting XiHe multi-day visualization engine, init date: {init_date}...")
    
    # ========== 1. Configure paths ==========
    if data_root is None:
        data_root = SERVER_DATA_DIR
    
    init_date_str = init_date.replace("-", "")
    if output_dir is None:
        output_dir = f"/tmp/xihe_multi_figs_{init_date_str}"
    
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    
    # ========== 2. Validate and build date list ==========
    print(f"\n📂 Validating multi-day forecast data...")
    
    if not target_dates:
        return "❌ Multi-day mode requires target_dates parameter (e.g. ['2024-03-21', '2024-03-22'])"
    
    init_dt = datetime.strptime(init_date, "%Y-%m-%d")
    dates_list = sorted(target_dates)
    
    # Calculate lead_day for each date
    dates_info = []
    for d_str in dates_list:
        d_dt = datetime.strptime(d_str, "%Y-%m-%d")
        lead = (d_dt - init_dt).days
        dates_info.append({"date": d_str, "lead": lead})
    
    num_days = len(dates_info)
    
    # Verify files exist
    missing_files = []
    for info in dates_info:
        fname = f"{init_date_str}_lead{info['lead']}d_{info['date'].replace('-', '')}_thetao.nc"
        if not (Path(data_root) / fname).exists():
            missing_files.append(fname)
    
    if missing_files:
        return f"❌ Missing required data files:\n" + "\n".join(missing_files[:5])

    lead_days_list = [info['lead'] for info in dates_info]
    dates_list = [info['date'] for info in dates_info]

    print(f"   Init date: {init_date}")
    print(f"   Consecutive forecast days: {num_days}")
    print(f"   Target date range: {dates_list[0]} ~ {dates_list[-1]}")
    
    # Determine keyframe indices (for current field evolution chart)
    if num_days <= 4:
        key_indices = list(range(num_days))
    else:
        # Take first, middle, last
        mid = num_days // 2
        key_indices = [0, mid, num_days - 1]
    key_leads = [lead_days_list[i] for i in key_indices]
    key_dates = [dates_list[i] for i in key_indices]
    
    # Dynamically detect dimension names (compatible with lon/latitude and lat/lon)
    _ds_sample = _open_dataset_with_fallback(Path(data_root) / f"{init_date_str}_lead{key_leads[0]}d_{key_dates[0].replace('-','')}_thetao.nc")
    _sample_thetao = _ds_sample['thetao']
    lon_name = "longitude" if "longitude" in _sample_thetao.dims else "lon"
    lat_name = "latitude" if "latitude" in _sample_thetao.dims else "lat"
    _ds_sample.close()
    print(f"   Dimension detection: lon='{lon_name}', lat='{lat_name}'")
    
    # ========== 3. Plot Figure 1: Equatorial SST Hovmoller diagram (spatiotemporal evolution) ==========
    print(f"\n📊 Plotting Figure 1: Equatorial SST spatiotemporal evolution (Hovmoller)...")
    
    hovmoller_path = None
    try:
        # Collect equatorial SST for all time steps
        hove_data = []
        ref_lon = None
        for i, ld in enumerate(lead_days_list):
            date_str = dates_list[i]
            date_str_nc = date_str.replace('-', '')  # NetCDF filenames have no dashes
            file_pattern = f"{init_date_str}_lead{ld}d_{date_str_nc}_thetao.nc"
            filepath = Path(data_root) / file_pattern
            if filepath.exists():
                ds = _open_dataset_with_fallback(filepath)
                # Extract equatorial band (+/-5 degrees) average
                thetao = ds['thetao']
                if lat_name in thetao.dims and lon_name in thetao.dims:
                    # Take surface layer (depth=0 if exists) + equatorial band
                    if 'depth' in thetao.dims:
                        thetao_surf = thetao.isel(depth=0)
                    else:
                        thetao_surf = thetao
                    eq_thetao = thetao_surf.sel({lat_name: slice(-5, 5)}).mean(dim=lat_name, skipna=True)
                    eq_pacific = eq_thetao.sel({lon_name: slice(120, 280)})
                    if ref_lon is None:
                        ref_lon = eq_pacific[lon_name].values
                    hove_data.append(eq_pacific.values.flatten())
                ds.close()
        
        if hove_data:
            hove_array = np.array(hove_data) # Shape: (Time, Lon)
            
            fig, ax = plt.subplots(figsize=(12, 5), dpi=150)
            
            # Plot Hovmoller
            levels = np.linspace(float(hove_array.min()), float(hove_array.max()), 25)
            cf = ax.contourf(ref_lon, lead_days_list, hove_array, levels=levels, cmap='RdBu_r', extend='both')
            
            cbar = plt.colorbar(cf, ax=ax, orientation='horizontal', pad=0.05, shrink=0.8)
            cbar.set_label('Sea Surface Temperature (°C)', fontsize=10, weight='bold')
            
            ax.set_xlabel('Longitude (°E)', fontsize=11, weight='bold')
            ax.set_ylabel('Lead Time (Days)', fontsize=11, weight='bold')
            ax.set_title(f"Equatorial Pacific SST Evolution (Hovmöller) - Init {init_date}", fontsize=13, weight='bold')
            ax.set_xticks(np.arange(120, 281, 40))
            ax.set_yticks(lead_days_list)
            ax.grid(True, linestyle='--', alpha=0.3)
            
            hovmoller_path = output_path / f"sst_hovmoller_{init_date_str}.png"
            plt.savefig(hovmoller_path, dpi=300, bbox_inches='tight', facecolor='white', edgecolor='none')
            plt.close()
            print(f"   ✅ Saved: {hovmoller_path}")
        else:
            print("   ❌ No valid SST data to plot Hovmoller diagram")
            
    except Exception as e:
        print(f"   ❌ Hovmoller diagram plotting failed: {str(e)}")
    
    # ========== 4. Plot Figure 2: Global SST difference map (Day N - Day 1) ==========
    print(f"\n📊 Plotting Figure 2: SST net change difference map (Day {key_leads[-1]} - Day {key_leads[0]})...")
    
    diff_path = None
    try:
        ld_first = key_leads[0]
        ld_last = key_leads[-1]
        date_first = key_dates[0]
        date_last = key_dates[-1]
        
        file_first = Path(data_root) / f"{init_date_str}_lead{ld_first}d_{date_first.replace('-','')}_thetao.nc"
        file_last = Path(data_root) / f"{init_date_str}_lead{ld_last}d_{date_last.replace('-','')}_thetao.nc"
        
        if file_first.exists() and file_last.exists():
            ds_first = _open_dataset_with_fallback(file_first)
            ds_last = _open_dataset_with_fallback(file_last)
            
            sst_first = ds_first['thetao'].isel(depth=0, time=0) if 'time' in ds_first['thetao'].dims else ds_first['thetao'].isel(depth=0)
            sst_last = ds_last['thetao'].isel(depth=0, time=0) if 'time' in ds_last['thetao'].dims else ds_last['thetao'].isel(depth=0)
            
            sst_diff = sst_last - sst_first
            
            fig, ax = plt.subplots(figsize=(16, 8), dpi=150, subplot_kw={'projection': ccrs.PlateCarree()})
            
            ax.add_feature(cfeature.LAND, facecolor='#f5f5f5', zorder=1, edgecolor='black', linewidth=0.5)
            ax.add_feature(cfeature.COASTLINE, linewidth=0.8, zorder=2)
            
            max_diff = max(abs(float(sst_diff.min())), abs(float(sst_diff.max())))
            
            im = sst_diff.plot.pcolormesh(
                ax=ax,
                transform=ccrs.PlateCarree(),
                cmap='RdBu_r',
                vmin=-max_diff, vmax=max_diff,
                add_colorbar=False,
                levels=30
            )
            
            cbar = plt.colorbar(im, ax=ax, orientation='horizontal', pad=0.02, shrink=0.6, aspect=30)
            cbar.set_label('SST Change (°C)', fontsize=11, weight='bold')
            
            setup_nature_style(ax, f"SST Change: Day {ld_last} - Day {ld_first} (Init {init_date})", fontsize=13)
            ax.gridlines(draw_labels=True, linewidth=0.5, color='gray', alpha=0.3, linestyle='--')
            
            diff_path = output_path / f"sst_diff_{date_last}_vs_{date_first}.png"
            plt.savefig(diff_path, dpi=300, bbox_inches='tight', facecolor='white', edgecolor='none')
            plt.close()
            ds_first.close()
            ds_last.close()
            print(f"   ✅ Saved: {diff_path}")
        else:
            print("   ❌ Missing first/last files")
            
    except Exception as e:
        print(f"   ❌ Difference map plotting failed: {str(e)}")
    
    # ========== 5. Plot Figure 3: Current field keyframe evolution ==========
    print(f"\n📊 Plotting Figure 3: Kuroshio region current field keyframe evolution (SSH)...")
    
    evolution_path = None
    try:
        n_frames = len(key_leads)
        fig, axes = plt.subplots(1, n_frames, figsize=(8 * n_frames, 6), dpi=150, subplot_kw={'projection': ccrs.PlateCarree()})
        if n_frames == 1:
            axes = [axes]
        
        lon_min, lon_max = 120, 160
        lat_min, lat_max = 20, 45
        
        for idx, (ld, dt) in enumerate(zip(key_leads, key_dates)):
            ax = axes[idx]
            file_path = Path(data_root) / f"{init_date_str}_lead{ld}d_{dt.replace('-','')}_zos.nc"
            
            ax.set_extent([lon_min, lon_max, lat_min, lat_max], crs=ccrs.PlateCarree())
            ax.add_feature(cfeature.LAND, facecolor='#f5f5f5', zorder=1, edgecolor='black', linewidth=0.8)
            ax.add_feature(cfeature.COASTLINE, linewidth=1.0, zorder=2)
            
            if file_path.exists():
                ds = _open_dataset_with_fallback(file_path)
                zos = ds['zos']
                # Reduce to 2D (time=0 if exists)
                if 'time' in zos.dims:
                    zos = zos.isel(time=0)
                if 'depth' in zos.dims:
                    zos = zos.isel(depth=0)
                zos_region = zos.sel({lon_name: slice(lon_min, lon_max), lat_name: slice(lat_min, lat_max)})
                
                im = zos_region.plot.pcolormesh(
                    ax=ax,
                    transform=ccrs.PlateCarree(),
                    cmap='Spectral_r',
                    add_colorbar=False,
                    levels=25
                )
                ds.close()
            
            ax.set_title(f"Lead {ld} Days ({dt})", fontsize=12, weight='bold')
            ax.gridlines(linewidth=0.5, color='gray', alpha=0.3, linestyle='--')
        
        plt.suptitle(f"Kuroshio SSH Evolution - Init {init_date}", fontsize=14, weight='bold', y=1.02)
        
        evolution_path = output_path / f"ssh_evolution_{init_date_str}.png"
        plt.savefig(evolution_path, dpi=300, bbox_inches='tight', facecolor='white', edgecolor='none')
        plt.close()
        print(f"   ✅ Saved: {evolution_path}")
        
    except Exception as e:
        print(f"   ❌ Current field evolution chart plotting failed: {str(e)}")
    
    # ========== 6. Generate result report ==========
    result_msg = f"""
{'='*70}
✅ Multi-day evolution charts generated successfully!
{'='*70}

📅 Init date: {init_date}
📊 Consecutive forecast: {num_days} days
📁 Output directory: {output_path}

📊 Generated figures:
"""
    if hovmoller_path:
        result_msg += f"   1. Equatorial SST Hovmoller: {hovmoller_path.name}\n"
    if diff_path:
        result_msg += f"   2. SST net change difference map: {diff_path.name}\n"
    if evolution_path:
        result_msg += f"   3. Current field keyframe evolution: {evolution_path.name}\n"
    
    result_msg += f"\n{'='*70}\n"
    print(result_msg)
    return result_msg.strip()


def _get_connector():
    from visualizer_runtime import SSHClient
    return SSHClient()


def _remote_shell_arg(value) -> str:
    """Quote one remote argument without single quotes.

    The local SSH client wraps the full SSH command in single quotes, so arguments
    containing spaces must be protected with double quotes instead of
    shlex.quote(), which would introduce nested single quotes.
    """
    text = str(value)
    if re.fullmatch(r"[A-Za-z0-9_./:=,+@%~-]+", text):
        return text
    escaped = (
        text
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("$", "\\$")
        .replace("`", "\\`")
    )
    return f'"{escaped}"'


def _run_remote_visualizer(remote_script: str, command_args: list, timeout: int = 1800):
    connector = _get_connector()
    local_script = Path(__file__).resolve()
    local_runtime = local_script.parent / "visualizer_runtime.py"

    print("Uploading Ocean Data Visualizer to remote forecast server...")
    if not connector.upload(str(local_script), remote_script):
        return {"success": False, "error": "Failed to upload visualizer.py to server", "log": ""}
    if local_runtime.exists():
        remote_runtime = str(Path(remote_script).with_name("visualizer_runtime.py"))
        if not connector.upload(str(local_runtime), remote_runtime):
            return {"success": False, "error": "Failed to upload visualizer_runtime.py to server", "log": ""}

    command = " ".join([_remote_shell_arg(SERVER_PYTHON), _remote_shell_arg(remote_script)] + [_remote_shell_arg(arg) for arg in command_args])
    print("Invoking server-side Ocean_Data_Visualizer...")
    log = connector.exec(command, timeout=timeout)
    print(log)

    failed = any(marker in log for marker in ["Traceback", "Error", "❌"])
    return {"success": not failed, "connector": connector, "log": log, "remote_script": remote_script}


def _download_figures(connector, remote_output_dir: str, local_output_dir: Path, figure_names: list):
    local_output_dir.mkdir(parents=True, exist_ok=True)
    figures = []
    failed = []

    for figure_name in figure_names:
        remote_fig = f"{remote_output_dir}/{figure_name}"
        local_fig = local_output_dir / figure_name
        if local_fig.exists():
            local_fig.unlink()

        if connector.download(remote_fig, str(local_fig)) and local_fig.exists() and local_fig.stat().st_size > 0:
            size_kb = local_fig.stat().st_size / 1024
            print(f"  ✅ {figure_name} ({size_kb:.0f} KB)")
            figures.append(str(local_fig))
        else:
            print(f"  ❌ {figure_name}")
            failed.append(figure_name)

    return figures, failed


def _download_text_artifact(connector, remote_output_dir: str, local_output_dir: Path, artifact_name: str):
    local_output_dir.mkdir(parents=True, exist_ok=True)
    remote_path = f"{remote_output_dir}/{artifact_name}"
    local_path = local_output_dir / artifact_name
    if local_path.exists():
        local_path.unlink()
    if connector.download(remote_path, str(local_path)) and local_path.exists() and local_path.stat().st_size > 0:
        print(f"  ✅ {artifact_name} ({local_path.stat().st_size} bytes)")
        return str(local_path)
    print(f"  ⚠️ {artifact_name} not downloaded or empty")
    return None


def visualize_ocean_data(
    init_date,
    lead_days,
    target_date,
    data_dir=SERVER_DATA_DIR,
    output_dir=None,
    local_output_dir=None,
    region_bbox=None,
    region_name=None,
    region_slug=None,
):
    """
    Local dispatch entry point: render charts on the remote forecast server and download the generated PNGs.
    """
    init_date_str = init_date.replace("-", "")
    target_date_str = target_date.replace("-", "")
    run_id = f"{init_date_str}_lead{lead_days}_{target_date_str}_{int(time.time())}"
    remote_script = f"/tmp/ocean_visualizer_single_{run_id}.py"
    remote_output_dir = f"/tmp/xihe_figs_{run_id}"
    local_dir = Path(local_output_dir) if local_output_dir else LOCAL_FIGURES_DIR
    region_bbox = _normalize_bbox_values(**region_bbox) if isinstance(region_bbox, dict) else None
    region_slug = (region_slug or _safe_slug(region_name)) if region_bbox else None
    command_args = [
        "--server-render",
        "--mode", "single",
        "--init", init_date,
        "--lead", str(lead_days),
        "--target", target_date,
        "--data-dir", data_dir,
        "--output-dir", remote_output_dir,
    ]
    if region_bbox:
        command_args.extend([
            "--region-name", region_name or "Custom region",
            "--region-slug", region_slug,
            "--bbox",
            str(region_bbox["lon_min"]),
            str(region_bbox["lon_max"]),
            str(region_bbox["lat_min"]),
            str(region_bbox["lat_max"]),
        ])

    result = _run_remote_visualizer(
        remote_script,
        command_args,
    )

    if not result["success"]:
        return {
            "success": False,
            "figures": [],
            "remote_output_dir": remote_output_dir,
            "log": result.get("log", ""),
            "error": result.get("error", "Server-side plotting failed"),
        }

    figure_names = [_figure_name(prefix, target_date, region_slug) for prefix in SINGLE_FIGURE_PREFIXES]
    figures, failed = _download_figures(result["connector"], remote_output_dir, local_dir, figure_names)
    interpretation_name = _interpretation_name(target_date, region_slug)
    figure_interpretation_path = _download_text_artifact(result["connector"], remote_output_dir, local_dir, interpretation_name)
    field_summary_name = _field_summary_name(target_date, region_slug)
    ocean_field_summary_path = _download_text_artifact(result["connector"], remote_output_dir, local_dir, field_summary_name)
    success = len(figures) == len(figure_names)

    if success:
        result["connector"].exec(f"rm -rf {shlex.quote(remote_output_dir)} {shlex.quote(remote_script)}")
    else:
        result["connector"].exec(f"rm -f {shlex.quote(remote_script)}")

    return {
        "success": success,
        "figures": figures,
        "failed_figures": failed,
        "figure_interpretation_path": figure_interpretation_path,
        "ocean_field_summary_path": ocean_field_summary_path,
        "remote_output_dir": remote_output_dir,
        "local_output_dir": str(local_dir),
        "log": result["log"],
    }


def visualize_ocean_data_multi_day(
    init_date: str,
    target_dates: list = None,
    data_root: str = None,
    output_dir: str = None,
    local_output_dir: str = None,
):
    """
    Local dispatch entry point: generate multi-day evolution charts on the remote forecast server and download PNGs.
    """
    if not target_dates:
        return {"success": False, "figures": [], "error": "Multi-day mode requires target_dates"}

    data_root = data_root or SERVER_DATA_DIR
    init_date_str = init_date.replace("-", "")
    run_id = f"{init_date_str}_multi_{int(time.time())}"
    remote_script = f"/tmp/ocean_visualizer_multi_{run_id}.py"
    remote_output_dir = f"/tmp/xihe_multi_figs_{run_id}"
    local_dir = Path(local_output_dir) if local_output_dir else LOCAL_FIGURES_DIR

    result = _run_remote_visualizer(
        remote_script,
        [
            "--server-render",
            "--mode", "multi",
            "--init", init_date,
            "--data-dir", data_root,
            "--output-dir", remote_output_dir,
            "--target-dates",
            *target_dates,
        ],
    )

    if not result["success"]:
        return {
            "success": False,
            "figures": [],
            "remote_output_dir": remote_output_dir,
            "log": result.get("log", ""),
            "error": result.get("error", "Server-side multi-day plotting failed"),
        }

    date_first = target_dates[0]
    date_last = target_dates[-1]
    figure_names = [
        f"sst_hovmoller_{init_date_str}.png",
        f"sst_diff_{date_last}_vs_{date_first}.png",
        f"ssh_evolution_{init_date_str}.png",
    ]
    figures, failed = _download_figures(result["connector"], remote_output_dir, local_dir, figure_names)
    success = len(figures) == len(figure_names)

    if success:
        result["connector"].exec(f"rm -rf {shlex.quote(remote_output_dir)} {shlex.quote(remote_script)}")
    else:
        result["connector"].exec(f"rm -f {shlex.quote(remote_script)}")

    return {
        "success": success,
        "figures": figures,
        "failed_figures": failed,
        "remote_output_dir": remote_output_dir,
        "local_output_dir": str(local_dir),
        "log": result["log"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", required=True, help="Init date YYYY-MM-DD")
    parser.add_argument("--lead", type=int, default=7, help="Forecast lead time (single-day mode)")
    parser.add_argument("--target", help="Target date YYYY-MM-DD (single-day mode)")
    parser.add_argument("--target-dates", nargs="+", help="Target date list (multi-day mode)")
    parser.add_argument("--mode", choices=["single", "multi"], default=None, help="Plotting mode (auto-detect by default)")
    parser.add_argument("--data-dir", default=SERVER_DATA_DIR)
    parser.add_argument("--output-dir", default=None, help="Server-side output directory, used only with server-render")
    parser.add_argument("--local-output-dir", default=None, help="Local figure download directory, used only for local dispatch")
    parser.add_argument("--server-render", action="store_true", help="Render directly on the server without SSH dispatch")
    parser.add_argument("--region-name", default=None, help="Region name (single-day regional plotting)")
    parser.add_argument("--region-slug", default=None, help="Region filename suffix (single-day regional plotting)")
    parser.add_argument("--bbox", nargs=4, type=float, metavar=("LON_MIN", "LON_MAX", "LAT_MIN", "LAT_MAX"), help="Regional bounding box (lon/lat)")
    args = parser.parse_args()

    # Auto-detect mode
    mode = args.mode
    if mode is None:
        mode = "multi" if args.target_dates else "single"

    if mode == "multi":
        if not args.target_dates:
            print("❌ Multi-day mode requires --target-dates argument")
            exit(1)
        if args.server_render:
            result = _render_ocean_data_multi_day(
                init_date=args.init,
                target_dates=args.target_dates,
                data_root=args.data_dir,
                output_dir=args.output_dir,
            )
        else:
            result = visualize_ocean_data_multi_day(
                init_date=args.init,
                target_dates=args.target_dates,
                data_root=args.data_dir,
                local_output_dir=args.local_output_dir,
            )
    else:
        if not args.target:
            print("❌ Single-day mode requires --target argument")
            exit(1)
        if args.server_render:
            bbox = _normalize_bbox_values(*args.bbox) if args.bbox else None
            result = _render_ocean_data_single(
                args.init,
                args.lead,
                args.target,
                args.data_dir,
                output_dir=args.output_dir,
                region_name=args.region_name,
                region_bbox=bbox,
                region_slug=args.region_slug,
            )
        else:
            bbox = _normalize_bbox_values(*args.bbox) if args.bbox else None
            result = visualize_ocean_data(
                args.init,
                args.lead,
                args.target,
                args.data_dir,
                local_output_dir=args.local_output_dir,
                region_name=args.region_name,
                region_bbox=bbox,
                region_slug=args.region_slug,
            )

    if isinstance(result, dict) and not result.get("success", False):
        exit(1)
