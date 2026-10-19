import json
from pathlib import Path

import pytest

from oceangraph import cli
import oceangraph.skill_router as skill_router_module
from oceangraph.config import load_config
from oceangraph.skill_router import (
    FAILURE_CODES,
    SkillRouterError,
    check_skill_capabilities,
    load_routing_lexicon,
    load_skill_manifests,
    route_request,
    validate_routing_lexicon,
    validate_route_result,
    validate_skill_manifest,
    write_route_result,
)


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "skill_routing_v1.json"
CALIBRATION_FIXTURE_PATH = (
    Path(__file__).parent / "fixtures" / "skill_routing_calibration_v1.json"
)
R1_REGRESSION_FIXTURE_PATH = (
    Path(__file__).parent / "fixtures" / "skill_routing_r1_regression_v1.json"
)
NEGATIVE_CALIBRATION_FIXTURE_PATH = (
    Path(__file__).parent
    / "fixtures"
    / "skill_routing_negative_calibration_v1.json"
)
SCHEMA_DIR = Path(__file__).parents[1] / "src" / "oceangraph" / "schema"


def _routing_cases():
    value = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    assert value["schema_version"] == "1.0"
    return value["cases"]


def _calibration_cases():
    value = json.loads(CALIBRATION_FIXTURE_PATH.read_text(encoding="utf-8"))
    assert value["schema_version"] == "1.0"
    return value["cases"]


