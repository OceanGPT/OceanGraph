# Ocean Visualization

Use this mode to render, regenerate, inspect, or debug forecast figures and
numerical summaries. For complete reports, start with
[workflow.md](workflow.md). Prediction must already have produced the required
NetCDF files; this mode does not run XiHe inference.

## Single-day Invocation

Import from this skill's `scripts/` directory using
[SKILL.md](../SKILL.md):

```python
from visualizer import visualize_ocean_data, visualize_ocean_data_multi_day

result = visualize_ocean_data(
    init_date="YYYY-MM-DD",
    lead_days=7,
    target_date="YYYY-MM-DD",
    region_bbox={"lon_min": 105, "lon_max": 121, "lat_min": 3, "lat_max": 24},
    region_name="South China Sea",
    region_slug="south_china_sea",
)
```

Supply consistent initialization/target dates and lead time. Omit regional
arguments for global output. Configure server access through
`scripts/visualizer_config.py` or the matching environment variables in
[setup.md](setup.md). Nonempty local configuration values take precedence.

The resource reads XiHe NetCDF and renders on the forecast server. It uploads
its own `visualizer.py` and `visualizer_runtime.py`, then downloads PNGs and
compact Markdown/JSON artifacts. Local private configuration stays local.
Default local output is `<cwd>/reports/figures`; `OCEAN_FORECAST_REPORTS_DIR`
sets the report root, and `local_output_dir` can set a figure directory.

## Single-day Outputs

Each successful global or regional render produces three figures:

```text
macro_ssta_{target_date}[_{region_slug}].png
dynamics_eke_ssh_{target_date}[_{region_slug}].png
hazard_warning_{target_date}[_{region_slug}].png
```

It also produces:

```text
figure_interpretation_{target_date}[_{region_slug}].md
ocean_field_summary_{target_date}[_{region_slug}].json
```

The interpretation file records figure paths, plotted variables, colorbar
ranges, key NetCDF statistics, extrema locations, and threshold coverage. Use
it for captions and spatial discussion without opening PNGs. The JSON is the
authoritative report-data contract: all six XiHe fields (`sst`, `thetao`, `so`,
`zos`, `uo`, `vo`), derived surface-current speed, regional percentiles,
extrema, and quadrant summaries. Pass its path or parsed content to the report
builder. Do not reconstruct statistics from captions or color scales.

`region_bbox`, `region_name`, and `region_slug` control regional rendering.
Longitude subsetting must retain both halves of a dateline-crossing region.
Statistics come from the unmasked XiHe regional subset; display-only masks
must not alter report numbers. Require both compact artifacts for full reports,
even when the PNG download status reports success.

## Multi-day Modes

For a full multi-day report, call `visualize_ocean_data(...)` separately for
**every** target date with the shared initialization date, each day's lead time,
and the same scope. Collect all daily figures and interpretation files plus:

```python
daily_ocean_field_summaries = {
    "YYYY-MM-DD": "/absolute/path/ocean_field_summary_YYYY-MM-DD.json",
    # One correctly dated summary for every requested target date.
}
```

Pass this mapping to `build_multi_day_report_package(...)` as described in
[report.md](report.md). Do not substitute one day's summary for another day or
estimate numerical evolution from figures. Daily summary scope and bbox must
match the report; pass the resolved bbox in regional `forecast_scope` inputs.

The existing global evolution renderer remains available for figure-only work
or as an addition to daily full-report inputs:

```python
visualize_ocean_data_multi_day(
    init_date="YYYY-MM-DD",
    target_dates=["YYYY-MM-DD", "YYYY-MM-DD"],
)
```

It produces three global figures:

```text
sst_hovmoller_{init_yyyymmdd}.png
sst_diff_{last_target_date}_vs_{first_target_date}.png
ssh_evolution_{init_yyyymmdd}.png
```

These are the equatorial SST Hovmoller, SST net-change map, and SSH keyframe
evolution. This interface has no regional bbox and produces no daily
structured summary. Regional multi-day work therefore uses repeated regional
single-day rendering; do not claim a regional evolution-chart capability.

## Constraints

- Do not call an LLM from Python or perform XiHe inference here.
- Keep NetCDF reads on the server; download only PNG and compact text/JSON.
- Do not open, view, screenshot, or visually inspect generated PNGs for report
  writing. Use structured JSON and the Figure Interpretation Summary.
- For missing fields, return to [predict.md](predict.md); for complete
  cross-stage tasks, follow [workflow.md](workflow.md).
