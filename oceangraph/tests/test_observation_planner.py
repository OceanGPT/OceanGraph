import json
from pathlib import Path

import pytest

from oceangraph import cli
from oceangraph.observation_planner import ObservationPlannerError, build_observation_plan, run_observation_planner
from oceangraph.simple_mode import run_simple_mode
from oceangraph.workspace import WorkspaceStore


def _workspace(tmp_path, *, deep=False):
    store=WorkspaceStore(tmp_path/'workspaces'); wid='WS-observation-plan'; store.create(goal='Plan observations',workspace_id=wid); root=store.workspace_dir(wid)
    observables=[
        {'name':'sea_surface_temperature','role':'predictor','unit':'degree_C','depth_min_m':0,'depth_max_m':0},
        {'name':'sea_water_practical_salinity','role':'outcome','unit':'1e-3','depth_min_m':100 if deep else 0,'depth_max_m':100 if deep else 200},
        {'name':'coral_recovery_rate','role':'covariate','unit':None,'depth_min_m':None,'depth_max_m':None},
    ]
    card={'card_id':'HC-11111111111111111111','candidate_key':'c1','status':'recommended','generation_path':'gap_derived','statement':'Thermal stress and subsurface salinity predict coral recovery.','source_seed_ids':['HS-a'],'source_evidence_ids':['E-a','E-b'],'unresolved_connection':'connection','mechanism_chain':['heat stress','recovery'],'predictor':'sea_surface_temperature','outcome':'sea_water_practical_salinity','covariates':['coral_recovery_rate'],'testable_prediction':'Recovery differs with temperature and salinity.','disconfirmation_condition':'No reproducible difference after covariate adjustment.','required_observables':observables,'minimum_test':'Align temperature, salinity, and recovery observations.','assumptions':['co-location'],'assessments':{},'prior_art':{},'coverage_limitations':[]}
    artifact={'schema_version':'1.0','generation_id':'HGEN-test','workspace_id':wid,'status':'success','goal':'test','cards':[card],'rejected_candidates':[],'counts':{},'created_at':'2026-10-14T00:00:00Z'}
    path=root/'hypothesis-cards.json'; path.write_text(json.dumps(artifact)); store.register_artifacts(wid,{'latest_hypothesis_cards':'hypothesis-cards.json'})
    return store,wid,root


def test_surface_and_profile_variables_use_distinct_datasets_and_missing_outcome(tmp_path):
    store,wid,_=_workspace(tmp_path)
    plan,mapping=build_observation_plan(store=store,workspace_id=wid,created_at='2026-10-14T00:00:00Z')
    by={x['observable']:x for x in plan['variables']}
    assert by['sea_surface_temperature']['dataset_ids']==['DATASET-NOAA-CRW-5KM-V3.1']
    assert by['sea_water_practical_salinity']['dataset_ids']==['DATASET-ARGO-GDAC-CORE-PROFILES']
    assert by['coral_recovery_rate']['availability']=='missing'
    assert plan['status']=='draft_review_required'
    assert mapping['variables']==plan['variables']


def test_surface_product_does_not_cover_100m_and_argo_does(tmp_path):
    store,wid,_=_workspace(tmp_path,deep=True)
    plan,_=build_observation_plan(store=store,workspace_id=wid)
    salinity=next(x for x in plan['variables'] if x['observable']=='sea_water_practical_salinity')
    assert salinity['dataset_ids']==['DATASET-ARGO-GDAC-CORE-PROFILES']
    assert 'DATASET-NOAA-CRW-5KM-V3.1' not in salinity['dataset_ids']


def test_missing_card_artifact_fails_explicitly(tmp_path):
    store=WorkspaceStore(tmp_path/'w'); store.create(goal='empty',workspace_id='WS-empty')
    with pytest.raises(ObservationPlannerError,match='no latest'):
        build_observation_plan(store=store,workspace_id='WS-empty')


def test_unknown_card_id_fails(tmp_path):
    store,wid,_=_workspace(tmp_path)
    with pytest.raises(ObservationPlannerError,match='not found'):
        build_observation_plan(store=store,workspace_id=wid,card_id='HC-missing')


