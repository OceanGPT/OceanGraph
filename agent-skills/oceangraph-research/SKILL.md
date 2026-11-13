---
name: oceangraph-research
description: Retrieve ocean-science papers and news, synthesize literature, investigate specific marine events, and prepare bounded research or event trend reports with traceable sources. Use for evidence gathering and synthesis; dedicated idea novelty checks and claim verdicts have separate OceanGraph entrypoints.
---

# OceanGraph Research

Use OceanGraph to retrieve evidence; use the host conversation for planning, follow-ups and synthesis. Choose only the task needed: quick evidence, literature synthesis, event investigation or trend reporting.

## Locate and configure the tools

In the repository root, use `./OceanGraph/scripts/oceangraph-local` as the CLI prefix; from its `OceanGraph/` subdirectory use `./scripts/oceangraph-local`. Outside a checkout use installed `oceangraph` with exported configuration. The project launcher loads local `.env`; install the CLI or use the relevant connection helper if it is unavailable.

Online retrieval uses `OCEANGRAPH_API_BASE_URL` and `OCEANGRAPH_API_KEY`. The host agent provides the model for this workflow, so direct searches and agent-authored synthesis do not require `OCEANGRAPH_LLM_*`.

## Retrieve and synthesize

| Evidence | CLI command |
| --- | --- |
| Papers | `oceangraph search-papers --query "<query>" --top-k 5` |
| News or reported events | `oceangraph search-events --query "<query>" --top-k 5` |
| Both | `oceangraph search-evidence --query "<query>" --top-k 5` |

Read [retrieval](../_shared/research/references/retrieval.md) for query design, refinement and de-duplication. Inspect `metadata.json` and `evidence.json` before drawing conclusions. Use further searches for specific evidence gaps, respecting the user's scope and request budget.

For a literature task, compare methods, findings, disagreements and coverage. For an event, distinguish publication dates from event dates and compare sources. For trends, separate research evolution and public signals from measured observation trends; mark an unassessed data layer explicitly.

When a formal structured workflow is requested, retain the existing CLI presets `ocean-quick-evidence`, `ocean-literature-review`, `ocean-event-investigator` and `ocean-trend-report`. Inspect `oceangraph skill run --help` and `oceangraph skill check <id> --json`; follow their Workspace, model and input requirements. An agent-authored answer is not proof that a structured workflow ran.

## Deliver

Answer in the user's requested language. Cite saved evidence identifiers and canonical source links. Count unique publications separately from matched passages. Describe synthesis as inference where appropriate, and retain limitations when evidence is sparse.

For a requested saved report, follow [artifacts](../_shared/research/references/artifacts.md). Preserve deterministic reports and save the agent-authored report and provenance alongside them. Optional report templates and advanced commands are described in [workflows](../_shared/research/references/workflows.md) and [commands](../_shared/research/references/commands.md).

Keep full API keys, raw authentication responses and local configuration out of answers and public outputs.
