<h1 align="center">OceanGraph: Knowledge-Graph Research Workflows for Ocean Science</h1>

<p align="center">
  🌐 <a href="./README_zh.md">简体中文</a>
</p>

<p align="center">
  A pip-installable client and CLI for ocean-science research workflows powered by the hosted<br> OceanGraph knowledge graph.
</p>

<p align="center">
  🌊 <a href="https://precise-broadcast-editing-dietary.trycloudflare.com/"><strong>Open the OceanGraph Web Demo</strong></a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.9-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Interface" src="https://img.shields.io/badge/interface-CLI--first-purple">
  <img alt="Artifacts" src="https://img.shields.io/badge/outputs-local%20artifacts-orange">
</p>


---

## ✨ Overview

OceanGraph provides two parallel entry paths:

- **Unified Agent (recommended):** describe the research outcome with `oceangraph ask`. The built-in Agent selects Skills, retrieves evidence, creates task-specific artifacts, and saves multi-round state in a Workspace.
- **Direct CLI (optional):** call `search-*` or `report *` when you already know the exact retrieval or report operation you want.

The direct CLI is not a prerequisite for the Agent. After installation and API configuration, you can start with `oceangraph ask` immediately; you do not need to run a search or generate a report first.

Reports always include deterministic, source-backed evidence sections. If you configure your own OpenAI-compatible LLM provider, selected report sections can also include LLM-assisted synthesis grounded in the saved evidence.

## 📑 Table of Contents

