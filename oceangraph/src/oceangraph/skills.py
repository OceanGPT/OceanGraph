from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any, Dict, List, Optional


def load_builtin_skills() -> List[Dict[str, Any]]:
    text = resources.files("oceangraph").joinpath("builtin_skills.json").read_text(encoding="utf-8")
    return json.loads(text)


def find_skill(name: str) -> Optional[Dict[str, Any]]:
    for skill in load_builtin_skills():
        names = [skill.get("name", "")] + list(skill.get("aliases", []))
        if name in names:
            return skill
    return None


def expand_skill(skill: Dict[str, Any], *, query: str, top_k: Optional[int] = None) -> List[str]:
    command = skill["command"]
    defaults = dict(skill.get("defaults", {}))
    if top_k is not None:
        defaults["top_k"] = top_k
    argv = [command, "--query", query, "--top-k", str(defaults.get("top_k", 5))]
    if defaults.get("time_range"):
        argv.extend(["--time-range", str(defaults["time_range"])])
    if defaults.get("start_date"):
        argv.extend(["--start-date", str(defaults["start_date"])])
    if defaults.get("end_date"):
        argv.extend(["--end-date", str(defaults["end_date"])])
    if defaults.get("types"):
        types = defaults["types"]
        if isinstance(types, list):
            types = ",".join(str(item) for item in types)
        argv.extend(["--types", str(types)])
    return argv


def skill_to_json(skill: Dict[str, Any]) -> str:
    return json.dumps(skill, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def init_skill_file(name: str, output_dir: Path) -> Path:
    skill = find_skill(name)
    if skill is None:
        skill = {
            "name": name,
            "aliases": [],
            "description": "Custom OceanGraph workflow preset.",
            "command": "search-evidence",
            "defaults": {
                "top_k": 5
            },
        }
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{skill['name']}.json"
    if path.exists():
        raise FileExistsError(f"Skill preset already exists: {path}")
    path.write_text(skill_to_json(skill), encoding="utf-8")
    return path

