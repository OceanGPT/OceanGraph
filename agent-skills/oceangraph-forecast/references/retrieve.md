# OceanGraph Evidence Retrieval

## Invocation Contract

Use this mode when you need ocean-domain evidence for a report, need default
or custom targeted retrieval, are debugging the API/token flow, or want to
inspect which queries were sent and what came back. Import from this skill's
`scripts/` directory using [SKILL.md](../SKILL.md).

Supply the resolved `target_date` and optional `forecast_scope`. For standard
workflows, the deterministic resource retrieves default evidence, writes
complete raw/candidate files for audit, writes a compressed combined
`evidence_context`, and writes a `curated_evidence_context` for report
generation. For plan-driven workflows, you may
also provide a custom `query_plan` with a `retrieval_id` for targeted retrieval.
Initial custom plans are completed by the deterministic V4 query contract even
when the caller omits lanes. Set `information_cutoff_date=init_date` for true
forecast runs.

This skill does not decide which items are finally used in the report; you
decide how to use, omit, deduplicate, or merge each compressed candidate.
Canonical terms embedded in regional query templates are retrieval vocabulary,
not report evidence. General scientific background added during writing must
remain distinct from returned OceanGraph evidence and must never be given
fabricated OceanGraph provenance. News/Event facts always require returned
OceanGraph content; model prior cannot fill a News/Event gap.

## Python and Authentication Interfaces

```python
from ocean_context_retriever import (
    OceanGraphClient,
    OceanContextRetriever,
    retrieve_ocean_context,
    retrieve_ocean_context_with_metadata,
    retrieve_ocean_context_with_query_plan,
    build_forecast_condition_query_plan,
    send_oceangraph_email_code,
)
```

`retrieve_ocean_context(...)` returns context text;
`retrieve_ocean_context_with_metadata(...)` also returns generated paths.
Plan-driven retrieval additionally returns query count, failed queries,
retrieval ID, and query-contract metadata. `OceanContextRetriever` supports
merging batch inventories/audits and inspecting its latest output paths.
`OceanGraphClient` exposes Paper/Wiki and News search for API troubleshooting.

Configure `scripts/retriever_config.py` or matching environment variables as
listed in [setup.md](setup.md). Nonempty local configuration values take
precedence. Use an existing token when available. The optional token flow uses
an email verification code through `/api/auth/send-code` and `/api/auth/token`;
`send_oceangraph_email_code(...)` and the script's `--send-code EMAIL` CLI
explicitly request a code. Do not send one automatically unless requested, and
do not print tokens, credentials, or full authentication responses.

For full multi-day reports, use the shared initialization date as
`information_cutoff_date` for every batch. Do not advance it to a daily target
date. Keep a consistent `context_run_id` across this workflow's batches, and
keep distinct runs separate.

## Evidence Contract

- Paper/Wiki evidence comes from `POST /v1/search`.
- News/Event evidence comes from `POST /v1/search/news`.
- Global reports request global scientific background and target-year global
  event context.
- Regional reports request global scientific background, region-specific
  scientific background, and target-year region-specific event context using
  `forecast_scope.region_query_name`.
- Full forecast reports also require at least one source-backed historical
  comparison candidate with a reference period or event, source title, and
  source date on or before the forecast initialization date. The candidate may
  come from Paper/Wiki or News/Event evidence.
- The combined output is named `evidence_context`; the report-facing output is
  also saved as `curated_evidence_context`. These are compact, report-ready
  evidence notes rather than full API dumps.
- Complete raw and candidate files are still saved separately for audit and
  debugging.
- A `query_audit.json` file is saved for each retrieval batch, recording query,
  endpoint, time range, top_k, candidate counts, compact size, failures, query
  fingerprint, API-response hash, retriever hash, and prompt version.
- A `candidate_inventory.json` file preserves candidate-level source title,
  date, ranking, query fingerprint, compact content, and hard-filter status.
  Use it for source review, deduplication, and supplemental retrieval planning.
- Raw API responses are snapshotted by query fingerprint under the run's
  context directory. The same `context_run_id` and retrieval batch reuse a
  matching snapshot by default; set `OCEANGRAPH_REUSE_SNAPSHOTS=false` only
  for an intentional stability probe.
- Query audit reads the prompt version from `forecast_scope.prompt_version`
  (or `OCEANSKILL_PROMPT_VERSION`) and records it with the Retriever schema and
  file hash.
