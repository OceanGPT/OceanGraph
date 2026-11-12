<h1 align="center">OceanGraph: Research and Forecasting Skills for Ocean Science</h1>

<p align="center">🌐 <a href="./README_zh.md">简体中文</a></p>

<p align="center">Evidence research with OceanGraph · Ocean forecasting with OceanSkill.</p>

<p align="center">
  <a href="#quick-start">Start locally</a> · <a href="oceanskill/SETUP.en.md">OceanSkill setup</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.10-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Interface" src="https://img.shields.io/badge/interface-CLI%20%7C%20Codex%20%7C%20Claude-purple">
</p>

## ✨ Overview

This repository provides two independent Skills. **OceanGraph Research** finds and synthesizes scientific evidence. **OceanSkill** runs XiHe forecasts, renders ocean fields and prepares evidence-backed forecast reports. Use either workflow on its own.

Your agent plans the task, reviews evidence and writes the answer; the supplied tools perform retrieval, forecasting, plotting and artifact validation.

## 🧩 Skills and Tasks

### OceanGraph Research · `oceangraph-research`

Retrieve and synthesize research evidence in Codex or Claude Code, or use the OceanGraph CLI directly.

| Task | What it helps you do |
| --- | --- |
| Quick evidence | Find paper/news passages with titles, dates and sources. |
| Literature review | Synthesize methods, findings and evidence gaps into a cited review. |
| Event investigation | Compare reported events, timelines and possible explanations. |
| Trend report | Examine research and event signals with coverage limits. |
| Claim checking | Find support, counterexamples and scope conditions. |
| Prior-art comparison | Compare methods and describe overlap and novelty boundaries. |
| Hypothesis generation (CLI) | Develop testable research ideas grounded in retrieved evidence. |
| Research gap map (CLI) | Inspect coverage gaps and follow-up questions in a saved Workspace. |
| Observation planning (CLI) | Specify data, variables and sampling for a saved hypothesis. |
| Data validation (CLI) | Relate approved local analysis results to the claim being tested. |

Structured CLI tasks may require model settings, saved research state or local inputs. See [advanced interfaces](OceanGraph/docs/HANDOFF.md).

### OceanSkill · `oceanskill`

Run ocean forecasting workflows in Codex, or call the prediction and plotting scripts separately.

| Task | What it helps you do |
| --- | --- |
| Access setup | Configure or diagnose forecast, plotting and evidence-service access. |
| Preprocessing and forecasting | Process GLO12/IFS inputs and run single-day or consecutive multi-day global XiHe forecasts. |
| Output validation and reuse | Check variables, coordinates and finite values before reusing complete forecast outputs. |
| Global/regional plotting | Generate three PNG figures: SST, sea-surface height with surface currents, and threshold distributions; specify a regional bounding box as needed. |
| Multi-day changes | Plot global SST time–longitude changes, first-to-last-day differences and sea-surface height evolution; use daily plots for regional analysis. |
| Numerical summaries | Extract field statistics, extrema locations, regional distributions and surface-current speed for report grounding. |
| Background evidence | Retrieve paper/news sources with the forecast initialization date as the report's information cutoff. |
| Forecast reports | Write or revise single-day/multi-day reports using forecast values, figures, background evidence and historical comparisons. |

XiHe predicts `sst`, `thetao`, `so`, `zos`, `uo` and `vo`; supported lead times depend on installed weights. Regional plots crop global forecasts. Threshold maps are screening diagnostics. Forecast-report numbers come from structured field summaries.

<a id="quick-start"></a>

## 🚀 Quick Start

Use **Python 3.10+**. For Skill use, also install and authenticate the corresponding agent. OceanGraph retrieval requires your own service URL and API token. XiHe forecasting additionally requires SSH access, a Linux deployment, weights and input data.

Run the following commands from this repository's root.

### OceanGraph Research — Codex or Claude Code

```bash
cp OceanGraph/.env.example OceanGraph/.env
```

Fill in the URL and token supplied by your service operator:

