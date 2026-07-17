---
name: oceangraph-research
description: "Use when Codex needs OceanGraph CLI for ocean and marine-science research workflows: paper evidence search, news event search, literature review, event analysis, concept brief, trend report, local run artifacts, or evidence-grounded synthesis from OceanGraph outputs."
---

# OceanGraph Research

Use OceanGraph CLI as the evidence acquisition layer. Do not reimplement the OceanGraph API client inside this skill. Prefer running `oceangraph` commands, then read the generated artifacts under `runs/<run_id>/`.

Default Skill behavior: use the Agent's own reasoning to synthesize from OceanGraph artifacts. Do not require `OCEANGRAPH_LLM_*`. If CLI-generated `synthesis.json` or `llm-response*.json` already exists, treat it as optional supporting material, not as primary evidence.

When the user asks for a report, review, brief, synthesis, or deliverable, produce two outputs:

1. A concise chat answer.
2. A saved Agent-enhanced Markdown report in the run directory.

Do not overwrite deterministic CLI files such as `report-concept.md` or `report-literature.md`. Save Agent-enhanced reports as `report-<type>.agent.md` and write a companion `agent-synthesis.json` describing what artifacts were used.

## Core Workflow

1. Check the local CLI only as much as needed:
   - `oceangraph -h` when command availability is uncertain.
   - `oceangraph config` before authenticated workflows when configuration is uncertain.
   - `oceangraph auth status` when token validity is uncertain.
2. Select the smallest OceanGraph command set that satisfies the user's request.
3. Run the command and capture the run directory from terminal output, or use `oceangraph run list` to find the latest relevant run.
4. Read artifacts before answering:
   - Always prefer `metadata.json`, `evidence.json`, and the relevant `report-*.md` or `summary.md`.
   - Read `response.json` only when raw API fields are needed.
5. For report-like tasks, write `report-<type>.agent.md` and `agent-synthesis.json` into the same run directory.
   - Write both files as UTF-8.
   - Keep normalized evidence and Agent synthesis visibly separate in the Markdown report.
   - Before the final answer, verify both files exist and run `python -m json.tool <path-to-agent-synthesis.json>` successfully. Repair malformed JSON before handing the result to the user.
6. Write the final chat answer in the user's language unless they ask otherwise.
7. Separate evidence from synthesis:
   - "Normalized evidence" comes from `evidence.json`.
   - "CLI report" comes from `report-*.md` or `summary.md`.
   - "CLI LLM synthesis" comes from saved synthesis artifacts if present.
   - "Agent synthesis" is your own interpretation of the artifacts.
8. Include artifact paths and evidence IDs when useful for verification.

## Command Selection

Use these defaults:

- Service check: `oceangraph health`
- Local configuration: `oceangraph config`
- Token check: `oceangraph auth status`
- Usage check: `oceangraph auth usage`
- Paper evidence: `oceangraph search-papers --query "<topic>" --top-k 5`
- News/event evidence: `oceangraph search-events --query "<topic>" --top-k 5`
- Combined paper + news evidence: `oceangraph search-evidence --query "<topic>" --top-k 5`
- Literature material: `oceangraph report literature --query "<topic>" --top-k 5`
- Event analysis: `oceangraph report event --query "<topic>" --top-k 5`
- Concept brief: `oceangraph report concept --query "<concept>" --top-k 5`
- Trend report: `oceangraph report trend --query "<topic>" --top-k 5`

For detailed command behavior and aliases, read `references/commands.md`.

## Evidence Rules

- Cite evidence IDs such as `P1`, `P2`, `N1`, or artifact item ranks when making claims.
- Do not claim consensus, causality, trend strength, or cross-source alignment unless the saved evidence supports it.
- Do not present shared keywords as verified relationships.
- Do not present paper-news alignment as verified unless a backend response provides explicit relation type, direction, IDs, and provenance.
- Do not present wiki relation text as a multi-hop subgraph traversal unless explicit graph nodes/edges are available.

For artifact schemas and evidence reading rules, read `references/artifacts.md`.

## Report Workflows

For literature, event, concept, and trend tasks, read `references/workflows.md` when the user asks for a report, brief, review, explanation, synthesis, or next-step research plan.

Adapt section order and detail level to the user request. The reference workflows are defaults, not rigid templates. The saved Agent report should reflect both the default workflow and the user's specific requested audience, focus, order, and depth.

## Safety

Never print full API keys. Never commit `.env`, `.oceangraph/secrets`, `runs/`, `runs-smoke/`, or raw tokens. If configuration is missing, tell the user which environment variable is needed without asking them to paste secrets into public text.

For failure handling, old schema handling, and secret rules, read `references/safety.md`.
