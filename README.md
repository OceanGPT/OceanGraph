<h1 align="center">OceanGraph: Research and Forecasting Skills for Ocean Science</h1>

<p align="center">🌐 <a href="README_zh.md">简体中文</a></p>

<p align="center">Research evidence, scientific ideas, claim checking and ocean forecasts.</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.10-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Agents" src="https://img.shields.io/badge/agents-Codex%20%7C%20Claude%20Code-purple">
</p>

## ✨ Overview

OceanGraph provides a unified Skill and five focused entrypoints for research evidence, prior-art comparison, hypothesis development, claim checking and XiHe forecasting. The forecast Skill also supports plotting, numerical summaries and reports as individual tasks. Codex and Claude Code share the same Skill instructions and execution tools.

**API access:** ask the OceanGraph maintainer for the public service/registration URL, then complete email verification to obtain your Token. If you already have a service address, the [API application guide](docs/README.md#api-access) provides an email-code helper. Put the address and Token in local `.env`. Only tasks that retrieve online evidence require this access.

| Skill | Supported tasks |
| --- | --- |
| [`oceangraph`](agent-skills/oceangraph/SKILL.md) | Select the appropriate business Skill and coordinate tasks across stages. |
| [`oceangraph-research`](agent-skills/oceangraph-research/SKILL.md) | Paper/news retrieval, literature synthesis, specific event investigations, and research/event trend reports. |
| [`oceangraph-idea-grounding`](agent-skills/oceangraph-idea-grounding/SKILL.md) | Find prior work, compare method overlap, and describe differences and novelty boundaries. |
| [`oceangraph-idea-generate`](agent-skills/oceangraph-idea-generate/SKILL.md) | Inspect research coverage gaps, generate testable hypotheses, and plan observations and data needs for saved hypotheses. |
| [`oceangraph-claim-check`](agent-skills/oceangraph-claim-check/SKILL.md) | Assess support, counterexamples and scope conditions for scientific claims; validate the relation between approved data analyses and claims. |
| [`oceangraph-forecast`](agent-skills/oceangraph-forecast/SKILL.md) | Access setup, preprocessing, single-day/multi-day XiHe forecasts, output validation and reuse, global/regional plots, numerical summaries, background evidence and forecast reports. |

Browse the [Skill catalog](agent-skills/README.md) or the [usage guide, CLI parameters and demos](docs/README.md). Licensed under [MIT](LICENSE).

<a id="quick-start"></a>

## 🚀 Quickstart

Prepare **Python 3.10+** and an installed, authenticated Codex CLI or Claude Code. XiHe tasks additionally need your own Linux deployment, weights and inputs; see [forecast setup](agent-skills/oceangraph-forecast/SETUP.en.md).

Get the repository and create local configuration:

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
cp .env.example .env
```

Fill in the service address and Token supplied to you:

```dotenv
OCEANGRAPH_API_BASE_URL=https://your-oceangraph-service.example
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

Choose an agent. Its helper prepares the CLI, installs the six Skills and loads local configuration:

```bash
# Codex
python3 OceanGraph/scripts/connect-codex.py

# Claude Code
python3 OceanGraph/scripts/connect-claude.py
```

In the agent chat, invoke `$oceangraph` for Codex or `/oceangraph` for Claude Code, followed by your request. You can also invoke a focused Skill directly.

To install only one entrypoint, add `--skill <name>` to the connection command. For example, `--skill oceangraph-forecast` installs the multi-task forecast Skill and does not require a retrieval Token just to start. Existing agent users can use the [standalone installer](agent-skills/README.md#install). Detailed task examples, configuration options and animations are in the [usage guide](docs/README.md).
