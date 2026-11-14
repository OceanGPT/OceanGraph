<h1 align="center">OceanGraph: From Ocean Knowledge to Research and Forecasting</h1>

<p align="center">Connect domain knowledge, scientific models and research tools to turn questions into evidence-backed outputs.</p>

<p align="center">
  <a href="README_zh.md">🌐 简体中文</a> ·
  <a href="http://111.228.56.206:8688/">🔑 Get API Token</a> ·
  <a href="#quick-start">🚀 Quick Start</a> ·
  <a href="docs/README.md">📖 Usage Guide</a>
</p>

<p align="center">
  <img alt="Python 3.10+ recommended" src="https://img.shields.io/badge/Python-3.10%2B-blue">
  <img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-green">
  <img alt="Codex and Claude Code" src="https://img.shields.io/badge/Agents-Codex%20%7C%20Claude%20Code-purple">
</p>

<a id="overview"></a>

## ✨ Why OceanGraph?

Ocean research connects literature evidence, observations and specialized models. **OceanGraph provides research and forecasting tools for ocean science:** its knowledge graph and retrieval service supply domain evidence, Agent Skills organize research tasks, and XiHe supports forecasting, visualization and report preparation.

Researchers can describe goals, add constraints and review results in **Codex or Claude Code**, or call tools through the standalone CLI. This repository provides the CLI, Skills and local workflows; online literature and news retrieval use the hosted service.

