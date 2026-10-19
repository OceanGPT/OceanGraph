# OceanGraph Research Workflows

Use this reference when the user asks for a report, review, brief, synthesis, trend discussion, or follow-up research plan.

## General Answer Pattern

Adapt the structure to the user's request, but keep these elements when useful:

```text
1. Direct answer or short framing
2. Evidence-backed findings
3. Evidence IDs and artifact paths
4. Limits / uncertainty
5. Suggested follow-up searches
```

Do not force every answer into a long report if the user asks a narrow question.

For report-like tasks, create a saved Agent-enhanced report:

```text
report-<type>.agent.md
agent-synthesis.json
```

The Agent-enhanced report should combine:

```text
deterministic CLI report structure
normalized evidence from evidence.json
the user's specific requested audience, focus, order, and depth
Agent synthesis clearly labeled as synthesis
```

Do not overwrite deterministic CLI reports. In the chat answer, provide both the deterministic report path and the Agent-enhanced report path.

## Agent Report Header

Start each Agent-enhanced report with:

```markdown
# <User-facing title>

> Agent-enhanced report based on OceanGraph artifacts. Normalized evidence and Agent synthesis are separated below.

- User request: ...
- Source run(s): ...
- Deterministic baseline report(s): ...
- Agent report: ...
- Generation mode: Codex Agent via `oceangraph-research` skill; no `OCEANGRAPH_LLM_*` required.
```

Then adapt the rest of the report to the task.

## Literature Review

Use when the user asks for literature review material, research background, paper evidence, mechanisms, disagreements, gaps, or scientific grounding.

Preferred command:

```text
oceangraph report literature --query "<topic>" --top-k 5
```

Read:

```text
metadata.json
evidence.json
report-literature.md
```

Recommended output sections:

- Research question framing
- Main paper evidence
- Mechanisms or recurring findings
- Agreements / differences / tensions when supported
- Evidence gaps
- Suggested follow-up searches
- Artifact paths

Use `P1`, `P2`, etc. when discussing specific papers or sections.

Agent-enhanced literature reports may reorder these into a narrative review, an evidence matrix, a concise supervisor check, or a research-plan format depending on the user request.

## Event Analysis

Use when the user asks about recent marine events, news signals, public reports, event clusters, impacts, or article sources.

Preferred command:

```text
oceangraph report event --query "<topic>" --top-k 5
```

Read:

```text
metadata.json
evidence.json
report-event.md
```

Recommended output sections:

- Event overview
- Source articles and publishers
- Time semantics: article publication time versus event occurrence time
- Reported impacts or concerns
- Evidence limits
- Suggested follow-up searches
- Artifact paths

Use `N1`, `N2`, etc. when discussing specific news articles.

Agent-enhanced event reports may emphasize timeline, source credibility, impacts, affected regions, uncertainty, or follow-up monitoring depending on the user request. Do not turn article publication dates into event occurrence dates.

## Concept Brief

Use when the user asks to explain a concept, entity, mechanism, or term using OceanGraph evidence.

Preferred command:

```text
oceangraph report concept --query "<concept>" --top-k 5
```

Read:

```text
metadata.json
evidence.json
report-concept.md
```

Recommended output sections:

- Working definition
- Related entities or concepts when supported by evidence
- Paper evidence
- News/public signal evidence
- What is evidence-backed versus Agent synthesis
- Suggested follow-up searches
- Artifact paths

Do not use `report concept` with a saved run if the original query is not clearly the target concept.

Agent-enhanced concept reports may emphasize definitions, related entities, mechanisms, paper evidence, news signals, or teaching/explanation style depending on the user request. If relation text is noisy or not a full graph edge contract, say so.

## Trend Report

Use when the user asks whether a topic is increasing, worsening, emerging, shifting, or becoming more frequent/intense.

Preferred command:

```text
oceangraph report trend --query "<topic>" --top-k 5
```

Read:

```text
metadata.json
evidence.json
report-trend.md
```

Recommended output sections:

- Direction-of-change assessment
- Long-term research signals from papers
- Recent event signals from news
- Time semantics and caveats
- Evidence strength
- Evidence gaps and suggested searches
- Artifact paths

Do not treat news article publication dates as a statistical trend dataset. Treat them as recent public signals unless the evidence explicitly supports stronger claims.

Agent-enhanced trend reports may emphasize direction-of-change, evidence strength, time semantics, or next-step dataset needs depending on the user request. Do not estimate rates or statistical significance unless saved evidence supports it.

## Local Observation Data Validation

Use `ocean-data-validation` when the user asks whether an already approved
local observation analysis tests a Claim. Require all four frozen inputs:
Claim, Dataset Match, approved AnalysisPlan, and successful Analysis Result.
Read `validation.json` and `analysis-claim-relation.json` before answering.

Keep the evidence level exactly as recorded. A descriptive summary or OLS
trend may establish only descriptive consistency. If the analysis measures a
thermal predictor but not an ecological outcome such as coral bleaching, say
that the validation is partial and keep the outcome unresolved. Do not rewrite
the original Claim and do not describe the relation as association or
causality.

## Multi-Command Tasks

If the user asks for a broad research task that includes multiple needs, compose commands.

Examples:

```text
User asks for concept + papers + recent news:
1. oceangraph report concept --query "<topic>"
2. Optionally oceangraph search-papers --query "<topic>"
3. Optionally oceangraph search-events --query "<topic>"
```

```text
User asks for trend + mechanism:
1. oceangraph report trend --query "<topic>"
2. oceangraph report literature --query "<topic>"
```

Prefer one command first when it likely covers the request. Add commands only when the user's ask or evidence gaps justify it.

For a multi-run Agent-enhanced report, use:

```text
report-combined.agent.md
agent-synthesis.json
```

Save it into the latest involved run directory unless the user specifies another destination. In `agent-synthesis.json`, include all source run IDs.
