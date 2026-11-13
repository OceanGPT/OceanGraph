# OceanGraph Agent Skill Pack

[English](README.md) | [简体中文](README_zh.md)

Describe an ocean research or forecasting goal to your agent. OceanGraph provides one unified entrypoint and five focused Skills for finding evidence, developing ideas, checking claims and working with forecasts. Codex and Claude Code share the same `SKILL.md` instructions.

The two terminal replays below show the research and forecasting workflows with current Skill commands.

### 1. Research evidence and a cited brief

<p align="center">
  <img src="../docs/assets/oceangraph-research-terminal.gif" alt="Research terminal replay: oceangraph-research, paper evidence and a cited brief" width="92%">
</p>

### 2. XiHe forecasts and regional figures

<p align="center">
  <img src="../docs/assets/oceangraph-forecast-terminal.gif" alt="Forecast terminal replay: oceangraph-forecast, XiHe outputs and regional SST/current figures" width="92%">
</p>

## Start Here

1. Pick an outcome below, or choose `oceangraph` to let the agent route your request.
2. [Install](#install) the selected Skill and prepare the CLI from this checkout.
3. Start a new agent session in the repository and describe your goal, region, dates and available inputs.

### Configure only what your task uses

The agent checks available configuration and asks for missing inputs required by the selected operation. See [API access and configuration](../docs/README.md#api-access) for obtaining and storing a service Token.

| Operation | Required setup |
| --- | --- |
| Paper/news retrieval and literature grounding | `OCEANGRAPH_API_BASE_URL` and `OCEANGRAPH_API_KEY`. |
| Structured hypothesis generation or model-based assessment | Existing Workspace and the service/model settings required by the chosen workflow. |
| Coverage maps and observation planning | Saved Workspace or Hypothesis Card; requirements depend on the selected operation. |
| Local analysis-to-claim validation | Claim, dataset match, approved analysis plan and analysis result files. |
| Forecasting and figures | Prediction needs SSH, XiHe assets and input data; plotting existing outputs needs its data and rendering environment. |

## Choose a Skill by Your Goal

| If you want to… | Start with | You will get… |
| --- | --- | --- |
| Describe a goal spanning several tasks | [`oceangraph`](oceangraph/SKILL.md) | Task selection and coordination across the focused Skills. |
| Find papers/news, review a topic or investigate an event | [`oceangraph-research`](oceangraph-research/SKILL.md) | Retrieved evidence, a cited synthesis, an event investigation or a trend report. |
| Compare an idea with existing work | [`oceangraph-idea-grounding`](oceangraph-idea-grounding/SKILL.md) | Prior-art comparisons, overlap risks and questions needing more evidence. |
| Develop hypotheses, inspect coverage or plan observations | [`oceangraph-idea-generate`](oceangraph-idea-generate/SKILL.md) | Hypothesis Cards, Workspace coverage maps or observation plans. |
| Check a scientific claim or an approved local analysis | [`oceangraph-claim-check`](oceangraph-claim-check/SKILL.md) | Supporting/counter evidence and scope conditions, or an analysis-to-claim validation report. |
| Predict, reuse outputs, plot ocean fields or prepare a forecast report | [`oceangraph-forecast`](oceangraph-forecast/SKILL.md) | Preprocessed inputs, XiHe forecasts, regional/global figures, numerical summaries, background evidence or reports. |

## Workflow and Evidence

The agent runs supported tools, reads the saved results and builds the requested deliverable from those artifacts. Structured tasks retain their required inputs and output formats.

| Skill | Execution path |
| --- | --- |
| `oceangraph` | Select focused Skills and coordinate the requested stages. |
| `oceangraph-research` | Paper/event search; quick-evidence, literature-review, event-investigation and trend-report workflows. |
| `oceangraph-idea-grounding` | Paper search or the structured `ocean-hypothesis-grounding` preset. |
| `oceangraph-idea-generate` | `ocean-hypothesis-generator`, `ocean-research-gap-map` or `ocean-observation-planner`, each with its required state. |
| `oceangraph-claim-check` | Literature search / `ocean-claim-verifier`, or deterministic `ocean-data-validation` on approved analysis artifacts. |
| `oceangraph-forecast` | Setup, preprocessing, prediction/reuse, plotting, context and report resources; run the stages requested. |

`oceangraph-*` names select Agent Skills. The ten existing `ocean-*` names select CLI task presets through `oceangraph skill run`. Commands and parameters are in the [usage guide](../docs/README.md).

### Workflow depth

Structured research workflows accept `--workflow-mode flash|standard|full`, with `standard` as the CLI default. Choose a depth and retrieval budget appropriate to the question; there are no separate `*-full` Agent Skill directories. Forecasting uses its own stage and date options.

### What the agent handles

- Locate or prepare the CLI and check task-specific inputs.
- Load local configuration without exposing credentials in the answer.
- Run the selected operation and inspect its evidence, state or figures.
- Deliver the requested brief, comparison, plan, validation or forecast result, identifying incomplete steps.

## Runtime Prerequisites

Use Python 3.10+ and a local checkout. Install the research CLI from the repository root:

```bash
python3 -m pip install -e ./OceanGraph/oceangraph
```

Host-agent synthesis uses the agent's model. CLI workflows performing model-based assessments need their own model configuration. Forecast execution also needs the environment in [forecast setup](oceangraph-forecast/SETUP.en.md); installing a Skill does not install model weights or input datasets.

<a id="install"></a>

## Use

### Git

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
```

Run installation commands from the repository root. To update, run `git pull`, then add `--replace` to the installer command to back up and update an existing installation.

### Claude Code

```bash
# Install one selected Skill for this project.
python3 scripts/install-skills.py --agent claude --skill oceangraph-research

# Or install the unified entrypoint and all five focused Skills.
python3 scripts/install-skills.py --agent claude --skill oceangraph
```

Project Skills go in `.claude/skills/`. Add `--scope user` for a user-level installation. In Windows PowerShell, use `python` instead of `python3`.

Start a new Claude Code session in the repository and invoke a Skill you installed:

```text
/oceangraph-research Explain the South China Sea spring warm pool with cited evidence.
/oceangraph-forecast Plot SST and currents from my existing South China Sea forecast files.
```

### Codex

```bash
python3 scripts/install-skills.py --agent codex --skill oceangraph-research

# Or install the unified entrypoint and all five focused Skills.
python3 scripts/install-skills.py --agent codex --skill oceangraph
```

Project Skills go in `.agents/skills/`. Add `--scope user` for a user-level installation. Start a new Codex session in the repository and invoke a Skill you installed:

```text
$oceangraph-research Explain the South China Sea spring warm pool with cited evidence.
$oceangraph-forecast Plot SST and currents from my existing South China Sea forecast files.
```

Replace the selected name with any focused Skill above. For automatic CLI preparation and local `.env` loading, use the connection helpers in the [main Quickstart](../README.md#quick-start). If starting an agent yourself, export configuration or use the project CLI launcher in the [usage guide](../docs/README.md).

## Design Notes

- Use the installer so shared research references are included. `_shared/` contains resources, not another Skill.
- `agents/openai.yaml` is optional Codex metadata; Claude Code reads `SKILL.md` directly.
- Keep credentials, model/data assets and run files outside `agent-skills/`.
- Forecasting remains one Skill with several tasks; prediction, plotting and reporting can be selected separately.

[Detailed usage and demos](../docs/README.md) · [Main README](../README.md)
