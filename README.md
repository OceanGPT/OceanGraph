<h1 align="center">OceanGraph CLI</h1>

<p align="center">
  <b>A CLI-first Python client for the hosted OceanGraph API</b>
</p>

<p align="center">
  <a href="./README_zh.md">简体中文</a> ·
  <a href="#-quick-start">Quick Start</a> ·
  <a href="#-api-token">API Token</a> ·
  <a href="#-supported-commands">Commands</a> ·
  <a href="#-outputs-and-artifacts">Artifacts</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.9-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Interface" src="https://img.shields.io/badge/interface-CLI--first-purple">
  <img alt="Artifacts" src="https://img.shields.io/badge/outputs-local%20artifacts-orange">
</p>

OceanGraph CLI lets users query the hosted OceanGraph API from a terminal, save reproducible local run artifacts, and generate evidence-grounded Markdown reports for humans, notebooks, and future agent workflows.

It is **not** the OceanGraph backend service. It does not ship Docker services, frontend code, server deployment logic, or shared secrets.

---

## ✨ Overview

OceanGraph CLI focuses on a simple user path:

1. Install the `oceangraph` command.
2. Configure an OceanGraph API token.
3. Check API health and local configuration.
4. Search paper/wiki or news/wiki evidence.
5. Save every search as a local `runs/<run_id>/` artifact package.
6. Generate literature, event, concept, or trend reports from saved evidence.

Reports always include deterministic, source-backed evidence sections. If you configure your own OpenAI-compatible LLM provider, selected report sections can also include LLM-assisted synthesis grounded in the saved evidence.

## 📑 Table of Contents

