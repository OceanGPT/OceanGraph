---
name: oceangraph-idea-grounding
description: Compare an ocean research idea with traceable prior work, identify overlapping methods and evidence gaps, and describe bounded novelty risks. Use for idea duplication, prior-art and novelty checks; use claim-check for whether a scientific proposition is supported.
---

# OceanGraph Idea Grounding

Compare the proposed idea with actual retrieved methods. Preserve its object, operationalized feature, inputs, predicted outcome and evaluation setting instead of broadening it into a generic topic.

Use the project OceanGraph launcher or installed `oceangraph`. Configure `OCEANGRAPH_API_BASE_URL` and `OCEANGRAPH_API_KEY`; direct paper searches use the host agent for comparison and do not need separate CLI model settings.

1. Identify the dimensions that make the idea distinctive.
2. Retrieve close prior work with `oceangraph search-papers --query "<method or feature>" --top-k 5`.
3. Inspect saved `metadata.json` and `evidence.json`; refine terminology for a concrete unanswered overlap question. De-duplicate papers while retaining relevant passages.
4. Compare each close method with the proposal: shared components, differences, actual evaluated setting and remaining unknowns.
5. Deliver a cited comparison and bounded novelty risks. Missing exact terms, low retrieval scores or no matches do not prove novelty.

Use [retrieval](../_shared/research/references/retrieval.md) for prior-art distinctions and [artifacts](../_shared/research/references/artifacts.md) for saved reports.

If the user requests the structured prior-art workflow, use `oceangraph skill run ocean-hypothesis-grounding --workspace-id <id> --idea "<idea>"` with the applicable budget and model settings. Create or select the required Workspace through supported CLI operations. Inspect its actual prior-art matrix and report before describing the workflow as complete.

Do not generate replacement ideas unless requested. A scientific claim's truth and a method's novelty are separate questions. Keep secrets in local configuration and cite only returned evidence.
