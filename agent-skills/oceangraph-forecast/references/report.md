# Report Preparation and Saving

Use this mode when deterministic upstream artifacts already exist, or after
[workflow.md](workflow.md) has completed prediction, visualization, and
retrieval. It also handles report inspection, revision, and continuation.
Python prepares coherent inputs and saves the report; the host agent writes the prose.

## Invocation and Package Flow

Import from this skill's `scripts/` directory using
[SKILL.md](../SKILL.md):

```python
from scientific_reporter import (
    validate_ocean_field_summary_integrity,
    build_report_package,
    build_multi_day_report_package,
    validate_report_grounding,
    save_report_outputs,
)
```

1. Build the package from dates, scope, requested variables, curated OceanGraph
   evidence, a qualified pre-initialization historical comparison, XiHe numeric
   highlights, structured field summaries, interpretation text, and figure paths.
2. Require usable structured values for every requested variable on every
   target day. Missing fields are upstream data errors; do not infer them from
   figures or papers.
3. Reproduce the package's Required Quantitative Table verbatim, preserving
   unrounded source values and units. Include its Required Historical
   Comparison block verbatim in scientific interpretation.
4. Write for the requested audience and language with the package as the
   factual boundary, then call `save_report_outputs(...)` with the **JSON**
   package path. Resolve grounding-gate errors before delivery.

## Single-day Package

Use `build_report_package(...)` with `target_date`, `init_date`, `lead_days`,
`forecast_scope`, `evidence_context`, `forecast_highlights`, and `image_paths`.
Supply `ocean_field_summary` as a parsed dictionary or JSON path, or use
`ocean_field_summary_path`; include `requested_variables` and a normalized
`historical_comparison`. Add Figure Interpretation Summary text/path and the
final curated evidence text/path. Use the final merged candidate inventory and
query audit through the accepted evidence-artifact path arguments.

A historical comparison is a dictionary or JSON path containing
`reference_period`, `summary`, `source_title`, and `source_date` in YYYY-MM-DD
format; preserve `source_type` as well. Its source date must be on or before
`init_date`; review event/context end dates against the same cutoff when
curating evidence. Do not complete an unsupported comparison from model prior.

## Multi-day Package

For a complete multi-day forecast report, pass the ordinary evidence, scope,
highlights, figure, and interpretation inputs to
`build_multi_day_report_package(...)`, plus:

```python
# Values may be parsed summary dictionaries or absolute JSON paths.
daily_ocean_field_summaries = {
    "2026-08-30": "/absolute/path/ocean_field_summary_2026-08-30.json",
    "2026-08-31": "/absolute/path/ocean_field_summary_2026-08-31.json",
}
# Keep image_paths flat; include each target day's three figure paths.
image_paths = {
    "2026-08-30_sst": "/absolute/path/macro_ssta_2026-08-30.png",
    "2026-08-30_dynamics": "/absolute/path/dynamics_eke_ssh_2026-08-30.png",
    "2026-08-30_thresholds": "/absolute/path/hazard_warning_2026-08-30.png",
    "2026-08-31_sst": "/absolute/path/macro_ssta_2026-08-31.png",
    "2026-08-31_dynamics": "/absolute/path/dynamics_eke_ssh_2026-08-31.png",
    "2026-08-31_thresholds": "/absolute/path/hazard_warning_2026-08-31.png",
}
```

- Supply `daily_ocean_field_summaries`, `requested_variables`, and
  `historical_comparison` to the builder. The mapping must exactly match the
  unique `target_dates` in chronological order. Each summary must carry the
  common `init_date`, its own `target_date`, and matching positive `lead_days`.
  Its `scope.type` and bbox must agree with the report scope. Regional packages
  must provide the matching bbox in `forecast_scope.bbox`.
- Obtain each summary by calling the existing single-day visualizer for that
  date. The multi-day package builds dated quantitative rows with the same
  precision and integrity requirements as a single-day package. The grounding
  gate checks the required table, historical block, dates, and numeric values.
- Keep OceanGraph's information cutoff equal to the shared `init_date`, never
  the daily target date. Use merged retrieval paths and one final curated
  evidence context after the last retrieval; preserve these via
  `query_audit_path` and `evidence_round_paths` as appropriate.
- Global reports may include the existing `hovmoller`, `diff`, and `evolution`
  figures in addition to daily figures. Regional reports use the daily regional
  figures; there is no regional evolution-chart API.
- For compatibility, omitting all three new inputs retains the earlier global
  evolution-only package interface, which requires `hovmoller`, `diff`, and
  `evolution` image keys. That interface lacks daily quantitative grounding;
  do not use it to claim completion of a full multi-day report.

## Report Rules

- Structured summaries are the authoritative quantitative source. Focus on
  requested variables; use other XiHe fields only when they materially improve
  interpretation. Distinguish forecasts, observations, and external background.
- Preserve initialization date, target dates/range, lead times, and scope.
  Describe changes across target days as forecast evolution rather than a
  seasonal or climatic trend.
- Preserve required table values and units when quoting those quantities in
  prose. Prefer regional means, percentiles, spatial contrasts, and threshold
  coverage over isolated grid-cell extremes.
- Include one source-backed comparison available by initialization. Use
  literature for supported mechanisms and regional background; include only
  evidence that materially supports the report. News/Event content is
  pre-initialization situational or historical context, not forecast proof.
- Link mechanisms cautiously; plausible association is not established
  causation. Keep every factual claim, value, coordinate, threshold, place,
  event, hazard, risk level, and recommendation within the package.
- Use the threshold-focused figure for threshold screening and areal coverage.
  Preserve figure paths exactly; use structured JSON and interpretation text
  for figure prose rather than pixels.
- Keep query plans, candidate inventories, API routes, and report-package labels
  out of the public report.
- Default to six sections unless another format is requested: executive
  summary, quantitative forecast, mechanism interpretation, dynamic field
  diagnosis, operational areas of attention, and actionable recommendations.

## Outputs, Revision, and Constraints

Builders return `report_package_path` (Markdown), `report_package_json_path`,
and the planned `report_path`; packages retain source paths for traceability,
required quantitative content, historical comparison, and writing instructions.
The save helper writes the host agent-authored Markdown to the planned or explicit path:

```python
save_report_outputs(
    primary_markdown=report_text,
    primary_report_path=package["report_path"],
    report_package_path=package["report_package_json_path"],
)
```

The default grounding gate must pass. For revisions, use existing artifacts
unless updated inputs are requested or existing ones are unusable. Do not read
server NetCDF directly or call an LLM from Python. For complete tasks starting
from prediction/visualization, return to [workflow.md](workflow.md).
