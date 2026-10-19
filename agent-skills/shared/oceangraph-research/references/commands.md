# OceanGraph CLI Commands

Use this reference when deciding which `oceangraph` command to run.

## Environment And Auth

| User need | Command | Notes |
|---|---|---|
| Check hosted service availability | `oceangraph health` | No API token required. |
| Inspect local configuration | `oceangraph config` | Token must be masked. |
| Validate token identity | `oceangraph auth status` | Requires `OCEANGRAPH_API_KEY`. |
| Inspect usage/quota if available | `oceangraph auth usage` | Requires `OCEANGRAPH_API_KEY`. |

Run these before expensive searches when the user is setting up or when failures suggest configuration problems.

## Evidence Search

| User need | Preferred command | Output |
|---|---|---|
| Paper evidence for a scientific question | `oceangraph search-papers --query "<query>" --top-k 5` | Run directory with paper evidence. |
| News/event evidence for recent public signals | `oceangraph search-events --query "<query>" --top-k 5` | Run directory with news evidence. |
| Both paper-side and news-side evidence | `oceangraph search-evidence --query "<query>" --top-k 5` | One combined evidence run. |

Search commands save:

```text
request.json
response.json
evidence.json
summary.md
metadata.json
```

## Report Commands

| User need | Preferred command | Output |
|---|---|---|
| Literature review material | `oceangraph report literature --query "<topic>" --top-k 5` | `report-literature.md` |
| Marine event analysis | `oceangraph report event --query "<topic>" --top-k 5` | `report-event.md` |
| Concept explanation | `oceangraph report concept --query "<concept>" --top-k 5` | `report-concept.md` |
| Trend discussion | `oceangraph report trend --query "<topic>" --top-k 5` | `report-trend.md` |

## Local Observation Validation

| User need | Preferred command | Output |
|---|---|---|
| Determine which parts of a Claim were tested by an approved local analysis | `oceangraph --offline skill run ocean-data-validation --claim <claim.json> --dataset-match <dataset-match.json> --analysis-plan <approved-plan.json> --analysis-result <result.json> --output-dir <new-dir>` | `validation.json`, `analysis-claim-relation.json`, and `report-data-validation.md` |

This command replays and verifies the deterministic analysis. It makes no
retrieval, API, network, or model call. Add `--workspace-id <id>` only when the
user wants the Analysis node and computed relation recorded in that Workspace.

`report concept` and `report trend` are query-first workflows. Do not use a saved run as the primary entry for these unless the CLI later supports it explicitly.

`report literature` and `report event` may be used from a query or a compatible saved run, but query mode is usually better for a fresh Agent workflow.

## Run Management

| User need | Command |
|---|---|
| Browse saved runs | `oceangraph run list` |
| Inspect one run | `oceangraph run show <run_id>` |
| Regenerate base summary | `oceangraph run report <run_id>` |

Use `run list` when terminal output did not preserve the run path.

## Hidden Or Deferred

Do not recommend `oceangraph report paper-news` as a verified alignment workflow. It is intentionally de-emphasized until backend responses provide explicit paper-news relation provenance.

Do not invent geo-map commands. Information Map geographic CLI workflows are deferred until the backend exposes a stable CLI-facing geo contract.

