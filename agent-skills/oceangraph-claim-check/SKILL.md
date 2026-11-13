---
name: oceangraph-claim-check
description: Assess an ocean-science claim using supporting evidence, counterexamples and scope conditions, or validate what an approved local data analysis actually tested. Select literature or data validation from the user's inputs; forecast-file completeness belongs to the forecast task.
---

# OceanGraph Claim Checking

Select literature evidence checking or approved data-analysis validation. Preserve the claim's quantifiers, region, time, measured variables and conditions.

## Literature evidence

Use the project launcher or installed `oceangraph` with `OCEANGRAPH_API_BASE_URL` and `OCEANGRAPH_API_KEY`. Retrieve papers with `search-papers`; use news only for reported-event context. Read saved evidence and search for both support and counterexamples or limiting conditions, following [retrieval](../_shared/research/references/retrieval.md).

Deliver the claim, relevant evidence, counterevidence, applicable conditions and a conclusion proportional to that evidence. Distinguish association, prediction and causality. Retrieval rank is not scientific confidence.

For a structured verification request, use `oceangraph skill run ocean-claim-verifier --workspace-id <id> --claim "<claim>"` or its saved claim ID form. Check workflow capabilities and model settings, then inspect the saved matrix and verification result. An ordinary host-agent answer is not a substitute for missing structured artifacts.

## Approved local analysis

This task needs a Claim JSON, Dataset Match JSON, approved AnalysisPlan and Analysis Result. Use the existing supported analysis and input formats:

```bash
oceangraph --offline skill run ocean-data-validation --claim CLAIM_JSON --dataset-match DATASET_MATCH_JSON --analysis-plan APPROVED_PLAN_JSON --analysis-result ANALYSIS_RESULT_JSON --output-dir NEW_OUTPUT_DIR
```

The CLI verifies and replays the deterministic analysis. Read `validation.json`, `analysis-claim-relation.json` and the report before describing what was tested. Do not turn incomplete or unrelated analysis into claim support. This path needs no retrieval token or client-side model call.

Use [artifacts](../_shared/research/references/artifacts.md) for additional report writeback. Retain the evidence and the distinction between tested relationships and the broader claim. Keep credentials and raw authentication responses out of reports.
