#!/usr/bin/env python3
"""Prepare the local OceanGraph Skill and start Codex with project configuration."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import getpass
import importlib.util
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import venv


ROOT = Path(__file__).resolve().parents[1]
AGENTS = {
    "codex": {"name": "Codex", "directory": ".agents", "invoke": "$"},
    "claude": {"name": "Claude Code", "directory": ".claude", "invoke": "/"},
}


def family_root(root):
    root = Path(root)
    return root if (root / "agent-skills/catalog.json").is_file() else root.parent


def load_environment(path, inherited):
    """Read literal dotenv values without executing shell code or exposing secrets."""
    environment = dict(inherited)
    if not path.is_file():
        return environment
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)", line)
        if not match:
            raise ValueError(f"Invalid configuration syntax at line {number}; use KEY=value.")
        if not match[1].startswith(("OCEANGRAPH_", "OFR_", "XIHE_", "SERVER_", "OCEAN_FORECAST_")):
            continue
        try:
            values = shlex.split(match[2], comments=True)
        except ValueError:
            raise ValueError(f"Invalid quoting at configuration line {number}.") from None
        if len(values) > 1:
            raise ValueError(f"Quote values containing spaces at configuration line {number}.")
        environment[match[1]] = values[0] if values else ""
    return environment


def save_token(path, token):
    if path.is_symlink():
        raise ValueError("Configuration is a symlink; edit its API key directly before connecting.")
    if any(character in token for character in "\r\n\x00"):
        raise ValueError("The API key must be a single line.")
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    value = "OCEANGRAPH_API_KEY=" + shlex.quote(token)
    pattern = r"(?m)^\s*(?:export\s+)?OCEANGRAPH_API_KEY\s*=.*$"
    if re.search(pattern, text):
        text = re.sub(pattern, lambda _: value, text)
    else:
        text = text.rstrip() + ("\n" if text.strip() else "") + value + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".oceangraph-env-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(text)
        os.replace(temporary, path)
    finally:
        if Path(temporary).exists():
            Path(temporary).unlink()


def files_in(directory):
    result = {}
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise ValueError("The Skill location must be a regular directory.")
    for path in directory.rglob("*"):
        if path.is_symlink():
            raise ValueError("The Skill contains a symlink; no files were replaced.")
        if path.is_file():
            result[path.relative_to(directory).as_posix()] = path.read_bytes()
    return result


def install_skill(root, replace=False, *, agent="codex", skill="oceangraph"):
    family = family_root(root)
    if (family / "agent-skills/catalog.json").is_file():
        path = family / "scripts/install-skills.py"
        spec = importlib.util.spec_from_file_location("oceangraph_skill_installer", path)
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        result = installer.install(family, agent=agent, skills=[skill], project_dir=family, replace=replace)
        return Path(next(row["path"] for row in result["skills"] if row["name"] == skill))
    location = AGENTS[agent]["directory"]
    source = root / f"agent-skills/{agent}/oceangraph-research"
    shared = root / "agent-skills/shared/oceangraph-research/references"
    files = files_in(source)
    if "SKILL.md" not in files or not shared.is_dir():
        raise ValueError("Agent Skill sources are missing; run this helper from a complete OceanGraph checkout.")
    files.update({"references/" + name: data for name, data in files_in(shared).items()})
    parent = root / location / "skills"
    if (root / location).is_symlink() or parent.is_symlink():
        raise ValueError("The project Skill directory is a symlink; select a regular project checkout.")
    target = parent / "oceangraph-research"
    if target.exists() or target.is_symlink():
        existing = files_in(target)
        if existing == files:
            return target
        if not replace:
            raise ValueError("The installed Skill differs from the repository. Use --replace-skill to back it up and replace it.")
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".oceangraph-skill-", dir=parent) as temporary:
        staged = Path(temporary) / "oceangraph-research"
        staged.mkdir()
        for name, data in files.items():
            destination = staged / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        backup = None
        if target.exists():
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            backup = root / ".oceangraph/skill-backups" / timestamp
            backup.parent.mkdir(parents=True, exist_ok=True)
            target.rename(backup)
        try:
            staged.rename(target)
        except OSError:
            if backup:
                backup.rename(target)
            raise
    return target


def child_environment(root, python, environment):
    result = dict(environment)
    result["PATH"] = str(python.parent) + os.pathsep + result.get("PATH", "")
    source = str(root / "oceangraph/src")
    result["PYTHONPATH"] = source + (os.pathsep + result["PYTHONPATH"] if result.get("PYTHONPATH") else "")
    for key, default in (("OCEANGRAPH_RUNS_DIR", "runs"), ("OCEANGRAPH_WORKSPACES_DIR", "workspaces")):
        result[key] = str((root / result.get(key, default)).resolve())
    return result


def prepare_python(root, python, environment, *, agent="codex"):
    if python == root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python") and (root / ".venv").is_symlink():
        raise ValueError("The project virtual environment is a symlink; select a regular environment with --python.")
    if not python.is_file():
        if python != root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"):
            raise ValueError("The selected Python interpreter does not exist.")
        print("Preparing the project virtual environment...", flush=True)
        venv.EnvBuilder(with_pip=True).create(root / ".venv")
    check = subprocess.run([str(python), "-c", "import requests; import importlib.metadata; importlib.metadata.version('oceangraph-cli')"],
                           cwd=root, env=environment, capture_output=True)
    if check.returncode:
        print("Installing the local OceanGraph CLI and its required dependencies...", flush=True)
        # Use the launcher's pip when it supports targeting another interpreter.
        # A fresh venv may bundle an old pip with outdated TLS certificate handling.
        host_pip = subprocess.run([sys.executable, "-m", "pip", "--help"], env=environment, capture_output=True, text=True)
        installer = [str(python), "-m", "pip"]
        if host_pip.returncode == 0 and "--python" in host_pip.stdout:
            installer = [sys.executable, "-m", "pip", "--python", str(python)]
        directory = root / ".oceangraph"
        directory.mkdir(exist_ok=True)
        descriptor = os.open(directory / f"{agent}-setup.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as log:
            installed = subprocess.run([*installer, "install", "--disable-pip-version-check", "-e", str(root / "oceangraph")],
                                       cwd=root, env=environment, stdout=log, stderr=subprocess.STDOUT)
        if installed.returncode:
            raise ValueError(f"Installation failed. See the private local log at .oceangraph/{agent}-setup.log.")
    executable = python.parent / ("oceangraph.exe" if os.name == "nt" else "oceangraph")
    if not executable.is_file():
        raise ValueError("The selected environment has no oceangraph executable; reinstall the package or use the default .venv.")


def main(argv=None, *, root=ROOT, inherited=None, agent="codex"):
    host = AGENTS[agent]
    name = host["name"]
    parser = argparse.ArgumentParser(description=f"Prepare the local OceanGraph Skill and start {name} with project configuration.")
    parser.add_argument("--setup-only", action="store_true", help=f"Prepare configuration, the CLI and Skill without starting {name}.")
    parser.add_argument("--env-file", type=Path, help="Read a different dotenv file instead of the project's .env.")
    parser.add_argument("--python", type=Path, help="Use an existing Python environment instead of the project's .venv.")
    parser.add_argument("--replace-skill", action="store_true", help="Back up an existing different Skill before replacing it.")
    parser.add_argument("--skill", default="oceangraph", help="Skill to install and invoke; the default includes all six.")
    parser.add_argument("agent_args", nargs=argparse.REMAINDER, help=f"Optional {name} arguments after --.")
    args = parser.parse_args(argv)
    try:
        if sys.version_info < (3, 9):
            raise ValueError("Python 3.9 or newer is required.")
        inherited = dict(os.environ if inherited is None else inherited)
        family = family_root(root)
        default_env = family / ".env"
        if not default_env.exists() and (root / ".env").is_file():
            default_env = root / ".env"
        env_file = args.env_file or Path(inherited.get("OCEANGRAPH_ENV_FILE", str(default_env)))
        env_file = Path(os.path.abspath(family / env_file))
        environment = load_environment(env_file, inherited)
        executable = shutil.which(agent, path=environment.get("PATH", ""))
        if not args.setup_only and not executable:
            raise ValueError(f"{name} CLI was not found on PATH. Install {name} CLI first, or use --setup-only to prepare the project.")
        if args.skill != "oceangraph-forecast" and not (environment.get("OCEANGRAPH_API_KEY") or environment.get("OCEANGRAPH_TOKEN", "")).strip() and environment.get("OCEANGRAPH_NETWORK_POLICY") != "offline":
            if not sys.stdin.isatty():
                raise ValueError("Set OCEANGRAPH_API_KEY in .env, or run this command in a terminal to enter it privately.")
            token = getpass.getpass("OceanGraph API token (hidden; saved to the local configuration): ").strip()
            if not token:
                raise ValueError("An OceanGraph API token is required for online retrieval.")
            save_token(env_file, token)
            environment = load_environment(env_file, inherited)
        python = args.python or root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        # Preserve the venv entry-point path; resolving a venv's Python symlink would select the base interpreter.
        python = Path(os.path.abspath(root / python))
        environment = child_environment(root, python, environment)
        environment["OCEANGRAPH_ENV_FILE"] = str(env_file)
        if agent == "codex":
            prepare_python(root, python, environment)
            install_skill(root, args.replace_skill, skill=args.skill)
        else:
            prepare_python(root, python, environment, agent=agent)
            install_skill(root, args.replace_skill, agent=agent, skill=args.skill)
        print("OceanGraph CLI and " + args.skill + " are ready.")
        print(f"{name} provides the model, plans searches and writes the synthesis; OceanGraph API credentials authorize evidence retrieval.")
        complete = all(environment.get(key, "").strip() for key in (
            "OCEANGRAPH_LLM_BASE_URL", "OCEANGRAPH_LLM_API_KEY", "OCEANGRAPH_LLM_MODEL"))
        print("Optional OceanGraph model tasks: " + ("configured." if complete else f"not configured; not required for {name} evidence retrieval."))
        print(f"In {name}, use {host['invoke']}{args.skill} followed by your task.")
        if os.name != "nt":
            prefix = "./scripts/oceangraph-local" if family == root else "./OceanGraph/scripts/oceangraph-local"
            print(f"Project command: {prefix} (also works when oceangraph is not on the shell PATH).")
        if args.setup_only:
            print(f"Setup complete. Run this command without --setup-only to start {name} with the configuration loaded.")
            return 0
        print(f"Starting {name} in the OceanGraph project...", flush=True)
        arguments = args.agent_args[1:] if args.agent_args[:1] == ["--"] else args.agent_args
        return subprocess.call([executable, *arguments], cwd=family, env=environment)
    except (ValueError, OSError, EOFError) as error:
        print("Setup error: " + str(error), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
