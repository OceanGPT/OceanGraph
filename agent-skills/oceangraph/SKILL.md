---
name: oceangraph
description: Select and combine OceanGraph research, idea development, claim checking and XiHe forecast tasks. Use for a request spanning several tasks, a complete ocean research-to-forecast workflow, or help choosing an OceanGraph entrypoint.
---

# OceanGraph

Choose the smallest set of tasks that delivers the user's requested result. Read the relevant sibling Skill and follow its workflow in this conversation; shell execution of a Skill name is not a task invocation.

| Requested result | Read |
| --- | --- |
| Paper/news evidence, literature synthesis, event investigation or trends | [Research](../oceangraph-research/SKILL.md) |
| Whether an idea overlaps with existing methods | [Idea grounding](../oceangraph-idea-grounding/SKILL.md) |
| Hypotheses, Workspace coverage gaps or observation plans | [Idea generation](../oceangraph-idea-generate/SKILL.md) |
| Support, counterexamples or approved data-analysis evidence for a claim | [Claim checking](../oceangraph-claim-check/SKILL.md) |
| XiHe prediction, existing-field plotting, forecast context or forecast reports | [Forecast](../oceangraph-forecast/SKILL.md) |

An explicit task selection takes precedence. For combined tasks, reuse completed artifacts and carry the same dates, scope, variables and user constraints into the next stage. Ask only for missing information that changes execution or the result.

Use research for published evidence, idea-grounding for prior-art overlap, and claim-check for whether a proposition is supported. Use the forecast Skill's plotting task for differences between existing forecast fields; published-event signals alone do not establish an observed climate trend.

Installing this entrypoint through `scripts/install-skills.py` includes all six Skills. If a sibling is missing, locate it in the source checkout or use the installer to add it before claiming the task is available. Do not load every sibling for a single-task request.

The host agent plans, judges evidence and writes prose. The CLI and forecast scripts perform deterministic work. Keep credentials in the user's environment or local configuration and generated outputs in the task working directory.
