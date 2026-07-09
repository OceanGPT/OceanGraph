# OceanGraph CLI

English | [简体中文](README_zh.md)

OceanGraph CLI is a command-line client for the hosted OceanGraph. It lets users run paper/wiki and news/wiki evidence search from a terminal, then saves reproducible local artifacts for later review by humans, notebooks, or agents.

## Quick Start

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph/oceangraph
pip install -e .
oceangraph -h
```

Get an API token from the OceanGraph website API Access page, configure your environment, then run:

```bash
oceangraph health
oceangraph config
oceangraph search-papers --query "How does salinity affect upper-ocean stratification?" --top-k 5
oceangraph search-events --query "recent coral bleaching caused by marine heatwaves" --top-k 5
```

Search commands save artifacts under `runs/<run_id>/`.

## Install

### Local Development

```bash
cd oceangraph
pip install -e .
```

### From GitHub

```bash
pip install "git+https://github.com/OceanGPT/OceanGraph.git#subdirectory=oceangraph"
```

For isolated CLI usage, you can also use `pipx`:

```bash
pipx install "git+https://github.com/OceanGPT/OceanGraph.git#subdirectory=oceangraph"
```

## API Token

OceanGraph search endpoints require a personal `og_live_...` API token.

1. Open the OceanGraph website.
2. Go to the API Access page.
3. Complete email verification.
4. Copy the token when it is created.

The token is shown only once. Do not commit it to git, paste it into README examples, or save it in run artifacts.

## Configure

Default API base URL:

```text
http://111.228.56.206:8688
```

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

`OCEANGRAPH_TIMEOUT` may be increased to `600` seconds if paper/wiki RAG search is slow.

## Test Configuration

```bash
oceangraph health
oceangraph config
```

`oceangraph config` masks the token, for example `og_live_...abcd`.

## Run Searches

### Paper and Wiki Evidence

```bash
oceangraph search-papers \
  --query "How does salinity affect upper-ocean stratification?" \
  --top-k 5
```

This calls:

```text
POST /v1/search
```

### News and Wiki Event Evidence

```bash
oceangraph search-events \
  --query "recent coral bleaching caused by marine heatwaves" \
  --top-k 5 \
  --time-range year
```

This calls:

```text
POST /v1/search/news
```

### Combined Evidence

```bash
oceangraph search-evidence \
  --query "marine heatwave impacts on coral bleaching" \
  --top-k 5
```

This runs both search endpoints and saves a single combined run.

Optional search intent fields are preserved in `request.json` and passed to the API when provided:

```bash
oceangraph search-events \
  --query "coral bleaching" \
  --top-k 5 \
  --time-range year \
  --start-date 2026-01-01 \
  --end-date 2026-12-31 \
  --types news_event,wiki_entity
```

## Auth Commands

```bash
oceangraph auth status
oceangraph auth usage
```

These commands use the configured bearer token. They do not print the full token.

## Outputs and Artifacts

Each search command creates:

```text
runs/<run_id>/
  request.json
  response.json
  evidence.json
  summary.md
  metadata.json
