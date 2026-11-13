# Ocean Forecast Workflow

Use this mode for complete reports, cross-stage tasks, and continuation of an
existing workflow. the host agent understands the request, resolves dates and scope,
invokes this skill's scripts, judges evidence, and writes the report. Read each
stage reference when that stage is needed; do not load all references by default.

| Stage | Reference | Python module |
|---|---|---|
| Prediction or validated reuse | [predict.md](predict.md) | `xihe_inference_engine.py` |
| Figures and numerical summaries | [visualize.md](visualize.md) | `visualizer.py` |
| Scientific and historical evidence | [retrieve.md](retrieve.md) | `ocean_context_retriever.py` |
| Packaging, writing, and saving | [report.md](report.md) | `scientific_reporter.py` |

All modules are in this skill's `scripts/` directory. Use the invocation method
in [SKILL.md](../SKILL.md); do not resolve another skill directory.

## Execution Plan

Before running a cross-stage task, save `execution_plan.md` under the resolved
output directory. Record the resolved request and expected artifacts. For a
full report, include:

```markdown
# OceanGraph Forecast Execution Plan

## Task Metadata
- User request:
- Initialization date:
- Lead day(s) and target date(s):
- Requested variables:
- Requested language:
- Output directory and report path:

## Forecast Scope
- Scope type:
- Region name, query name, and slug:
- Bbox:

## Stage Plan
| Stage | Script/function | Planned input | Expected output | Notes |
|---|---|---|---|---|

## Evidence Plan
| Retrieval | Endpoint | Query purpose | Time boundary |
|---|---|---|---|
- Context run ID:
- Information cutoff: initialization date

## Historical Comparison
- Reference period or event:
- Source title, date, and type:
- Comparison purpose:

## Report Requirements
- Audience, purpose, requested sections, and length:
- Figure handling:
- Evidence boundaries:

## Failure Policy
- Forecast, visualization, evidence, and report-package failures:
```

For a partial cross-stage task, keep only applicable sections. Update the plan
when a concrete gap requires an additional retrieval; record its retrieval ID,
purpose, query, endpoint, top_k, and output path in execution notes.

## Complete Report Workflow

1. Resolve `init_date`, `lead_days` or target dates, requested variables,
   language, output target, and `forecast_scope`; save the plan.
2. Generate or reuse structurally validated global XiHe fields with
   `run_xihe(...)`. For consecutive days use batch mode; for selected leads
   use the corresponding single-day calls. Regional cropping is downstream.
3. Call `visualize_ocean_data(...)` for each target date using its lead time
   and the same resolved scope. Require the Figure Interpretation Summary and
   structured `ocean_field_summary_*.json`, in addition to PNGs.
4. Use the request and structured forecast conditions to plan OceanGraph
   queries. Retrieve mechanisms, regional background, and a source-backed
   historical comparison with `information_cutoff_date=init_date` and a
   consistent `context_run_id` for this workflow. For multi-day runs, keep this
   same initialization cutoff for every target date.
5. Review returned candidates for relevance and source support. Run bounded,
   non-duplicate targeted retrievals only for concrete gaps and recommended
   OceanGraph supplemental queries. Normalize one historical comparison with
   reference period, summary, source title, source date, and source type. Use
   merged inventory/audit paths after the final batch and one curated context.
6. Build the report package with structured summaries, XiHe numeric highlights,
   figure paths, scope, requested variables, curated evidence, and the
   historical comparison. Follow the single-day or multi-day contract below.
7. Read the package, reproduce its Required Quantitative Table and Required
   Historical Comparison block verbatim, and write the report using only
   package-supported factual content.
8. Call `save_report_outputs(...)` with `report_package_path` set to the
   package **JSON** path. Resolve grounding errors before delivering files.

The core order follows data availability. Evidence refinement and report
revision remain flexible within the request.

## Single-day and Multi-day Contracts

- Single day: pass the target day's JSON summary, requested variables, and
  normalized historical comparison to `build_report_package(...)`.
- Multi-day full report: collect one summary per target date in
  `daily_ocean_field_summaries={"YYYY-MM-DD": summary_dict_or_path, ...}` and
  pass it with `requested_variables` and `historical_comparison` to
  `build_multi_day_report_package(...)`. Each summary must match the common
  initialization date, its target date, and the corresponding lead time.
  Its `scope.type` and bbox must match the report scope; a regional report
  must provide `forecast_scope.bbox`. Missing or mismatched daily data blocks
  a complete report.
- Pass daily figure paths as a flat `image_paths` dictionary with date-prefixed
  keys, for example `{"2026-08-30_sst": "/absolute/path/macro_ssta_2026-08-30.png",
  "2026-08-30_dynamics": "/absolute/path/dynamics_eke_ssh_2026-08-30.png", ...}`.
  Include each day's three figures and interpretation artifacts.
- Global multi-day work may additionally call
  `visualize_ocean_data_multi_day(...)` for the existing SST Hovmoller, SST
  difference, and SSH evolution figures. These do not replace daily JSON data.
- Regional multi-day work uses repeated regional single-day rendering. The
  existing evolution renderer has no regional bbox interface; do not claim
  regional evolution-chart support or substitute global charts for a region.

## Evidence and Scope

- Structured ocean-field summaries and XiHe server statistics are the
  authoritative quantitative forecast sources. Use Paper/Wiki for mechanisms
  and regional oceanography, and qualified pre-initialization Paper/Wiki or
  News/Event content for historical comparisons.
- News/Event material is situational or historical context; it does not prove
  the target-date forecast. Prefer direct matches to region, variable, scale,
  and physical process. Omit weak, wrong-region, unsupported, generic, or
  post-initialization material. Use cautious language for mechanism links.
- If no region is specified, use global scope. Validate supplied bbox values.
  For a named region, infer a defensible bbox; ask only when a safe inference
  is not possible. Do not silently turn an unrecognized region into global.
- XiHe fields remain global. Scope governs cropping, statistics, figures,
  retrieval, and report wording. Longitude subsetting must preserve both halves
  of a dateline-crossing region.

## Partial Tasks, Outputs, and Failures

For a single-stage task, use its reference directly. For revisions, reuse the
existing package and report artifacts; rerun prediction, visualization, or
retrieval only when updated inputs are requested or existing inputs are unusable.

Communicate the resolved task, current stage, findings, and any failure in plain
language. A complete workflow returns paths to the execution plan, generation
or reuse status, figures, interpretation and JSON summaries, curated evidence,
Markdown/JSON packages, and final report files.

When a required stage fails, retain successful upstream artifacts and identify
the failed stage. Never fabricate values, evidence, figures, coordinates,
events, risk levels, or completion. Do not expose secrets, SSH details, tokens,
or raw API dumps in reports. Do not inspect raw NetCDF locally or infer report
claims from PNG pixels. Python resources do not call an LLM; the host agent performs
language understanding, evidence judgment, writing, and review.
