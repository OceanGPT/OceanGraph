<h1 align="center">OceanGraph: Knowledge-Graph Research Workflows for Ocean Science</h1>

<p align="center">
  🌐 <a href="./README_zh.md">简体中文</a>
</p>

<p align="center">
  A pip-installable client and CLI for ocean-science research workflows powered by the hosted<br> OceanGraph knowledge graph.
</p>

<p align="center">
  🌊 <a href="https://precise-broadcast-editing-dietary.trycloudflare.com/"><strong>Open the OceanGraph Web Demo</strong></a> · <a href="http://111.228.56.206:8688/">Retrieval service &amp; token</a> · <a href="#-quick-start">Start locally</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.9-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Interface" src="https://img.shields.io/badge/interface-Web%20%2B%20CLI-purple">
  <img alt="Artifacts" src="https://img.shields.io/badge/outputs-local%20artifacts-orange">
</p>


---

## ✨ Overview

OceanGraph helps turn an ocean-science question into a research record with sources: retrieve paper and news evidence, verify claims, compare research ideas, continue asking in the same conversation, and save reports and an HTML journal.

Browser Sessions, terminal Sessions and one-shot `ask` calls share the same Agent workflow:

- **Unified Agent (recommended):** ask in the local browser chat, use `oceangraph session`, or describe the outcome with `oceangraph ask`. The built-in Agent selects Skills, retrieves evidence, creates task-specific artifacts, and saves multi-round state in a Workspace.
- **Direct CLI (optional):** call `search-*` or `report *` when you already know the exact retrieval or report operation you want.

Reports record the evidence obtained, its sources and limitations. Your own OpenAI-compatible model enables the corresponding scientific assessments and English summaries. Insufficient evidence preserves gaps and incomplete status.

<a id="oceangraph-service"></a>

## 🌊 OceanGraph Service and Research Access

