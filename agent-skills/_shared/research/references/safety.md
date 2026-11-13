# OceanGraph Skill Safety

Use this reference for secrets, evidence boundaries, and failure handling.

## Secrets

Never print full values of:

```text
OCEANGRAPH_API_KEY
OCEANGRAPH_LLM_API_KEY
```

Never commit or expose:

```text
.env
.oceangraph/secrets/
runs/
runs-smoke/
llm request files containing secrets
raw tokens
```

`request.json` and `llm-request*.json` should be sanitized by the CLI. If a file appears to contain a secret, do not quote it.

## LLM Configuration

For Agent Skill workflows, do not require `OCEANGRAPH_LLM_*`. The Agent can synthesize from artifacts directly.

If CLI LLM outputs exist, use them as optional generated material. Label them as CLI LLM synthesis, not normalized evidence.

If CLI LLM is unavailable, continue from deterministic artifacts when possible.

## Evidence Boundaries

Do not claim:

- verified paper-news citation or mention relationships without explicit backend provenance;
- geographic filtering from `/v1/search/news` unless stable geo fields are present;
- multi-hop graph traversal from textual wiki relation snippets;
- formal statistical trends from a small set of news articles;
- consensus from a single evidence item.

Prefer language such as:

```text
The saved evidence suggests...
The retrieved articles report...
The paper evidence supports a discussion of...
The current run is insufficient to establish...
```

## Common Failures

| Symptom | Likely cause | Agent action |
|---|---|---|
| `oceangraph` not found | CLI not installed or PATH issue | Suggest `python -m pip install -e ./oceangraph` from repo root or GitHub install from README. |
| Token missing | `OCEANGRAPH_API_KEY` not set | Ask user to configure token; do not request full token in chat unless necessary for their local shell. |
| 401 unauthorized | Invalid/expired token | Run `oceangraph auth status`; advise creating a new token. |
| Timeout | RAG request slow or `top-k` too high | Suggest increasing `OCEANGRAPH_TIMEOUT` or lowering `--top-k`. |
| Empty evidence | No matches or backend issue | Report the empty result and suggest alternate query wording. |
| Old artifact schema | Older run generated before schema updates | Prefer rerunning the query with current CLI. |
| LLM unavailable | Optional CLI LLM failed | Continue from deterministic report and normalized evidence. |

## Git Hygiene

Before recommending commit or push, check:

```text
git status --short
```

Do not stage generated run artifacts, `.env`, `.oceangraph`, or temporary files.