- [🚀 Quick Start](#-quick-start)
- [🔑 API Token](#-api-token)
- [🤖 Optional LLM Synthesis](#-optional-llm-synthesis)
- [⚙️ Configuration](#️-configuration)
- [🧪 Environment and Auth Test](#-environment-and-auth-test)
- [🧩 Supported Tasks and User Services](#-supported-tasks-and-user-services)
- [🧭 Unified Agent Workflow](#-unified-agent-workflow)
- [🔎 Evidence Search Commands](#-evidence-search-commands)
- [🧠 Evidence Report Commands](#-evidence-report-commands)
- [🛠 Optional Direct CLI Workflow](#-optional-direct-cli-workflow)
- [📦 Outputs and Artifacts](#-outputs-and-artifacts)
- [🧑‍💻 Agent Skills](#agent-skills)
- [🚨 Troubleshooting](#-troubleshooting)
- [🗂 Repository Layout](#-repository-layout)
- [🧭 Roadmap](#-roadmap)
- [📄 License](#-license)

## 🚀 Quick Start

### What is required?

| Item | Requirement |
| --- | --- |
| Python 3.9+ and the `oceangraph` package | **Required.** |
| OceanGraph API token | **Required for online retrieval.** Not required for `--offline --plan-only`. |
| Research question | **Required** when using `ask`. |
| OpenAI-compatible LLM | **Optional.** `ask` routing, Hosted API retrieval, Workspaces, deterministic reports, and Resources work without it. |
| Local PDF/XML/JSON/NetCDF/Resource files | **Optional.** Add them only when the task needs local material. |
| `--workspace-id` | **Optional for the first request.** Use the returned ID only when continuing the same investigation. |
| `search-*` and `report *` commands | **Optional direct interfaces.** They do not need to run before `ask`. |
| Observation dependencies | **Optional.** Install the `observations` extra only for local NetCDF analysis. |

### 1. Install

From GitHub:

```bash
pip install "git+https://github.com/OceanGPT/OceanGraph.git#subdirectory=oceangraph"
```

For local development:

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
python -m pip install -e ./oceangraph
```

To use local NetCDF/observation analysis, install the optional dependencies instead:

```bash
python -m pip install -e "./oceangraph[observations]"
```

You should now have:

```bash
oceangraph -h
```

### 2. Get an API Token

Open the [OceanGraph API Access page](http://111.228.56.206:8688/#quick-start), create a personal `og_live_...` token, and keep it private.

> For details, see [🔑 API Token](#-api-token).

### 3. Configure

Set your hosted API base URL and personal API token:

```bash
export OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
export OCEANGRAPH_API_KEY="og_live_your_token_here"
export OCEANGRAPH_RUNS_DIR="./runs"
export OCEANGRAPH_TIMEOUT=300
```

No LLM configuration is required for the first run. Add the `OCEANGRAPH_LLM_*` variables later only if you want model-assisted synthesis or adjudication.

> For details, see [🤖 Optional LLM Synthesis](#-optional-llm-synthesis) and [⚙️ Configuration](#️-configuration).

### 4. Check the Connection (Recommended)

```bash
oceangraph health
oceangraph config
oceangraph auth status
oceangraph auth usage
```

The first three checks are recommended before an online task. `auth usage` is optional and only displays account usage information.

> For details, see [🧪 Environment and Auth Test](#-environment-and-auth-test).

### 5. Use the Unified Agent (Recommended)

```bash
oceangraph ask \
  "Find evidence linking marine heatwaves to coral bleaching, then identify the main gaps" \
  --workflow-mode standard \
  --max-requests 4
```

The Agent selects the appropriate Skills, performs the required retrieval, creates a Workspace, and returns a `WS-...` ID. No earlier search or report command is needed.

### 6. Continue the Same Investigation (Optional)

Reuse the returned Workspace ID only when you want a follow-up to use the same evidence and research state:

```bash
oceangraph ask \
  "Now check counterevidence and scope conditions after 2015" \
  --workspace-id WS-... \
  --max-requests 2
```

Use `--workflow-mode flash`, `standard`, or `full` to control depth. Use `--plan-only` to preview routing without calling the Hosted API.

### Optional: Run a Direct Search

Use this path when you explicitly want one retrieval operation without Agent task planning:

```bash
oceangraph search-events \
  --query "coral bleaching" \
  --top-k 5
```

The command saves a search artifact package under `runs/<run_id>/`.

### Optional: Generate a Fixed Report

Use this path when you explicitly want one of the predefined report types:

```bash
oceangraph report trend \
  --query "coral bleaching trends under warming oceans" \
  --top-k 5
```

The report is saved as `runs/<run_id>/report-trend.md`. This command is independent of `ask`.

## 🔑 API Token

Online retrieval through `ask`, `search-*`, or query-based `report` commands requires a personal `og_live_...` API token. Offline planning and local-only operations do not.

1. Open the [OceanGraph API Access page](http://111.228.56.206:8688/#quick-start).
2. Go to the **API Access** section.
3. Complete email verification.
4. Create a token and copy it when it is shown.

The token is shown only once. Do not commit it to git, paste it into README examples, or save it in run artifacts.

## 🤖 Optional LLM Synthesis

OceanGraph CLI does **not** ship with a shared LLM key. The built-in Agent does not require one for deterministic routing and Hosted API retrieval. Configure your own OpenAI-compatible provider only when you want LLM-assisted synthesis or adjudication.

Leave these variables empty if you only want deterministic evidence reports.

```bash
export OCEANGRAPH_LLM_BASE_URL="https://your-provider.example/v1"
export OCEANGRAPH_LLM_API_KEY="your_llm_api_key_here"
export OCEANGRAPH_LLM_MODEL="your-model-name"
export OCEANGRAPH_LLM_TIMEOUT=120
```

When configured, report commands attempt evidence-grounded synthesis and save redacted LLM provenance files. If the provider is unavailable, the deterministic report is still generated and the terminal prints a short failure reason.

## ⚙️ Configuration

### Runtime Variables

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `OCEANGRAPH_API_BASE_URL` | No | `http://111.228.56.206:8688` | Hosted OceanGraph API base URL. |
| `OCEANGRAPH_API_KEY` | Yes for search/report/auth | empty | Personal `og_live_...` token. |
| `OCEANGRAPH_RUNS_DIR` | No | `./runs` | Local directory for run artifacts. |
| `OCEANGRAPH_WORKSPACES_DIR` | No | `./workspaces` | Persistent multi-round Workspace directory. |
| `OCEANGRAPH_SOURCE` | No | `hosted` | Retrieval source used by Agent workflows. |
| `OCEANGRAPH_NETWORK_POLICY` | No | `online` | Set to `offline` to disable network retrieval. |
| `OCEANGRAPH_TIMEOUT` | No | `300` | HTTP timeout in seconds. Increase for slow paper RAG. |
| `OCEANGRAPH_LLM_BASE_URL` | Optional | empty | OpenAI-compatible LLM base URL for synthesis. |
| `OCEANGRAPH_LLM_API_KEY` | Optional | empty | Your own LLM provider key. |
| `OCEANGRAPH_LLM_MODEL` | Optional | empty | LLM model name from your provider. |
| `OCEANGRAPH_LLM_TIMEOUT` | Optional | `120` | LLM request timeout in seconds. |

### Windows CMD

```bat
set OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
set OCEANGRAPH_API_KEY=og_live_your_token_here
set OCEANGRAPH_RUNS_DIR=.\runs
set OCEANGRAPH_TIMEOUT=300
```

### Windows PowerShell

```powershell
$env:OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
$env:OCEANGRAPH_API_KEY="og_live_your_token_here"
$env:OCEANGRAPH_RUNS_DIR=".\runs"
$env:OCEANGRAPH_TIMEOUT="300"
```

The `$env:...` form is temporary for the current PowerShell window. To use OceanGraph CLI or the Codex desktop app across future sessions, set user-level variables once:

```powershell
[Environment]::SetEnvironmentVariable("OCEANGRAPH_API_BASE_URL", "http://111.228.56.206:8688", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_API_KEY", "og_live_your_token_here", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_RUNS_DIR", "D:\oceangraph-test\runs", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_TIMEOUT", "300", "User")
```

Restart new terminals or the Codex desktop app after changing user-level variables.

### Linux / macOS

```bash
export OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
export OCEANGRAPH_API_KEY="og_live_your_token_here"
export OCEANGRAPH_RUNS_DIR="./runs"
export OCEANGRAPH_TIMEOUT=300
```

## 🧪 Environment and Auth Test

Run these checks after installation and configuration, especially before your first evidence search.

| Command | When to Use It | Expected Result |
| --- | --- | --- |
| `oceangraph health` | Check whether the hosted OceanGraph service is reachable. | Prints API status and base URL. |
| `oceangraph config` | Confirm which local settings the CLI will actually use. | Prints base URL, runs directory, timeout, and masked key status. |
| `oceangraph auth status` | Verify that your configured `og_live_...` token is accepted by the service. | Prints authenticated token status without revealing the full token. |
| `oceangraph auth usage` | Inspect token usage when the service returns usage information. | Prints a compact usage summary. |

+ If `config` says the API key is missing, set `OCEANGRAPH_API_KEY`.
+ If auth commands return `401`, create a fresh token from the API Access page.
> See [🚨 Troubleshooting](#-troubleshooting) for more fixes.

## 🧩 Supported Tasks and User Services

### Evidence Search

| Command | Scenario | Main Output |
| --- | --- | --- |
| `oceangraph search-papers` | Search paper evidence at matched-section granularity for scientific questions. | A run directory with normalized paper evidence. |
| `oceangraph search-events` | Search news evidence for marine events and recent public signals. | A run directory with normalized news evidence. |
| `oceangraph search-evidence` | Search both paper-side and news-side evidence for the same topic. | One combined evidence run. |

> For parameters and examples, see [🔎 Evidence Search Commands](#-evidence-search-commands).

### Thematic Reports

| Command | Scenario | Main Output |
| --- | --- | --- |
| `oceangraph report literature` | Build literature-review material from paper section evidence. | `report-literature.md`. |
| `oceangraph report event` | Build a marine event analysis report from news evidence. | `report-event.md`. |
| `oceangraph report concept` | Explain a named concept with graph context, scientific evidence, and public signals. | `report-concept.md`. |
| `oceangraph report trend` | Discuss long-term research signals and recent event signals for a trend topic. | `report-trend.md`. |

> For parameters and examples, see [🧠 Evidence Report Commands](#-evidence-report-commands).

### Existing Output Management

| Command | Scenario | Main Output |
| --- | --- | --- |
| `oceangraph run list` | Find previous local searches without opening folders manually. | Run list sorted by creation time. |
| `oceangraph run show <run_id>` | Review the query, status, evidence count, and artifact paths for one run. | Compact run summary. |
| `oceangraph run report <run_id>` | Regenerate the base `summary.md` from saved artifacts without searching again. | Updated `summary.md`. |

### Agent-Orchestrated Research Tasks

These tasks are available through the same `oceangraph ask` entry point. The router chooses one or more Skills from the question and available inputs.

| Task | What It Produces |
| --- | --- |
| Quick evidence | A small, decision-oriented set of paper or event evidence. |
| Literature review | A coverage-aware review plan, paper map, evidence matrix, and review report. |
| Event investigation | An event timeline, source table, mechanism evidence, and investigation report. |
| Trend report | Separate research evolution, recent public signals, and assessable observation trends. |
| Claim verification | A traceable verdict with supporting, conflicting, and missing evidence. |
| Research gap map | A map of searched, unsearched, sparse, and metadata-unknown areas. |
| Hypothesis grounding | A prior-art comparison and bounded overlap assessment for an idea. |
| Hypothesis generation | Testable hypothesis cards derived from evidence gaps and the research graph. |
| Observation planning | A reviewable dataset and ocean-observation plan for a saved hypothesis. |
| Data validation | Approved local analysis that records what a dataset can and cannot support. |

Local PDF, XML/TEI, JSON/JSONL, NetCDF/CDF, and exported Resource files can be supplied with repeated `--input` options.

## 🧭 Unified Agent Workflow

```text
question + optional files
        -> Agent router
        -> one or more task Skills
        -> hosted paper/news retrieval and local analysis
        -> persistent Workspace
        -> reports, evidence, graph, audit trail, and Resource export
```

The hosted OceanGraph API remains the retrieval backend; this client does not retrain its models or replace its vector database. The new layer adds task routing, explicit request budgets, durable state, multi-round continuation, local scientific-file handling, provenance, and reusable artifacts.

```bash
# Preview the selected tasks without network access
oceangraph --offline ask \
  "Investigate the 2024 global coral bleaching event" \
  --plan-only --json

# Inspect a saved Workspace
oceangraph workspace show WS-...

# Export it as a reusable Resource
oceangraph resource export WS-... --output my-resource
oceangraph resource validate my-resource

# Start the local browser interface
oceangraph web
```

The Web Workbench is available at `http://127.0.0.1:8765/` and uses the same planning and execution path as `ask`.

## 🔎 Evidence Search Commands

Search commands are the lowest-friction way to collect OceanGraph evidence and save it as local artifacts. They do not write reports beyond the base `summary.md`; use [🧠 Evidence Report Commands](#-evidence-report-commands) when you want task-focused Markdown reports.

### Search Command Matrix

| Command | Best For | Saved Evidence |
| --- | --- | --- |
| `oceangraph search-papers` | Scientific questions that need paper evidence and matched sections. | Paper evidence in `evidence.json`. |
| `oceangraph search-events` | Recent marine events, news coverage, and public signals. | News evidence in `evidence.json`. |
| `oceangraph search-evidence` | Topics where you want paper-side and news-side evidence together. | Combined paper and news evidence in one run. |

### Search Examples

```bash
oceangraph search-papers \
  --query "How does ocean acidification affect coral reef calcification?" \
  --top-k 5

oceangraph search-events \
  --query "coral bleaching" \
  --top-k 5

oceangraph search-evidence \
  --query "marine heatwave impacts on coral bleaching" \
  --top-k 5
```

### Search Parameters

| Parameter | Used By | Meaning |
| --- | --- | --- |
| `--query` | all search commands | User topic or question. |
| `--top-k` | all search commands | Number of evidence items requested from each source. |
| `--time-range` | news and combined search | Optional time intent, such as `year`, when supported by the hosted API. |
| `--start-date`, `--end-date` | news and combined search | Optional date boundaries. |
| `--types` | search commands | Optional evidence type hints. |

Every search command creates a complete `runs/<run_id>/` package with `request.json`, `response.json`, `evidence.json`, `summary.md`, and `metadata.json`.

## 🧠 Evidence Report Commands

### Report Commands

| Report | Input Mode | Search Strategy | Main Sections | Output |
| --- | --- | --- | --- | --- |
| `report literature` | `--query` or saved `run_id` | Paper evidence | evidence map, key papers, matched sections, source links, optional synthesis | `report-literature.md` |
| `report event` | `--query` or saved `run_id` | News evidence | coverage, event clusters, source articles, timeline, optional synthesis | `report-event.md` |
| `report concept` | `--query` only | Paper + news evidence | working definition, related entities, scientific evidence, public signals, optional synthesis | `report-concept.md` |
| `report trend` | `--query` only | Paper + news evidence | time semantics, long-term research signals, recent event signals, direction-of-change assessment, evidence gaps | `report-trend.md` |

### Report Examples

```bash
oceangraph report literature \
  --query "How does ocean acidification affect coral reef calcification?" \
  --top-k 5

oceangraph report event \
  --query "coral bleaching" \
  --top-k 5

oceangraph report concept \
  --query "ocean acidification" \
  --top-k 5

oceangraph report trend \
  --query "coral bleaching trends under warming oceans" \
  --top-k 5
```

`report literature` and `report event` can also regenerate from existing runs:

```bash
oceangraph report literature <run_id>
oceangraph report event <run_id>
```

`report concept` and `report trend` intentionally require `--query`. A saved search query is not always a clean concept or a temporal question, so these commands ask the user to state the concept or trend topic explicitly.

### Report Parameters

| Parameter | Used By | Meaning |
| --- | --- | --- |
| `--query` | all report commands | User topic or question. |
| `run_id` | literature, event | Read an existing run instead of calling the API. |
| `--top-k` | query mode | Number of evidence items requested from each search endpoint. |
| `--time-range` | event/trend/news search | Optional time intent passed to the API. |
| `--start-date`, `--end-date` | event/trend/news search | Optional date boundaries passed to the API. |
| `--types` | search commands | Optional evidence type hints passed to the API. |
| `--llm-max-items` | report commands | Maximum evidence items packed into optional LLM synthesis. Default: `12`. |

## 🛠 Optional Direct CLI Workflow

This is an optional low-level path for users who want to choose each retrieval command themselves. It is not part of the required `ask` workflow.

```bash
# 1. Check the hosted API
oceangraph health

# 2. Verify local configuration without leaking tokens
oceangraph config

# 3. Search paper section evidence
oceangraph search-papers --query "How does ocean acidification affect coral reef calcification?" --top-k 5

# 4. Search news event evidence
oceangraph search-events --query "coral bleaching" --top-k 5

# 5. Search both sources
oceangraph search-evidence --query "marine heatwave impacts on coral bleaching" --top-k 5

# 6. Browse local artifacts
oceangraph run list
oceangraph run show <run_id>
```

Search commands always save a local run package. Later commands read those artifacts instead of hiding everything inside terminal output.

## 📦 Outputs and Artifacts

Each evidence search creates:

```text
runs/<run_id>/
  request.json
  response.json
  evidence.json
  summary.md
  metadata.json
```

Reports add derived files:

```text
runs/<run_id>/
  report-literature.md
  report-event.md
  report-concept.md
  report-trend.md
  synthesis*.json              # only when LLM synthesis succeeds
  llm-request*.json            # redacted request provenance
  llm-response*.json           # raw provider response
```

Multi-round research also creates an isolated directory per Workspace:

```text
workspaces/<workspace_id>/
  workspace.json
  evidence-ledger.json
  open-questions.json
  claims.jsonl
  claim-evidence-links.jsonl
  graph-nodes.jsonl
  graph-edges.jsonl
  queries.jsonl
  events.jsonl
```

Each Workspace owns its goal, request budget, retrieved evidence, decisions, and outputs. A follow-up changes only the Workspace named by `--workspace-id`; independent investigations therefore do not share mutable state.

### Artifact Roles

| File | Role |
| --- | --- |
| `request.json` | User input and request metadata for reproducing the run. It never stores bearer tokens. |
| `response.json` | Raw API response for reproducibility. |
| `evidence.json` | Normalized evidence schema v2 with stable common fields plus `paper` or `news` metadata. |
| `summary.md` | Short human- and agent-readable summary for the base search. |
| `metadata.json` | Run provenance, status, timestamps, evidence counts, and derived artifact index. |
| `report-*.md` | Markdown reports generated for each report command. |
| `synthesis*.json` | Structured LLM synthesis output when configured and successful. |

### Evidence Sources

| Source | User-Facing Evidence | Used By |
| --- | --- | --- |
| `paper_wiki` | Paper and matched section evidence. | Paper search, literature reports, concept/trend reports. |
| `news_wiki` | News article and event-cluster evidence. | Event search, event reports, concept/trend reports. |

`evidence.json` is designed to be readable by notebooks, scripts, and agent workflows. Most users can start from `summary.md` or `report-*.md`, then open `evidence.json` only when they need structured source records.

<a id="codex-skill"></a>
<a id="agent-skills"></a>

## 🧑‍💻 Agent Skills

OceanGraph has two Agent layers. The built-in `oceangraph ask` router is the default product interface and selects task Skills inside the CLI. The optional Codex and Claude Code entrypoints let an external coding Agent invoke the same CLI from a broader conversation. Both layers use the same hosted retrieval API and local artifacts.

### CLI with LLM vs Agent Skill

| CLI with LLM API | Agent Skill |
| --- | --- |
| User enters exact CLI commands. | Agent decides when to use the Skill, which commands to run, and how to order them. |
| Report structure is mostly fixed by the CLI workflow. | Agent can adjust report structure and detail level to the user's request. |
| Programmatic and reproducible. | Flexible and convenient for research-assistant workflows. |

### Skill Layout

Platform entrypoints are thin wrappers. Shared workflow rules are maintained once:

```text
agent-skills/
  shared/oceangraph-research/references/
  codex/oceangraph-research/
  claude/oceangraph-research/
```

### Setup

Codex and Claude Code use the same OceanGraph CLI configuration. First install the CLI following the steps in [🚀 Quick Start](#-quick-start).

For desktop or long-lived Agent clients, set Windows user-level environment variables once, then restart Codex Desktop, Claude Code, terminals, or IDE windows:

```powershell
[Environment]::SetEnvironmentVariable("OCEANGRAPH_API_BASE_URL", "http://111.228.56.206:8688", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_API_KEY", "og_live_your_token_here", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_RUNS_DIR", "D:\oceangraph-test\runs", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_TIMEOUT", "300", "User")
```

Install the Agent Skill entrypoint you need:

```powershell
# Codex
New-Item -ItemType Directory -Force "$env:USERPROFILE\.codex\skills\oceangraph-research\references" | Out-Null
Copy-Item -Recurse -Force ".\agent-skills\codex\oceangraph-research\*" "$env:USERPROFILE\.codex\skills\oceangraph-research"
Copy-Item -Recurse -Force ".\agent-skills\shared\oceangraph-research\references\*" "$env:USERPROFILE\.codex\skills\oceangraph-research\references"

# Claude Code project-local skill
New-Item -ItemType Directory -Force ".\.claude\skills\oceangraph-research\references" | Out-Null
Copy-Item -Force ".\agent-skills\claude\oceangraph-research\skill.md" ".\.claude\skills\oceangraph-research\skill.md"
Copy-Item -Recurse -Force ".\agent-skills\shared\oceangraph-research\references\*" ".\.claude\skills\oceangraph-research\references"
```

For one-off terminal sessions, temporary `$env:...` variables are also fine as long as you launch Codex CLI or Claude Code from the same PowerShell window.

### Use

Open the project in Codex Desktop, Codex CLI, or Claude Code. First ask:

```text
Please check my OceanGraph CLI setup. Run oceangraph config, oceangraph health, and oceangraph auth status. Do not search yet.
```

If configuration is valid, ask a research task:

```text
Write a concept brief for ocean acidification for marine-science graduate students. Separate paper evidence, news signals, evidence limits, and next search suggestions. Save an Agent-enhanced report.
```

### Skill Outputs

When the Skill handles a report-like request, the run directory may include:

```text
runs/<run_id>/
  report-concept.md             # deterministic CLI report
  report-concept.agent.md       # Agent-enhanced report
  agent-synthesis.json          # machine-readable Agent provenance
```

> Agent reports should keep normalized evidence and Agent synthesis visibly separate, and cite evidence IDs such as `P1`, `P2`, or `N1` when making claims.

## 🚨 Troubleshooting

| Symptom | What to Check |
| --- | --- |
| `oceangraph: command not found` | Reinstall with `python -m pip install -e ./oceangraph` and confirm your Python Scripts directory is on `PATH`. |
| `OCEANGRAPH_API_KEY configured: no` | Set `OCEANGRAPH_API_KEY` to your personal `og_live_...` token. |
| `401 Unauthorized` | The token is missing, expired, or copied incorrectly. Create a fresh token from the API Access page. |
| Search timeout | Increase `OCEANGRAPH_TIMEOUT`, for example `600`. |
| LLM synthesis unavailable | Configure `OCEANGRAPH_LLM_BASE_URL`, `OCEANGRAPH_LLM_API_KEY`, and `OCEANGRAPH_LLM_MODEL`, or use deterministic reports without LLM. |
| Old run cannot regenerate a new report | Re-run the query with the current CLI so `evidence.json` uses schema v2. |

## 🗂 Repository Layout

```text
README.md
README_zh.md
.env.example
.gitignore
LICENSE
run_oceangraph.py
agent-skills/
  shared/oceangraph-research/references/
  codex/oceangraph-research/
  claude/oceangraph-research/
oceangraph/
  pyproject.toml
  README.md
  src/oceangraph/
    cli.py
    client.py
    config.py
    artifacts.py
    evidence.py
    reports.py
  tests/
docs/
  HANDOFF.md
scripts/
  oceangraph-local
```

## 🧭 Roadmap

- Richer report exports such as Markdown bundles and CSV evidence indexes.
- Additional Agent/Skill workflows built on the existing Workspace and Resource contracts.
- More structured graph/entity metadata when the hosted API exposes it.

## 📄 License

This project is licensed under the MIT License. See [LICENSE](./LICENSE) for details.

Maintainers can start with the concise [handoff guide](docs/HANDOFF.md) for configuration, architecture, isolation, verification, and extension points.
