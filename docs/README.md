# OceanGraph Usage Guide

[Main README](../README.md) · [Skill catalog](../agent-skills/README.md)

<a id="api-access"></a>

## API access and configuration

Open the [OceanGraph API Token registration page](http://111.228.56.206:8688/), complete email verification and copy your Token. Alternatively, use the email-code helper after installing the CLI. Only explicit `--send-code` requests an email; `--get-token` reads the code privately and saves the address and Token to local `.env` without printing the Token.

```bash
python3 -m pip install -e ./OceanGraph/oceangraph
python3 scripts/get-api-token.py --base-url http://111.228.56.206:8688 --email YOUR_EMAIL --send-code
python3 scripts/get-api-token.py --base-url http://111.228.56.206:8688 --email YOUR_EMAIL --get-token
```

Research and forecast-context retrieval share `OCEANGRAPH_API_BASE_URL`, `OCEANGRAPH_API_KEY` and the HTTP client. Legacy `OCEANGRAPH_BASE_URL` and `OCEANGRAPH_TOKEN` remain accepted; populated canonical names take precedence. Set `OCEANGRAPH_LLM_BASE_URL`, `OCEANGRAPH_LLM_API_KEY` and `OCEANGRAPH_LLM_MODEL` for model-based CLI assessments when needed. Direct retrieval and host-agent synthesis do not require them.

## Six entrypoints and existing CLI workflows

| Skill | Tasks / tools |
| --- | --- |
| `oceangraph` | Select and combine the following tasks. |
| `oceangraph-research` | Search commands; structured presets `ocean-quick-evidence`, `ocean-literature-review`, `ocean-event-investigator`, `ocean-trend-report`. |
| `oceangraph-idea-grounding` | Prior-art preset `ocean-hypothesis-grounding`. |
| `oceangraph-idea-generate` | `ocean-hypothesis-generator`, `ocean-research-gap-map`, `ocean-observation-planner`. |
| `oceangraph-claim-check` | `ocean-claim-verifier`; approved analysis validation `ocean-data-validation`. |
| `oceangraph-forecast` | Prediction, plotting and context scripts; Python report preparation, validation and saving. |

`oceangraph-*` names are Agent Skills; CLI `skill run` uses the `ocean-*` preset IDs. All ten existing presets remain. Workspace, Hypothesis Card and analysis prerequisites still apply; an ordinary agent answer is not proof that a structured workflow ran.

## Installation and connection options

```bash
# Install one selected task for a project:
python3 scripts/install-skills.py --agent codex --skill oceangraph-idea-grounding
# Install the whole pack for Claude Code:
python3 scripts/install-skills.py --agent claude --all
# User-level install; update changed versions with backup:
python3 scripts/install-skills.py --agent claude --skill oceangraph-forecast --scope user --replace
# Prepare without starting an agent, using an existing Python environment:
python3 OceanGraph/scripts/connect-codex.py --setup-only --python /PATH/TO/PYTHON --skill oceangraph
```

Project targets are `.agents/skills/` for Codex and `.claude/skills/` for Claude Code. User installations respect `CODEX_HOME` or `CLAUDE_CONFIG_DIR`. The installer supports `--project-dir`, `--destination` and backup-first `--replace`. Connection helpers also accept `--env-file`, `--replace-skill` and host-agent arguments after `--`.

## CLI and parameters

```bash
./OceanGraph/scripts/oceangraph-local search-papers --query "coral bleaching" --top-k 5
./OceanGraph/scripts/oceangraph-local search-events --query "marine heatwave" --top-k 5
./OceanGraph/scripts/oceangraph-local skill list
./OceanGraph/scripts/oceangraph-local skill run --help
```

| Option | Meaning |
| --- | --- |
| `--top-k` | Requested matches, not API-call count. |
| `--time-range` / `--start-date` / `--end-date` | Date filtering; check the selected command help. |
| `--workflow-mode flash|standard|full` | Structured workflow depth; standard by default. |
| `--max-requests` | Retrieval ceiling for the task; model calls are counted separately. |
| `--workspace-id` / `--card-id` | Select saved research state or a Hypothesis Card. |
| `--hypothesis-count` | Hypothesis count; CLI default 3. |
| `OCEANGRAPH_TIMEOUT` | HTTP timeout. |
| `OCEANGRAPH_RUNS_DIR` / `OCEANGRAPH_WORKSPACES_DIR` | Research run and state locations. |

The project launcher loads root `.env`, with `OceanGraph/.env` as a fallback. Installed `oceangraph` uses exported environment variables. See [HANDOFF](../OceanGraph/docs/HANDOFF.md) for full structured input requirements.

## Agent examples

Enter these in agent chat. In Claude Code replace the leading `$` with `/`.

```text
$oceangraph-research Find papers on marine heatwave prediction and save a cited review.
$oceangraph-idea-grounding Check prior work on nighttime cooling rate as a coral bleaching predictor.
$oceangraph-idea-generate Inspect coverage gaps in this Workspace, then generate testable hypotheses.
$oceangraph-claim-check Find support and counterexamples for this ocean-science claim.
$oceangraph-forecast Use existing South China Sea forecast files to plot SST and currents; do not run new inference.
$oceangraph-forecast Prepare a report from these validated forecasts, figures and historical sources.
```

## Forecasts, figures and reports

See [forecast setup](../agent-skills/oceangraph-forecast/SETUP.en.md). Prediction uses `OFR_SSH_*`, `XIHE_BASE_DIR`, `XIHE_PYTHON_PATH`; plotting also uses `SERVER_DATA_DIR` and `SERVER_PYTHON`. They may use the same host. The project script launcher loads root `.env`.

```bash
python3 scripts/forecast.py predict --init-date 2024-03-20 --mode single --lead-days 1
python3 scripts/forecast.py predict --init-date 2024-03-20 --mode batch --num-days 3
python3 scripts/forecast.py plot --init 2024-03-20 --lead 1 --target 2024-03-21 --region-name "South China Sea" --region-slug south_china_sea --bbox 105 121 3 24
python3 scripts/forecast.py context --init-date 2024-03-20 --target-date 2024-03-21 --region-name "South China Sea"
```

Choose dates with server inputs. XiHe inference is global; regional cropping happens during plotting. Single-day rendering produces three PNGs: SST, SSH with surface currents, and threshold distributions, plus numerical summaries. Multi-day reports collect daily summaries; the global evolution plotting interface has no regional bbox.

See [report resources](../agent-skills/oceangraph-forecast/references/report.md) for Python preparation, input and grounding checks. The host agent writes the prose. Figures and reports default to `reports/` under the working directory; override with `OCEAN_FORECAST_REPORTS_DIR`.

## Demos

### Research evidence and a cited brief

Invoke `$oceangraph-research` in Codex or `/oceangraph-research` in Claude Code. The demo shows the current retrieval command, source inspection and cited brief.

![OceanGraph Research terminal replay](assets/oceangraph-research-terminal.gif)

### XiHe forecasting and regional figures

Invoke `$oceangraph-forecast` in Codex or `/oceangraph-forecast` in Claude Code. The replay uses saved results initialized on 2024-03-20 for target 2024-03-21, showing the current prediction and plotting entrypoints, South China Sea SST and SSH/current figures.

![OceanGraph Forecast terminal replay](assets/oceangraph-forecast-terminal.gif)

Both terminal replays use saved real run artifacts, current Skill commands and compressed waits.
