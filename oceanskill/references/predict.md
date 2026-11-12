# XiHe Prediction

Use this mode to generate, reuse, test, inspect, rerun, or debug XiHe inference.
For a complete forecast report or cross-stage task, start with
[workflow.md](workflow.md) and return here for the prediction stage.

## Invocation

Import from this skill's `scripts/` directory using the method in
[SKILL.md](../SKILL.md):

```python
from xihe_inference_engine import run_xihe

run_xihe(init_date="YYYY-MM-DD", mode="single", lead_days=7)
run_xihe(init_date="YYYY-MM-DD", mode="batch", num_days=7)
```

Supply deterministic structured parameters. The resource checks existing
server outputs, reuses complete validated results, and runs remote
preprocessing/inference only when required. Inference is global even for a
regional report. Batch mode generates consecutive target days; for selected
nonconsecutive leads use the corresponding single-day calls.

CLI execution from this skill's `scripts/` directory is also supported:

```bash
python xihe_inference_engine.py --init-date YYYY-MM-DD --mode single --lead-days 7
```

Running without `--init-date` prints usage and does not trigger a hard-coded
forecast task.

## Inputs and Configuration

- `init_date` in `YYYY-MM-DD` format.
- `lead_days` for single-day mode or `num_days` for batch mode.
- SSH and server configuration from `scripts/predictor_config.py` or matching
  environment variables: `OFR_SSH_HOST`, `OFR_SSH_PORT`, `OFR_SSH_USER`,
  `OFR_SSH_KEY`, `XIHE_BASE_DIR`, and `XIHE_PYTHON_PATH`.

Nonempty local configuration values take precedence over environment values.
Normal users provide forecast parameters rather than SSH parameters. See
[setup.md](setup.md) for missing access; do not request secrets in chat.

The server input source is selected by initialization year:

```text
{XIHE_BASE_DIR}/Data_{year}/GLO12/GLO12_YYYYMMDD.nc
{XIHE_BASE_DIR}/Data_{year}/IFS/IFS_YYYYMMDD.nc
```

## Outputs and Reuse

A successful lead requires six nonempty NetCDF files in the server XiHe output
directory:

```text
{init_yyyymmdd}_lead{N}d_{target_yyyymmdd}_{sst|zos|thetao|so|uo|vo}.nc
```

Reuse requires structural validation of all six expected variables,
longitude/latitude coordinates, readable target-surface data, and finite
values. A validated reuse writes a sibling `*_xihe_output_manifest.json`
containing file sizes, modification times, dimensions, coordinate ranges, and
header hashes. A nonempty file alone is insufficient. Existing XiHe outputs
are not deleted.

`run_xihe(...)` returns success and per-lead results, target dates, and file
paths. Keep the returned generation/reuse status for the workflow record and
retain successful days if another day fails.

## Constraints

- Do not download large NetCDF files to local storage.
- Do not call an LLM from Python.
- Use [visualize.md](visualize.md) for downstream cropping, figures, and compact
  numerical summaries; use [workflow.md](workflow.md) for complete reports.
