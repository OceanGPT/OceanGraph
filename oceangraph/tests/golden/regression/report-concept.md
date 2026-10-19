# Concept Brief: marine heatwave

## Concept Snapshot

- Concept query: `marine heatwave`
- Input mode: explicit `--query`; saved run ids are not accepted for concept reports.
- Scope: paper/wiki evidence plus news/wiki public signals.
- Evidence coverage: 2 paper-section item(s), 2 news/wiki article item(s), 4 total normalized item(s).
- Wiki-context definition: available
- Explicit KG relations: 1
- Explanation mode: deterministic evidence organization
- Main evidence-linked terms: `coral bleaching`, `marine heatwave`, `heating rate`, `subsurface temperature`, `thermal stress`.
- Boundary: this is a source-backed concept brief, not a complete encyclopedia entry.

## Working Definition

_Origin: returned evidence from saved `wiki_context`._

[W1] Marine heatwave Definition: A prolonged period of unusually warm ocean temperature. Semantic relations: - Marine heatwave --increases risk of--> Coral bleaching: Elevated thermal stress can trigger bleaching.

## Related Entities and Knowledge-Graph Relations

This section explains related entities only when they are supported by saved `wiki_context` or evidence items. It is not a complete knowledge-graph neighborhood.

### Explicit Knowledge-Graph Relations

_Origin: returned evidence from saved `wiki_context`; verify before formal use._

| Source | Relation | Target |
|---|---|---|
| Marine heatwave | increases risk of | Coral bleaching |

## Scientific Evidence

Paper items are shown as source-backed scientific evidence. Scores are backend relevance signals, not paper quality.

### P1. Heating rate and coral bleaching during a simulated marine heatwave

- Year: 2023 (raw.paper.year)
- Section title: RESULTS
- Evidence summary: Rapid warming produced more severe bleaching than gradual warming in the experiment.
- Keywords: `marine heatwave`, `coral bleaching`, `heating rate`
- URL: https://doi.org/10.0000/fixture.001

### P2. Subsurface heat stress and reef bleaching

- Year: 2022 (raw.paper.year)
- Section title: DISCUSSION
- Evidence summary: Subsurface thermal anomalies can be missed when bleaching risk is estimated only from surface temperature.
- Keywords: `subsurface temperature`, `thermal stress`, `coral bleaching`
- URL: https://doi.org/10.0000/fixture.002


## Recent Events and Public Signals

News items are public signals about the concept; they are not used as the concept definition.

### N1. Reef heat stress monitoring update

- Publisher: Fixture Ocean News
- Published at: 2026-06-01T09:00:00Z (raw.date (assumed news publication time))
- Article evidence: A monitoring update reported elevated heat stress and bleaching alerts across several reef sites.
- URL: https://example.test/news/reef-heat-stress

### N2. Subsurface warming field report

- Publisher: Fixture Science Desk
- Published at: 2026-06-03T12:30:00Z (raw.date (assumed news publication time))
- Article evidence: Field teams reported warm subsurface water near a reef, while the event occurrence date remained unspecified.
- URL: https://example.test/news/subsurface-warming


## Follow-up Search Paths

### To understand drivers and conditions
- Search `marine heatwave`
- Search `heating rate`
- Search `subsurface temperature`


## Source Index

These are not formatted citations. Verify bibliographic metadata before formal citation.

| Evidence ID | Kind | Source | Year / Published At | Title | Score | Link |
|---|---|---|---|---|---:|---|
| P1 | paper section | paper_wiki | 2023 | Heating rate and coral bleaching during a simulated marine heatwave | 0.91 | https://doi.org/10.0000/fixture.001 |
| P2 | paper section | paper_wiki | 2022 | Subsurface heat stress and reef bleaching | 0.74 | https://doi.org/10.0000/fixture.002 |
| N1 | news article | news_wiki | 2026-06-01T09:00:00Z | Reef heat stress monitoring update | 0.83 | https://example.test/news/reef-heat-stress |
| N2 | news article | news_wiki | 2026-06-03T12:30:00Z | Subsurface warming field report | 0.62 | https://example.test/news/subsurface-warming |

## Provenance and Caveats

- Run ID: `fixture-concept-run`
- Generated from saved local artifacts: `metadata.json`, `evidence.json`, and `response.json` when available.
- The command starts from an explicit `--query` concept; saved run ids are not accepted for concept reports.
- Generation mode: deterministic concept evidence organization.
- Synthesis artifact: not generated; report uses deterministic concept evidence organization.
- Working definition source: `wiki_context`.
- KG relation source: explicit relation text in `wiki_context`.
- Evidence-linked terms come from normalized keywords and lightweight fallback extraction; they may include noisy or broad terms.
- News articles are public signals about the concept, not concept definitions.
- Search scores are backend relevance signals, not source credibility, concept importance, or scientific quality.
- LLM-assisted explanation, when available, is grounded in saved evidence and is not an independent fact source.
- Treat this as a source-backed concept brief, not a final encyclopedia entry.
