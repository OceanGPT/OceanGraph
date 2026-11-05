#!/usr/bin/env python3
"""Prepare the local OceanGraph Skill and start Claude Code with project configuration."""
from pathlib import Path
import importlib.util


def main(argv=None, **kwargs):
    source = Path(__file__).with_name("connect-codex.py")
    spec = importlib.util.spec_from_file_location("oceangraph_agent_connector", source)
    connector = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(connector)
    return connector.main(argv, agent="claude", **kwargs)


if __name__ == "__main__":
    raise SystemExit(main())