- News/Event audit records whether each query ended as `zero_candidates`,
  `candidates_filtered_out`, `returned_but_not_directly_usable`,
  `usable_news`, or `request_failed`. It separately records candidate count and
  strict `direct_usable_count` plus `context_usable_count`. Context-usable means
  pre-cutoff, region/basin-linked, process-relevant background; it may be used
  only as `context_only`, not as proof of the forecast.
- When OceanGraph News/Event coverage is sparse, generic, wrong-basin, or
  mostly zero, the audit records
  `supplemental_oceangraph_retrieval_recommended: true` and a
  `supplemental_oceangraph_queries` list. These are additional OceanGraph-only
  Paper/Wiki or News/Event queries. Keep an OceanGraph-only retrieval request
  within OceanGraph unless the user asks for broader external research.
- Every evidence context includes `Generated At` and `Context Run ID` metadata.
  When `forecast_scope.context_run_id` or `forecast_scope.sample_id` is
  provided, that value is written into both the Markdown context and query
  audit. Downstream report packaging can use it to prevent cross-sample reuse.
- The default combined context budget is about 20,000 characters. It can be
  adjusted with `OCEAN_CONTEXT_CHAR_BUDGET`,
  `OCEAN_CONTEXT_TOPIC_CHAR_BUDGET`,
  `OCEAN_CONTEXT_PAPER_ITEMS_PER_TOPIC`, and
  `OCEAN_CONTEXT_NEWS_ITEMS_PER_TOPIC`.
- Custom query-plan retrieval is supported through
  `retrieve_ocean_context_with_query_plan(target_date, forecast_scope=None,
  query_plan=None, retrieval_id="initial")`.
- When a structured XiHe summary exists, first call
  `build_forecast_condition_query_plan(target_date, forecast_scope,
  ocean_field_summary, requested_variables, retrieval_id="forecast_conditions")`.
  Resolve `requested_variables` from the visible Query first. The helper gives
  each requested-variable group one concise mechanism query and adds
  canonical regional oceanography, a region-relevant seasonal/climate-mode
  query, optional cross-variable coupling, and an independent seasonal
  baseline. It adds a catalogued Paper public-context fallback where useful and
  0-2 concise event-led News queries only for event classes shown to return
  relevant OceanGraph content.
- If `query_plan` is omitted, this skill falls back to default date/scope
  topics.
- Query-plan outputs include `retrieval_id` in file names to avoid overwriting
  other retrieval batches.
- Every retrieval refreshes `*_merged_candidate_inventory.json` and
  `*_merged_query_audit.json` for the same `context_run_id`. Report packaging
  must use these merged paths after the last retrieval batch.

Saved files go under `<output_dir>/context`, where `<output_dir>` defaults to the
`<cwd>/reports` and can be overridden with the
`OCEAN_FORECAST_REPORTS_DIR` environment variable. The default context directory
is therefore `<cwd>/reports/context`.

Expected file families:

- `OceanContext_{date}_{slug}_paper_raw.md`
- `OceanContext_{date}_{slug}_paper_candidates.md`
- `OceanContext_{date}_{slug}_news_raw.md`
- `OceanContext_{date}_{slug}_news_candidates.md`
- `OceanContext_{date}_{slug}_evidence_context.md` as the compressed context
  passed to report generation.
- `OceanContext_{date}_{slug}_curated_evidence_context.md` as the preferred
  report-facing context.
- `OceanContext_{date}_{slug}_query_audit.json` for retrieval auditing.
- `OceanContext_{date}_{slug}_candidate_inventory.json` for candidate-level
  selection auditing.

For query-plan retrieval, the file family includes `retrieval_id`:

- `OceanContext_{date}_{slug}_{retrieval_id}_paper_raw.md`
- `OceanContext_{date}_{slug}_{retrieval_id}_paper_candidates.md`
- `OceanContext_{date}_{slug}_{retrieval_id}_news_raw.md`
- `OceanContext_{date}_{slug}_{retrieval_id}_news_candidates.md`
- `OceanContext_{date}_{slug}_{retrieval_id}_evidence_context.md`
- `OceanContext_{date}_{slug}_{retrieval_id}_curated_evidence_context.md`
- `OceanContext_{date}_{slug}_{retrieval_id}_query_audit.json`
- `OceanContext_{date}_{slug}_{retrieval_id}_candidate_inventory.json`

