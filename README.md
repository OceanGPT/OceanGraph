<h1 align="center">OceanGraph: Research and Forecasting Skills for Ocean Science</h1>

<p align="center">🌐 <a href="README_zh.md">简体中文</a></p>

<p align="center">Research evidence, scientific ideas, claim checking and ocean forecasts.</p>

<p align="center">
  <a href="http://111.228.56.206:8688/">🔑 Get API Token</a>
  · <a href="agent-skills/README.md">🧩 Agent Skills</a>
  · <a href="docs/README.md">📖 Usage Guide</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.10-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Agents" src="https://img.shields.io/badge/agents-Codex%20%7C%20Claude%20Code-purple">
</p>

<a id="overview"></a>

## ✨ Overview

OceanGraph is a research and forecasting toolkit for ocean science. Given a research topic or forecasting request, it retrieves relevant literature and news, organizes research evidence, and combines XiHe forecasts with visualization and report generation. Use the CLI directly or access these capabilities through Skills in Codex or Claude Code.

## 📑 Table of Contents

- [✨ Overview](#overview)
- [🚀 Quick Start](#quick-start)
- [🧩 Supported Tasks](#supported-tasks)
- [📝 TODO](#todo)
- [📄 License](#license)

<a id="quick-start"></a>

## 🚀 Quick Start

### 1. Install

Prepare **Python 3.10+**. To use Agent Skills, also install and sign in to Codex CLI or Claude Code. Standalone [CLI usage](docs/README.md) does not require an agent.

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
python3 -m pip install -e ./OceanGraph/oceangraph
cp .env.example .env
```

<a id="api-token"></a>

### 2. Register an API Token

Open the [OceanGraph API Token registration page](http://111.228.56.206:8688/), complete email verification and copy your personal Token. Online evidence retrieval requires this Token; local forecast operations use their own configuration.

For the email-code CLI helper, see [API access and configuration](docs/README.md#api-access).

### 3. Configure

Set the following values in your local `.env`:

```dotenv
OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

Running new XiHe forecasts also needs a Linux deployment, model weights and inputs. For reusing outputs or plotting, configure the selected stage using the [forecast setup guide](agent-skills/oceangraph-forecast/SETUP.en.md).

### 4. Use a Skill

Choose your agent. The helper prepares the CLI, installs the six Skills and loads local configuration:

```bash
# Codex
python3 OceanGraph/scripts/connect-codex.py

# Claude Code
python3 OceanGraph/scripts/connect-claude.py
```

In agent chat, use `$oceangraph` in Codex or `/oceangraph` in Claude Code, followed by your request. For individual Skills and existing agent setups, see [installation and invocation](agent-skills/README.md#install).

Try your first task in the agent chat:

```text
$oceangraph-research Find papers on South China Sea spring warm pool formation and decay and save a cited brief.
```

In Claude Code, replace `$oceangraph-research` with `/oceangraph-research`.

**Expected result:** a short answer with source citations and the location of the saved brief.

<a id="supported-tasks"></a>

## 🧩 Supported Tasks

One unified entrypoint and five focused Skills:

| Skill | Supported tasks |
| --- | --- |
| [`oceangraph`](agent-skills/oceangraph/SKILL.md) | Select and coordinate research and forecast tasks. |
| [`oceangraph-research`](agent-skills/oceangraph-research/SKILL.md) | Paper/news retrieval, reviews, event investigations and trends. |
| [`oceangraph-idea-grounding`](agent-skills/oceangraph-idea-grounding/SKILL.md) | Compare prior work and check idea overlap. |
| [`oceangraph-idea-generate`](agent-skills/oceangraph-idea-generate/SKILL.md) | Generate hypotheses, map research coverage and plan observations. |
| [`oceangraph-claim-check`](agent-skills/oceangraph-claim-check/SKILL.md) | Check literature claims and validate approved analyses. |
| [`oceangraph-forecast`](agent-skills/oceangraph-forecast/SKILL.md) | XiHe forecasts, output reuse, ocean figures and reports. |

See the [Skill catalog](agent-skills/README.md) for detailed task descriptions, and the [usage guide](docs/README.md) for CLI parameters, examples and terminal replays.

<a id="todo"></a>

## 📝 TODO

- [x] Provide ocean research CLI tools and portable Skills for Codex and Claude Code.
- [x] Support XiHe forecasting and regional/global visualization.
- [ ] Expand ocean knowledge, datasets and model adapters.
- [ ] Add task benchmarks and forecast evaluation examples.

<a id="license"></a>

## 📄 License

This project is licensed under the [MIT License](LICENSE).
