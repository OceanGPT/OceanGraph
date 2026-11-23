# OceanGraph Agent Skills Guide

[简体中文](README_zh.md) · [Project home](../README.md) · [Configuration and CLI](../docs/README.md)

OceanGraph provides one unified entrypoint and five focused Skills for Codex and Claude Code. Use this guide to choose a task, prepare inputs and send a request. For your first run, follow the [main Quick Start](../README.md#quick-start); the homepage also contains the demos.

[Choose a task](#choose) · [Install and update](#install) · [Examples](#examples) · [Execution and outputs](#outputs)

<a id="choose"></a>

## Choose a Task and Prepare Inputs

| Your goal | Skill | Inputs to provide | Main outputs |
| --- | --- | --- | --- |
| Coordinate research or forecast stages | [`oceangraph`](oceangraph/SKILL.md) | Goal, scope and existing materials; each stage checks its own dependencies. | Task selection and coordination. |
| Find papers, review literature, investigate events or trends | [`oceangraph-research`](oceangraph-research/SKILL.md) | Topic or event, region, time range and retrieval service settings. | Source evidence, cited briefs, reviews or investigation reports. |
| Compare an idea with prior work | [`oceangraph-idea-grounding`](oceangraph-idea-grounding/SKILL.md) | Research object, proposed method, data and differences to examine. | Prior-art comparisons, overlap risks and evidence gaps. |
| Generate hypotheses, inspect coverage or plan observations | [`oceangraph-idea-generate`](oceangraph-idea-generate/SKILL.md) | Research evidence, Workspace or saved Hypothesis Card required by the operation. | Hypothesis Cards, coverage analysis or observation plans. |
| Check a claim or analysis results | [`oceangraph-claim-check`](oceangraph-claim-check/SKILL.md) | Explicit claim; analysis validation also needs dataset matching, an approved plan and results. | Supporting/counter evidence, scope conditions or analysis-to-claim validation. |
| Predict, reuse outputs, plot or prepare a report | [`oceangraph-forecast`](oceangraph-forecast/SKILL.md) | Region, initialization/target dates, variables, existing files and stages to run. | Forecast fields, figures, numerical summaries, background evidence or reports. |

Paper/news retrieval needs an OceanGraph service Token. Some structured research tasks also need separate model settings; see [configuration](../docs/README.md#api-access). Prediction needs XiHe and inputs; plotting saved outputs needs the files and rendering environment. See [forecast setup](oceangraph-forecast/SETUP.en.md).

<a id="install"></a>

## Install and Update

### Recommended: Use a Connector

Prepare Python 3.10+, a local checkout and an authenticated Codex CLI or Claude Code installation. After [configuring the service](../README.md#api-token), run one command from the repository root:

```bash
# Codex: prepare the environment, install all six Skills and start the agent.
python3 OceanGraph/scripts/connect-codex.py

# Claude Code: prepare the same complete environment and start the agent.
python3 OceanGraph/scripts/connect-claude.py
```

Connectors install the CLI, load `.env` and start the agent in the repository root. Add `--setup-only` to prepare without launching an agent.

### Existing Environment: Install Selected Skills

If you already have the CLI and runtime settings, install only the Skill you need:

```bash
# Research retrieval for Codex.
python3 scripts/install-skills.py --agent codex --skill oceangraph-research

# Idea grounding for Claude Code.
python3 scripts/install-skills.py --agent claude --skill oceangraph-idea-grounding

# The unified entrypoint includes all five focused Skills.
python3 scripts/install-skills.py --agent codex --skill oceangraph
```

Replace `--agent codex` with `--agent claude` to target Claude Code. Project installations use `.agents/skills/` and `.claude/skills/`, respectively; add `--scope user` for user-level installation. The installer only copies Skills and required shared references. For CLI installation and environment settings, see the [usage guide](../docs/README.md#cli).

After updating the checkout and reviewing changes, reinstall with `--replace`, or use `--replace-skill` with a connector. Both back up differing installed Skills before updating. See [installation options](../docs/README.md#installation) for all parameters.

<a id="examples"></a>

## Invoke in Agent Chat

Start a new agent session after installation. Codex uses `$skill-name`; Claude Code uses `/skill-name`. The following examples use Codex; replace the initial `$` for Claude Code.

### Coordinate a Task

```text
$oceangraph I want to study the South China Sea spring warm pool.
First organize evidence on its formation and decay, then identify questions
worth checking and explain the inputs needed for the next stage.
```

### Retrieve and Review Research

```text
$oceangraph-research Explain how the South China Sea spring warm pool forms and decays.
Retrieve paper evidence, compare the mechanisms and save a cited brief.
Present the findings and citations in your final answer.
```

See the [literature research demo](../README.md#literature-demo).

### Investigate Port and Shipping Events

```text
$oceangraph-research Investigate how methanol bunkering in Singapore developed from trials to technical standards and licensing.
Retrieve news evidence with OceanGraph, compare the operational and regulatory milestones, and distinguish announcement dates from implementation dates.
Save a cited brief and present concise findings and the retrieved source list in your final answer.
```

See the [port and shipping investigation demo](../README.md#port-demo).

### Investigate Marine Law and Governance

```text
$oceangraph-research Investigate the ocean protection mechanisms and implementation challenges of the high seas treaty (BBNJ).
Retrieve news and paper evidence with OceanGraph, compare the main governance tools and implementation concerns, and distinguish negotiations, adoption and entry into force.
Save a cited brief and present concise findings and the retrieved source list in your final answer.
```

See the [marine law and governance demo](../README.md#law-demo).

### Compare a Research Idea

```text
$oceangraph-idea-grounding I want to use nighttime cooling rate to predict coral
bleaching. Compare the research objects, data and methods in prior work,
and identify overlap and questions that still need validation.
```

### Generate Hypotheses from Existing Research

First provide an existing Workspace ID or location and the question of interest.

```text
$oceangraph-idea-generate Inspect coverage gaps in the Workspace I provided.
Generate evidence-backed, testable hypotheses and list the additional
observations each would require.
```

A structured observation plan for one candidate also requires its saved Hypothesis Card.

### Check a Scientific Claim

```text
$oceangraph-claim-check Check the claim that marine heatwaves will cause all
corals to die. Organize supporting evidence and counterexamples, distinguish
species, depth and exposure conditions, and retain source citations.
```

### Reuse Forecast Outputs

First provide the forecast file location, initialization date, target date and region.

```text
$oceangraph-forecast Reuse validated XiHe outputs initialized on 2024-03-20 for 2024-03-21.
Plot South China Sea SST and sea-surface height with surface currents for 105-121 E, 3-24 N.
Save figures and numerical summaries, and explain the findings in your final answer without starting new inference.
```

See the [XiHe forecast and figure demo](../README.md#models).

For a complete report, also provide validated figures, summaries and historical comparison sources, following the [report reference](oceangraph-forecast/references/report.md).

<a id="outputs"></a>

## Execution and Outputs

The agent checks inputs and configuration, calls tools, reads saved evidence or numerical results, and assembles the deliverable. It should identify missing materials and incomplete stages.

- **Cited briefs and research comparisons:** check sources and their scope, then retrieve more evidence as needed.
- **Structured research artifacts:** use the relevant workflow to generate Workspaces, Hypothesis Cards or validation reports; inspect the actual saved outputs.
- **Forecast figures and reports:** check initialization and valid dates, region and variables; ground the prose in validated numerical summaries and sources.

`oceangraph-*` names invoke host-agent Skills; `ocean-*` names select structured CLI presets. See [research workflows](../docs/README.md#research-workflows) for their mapping, workflow depth and retrieval budgets.

Shared research references live in `_shared/` and are included by the installer. `agents/openai.yaml` supplies Codex metadata; Claude Code reads `SKILL.md`. Installing Skills does not download XiHe weights or scientific input data.