## Custom Query Plan

Each query item should use this shape:

```json
{
  "title": "South China Sea salinity stratification mechanism",
  "query": "South China Sea salinity stratification sea surface temperature circulation",
  "endpoint": "paper",
  "time_range": "2000/2024",
  "top_k": 3,
  "purpose": "support physical interpretation of salinity and stratification",
  "retrieval_id": "salinity_mechanism"
}
```

Allowed endpoints:

- `paper`: `/v1/search`
- `news`: `/v1/search/news`

Default limits:

- default HTTP timeout is 500 seconds per query to tolerate slow OceanGraph responses;
- transient 429/5xx and connection failures are retried up to three times with
  exponential backoff before a query is recorded as `request_failed`;
- initial retrieval uses one Paper/Wiki mechanism query per requested-variable
  group, canonical regional oceanography, a region-relevant seasonal/climate
  query, optional cross-variable coupling, an independently budgeted seasonal
  baseline, an optional Paper public-context lane, and at most two initial News
  queries;
- initial custom query plans missing any contract lane receive deterministic
  OceanGraph-only injected queries before retrieval;
- `initial`, `*_initial`, and `*-initial` retrieval IDs are treated as initial
  retrieval batches, so sample-specific IDs such as `OSR0012_initial` keep the
  initial retrieval budget;
- after the initial retrieval, at most 2 targeted retrieval batches by default;
- per targeted retrieval, at most 4 paper queries and 2 news queries;
- default query-plan `top_k` is 3 for paper and 6 for news; the News hard cap is
  8 and the Paper hard cap is 4.

## Query Policy

Paper/Wiki query plans should cover concrete mechanisms rather than only broad
background. The primary requested-variable query uses `region + variable + one
compact mechanism family`; it keeps the XiHe high/low quadrant condition in
`forecast_condition` metadata rather than placing it in the retrieval string.
Month terms belong in the seasonal query, not the primary mechanism query.
Include, as relevant to the report:

- regional circulation and surface-current forcing;
- seasonal forcing;
- stratification and vertical mixing;
- salinity source/sink or freshwater exchange;
- sea level, dynamic height, and risk pathways;
- global climate modes only when they help explain the requested forecast.

Prefer query strings shaped as `region + variable + one or two related
mechanisms`. Use the helper's concise region-variable catalogue instead of
stacking a month, quadrant direction, and many unrelated process terms.
`build_forecast_condition_query_plan(...)` also returns unexecuted
`mechanism_gap_queries`. Use at most one of these orthogonal queries for a
variable only when the primary results do not provide a physically distinct,
complete condition-process-outcome chain; do not execute them by default.
If a selected mechanism lacks a source-supported physical outcome, use one
targeted Paper/Wiki refinement shaped as `region + variable + forecast
condition + mechanism + expected observable response`. The expected response
is a retrieval term to verify, not permission to add it to the report before a
returned passage supports it.

News/Event queries must be concise and event-led: normally 3-7 terms containing
a named event or record class plus a cutoff-safe year, for example `positive
Indian Ocean Dipole 2023` or `North Atlantic SST record 2023`. Do not append
long lists of variables, institutions, `official`, `bulletin`, and `monitoring`
to every query. Concise queries preserve relevance and result diversity.
Use one institution-led variant only as the orthogonal recovery query after the
initial results contain no directly usable candidate.

Useful regional query patterns:

- Eastern tropical Indian Ocean: `positive Indian Ocean Dipole {year}` first;
  an institution-led IOD query is the single recovery variant.
- Equatorial Pacific: `El Nino {year}` first; use a NOAA-led variant only as an
  independent second query or recovery.
- Gulf Stream / Northwest Atlantic: query the basin-scale `North Atlantic SST
  record {year}` event instead of combining Gulf Stream, agencies, heatwave,
  and circulation terms in one request.
- Mediterranean and Western North Pacific: use concise record-warmth or named
  typhoon queries; reject results that lack the region/event anchors.
- South China Sea and Baltic Sea: do not generate several low-yield News
  variants. Use the catalogued Paper public-context lane such as SCSMEX or
  Baltic ice climatology, and only select it when the returned passage contains
  the required fact.
- Barents Sea: retain a concise warmth query, but rely on medium-length
  Paper/Wiki mechanism queries for Atlantic Water, Arctic Water, sea ice,
  air-sea heat flux, mixing, and advection.