```dotenv
OCEANGRAPH_API_BASE_URL=https://your-oceangraph-service.example
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

Start either agent. The helper prepares the CLI, installs the project Skill and loads `OceanGraph/.env`:

```bash
python3 OceanGraph/scripts/connect-codex.py
# Or:
python3 OceanGraph/scripts/connect-claude.py
```

In the **agent chat**, send the matching prompt:

**Codex**

```text
$oceangraph-research Find prior work on nighttime cooling rate as a predictor of coral bleaching. Save a cited brief.
```

**Claude Code**

```text
/oceangraph-research Find prior work on nighttime cooling rate as a predictor of coral bleaching. Save a cited brief.
```

The helpers start the agent inside `OceanGraph/`. Follow-up questions reuse the conversation. Add `--replace-skill` when updating an existing project installation.

### OceanSkill — Codex

For a first installation on Linux/macOS, copy the Skill into your Codex home:

```bash
skill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
mkdir -p "$(dirname "$skill_dir")"
test ! -e "$skill_dir" && test ! -L "$skill_dir" && cp -R oceanskill "$skill_dir"
```

Configure the installed copy using the [setup guide](oceanskill/SETUP.en.md): prediction access in `predictor_config.py`, plotting access in `visualizer_config.py`, and retrieval access in `retriever_config.py`. The guide also covers upgrades, server deployment and environment-variable configuration.

Start a fresh Codex conversation and send:

```text
$oceanskill Run a 1-day XiHe forecast initialized on 2024-03-20 and plot South China Sea SST and surface currents.
```

Choose an initialization date for which your server has inputs. You can request only prediction, plotting, evidence retrieval or reporting. Full reports also require a source-backed historical comparison available by initialization.

## 🛠️ Command-Line Use

### OceanGraph CLI

For CLI-only use, install the package and configure `OceanGraph/.env` as above:

```bash
python3 -m pip install -e ./OceanGraph/oceangraph
./OceanGraph/scripts/oceangraph-local search-papers --query "coral bleaching" --top-k 5
```

| Command | Purpose |
| --- | --- |
| `oceangraph search-papers` / `search-events` / `search-evidence` | Retrieve paper, news or combined evidence. |
| `oceangraph report literature` / `event` / `concept` / `trend` | Produce a task-specific report. |
| `oceangraph ask` / `session` | Run a structured task or continue a research conversation. |
| `oceangraph skill list` / `skill run` | Inspect and run structured task presets. |
| `oceangraph health` / `config` / `auth status` | Check service access and configuration. |

The CLI's `skill` subcommand runs task presets, separate from the two agent Skills above.

The project launcher reads `OceanGraph/.env`; the installed `oceangraph` command uses exported environment variables. Substitute `./OceanGraph/scripts/oceangraph-local` for `oceangraph` in the table to use the project configuration.

<details>
<summary>Optional model-based CLI tasks</summary>

Configure `OCEANGRAPH_LLM_BASE_URL`, `OCEANGRAPH_LLM_API_KEY` and `OCEANGRAPH_LLM_MODEL` together for model-based scientific assessments. Direct evidence search and agent-led synthesis do not require these settings. PDF/NetCDF analysis has additional dependencies and input requirements; see [HANDOFF](OceanGraph/docs/HANDOFF.md).

</details>

### OceanSkill Script Entrypoints

After configuring the installed Skill, run its prediction or plotting script directly:

```bash
skill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
python3 "$skill_dir/scripts/xihe_inference_engine.py" --init-date 2024-03-20 --mode single --lead-days 1
python3 "$skill_dir/scripts/visualizer.py" --init 2024-03-20 --lead 1 --target 2024-03-21
```

Use `--help` for batch forecasts and regional plotting options. These scripts use the installed Skill's configuration or environment variables; they do not load `OceanGraph/.env` automatically.

## 🎬 See It in Action

### OceanGraph Research: evidence to a cited brief

![OceanGraph Research workflow replay](docs/assets/oceangraph-research-demo.gif)

### OceanSkill: XiHe inference and regional figures

The example uses initialization 2024-03-20 and target date 2024-03-21. The second half shows the generated South China Sea SST map and sea-surface height/current map.

![OceanSkill forecast and plotting workflow replay](docs/assets/oceanskill-forecast-demo.gif)

Both GIFs replay real run artifacts with illustrative prompts and compressed waits.

Licensed under the [MIT License](LICENSE). Service access, model weights and input datasets are supplied separately.
