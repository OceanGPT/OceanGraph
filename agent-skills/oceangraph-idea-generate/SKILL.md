---
name: oceangraph-idea-generate
description: Develop evidence-grounded ocean research hypotheses, inspect coverage gaps in an existing Workspace, or plan observations for a saved hypothesis. Each task can run independently; do not force hypothesis generation before a request that already has the required research state.
---

# OceanGraph Idea Development

Choose the requested task from its intended output. Use the existing OceanGraph CLI and retain its saved research state and capability requirements.

| Task | Existing CLI entrypoint | Required state |
| --- | --- | --- |
| Generate testable hypotheses | `oceangraph skill run ocean-hypothesis-generator --workspace-id <id> --goal "<goal>"` | Research Workspace; relevant evidence or resources as required by the workflow. |
| Inspect coverage gaps | `oceangraph skill run ocean-research-gap-map --workspace-id <id>` | Workspace containing accepted claims and search history. |
| Plan observations | `oceangraph skill run ocean-observation-planner --workspace-id <id> --card-id <card-id>` | Saved Hypothesis Card; omit card ID only when using the workflow's default selection. |

Inspect `oceangraph skill run --help` and `oceangraph skill check <id> --json` before selecting advanced options. Preserve the user's request budget, hypothesis count and workflow depth. Do not invent flags or supply `--goal` to workflows that read existing Workspace state instead.

Use project configuration or exported `OCEANGRAPH_*` settings. Generation may require service and model settings according to the selected workflow. Coverage-map and observation-plan operations can operate on saved state without new retrieval; do not ask for a service key when the chosen operation does not need it.

If required state is missing, locate the user's saved artifacts or use supported operations to prepare it from available evidence. Ask for a necessary choice or missing input when it cannot be resolved from the request. Do not fabricate Workspace claims or Hypothesis Cards.

For hypothesis generation, deliver the saved cards, evidence basis and testable predictions. For coverage maps, distinguish unsearched cells, sparse evidence and missing metadata; coverage gaps are not certified scientific novelty. For observations, deliver variable/data mappings and sampling requirements, keeping unresolved field constraints visible.

An observation plan does not establish that data analysis has been run. Use the claim-check entrypoint for an approved analysis-to-claim validation requested as a separate task.

Read [commands](../_shared/research/references/commands.md) for CLI conventions and [artifacts](../_shared/research/references/artifacts.md) when producing an additional agent-authored report. Keep deterministic workflow outputs intact and report incomplete stages accurately.
