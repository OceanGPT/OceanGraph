<h1 align="center">OceanGraph: Knowledge-Graph Research Workflows for Ocean Science</h1>

<p align="center">🌐 <a href="./README_zh.md">简体中文</a></p>

<p align="center">Ocean-science evidence retrieval for the terminal, Codex and Claude Code.</p>

<p align="center">
  <a href="http://111.228.56.206:8688/">Retrieval service &amp; token</a> · <a href="#quick-start">Start locally</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.9-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Interface" src="https://img.shields.io/badge/interface-CLI%20%7C%20Codex%20%7C%20Claude-purple">
</p>

## ✨ Overview

OceanGraph helps you retrieve ocean-science paper and news evidence, compare prior work, examine claims and save research with traceable sources. Retrieval uses the [hosted OceanGraph service](http://111.228.56.206:8688/).

In Codex or Claude Code, the `oceangraph-research` Skill guides query design, evidence-gap searches, source de-duplication and citation. **Your agent handles planning, follow-up questions and synthesis.** The CLI also provides direct searches and optional structured research workflows.

## 🧩 Supported Tasks

| Task | What it helps you do |
| --- | --- |
| Quick evidence | Find paper/news passages and their sources. |
| Literature review | Organize methods, findings and evidence gaps. |
| Event investigation | Compare reported events, timelines and explanations. |
| Trend report | Examine research and event signals with their limits. |
| Claim checking | Find support, counterexamples and scope conditions. |
| Prior-art comparison | Compare methods and describe the boundaries of a novelty claim. |
| Hypothesis generation | Develop testable ideas grounded in retrieved evidence. |
| Research gap map | Inspect coverage gaps in an existing research Workspace. |
| Observation planning | Specify data, variables and sampling for a saved hypothesis. |
| Data validation | Relate an approved local analysis to the claim it tests. |

Both agents explore evidence through one Skill. Structured CLI tasks may require a model, saved research state or local files; local analyses require their specified inputs and approvals. Saved research can also be exported as a reusable Resource.

<a id="quick-start"></a>

## 🚀 Quick Start

Before starting, prepare:

- **Python 3.9+** and internet access.
- **An OceanGraph API token** — required for retrieval in both routes. [Get a token](http://111.228.56.206:8688/).
- **For agent use:** Codex CLI or Claude Code installed and authenticated, with access to a working model.

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
```

Choose either route below.

### Use with Codex or Claude Code

This is **project-level setup**: the scripts install the Skill in this OceanGraph checkout, load its `.env` and start your agent here. The commands below follow the earlier `cd OceanGraph` step. You can also launch a script by its absolute path from another directory, but it still opens the agent in OceanGraph; other projects are not automatically configured.

When prompted, paste your **OceanGraph API token**. The helper saves it in local `.env`, installs the CLI and Skill, and opens your agent. Existing settings are reused.

**Your agent provides the model; the OceanGraph API token provides evidence retrieval.**

**Codex**

After the `cd OceanGraph` step, run in your terminal:

```bash
python scripts/connect-codex.py
```

Once Codex opens, enter this in its chat input and send:

```text
$oceangraph-research I've got an idea: use nighttime cooling rate to predict coral bleaching. Could you do a novelty check and see what's already been tried?
```

**Claude Code**

After the `cd OceanGraph` step, run in your terminal:

```bash
python scripts/connect-claude.py
```

Once Claude Code opens, enter this in its chat input and send:

```text
/oceangraph-research I've got an idea: use nighttime cooling rate to predict coral bleaching. Could you do a novelty check and see what's already been tried?
```

Continue in the same agent conversation to narrow the scope or investigate missing evidence. Ask it to save a cited report when you need a deliverable.

To update an existing installation, add `--replace-skill` to your connector command; it backs up and refreshes a different local Skill.

### Use from the command line

```bash
python -m pip install -e ./oceangraph
```

Create `.env` from [.env.example](.env.example) if you do not already have one, then fill in:

```dotenv
OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
OCEANGRAPH_API_KEY=your_oceangraph_token
```

Search for evidence:

```bash
./scripts/oceangraph-local search-papers --query "coral bleaching" --top-k 5
```

The Linux/macOS project launcher reads `.env` automatically. The installed `oceangraph` command uses exported environment variables. Use `search-events` for news or `search-evidence` for both sources; `--top-k` is the requested number of matches.

<details>
<summary>Optional: structured CLI tasks</summary>

For model-based scientific assessments, also configure an OpenAI-compatible model in `.env`:

```dotenv
OCEANGRAPH_LLM_BASE_URL=https://your-provider.example/v1
OCEANGRAPH_LLM_API_KEY=your_model_key
OCEANGRAPH_LLM_MODEL=your_model_name
```

Run a structured task:

```bash
./scripts/oceangraph-local ask "Claim: Marine heatwaves will cause all corals to die." --workflow-mode standard --max-requests 3
```

`--max-requests` is a per-turn retrieval ceiling; a task may use fewer requests, and model calls are counted separately.

Local PDF/NetCDF processing uses optional file dependencies and task-specific inputs. See [HANDOFF](docs/HANDOFF.md) for requirements and advanced interfaces.

</details>

## 🎬 See It in Action

### Codex: a prior-art search

![Codex uses the OceanGraph Skill to retrieve and compare prior work](docs/assets/codex-session.gif)

Actual terminal recording: select the Skill, ask a question, expand search terms, inspect evidence and produce a cited answer. Waiting time is shortened. The recording also uses optional CLI reports.

### Claude Code: a novelty check

![Claude Code uses the OceanGraph Skill — online log replay](docs/assets/claude-deepseek-replay.gif)

52-second log replay of a real online run: invoke the Skill, search twice, read evidence and inspect the saved answer excerpt. This is a log replay, not a live terminal recording; the final frame notes output limitations and counting corrections.

<details>
<summary>OceanGraph resource statistics</summary>

![OceanGraph resource composition and category statistics](docs/assets/oceangraph-statistics.png)

</details>

## 📦 Read and Reuse Results

- Searches save `metadata.json`, `evidence.json` and `summary.md` under `runs/`.
- Your agent can save a Markdown report and `agent-synthesis.json`, with source run IDs and evidence references.
- Structured CLI research is saved under `workspaces/`.

Licensed under the [MIT License](LICENSE).