The [hosted OceanGraph service](http://111.228.56.206:8688/) supplies the ocean-science evidence retrieval used by this project. Its paper and news search interfaces return matched passages and source information for topics such as coral bleaching, marine heatwaves, seagrass restoration and blue carbon. The service homepage also provides API access, where users obtain their own tokens.

This repository turns those results into an ongoing research workflow: the Agent selects a task Skill, a Session keeps the research goal and conversation, and a Workspace records evidence and artifacts. Start with a question, follow up on counterexamples or scope conditions, compare prior methods, and inspect a report with sources and limitations.

### Public Resource Statistics

![OceanGraph homepage resource composition and category statistics](docs/assets/oceangraph-statistics.png)

Source: [OceanGraph service homepage](http://111.228.56.206:8688/), captured on 2026-11-03. These are the upstream project's reported release statistics for concepts, papers, news and graph nodes/relations. Online search and map results may use a different deployed version.

### What does each service do?

| Entry | Responsibility | When to use it |
| --- | --- | --- |
| [OceanGraph retrieval service and token access](http://111.228.56.206:8688/) | Hosted paper/news retrieval, configured through `OCEANGRAPH_API_BASE_URL` and `OCEANGRAPH_API_KEY`. | Obtain a personal token and connect to retrieval. |
| [Local Session Chat](http://127.0.0.1:8765/chat) | Questions, follow-ups, English summaries, evidence and an HTML journal. | Start `web` after configuration, then work in your browser. |
| [Local research workbench](http://127.0.0.1:8765/) | Scientific-file uploads, research views, artifacts and analysis approvals. | Use files or advanced controls for a task. |
| Your configured model service | Required scientific assessments and English presentation, using `OCEANGRAPH_LLM_*`. | Claim adjudication, idea comparison, hypothesis generation or model-assisted presentation. |

Browser Sessions, terminal Sessions and one-shot `ask` calls share the local Agent workflow. The hosted service returns evidence; the local layer manages tasks, multi-round state and delivery. Required model assessments use your configured model provider.

### Choose a starting route

| Your goal | Suggested entry | Start here |
| --- | --- | --- |
| Ask directly and keep exploring | Browser Session | The browser walkthrough in [Quick Start](#-quick-start). |
| Continue research in a terminal | `session "name"` | The terminal walkthrough in [Quick Start](#-quick-start). |
| Run one task or integrate a script | `ask "question"` or a direct retrieval API call | [Task menu](#-supported-tasks-and-user-services) and [API reference](#hosted-api). |

For example, verify “Marine heatwaves will cause all corals to die,” follow up with “Focus on survival counterexamples, distinguishing species and water depth,” then ask “What is the current conclusion?” The Session carries forward the research context; a request for the saved conclusion reads existing records.

## 📑 Table of Contents

- [🌊 Service and Research Access](#oceangraph-service)
- [🚀 Quick Start](#-quick-start)
- [🧾 Reading Results and Continuing](#reading-results)
- [🔌 Hosted and Local Session APIs](#hosted-api)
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
| OpenAI-compatible LLM | **Required for model-based scientific assessment and English summaries.** Optional for basic retrieval, routing, deterministic reports and Resource management. |
| Local PDF/XML/JSON/NetCDF/Resource files | **Optional.** Add them only when the task needs local material. |
| `--workspace-id` | **Optional for the first request.** Use the returned ID only when continuing the same investigation. |
| `search-*` and `report *` commands | Direct retrieval and report interfaces, used as needed. |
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

### 3. Configure Retrieval and the Model

For a local checkout, copy the configuration template:

```bash
cp .env.example .env
```

Fill in your own settings in `.env`. All keys and the model name below are placeholders:

```dotenv
OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
OCEANGRAPH_API_KEY=your_oceangraph_token
OCEANGRAPH_LLM_BASE_URL=https://your-provider.example/v1
OCEANGRAPH_LLM_API_KEY=your_llm_api_key
OCEANGRAPH_LLM_MODEL=your-model-name
```

| Goal | Configuration needed |
| --- | --- |
| Online paper/news retrieval and basic evidence reports | OceanGraph address and personal token. |
| Scientific assessment of online evidence, idea comparison and English summaries | Retrieval settings plus model endpoint, key and model name. |
| Open, inspect, resume or delete saved Sessions | Use the original state directory; these local operations add no API/model calls. |
| Local NetCDF analysis | Your files and the optional `observations` dependencies; required approvals still apply. |

`./scripts/oceangraph-local` reads `.env` automatically. For the installed `oceangraph` command, export the same variables in your shell; see [Configuration](#️-configuration) for platform examples. Scientific assessment requiring a model remains incomplete when that model is not configured.

> Fill the template with your own credentials and keep `.env` local. See the [API reference](#hosted-api) for integration details.

### 4. Check the Connection (Recommended)

```bash
./scripts/oceangraph-local health
./scripts/oceangraph-local config
./scripts/oceangraph-local auth status
./scripts/oceangraph-local auth usage
```

The first three checks are recommended before an online task. `auth usage` is optional and only displays account usage information.

> For details, see [🧪 Environment and Auth Test](#-environment-and-auth-test).

### 5. Use the Unified Agent (Recommended)

After configuring your API/model settings, choose browser chat or a terminal conversation. Both use the same named Sessions.

**Browser chat**

```bash
./scripts/oceangraph-local web --no-browser
```

Open **http://127.0.0.1:8765/chat**, choose **New session**, enter a name and ask your question. Questions appear on the right; English summaries, evidence and limits appear on the left. Keep typing to follow up. **HTML journal** opens the complete conversation. Refreshing or reopening restores saved history; **Delete session** asks for confirmation. The research workbench at `/` provides uploads and advanced controls. If the server runs on another machine, forward port 8765 over SSH before opening the URL locally.

![Browser Session walkthrough: create, ask, follow up, reopen, and delete](docs/assets/web-session.gif)

**Terminal conversation**

```bash
./scripts/oceangraph-local session "seagrass-demo" --workflow-mode standard --max-requests 3
```

Type a question and press Enter. For example, try these three inputs in order:

```text
Could you give me a short literature review on how seagrass restoration affects blue carbon storage?
And can you focus on field studies, especially how long the extra carbon stays stored?
So, what's the takeaway so far?
```

`/html` returns the HTML journal link; `/papers` lists sources. `/exit` saves and exits. Reopen the same name to continue; `/history` shows earlier questions. To delete after exiting:

```bash
./scripts/oceangraph-local session "seagrass-demo" --delete
# Type y to confirm; Enter or n cancels.
```

![Terminal Session walkthrough: ask, follow up, view HTML, resume, and delete](docs/assets/cli-session.gif)

The walkthroughs replay previously verified online answers locally, with output excerpts and shortened waits. Visible request counts belong to that recorded run; the recordings make no new API/model calls.

The local launcher reads `.env`; the installed `oceangraph` command uses exported environment variables. Both interfaces must use the same `OCEANGRAPH_WORKSPACES_DIR` to share Sessions. Exit the terminal Session before sending through the browser. Deletion moves conversation history to local `.sessions/.trash`; research Workspaces, papers, evidence and reports are kept. Reusing a deleted name starts fresh.

`--max-requests` is a **per-turn retrieval ceiling**, not a model-call limit; workflow modes may impose a lower ceiling. With an LLM configured, the English summary retries invalid output up to twice. It preserves the scientific verdict, source links and delivery status. History reads, reopening and `/html` use cached views without model calls. Set `OCEANGRAPH_SESSION_SUMMARY=false` to disable this extra presentation step.

For a single request:

```bash
oceangraph ask "Claim: Marine heatwaves will cause all corals to die." --max-requests 3
```

`Status` describes execution; `Task acceptance` describes delivery checks. `met` passes the current automatic rules, while `needs_more_evidence` and `needs_review` require follow-up. These checks do not replace source verification or expert review.

### 6. Continue the Same Investigation (Optional)

With Sessions, reopen the same name to continue. The `--workspace-id` examples below apply to individual `ask` calls.

Reuse the returned Workspace ID only when you want a follow-up to use the same evidence and research state:

```bash
oceangraph ask \
  "Now check counterevidence and scope conditions after 2015" \
  --workspace-id WS-... \
  --max-requests 2
```

Use `--workflow-mode flash`, `standard`, or `full` to control depth. Use `--plan-only` to preview routing without calling the Hosted API.

The Workspace saves conversation state for contextual follow-ups such as “continue,” “what about nighttime cooling rate?” and “the second paper's limitations”:

```bash
oceangraph ask "What about nighttime cooling rate?" --workspace-id WS-... --max-requests 2
oceangraph ask "The second paper's limitations?" --workspace-id WS-... --max-requests 0
```

For hypothesis grounding, the second command reuses saved passages and may still call the configured model; zero search requests does not disable the model. Chinese history questions such as `还缺什么证据？` and `目前结论是什么？` only read saved records and call neither API. Explicit replacements such as `replace temperature recovery rate with salinity change rate` are also supported. Open `report-conversation.md` to inspect the resolved question, paper numbering, and source reuse.

This conversation layer uses bounded rules and asks for clarification when references are ambiguous. Paper limitations are discussed within the supplied passages and research-idea comparison. Use `--new-topic` to create an isolated Workspace. Ordinary follow-ups do not require `--resume`.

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

The report is saved as `runs/<run_id>/report-trend.md`.

<a id="reading-results"></a>

## 🧾 Reading Results and Continuing

Start with the **summary and conclusion**, then inspect **evidence and limits**. Open the HTML journal for the complete trajectory.

| What you see | Meaning | Next step |
| --- | --- | --- |
| Conclusion / Verdict | An assessment within the available evidence and scope. | Check the source, population, dates, region and conditions. |
| Evidence | Passages and sources supporting, contradicting or qualifying a conclusion. | Expand the passage and consult the original paper when needed. |
| Limits | Uncovered scope, insufficient evidence or outstanding checks. | Follow up on a specific gap. |
| Next question | A suggested direction from the current result. | Choose whether it serves your research goal. |
| `success` / `completed` | The current execution step finished. | Also inspect delivery checks; reading saved history can finish successfully. |
| `partial` | Some artifacts exist, with retrieval, assessment or delivery requirements outstanding. | Read limits and add evidence, configuration or inputs. |
| `met` / `needs_more_evidence` / `needs_review` | Current delivery rules passed, evidence is still missing, or human review is needed. | Verify scientific sources even after automatic checks pass. |

For example, `not_supported_by_current_evidence` means the retrieved evidence does not support the claim. Interpret it alongside counterexamples and scope conditions; one search cannot establish a universal conclusion across every ocean region and condition.

### Three common next steps

- **Gather more evidence:** `Continue verification, focusing on survival counterexamples and water depth.` Continue searching and assessing the current topic.
- **Read the saved conclusion:** `What is the current conclusion?` Read saved results without new retrieval or scientific assessment.
- **Change research topic:** create a differently named Session to keep goals and state separate.

### Budgets and request counts

| Setting or count | Meaning |
| --- | --- |
| `--max-requests N` / browser Retrieval ceiling | Per-turn retrieval ceiling, also bounded by the selected Skill and workflow profile. |
| `--workflow-mode auto/flash/standard/full` | Research mode; depth and ceilings are defined for each task. |
| Retrieval requests | Retrieval requests actually made in this turn. |
| Model calls | Scientific assessment and English presentation calls, including presentation validation retries. |
| Reused sources | Previously saved sources reused in this turn. |

A higher retrieval ceiling does not guarantee a stronger conclusion. `--max-requests 0` may still permit a new model assessment of reusable evidence. History reads use saved results. Check request budgets separately from task delivery.

<a id="hosted-api"></a>

## 🔌 Hosted API Reference

This section is for developers integrating the service directly. Browser and Session users can follow Quick Start; the local client handles authentication, requests and evidence persistence.

<details>
<summary><strong>Expand: authentication, endpoints, request example and returned evidence</strong></summary>

**Base URL and authentication**

Base URL: `http://111.228.56.206:8688`. Store your personal token in `OCEANGRAPH_API_KEY`. Protected endpoints use:

```http
Authorization: Bearer YOUR_OCEANGRAPH_TOKEN
```

JSON retrieval requests also use `Content-Type: application/json`. This token authorizes hosted retrieval and account endpoints. The model provider uses a separate `OCEANGRAPH_LLM_API_KEY`.

**Upstream endpoints currently used by the client**

| Method and path | Purpose | Authentication |
| --- | --- | --- |
| `GET /api/health` | Service reachability. | No token required. |
| `GET /api/auth/me` | Current token status. | Bearer token. |
| `GET /api/auth/usage` | Usage information returned by the service. | Bearer token. |
| `POST /v1/search` | Papers and matched passages. | Bearer token. |
| `POST /v1/search/news` | News and event-related evidence. | Bearer token. |

**Minimal paper-search example**

Export your own `OCEANGRAPH_API_BASE_URL` and `OCEANGRAPH_API_KEY` in the current shell, then run:

```bash
curl "$OCEANGRAPH_API_BASE_URL/v1/search" \
  -H "Authorization: Bearer $OCEANGRAPH_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"marine heatwaves and coral bleaching","top_k":3}'
```

| Input | Meaning |
| --- | --- |
| `query` | A research topic or scientific question. |
| `top_k` | Requested candidate count, controlled separately from the number of retrieval rounds. |

The upstream service defines the raw response. Through the local CLI, it is saved as `response.json` and normalized into `evidence.json`. Common fields in the normalized record include:

| Local normalized field | Meaning |
| --- | --- |
| `title`, `summary` | Title and visible evidence content. |
| `url`, `source` | Source link and paper/news source category. |
| `score`, `rank` | Returned relevance score and local ordering; missing scores use a default. |
| `paper` or `news` | Available paper, passage or event metadata. |
| `provenance` | Provider, retrieval time and raw location recorded by the client. |

Unavailable fields can be empty, and a matched passage may cover only part of a paper. Evidence must be assessed before drawing a scoped conclusion.

**Connection and authentication failures**

For `401/403`, check the token and service authorization. For `429`, check usage and reduce request frequency. For timeouts or `5xx`, check service status. Quotas and available capabilities depend on the service's actual responses.

</details>

<a id="local-session-api"></a>

### Local Session API

These routes are served by `oceangraph web` at `http://127.0.0.1:8765` by default. The browser's Send button uses them to enter the shared Session workflow.

<details>
<summary><strong>Expand: local endpoints and a minimal message example</strong></summary>

| Method and path | Purpose |
| --- | --- |
| `GET /api/sessions` | List saved Sessions. |
| `POST /api/sessions` | Create, reopen or configure a named Session. |
| `GET /api/session?name=...` | Read the Session and saved English views. |
| `POST /api/session-jobs` | Submit a question and obtain an asynchronous job ID. |
| `GET /api/jobs/<id>` | Read job status and result. |
| `GET /api/session-journal?name=...` | Read the conversation's HTML journal. |
| `POST /api/session-delete` | Confirm moving a Session to local trash. |

Send JSON requests. Create a Session, then submit a question:

```bash
curl http://127.0.0.1:8765/api/sessions \
  -H 'Content-Type: application/json' \
  -d '{"name":"coral-research","workflow_mode":"standard","max_requests":3}'

curl http://127.0.0.1:8765/api/session-jobs \
  -H 'Content-Type: application/json' \
  -d '{"name":"coral-research","request":"Claim: Marine heatwaves will cause all corals to die.","confirmed":true}'
```

Read the returned `job_id`, then poll `/api/jobs/<id>`. The local server uses your configured retrieval and model credentials. It binds to localhost by default for local use or SSH forwarding; a multi-user deployment needs separate authentication and access controls.

</details>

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
| `OCEANGRAPH_SESSION_SUMMARY` | Optional | `true` | Enable English presentation when an LLM is configured; cached history adds no model calls. |
| `OCEANGRAPH_SESSION_SUMMARY_RETRIES` | Optional | `2` | Additional attempts for invalid summary output: `0`, `1`, or `2`. Every attempt counts as a model call. |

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
| `oceangraph web` | Ask and follow up in `/chat`; keep the advanced workbench at `/`. | Persistent Sessions, inline answers and HTML journals. |
| `oceangraph session "name"` | Continue research in the terminal using a saved name. | The same Session and Workspace state. |
| `oceangraph session "name" --delete` | Remove a finished conversation after confirmation. | History moved to local trash; research files retained. |
| `oceangraph run list` | Find previous local searches without opening folders manually. | Run list sorted by creation time. |
| `oceangraph run show <run_id>` | Review the query, status, evidence count, and artifact paths for one run. | Compact run summary. |
| `oceangraph run report <run_id>` | Regenerate the base `summary.md` from saved artifacts without searching again. | Updated `summary.md`. |

### Agent-Orchestrated Research Tasks

Browser Sessions, terminal Sessions and `ask` share these tasks. State your goal for the Agent to select a workflow, then make the object or scope of follow-ups explicit. The final column suggests directions; execution depends on current evidence and supplied inputs.

| Task | When to use it / example input | Main output | What to explore next |
| --- | --- | --- | --- |
| Quick evidence | “Find three papers about coral bleaching.” | A small evidence set with sources. | Refine keywords or move into a review. |
| Literature review | “Write a literature review on seagrass restoration and blue carbon.” | Coverage plan, paper map, evidence matrix and review. | Focus on field studies, timescales or disputes. |
| Event investigation | “Investigate the 2023 North Atlantic marine heatwave.” | Timeline, news sources and mechanism evidence. | Narrow dates, locations or competing explanations. |
| Trend report | “Are marine heatwaves becoming more intense?” | Research evolution, public signals and assessable observation trends. | Narrow the region, period or metric. |
| Claim verification | “Claim: Marine heatwaves will cause all corals to die.” | Verdict, supporting/conflicting/conditional evidence and gaps. | Find survival counterexamples by species and depth. |
| Hypothesis grounding | “Novelty check: use nighttime cooling rate to predict coral bleaching.” | Prior-work comparison and bounded overlap risk. | Compare specific methods, data and timescales. |
| Hypothesis generation | “Generate testable hypotheses from the coral bleaching evidence.” | Hypothesis Cards with evidence and test directions. | Develop one candidate and its scope. |
| Research gap map | In an existing investigation: “Map the current research gaps.” | Searched, unsearched, sparse and unknown coverage areas. | Investigate one declared coverage gap. |
| Observation planning | Supply a saved hypothesis: “Create an observation plan for this hypothesis.” | Data needs, variables, sampling and analysis draft. | Prepare suitable data and review the plan. |
| Data validation | Supply required files and approved analysis: “Validate analysis result.” | What the data tested, supported scope and limitations. | Inspect metrics, scope and untested components. |

Scientific semantic assessment for claim verification, hypothesis grounding and hypothesis generation requires a model. Gap mapping needs existing research state; observation planning needs a hypothesis; data validation needs the relevant files and approvals. Missing prerequisites prompt for input or preserve an incomplete status. Supply PDF, XML/TEI, JSON/JSONL, NetCDF/CDF or Resource files through `ask --input` or the research workbench; terminal Sessions also support `/attach PATH`.

## 🧭 Unified Agent Workflow

```text
question + optional files
        -> Agent router
        -> one or more task Skills
        -> hosted paper/news retrieval and local analysis
        -> persistent Workspace
        -> reports, evidence, graph, audit trail, and Resource export
```

The hosted OceanGraph API provides retrieval. The local Agent layer manages task routing, request budgets, durable state, multi-round continuation, scientific-file handling, provenance and reusable artifacts.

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

Session Chat is available at `http://127.0.0.1:8765/chat`; the research workbench is at `/`. Both reuse the existing Agent workflow. Session Chat also shares named conversation state with the terminal.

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

Use this path to choose individual retrieval and report commands.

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
docs/
  HANDOFF.md
  assets/
    web-session.gif
    cli-session.gif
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
