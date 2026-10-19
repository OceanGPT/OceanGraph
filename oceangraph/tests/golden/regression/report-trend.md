# Trend Evidence Report: marine heatwave and coral bleaching trend

## 1. Trend Snapshot

- Trend question: marine heatwave and coral bleaching trend
- Evidence coverage: 2 paper/wiki item(s), 2 news/wiki item(s), 4 total normalized item(s).
- Study periods: not available
- Paper publication years: 2022, 2023
- Explicit event dates: not available
- News publication window: 2026-06-01T09:00:00Z to 2026-06-03T12:30:00Z
- Reading note: this is an evidence timeline and source-backed trend brief, not a statistical trend model.

## 2. Time Semantics and Timeline

Different time fields describe different things; read them separately.

| Time field | Meaning | Caution |
|---|---|---|
| Study period | Years covered by a paper, dataset, or section summary | May be inferred from title/summary text; verify in the original paper |
| Publication year | Year a paper was published | Not the year the study observations occurred |
| Event date | Explicit date an event occurred | Often missing in normalized news evidence |
| News published at | Time a news article was published | Not treated as the event occurrence date |
| Contextual year | Year mentioned in title or summary text | Context only; not automatically an observation or event date |

Common provenance labels: `raw.paper.year`, `text_inferred`, `raw.date (assumed news publication time)`, and other `raw.*` labels identify where a time value came from. A news publication time is not event time.

### Study Periods

No paper study periods were identified.

### Paper Publication Timeline

- **2022**: Subsurface heat stress and reef bleaching - DISCUSSION (raw.paper.year)
- **2023**: Heating rate and coral bleaching during a simulated marine heatwave - RESULTS (raw.paper.year)

### Event Dates

No explicit event dates were identified.

### News Publication Timeline

- **2026-06-01T09:00:00Z**: Reef heat stress monitoring update (raw.date (assumed news publication time))
- **2026-06-03T12:30:00Z**: Subsurface warming field report (raw.date (assumed news publication time))

### Other Contextual Years

No additional year mentions were extracted from titles or summaries.


## 3. Long-Term Research Signals

_Origin: normalized OceanGraph paper/wiki evidence. These cards organize long-term research signals; they are not LLM-generated conclusions._

### P1. Heating rate and coral bleaching during a simulated marine heatwave

- Matched section: RESULTS
- Publication year: 2023 (raw.paper.year)
- Signal type: intensity or threshold signal
- Evidence summary: Rapid warming produced more severe bleaching than gradual warming in the experiment.
- Key terms: `marine heatwave`, `coral bleaching`, `heating rate`
- Source link: https://doi.org/10.0000/fixture.001

### P2. Subsurface heat stress and reef bleaching

- Matched section: DISCUSSION
- Publication year: 2022 (raw.paper.year)
- Signal type: mechanism or driver signal
- Evidence summary: Subsurface thermal anomalies can be missed when bleaching risk is estimated only from surface temperature.
- Key terms: `subsurface temperature`, `thermal stress`, `coral bleaching`
- Source link: https://doi.org/10.0000/fixture.002


## 4. Recent Event Signals

_Origin: normalized OceanGraph news/wiki evidence. News articles are recent public signals, not long-term trend proof by themselves._

### N1. Reef heat stress monitoring update

- Publisher: Fixture Ocean News
- Published at: 2026-06-01T09:00:00Z (raw.date (assumed news publication time))
- Signal type: mechanism or driver signal
- Article evidence: A monitoring update reported elevated heat stress and bleaching alerts across several reef sites.
- Source link: https://example.test/news/reef-heat-stress

### N2. Subsurface warming field report

- Publisher: Fixture Science Desk
- Published at: 2026-06-03T12:30:00Z (raw.date (assumed news publication time))
- Signal type: mechanism or driver signal
- Article evidence: Field teams reported warm subsurface water near a reef, while the event occurrence date remained unspecified.
- Source link: https://example.test/news/subsurface-warming


## 5. Direction-of-Change Assessment

_Origin: deterministic reading of saved evidence terms and summaries; this is not LLM synthesis or statistical modeling._

### Signals suggesting change or intensification

- `P2` Subsurface heat stress and reef bleaching - DISCUSSION

### What this evidence can and cannot support

- It can support a source-backed discussion of time signals, mechanisms, and recent public reports.
- It cannot by itself estimate rates, frequencies, or statistical significance.
- News evidence can show recent attention or reported events, but it does not establish a long-term trend alone.

## 6. Evidence Gaps and Suggested Searches

- Paper evidence is narrow; increase `--top-k` or search for long-term observational datasets.
- News evidence is narrow; search for recent updates, affected regions, or management responses.
- Study periods are missing or weak; search for papers with explicit dataset years or monitoring periods.
- Explicit event dates are not available in normalized news evidence; verify source articles before building an event timeline.

Suggested follow-up searches:
- Search `marine heatwave and coral bleaching trend long-term observational dataset`
- Search `marine heatwave and coral bleaching trend regional comparison`
- Search `marine heatwave and coral bleaching trend monitoring trend study`
- Search `marine heatwave and coral bleaching trend latest update`

## 7. Evidence Index

These are source links and evidence handles for checking the report. They are not formatted citations.

| Evidence ID | Kind | Time Field | Title | Score | Link |
|---|---|---|---|---:|---|
| P1 | paper section | publication_year=2023 | Heating rate and coral bleaching during a simulated marine heatwave | 0.91 | https://doi.org/10.0000/fixture.001 |
| P2 | paper section | publication_year=2022 | Subsurface heat stress and reef bleaching | 0.74 | https://doi.org/10.0000/fixture.002 |
| N1 | news article | published_at=2026-06-01T09:00:00Z | Reef heat stress monitoring update | 0.83 | https://example.test/news/reef-heat-stress |
| N2 | news article | published_at=2026-06-03T12:30:00Z | Subsurface warming field report | 0.62 | https://example.test/news/subsurface-warming |

## 8. Provenance and Caveats

- Run ID: `fixture-trend-run`
- Generated from saved local artifacts: `metadata.json`, `evidence.json`, and `response.json` when available.
- Generation mode: deterministic trend evidence organization.
- Synthesis artifact: not generated; report uses deterministic trend evidence organization.
- Publication years, study periods, event dates, and news publication times are shown separately because they describe different things.
- Study periods marked `text_inferred` were extracted from year ranges in titles or summaries and should be verified in the original paper.
- A news publication time is not treated as the event date. Missing event dates remain missing.
- Contextual years are text mentions, not automatically observations or event dates.
- Search scores are backend relevance signals, not source credibility, paper quality, event severity, or trend strength.
- LLM-assisted trend reading, when available, is grounded in saved evidence IDs and is not an independent fact source.
- This report is an evidence timeline, not a statistical trend model.
