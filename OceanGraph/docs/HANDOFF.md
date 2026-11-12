# OceanGraph Functional and Operational Handoff

## Capabilities

OceanGraph supports ocean-science research through browser chat, terminal Sessions and one-shot `ask` requests. The Agent selects a task Skill, retrieves paper/news evidence through the hosted API, and uses the configured model for the required assessments and English summaries. Workspaces store research data; Sessions preserve conversations. Outputs include reports, HTML journals and reusable Resources.

| Skill | Purpose |
| --- | --- |
| ocean-quick-evidence | Collect a compact set of traceable paper or event evidence. |
| ocean-literature-review | Produce a coverage plan, paper map, evidence matrix and review. |
| ocean-event-investigator | Organize an event timeline, news sources and mechanism evidence. |
| ocean-trend-report | Analyze research evolution, public signals and assessable observation trends. |
| ocean-claim-verifier | Assess a claim using supporting, conflicting and conditional evidence. |
| ocean-research-gap-map | Map research coverage, gaps and unknown areas. |
| ocean-hypothesis-grounding | Compare an idea with prior work and assess overlap within the search scope. |
| ocean-hypothesis-generator | Generate testable hypotheses from evidence and research gaps. |
| ocean-observation-planner | Design data requirements and an observation plan for a saved hypothesis. |
| ocean-data-validation | Determine what an approved local analysis supports. |

Supported scientific inputs include PDF, XML/TEI, JSON/JSONL, NetCDF/CDF and Resource files. Artifacts include literature and evidence records, reports, Claim/research graphs, observation and analysis plans, and reusable Resources.

## Configuration and Use

Install and configure from the repository root:

```bash
python -m pip install -e ./oceangraph
cp .env.example .env
```

For PDF and local NetCDF processing, use `python -m pip install -e './oceangraph[full]'`. Individual extras are `[documents]` for PDF and `[observations]` for NumPy/SciPy analysis. PDF requires extractable text; scanned files need external OCR. The observation adapters use SciPy for classic NetCDF; NetCDF-4/HDF5 inputs need conversion.

| Configuration | Purpose |
| --- | --- |
| `OCEANGRAPH_API_BASE_URL`, `OCEANGRAPH_API_KEY` | Hosted OceanGraph retrieval service and personal token. |
| `OCEANGRAPH_LLM_BASE_URL`, `OCEANGRAPH_LLM_API_KEY`, `OCEANGRAPH_LLM_MODEL` | Model used for scientific assessment and English summaries. |
| `OCEANGRAPH_WORKSPACES_DIR`, `OCEANGRAPH_RUNS_DIR` | Persistent state and run-artifact directories. |
| `OCEANGRAPH_SESSION_SUMMARY`, `OCEANGRAPH_SESSION_SUMMARY_RETRIES` | English presentation switch and validation retries; defaults are `true` and `2`. |

The local launcher reads `.env`; the installed `oceangraph` command reads exported environment variables. Online retrieval requires an OceanGraph token. Model-dependent assessment requires the endpoint, key and model name. `config` lists missing model settings. Basic retrieval, deterministic reports and local state management are available independently.

For Codex CLI, run `python scripts/connect-codex.py` from the checkout. It prepares the project virtual environment and CLI, installs the existing Skill and shared references into `.agents/skills`, loads `.env`, and starts Codex with that environment. Missing retrieval tokens are entered privately once. `--setup-only` prepares without starting Codex. The helper itself makes no model or retrieval calls; internal model-dependent tasks still need the model settings above.

For Claude Code, run `python scripts/connect-claude.py` instead. It shares the same environment and CLI setup, installs the Skill and references into `.claude/skills/oceangraph-research`, and starts `claude`. Invoke `/oceangraph-research` followed by a question. Claude Code must already be installed and authenticated with model access; OceanGraph retrieval still requires your own API token. Both connectors support `--setup-only`, `--env-file`, `--python`, `--replace-skill`, and host arguments after `--`. Existing different Skills are preserved unless replacement is requested, which keeps a local backup. Neither connector modifies the host's model credentials or permission settings.

```bash
# Browser interface
./scripts/oceangraph-local web --no-browser
# Ongoing terminal conversation
./scripts/oceangraph-local session "coral research" --workflow-mode standard --max-requests 3
# One-shot task
./scripts/oceangraph-local ask 'Claim: Marine heatwaves will cause all corals to die.' --max-requests 3
```