def test_run_writes_artifacts_registers_workspace_and_refuses_overwrite(tmp_path):
    store,wid,_=_workspace(tmp_path)
    plan,mapping,out=run_observation_planner(store=store,workspace_id=wid,plan_id='OPLAN-fixed',created_at='2026-10-14T00:00:00Z')
    assert {p.name for p in out.iterdir()}=={'observation-plan.json','variable-mapping.json','report-observation-plan.md'}
    assert store.load(wid)['artifacts']['latest_observation_plan'].endswith('observation-plan.json')
    with pytest.raises(ObservationPlannerError,match='overwrite'):
        run_observation_planner(store=store,workspace_id=wid,plan_id='OPLAN-fixed')


def test_artifacts_validate_against_schemas(tmp_path):
    jsonschema=pytest.importorskip('jsonschema'); store,wid,_=_workspace(tmp_path); plan,mapping=build_observation_plan(store=store,workspace_id=wid)
    root=Path(__file__).parents[1]/'src/oceangraph/schema'; plan_schema=json.loads((root/'observation-plan-1.0.schema.json').read_text()); mapping_schema=json.loads((root/'observation-variable-mapping-1.0.schema.json').read_text())
    resolver=jsonschema.RefResolver.from_schema(mapping_schema,store={plan_schema['$id']:plan_schema})
    jsonschema.validate(plan,plan_schema)
    jsonschema.validate(mapping,mapping_schema,resolver=resolver)


def test_ids_are_stable_across_creation_time(tmp_path):
    a,w,_=_workspace(tmp_path/'a'); b,_,_=_workspace(tmp_path/'b')
    p1,_=build_observation_plan(store=a,workspace_id=w,created_at='2026-10-14T00:00:00Z'); p2,_=build_observation_plan(store=b,workspace_id=w,created_at='2026-10-15T00:00:00Z')
    assert p1['plan_id']==p2['plan_id']


def test_gap_scope_is_used_only_when_one_gap_can_be_identified(tmp_path):
    store, workspace_id, root = _workspace(tmp_path)
    gap_path = root / "gap-map.json"
    gap_map = {
        "workspace_id": workspace_id,
        "gap_map_id": "GM-test",
        "candidate_gaps": [
            {"dimensions": {"region": "Caribbean", "time": "summer"}}
        ],
    }
    gap_path.write_text(json.dumps(gap_map), encoding="utf-8")
    store.register_artifacts(workspace_id, {"latest_gap_map": "gap-map.json"})
    plan, _ = build_observation_plan(store=store, workspace_id=workspace_id)
    assert plan["scope"]["region"] == "Caribbean"
    assert plan["scope"]["time_window"] == "summer"

    gap_map["candidate_gaps"].append(
        {"dimensions": {"region": "Pacific", "time": "winter"}}
    )
    gap_path.write_text(json.dumps(gap_map), encoding="utf-8")
    ambiguous, _ = build_observation_plan(store=store, workspace_id=workspace_id)
    assert ambiguous["scope"]["region"] is None
    assert ambiguous["scope"]["time_window"] is None


def test_plan_marks_all_concrete_recommendations_for_expert_review(tmp_path):
    store,wid,_=_workspace(tmp_path); plan,_=build_observation_plan(store=store,workspace_id=wid)
    assert all(x['expert_review_required'] for x in plan['variables'])
    assert len(plan['approvals'])==3
    assert plan['provenance']['api_calls']==plan['provenance']['model_calls']==0


def test_simple_mode_runs_observation_planner_from_one_request(tmp_path):
    store, workspace_id, _ = _workspace(tmp_path)
    package = run_simple_mode(
        store=store,
        request="为当前假设生成观测计划",
        workspace_id=workspace_id,
    )
    assert package is not None
    assert package["result"]["workflow_id"] == "ocean-observation-planner"
    assert package["result"]["status"] == "completed"
    assert package["result"]["summary"] == {
        "plan_status": "draft_review_required",
        "variables": 3,
        "existing_data": 2,
        "new_observations": 1,
    }
    assert package["result"]["budget"] == {
        "api_requests_used": 0,
        "model_calls_used": 0,
    }


def test_direct_skill_cli_selects_card_and_stays_offline(tmp_path, capsys):
    _, workspace_id, _ = _workspace(tmp_path)
    rc = cli.main(
        [
            "--offline",
            "--workspaces-dir",
            str(tmp_path / "workspaces"),
            "skill",
            "run",
            "ocean-observation-planner",
            "--workspace-id",
            workspace_id,
            "--card-id",
            "HC-11111111111111111111",
        ]
    )
    assert rc == 0
    output = capsys.readouterr().out
    assert "Status: draft_review_required" in output
    assert "Variables: 3" in output
    assert "Source request(s): 0" in output
    assert "Client-side model call(s): 0" in output
