---
name: oceangraph-research
description: "Use OceanGraph to retrieve marine-science paper and news evidence, refine queries, compare prior work, examine claims, and synthesize literature with traceable sources."
---

# OceanGraph Research

Claude Code handles task interpretation, search planning, follow-up questions, evidence comparison and the final answer. Use OceanGraph CLI to retrieve and save source evidence. Use the current Claude Code conversation for research continuity.

## Command Entry

On Linux/macOS in an OceanGraph checkout, run commands from the checkout root using `./scripts/oceangraph-local` as the prefix. It selects the project Python environment and reads `.env`. Outside such a checkout, use the installed `oceangraph` command with its configuration exported. Substitute the project prefix for `oceangraph` in the examples below and in references.

Check `-h`, `config` or `auth status` only when command availability, configuration or token validity is uncertain. If dependencies are missing, use `python scripts/connect-claude.py --setup-only`.

## Retrieval First

| Evidence needed | Command |
| --- | --- |
| Scientific papers, methods or prior work | `oceangraph search-papers --query "<query>" --top-k 5` |
| News and reported events | `oceangraph search-events --query "<query>" --top-k 5` |
| Both source types | `oceangraph search-evidence --query "<query>" --top-k 5` |

These search commands save evidence without invoking the optional client-side model. Claude Code reads the results and performs the synthesis; `OCEANGRAPH_LLM_*` is not required for this route. Use a CLI `report` command when its template is requested. To retain Claude Code-only synthesis when model credentials are configured, pass the global override `--llm-api-key ""` before `report`.

For novelty checks, reviews, claim evidence or searches needing refinement, read [retrieval.md](references/retrieval.md). Let the evidence determine the next query instead of prescribing a fixed number of searches.

1. Frame what evidence would answer the question and select the appropriate source.
2. Retrieve, then inspect the query/status in `metadata.json` and source records in `evidence.json`. Begin with titles, matched summaries/passages, source identifiers, dates and URLs; avoid dumping unrelated raw fields.
3. Refine queries when a specific method, condition, counterexample or evidence gap remains unresolved. Respect the user's request budget and reuse relevant saved evidence for follow-ups.
4. De-duplicate publications across runs. Keep distinct passages when they support different parts of the answer, and identify the run along with the evidence ID when combining runs.
5. Answer in the user's language with findings, sources and limits. For a requested report, save an Agent-authored Markdown report and `agent-synthesis.json` using the existing artifact contract; validate the JSON before handing it over. CLI-generated summaries remain generated material rather than independent evidence.

## References On Demand

Resolve reference paths from this `SKILL.md` directory, not the shell working directory. For each file, use `references/<file>` if present. Shared files not copied locally can be found at `../../shared/oceangraph-research/references/` relative to this Skill directory in the source checkout.

- `retrieval.md`: query design, refinement and task-specific retrieval distinctions.
- `commands.md`: additional flags, aliases and run management when needed.
- `artifacts.md`: evidence fields, report writeback and the existing JSON contract when producing a saved report.
- `workflows.md`: optional CLI report templates or explicitly requested local observation validation. Local validation requires its frozen inputs and approvals.
- `safety.md`: credential handling, source limitations and failure details when relevant.

Read the relevant reference or section; do not load every reference for each question.

## Evidence Rules

- Cite evidence IDs such as `P1`, `P2`, `N1`, or artifact item ranks when making claims.
- Do not claim consensus, causality, trend strength, or cross-source alignment unless the saved evidence supports it.
- Do not present shared keywords as verified relationships.
- Do not present paper-news alignment as verified unless a backend response provides explicit relation type, direction, IDs, and provenance.
- Do not present wiki relation text as a multi-hop subgraph traversal unless explicit graph nodes/edges are available.

## Safety

Never print full API keys. Never commit `.env`, `.oceangraph/secrets`, `runs/`, `runs-smoke/`, or raw tokens. If configuration is missing, tell the user which environment variable is needed without asking them to paste secrets into public text.
