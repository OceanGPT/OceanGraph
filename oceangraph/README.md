# OceanGraph CLI Package

This directory contains the installable OceanGraph Python package.

```bash
python -m pip install -e ".[observations]"
oceangraph -h
```

The recommended interface is the unified Agent command:

```bash
oceangraph ask \
  "Find evidence linking marine heatwaves to coral bleaching" \
  --workflow-mode standard \
  --max-requests 4
```

It selects task Skills, calls the configured OceanGraph Hosted API, and saves multi-round state under `workspaces/`. Direct `search-*` and `report` commands remain available.

See the repository-level [`README.md`](../README.md) for the user guide and [`docs/HANDOFF.md`](../docs/HANDOFF.md) for configuration, architecture, isolation, and maintenance notes.