```

Artifact roles:

- `request.json`: endpoint, method, and JSON body. It never stores the API token.
- `response.json`: raw API response.
- `evidence.json`: normalized evidence schema v2 with stable common fields, source-specific `paper` or `news` metadata, and the original item under `raw`.
- `summary.md`: short human- and agent-readable report.
- `metadata.json`: provenance and artifact index, including evidence counts, invocation type, status, timestamps, and derived reports.

Diagnostic and browsing commands such as `health`, `config`, `auth status`, `run list`, and `run show` print results without creating runs. Commands that perform an evidence search always create the complete five-file run package, including failed searches when an error can be recorded safely.

Evidence schema v2 keeps required common fields such as `summary`, `url`, `keywords`, and `graph_path` even when empty. Paper-only metadata is stored under `paper`; news-only metadata is stored under `news`. Non-applicable cross-source fields are not emitted.

```json
{
  "schema_version": "2.0",
  "items": [
    {
      "source": "paper_wiki",
      "url": "",
      "graph_path": [],
      "paper": {
        "publication": {"year": 2019, "provenance": "raw.paper.year"},
        "study_period": {"start_year": 1986, "end_year": 2017, "provenance": "text_inferred"}
      }
    }
  ]
}
```

Schema v2 is intentionally not backward-compatible for workflow report regeneration. Run a new query with the current CLI when an older run has no `schema_version: "2.0"`.

## Run Management

```bash
oceangraph run list
oceangraph run show <run_id>
oceangraph run report <run_id>
```

`run report` regenerates `summary.md` from existing local artifacts without calling the API again.

## Reports

Most report commands can work in two modes:

- Pass `--query` to run the matching search first and then generate a Markdown report in the new run directory.
- Pass a saved `run_id` to regenerate a report from existing local artifacts without calling the API again.

```bash
oceangraph report literature --query "How does ocean acidification affect coral reef calcification?" --top-k 5
oceangraph report event --query "recent coral bleaching caused by marine heatwaves" --top-k 5 --time-range year
oceangraph report paper-news --query "marine heatwave impacts on coral bleaching" --top-k 5
oceangraph report concept --query "ocean acidification" --top-k 5
oceangraph report trend --query "coral bleaching trends under warming oceans" --top-k 5

oceangraph report literature <run_id>
oceangraph report event <run_id>
oceangraph report paper-news <run_id>
```

If both `run_id` and `--query` are provided, the CLI defaults to the saved `run_id` in non-interactive environments and asks for confirmation in interactive terminals.

`report concept` intentionally supports only `--query`. A saved search query is not always a well-defined concept, so the user must name the concept explicitly and the CLI creates a concept-focused combined search run.

`report trend` also supports only `--query`, so the user must state the temporal question explicitly. Its timeline separates paper publication years, inferred or structured study periods, explicit event dates, news publication times, and other contextual year mentions. It does not treat publication time as event time or claim that an evidence timeline is a statistical trend.

`report concept` separates explicit knowledge-graph entities and relations found in saved `wiki_context` from evidence-linked keywords. `report paper-news` keeps paper and news evidence in separate pools and offers only weak exact shared-term alignments; it does not claim semantic or causal alignment.

`report concept` separates explicit knowledge-graph entities and relations found in saved `wiki_context` from evidence-linked keywords. `report paper-news` keeps paper and news evidence in separate pools and offers only weak exact shared-term alignments; it does not claim semantic or causal alignment.

Generated files are saved inside the run directory, for example `report-literature.md`, and registered under `derived_artifacts` in `metadata.json`. These reports are deterministic evidence reports by default; they do not require or call an LLM. A future optional synthesis layer can add LLM-backed narrative generation explicitly.

## Skill Presets

Skill presets are lightweight workflow shortcuts that expand into normal CLI commands. Runs started through a preset retain the skill name and expanded command in `metadata.json`.

```bash
oceangraph skill list
oceangraph skill show literature-review
oceangraph skill run --dry-run literature-review --query "ocean acidification and coral reefs"
oceangraph skill run literature-review --query "ocean acidification and coral reefs"
oceangraph skill init literature-review
```

The first built-in presets are `literature-review`, `event-report`, `paper-news-alignment`, and `concept-brief`.

## Troubleshooting

### Missing Token or 401

Run:

```bash
oceangraph config
```

Confirm that `OCEANGRAPH_API_KEY configured` is `yes`. If the API returns 401, create a fresh token from the OceanGraph API Access page and update the environment variable.

### Timeout

Paper/wiki search can be slow. Increase:

```bash
export OCEANGRAPH_TIMEOUT=600
```

Windows PowerShell:

```powershell
$env:OCEANGRAPH_TIMEOUT="600"
```

### Command Not Found on Windows

Use:

```powershell
python -m pip install -e .\oceangraph
python .\run_oceangraph.py -h
```

If `oceangraph` is still not available, check that the Python Scripts directory is on `PATH`.

## Repository Layout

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
    skills.py
    builtin_skills.json
  tests/
```

## Roadmap

- Skill presets for common workflows.
- Agent Skill playbooks that read OceanGraph run artifacts.
- Richer report commands for literature reviews, event reports, concept briefs, and paper-news alignment.
- Optional export formats such as CSV and Markdown bundles.

## License

MIT

