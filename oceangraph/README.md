# OceanGraph CLI Package

Install this directory to use OceanGraph evidence retrieval and optional research workflows:

```bash
python -m pip install -e .
# Optional PDF and local NetCDF processing:
# python -m pip install -e '.[full]'
```

For direct retrieval, configure your own OceanGraph token:

```bash
export OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
export OCEANGRAPH_API_KEY="your_oceangraph_token"
oceangraph search-papers --query "coral bleaching" --top-k 5
```

For agent use, install and authenticate Codex CLI or Claude Code with access to a working model. From the repository root, run `python scripts/connect-codex.py` or `python scripts/connect-claude.py` and enter your **OceanGraph API token** when prompted. Invoke `$oceangraph-research` in Codex or `/oceangraph-research` in Claude Code. Your agent provides the model; the OceanGraph API token provides evidence retrieval.

These are project-level connectors: they install the Skill in the OceanGraph checkout and start the agent there. An absolute script path also works from another directory, but does not configure other projects for independent use.

Optional structured `ask` workflows use your own OpenAI-compatible model for scientific assessments. Configure `OCEANGRAPH_LLM_BASE_URL`, `OCEANGRAPH_LLM_API_KEY` and `OCEANGRAPH_LLM_MODEL` for those stages.

The repository launcher `scripts/oceangraph-local` also reads a local `.env`. The installed `oceangraph` command reads exported environment variables. This package includes no shared credentials.

See the repository-level [README](../README.md) for setup and walkthroughs, or [HANDOFF](../docs/HANDOFF.md) for advanced interfaces and configuration.
