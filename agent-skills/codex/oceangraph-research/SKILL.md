---
name: oceangraph-research
description: "Use when Codex needs OceanGraph CLI for ocean and marine-science research workflows: paper evidence search, news event search, literature review, event analysis, concept brief, trend report, local observation data validation, local run artifacts, or evidence-grounded synthesis from OceanGraph outputs."
---

# OceanGraph Research

Use OceanGraph CLI as the evidence acquisition layer. Do not reimplement the OceanGraph API client inside this skill. Prefer running `oceangraph` commands, then read the generated artifacts under `runs/<run_id>/`.

Default Skill behavior: use Codex's own reasoning to synthesize from OceanGraph artifacts. Do not require `OCEANGRAPH_LLM_*`. If CLI-generated `synthesis.json` or `llm-response*.json` already exists, treat it as optional supporting material, not as primary evidence.

## Shared References

This Codex entrypoint is intentionally thin. The shared OceanGraph workflow rules live in:

```text
../../shared/oceangraph-research/references/
```

When this skill is installed as a standalone directory, copy those shared files into:

```text
references/
```

Use local `references/` first when it exists; otherwise read the shared repository references above.

Required references:

- `commands.md` for command selection and aliases.
- `artifacts.md` for evidence schema and Agent report writeback.
- `workflows.md` for literature, event, concept, and trend report workflows.
- `safety.md` for token handling, failure modes, and boundaries.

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
   - "Agent synthesis" is Codex's interpretation of the artifacts.
8. Include artifact paths and evidence IDs when useful for verification.
9. For local data validation, require a frozen Claim, Dataset Match, approved AnalysisPlan, successful Analysis Result, and a new output directory. Never infer association or causality from a descriptive analysis.

## Evidence Rules

- Cite evidence IDs such as `P1`, `P2`, `N1`, or artifact item ranks when making claims.
- Do not claim consensus, causality, trend strength, or cross-source alignment unless the saved evidence supports it.
- Do not present shared keywords as verified relationships.
- Do not present paper-news alignment as verified unless a backend response provides explicit relation type, direction, IDs, and provenance.
- Do not present wiki relation text as a multi-hop subgraph traversal unless explicit graph nodes/edges are available.

## Safety

Never print full API keys. Never commit `.env`, `.oceangraph/secrets`, `runs/`, `runs-smoke/`, or raw tokens. If configuration is missing, tell the user which environment variable is needed without asking them to paste secrets into public text.
