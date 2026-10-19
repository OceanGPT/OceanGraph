import json
from pathlib import Path

import pytest

from oceangraph.gap_map import (
    GapMapError,
    build_gap_map,
    build_gap_map_view,
    infer_dimension_config,
    run_gap_map,
    validate_dimension_config,
)
from oceangraph.hypothesis_generator import build_candidate_seeds
from oceangraph.hypothesis_generator import run_hypothesis_generation
from oceangraph.sources import FixtureEvidenceSource
from oceangraph import cli
from oceangraph.simple_mode import classify_input, run_simple_mode
from oceangraph.workspace import WorkspaceStore


def _claim(claim_id, evidence_id, *, region, variable, population="coral reefs", time="2015-2025"):
    return {
        "claim_id": claim_id,
        "revision_id": f"REV-{claim_id[2:]}",
        "revision": 1,
        "previous_revision_id": None,
        "review_status": "human_confirmed",
        "subject": "marine heatwaves",
        "modality": "associated",
        "scope": {
            "region": region,
            "time": time,
            "population_or_object": population,
            "variables": [variable],
            "conditions": [],
        },
        "source_refs": [{"evidence_id": evidence_id}],
    }


def _workspace(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    workspace_id = "WS-gap-test"
    store.create(goal="Map heat-stress coverage", workspace_id=workspace_id)
    root = store.workspace_dir(workspace_id)
    claims = [
        _claim("C-11111111111111111111", "E-a", region="North Pacific", variable="sea_surface_temperature"),
        _claim("C-22222222222222222222", "E-b", region="North Pacific", variable="sea_surface_temperature"),
        _claim("C-33333333333333333333", "E-c", region="Tropical Pacific", variable="sea_surface_temperature_anomaly"),
    ]
    (root / "claims.jsonl").write_text(
        "".join(json.dumps(value) + "\n" for value in claims), encoding="utf-8"
    )
    ledger = json.loads((root / "evidence-ledger.json").read_text())
    ledger["items"] = {
        "E-a": {"evidence_id": "E-a", "state": "unreviewed", "occurrences": [{"run_id": "RUN-covered"}]},
        "E-b": {"evidence_id": "E-b", "state": "unreviewed", "occurrences": [{"run_id": "RUN-covered"}]},
        "E-c": {"evidence_id": "E-c", "state": "unreviewed", "occurrences": [{"run_id": "RUN-sparse"}]},
    }
    (root / "evidence-ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    queries = [
        {"query_id": "QRY-covered", "run_id": "RUN-covered", "query": "North Pacific sea surface temperature", "constraints": {}},
        {"query_id": "QRY-empty", "run_id": "RUN-empty", "query": "Indian Ocean sea surface temperature", "constraints": {}},
    ]
    (root / "queries.jsonl").write_text(
        "".join(json.dumps(value) + "\n" for value in queries), encoding="utf-8"
    )
    return store, workspace_id, root


def _config():
    return {
        "schema_version": "1.0",
        "dimensions": [
            {"name": "region", "values": ["North Pacific", "Tropical Pacific", "Indian Ocean"]},
            {"name": "variable", "values": ["sea_surface_temperature", "sea_surface_temperature_anomaly"]},
        ],
        "covered_threshold": 2,
    }


def test_dimension_config_rejects_unknown_and_large_grid():
    with pytest.raises(GapMapError, match="Invalid or duplicate"):
        validate_dimension_config({"schema_version": "1.0", "dimensions": [{"name": "planet", "values": ["ocean"]}], "covered_threshold": 1})
    with pytest.raises(GapMapError, match="500-cell"):
        validate_dimension_config({"schema_version": "1.0", "dimensions": [{"name": "region", "values": [str(i) for i in range(12)]}, {"name": "time", "values": [str(i) for i in range(12)]}, {"name": "variable", "values": [str(i) for i in range(4)]}], "covered_threshold": 1})


def test_explicit_grid_separates_covered_sparse_searched_empty_and_unsearched(tmp_path):
    store, workspace_id, _ = _workspace(tmp_path)
    result = build_gap_map(store=store, workspace_id=workspace_id, dimension_config=_config(), created_at="2026-10-14T00:00:00Z")
    status = {tuple(cell["coordinates"].values()): cell["status"] for cell in result["cells"]}
    assert status[("North Pacific", "sea_surface_temperature")] == "covered"
    assert status[("Tropical Pacific", "sea_surface_temperature_anomaly")] == "sparse"
    assert status[("Indian Ocean", "sea_surface_temperature")] == "searched_no_result"
    assert status[("Indian Ocean", "sea_surface_temperature_anomaly")] == "not_searched"


def test_dataset_layer_only_promotes_limited_searched_cells_to_candidate_gaps(tmp_path):
    store, workspace_id, _ = _workspace(tmp_path)
    result = build_gap_map(store=store, workspace_id=workspace_id, dimension_config=_config())
    by_coordinates = {tuple(item["dimensions"].values()): item for item in result["candidate_gaps"]}
    assert ("Tropical Pacific", "sea_surface_temperature_anomaly") in by_coordinates
    assert ("Indian Ocean", "sea_surface_temperature") in by_coordinates
    assert ("Indian Ocean", "sea_surface_temperature_anomaly") not in by_coordinates
    assert by_coordinates[("Indian Ocean", "sea_surface_temperature")]["dataset_ids"] == ["DATASET-NOAA-CRW-5KM-V3.1"]
    assert by_coordinates[("Indian Ocean", "sea_surface_temperature")]["evidence_ids"] == ["E-a", "E-b"]


def test_candidate_gap_is_directly_consumable_by_hypothesis_generator(tmp_path):
    store, workspace_id, _ = _workspace(tmp_path)
    gap_map = build_gap_map(store=store, workspace_id=workspace_id, dimension_config=_config())
    seeds, _ = build_candidate_seeds(
        store=store,
        workspace_id=workspace_id,
        goal="Generate a testable hypothesis from the mapped gap",
        gap_map=gap_map,
        generation_id="HGEN-gap-map",
        created_at="2026-10-14T00:00:00Z",
    )
    assert any(item["generation_path"] == "gap_derived" for item in seeds["seeds"])


def test_hypothesis_runtime_auto_binds_latest_workspace_gap_map(tmp_path):
    store, workspace_id, _ = _workspace(tmp_path)
    run_gap_map(
        store=store,
        workspace_id=workspace_id,
        dimension_config=_config(),
        gap_map_id="GAPMAP-auto-bind",
        created_at="2026-10-14T00:00:00Z",
    )
    package, _ = run_hypothesis_generation(
        store=store,
        source=FixtureEvidenceSource({"papers": []}),
        workspace_id=workspace_id,
        goal="Generate a testable hypothesis from the latest research gap map",
        mode="standard",
        max_requests=0,
        llm_client=None,
        generation_id="HGEN-auto-bind",
        created_at="2026-10-14T00:01:00Z",
    )
    assert package["seeds"]["coverage"]["gap_map_used"] is True
    assert any(item["generation_path"] == "gap_derived" for item in package["seeds"]["seeds"])


def test_unknown_claim_metadata_is_not_forced_into_known_cell(tmp_path):
    store, workspace_id, root = _workspace(tmp_path)
    claim = _claim("C-44444444444444444444", "E-a", region="", variable="sea_surface_temperature")
    with (root / "claims.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(claim) + "\n")
    result = build_gap_map(store=store, workspace_id=workspace_id, dimension_config=_config())
    assert result["unknown_records"][0]["missing_dimensions"] == ["region"]
    unknown_cells = [cell for cell in result["cells"] if cell["status"] == "metadata_unknown"]
    assert unknown_cells[0]["coordinates"]["region"] == "__unknown__"


def test_inferred_dimensions_are_bounded_and_record_limitation(tmp_path):
    store, workspace_id, _ = _workspace(tmp_path)
    result = build_gap_map(store=store, workspace_id=workspace_id)
    assert 1 <= len(result["dimensions"]) <= 4
    assert len(result["cells"]) <= 120
    assert all(item["source"] == "claim_inferred" for item in result["dimensions"])
    assert any("outside the denominator" in value for value in result["limitations"])


def test_view_is_flat_and_schema_valid(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    store, workspace_id, _ = _workspace(tmp_path)
    result = build_gap_map(store=store, workspace_id=workspace_id, dimension_config=_config())
    view = build_gap_map_view(result)
    schema_root = Path(__file__).parents[1] / "src/oceangraph/schema"
    jsonschema.validate(result, json.loads((schema_root / "gap-map-1.0.schema.json").read_text()))
    jsonschema.validate(view, json.loads((schema_root / "gap-map-view-1.0.schema.json").read_text()))
    assert view["axes"] == ["region", "variable"]
    assert len(view["records"]) == result["counts"]["cells"]


def test_run_writes_three_artifacts_registers_workspace_and_refuses_overwrite(tmp_path):
    store, workspace_id, _ = _workspace(tmp_path)
    result, view, output = run_gap_map(store=store, workspace_id=workspace_id, dimension_config=_config(), gap_map_id="GAPMAP-fixed", created_at="2026-10-14T00:00:00Z")
    assert {path.name for path in output.iterdir()} == {"gap-map.json", "gap-map-view.json", "report-gap-map.md"}
    workspace = store.load(workspace_id)
    assert workspace["artifacts"]["latest_gap_map"].endswith("gap-map.json")
    assert result["gap_map_id"] == view["gap_map_id"]
    with pytest.raises(GapMapError, match="overwrite"):
        run_gap_map(store=store, workspace_id=workspace_id, dimension_config=_config(), gap_map_id="GAPMAP-fixed")


def test_empty_claim_ledger_fails_explicitly(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    store.create(goal="empty", workspace_id="WS-empty")
    with pytest.raises(GapMapError, match="accepted Claim"):
        build_gap_map(store=store, workspace_id="WS-empty", dimension_config=_config())


def test_stable_ids_ignore_creation_time(tmp_path):
    first_store, workspace_id, _ = _workspace(tmp_path / "first")
    second_store, _, _ = _workspace(tmp_path / "second")
    first = build_gap_map(store=first_store, workspace_id=workspace_id, dimension_config=_config(), created_at="2026-10-14T00:00:00Z")
    second = build_gap_map(store=second_store, workspace_id=workspace_id, dimension_config=_config(), created_at="2026-10-15T00:00:00Z")
    assert first["gap_map_id"] == second["gap_map_id"]
    assert [c["cell_id"] for c in first["cells"]] == [c["cell_id"] for c in second["cells"]]


def test_infer_requires_structured_values():
    with pytest.raises(GapMapError, match="No coverage dimensions"):
        infer_dimension_config([{"scope": {}, "subject": "", "modality": ""}])


def test_unified_ask_accepts_optional_dimension_config_and_uses_zero_calls(tmp_path):
    store, workspace_id, root = _workspace(tmp_path)
    config_path = root / "dimension-config.json"
    config_path.write_text(json.dumps(_config()), encoding="utf-8")
    assert classify_input(config_path)["kind"] == "dimension_config"
    package = run_simple_mode(
        store=store,
        request="生成当前主题的研究空白地图",
        input_paths=[config_path],
        workspace_id=workspace_id,
    )
    assert package["result"]["workflow_id"] == "ocean-research-gap-map"
    assert package["result"]["status"] == "completed"
    assert package["result"]["budget"] == {"api_requests_used": 0, "model_calls_used": 0}
    assert {Path(value).name for value in package["result"]["artifacts"]} == {
        "gap-map.json", "gap-map-view.json", "report-gap-map.md"
    }


def test_direct_skill_cli_runs_offline_without_source_or_model(tmp_path, capsys):
    store, workspace_id, root = _workspace(tmp_path)
    config_path = root / "dimension-config.json"
    config_path.write_text(json.dumps(_config()), encoding="utf-8")
    rc = cli.main([
        "--offline", "--workspaces-dir", str(store.root),
        "skill", "run", "ocean-research-gap-map",
        "--workspace-id", workspace_id,
        "--dimension-config", str(config_path),
    ])
    assert rc == 0
    output = capsys.readouterr().out
    assert "Source request(s): 0" in output
    assert "Client-side model call(s): 0" in output
