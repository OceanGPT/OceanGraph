# Evidence Retrieval

Use the host agent's planning and conversation context to decide what to search next. OceanGraph supplies paper/news evidence and saved provenance. The steps below support that judgment.

## Frame The Evidence Need

Identify the object, proposed variable or method, outcome, and any region/time/measurement conditions that change the answer. Carry the user's distinctions into the queries. When an ambiguity materially changes the search, clarify it; otherwise begin with a stated interpretation.

Start with a focused query containing the scientific object and the relation or method of interest. Translate informal terms into likely scientific terminology. Do not put every synonym and condition into one long query. Treat related terms as candidate search routes, not as scientific equivalences.

## Refine From The Results

- Read what the returned passages actually cover before launching another query. A topical title alone does not establish a method or result.
- Use a follow-up query to address a specific missing component, alternative term, baseline, counterexample or scope condition. Explain the reason briefly when useful to the user.
- Search neighboring terminology when an exact phrase returns little evidence. Preserve differences in definition, units and use: related measurements may concern the same phenomenon while measuring different things.
- If repeated results add no useful evidence, change a meaningful query facet rather than repeating cosmetic rewordings or merely increasing `top-k`.
- Stop when the retrieved evidence supports the requested scope, the results stop adding useful information, or the budget is exhausted. Record unresolved gaps instead of turning a limited search into a universal conclusion.

`top-k` controls requested matches, not the number of API calls. A combined paper/news search can request both sources. Count retrieval requests separately from local file reads, host-agent tool calls and model calls. Use the user's budget without adding a rigid search count to every task.

## Match The Task

**Prior art and novelty.** Separate work on the same phenomenon from work using the same operationalized feature or method. Look for how the feature is defined, its inputs, whether it is used for prediction, what baselines are compared, and how it is evaluated. Compare the proposed feature with the closest retrieved alternatives. A missing phrase or missing exact match does not prove novelty; identify what remains unchecked.

**Claim evidence.** Search for support and explicit counterexamples or limiting conditions. Preserve quantifiers such as "all" and "some". A statement of high or widespread mortality alone does not demonstrate survival; a claim about a predictor is different from a claim about causality. Use the visible evidence to determine the strength of the conclusion.

**Literature synthesis.** Cover the mechanisms, methods or conditions needed by the question. Distinguish directly relevant empirical evidence from reviews, background and peer-review commentary. Publication year, study duration and the duration of an observed effect are different facts. For recency-sensitive questions, use date filters and state their limits.

**Events and trends.** Use news for reported events and paper evidence for scientific context. Article publication time is not automatically event time. Several reports of events are not a measured frequency or intensity trend.

## Reuse And Trace Sources

Prefer DOI, paper/source ID or canonical URL for publication-level de-duplication; use title metadata when identifiers are missing. Keep the contributing run and section references so a publication with several passages remains traceable. Distinguish the number of unique publications from the number of retrieved sections.

Carry relevant source records and unresolved questions into follow-ups in the host conversation. Reuse saved runs when they answer the new question; retrieve again when the user changes scope or the existing passages do not address the gap.

When reading `evidence.json`, inspect compact source records before large `raw` or relation payloads. If only a normalized summary is available, describe it as such; do not present it as an exact quotation from the original paper. Keep retrieved evidence separate from the host agent's comparison, hypotheses and suggested next steps.