[🧩 Capabilities](#supported-tasks) · [🚀 Quick Start](#quick-start) · [🌊 Knowledge and evidence](#knowledge) · [🤝 Models and tools](#models) · [🔬 Further research tasks](#research-workflows) · [📖 Documentation](#documentation) · [📝 Roadmap](#todo)

<a id="supported-tasks"></a>

## 🧩 Capabilities at a Glance

OceanGraph provides **one unified entrypoint and five focused Skills**. Use [`oceangraph`](agent-skills/oceangraph/SKILL.md) to let the agent select and coordinate tasks, or choose a focused Skill:

| What you want to do | Skill |
| --- | --- |
| Retrieve papers and news; produce cited reviews, investigations or trend reports | [`oceangraph-research`](agent-skills/oceangraph-research/SKILL.md) |
| Compare an idea with prior work and identify overlap and questions to validate | [`oceangraph-idea-grounding`](agent-skills/oceangraph-idea-grounding/SKILL.md) |
| Inspect coverage gaps, generate testable hypotheses or plan observations | [`oceangraph-idea-generate`](agent-skills/oceangraph-idea-generate/SKILL.md) |
| Check scientific claims or validate how approved analyses relate to them | [`oceangraph-claim-check`](agent-skills/oceangraph-claim-check/SKILL.md) |
| Run or reuse forecasts; produce figures, numerical summaries and reports | [`oceangraph-forecast`](agent-skills/oceangraph-forecast/SKILL.md) |

<a id="quick-start"></a>

## 🚀 Quick Start

Start with literature retrieval, then configure forecasting or other research workflows as needed. **Python 3.10+ is recommended.** For Skills, install and sign in to **Codex CLI or Claude Code** first. The terminal commands below target Linux/macOS.

### 1. Get the Project

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
cp -n .env.example .env
```

Run the following commands from the repository root. Keep your existing configuration if `.env` is already present.

<a id="api-token"></a>

### 2. Configure Retrieval

Open the [API Token registration page](http://111.228.56.206:8688/), complete email verification and copy your personal Token. Set these values in `.env`:

```dotenv
OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

### 3. Start Your Agent

Choose one entrypoint. The connector prepares the project Python environment, installs the CLI and all six Skills, loads local configuration and starts the selected agent.

**Codex:**

```bash
python3 OceanGraph/scripts/connect-codex.py
```

**Or Claude Code:**

```bash
python3 OceanGraph/scripts/connect-claude.py
```

### 4. Send Your First Task

In Codex chat, enter:

```text
$oceangraph-research Find papers on South China Sea spring warm pool formation and decay and save a cited brief.
```

In Claude Code, replace `$oceangraph-research` with `/oceangraph-research`.

**Expected result:** a short answer with source citations and the location of the saved brief. Follow up with a mechanism, region or evidence gap to investigate further.

This direct retrieval and host-agent synthesis path needs only the configuration above. Some structured CLI assessments require a separate model service. Standalone CLI use does not require an agent; see [CLI usage](docs/README.md#cli).

<a id="knowledge"></a>

## 🌊 Bring Domain Knowledge into Research

OceanGraph connects ocean concepts, scientific literature and news events to provide traceable knowledge and evidence. Research tools retrieve papers and news about a topic, organize findings, disagreements and scope conditions, and retain sources in briefs or structured artifacts.

For a question about South China Sea spring warm pool formation and decay, you can first retrieve relevant work, then compare proposed mechanisms, check how an idea overlaps with existing methods, or look for supporting evidence and counterexamples. Saved research state can also support coverage analysis, hypothesis generation and observation planning.

```text
$oceangraph-research Find studies on South China Sea spring warm pool formation and decay.
Summarize the main mechanisms and disagreements, and save a cited brief.
```

![OceanGraph research retrieval, source inspection and cited brief](docs/assets/oceangraph-research-terminal.gif)

*The research terminal replay uses saved real run artifacts and current Skill commands, with compressed waits.*

<a id="models"></a>

## 🤝 Connect General Agents with Specialized Models

OceanGraph Skills connect general agents, specialized ocean models and research tools to support research analysis, ocean forecasting, visualization and report generation.

For example, after providing existing forecast file locations, initialization and target dates, request:

```text
$oceangraph-forecast Use my existing South China Sea forecast files to plot SST
and sea surface height with surface currents for the target date.
Summarize the results without running new inference.
```

![OceanGraph ocean forecasting and regional visualization](docs/assets/oceangraph-forecast-terminal.gif)

*The forecast replay uses saved real outputs initialized on 2024-03-20 for target date 2024-03-21, and shows the current prediction and plotting entrypoints. Waits are compressed.*

See the [forecast setup guide](agent-skills/oceangraph-forecast/SETUP.en.md) for model deployment, input data and rendering environment requirements.

<a id="research-workflows"></a>

## 🔬 Further Research Tasks

With initial evidence in hand, compare an idea with prior work, develop hypotheses or check a claim. These requests use Codex syntax; replace the initial `$` with `/` in Claude Code.

**Compare an idea:**

```text
$oceangraph-idea-grounding I want to use nighttime cooling rate to predict coral
bleaching. Compare the research objects, data and methods in prior work,
and identify overlap.
```

**Generate testable hypotheses:** First provide an existing research Workspace ID or location. Coverage analysis needs its saved claims and search history.

```text
$oceangraph-idea-generate Inspect coverage gaps in the Workspace I provided.
Generate evidence-backed, testable hypotheses and explain the additional
observations needed.
```

**Check a scientific claim:**

```text
$oceangraph-claim-check Check the claim that marine heatwaves will cause all
corals to die. Organize supporting evidence and counterexamples,
distinguishing species, depth and exposure conditions.
```

Continue in the same host-agent conversation with focused questions about the results:

> Compare the data and methods in these studies. Which mechanism explanations remain contested?
>
> For one disagreement, organize supporting evidence, counterexamples and the observations still needed.

Structured tasks check inputs such as an existing Workspace, Hypothesis Card or approved analysis. See the [Skill guide](agent-skills/README.md) for input requirements, complete invocations and outputs.

<a id="documentation"></a>

## 📖 Documentation

| Use case | Documentation |
| --- | --- |
| Install and use Skills | [Agent Skills guide](agent-skills/README.md) |
| Configure services and run the CLI | [Configuration and CLI guide](docs/README.md) |
| Deploy forecast models and prepare the runtime | [Forecast environment setup](agent-skills/oceangraph-forecast/SETUP.en.md) |
| Generate and validate forecast reports | [Forecast report guide](agent-skills/oceangraph-forecast/references/report.md) |
| Explore the architecture and development interfaces | [Architecture and interfaces](OceanGraph/docs/HANDOFF.md) |

<a id="todo"></a>

## 📝 Roadmap

- [x] Provide ocean research CLI tools and Skills for Codex and Claude Code.
- [x] Support XiHe forecasts, output reuse and regional/global visualization.
- [ ] Add support for the Wenhai model.
- [ ] Support dynamic knowledge base updates.
- [ ] Expand ocean knowledge, datasets and specialized model adapters.
- [ ] Add task benchmarks, forecast evaluations and reproducible examples.

Building on these knowledge, model and tool capabilities, future work will also explore **OceanRSI**: an agent research direction focused on scientific task execution, evaluation feedback and continuous improvement.

<a id="license"></a>

## 📄 License

This project is licensed under the [MIT License](LICENSE).