def _cases_from(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    assert value["schema_version"] == "1.0"
    return value["cases"]


@pytest.mark.parametrize("case", _routing_cases(), ids=lambda value: value["case_id"])
def test_fixed_routing_fixture(case):
    result = route_request(case["request"])
    selected = result["selected_skill"]
    selected_id = selected["skill_id"] if selected else None
    assert result["status"] == case["expected_status"]
    assert selected_id == case["expected_skill"]
    validate_route_result(result)


@pytest.mark.parametrize(
    "case", _calibration_cases(), ids=lambda value: value["case_id"]
)
def test_routing_calibration_fixture(case):
    result = route_request(case["request"])
    selected = result["selected_skill"]
    selected_id = selected["skill_id"] if selected else None
    assert result["status"] == case["expected_status"]
    assert selected_id == case["expected_skill"]
    validate_route_result(result)


@pytest.mark.parametrize(
    "case", _cases_from(R1_REGRESSION_FIXTURE_PATH), ids=lambda value: value["case_id"]
)
def test_r1_holdout_is_now_a_regression_fixture(case):
    result = route_request(case["request"])
    selected = result["selected_skill"]
    selected_id = selected["skill_id"] if selected else None
    assert result["status"] == case["expected_status"]
    assert selected_id == case["expected_skill"]


@pytest.mark.parametrize(
    "case",
    _cases_from(NEGATIVE_CALIBRATION_FIXTURE_PATH),
    ids=lambda value: value["case_id"],
)
def test_composite_routing_negative_calibration(case):
    result = route_request(case["request"])
    selected = result["selected_skill"]
    selected_id = selected["skill_id"] if selected else None
    assert result["status"] == case["expected_status"]
    assert selected_id == case["expected_skill"]


def test_all_packaged_manifests_are_valid_and_cross_referenced():
    manifests = load_skill_manifests()
    assert set(manifests) == {
        "ocean-quick-evidence",
        "ocean-literature-review",
        "ocean-event-investigator",
        "ocean-trend-report",
        "ocean-claim-verifier",
        "ocean-data-validation",
        "ocean-hypothesis-grounding",
        "ocean-hypothesis-generator",
        "ocean-research-gap-map",
        "ocean-observation-planner",
    }
    for manifest in manifests.values():
        validate_skill_manifest(manifest)
        assert manifest["failure_codes"] == list(FAILURE_CODES)
        assert manifest["kind"] == "agent_skill"
        assert manifest["execution"]["allowed_commands"]
        assert manifest["output_artifacts"]
        assert manifest["next_skills"]


def test_schema_documents_are_packaged_valid_json():
    for filename in (
        "skill-manifest-1.0.schema.json",
        "skill-route-result-1.0.schema.json",
        "skill-routing-lexicon-1.0.schema.json",
        "skill-routing-lexicon-1.1.schema.json",
    ):
        schema = json.loads((SCHEMA_DIR / filename).read_text(encoding="utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object"


def test_packaged_routing_lexicon_is_valid():
    lexicon = load_routing_lexicon()
    validate_routing_lexicon(lexicon)
    assert lexicon["schema_version"] == "1.1"
    assert "边界流" in lexicon["ocean_context_terms"]
    assert lexicon["intent_composites"]


def test_legacy_routing_lexicon_remains_loadable():
    lexicon = load_routing_lexicon("1.0")
    validate_routing_lexicon(lexicon)
    assert lexicon["schema_version"] == "1.0"
    assert "intent_composites" not in lexicon


def test_routing_lexicon_rejects_unknown_fields():
    lexicon = load_routing_lexicon()
    lexicon["unexpected"] = []
    with pytest.raises(SkillRouterError, match="unknown field"):
        validate_routing_lexicon(lexicon)


def test_routing_lexicon_rejects_empty_term_lists():
    lexicon = load_routing_lexicon()
    lexicon["ocean_context_terms"] = []
    with pytest.raises(SkillRouterError, match="array of strings"):
        validate_routing_lexicon(lexicon)


def test_routing_lexicon_rejects_normalized_duplicates():
    lexicon = load_routing_lexicon()
    lexicon["weather_terms"].extend(["WEATHER", " weather "])
    with pytest.raises(SkillRouterError, match="duplicate normalized terms"):
        validate_routing_lexicon(lexicon)


def test_routing_lexicon_rejects_malformed_composite():
    lexicon = load_routing_lexicon()
    lexicon["intent_composites"][0]["all_term_groups"] = [["papers"]]
    with pytest.raises(SkillRouterError, match="at least two term groups"):
        validate_routing_lexicon(lexicon)


def test_manifest_loading_rejects_unknown_composite_skill(monkeypatch):
    lexicon = load_routing_lexicon()
    lexicon["intent_composites"][0]["skill_id"] = "ocean-missing-skill"
    monkeypatch.setattr(skill_router_module, "load_routing_lexicon", lambda: lexicon)
    with pytest.raises(SkillRouterError, match="unknown Skill"):
        load_skill_manifests()


@pytest.mark.parametrize(
    ("query", "expected_skill"),
    [
        ("检验说法：海洋保护区总能恢复珊瑚", "ocean-claim-verifier"),
        ("为近岸缺氧构造可检验的研究问题", "ocean-hypothesis-generator"),
        ("为当前工作区生成研究空白地图", "ocean-research-gap-map"),
        ("为这个假设制定观测计划", "ocean-observation-planner"),
    ],
)
def test_claim_and_hypothesis_skills_route_with_current_implementation_status(query, expected_skill):
    result = route_request(query)
    assert result["status"] == "selected"
    assert result["selected_skill"]["skill_id"] == expected_skill
    assert result["execution_contract"]["implementation_status"] == "available"
    assert result["execution_contract"]["can_execute"] is True


def test_manifest_loading_fails_closed_when_shared_lexicon_is_invalid(monkeypatch):
    def invalid_lexicon():
        raise SkillRouterError("invalid shared routing lexicon")

    monkeypatch.setattr(skill_router_module, "load_routing_lexicon", invalid_lexicon)
    with pytest.raises(SkillRouterError, match="invalid shared routing lexicon"):
        load_skill_manifests()


def test_route_is_byte_stable_for_same_input():
    first = route_request(
        "调查 2023 年北大西洋海洋热浪事件",
        workspace_id="WS-fixture",
        workflow_mode="flash",
        max_requests=3,
    )
    second = route_request(
        "调查 2023 年北大西洋海洋热浪事件",
        workspace_id="WS-fixture",
        workflow_mode="flash",
        max_requests=3,
    )
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_selected_route_exposes_contract_and_clamps_budget():
    result = route_request(
        "写一份珊瑚白化文献综述",
        workflow_mode="full",
        max_requests=100,
    )
    contract = result["execution_contract"]
    assert result["selected_skill"]["skill_id"] == "ocean-literature-review"
    assert result["selected_skill"]["kind"] == "agent_skill"
    assert contract["implementation_status"] == "available"
    assert "oceangraph skill run ocean-literature-review" in contract[
        "allowed_commands"
    ]
    assert contract["can_execute"] is True
    assert contract["budget"] == {
        "requested_mode": "full",
        "effective_mode": "full",
        "profile_version": "1.1",
        "effective_requests": 12,
        "request_ceiling": 12,
        "maximum_requests": 12,
        "default_top_k": 5,
        "max_no_gain_rounds": 2,
        "min_new_documents": 1,
        "fulltext_document_budget": 0,
        "client_model_call_budget": 0,
        "clamped": True,
    }
    assert contract["workflow_stages"]["verification_enabled"] is True
    assert "coverage.json" in contract["expected_artifacts"]
    assert contract["failure_codes"] == list(FAILURE_CODES)


def test_trend_route_is_available_and_exposes_run_command():
    result = route_request(
        "生成珊瑚礁温度变化趋势报告",
        workspace_id="WS-TREND",
    )
    assert result["selected_skill"]["skill_id"] == "ocean-trend-report"
    contract = result["execution_contract"]
    assert contract["implementation_status"] == "available"
    assert contract["can_execute"] is True
    assert "oceangraph skill run ocean-trend-report" in contract["allowed_commands"]
    assert contract["expected_artifacts"] == [
        "trend-layers.json",
        "phase-map.json",
        "analysis-ref.json",
        "report-ocean-trend.md",
    ]


def test_event_route_is_available_and_exposes_executable_command():
    result = route_request("调查 2023 年北大西洋海洋热浪事件")
    contract = result["execution_contract"]
    assert result["selected_skill"]["skill_id"] == "ocean-event-investigator"
    assert contract["implementation_status"] == "available"
    assert contract["can_execute"] is True
    assert "oceangraph skill run ocean-event-investigator" in contract["allowed_commands"]
    assert contract["expected_artifacts"] == [
        "event.json",
        "event-timeline.json",
        "source-table.json",
        "mechanism-evidence.json",
        "report-event-investigation.md",
    ]


def test_offline_capability_check_is_static_and_does_not_need_credentials():
    manifest = load_skill_manifests()["ocean-quick-evidence"]
    config = load_config(env={}, offline=True)
    result = check_skill_capabilities(manifest, config)
    assert result["source"] == "local-fixture"
    assert result["network_policy"] == "offline"
    assert result["available"]["paper_search"] is True
    assert result["available"]["event_search"] is True
    assert result["available"]["api_credentials"] is True
    assert result["status"] == "ready"
    assert result["failure_code"] is None


def test_claim_verifier_capabilities_are_available():
    manifest = load_skill_manifests()["ocean-claim-verifier"]
    result = check_skill_capabilities(manifest, load_config(env={}, offline=True))
    assert result["status"] == "ready"
    assert result["missing_required"] == []
    assert result["failure_code"] is None


def test_hosted_capability_check_does_not_expose_or_require_printing_key():
    manifest = load_skill_manifests()["ocean-quick-evidence"]
    config = load_config(
        env={
            "OCEANGRAPH_SOURCE": "hosted",
            "OCEANGRAPH_NETWORK_POLICY": "online",
        }
    )
    result = check_skill_capabilities(manifest, config)
    assert result["available"]["api_credentials"] is False
    assert result["unsatisfied_any_groups"] == [["paper_search", "event_search"]]
    assert "api_key" not in json.dumps(result).lower()


def test_route_result_write_is_new_file_only(tmp_path):
    result = route_request("海洋热浪趋势是否增强")
    path = write_route_result(tmp_path / "route.json", result)
    assert json.loads(path.read_text(encoding="utf-8")) == result
    with pytest.raises(SkillRouterError, match="Refusing to overwrite"):
        write_route_result(path, result)


def test_invalid_manifest_and_route_are_rejected():
    manifest = load_skill_manifests()["ocean-quick-evidence"]
    invalid = dict(manifest)
    invalid["failure_codes"] = ["unknown"]
    with pytest.raises(SkillRouterError, match="unified ordered contract"):
        validate_skill_manifest(invalid)
    with pytest.raises(SkillRouterError, match="must not contain execution"):
        validate_route_result(
            {
                "schema_version": "1.0",
                "status": "not_applicable",
                "request": "weather",
                "selected_skill": None,
                "candidate_skills": [],
                "reason": "outside scope",
                "reason_codes": ["outside_oceangraph_scope"],
                "requested_context": {},
                "execution_contract": {},
            }
        )


def test_cli_list_route_check_and_output_are_offline(tmp_path, capsys):
    assert cli.main(["--offline", "skill", "list"]) == 0
    listed = capsys.readouterr().out
    assert "ocean-quick-evidence [available]" in listed
    assert "ocean-hypothesis-generator [available]" in listed
    assert "ocean-research-gap-map [available]" in listed
    assert "ocean-observation-planner [available]" in listed

    output_path = tmp_path / "route.json"
    assert (
        cli.main(
            [
                "--offline",
                "skill",
                "route",
                "--request",
                "调查 2023 年北大西洋海洋热浪事件",
                "--output",
                str(output_path),
            ]
        )
        == 0
    )
    routed = capsys.readouterr().out
    assert "Selected Skill: ocean-event-investigator" in routed
    assert "Capability check: ready" in routed
    assert "API request: no" in routed
    assert "Model call: no" in routed
    assert json.loads(output_path.read_text(encoding="utf-8"))["status"] == "selected"

    assert cli.main(["--offline", "skill", "check", "ocean-claim-verifier"]) == 0
    checked = capsys.readouterr().out
    assert "Status: ready" in checked
    assert "Missing required capabilities: (none)" in checked
    assert "API request: no" in checked
