# OceanGraph Detailed Usage Guide

[简体中文](README_zh.md) · [Project home](../README.md) · [Skill guide](../agent-skills/README.md)

This guide covers configuration, installation options, the CLI and forecast scripts. For a first agent-assisted run, follow the [main Quick Start](../README.md#quick-start). Run commands from the repository root. Shell examples target Linux/macOS; on Windows, use `python` in place of `python3` where appropriate.

[Configuration](#api-access) · [Installation options](#installation) · [Standalone CLI](#cli) · [Research workflows](#research-workflows) · [Forecasts and reports](#forecast) · [Outputs and troubleshooting](#outputs)

<a id="api-access"></a>

## Configure Retrieval, Models and Forecasting

These settings serve different stages:

| Use case | Required setup |
| --- | --- |
| Paper/news retrieval, including forecast context | `OCEANGRAPH_API_BASE_URL` and `OCEANGRAPH_API_KEY`. |
| Host-agent synthesis of retrieved evidence | The model already configured in Codex or Claude Code. |
| Model-based scientific assessment inside the CLI | Set `OCEANGRAPH_LLM_BASE_URL`, `OCEANGRAPH_LLM_API_KEY` and `OCEANGRAPH_LLM_MODEL` together. |
| New XiHe prediction | SSH access, deployment, weights and input data; see [forecast setup](../agent-skills/oceangraph-forecast/SETUP.en.md). |
| Plotting saved outputs | Forecast files and a rendering environment; configure background retrieval as needed. |

### Obtain a Retrieval Token

Open the [Token registration page](https://oceangraph.zjukg.cn/quick-start/) and complete email verification. For a first setup, create `.env` from the root `.env.example`; preserve existing settings if the file is already present. Set:

```dotenv
OCEANGRAPH_API_BASE_URL=https://oceangraph.zjukg.cn
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

Alternatively, after [installing the CLI](#cli), use the email-code helper:

```bash
python3 scripts/get-api-token.py --base-url https://oceangraph.zjukg.cn --email YOUR_EMAIL --send-code
python3 scripts/get-api-token.py --base-url https://oceangraph.zjukg.cn --email YOUR_EMAIL --get-token
```

Only `--send-code` requests an email. `--get-token` reads the code privately and saves the address and Token to local `.env` without printing the Token.

### Configure a Model for Structured Assessments

Add these settings only when the selected CLI workflow needs model-based assessment:

```dotenv
OCEANGRAPH_LLM_BASE_URL=https://your-provider.example/v1
OCEANGRAPH_LLM_API_KEY=YOUR_MODEL_KEY
OCEANGRAPH_LLM_MODEL=YOUR_MODEL_NAME
```

Use an OpenAI-compatible API base URL without `/chat/completions`. Direct retrieval and host-agent synthesis do not require these three settings.

### How Configuration Loads

- Connectors load the root `.env` and pass settings to the agent they launch.
- The project CLI launcher, `./OceanGraph/scripts/oceangraph-local`, also loads the root `.env`, falling back to `OceanGraph/.env` if absent.
- The installed `oceangraph` command reads exported environment variables.
- `scripts/forecast.py` loads the root `.env`; use `OCEANGRAPH_ENV_FILE` to select another configuration file.

Legacy `OCEANGRAPH_BASE_URL` and `OCEANGRAPH_TOKEN` remain supported; populated canonical names take precedence.

<a id="installation"></a>

## Installation and Connection Options

For standard agent setup, see [Skill installation](../agent-skills/README.md#install). Connectors and the Skill installer serve different purposes:

| Tool | Purpose | Common options |
| --- | --- | --- |
| `OceanGraph/scripts/connect-codex.py` / `connect-claude.py` | Prepare Python and the CLI, install Skills, load settings and launch the agent. | `--setup-only`, `--python`, `--env-file`, `--skill`, `--replace-skill`. |
| `scripts/install-skills.py` | Install Skills and shared references at the selected location. | `--agent`, `--skill`, `--all`, `--scope`, `--project-dir`, `--destination`, `--replace`. |

```bash
# Prepare using an existing Python interpreter without launching the agent.
python3 OceanGraph/scripts/connect-codex.py --setup-only --python /PATH/TO/PYTHON --skill oceangraph

# Install every Skill for Claude Code.
python3 scripts/install-skills.py --agent claude --all

# Install or update one user-level Skill, backing up a differing version first.
python3 scripts/install-skills.py --agent claude --skill oceangraph-forecast --scope user --replace
```

The unified `oceangraph` entrypoint includes all five focused Skills. Project installations use `.agents/skills/` for Codex and `.claude/skills/` for Claude Code. User-level installation respects `CODEX_HOME` and `CLAUDE_CONFIG_DIR`, respectively.

Use `--project-dir` to select a destination project or `--destination` to select the Skills directory directly. Pass agent arguments after `--` with a connector. For updates, the installer uses `--replace`; connectors use `--replace-skill`.

<a id="cli"></a>

## Standalone CLI: Install and Retrieve

CLI-only use does not require Codex or Claude Code. Python 3.10+ is recommended. Install from the repository root:

```bash
python3 -m pip install -e ./OceanGraph/oceangraph
```

Prepare `.env` using [configuration](#api-access), then use the project launcher:

```bash
# Retrieve papers.
./OceanGraph/scripts/oceangraph-local search-papers --query "coral bleaching" --top-k 5

# Retrieve news events.
./OceanGraph/scripts/oceangraph-local search-events --query "marine heatwave" --top-k 5

# Retrieve papers and news together.
./OceanGraph/scripts/oceangraph-local search-evidence --query "marine heatwave impacts on coral bleaching" --top-k 5

# Inspect structured tasks and their parameters.
./OceanGraph/scripts/oceangraph-local skill list
./OceanGraph/scripts/oceangraph-local skill run --help
```

The Linux/macOS launcher prefers the connector-created `OceanGraph/.venv`, falling back to an available system Python. The installed `oceangraph` command accepts the same subcommands after you export configuration variables.

For PDF and local classic-NetCDF processing, install optional dependencies:

```bash
python3 -m pip install -e './OceanGraph/oceangraph[full]'
```

PDFs must contain extractable text; scanned files need OCR first. See the [technical handoff](../OceanGraph/docs/HANDOFF.md) for NetCDF input requirements.

<a id="research-workflows"></a>

## Research Workflows and Parameters

### Agent Skills and CLI Presets

`oceangraph-*` names select host-agent Skills; `skill run` uses `ocean-*` structured presets. Check natural-language answers and structured workflow artifacts separately.

| Agent Skill | Tools or CLI presets |
| --- | --- |
| `oceangraph` | Select and coordinate focused Skills. |
| `oceangraph-research` | `search-papers` / `search-events` / `search-evidence`; `ocean-quick-evidence`, `ocean-literature-review`, `ocean-event-investigator`, `ocean-trend-report`. |
| `oceangraph-idea-grounding` | `ocean-hypothesis-grounding`. |
| `oceangraph-idea-generate` | `ocean-hypothesis-generator`, `ocean-research-gap-map`, `ocean-observation-planner`. |
| `oceangraph-claim-check` | `ocean-claim-verifier`, `ocean-data-validation`. |
| `oceangraph-forecast` | Prediction, plotting, background retrieval scripts and report preparation tools. |

The ten structured presets retain their own input requirements. Coverage analysis needs existing research state, observation planning needs a saved hypothesis, and analysis validation needs files and an approved analysis. For agent invocations, see the [Skill examples](../agent-skills/README.md#examples).

### Common Options

| Option | Meaning |
| --- | --- |
| `--top-k` | Requested matches, not API-call count. |
| `--time-range` / `--start-date` / `--end-date` | Retrieval time filters; check the selected command's `--help`. |
| `--workflow-mode flash\|standard\|full` | Structured research depth, default `standard`; forecasting uses separate options. |
| `--max-requests` | Retrieval request ceiling for the task; model calls are counted separately. |
| `--workspace-id` / `--card-id` | Select saved research state or a Hypothesis Card. |
| `--hypothesis-count` | Number of hypotheses, default 3 in the CLI. |
| `OCEANGRAPH_TIMEOUT` | Retrieval HTTP timeout. |
| `OCEANGRAPH_RUNS_DIR` / `OCEANGRAPH_WORKSPACES_DIR` | Run records and research state directories. |

<a id="forecast"></a>

## Forecasts, Figures and Reports

Prepare the stages you need using [forecast setup](../agent-skills/oceangraph-forecast/SETUP.en.md). Prediction uses `OFR_SSH_*`, `XIHE_BASE_DIR` and `XIHE_PYTHON_PATH`. Plotting also needs `SERVER_DATA_DIR` and `SERVER_PYTHON`; both stages may use the same server.

### New Predictions

```bash
# Single prediction.
python3 scripts/forecast.py predict --init-date 2024-03-20 --mode single --lead-days 1

# Batch prediction.
python3 scripts/forecast.py predict --init-date 2024-03-20 --mode batch --num-days 3
```

Replace the dates with initialization dates for which the server has input data. XiHe runs global inference; regional cropping happens during plotting.

### Regional Figures and Background Evidence

```bash
python3 scripts/forecast.py plot --init 2024-03-20 --lead 1 --target 2024-03-21 --region-name "South China Sea" --region-slug south_china_sea --bbox 105 121 3 24
python3 scripts/forecast.py context --init-date 2024-03-20 --target-date 2024-03-21 --region-name "South China Sea"
```

Single-day rendering produces three PNG types: SST, sea surface height with surface currents, and threshold distributions, plus numerical summaries. Multi-day reports collect daily summaries; the global evolution plotting interface does not accept a regional bbox.

### Prepare a Report

The current agent writes the prose using validated forecasts, figures, numerical summaries and background sources. See the [report reference](../agent-skills/oceangraph-forecast/references/report.md) for Python preparation entrypoints, input requirements and numerical checks. Figures and reports default to `reports/` under the current working directory; override with `OCEAN_FORECAST_REPORTS_DIR`.

<a id="outputs"></a>

## Inspect Outputs and Troubleshoot

Retrieval records and research state are saved in the configured runs and workspaces directories. Use the actual paths returned by the command. Check citations, task status and incomplete stages before retrieving more evidence or continuing analysis.

| Situation | What to check |
| --- | --- |
| Missing retrieval Token | Check the root `.env` and how configuration loads; direct `oceangraph` use needs exported variables. |
| Agent cannot find a Skill | Match the installation target to the current project, start a new session and use `$` or `/` for the selected agent. |
| Installed Skill differs | Review the changes, then use installer `--replace` or connector `--replace-skill`. |
| Structured task lacks a model or research inputs | Supply model settings, Workspace, Hypothesis Card or approved analysis artifacts required by the task. |
| Forecast or plotting files are missing | Check initialization and target dates, server paths and completed stages; see [forecast troubleshooting](../agent-skills/oceangraph-forecast/SETUP.en.md). |

Research and forecast demos are on the [homepage](../README.md#knowledge). For Sessions, Web APIs and maintenance modules, see the [technical handoff](../OceanGraph/docs/HANDOFF.md).