After all initial News queries, the deterministic retriever checks strict
region/event/year support and the information cutoff. If no selected candidate
is directly usable, it runs at most one orthogonal `news_recovery` query. It
does not run generic fallback or event-probe batches. If the gap remains, the
audit exposes at most two non-duplicate OceanGraph-only supplemental suggestions,
including a Paper public-context fallback when one exists. Returned items remain
candidates and must still pass relevance, provenance, and time-boundary review.

Supplemental query plans may omit public-query metadata. The retriever restores
`query_role`, `event_class`, anchor groups, and required year from the regional
catalogue before calling OceanGraph. Do not manually strip these fields from the
returned audit.

When `supplemental_oceangraph_retrieval_recommended` is true, do not treat the
context as complete. Run an additional targeted OceanGraph retrieval batch using
the suggested queries. Do not call external the host agent web search in an
OceanGraph-only run.

Run additional targeted retrievals only when a concrete knowledge gap is
identified. If a retrieval was not listed in the initial execution plan, record
its `retrieval_id`, purpose, query, endpoint, top_k, and output path in
execution notes. Do not repeat broad or semantically identical queries.

## Evidence Selection Rules

- Paper/Wiki candidates may support mechanisms, regional oceanography, and
  physical interpretation when you judge them relevant.
- News/Event candidates may support situational, prior-year, or named historical
  event background when they are pre-cutoff and explicitly connect to the target
  region or its basin-scale climate process. Mark historical/basin material as
  `context_only`; it need not directly diagnose the target-day forecast.
- News/Event evidence must not be used as quantitative proof of a XiHe forecast
  diagnosis.
- Ranking scores are retrieval scores, not forecast confidence.
- If News/Event evidence is unavailable, low relevance, after the information
  cutoff date, or too generic, use a qualified Paper/Wiki historical baseline
  for the required comparison. Review the bounded
  `supplemental_oceangraph_queries` when they are present before finalizing the
  comparison source.
- The information cutoff is the initialization date for a true forecast run.
  Preserve each selected public item's publication date and event/context end
  date in the curated notes or source metadata; both must be on or before the
  cutoff. Also require explicit region match plus requested-variable, process,
  or seasonal context match. Post-cutoff material is a hard rejection and is
  never usable as retrospective background.
- Classify rejection codes as hard (`wrong_region`, `post_cutoff`,
  `unsupported_fact`, `duplicate`, `unusable_content`) or soft, and review
  relevant soft candidates before discarding them.
- Return all useful mechanism candidates, then curate only sources that
  materially support the report. A forecast-mechanism link needs a structured
  forecast condition, a returned mechanism, and a returned physical outcome or
  observable diagnostic. Record an evidence gap instead of completing a source
  claim from unsupported model knowledge.
- Use structured forecast conditions only to identify a distinct process gap.
  Run a supplemental Paper query when a requested-variable group or a
  physically different regional, forcing, transport, or mixing process is still
  unsupported; do not query again merely to obtain another paper describing an
  already supported mechanism.
- Candidate inventory construction preserves Paper section summaries and
  entity descriptions when the API returns them in nested fields. Use
  `region_relevance` as a first-pass audit signal; an unverified region may be
  promoted only when a returned excerpt explicitly establishes the target-basin
  process link.
- After merging retrieval batches, preserve an existing public-support
  assessment when no summary text is available for recomputation. Use merged
  direct/context counts and `eligible_public_candidate_ids` before declaring
  that no useful Public/News context was returned.
- Before omitting public context, review the merged candidate inventory and any
  non-duplicate supplemental suggestions. A full report proceeds to packaging
  after a qualified pre-cutoff historical comparison has been selected.
- Do not force every candidate into the final report.
- When multiple retrieval batches are used, deduplicate and compress candidates
  into one final curated evidence context before report writing.
- Deduplicate by normalized source title plus publication date before judging
  candidate abundance. Repeated results from relaxed queries count as one
  source.
- When a usable pre-cutoff named historical campaign candidate such as SCSMEX
  is returned, preserve the proper name in the curated context and treat it as
  historical context; do not discard it merely because it is not current
  News/Event material.

## Constraints

- Do not expose full tokens or API keys in user-facing output.
- Do not call an LLM from Python.
- For complete end-to-end reports, start with [workflow.md](workflow.md);
  use this reference directly for evidence-only work.
