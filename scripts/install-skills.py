#!/usr/bin/env python3
"""Install the shared OceanGraph skill pack for Codex or Claude Code."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def files_in(directory):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Skill source must be a regular directory.")
    result = {}
    for path in directory.rglob("*"):
        if path.is_symlink():
            raise ValueError("Skill sources must not contain symlinks.")
        if path.is_file() and "__pycache__" not in path.parts:
            result[path.relative_to(directory).as_posix()] = path.read_bytes()
    return result


def install(root=ROOT, *, agent, skills=None, all_skills=False, scope="project", project_dir=None, destination=None, replace=False):
    root = Path(root)
    catalog = json.loads((root / "agent-skills/catalog.json").read_text())
    records = {row["name"]: row for row in catalog["skills"]}
    selected = list(records) if all_skills else list(skills or [catalog["default_skill"]])
    for name in list(selected):
        if name not in records:
            raise ValueError("Unknown Skill: " + name)
        selected.extend(records[name].get("includes", []))
    selected = list(dict.fromkeys(selected))
    project = Path(project_dir or root).absolute()
    if destination:
        parent = Path(destination).expanduser().absolute()
    elif scope == "project":
        parent = project / (".agents" if agent == "codex" else ".claude") / "skills"
    elif agent == "codex":
        parent = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "skills"
    else:
        parent = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "skills"
    for ancestor in [parent, *parent.parents]:
        if ancestor.is_symlink():
            raise ValueError("The installation path must not traverse a symlink.")
    payloads = {}
    shared = root / "agent-skills/_shared/research/references"
    for name in selected:
        payload = files_in(root / "agent-skills" / name)
        if "SKILL.md" not in payload:
            raise ValueError("Missing SKILL.md: " + name)
        if name not in {"oceangraph", "oceangraph-forecast"}:
            payload.update({"references/" + key: value for key, value in files_in(shared).items()})
            payload["SKILL.md"] = payload["SKILL.md"].replace(b"../_shared/research/references/", b"references/")
        target = parent / name
        if target.is_symlink() or (target.exists() and not target.is_dir()):
            raise ValueError("The installed Skill must be a regular directory: " + name)
        if target.exists() and files_in(target) != payload and not replace:
            raise ValueError("Existing Skill differs: " + name + ". Use --replace to back it up and update it.")
        payloads[name] = payload
    parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    results = []
    for name, payload in payloads.items():
        target = parent / name
        if target.exists() and files_in(target) == payload:
            results.append({"name": name, "path": str(target), "status": "unchanged"})
            continue
        with tempfile.TemporaryDirectory(prefix=".oceangraph-install-", dir=parent) as temporary:
            staged = Path(temporary) / name
            for key, value in payload.items():
                path = staged / key
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(value)
            backup = None
            if target.exists():
                backup = parent.parent / ".oceangraph-skill-backups" / stamp / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                target.rename(backup)
            try:
                staged.rename(target)
            except OSError:
                if backup:
                    backup.rename(target)
                raise
        results.append({"name": name, "path": str(target), "status": "installed", "backup": str(backup) if backup else None})
    return {"agent": agent, "skill_count": len(results), "skills": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", choices=["codex", "claude"], required=True)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--skill", action="append", help="Install one named Skill; repeat to select several. The unified entry includes all six.")
    choice.add_argument("--all", action="store_true")
    parser.add_argument("--scope", choices=["project", "user"], default="project")
    parser.add_argument("--project-dir", type=Path)
    parser.add_argument("--destination", type=Path, help="Explicit skills directory.")
    parser.add_argument("--replace", action="store_true", help="Back up changed installations before replacing them.")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(install(agent=args.agent, skills=args.skill, all_skills=args.all, scope=args.scope,
            project_dir=args.project_dir, destination=args.destination, replace=args.replace), indent=2))
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(2, "Installation error: " + str(exc) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