Browser chat is at `http://127.0.0.1:8765/chat`; the research workbench is at `/`. Chat supports named Sessions, questions, follow-ups, English evidence summaries and HTML journals. The workbench provides file uploads, research views and approval controls.

Terminal commands: `/exit` saves and exits; `/history` lists questions; `/papers` lists sources; `/html` shows the journal link; `/status` shows settings; `/budget N` sets the retrieval ceiling; `/attach PATH` attaches input; `/approve ID` confirms a checkpoint. Reopen the same name to resume. `session "name" --delete` confirms moving conversation history to local trash while keeping its research Workspace.

## State and Execution

| Directory | Contents |
| --- | --- |
| `workspaces/<id>/` | Research goals, evidence, provenance, graphs, task state, reports and Resources. |
| `workspaces/.sessions/<name-hash>/` | Named Session metadata, turn results, English views and HTML. |
| `workspaces/.sessions/.trash/` | Session trash. |
| `runs/<id>/` | Retrieval requests, responses, normalized evidence and run records. |

The browser and terminal share state through the same Session name and `OCEANGRAPH_WORKSPACES_DIR`. Writer locks protect a named Session; exit a terminal holding its lock before sending through the browser. Follow-ups inherit research context and reuse sources; history queries read cached results.

`--max-requests` is a per-turn retrieval ceiling, also constrained by the Skill and workflow profile. Model calls are counted separately, including English-presentation validation retries. Browser jobs use a single-worker queue; refreshing restores polling for jobs on the current server. Conversations persist on disk, while queued/running job status stays in memory. After a server restart, inspect saved state before deciding to retry.

Scientific assessments validate the output Schema, source IDs and quoted passages. English presentation preserves scientific verdicts, sources and delivery status. Quick evidence, literature review, claim verification and hypothesis grounding have automatic delivery checks; other tasks require human acceptance. `partial` indicates outstanding requirements, while `met` indicates that current delivery rules passed. Scientific conclusions still require original-source review. Scientific-file analysis follows input validation and approval controls.

## Interfaces

The default hosted service is `https://your-oceangraph-service.example`. Paper retrieval uses `POST /v1/search`; news retrieval uses `POST /v1/search/news`. Token status and usage use `/api/auth/me` and `/api/auth/usage`, with Bearer authentication. Service health uses `GET /api/health`.

The local interface is served by `oceangraph web`:

| Endpoint | Purpose |
| --- | --- |
| `GET/POST /api/sessions` | List, create, reopen or configure Sessions. |
| `GET /api/session?name=...` | Read a Session and its English views. |
| `POST /api/session-jobs` | Submit a question and obtain a job ID. |
| `GET /api/jobs/<id>` | Read job status and results. |
| `GET /api/session-journal?name=...` | Read the HTML journal. |
| `POST /api/session-delete` | Confirm Session removal. |

Write requests use JSON. Submitting questions and removing Sessions require `confirmed: true`. Credentials are read by the server. The service binds to localhost by default; remote access can use SSH forwarding. Public deployment requires authentication and access controls.

## Maintenance Entry Points

Modules below are under `oceangraph/src/oceangraph/`:

| Module | Responsibility |
| --- | --- |
| `cli.py`, `simple_mode.py`, `orchestration.py`, `skill_router.py` | Command entry points, task orchestration and Skill routing. |
| `sessions.py`, `conversation.py` | Named Sessions, contextual resolution, source reuse and writer locks. |
| `session_presenter.py`, `session_reports.py` | English presentation, caching and HTML. |
| `web.py`, `web_sessions.py`, `web_jobs.py`, `web/` | HTTP, asynchronous jobs and browser interfaces. |
| `client.py`, `sources.py`, `retrieval.py` | Hosted API, source adapters and budgeted retrieval. |
| `task_acceptance.py`, `quotes.py`, `evidence_requirements.py` | Delivery checks, quote validation and evidence requirements. |
| `workspace.py`, `graph_ledger.py`, `resource_bundle.py` | Research state, graphs and Resources. |
| `data/`, `schema/` | Skill rules, prompts, public dataset-catalog metadata and artifact contracts. |

Run the local self-check with `python scripts/verify-minimal-release.py`. Build a minimal runtime package with `python scripts/build-minimal-release.py --output dist/release-candidate`; the output directory must be new. Credentials use local environment configuration. Distribution contents are constrained by an allowlist and sensitive-content checks.

See the [README](../../README.md) for user instructions and configuration examples.