- [🚀 Quick Start](#-quick-start)
- [🔑 API Token](#-api-token)
- [⚙️ Configuration](#️-configuration)
- [🧩 Supported Commands](#-supported-commands)
- [🛠 CLI-First Workflow](#-cli-first-workflow)
- [🧠 Reports](#-reports)
- [📦 Outputs and Artifacts](#-outputs-and-artifacts)
- [🤖 Optional LLM Synthesis](#-optional-llm-synthesis)
- [🚨 Troubleshooting](#-troubleshooting)
- [🗂 Repository Layout](#-repository-layout)
- [🧭 Roadmap](#-roadmap)
- [📄 License](#-license)

## 🚀 Quick Start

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

You should now have:

```bash
oceangraph -h
```

### 2. Configure

Set your hosted API base URL and personal API token:

```bash
export OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
export OCEANGRAPH_API_KEY="og_live_your_token_here"
export OCEANGRAPH_RUNS_DIR="./runs"
export OCEANGRAPH_TIMEOUT=300
```

### 3. Test

```bash
oceangraph health
oceangraph config
```

### 4. Run Your First Search

```bash
oceangraph search-events \
  --query "recent coral bleaching caused by marine heatwaves" \
  --top-k 5 \
  --time-range year
```

The command saves a full artifact package under `runs/<run_id>/`.

### 5. Generate a Report

```bash
oceangraph report trend \
  --query "coral bleaching trends under warming oceans" \
  --top-k 5
```

The report is saved as `runs/<run_id>/report-trend.md`.

## 🔑 API Token

OceanGraph search endpoints require a personal `og_live_...` API token.

1. Open the OceanGraph website.
2. Go to the API Access page.
3. Complete email verification.
4. Create a token and copy it when it is shown.

The token is shown only once. Do not commit it to git, paste it into README examples, or save it in run artifacts.

## ⚙️ Configuration

### Runtime Variables

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `OCEANGRAPH_API_BASE_URL` | No | `http://111.228.56.206:8688` | Hosted OceanGraph API base URL. |
| `OCEANGRAPH_API_KEY` | Yes for search/report/auth | empty | Personal `og_live_...` token. |
| `OCEANGRAPH_RUNS_DIR` | No | `./runs` | Local directory for run artifacts. |
| `OCEANGRAPH_TIMEOUT` | No | `300` | HTTP timeout in seconds. Increase for slow paper/wiki RAG. |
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

### Linux / macOS

```bash
export OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
export OCEANGRAPH_API_KEY="og_live_your_token_here"
export OCEANGRAPH_RUNS_DIR="./runs"
export OCEANGRAPH_TIMEOUT=300
```

## 🧩 Supported Commands

| Command | Scenario | API Call | Main Output |
| --- | --- | --- | --- |
| `oceangraph health` | Check hosted API availability. | `GET /api/health` | Terminal status. |
| `oceangraph config` | Inspect local configuration safely. | none | Masked token status and paths. |
| `oceangraph auth status` | Check current token status. | auth endpoint | Terminal status, no full token. |
| `oceangraph auth usage` | Check usage information when supported. | auth endpoint | Terminal usage summary. |
| `oceangraph search-papers` | Search paper/wiki section evidence. | `POST /v1/search` | `runs/<run_id>/` with paper evidence. |
| `oceangraph search-events` | Search news/wiki event evidence. | `POST /v1/search/news` | `runs/<run_id>/` with news evidence. |
| `oceangraph search-evidence` | Search both paper and news evidence. | both search endpoints | Combined evidence run. |
| `oceangraph run list` | Browse saved runs. | none | Run table sorted by creation time. |
| `oceangraph run show <run_id>` | Inspect one saved run. | none | Compact run summary. |
| `oceangraph run report <run_id>` | Regenerate `summary.md`. | none | Updated base summary. |
| `oceangraph report literature` | Build literature review material. | paper search or saved run | `report-literature.md`. |
| `oceangraph report event` | Build marine event analysis material. | news search or saved run | `report-event.md`. |
| `oceangraph report concept` | Explain a concept with paper and news evidence. | combined search | `report-concept.md`. |
| `oceangraph report trend` | Discuss trend signals across papers and news. | combined search | `report-trend.md`. |

## 🛠 CLI-First Workflow

```bash
# 1. Check the hosted API
oceangraph health

# 2. Verify local configuration without leaking tokens
oceangraph config

# 3. Search paper/wiki section evidence
oceangraph search-papers --query "How does ocean acidification affect coral reef calcification?" --top-k 5

# 4. Search news/wiki event evidence
oceangraph search-events --query "recent coral bleaching caused by marine heatwaves" --top-k 5 --time-range year

# 5. Search both sources
oceangraph search-evidence --query "marine heatwave impacts on coral bleaching" --top-k 5

# 6. Browse local artifacts
oceangraph run list
oceangraph run show <run_id>
```

Search commands always save a local run package. Later commands read those artifacts instead of hiding everything inside terminal output.

## 🧠 Reports

### Report Commands

| Report | Input Mode | Search Strategy | Main Sections | Output |
| --- | --- | --- | --- | --- |
| `report literature` | `--query` or saved `run_id` | Paper/wiki evidence | evidence map, key papers, matched sections, source links, optional synthesis | `report-literature.md` |
| `report event` | `--query` or saved `run_id` | News/wiki evidence | coverage, event clusters, source articles, timeline, optional synthesis | `report-event.md` |
| `report concept` | `--query` only | Paper + news evidence | working definition, related entities, scientific evidence, public signals, optional synthesis | `report-concept.md` |
| `report trend` | `--query` only | Paper + news evidence | time semantics, long-term research signals, recent event signals, direction-of-change assessment, evidence gaps | `report-trend.md` |

### Report Examples

```bash
oceangraph report literature \
  --query "How does ocean acidification affect coral reef calcification?" \
  --top-k 5

oceangraph report event \
  --query "recent coral bleaching caused by marine heatwaves" \
  --top-k 5 \
  --time-range year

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

### Artifact Roles

| File | Role |
| --- | --- |
| `request.json` | Endpoint, HTTP method, and JSON body. It never stores bearer tokens. |
| `response.json` | Raw API response for reproducibility. |
| `evidence.json` | Normalized evidence schema v2 with stable common fields plus `paper` or `news` metadata. |
| `summary.md` | Short human- and agent-readable summary for the base search. |
| `metadata.json` | Run provenance, status, timestamps, evidence counts, and derived artifact index. |
| `report-*.md` | Markdown reports generated for each report command. |
| `synthesis*.json` | Structured LLM synthesis output when configured and successful. |

### Evidence Sources

| Source | Endpoint | Evidence Grain |
| --- | --- | --- |
| `paper_wiki` | `POST /v1/search` | Paper and matched section evidence. |
| `news_wiki` | `POST /v1/search/news` | News article and event-cluster evidence. |

Schema v2 keeps required common fields such as `summary`, `url`, `keywords`, and `graph_path` even when empty. Paper-only metadata is stored under `paper`; news-only metadata is stored under `news`. Non-applicable cross-source fields are not emitted.

```json
{
  "schema_version": "2.0",
  "items": [
    {
      "rank": 1,
      "source": "paper_wiki",
      "type": "paper_section",
      "title": "Example paper title",
      "summary": "Matched section evidence...",
      "url": "",
      "paper": {
        "publication": {"year": 2019, "provenance": "raw.paper.year"},
        "study_period": {"start_year": 1986, "end_year": 2017, "provenance": "text_inferred"}
      },
      "raw": {}
    }
  ]
}
```

Schema v2 is intentionally not backward-compatible for workflow report regeneration. Run a new query with the current CLI when an older run has no `schema_version: "2.0"`.

## 🤖 Optional LLM Synthesis

OceanGraph CLI does **not** ship with a shared LLM key. Users who want LLM-assisted synthesis should configure their own OpenAI-compatible provider.

Leave these variables empty if you only want deterministic evidence reports.

```bash
export OCEANGRAPH_LLM_BASE_URL="https://your-provider.example/v1"
export OCEANGRAPH_LLM_API_KEY="your_llm_api_key_here"
export OCEANGRAPH_LLM_MODEL="your-model-name"
export OCEANGRAPH_LLM_TIMEOUT=120
```

When configured, report commands attempt evidence-grounded synthesis and save redacted LLM provenance files. If the provider is unavailable, the deterministic report is still generated and the terminal prints a short failure reason.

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
```

## 🧭 Roadmap

- Richer report exports such as Markdown bundles and CSV evidence indexes.
- Future Agent/Skill workflows that read OceanGraph run artifacts.
- More structured graph/entity metadata when the hosted API exposes it.

## 📄 License

MIT
