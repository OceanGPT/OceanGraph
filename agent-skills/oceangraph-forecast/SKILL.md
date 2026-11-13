---
name: oceangraph-forecast
description: Configure OceanSkill and run, reuse, inspect, or debug remote XiHe forecasts; render global or regional ocean figures; retrieve auditable OceanGraph evidence; and assemble, write, save, or revise grounded single-day and multi-day ocean forecast reports. Use for a complete workflow or any individual stage.
---

# OceanGraph Forecast

Use this Skill from Codex or Claude Code. Prediction, plotting, evidence retrieval and reporting are independent tasks; run only the stages needed by the user. Online context retrieval uses the common OceanGraph CLI client with `OCEANGRAPH_API_BASE_URL` and `OCEANGRAPH_API_KEY`.

Handle the requested ocean task with this skill's own Python resources. the host agent
resolves the request, judges evidence, and writes the report; deterministic
Python performs prediction dispatch, visualization, retrieval, and packaging.

## Choose the task

Read only the references needed for the current task:

| Task | Reference |
|---|---|
| Configure a computer or diagnose missing access | [setup](references/setup.md) |
| Complete report, cross-stage work, or continuation | [workflow](references/workflow.md), then the relevant stage references |
| Generate, reuse, inspect, or debug XiHe fields | [prediction](references/predict.md) |
| Render or regenerate figures and numerical summaries | [visualization](references/visualize.md) |
| Retrieve, inspect, or debug OceanGraph evidence | [retrieval](references/retrieve.md) |
| Package, write, save, or revise a report from existing inputs | [reporting](references/report.md) |

For cross-stage tasks, save `execution_plan.md` before running the stages.
For a single-stage task, use its reference directly. Reuse valid existing
artifacts when revising or continuing work.

## Resources and invocation

The skill root is the directory containing this `SKILL.md`. All Python
resources are in its `scripts/` directory:

- `xihe_inference_engine.py` and `predictor_runtime.py` use `predictor_config.py`.
- `visualizer.py` and `visualizer_runtime.py` use `visualizer_config.py`.
- `ocean_context_retriever.py` uses `retriever_config.py`.
- `scientific_reporter.py` prepares and validates reports.

Temporarily prepend this skill's absolute `scripts/` path to `sys.path` before
importing these modules, or run commands from that directory. Prefer temporary
`sys.path` changes to preserve the task's working directory. If changing
directories, set `OCEAN_FORECAST_REPORTS_DIR` to the intended absolute output
directory first. Defaults are `<cwd>/reports/{figures,context,packages}` and
reports under `<cwd>/reports`. No other skill directory is required.

## Shared constraints

- Preserve the user's initialization date, target dates, requested variables,
  language, and global or regional scope. XiHe inference is global; regional
  cropping happens during visualization.
- Use structured field summaries for forecast values and returned OceanGraph
  content for cited background. Full reports require quantitative tables and a
  source-backed historical comparison available by the initialization date.
- For multi-day full reports, collect a structured summary for every target
  date and use the same initialization date as the information cutoff.
- Keep secrets private. Do not download large NetCDF files, infer report claims
  from PNG pixels, or call an LLM from Python. Retain completed artifacts and
  report the failed stage when a required stage cannot finish.
