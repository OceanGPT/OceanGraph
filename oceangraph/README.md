# OceanGraph CLI Package

Install this directory to use the OceanGraph Agent, persistent Sessions and local Web interface:

```bash
python -m pip install -e .
# Optional PDF and local NetCDF processing:
# python -m pip install -e '.[full]'
```

With your API/model environment variables configured:

```bash
oceangraph web --no-browser
# Browser chat: http://127.0.0.1:8765/chat
# Advanced research workbench: http://127.0.0.1:8765/

oceangraph session "coral research" --workflow-mode standard --max-requests 3
# /exit saves; reopen the same name to continue.
# After exiting, remove the conversation with confirmation:
oceangraph session "coral research" --delete
```

One-shot `oceangraph ask`, direct `search-*` and `report` commands remain available. Retrieval uses your OceanGraph API credentials; scientific assessment and English summaries use your own OpenAI-compatible model. Both interfaces share the same `workspaces/` directory. Deleting a Session moves its history to local trash and keeps its research Workspace.

The repository launcher `scripts/oceangraph-local` also reads a local `.env`. The installed `oceangraph` command reads exported environment variables. This package includes no shared credentials.

See the repository-level [README](../README.md) for the two walkthrough GIFs and setup, or [HANDOFF](../docs/HANDOFF.md) for architecture and isolation details.
