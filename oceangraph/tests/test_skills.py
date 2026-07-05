from pathlib import Path

from oceangraph.skills import expand_skill, find_skill, init_skill_file, load_builtin_skills


def test_builtin_skills_include_literature_review():
    skills = load_builtin_skills()

    assert any(skill["name"] == "literature-review" for skill in skills)


def test_expand_skill_includes_query_and_defaults():
    skill = find_skill("event-report")

    argv = expand_skill(skill, query="coral bleaching")

    assert argv[:3] == ["search-events", "--query", "coral bleaching"]
    assert "--time-range" in argv
    assert "year" in argv


def test_init_skill_file_writes_json(tmp_path):
    path = init_skill_file("concept-brief", tmp_path)

    assert path == tmp_path / "concept-brief.json"
    assert "concept-brief" in path.read_text(encoding="utf-8")

