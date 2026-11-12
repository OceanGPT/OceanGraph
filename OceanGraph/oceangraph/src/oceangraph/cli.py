from __future__ import annotations

import argparse
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import io
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

import requests

from .analysis_executor import (
    approve_analysis_plan,
    create_analysis_plan,
    execute_analysis_plan,
    load_analysis_plan,
    write_analysis_plan,
)
from .audit import (
    operation_event_from_run_metadata,
    rebuild_workspace_audit,
    write_workspace_audit,
)
from .benchmark_evaluation import evaluate_benchmark, write_evaluation
from .argo_adapter import (
    DEFAULT_ACCEPTED_QC,
    inspect_argo_file,
    query_argo_file,
    write_query_result as write_argo_query_result,
)
from .artifacts import build_workflow_report, find_run_dir, list_runs, read_json, rebuild_report, save_run_artifacts
from .client import OceanGraphClient, OceanGraphClientError
from .claim_ledger import ClaimLedger
from .claim_verifier import (
    ARTIFACT_FILES as CLAIM_VERIFICATION_ARTIFACT_FILES,
    run_claim_verification,
)
from .config import load_config
from .conversation import ConversationStore, prior_documents
from .dataset_catalog import (
    AVAILABILITY_STATES,
    DATASET_TYPES,
    REGIONS,
    get_dataset,
    list_datasets,
    load_catalog,
    query_catalog,
    render_data_dictionary,
    validate_catalog,
)
from .dataset_matcher import (
    load_claim as load_dataset_match_claim,
    match_claim_to_datasets,
    write_dataset_match,
)
from .data_validator import (
    RELATION_FILE as DATA_VALIDATION_RELATION_FILE,
    REPORT_FILE as DATA_VALIDATION_REPORT_FILE,
    VALIDATION_FILE as DATA_VALIDATION_FILE,
    record_validation_in_workspace,
    run_data_validation,
)
from .document_ingest import DocumentIngestor
from .evidence import NEWS_SOURCE, PAPER_SOURCE, merge_evidence
from .graph_ledger import GraphLedger
from .grid_adapter import (
    inspect_grid_file,
    query_grid_file,
    write_grid_result,
)
from .hypothesis_grounding import run_hypothesis_grounding
from .hypothesis_generator import run_hypothesis_generation
from .gap_map import load_dimension_config, run_gap_map
from .observation_planner import run_observation_planner
from .event_investigator import (
    EVENT_FILE,
    EVENT_INVESTIGATION_REPORT_FILE,
    EVENT_TIMELINE_FILE,
    MECHANISM_EVIDENCE_FILE,
    SOURCE_TABLE_FILE,
    build_event_investigation,
)
from .literature_review import (
    EVIDENCE_MATRIX_FILE,
    LITERATURE_REVIEW_REPORT_FILE,
    PAPER_MAP_FILE,
    REVIEW_PLAN_FILE,
    build_literature_review,
)
from .literature_review_v11 import (
    EVIDENCE_MATRIX_V11_FILE,
    FOLLOWUP_REVIEW_QUERIES_FILE,
    LITERATURE_REVIEW_V11_REPORT_FILE,
    PAPER_MAP_V11_FILE,
    REVIEW_PLAN_V11_FILE,
    build_literature_review_v11,
)
from .llm import OpenAICompatibleLLMClient
from .orchestration import (
    ORCHESTRATION_PLAN_FILE,
    ORCHESTRATION_STATE_FILE,
    ORCHESTRATOR_REPORT_FILE,
    OrchestrationError,
    create_orchestration_plan,
    create_orchestration_state,
    read_orchestration_files,
    render_research_task_report,
    update_orchestration_state,
    utc_now_iso as orchestration_utc_now_iso,
    validate_orchestration_plan,
    write_orchestration_files,
    write_orchestration_plan,
)
from .planning import ResearchPlanStore
from .quick_evidence import (
    QUICK_EVIDENCE_FILE,
    QUICK_EVIDENCE_REPORT_FILE,
    build_quick_evidence,
    select_source_mode,
)
from .retrieval import NORMAL_STOP_REASONS, RetrievalController
from .resource_bundle import (
    OPTIONAL_RUN_ARTIFACTS,
    export_workspace_resource,
    inspect_resource_bundle,
    rebuild_research_brief,
    validate_resource_bundle,
)
from .sources import (
    EVENT_SEARCH,
    PAPER_SEARCH,
    EvidenceSourceRegistry,
    HostedOceanGraphSource,
    SearchRequest,
    build_packaged_fixture_source,
)
from .resource_schema import migrate_evidence_v2, validate_resource
from .skill_router import (
    check_skill_capabilities,
    load_skill_manifests,
    route_request,
    validate_route_result,
    write_route_result,
)
from .simple_mode import run_simple_mode, write_legacy_task_result
from .trend_report import (
    ANALYSIS_REF_FILE,
    PHASE_MAP_FILE,
    TREND_LAYERS_FILE,
    TREND_REPORT_FILE,
    build_trend_report,
)
from .workspace import WorkspaceStore


def print(*values: Any, sep: str = " ", end: str = "\n", file: Any = None, flush: bool = False) -> None:
    stream = file or sys.stdout
    text = sep.join(str(value) for value in values) + end
    try:
        stream.write(text)
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "utf-8"
        safe_text = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
        stream.write(safe_text)
    if flush:
        stream.flush()


@dataclass
class SearchRunResult:
    status: str
    evidence: Dict[str, Any]
    run_dir: Path
    exit_code: int


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except OceanGraphClientError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except requests.RequestException as exc:
        print(f"HTTP error: {exc}", file=sys.stderr)
        return 3
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 4
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 5


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="oceangraph",
        description="Command-line client for OceanGraph research workflows.",
    )
    parser.add_argument("--base-url", help="Override OCEANGRAPH_API_BASE_URL.")
    parser.add_argument("--api-key", help="Override OCEANGRAPH_API_KEY.")
    parser.add_argument("--source", help="Override OCEANGRAPH_SOURCE (default: hosted).")
    parser.add_argument(
        "--offline",
        action="store_true",
        default=None,
        help="Disable all runtime network access and use local-fixture by default.",
    )
    parser.add_argument("--runs-dir", help="Override OCEANGRAPH_RUNS_DIR.")
    parser.add_argument(
        "--workspaces-dir", help="Override OCEANGRAPH_WORKSPACES_DIR."
    )
    parser.add_argument("--timeout", type=int, help="Override OCEANGRAPH_TIMEOUT in seconds.")
    parser.add_argument("--llm-base-url", help="Override OCEANGRAPH_LLM_BASE_URL.")
    parser.add_argument("--llm-api-key", help="Override OCEANGRAPH_LLM_API_KEY.")
    parser.add_argument("--llm-model", help="Override OCEANGRAPH_LLM_MODEL.")
    parser.add_argument("--llm-timeout", type=int, help="Override OCEANGRAPH_LLM_TIMEOUT in seconds.")

    subparsers = parser.add_subparsers(dest="command_name")

    health = subparsers.add_parser("health", help="Check the OceanGraph API health endpoint.")
    health.set_defaults(func=cmd_health)

    config = subparsers.add_parser("config", help="Show local OceanGraph CLI configuration.")
    config.set_defaults(func=cmd_config)

    auth = subparsers.add_parser("auth", help="Inspect authenticated OceanGraph API access.")
    auth_subparsers = auth.add_subparsers(dest="auth_command")
    auth_status = auth_subparsers.add_parser("status", help="Validate the configured API token.")
    auth_status.set_defaults(func=cmd_auth_status)
    auth_usage = auth_subparsers.add_parser("usage", help="Show usage for the configured API token.")
    auth_usage.set_defaults(func=cmd_auth_usage)

    _add_search_parser(
        subparsers,
        "search-papers",
        "Search paper/wiki/section evidence.",
        cmd_search_papers,
    )
    _add_search_parser(
        subparsers,
        "search-events",
        "Search news/wiki event evidence.",
        cmd_search_events,
    )
    _add_search_parser(
        subparsers,
        "search-evidence",
        "Search both paper/wiki and news/wiki evidence.",
        cmd_search_evidence,
    )

    _add_search_parser(subparsers, "papers", "Alias for search-papers.", cmd_search_papers)
    _add_search_parser(subparsers, "events", "Alias for search-events.", cmd_search_events)
    _add_search_parser(subparsers, "evidence", "Alias for search-evidence.", cmd_search_evidence)
    _add_search_parser(subparsers, "search", "Alias for search-papers.", cmd_search_papers)
    _add_search_parser(subparsers, "news-search", "Alias for search-events.", cmd_search_events)
    _add_search_parser(subparsers, "search-all", "Alias for search-evidence.", cmd_search_evidence)

    run = subparsers.add_parser("run", help="Inspect saved OceanGraph runs.")
    run_subparsers = run.add_subparsers(dest="run_command")
    run_list = run_subparsers.add_parser("list", help="List saved runs.")
    run_list.set_defaults(func=cmd_run_list)
    run_show = run_subparsers.add_parser("show", help="Show a saved run summary.")
    run_show.add_argument("run_id")
    run_show.set_defaults(func=cmd_run_show)
    run_report = run_subparsers.add_parser("report", help="Regenerate summary.md for a saved run.")
    run_report.add_argument("run_id")
    run_report.set_defaults(func=cmd_run_report)

    workspace = subparsers.add_parser(
        "workspace", help="Create and continue persistent research workspaces."
    )
    workspace_subparsers = workspace.add_subparsers(dest="workspace_command")
    workspace_create = workspace_subparsers.add_parser(
        "create", help="Create a research workspace."
    )
    workspace_create.add_argument("--goal", required=True, help="Research goal or question.")
    workspace_create.add_argument(
        "--constraint",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Initial constraint; repeat for multiple values.",
    )
    workspace_create.add_argument(
        "--open-question",
        action="append",
        default=[],
        help="Initial open question; repeat for multiple questions.",
    )
    workspace_create.set_defaults(func=cmd_workspace_create)

    workspace_list = workspace_subparsers.add_parser(
        "list", help="List research workspaces."
    )
    workspace_list.set_defaults(func=cmd_workspace_list)

    workspace_show = workspace_subparsers.add_parser(
        "show", help="Show workspace state and evidence decisions."
    )
    workspace_show.add_argument("workspace_id")
    workspace_show.set_defaults(func=cmd_workspace_show)

    workspace_audit = workspace_subparsers.add_parser(
        "audit", help="Build a redacted execution audit from Workspace artifacts."
    )
    workspace_audit.add_argument("workspace_id")
    workspace_audit.set_defaults(func=cmd_workspace_audit)

    for status_action in ("pause", "resume"):
        status_parser = workspace_subparsers.add_parser(
            status_action, help=f"{status_action.title()} a research workspace."
        )
        status_parser.add_argument("workspace_id")
        status_parser.set_defaults(
            func=cmd_workspace_status, workspace_status_action=status_action
        )

    workspace_continue = workspace_subparsers.add_parser(
        "continue", help="Run a follow-up OceanGraph search in a workspace."
    )
    workspace_continue.add_argument("workspace_id")
    workspace_continue.add_argument(
        "--query", help="Follow-up query. Optional when --action-id is used."
    )
    workspace_continue.add_argument(
        "--action-id", help="Execute a query action from the workspace research plan."
    )
    workspace_continue.add_argument(
        "--mode",
        choices=("papers", "events", "evidence"),
        default="evidence",
        help="OceanGraph endpoint selection (default: evidence).",
    )
    workspace_continue.add_argument("--top-k", type=int)
    workspace_continue.add_argument("--time-range")
    workspace_continue.add_argument("--start-date")
    workspace_continue.add_argument("--end-date")
    workspace_continue.add_argument("--types")
    workspace_continue.add_argument("--branch", help="Continue an existing branch.")
    workspace_continue.add_argument("--new-branch", help="Create and continue a new branch.")
    workspace_continue.add_argument("--parent-run-id", help="Explicit parent run in this workspace.")
    workspace_continue.add_argument(
        "--constraint",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Update an inherited constraint for this branch.",
    )
    workspace_continue.add_argument(
        "--trigger", default="user_followup", help="Reason recorded for this run."
    )
    workspace_continue.set_defaults(func=cmd_workspace_continue)

    workspace_plan = workspace_subparsers.add_parser(
        "plan", help="Create, inspect, and edit a structured research plan."
    )
    workspace_plan_subparsers = workspace_plan.add_subparsers(
        dest="workspace_plan_command"
    )
    workspace_plan_create = workspace_plan_subparsers.add_parser(
        "create", help="Create a deterministic research plan."
    )
    workspace_plan_create.add_argument("workspace_id")
    workspace_plan_create.add_argument("--branch")
    workspace_plan_create.add_argument(
        "--depth",
        choices=("exploratory", "standard", "deep"),
    )
    workspace_plan_create.add_argument("--max-requests", type=int)
    workspace_plan_create.add_argument("--top-k", type=int)
    workspace_plan_create.add_argument("--skill-id")
    workspace_plan_create.add_argument(
        "--workflow-mode",
        "--workflow",
        dest="workflow_mode",
        choices=("flash", "standard", "full"),
    )
    workspace_plan_create.add_argument("--replace", action="store_true")
    workspace_plan_create.set_defaults(func=cmd_workspace_plan_create)

    workspace_plan_upgrade = workspace_plan_subparsers.add_parser(
        "upgrade", help="Upgrade a profile-driven plan without replacing its lineage."
    )
    workspace_plan_upgrade.add_argument("workspace_id")
    workspace_plan_upgrade.add_argument(
        "--workflow-mode",
        "--workflow",
        dest="workflow_mode",
        required=True,
        choices=("standard", "full"),
    )
    workspace_plan_upgrade.add_argument("--max-requests", type=int)
    workspace_plan_upgrade.set_defaults(func=cmd_workspace_plan_upgrade)

    workspace_plan_show = workspace_plan_subparsers.add_parser(
        "show", help="Render the current research plan."
    )
    workspace_plan_show.add_argument("workspace_id")
    workspace_plan_show.set_defaults(func=cmd_workspace_plan_show)

    workspace_plan_action = workspace_plan_subparsers.add_parser(
        "action", help="Add, edit, enable, or disable a query action."
    )
    workspace_plan_action_subparsers = workspace_plan_action.add_subparsers(
        dest="workspace_plan_action_command"
    )
    workspace_plan_action_add = workspace_plan_action_subparsers.add_parser(
        "add", help="Add a user-defined coverage cell and query action."
    )
    workspace_plan_action_add.add_argument("workspace_id")
    workspace_plan_action_add.add_argument("--purpose", required=True)
    workspace_plan_action_add.add_argument("--query", required=True)
    workspace_plan_action_add.add_argument(
        "--endpoint", choices=("papers", "events", "evidence"), default="papers"
    )
    workspace_plan_action_add.add_argument("--coverage-cell", required=True)
    workspace_plan_action_add.add_argument("--top-k", type=int)
    workspace_plan_action_add.add_argument("--depends-on", action="append")
    workspace_plan_action_add.set_defaults(func=cmd_workspace_plan_action_add)

    workspace_plan_action_edit = workspace_plan_action_subparsers.add_parser(
        "edit", help="Edit a planned query action."
    )
    workspace_plan_action_edit.add_argument("workspace_id")
    workspace_plan_action_edit.add_argument("action_id")
    workspace_plan_action_edit.add_argument("--purpose")
    workspace_plan_action_edit.add_argument("--query")
    workspace_plan_action_edit.add_argument(
        "--endpoint", choices=("papers", "events", "evidence")
    )
    workspace_plan_action_edit.add_argument("--top-k", type=int)
    workspace_plan_action_edit.add_argument("--depends-on", action="append")
    workspace_plan_action_edit.set_defaults(func=cmd_workspace_plan_action_edit)

    for action_name in ("enable", "disable"):
        workspace_plan_action_state = workspace_plan_action_subparsers.add_parser(
            action_name, help=f"{action_name.title()} a planned query action."
        )
        workspace_plan_action_state.add_argument("workspace_id")
        workspace_plan_action_state.add_argument("action_id")
        workspace_plan_action_state.set_defaults(
            func=cmd_workspace_plan_action_state,
            workspace_plan_action_state=action_name,
        )

    workspace_retrieve = workspace_subparsers.add_parser(
        "retrieve", help="Run and inspect checkpointed multi-round retrieval."
    )
    workspace_retrieve_subparsers = workspace_retrieve.add_subparsers(
        dest="workspace_retrieve_command"
    )
    workspace_retrieve_run = workspace_retrieve_subparsers.add_parser(
        "run", help="Execute planned actions until a deterministic stop condition."
    )
    workspace_retrieve_run.add_argument("workspace_id")
    workspace_retrieve_run.add_argument("--resume", action="store_true")
    workspace_retrieve_run.add_argument(
        "--max-actions",
        type=int,
        help="Optional action limit for this invocation.",
    )
    workspace_retrieve_run.add_argument("--max-no-gain-rounds", type=int)
    workspace_retrieve_run.add_argument("--min-new-documents", type=int)
    workspace_retrieve_run.set_defaults(func=cmd_workspace_retrieve_run)

    workspace_retrieve_status = workspace_retrieve_subparsers.add_parser(
        "status", help="Show retrieval checkpoint and coverage status."
    )
    workspace_retrieve_status.add_argument("workspace_id")
    workspace_retrieve_status.set_defaults(func=cmd_workspace_retrieve_status)

    workspace_retrieve_stop = workspace_retrieve_subparsers.add_parser(
        "stop", help="Request a running retrieval to stop after the current action."
    )
    workspace_retrieve_stop.add_argument("workspace_id")
    workspace_retrieve_stop.set_defaults(func=cmd_workspace_retrieve_stop)

    workspace_evidence = workspace_subparsers.add_parser(
        "evidence", help="Pin, reject, or annotate workspace evidence."
    )
    workspace_evidence_subparsers = workspace_evidence.add_subparsers(
        dest="workspace_evidence_command"
    )
    for action in ("pin", "reject", "annotate"):
        action_parser = workspace_evidence_subparsers.add_parser(action)
        action_parser.add_argument("workspace_id")
        action_parser.add_argument("evidence_id")
        action_parser.add_argument(
            "--note", required=action == "annotate", default=""
        )
        action_parser.set_defaults(func=cmd_workspace_evidence, evidence_action=action)

    workspace_document = workspace_subparsers.add_parser(
        "document", help="Attach and inspect user-provided full-text documents."
    )
    workspace_document_subparsers = workspace_document.add_subparsers(
        dest="workspace_document_command"
    )
    workspace_document_ingest = workspace_document_subparsers.add_parser(
        "ingest", help="Parse a local PDF, TEI/XML, or structured full-text JSON file."
    )
    workspace_document_ingest.add_argument("workspace_id")
    workspace_document_ingest.add_argument("--input", required=True)
    workspace_document_ingest.add_argument(
        "--format",
        dest="input_format",
        choices=("auto", "pdf", "tei", "json"),
        default="auto",
    )
    workspace_document_ingest.add_argument(
        "--evidence-id",
        help="Explicitly link the document to one existing Workspace evidence item.",
    )
    workspace_document_ingest.add_argument("--json", action="store_true")
    workspace_document_ingest.set_defaults(func=cmd_workspace_document_ingest)

    workspace_document_list = workspace_document_subparsers.add_parser(
        "list", help="List attached documents and their context scope."
    )
    workspace_document_list.add_argument("workspace_id")
    workspace_document_list.add_argument("--json", action="store_true")
    workspace_document_list.set_defaults(func=cmd_workspace_document_list)

    workspace_document_show = workspace_document_subparsers.add_parser(
        "show", help="Show one parsed Workspace document."
    )
    workspace_document_show.add_argument("workspace_id")
    workspace_document_show.add_argument("document_id")
    workspace_document_show.add_argument("--json", action="store_true")
    workspace_document_show.set_defaults(func=cmd_workspace_document_show)

    workspace_claim = workspace_subparsers.add_parser(
        "claim", help="Create, revise, link, and inspect Workspace Claims."
    )
    workspace_claim_subparsers = workspace_claim.add_subparsers(
        dest="workspace_claim_command"
    )
    workspace_claim_add = workspace_claim_subparsers.add_parser(
        "add", help="Add one source-grounded Claim from a JSON draft."
    )
    workspace_claim_add.add_argument("workspace_id")
    workspace_claim_add.add_argument("--input", required=True)
    workspace_claim_add.add_argument("--json", action="store_true")
    workspace_claim_add.set_defaults(func=cmd_workspace_claim_add)

    workspace_claim_import = workspace_claim_subparsers.add_parser(
        "import", help="Import a candidates array with per-item audit results."
    )
    workspace_claim_import.add_argument("workspace_id")
    workspace_claim_import.add_argument("--input", required=True)
    workspace_claim_import.add_argument(
        "--origin",
        choices=("structured_import", "model_extracted"),
        default="structured_import",
    )
    workspace_claim_import.add_argument("--json", action="store_true")
    workspace_claim_import.set_defaults(func=cmd_workspace_claim_import)

    workspace_claim_list = workspace_claim_subparsers.add_parser(
        "list", help="List the current revision of each Workspace Claim."
    )
    workspace_claim_list.add_argument("workspace_id")
    workspace_claim_list.add_argument("--json", action="store_true")
    workspace_claim_list.set_defaults(func=cmd_workspace_claim_list)

    workspace_claim_show = workspace_claim_subparsers.add_parser(
        "show", help="Show one Claim, its revision history, and evidence links."
    )
    workspace_claim_show.add_argument("workspace_id")
    workspace_claim_show.add_argument("claim_id")
    workspace_claim_show.add_argument("--json", action="store_true")
    workspace_claim_show.set_defaults(func=cmd_workspace_claim_show)

    workspace_claim_revise = workspace_claim_subparsers.add_parser(
        "revise", help="Append a Claim revision without overwriting history."
    )
    workspace_claim_revise.add_argument("workspace_id")
    workspace_claim_revise.add_argument("claim_id")
    workspace_claim_revise.add_argument("--input", required=True)
    workspace_claim_revise.add_argument("--expected-revision", type=int, required=True)
    workspace_claim_revise.add_argument("--json", action="store_true")
    workspace_claim_revise.set_defaults(func=cmd_workspace_claim_revise)

    workspace_claim_link = workspace_claim_subparsers.add_parser(
        "link", help="Add or revise one Claim-Evidence relation."
    )
    workspace_claim_link.add_argument("workspace_id")
    workspace_claim_link.add_argument("claim_id")
    workspace_claim_link.add_argument("--input", required=True)
    workspace_claim_link.add_argument("--json", action="store_true")
    workspace_claim_link.set_defaults(func=cmd_workspace_claim_link)

    workspace_graph = workspace_subparsers.add_parser(
        "graph", help="Build and query the Workspace research-derived graph."
    )
    workspace_graph_subparsers = workspace_graph.add_subparsers(
        dest="workspace_graph_command"
    )
    workspace_graph_build = workspace_graph_subparsers.add_parser(
        "build", help="Idempotently project current Claims and Evidence into the graph."
    )
    workspace_graph_build.add_argument("workspace_id")
    workspace_graph_build.add_argument("--json", action="store_true")
    workspace_graph_build.set_defaults(func=cmd_workspace_graph_build)

    for command_name, target, help_text in (
        ("node-add", "node", "Add or revise one curated graph node from JSON."),
        ("edge-add", "edge", "Add or revise one curated graph edge from JSON."),
    ):
        command = workspace_graph_subparsers.add_parser(command_name, help=help_text)
        command.add_argument("workspace_id")
        command.add_argument("--input", required=True)
        command.add_argument("--json", action="store_true")
        command.set_defaults(func=cmd_workspace_graph_add, graph_target=target)

    workspace_graph_retire = workspace_graph_subparsers.add_parser(
        "node-retire", help="Append an inactive revision for one graph node."
    )
    workspace_graph_retire.add_argument("workspace_id")
    workspace_graph_retire.add_argument("node_id")
    workspace_graph_retire.add_argument("--json", action="store_true")
    workspace_graph_retire.set_defaults(func=cmd_workspace_graph_retire)

    workspace_graph_check = workspace_graph_subparsers.add_parser(
        "check", help="Validate graph revision chains and active edge endpoints."
    )
    workspace_graph_check.add_argument("workspace_id")
    workspace_graph_check.add_argument("--json", action="store_true")
    workspace_graph_check.set_defaults(func=cmd_workspace_graph_check)

    workspace_graph_neighbors = workspace_graph_subparsers.add_parser(
        "neighbors", help="List one node's provenance-preserving neighborhood."
    )
    workspace_graph_neighbors.add_argument("workspace_id")
    workspace_graph_neighbors.add_argument("node_id")
    workspace_graph_neighbors.add_argument("--direction", choices=("any", "in", "out"), default="any")
    workspace_graph_neighbors.add_argument("--origin", action="append", default=[])
    workspace_graph_neighbors.add_argument("--include-inferred", action="store_true")
    workspace_graph_neighbors.add_argument("--json", action="store_true")
    workspace_graph_neighbors.set_defaults(func=cmd_workspace_graph_neighbors)

    workspace_graph_path = workspace_graph_subparsers.add_parser(
        "path", help="Find the shortest bounded path between two graph nodes."
    )
    workspace_graph_path.add_argument("workspace_id")
    workspace_graph_path.add_argument("source_node_id")
    workspace_graph_path.add_argument("target_node_id")
    workspace_graph_path.add_argument("--max-hops", type=int, default=4)
    workspace_graph_path.add_argument("--direction", choices=("out", "any"), default="out")
    workspace_graph_path.add_argument("--origin", action="append", default=[])
    workspace_graph_path.add_argument("--include-inferred", action="store_true")
    workspace_graph_path.add_argument("--json", action="store_true")
    workspace_graph_path.set_defaults(func=cmd_workspace_graph_path)

    workspace_graph_subgraph = workspace_graph_subparsers.add_parser(
        "subgraph", help="Return a bounded subgraph around one or more seeds."
    )
    workspace_graph_subgraph.add_argument("workspace_id")
    workspace_graph_subgraph.add_argument("seed", nargs="+")
    workspace_graph_subgraph.add_argument("--max-hops", type=int, default=1)
    workspace_graph_subgraph.add_argument("--origin", action="append", default=[])
    workspace_graph_subgraph.add_argument("--node-type", action="append", default=[])
    workspace_graph_subgraph.add_argument("--include-inferred", action="store_true")
    workspace_graph_subgraph.add_argument("--json", action="store_true")
    workspace_graph_subgraph.set_defaults(func=cmd_workspace_graph_subgraph)

    workspace_graph_evidence = workspace_graph_subparsers.add_parser(
        "evidence-for", help="Show Evidence and relations adjacent to one Claim."
    )
    workspace_graph_evidence.add_argument("workspace_id")
    workspace_graph_evidence.add_argument("claim_id")
    workspace_graph_evidence.add_argument("--include-inferred", action="store_true")
    workspace_graph_evidence.add_argument("--json", action="store_true")
    workspace_graph_evidence.set_defaults(func=cmd_workspace_graph_evidence)

    workspace_export = workspace_subparsers.add_parser(
        "export", help="Export workspace state as a standalone JSON snapshot."
    )
    workspace_export.add_argument("workspace_id")
    workspace_export.add_argument("--output", required=True)
    workspace_export.set_defaults(func=cmd_workspace_export)

    resource = subparsers.add_parser(
        "resource",
        help="Validate or migrate versioned OceanGraph research resources.",
    )
    resource_subparsers = resource.add_subparsers(dest="resource_command")
    resource_validate = resource_subparsers.add_parser(
        "validate",
        help="Validate a Research Resource JSON file or self-contained resource directory.",
    )
    resource_validate.add_argument("path", help="Path to a resource directory or JSON file.")
    resource_validate.set_defaults(func=cmd_resource_validate)
    resource_export = resource_subparsers.add_parser(
        "export",
        help="Export a Workspace branch as a self-contained resource directory.",
    )
    resource_export.add_argument("workspace_id")
    resource_export.add_argument("--branch")
    resource_export.add_argument("--output", required=True)
    resource_export.add_argument(
        "--exclude-run-artifact",
        action="append",
        default=[],
        choices=tuple(sorted(OPTIONAL_RUN_ARTIFACTS)),
        help="Omit an optional run artifact category; repeat as needed.",
    )
    resource_export.set_defaults(func=cmd_resource_export)
    resource_inspect = resource_subparsers.add_parser(
        "inspect", help="Inspect a validated self-contained resource directory."
    )
    resource_inspect.add_argument("path")
    resource_inspect.set_defaults(func=cmd_resource_inspect)
    resource_brief = resource_subparsers.add_parser(
        "rebuild-brief",
        help="Rebuild the deterministic Markdown brief from a resource directory.",
    )
    resource_brief.add_argument("path")
    resource_brief.add_argument("--output", required=True)
    resource_brief.set_defaults(func=cmd_resource_rebuild_brief)
    resource_migrate = resource_subparsers.add_parser(
        "migrate-evidence",
        help="Convert an OceanGraph evidence v2 JSON file into Research Resource v1.",
    )
    resource_migrate.add_argument("path", help="Path to evidence.json using schema v2.0.")
    resource_migrate.add_argument("--question", required=True, help="Research question for the resource.")
    resource_migrate.add_argument("--source-run-id", default="", help="Optional source run identifier.")
    resource_migrate.add_argument("--resource-id", help="Optional RES-* identifier.")
    resource_migrate.add_argument("--output", required=True, help="New JSON file to create.")
    resource_migrate.set_defaults(func=cmd_resource_migrate_evidence)

    catalog = subparsers.add_parser(
        "catalog", help="Inspect and query the packaged ocean observation dataset catalog."
    )
    catalog_subparsers = catalog.add_subparsers(dest="catalog_command")
    catalog_list = catalog_subparsers.add_parser(
        "list", help="List verified dataset catalog entries."
    )
    catalog_list.add_argument("--catalog", help="Optional catalog JSON path.")
    catalog_list.add_argument("--json", action="store_true")
    catalog_list.set_defaults(func=cmd_catalog_list)
    catalog_show = catalog_subparsers.add_parser(
        "show", help="Show one verified dataset catalog entry."
    )
    catalog_show.add_argument("dataset_id")
    catalog_show.add_argument("--catalog", help="Optional catalog JSON path.")
    catalog_show.add_argument("--json", action="store_true")
    catalog_show.set_defaults(func=cmd_catalog_show)
    catalog_query = catalog_subparsers.add_parser(
        "query", help="Filter datasets by variable, coverage, type, and availability."
    )
    catalog_query.add_argument("--catalog", help="Optional catalog JSON path.")
    catalog_query.add_argument("--variable")
    catalog_query.add_argument("--start-date")
    catalog_query.add_argument("--end-date")
    catalog_query.add_argument("--min-depth-m", type=float)
    catalog_query.add_argument("--max-depth-m", type=float)
    catalog_query.add_argument("--dataset-type", choices=tuple(sorted(DATASET_TYPES)))
    catalog_query.add_argument(
        "--availability", choices=tuple(sorted(AVAILABILITY_STATES))
    )
    catalog_query.add_argument("--region", choices=tuple(sorted(REGIONS)))
    catalog_query.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
    )
    catalog_query.add_argument("--include-excluded", action="store_true")
    catalog_query.add_argument("--json", action="store_true")
    catalog_query.set_defaults(func=cmd_catalog_query)
    catalog_check = catalog_subparsers.add_parser(
        "check", help="Validate the packaged or supplied dataset catalog."
    )
    catalog_check.add_argument("--catalog", help="Optional catalog JSON path.")
    catalog_check.add_argument("--json", action="store_true")
    catalog_check.set_defaults(func=cmd_catalog_check)
    catalog_dictionary = catalog_subparsers.add_parser(
        "dictionary", help="Render the human-readable dataset data dictionary."
    )
    catalog_dictionary.add_argument("--catalog", help="Optional catalog JSON path.")
    catalog_dictionary.set_defaults(func=cmd_catalog_dictionary)

    dataset_match = subparsers.add_parser(
        "dataset-match",
        help="Match a structured Claim to catalog variables and datasets.",
    )
    dataset_match.add_argument("--claim", required=True, help="Claim revision JSON path.")
    dataset_match.add_argument("--catalog", help="Optional catalog JSON path.")
    dataset_match.add_argument("--output", help="Create a new dataset-match JSON file.")
    dataset_match.add_argument("--json", action="store_true")
    dataset_match.set_defaults(func=cmd_dataset_match)

    analysis = subparsers.add_parser(
        "analysis", help="Create, approve, and execute deterministic local analysis plans."
    )
    analysis_subparsers = analysis.add_subparsers(dest="analysis_command")
    analysis_plan = analysis_subparsers.add_parser(
        "plan", help="Create or approve an AnalysisPlan."
    )
    analysis_plan_subparsers = analysis_plan.add_subparsers(dest="analysis_plan_command")
    analysis_plan_create = analysis_plan_subparsers.add_parser(
        "create", help="Create a draft AnalysisPlan from a normalized local query result."
    )
    analysis_plan_create.add_argument("--input", required=True)
    analysis_plan_create.add_argument("--dataset-match")
    analysis_plan_create.add_argument("--variable", required=True)
    analysis_plan_create.add_argument(
        "--operation",
        action="append",
        required=True,
        choices=("summary", "temporal-mean", "anomaly", "linear-trend"),
    )
    analysis_plan_create.add_argument("--group-by", choices=("day", "month"), default="day")
    analysis_plan_create.add_argument(
        "--baseline", choices=("full-input-mean", "date-range")
    )
    analysis_plan_create.add_argument("--baseline-start-date")
    analysis_plan_create.add_argument("--baseline-end-date")
    analysis_plan_create.add_argument("--target-units")
    analysis_plan_create.add_argument("--min-records", type=int, default=1)
    analysis_plan_create.add_argument("--min-time-points", type=int, default=2)
    analysis_plan_create.add_argument(
        "--min-coverage-fraction", type=float, default=0.0
    )
    analysis_plan_create.add_argument("--output", required=True)
    analysis_plan_create.add_argument("--json", action="store_true")
    analysis_plan_create.set_defaults(func=cmd_analysis_plan_create)
    analysis_plan_approve = analysis_plan_subparsers.add_parser(
        "approve", help="Approve an unchanged draft AnalysisPlan into a new file."
    )
    analysis_plan_approve.add_argument("--plan", required=True)
    analysis_plan_approve.add_argument("--output", required=True)
    analysis_plan_approve.add_argument("--json", action="store_true")
    analysis_plan_approve.set_defaults(func=cmd_analysis_plan_approve)
    analysis_run = analysis_subparsers.add_parser(
        "run", help="Execute one approved AnalysisPlan into a new run directory."
    )
    analysis_run.add_argument("--plan", required=True)
    analysis_run.add_argument("--output-dir", required=True)
    analysis_run.add_argument("--json", action="store_true")
    analysis_run.set_defaults(func=cmd_analysis_run)

    argo = subparsers.add_parser(
        "argo", help="Inspect and query a local Argo profile NetCDF file."
    )
    argo_subparsers = argo.add_subparsers(dest="argo_command")
    argo_inspect = argo_subparsers.add_parser(
        "inspect", help="Inspect dimensions, variables, and coverage without network access."
    )
    argo_inspect.add_argument("path", help="Local Argo profile NetCDF file.")
    argo_inspect.add_argument("--json", action="store_true")
    argo_inspect.set_defaults(func=cmd_argo_inspect)
    argo_query = argo_subparsers.add_parser(
        "query", help="Filter local Argo profiles and emit normalized observations."
    )
    argo_query.add_argument("path", help="Local Argo profile NetCDF file.")
    argo_query.add_argument(
        "--variable",
        action="append",
        required=True,
        help="temperature, salinity, or pressure; repeat to request multiple variables.",
    )
    argo_query.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        help="Bounding box in -180..180; WEST > EAST crosses the date line.",
    )
    argo_query.add_argument("--start-date", help="Inclusive UTC date, YYYY-MM-DD.")
    argo_query.add_argument("--end-date", help="Inclusive UTC date, YYYY-MM-DD.")
    argo_query.add_argument("--min-depth-m", type=float)
    argo_query.add_argument("--max-depth-m", type=float)
    argo_query.add_argument(
        "--qc",
        action="append",
        help="Accepted one-character Argo QC flag; repeat as needed (default: 1 and 2).",
    )
    argo_query.add_argument("--output", help="Create a new JSON result file.")
    argo_query.add_argument("--json", action="store_true")
    argo_query.set_defaults(func=cmd_argo_query)

    grid = subparsers.add_parser(
        "grid", help="Inspect and query a local regular-grid NetCDF file."
    )
    grid_subparsers = grid.add_subparsers(dest="grid_command")
    grid_inspect = grid_subparsers.add_parser(
        "inspect", help="Inspect grid coordinates and product variables without network access."
    )
    grid_inspect.add_argument("path", help="Local regular-grid NetCDF file.")
    grid_inspect.add_argument("--json", action="store_true")
    grid_inspect.set_defaults(func=cmd_grid_inspect)
    grid_query = grid_subparsers.add_parser(
        "query", help="Subset a local grid and emit normalized cell records."
    )
    grid_query.add_argument("path", help="Local regular-grid NetCDF file.")
    grid_query.add_argument(
        "--variable",
        action="append",
        required=True,
        help="sst, ssta, hotspot, or dhw; repeat to request multiple variables.",
    )
    grid_query.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        help="Bounding box in -180..180; WEST > EAST crosses the date line.",
    )
    grid_query.add_argument("--start-date", help="Inclusive UTC date, YYYY-MM-DD.")
    grid_query.add_argument("--end-date", help="Inclusive UTC date, YYYY-MM-DD.")
    grid_query.add_argument(
        "--aggregation", choices=("summary", "none"), default="summary"
    )
    grid_query.add_argument("--output", help="Create a new JSON result file.")
    grid_query.add_argument("--json", action="store_true")
    grid_query.set_defaults(func=cmd_grid_query)

    skill = subparsers.add_parser(
        "skill", help="List, inspect, route, and check task-oriented Agent Skills."
    )
    skill_subparsers = skill.add_subparsers(dest="skill_command")
    skill_list = skill_subparsers.add_parser(
        "list", help="List packaged OceanGraph Agent Skill manifests."
    )
    skill_list.add_argument("--json", action="store_true")
    skill_list.set_defaults(func=cmd_skill_list)
    skill_show = skill_subparsers.add_parser(
        "show", help="Show one packaged Agent Skill manifest."
    )
    skill_show.add_argument("skill_id")
    skill_show.set_defaults(func=cmd_skill_show)
    skill_route = skill_subparsers.add_parser(
        "route", help="Deterministically route a research request."
    )
    skill_route.add_argument("--request", required=True)
    skill_route.add_argument("--workspace-id")
    skill_route.add_argument(
        "--workflow-mode",
        choices=("standard", "flash", "full"),
        default="standard",
    )
    skill_route.add_argument("--max-requests", type=int)
    skill_route.add_argument("--output")
    skill_route.add_argument("--json", action="store_true")
    skill_route.set_defaults(func=cmd_skill_route)
    skill_check = skill_subparsers.add_parser(
        "check", help="Check local configuration against one Skill manifest."
    )
    skill_check.add_argument("skill_id")
    skill_check.add_argument("--json", action="store_true")
    skill_check.set_defaults(func=cmd_skill_check)
    skill_run = skill_subparsers.add_parser(
        "run", help="Run an available task-oriented Agent Skill."
    )
    skill_run.add_argument("skill_id")
    skill_run_input = skill_run.add_mutually_exclusive_group()
    skill_run_input.add_argument("--query")
    skill_run_input.add_argument("--run-id")
    skill_run.add_argument(
        "--source-preference",
        choices=("auto", "papers", "events", "combined"),
    )
    skill_run.add_argument("--top-k", type=int)
    skill_run.add_argument("--time-range")
    skill_run.add_argument("--start-date")
    skill_run.add_argument("--end-date")
    skill_run.add_argument("--region")
    skill_run.add_argument("--types")
    skill_run.add_argument("--workspace-id")
    skill_run.add_argument("--claim")
    skill_run.add_argument("--claim-id")
    skill_run.add_argument("--idea")
    skill_run.add_argument("--goal")
    skill_run.add_argument(
        "--card-id",
        help="Optional Hypothesis Card ID for ocean-observation-planner.",
    )
    skill_run.add_argument("--hypothesis-count", type=int, default=3)
    skill_run.add_argument(
        "--dimension-config",
        help="Optional Research Gap Map dimension-config JSON.",
    )
    skill_run.add_argument(
        "--workflow-mode",
        choices=("flash", "standard", "full"),
        default="standard",
    )
    skill_run.add_argument("--max-requests", type=int)
    skill_run.add_argument("--branch")
    skill_run.add_argument("--event-name")
    skill_run.add_argument("--alias", action="append", default=[])
    skill_run.add_argument(
        "--review-version",
        choices=("1.0", "1.1"),
        help="Literature-review artifact contract (default: 1.1).",
    )
    skill_run.add_argument(
        "--analysis-artifact",
        help="Validated external trend-analysis JSON for ocean-trend-report.",
    )
    skill_run.add_argument(
        "--dataset-match", help="Dataset Match JSON for ocean-data-validation."
    )
    skill_run.add_argument(
        "--analysis-plan", help="Approved AnalysisPlan JSON for ocean-data-validation."
    )
    skill_run.add_argument(
        "--analysis-result", help="Analysis Result JSON for ocean-data-validation."
    )
    skill_run.add_argument(
        "--output-dir", help="New output directory for ocean-data-validation."
    )
    skill_run.set_defaults(func=cmd_skill_run)

    ask = subparsers.add_parser(
        "ask", help="Plan or execute one bounded OceanGraph research task."
    )
    ask.add_argument("request", help="Natural-language ocean research request.")
    ask.add_argument("--workspace-id", help="Resume or attach to an existing Workspace.")
    ask.add_argument("--new-topic", action="store_true", help="Create an isolated Workspace for a new topic; do not reuse the previous topic's evidence.")
    ask.add_argument(
        "--workflow-mode",
        choices=("auto", "flash", "standard", "full"),
        default="auto",
    )
    ask.add_argument("--max-requests", type=int)
    ask.add_argument(
        "--plan-only",
        action="store_true",
        help="Create and validate the orchestration plan without API calls.",
    )
    ask.add_argument(
        "--resume",
        action="store_true",
        help="Continue the saved orchestration in --workspace-id.",
    )
    ask.add_argument(
        "--input",
        action="append",
        default=[],
        help="Attach a local document, JSON artifact, Resource, or NetCDF input; repeat as needed.",
    )
    ask.add_argument(
        "--approve",
        help="Approve and resume one pending simple-mode checkpoint by its exact ID.",
    )
    ask.add_argument("--analysis-artifact", help="Optional trend-analysis JSON.")
    ask.add_argument("--output", help="Write a new plan-only JSON file.")
    ask.add_argument("--json", action="store_true")
    ask.set_defaults(func=cmd_ask)

    session = subparsers.add_parser("session", help="Open or resume a named research conversation.")
    session.add_argument("name", help="Session name, for example coral-bleaching or 珊瑚白化.")
    session.add_argument("question", nargs="?", help="Optional one-shot question; omit to enter the interactive session.")
    session.add_argument("--workspace-id", help="Attach a new Session to an existing Workspace.")
    session.add_argument("--workflow-mode", choices=("auto", "flash", "standard", "full"), default=None)
    session.add_argument("--max-requests", type=int, help="Per-question search ceiling, saved for this Session.")
    session.add_argument("--json", action="store_true", help="Structured output for a one-shot question.")
    session.add_argument("--delete", action="store_true", help="Move this Session to local trash; keep its research Workspace.")
    session.add_argument("--yes", action="store_true", help="Confirm --delete without an interactive prompt.")
    session.set_defaults(func=cmd_session)

    web = subparsers.add_parser(
        "web", help="Open the local OceanGraph Research Workbench."
    )
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8765)
    web.add_argument(
        "--no-browser", action="store_true", help="Do not open a browser automatically."
    )
    web.add_argument(
        "--allow-remote",
        action="store_true",
        help="Allow binding to a non-loopback address.",
    )
    web.set_defaults(func=cmd_web)

    evaluate = subparsers.add_parser(
        "evaluate", help="Evaluate frozen OceanGraph benchmark prediction packages."
    )
    evaluate_subparsers = evaluate.add_subparsers(dest="evaluate_command")
    evaluate_benchmark_parser = evaluate_subparsers.add_parser(
        "benchmark", help="Run deterministic benchmark metrics without API or model calls."
    )
    evaluate_benchmark_parser.add_argument("--tasks", required=True, help="Benchmark task manifest JSON.")
    evaluate_benchmark_parser.add_argument("--references", required=True, help="Separate gold/reference set JSON.")
    evaluate_benchmark_parser.add_argument("--predictions", required=True, help="Normalized prediction package JSON.")
    evaluate_benchmark_parser.add_argument("--output-dir", required=True, help="New directory for evaluation artifacts.")
    evaluate_benchmark_parser.set_defaults(func=cmd_evaluate_benchmark)

    report = subparsers.add_parser("report", help="Generate reports from saved run artifacts or a new query.")
    report_subparsers = report.add_subparsers(dest="report_type")
    for report_type in ("literature", "event", "concept", "paper-news", "trend"):
        report_command = report_subparsers.add_parser(
            report_type,
            help=f"Generate a {report_type} report from a saved run or a new query.",
        )
        if report_type in {"concept", "trend"}:
            report_command.set_defaults(run_id=None)
            report_command.add_argument(
                "--query",
                required=True,
                help=(
                    "Concept to search and explain. A saved run id is not accepted."
                    if report_type == "concept"
                    else "Trend question to investigate. A saved run id is not accepted."
                ),
            )
        else:
            report_command.add_argument("run_id", nargs="?", help="Saved run id. If omitted, use --query.")
            report_command.add_argument("--query", help="Run the matching search first, then generate the report.")
        report_command.add_argument("--top-k", type=int, default=5, help="Number of requested results when using --query.")
        report_command.add_argument("--time-range", help="Optional user intent, for example: week, month, year.")
        report_command.add_argument("--start-date", help="Optional start date intent, for example: 2026-01-01.")
        report_command.add_argument("--end-date", help="Optional end date intent, for example: 2026-03-31.")
        report_command.add_argument("--types", help="Optional comma-separated evidence type intent.")
        report_command.add_argument(
            "--llm-max-items",
            type=int,
            default=12,
            help="Maximum paper evidence items packed for LLM synthesis when available.",
        )
        report_command.set_defaults(func=cmd_report)

    return parser


def _add_search_parser(
    subparsers: argparse._SubParsersAction,
    name: str,
    help_text: str,
    func: Callable[[argparse.Namespace], int],
) -> None:
    command = subparsers.add_parser(name, help=help_text)
    command.add_argument("--query", required=True, help="Search query.")
    command.add_argument("--top-k", type=int, default=5, help="Number of requested results.")
    command.add_argument("--time-range", help="Optional user intent, for example: week, month, year.")
    command.add_argument("--start-date", help="Optional start date intent, for example: 2026-01-01.")
    command.add_argument("--end-date", help="Optional end date intent, for example: 2026-03-31.")
    command.add_argument("--types", help="Optional comma-separated evidence type intent.")
    command.set_defaults(func=func)


def _config_from_args(args: argparse.Namespace):
    # Preserve the complete configuration snapshot when reusing the Session runner.
    from .config import OceanGraphConfig
    runtime_config = getattr(args, "_runtime_config", None)
    if isinstance(runtime_config, OceanGraphConfig):
        return runtime_config
    return load_config(
        api_base_url=args.base_url,
        api_key=args.api_key,
        evidence_source=args.source,
        offline=args.offline,
        runs_dir=args.runs_dir,
        workspaces_dir=args.workspaces_dir,
        timeout=args.timeout,
        llm_base_url=args.llm_base_url,
        llm_api_key=args.llm_api_key,
        llm_model=args.llm_model,
        llm_timeout=args.llm_timeout,
    )


def cmd_health(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    evidence_source = _selected_evidence_source(config)
    result = evidence_source.health()
    if (
        evidence_source.name == "hosted"
        and result.error is not None
        and result.error.code in {"timeout", "connection_error", "request_error"}
    ):
        print(f"HTTP error: {result.error.message}", file=sys.stderr)
        return 3
    status = "ok" if result.ok else f"error ({result.http_status or 'unavailable'})"
    if evidence_source.name == "hosted":
        print(f"OceanGraph API: {status}")
        print(f"Base URL: {config.api_base_url}")
        print(f"Authenticated endpoints: {'token configured' if config.has_api_key else 'token missing'}")
    else:
        print(f"Evidence source: {evidence_source.name}")
        print(f"Source health: {status}")
    return 0 if result.ok else 1


def cmd_config(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    registry = _build_source_registry(config)
    print(f"OCEANGRAPH_API_BASE_URL: {config.api_base_url}")
    print(f"OCEANGRAPH_API_KEY configured: {'yes' if config.has_api_key else 'no'}")
    print(f"OCEANGRAPH_API_KEY masked: {config.masked_api_key or '(empty)'}")
    print(f"OCEANGRAPH_SOURCE: {config.evidence_source}")
    print(f"OCEANGRAPH_NETWORK_POLICY: {config.network_policy}")
    print(f"OCEANGRAPH_AVAILABLE_SOURCES: {', '.join(registry.names())}")
    for name, capabilities in registry.capabilities().items():
        search_kinds = ",".join(capabilities.search_kinds) or "none"
        print(
            f"OCEANGRAPH_SOURCE_CAPABILITIES[{name}]: "
            f"search={search_kinds}; fetch={'yes' if capabilities.fetch_by_id else 'no'}; "
            f"local={'yes' if capabilities.local else 'no'}"
        )
    print(f"OCEANGRAPH_RUNS_DIR: {config.runs_dir}")
    print(f"OCEANGRAPH_WORKSPACES_DIR: {config.workspaces_dir}")
    print(f"OCEANGRAPH_TIMEOUT: {config.timeout}")
    print(f"OCEANGRAPH_LLM_BASE_URL: {config.llm_base_url}")
    print(f"OCEANGRAPH_LLM_API_KEY configured: {'yes' if config.has_llm_api_key else 'no'}")
    print(f"OCEANGRAPH_LLM_API_KEY masked: {config.masked_llm_api_key or '(empty)'}")
    print(f"OCEANGRAPH_LLM_MODEL: {config.llm_model}")
    print(f"OCEANGRAPH_LLM_CONFIGURATION: {'complete' if not config.missing_llm_settings else 'incomplete'}")
    if config.missing_llm_settings:
        print("OCEANGRAPH_LLM_MISSING_SETTINGS: " + ", ".join(config.missing_llm_settings))
    print(f"OCEANGRAPH_LLM_TIMEOUT: {config.llm_timeout}")
    print(f"OCEANGRAPH_LLM_RESPONSE_FORMAT: {config.llm_response_format}")
    print(f"OCEANGRAPH_LLM_THINKING: {config.llm_thinking}")
    print(f"OCEANGRAPH_SESSION_SUMMARY: {config.session_summary}")
    print(f"OCEANGRAPH_SESSION_SUMMARY_RETRIES: {config.session_summary_retries}")
    return 0


def cmd_auth_status(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    response = OceanGraphClient(config).auth_status()
    print(f"Auth status: {'ok' if 200 <= response.status_code < 300 else 'error'}")
    print(f"HTTP status: {response.status_code}")
    _print_compact_json(response.data)
    return 0 if 200 <= response.status_code < 300 else 1


def cmd_auth_usage(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    response = OceanGraphClient(config).auth_usage()
    print(f"Usage status: {'ok' if 200 <= response.status_code < 300 else 'error'}")
    print(f"HTTP status: {response.status_code}")
    _print_compact_json(response.data)
    return 0 if 200 <= response.status_code < 300 else 1


def cmd_search_papers(args: argparse.Namespace) -> int:
    result = _execute_single_search(
        args,
        command="search-papers",
        endpoint="/v1/search",
        source=PAPER_SOURCE,
        search_kind=PAPER_SEARCH,
    )
    _print_search_result(result.status, result.evidence, result.run_dir)
    return result.exit_code


def cmd_search_events(args: argparse.Namespace) -> int:
    result = _execute_single_search(
        args,
        command="search-events",
        endpoint="/v1/search/news",
        source=NEWS_SOURCE,
        search_kind=EVENT_SEARCH,
    )
    _print_search_result(result.status, result.evidence, result.run_dir)
    return result.exit_code


def cmd_search_evidence(args: argparse.Namespace) -> int:
    result = _execute_combined_search(args)
    _print_search_result(result.status, result.evidence, result.run_dir)
    return result.exit_code


def _execute_combined_search(args: argparse.Namespace, *, command: str = "search-evidence") -> SearchRunResult:
    config = _config_from_args(args)
    evidence_source = _selected_evidence_source(config)
    _validate_source_credentials(config, evidence_source)
    started = time.perf_counter()
    response_data: Dict[str, Any] = {}
    http_status: Dict[str, Any] = {}
    errors_by_source: Dict[str, str] = {}
    source_errors: Dict[str, Any] = {}
    durations_by_source: Dict[str, float] = {}
    source_provenance: Dict[str, Any] = {}
    provider_request_ids: Dict[str, Optional[str]] = {}
    evidence_sets: List[Dict[str, Any]] = []
    extra_body = _search_extra_body(args)
    searches = (
        (
            PAPER_SOURCE,
            PAPER_SEARCH,
        ),
        (
            NEWS_SOURCE,
            EVENT_SEARCH,
        ),
    )
    for source, search_kind in searches:
        source_started = time.perf_counter()
        result = evidence_source.search(
            SearchRequest(
                query=args.query,
                kind=search_kind,
                top_k=args.top_k,
                filters=extra_body,
            )
        )
        response_data[source] = result.raw_response
        http_status[source] = result.http_status
        source_provenance[source] = result.provenance
        provider_request_ids[source] = result.provider_request_id
        if result.ok:
            evidence_sets.append(result.evidence)
        else:
            errors_by_source[source] = (
                result.error.message if result.error else "Evidence source error"
            )
            if result.error:
                source_errors[source] = {
                    "code": result.error.code,
                    "message": result.error.message,
                    "retryable": result.error.retryable,
                    "details": dict(result.error.details),
                }
        durations_by_source[source] = round(time.perf_counter() - source_started, 3)

    successful_sources = len(searches) - len(errors_by_source)
    if successful_sources == len(searches):
        status = "success"
    elif successful_sources:
        status = "partial"
    else:
        status = "error"
    error = "; ".join(
        f"{source}: {message}" for source, message in errors_by_source.items()
    )
    evidence = merge_evidence(*evidence_sets)
    duration = time.perf_counter() - started

    run_dir = save_run_artifacts(
        runs_dir=config.runs_dir,
        command=command,
        query=args.query,
        source="combined",
        endpoint="/v1/search + /v1/search/news",
        base_url=_source_location(config, evidence_source),
        request_body=_search_request_body(args),
        response=response_data,
        evidence=evidence,
        duration_seconds=duration,
        status=status,
        http_status=http_status,
        error=error,
        errors_by_source=errors_by_source,
        source_errors=source_errors,
        durations_by_source=durations_by_source,
        source_provenance=source_provenance,
        provider_request_ids=provider_request_ids,
        network_policy=config.network_policy,
        workspace_context=getattr(args, "workspace_context", None),
        invocation=_invocation_from_args(args, command),
    )
    return SearchRunResult(
        status=status,
        evidence=evidence,
        run_dir=run_dir,
        exit_code=0 if status == "success" else 1,
    )


def _execute_single_search(
    args: argparse.Namespace,
    *,
    command: str,
    endpoint: str,
    source: str,
    search_kind: str,
) -> SearchRunResult:
    config = _config_from_args(args)
    evidence_source = _selected_evidence_source(config)
    _validate_source_credentials(config, evidence_source)
    started = time.perf_counter()
    request_body = _search_request_body(args)
    extra_body = _search_extra_body(args)
    result = evidence_source.search(
        SearchRequest(
            query=args.query,
            kind=search_kind,
            top_k=args.top_k,
            filters=extra_body,
        )
    )
    response_data = result.raw_response
    http_status = result.http_status
    status = "success" if result.ok else "error"
    error = result.error.message if result.error else ""
    duration = time.perf_counter() - started
    evidence = result.evidence
    run_dir = save_run_artifacts(
        runs_dir=config.runs_dir,
        command=command,
        query=args.query,
        source=source,
        endpoint=endpoint,
        base_url=_source_location(config, evidence_source),
        request_body=request_body,
        response=response_data,
        evidence=evidence,
        duration_seconds=duration,
        status=status,
        http_status=http_status,
        error=error,
        source_errors={
            source: {
                "code": result.error.code,
                "message": result.error.message,
                "retryable": result.error.retryable,
                "details": dict(result.error.details),
            }
        }
        if result.error
        else {},
        source_provenance={source: result.provenance},
        provider_request_ids={source: result.provider_request_id},
        network_policy=config.network_policy,
        workspace_context=getattr(args, "workspace_context", None),
        invocation=_invocation_from_args(args, command),
    )
    return SearchRunResult(
        status=status,
        evidence=evidence,
        run_dir=run_dir,
        exit_code=0 if status == "success" else 1,
    )


def _build_source_registry(config) -> EvidenceSourceRegistry:
    registry = EvidenceSourceRegistry()
    registry.register(build_packaged_fixture_source())
    if config.allows_network:
        registry.register(HostedOceanGraphSource(OceanGraphClient(config)))
    return registry


def _selected_evidence_source(config):
    return _build_source_registry(config).get(config.evidence_source)


def _source_location(config, evidence_source) -> str:
    if evidence_source.capabilities().local:
        return f"local://{evidence_source.name}"
    return config.api_base_url


def _validate_source_credentials(config, evidence_source) -> None:
    capabilities = evidence_source.capabilities()
    if capabilities.requires_api_key and not config.has_api_key:
        raise OceanGraphClientError("OCEANGRAPH_API_KEY is required for search commands.")


def _print_search_result(status: str, evidence: Dict[str, Any], run_dir) -> None:
    items = evidence.get("items", [])
    source_counts: Dict[str, int] = {}
    for item in items:
        source = str(item.get("source") or "unknown")
        source_counts[source] = source_counts.get(source, 0) + 1
    print(f"Status: {status}")
    print(f"Evidence items: {len(items)}")
    if source_counts:
        print("By source: " + ", ".join(f"{source}={count}" for source, count in sorted(source_counts.items())))
    for item in items[:5]:
        print(
            f"- [{item.get('rank')}] {_source_badge(item.get('source'))} "
            f"{item.get('title')} ({item.get('source')})"
        )
    print(f"Run ID: {Path(run_dir).name}")
    print(f"Run directory: {run_dir}")


def _source_badge(source: Any) -> str:
    if source == PAPER_SOURCE:
        return "[PAPER]"
    if source == NEWS_SOURCE:
        return "[NEWS]"
    return "[EVIDENCE]"


def cmd_run_list(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    runs = list_runs(config.runs_dir)
    if not runs:
        print(f"No runs found in {config.runs_dir}")
        return 0
    for run in runs:
        print(
            f"{run.get('run_id')}  {run.get('created_at')}  "
            f"{run.get('status')}  evidence={run.get('evidence_count', '?')}  "
            f"{run.get('command')}  {run.get('query')}"
        )
    return 0


def cmd_run_show(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    run_dir = find_run_dir(config.runs_dir, args.run_id)
    metadata = read_json(run_dir / "metadata.json")
    evidence = read_json(run_dir / "evidence.json")
    request = read_json(run_dir / "request.json")
    print(f"run_id: {metadata.get('run_id')}")
    print(f"command: {metadata.get('command')}")
    print(f"query: {metadata.get('query')}")
    print(f"source: {metadata.get('source')}")
    print(f"status: {metadata.get('status')}")
    if metadata.get("workspace_id"):
        print(f"workspace_id: {metadata.get('workspace_id')}")
        print(f"parent_run_id: {metadata.get('parent_run_id') or '(root)'}")
        print(f"branch_id: {metadata.get('branch_id')}")
        print(f"trigger: {metadata.get('trigger')}")
    print(f"created_at: {metadata.get('created_at')}")
    print(f"endpoint: {request.get('endpoint')}")
    print(f"evidence_count: {len(evidence.get('items', []))}")
    audit_event = operation_event_from_run_metadata(metadata)
    audit_data = audit_event["data"]
    print(f"audit_stage: {audit_data['stage']}")
    print(f"audit_status: {audit_data['status']}")
    if audit_data["error"] is not None:
        audit_error = audit_data["error"]
        print(f"error_class: {audit_error['class']}")
        print(f"error_code: {audit_error['code']}")
        print(f"retryable: {str(audit_error['retryable']).lower()}")
        print(f"provider_request_id: {audit_error['provider_request_id'] or '(none)'}")
        print(f"provider_request_id_status: {audit_error['provider_request_id_status']}")
        print(f"recovery: {audit_data['recovery']['decision']}")
    source_counts: Dict[str, int] = {}
    for item in evidence.get("items", []):
        source = str(item.get("source") or "unknown")
        source_counts[source] = source_counts.get(source, 0) + 1
    if source_counts:
        print("evidence_by_source: " + ", ".join(
            f"{source}={count}" for source, count in sorted(source_counts.items())
        ))
    for item in evidence.get("items", [])[:5]:
        print(
            f"- [{item.get('rank')}] {_source_badge(item.get('source'))} "
            f"{item.get('title')} ({item.get('source')})"
        )
    reports = [
        artifact.get("file")
        for artifact in metadata.get("derived_artifacts", [])
        if artifact.get("kind") == "report" and artifact.get("file")
    ]
    reports.extend(
        path.name
        for path in sorted(run_dir.glob("report-*.md"))
        if path.name not in reports
    )
    print(f"reports: {', '.join(reports) if reports else '(none)'}")
    print(f"run_dir: {run_dir}")
    return 0


def cmd_run_report(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    run_dir = find_run_dir(config.runs_dir, args.run_id)
    report_path = rebuild_report(run_dir)
    print(f"Regenerated: {report_path}")
    print("API request: no")
    return 0


def cmd_workspace_create(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    constraints = _parse_constraints(args.constraint)
    workspace_dir = WorkspaceStore(config.workspaces_dir).create(
        goal=args.goal,
        constraints=constraints,
        open_questions=args.open_question,
    )
    print(f"Workspace created: {workspace_dir.name}")
    print(f"Workspace directory: {workspace_dir}")
    print(f"Goal: {args.goal}")
    print(f"Initial constraints: {len(constraints)}")
    return 0


def cmd_workspace_list(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    workspaces = WorkspaceStore(config.workspaces_dir).list()
    if not workspaces:
        print(f"No workspaces found in {config.workspaces_dir}")
        return 0
    for workspace in workspaces:
        summary = workspace.get("summary") or {}
        print(
            f"{workspace.get('workspace_id')}  {workspace.get('status')}  "
            f"runs={summary.get('run_count', 0)}  "
            f"evidence={summary.get('evidence_count', 0)}  "
            f"branch={workspace.get('current_branch_id')}  "
            f"{workspace.get('goal')}"
        )
    return 0


def cmd_workspace_show(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    workspace = store.load(args.workspace_id)
    ledger = store.read_evidence_ledger(args.workspace_id)
    questions = read_json(
        config.workspaces_dir / args.workspace_id / "open-questions.json"
    )
    summary = workspace.get("summary") or {}
    print(f"workspace_id: {workspace['workspace_id']}")
    print(f"goal: {workspace['goal']}")
    print(f"status: {workspace['status']}")
    print(f"current_branch_id: {workspace['current_branch_id']}")
    print(f"runs: {summary.get('run_count', 0)}")
    print(f"evidence: {summary.get('evidence_count', 0)}")
    print(f"pinned: {summary.get('pinned_count', 0)}")
    print(f"rejected: {summary.get('rejected_count', 0)}")
    print(f"open_questions: {len(questions.get('items', []))}")
    print("branches:")
    for branch_id, branch in workspace["branches"].items():
        print(
            f"- {branch_id}: head={branch.get('head_run_id') or '(none)'}; "
            f"constraints={json.dumps(branch.get('constraints') or {}, ensure_ascii=False, sort_keys=True)}"
        )
    if ledger["items"]:
        print("evidence_ledger:")
        for evidence_id, item in sorted(ledger["items"].items()):
            print(
                f"- {evidence_id} [{item.get('state')}] "
                f"{item.get('title')} ({item.get('source')})"
            )
    audit_path = config.workspaces_dir / args.workspace_id / "audit.json"
    if audit_path.is_file():
        audit = read_json(audit_path)
        print(f"audit_status: {audit.get('status')}")
        print(f"audit_affected_scope: {', '.join(audit.get('affected_scope') or []) or '(none)'}")
        print(f"audit_resume_candidates: {len(audit.get('resume_candidates') or [])}")
    print(f"workspace_dir: {config.workspaces_dir / args.workspace_id}")
    return 0


def cmd_workspace_audit(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    workspace_dir = store.workspace_dir(args.workspace_id)
    summary = rebuild_workspace_audit(workspace_dir)
    json_path, markdown_path = write_workspace_audit(workspace_dir, summary)
    store.register_artifacts(
        args.workspace_id,
        {"audit": json_path.name, "audit_summary": markdown_path.name},
    )
    print(f"Workspace ID: {args.workspace_id}")
    print(f"Audit status: {summary['status']}")
    print(f"Operations: {summary['counts']['operations']}")
    print(f"Usable runs: {len(summary['usable_run_ids'])}")
    print(f"Failed operations: {len(summary['failed_operations'])}")
    print(f"Resume candidates: {len(summary['resume_candidates'])}")
    print(f"Audit JSON: {json_path}")
    print(f"Audit Markdown: {markdown_path}")
    return 0


def cmd_workspace_status(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    status = "paused" if args.workspace_status_action == "pause" else "active"
    workspace = WorkspaceStore(config.workspaces_dir).set_status(
        args.workspace_id, status
    )
    print(f"Workspace ID: {workspace['workspace_id']}")
    print(f"Status: {workspace['status']}")
    return 0


def cmd_workspace_plan_create(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    store = ResearchPlanStore(WorkspaceStore(config.workspaces_dir))
    profile_requested = args.skill_id is not None or args.workflow_mode is not None
    if profile_requested:
        if not args.skill_id or not args.workflow_mode:
            raise ValueError("--skill-id and --workflow-mode must be provided together.")
        if args.depth is not None or args.top_k is not None:
            raise ValueError(
                "Profile-driven plans get depth and top-k from the workflow profile."
            )
        manifests = load_skill_manifests()
        if args.skill_id not in manifests:
            raise ValueError(f"OceanGraph Skill not found: {args.skill_id}")
        capability = check_skill_capabilities(manifests[args.skill_id], config)
        if capability["status"] != "ready":
            missing = capability.get("missing_required") or capability.get(
                "unsatisfied_any_groups"
            )
            raise ValueError(
                f"Skill preflight is not ready: {capability['status']} ({missing})"
            )
        plan = store.create_profiled(
            args.workspace_id,
            branch_id=args.branch,
            skill_id=args.skill_id,
            workflow_mode=args.workflow_mode,
            max_requests=args.max_requests,
            replace=args.replace,
        )
    else:
        plan = store.create_deterministic(
            args.workspace_id,
            branch_id=args.branch,
            depth=args.depth or "standard",
            max_requests=args.max_requests if args.max_requests is not None else 6,
            default_top_k=args.top_k if args.top_k is not None else 5,
            replace=args.replace,
        )
    print(store.render(args.workspace_id), end="")
    print(f"Plan file: {config.workspaces_dir / args.workspace_id / 'research-plan.json'}")
    print(
        "Follow-up queries: "
        f"{config.workspaces_dir / args.workspace_id / 'followup-queries.json'}"
    )
    print(f"Planner: {plan['planner']['kind']} ({plan['planner']['version']})")
    print("Model/API calls: none")
    return 0


def cmd_workspace_plan_upgrade(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    store = ResearchPlanStore(WorkspaceStore(config.workspaces_dir))
    plan = store.upgrade_profile(
        args.workspace_id,
        workflow_mode=args.workflow_mode,
        max_requests=args.max_requests,
    )
    print(store.render(args.workspace_id), end="")
    profile = plan["workflow_profile"]
    print(f"Workflow profile: {profile['effective_mode']} revision={profile['profile_revision']}")
    print(f"Plan ID preserved: {plan['plan_id']}")
    print("Model/API calls: none")
    return 0


def cmd_workspace_plan_show(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    store = ResearchPlanStore(WorkspaceStore(config.workspaces_dir))
    print(store.render(args.workspace_id), end="")
    print(f"Plan file: {config.workspaces_dir / args.workspace_id / 'research-plan.json'}")
    return 0


def cmd_workspace_plan_action_add(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    action = ResearchPlanStore(WorkspaceStore(config.workspaces_dir)).add_action(
        args.workspace_id,
        purpose=args.purpose,
        query=args.query,
        endpoint=args.endpoint,
        coverage_label=args.coverage_cell,
        top_k=args.top_k,
        depends_on=args.depends_on,
    )
    _print_plan_action(action)
    return 0


def cmd_workspace_plan_action_edit(args: argparse.Namespace) -> int:
    if all(
        value is None
        for value in (
            args.purpose,
            args.query,
            args.endpoint,
            args.top_k,
            args.depends_on,
        )
    ):
        raise ValueError("Provide at least one action field to edit.")
    config = _config_from_args(args)
    action = ResearchPlanStore(WorkspaceStore(config.workspaces_dir)).edit_action(
        args.workspace_id,
        args.action_id,
        purpose=args.purpose,
        query=args.query,
        endpoint=args.endpoint,
        top_k=args.top_k,
        depends_on=args.depends_on,
    )
    _print_plan_action(action)
    return 0


def cmd_workspace_plan_action_state(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    action = ResearchPlanStore(WorkspaceStore(config.workspaces_dir)).set_action_enabled(
        args.workspace_id,
        args.action_id,
        enabled=args.workspace_plan_action_state == "enable",
    )
    _print_plan_action(action)
    return 0


def _print_plan_action(action: Dict[str, Any]) -> None:
    print(f"Action ID: {action['action_id']}")
    print(f"Status: {action['status']}")
    print(f"Endpoint: {action['endpoint']}")
    print(f"Purpose: {action['purpose']}")
    print(f"Query: {action['query']}")


def cmd_workspace_retrieve_run(args: argparse.Namespace) -> int:
    if args.max_actions is not None and args.max_actions < 1:
        raise ValueError("max-actions must be at least 1.")
    config = _config_from_args(args)
    workspace_store = WorkspaceStore(config.workspaces_dir)
    plan_store = ResearchPlanStore(workspace_store)
    plan = plan_store.load(args.workspace_id)
    profile = plan.get("workflow_profile")
    requested_no_gain = getattr(args, "max_no_gain_rounds", None)
    requested_min_docs = getattr(args, "min_new_documents", None)
    if profile:
        effective = profile["effective_config"]
        profile_no_gain = int(effective["max_no_gain_rounds"])
        profile_min_docs = int(effective["min_new_documents"])
        if requested_no_gain is not None and requested_no_gain != profile_no_gain:
            raise ValueError(
                "Profile-driven retrieval uses max_no_gain_rounds from workflow-profile.json."
            )
        if requested_min_docs is not None and requested_min_docs != profile_min_docs:
            raise ValueError(
                "Profile-driven retrieval uses min_new_documents from workflow-profile.json."
            )
        max_no_gain_rounds = profile_no_gain
        min_new_documents = profile_min_docs
    else:
        max_no_gain_rounds = requested_no_gain if requested_no_gain is not None else 1
        min_new_documents = requested_min_docs if requested_min_docs is not None else 1
    controller = RetrievalController(
        workspace_store, plan_store, config.runs_dir
    )
    controller.start(
        args.workspace_id,
        resume=args.resume,
        max_no_gain_rounds=max_no_gain_rounds,
        min_new_documents=min_new_documents,
    )
    actions_this_invocation = 0
    try:
        while True:
            checkpoint = controller.load_checkpoint(args.workspace_id)
            if checkpoint["status"] != "running":
                break
            if (
                args.max_actions is not None
                and actions_this_invocation >= args.max_actions
            ):
                controller.stop(args.workspace_id, "action_limit")
                break
            action = controller.next_action(args.workspace_id)
            if action is None:
                break
            action_args = argparse.Namespace(**vars(args))
            action_args.query = None
            action_args.action_id = action["action_id"]
            action_args.mode = "evidence"
            action_args.top_k = None
            action_args.time_range = None
            action_args.start_date = None
            action_args.end_date = None
            action_args.types = None
            action_args.branch = None
            action_args.new_branch = None
            action_args.parent_run_id = None
            action_args.constraint = []
            action_args.trigger = "automatic_retrieval"
            cmd_workspace_continue(action_args)
            updated_plan = plan_store.load(args.workspace_id)
            updated_action = next(
                item
                for item in updated_plan["actions"]
                if item["action_id"] == action["action_id"]
            )
            run_id = str(updated_action["executions"][-1]["run_id"])
            trace = controller.observe_run(
                args.workspace_id, action["action_id"], run_id
            )
            actions_this_invocation += 1
            if not trace["decision"]["continue"]:
                break
    except KeyboardInterrupt:
        controller.stop(args.workspace_id, "user_stopped")
        print("Retrieval interrupted by user.", file=sys.stderr)
        print(controller.render_status(args.workspace_id), end="")
        return 130

    checkpoint = controller.load_checkpoint(args.workspace_id)
    print(controller.render_status(args.workspace_id), end="")
    print(
        f"Checkpoint: {config.workspaces_dir / args.workspace_id / 'retrieval-checkpoint.json'}"
    )
    print(f"Coverage: {config.workspaces_dir / args.workspace_id / 'coverage.json'}")
    print(
        f"Trace: {config.workspaces_dir / args.workspace_id / 'retrieval-trace.jsonl'}"
    )
    return 0 if checkpoint.get("stop_reason") in NORMAL_STOP_REASONS else 1


def cmd_workspace_retrieve_status(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    workspace_store = WorkspaceStore(config.workspaces_dir)
    controller = RetrievalController(
        workspace_store,
        ResearchPlanStore(workspace_store),
        config.runs_dir,
    )
    print(controller.render_status(args.workspace_id), end="")
    return 0


def cmd_workspace_retrieve_stop(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    workspace_store = WorkspaceStore(config.workspaces_dir)
    controller = RetrievalController(
        workspace_store,
        ResearchPlanStore(workspace_store),
        config.runs_dir,
    )
    checkpoint = controller.request_stop(args.workspace_id)
    print(f"Retrieval ID: {checkpoint['retrieval_id']}")
    print(f"Status: {checkpoint['status']}")
    print(f"Stop requested: {checkpoint['stop_requested']}")
    return 0


def cmd_workspace_continue(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    plan_store = ResearchPlanStore(store)
    plan = None
    action = None
    constraint_updates = _parse_constraints(args.constraint)
    if args.action_id:
        if args.query:
            raise ValueError(
                "Do not combine --action-id with --query; edit the planned action before executing it."
            )
        if args.new_branch:
            raise ValueError(
                "Do not combine --action-id with --new-branch; create a plan for the new branch first."
            )
        if args.top_k is not None or any(
            getattr(args, field, None)
            for field in ("time_range", "start_date", "end_date", "types")
        ):
            raise ValueError(
                "Do not override planned request parameters during --action-id execution; edit the action first."
            )
        plan, action = plan_store.prepare_action(args.workspace_id, args.action_id)
        args.query = action["query"]
        args.mode = action["endpoint"]
        args.top_k = args.top_k or action["request_budget"]["top_k"]
        if args.branch and args.branch != plan["branch_id"]:
            raise ValueError(
                f"Query action belongs to branch {plan['branch_id']}, not {args.branch}."
            )
        args.branch = plan["branch_id"]
        if constraint_updates:
            raise ValueError(
                "Do not combine --action-id with --constraint; edit or replace the plan first."
            )
        constraint_updates = dict(action["hard_constraints"])
    else:
        if not args.query:
            raise ValueError("Provide --query or --action-id.")
        args.top_k = args.top_k or 5
    context = store.prepare_run(
        args.workspace_id,
        branch_id=args.branch,
        new_branch=args.new_branch,
        parent_run_id=args.parent_run_id,
        constraint_updates=constraint_updates,
        trigger=args.trigger,
    )
    if plan is not None and action is not None:
        context["plan_id"] = plan["plan_id"]
        context["action_id"] = action["action_id"]
        if "workflow_profile" in plan:
            profile = plan["workflow_profile"]
            context["workflow_profile"] = {
                "profile_version": profile["profile_version"],
                "skill_id": profile["skill_id"],
                "requested_mode": profile["requested_mode"],
                "effective_mode": profile["effective_mode"],
                "profile_revision": profile["profile_revision"],
                "stage": action.get("workflow_stage"),
                "stage_order": action.get("stage_order"),
            }
    args.workspace_context = context
    if args.mode == "papers":
        result = _execute_single_search(
            args,
            command="workspace continue papers",
            endpoint="/v1/search",
            source=PAPER_SOURCE,
            search_kind=PAPER_SEARCH,
        )
    elif args.mode == "events":
        result = _execute_single_search(
            args,
            command="workspace continue events",
            endpoint="/v1/search/news",
            source=NEWS_SOURCE,
            search_kind=EVENT_SEARCH,
        )
    else:
        result = _execute_combined_search(
            args, command="workspace continue evidence"
        )
    store.record_run(args.workspace_id, result.run_dir)
    if action is not None:
        run_metadata = read_json(result.run_dir / "metadata.json")
        plan_store.record_execution(
            args.workspace_id,
            action["action_id"],
            run_id=str(run_metadata["run_id"]),
            status=result.status,
            query=str(args.query),
            endpoint=str(args.mode),
            evidence_count=len(result.evidence.get("items", [])),
        )
    _print_search_result(result.status, result.evidence, result.run_dir)
    print(f"Workspace ID: {args.workspace_id}")
    print(f"Branch ID: {context['branch_id']}")
    print(f"Parent run ID: {context['parent_run_id'] or '(root)'}")
    if action is not None:
        print(f"Plan ID: {plan['plan_id']}")
        print(f"Action ID: {action['action_id']}")
    return result.exit_code


def cmd_workspace_evidence(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    if args.evidence_action == "annotate":
        item = store.annotate_evidence(
            args.workspace_id, args.evidence_id, note=args.note
        )
    else:
        item = store.set_evidence_state(
            args.workspace_id,
            args.evidence_id,
            state="pinned" if args.evidence_action == "pin" else "rejected",
            note=args.note,
        )
    print(f"Workspace ID: {args.workspace_id}")
    print(f"Evidence ID: {args.evidence_id}")
    print(f"State: {item['state']}")
    print(f"Annotations: {len(item.get('annotations', []))}")
    return 0


def cmd_workspace_document_ingest(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    document = DocumentIngestor(store).ingest(
        args.workspace_id,
        Path(args.input),
        input_format=args.input_format,
        evidence_id=args.evidence_id,
    )
    if args.json:
        print(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"Document ID: {document['document_id']}")
        print(f"Status: {document['status']}")
        print(f"Context scope: {document['context_scope']}")
        print(f"Sections: {document['section_count']}")
        print(f"Spans: {document['span_count']}")
        print(f"Eligible spans: {document['eligible_span_count']}")
        print(f"Evidence alignment: {document['alignment']['status']}")
        root = store.workspace_dir(args.workspace_id) / "documents" / document["document_id"]
        print(f"Document directory: {root}")
        if document["errors"]:
            for error in document["errors"]:
                print(f"Parser error: {error['code']}: {error['message']}")
    print("Network requests: 0")
    print("Model calls: 0")
    return 0 if document["status"] == "success" else 1


def cmd_workspace_document_show(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    document = DocumentIngestor(store).load(args.workspace_id, args.document_id)
    if args.json:
        print(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print(f"Document ID: {document['document_id']}")
    print(f"Status: {document['status']}")
    print(f"Title: {document['metadata']['title'] or '(unknown)'}")
    print(f"DOI: {document['metadata']['doi'] or '(unknown)'}")
    print(f"Context scope: {document['context_scope']}")
    print(f"Sections: {document['section_count']}")
    print(f"Spans: {document['span_count']}")
    print(f"Evidence alignment: {document['alignment']['status']}")
    print(f"Source SHA-256: {document['source']['sha256']}")
    return 0


def cmd_workspace_document_list(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    documents = DocumentIngestor(store).list(args.workspace_id)
    if args.json:
        print(json.dumps({
            "workspace_id": args.workspace_id,
            "default_context_scope": "passage_only",
            "documents": documents,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print(f"Workspace ID: {args.workspace_id}")
    print("Default context scope without an attached document: passage_only")
    print(f"Documents: {len(documents)}")
    for document in documents:
        print(
            f"- {document['document_id']} [{document['status']}] "
            f"scope={document['context_scope']} "
            f"title={document['metadata']['title'] or '(unknown)'}"
        )
    return 0


def cmd_workspace_claim_add(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    ledger = ClaimLedger(WorkspaceStore(config.workspaces_dir))
    result = ledger.add(args.workspace_id, read_json(Path(args.input)))
    _print_claim_result(result, as_json=args.json)
    _print_local_claim_boundary()
    return 0


def cmd_workspace_claim_import(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    ledger = ClaimLedger(WorkspaceStore(config.workspaces_dir))
    result = ledger.import_candidates(
        args.workspace_id,
        read_json(Path(args.input)),
        origin=args.origin,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"Status: {result['status']}")
        print(f"Accepted: {result['accepted_count']}")
        print(f"Duplicates: {result['duplicate_count']}")
        print(f"Rejected: {result['rejected_count']}")
        for failure in result["rejected"]:
            print(
                f"- candidate[{failure['index']}] "
                f"{failure['code']}: {failure['message']}"
            )
    _print_local_claim_boundary()
    return 0 if result["status"] != "failed" else 1


def cmd_workspace_claim_list(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    values = ClaimLedger(WorkspaceStore(config.workspaces_dir)).current_claims(
        args.workspace_id
    )
    claims = [values[key] for key in sorted(values)]
    if args.json:
        print(
            json.dumps(
                {"workspace_id": args.workspace_id, "claims": claims},
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(f"Workspace ID: {args.workspace_id}")
        print(f"Claims: {len(claims)}")
        for claim in claims:
            print(
                f"- {claim['claim_id']} r{claim['revision']} "
                f"[{claim['review_status']}] {claim['normalized_claim']}"
            )
    _print_local_claim_boundary()
    return 0


def cmd_workspace_claim_show(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = ClaimLedger(WorkspaceStore(config.workspaces_dir)).show(
        args.workspace_id, args.claim_id
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        claim = result["claim"]
        print(f"Claim ID: {claim['claim_id']}")
        print(f"Revision: {claim['revision']}")
        print(f"Review status: {claim['review_status']}")
        print(f"Context scope: {claim['context_scope']}")
        print(f"Quoted: {claim['quoted_claim']}")
        print(f"Normalized: {claim['normalized_claim']}")
        print(f"Sources: {len(claim['source_refs'])}")
        print(f"Evidence links: {len(result['evidence_links'])}")
    _print_local_claim_boundary()
    return 0


def cmd_workspace_claim_revise(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    claim = ClaimLedger(WorkspaceStore(config.workspaces_dir)).revise(
        args.workspace_id,
        args.claim_id,
        read_json(Path(args.input)),
        expected_revision=args.expected_revision,
    )
    result = {"action": "revised", "claim": claim}
    _print_claim_result(result, as_json=args.json)
    _print_local_claim_boundary()
    return 0


def cmd_workspace_claim_link(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = ClaimLedger(WorkspaceStore(config.workspaces_dir)).link(
        args.workspace_id,
        args.claim_id,
        read_json(Path(args.input)),
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        link = result["link"]
        print(f"Action: {result['action']}")
        print(f"Link ID: {link['link_id']}")
        print(f"Revision: {link['revision']}")
        print(f"Claim ID: {link['claim_id']}")
        print(f"Relation: {link['relation']}")
    _print_local_claim_boundary()
    return 0


def cmd_workspace_graph_build(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = GraphLedger(WorkspaceStore(config.workspaces_dir)).build(args.workspace_id)
    _print_graph_result(result, as_json=args.json)
    _print_local_claim_boundary()
    return 0 if result["integrity"]["status"] == "valid" else 1


def cmd_workspace_graph_add(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    graph = GraphLedger(WorkspaceStore(config.workspaces_dir))
    draft = read_json(Path(args.input))
    result = graph.add_node(args.workspace_id, draft) if args.graph_target == "node" else graph.add_edge(args.workspace_id, draft)
    _print_graph_result(result, as_json=args.json)
    _print_local_claim_boundary()
    return 0


def cmd_workspace_graph_retire(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = GraphLedger(WorkspaceStore(config.workspaces_dir)).retire_node(
        args.workspace_id, args.node_id
    )
    _print_graph_result(result, as_json=args.json)
    _print_local_claim_boundary()
    return 0


def cmd_workspace_graph_check(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = GraphLedger(WorkspaceStore(config.workspaces_dir)).check(args.workspace_id)
    _print_graph_result(result, as_json=args.json)
    _print_local_claim_boundary()
    return 0 if result["status"] == "valid" else 1


def cmd_workspace_graph_neighbors(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = GraphLedger(WorkspaceStore(config.workspaces_dir)).neighbors(
        args.workspace_id,
        args.node_id,
        direction=args.direction,
        include_inferred=args.include_inferred,
        origins=args.origin,
    )
    _print_graph_result(result, as_json=args.json)
    _print_local_claim_boundary()
    return 0


def cmd_workspace_graph_path(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = GraphLedger(WorkspaceStore(config.workspaces_dir)).path(
        args.workspace_id,
        args.source_node_id,
        args.target_node_id,
        max_hops=args.max_hops,
        include_inferred=args.include_inferred,
        origins=args.origin,
        direction=args.direction,
    )
    _print_graph_result(result, as_json=args.json)
    _print_local_claim_boundary()
    return 0 if result["found"] else 1


def cmd_workspace_graph_subgraph(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = GraphLedger(WorkspaceStore(config.workspaces_dir)).subgraph(
        args.workspace_id,
        args.seed,
        max_hops=args.max_hops,
        include_inferred=args.include_inferred,
        origins=args.origin,
        node_types=args.node_type,
    )
    _print_graph_result(result, as_json=args.json)
    _print_local_claim_boundary()
    return 0


def cmd_workspace_graph_evidence(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = GraphLedger(WorkspaceStore(config.workspaces_dir)).evidence_for(
        args.workspace_id,
        args.claim_id,
        include_inferred=args.include_inferred,
    )
    _print_graph_result(result, as_json=args.json)
    _print_local_claim_boundary()
    return 0


def _print_graph_result(result: Mapping[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return
    if "action" in result:
        record = result.get("node") or result.get("edge") or {}
        identifier = record.get("node_id") or record.get("edge_id")
        print(f"Action: {result['action']}")
        print(f"Graph ID: {identifier}")
        print(f"Revision: {record.get('revision')}")
        return
    if "integrity" in result:
        print(f"Graph integrity: {result['integrity']['status']}")
        print(f"Nodes: {result['node_count']}")
        print(f"Edges: {result['edge_count']}")
        print(f"Duplicates: {result['duplicates']}")
        return
    if "status" in result and "errors" in result:
        print(f"Graph integrity: {result['status']}")
        print(f"Nodes: {result['node_count']}")
        print(f"Edges: {result['edge_count']}")
        print(f"Errors: {len(result['errors'])}")
        return
    print(f"Nodes: {len(result.get('nodes') or result.get('evidence') or [])}")
    print(f"Edges: {len(result.get('edges') or result.get('relations') or [])}")
    if "found" in result:
        print(f"Path found: {'yes' if result['found'] else 'no'}")


def _print_claim_result(result: Mapping[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return
    claim = result["claim"]
    print(f"Action: {result['action']}")
    print(f"Claim ID: {claim['claim_id']}")
    print(f"Revision: {claim['revision']}")
    print(f"Review status: {claim['review_status']}")
    print(f"Context scope: {claim['context_scope']}")


def _print_local_claim_boundary() -> None:
    print("API request: no")
    print("Model call: no")


def cmd_workspace_export(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    output_path = WorkspaceStore(config.workspaces_dir).export(
        args.workspace_id, Path(args.output)
    )
    print(f"Workspace exported: {output_path}")
    print("Export kind: workspace state snapshot")
    print("Research Resource export: use OG-104 when available")
    return 0


def cmd_resource_validate(args: argparse.Namespace) -> int:
    path = Path(args.path)
    resource = None if path.is_dir() else read_json(path)
    if path.is_dir() or "bundle_schema_version" in resource:
        manifest = validate_resource_bundle(path)
        print(f"Resource bundle valid: {path}")
        print(f"Bundle schema version: {manifest['bundle_schema_version']}")
        print(f"Resource ID: {manifest['resource_id']}")
        print(
            "Evidence items: "
            f"{manifest['capabilities']['evidence']['item_count']}"
        )
        print(f"Files verified: {len(manifest['contents'])}")
        return 0
    assert resource is not None
    validate_resource(resource)
    print(f"Resource valid: {path}")
    print(f"Schema version: {resource['schema_version']}")
    print(f"Resource ID: {resource['resource_id']}")
    print(f"Evidence items: {len(resource['evidence'])}")
    return 0


def cmd_resource_export(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    output_path = export_workspace_resource(
        WorkspaceStore(config.workspaces_dir),
        args.workspace_id,
        Path(args.output),
        branch_id=args.branch,
        excluded_run_artifacts=args.exclude_run_artifact,
    )
    info = inspect_resource_bundle(output_path)
    print(f"Resource exported: {output_path}")
    print(f"Resource ID: {info['resource_id']}")
    print(f"Branch: {info['branch_id']}")
    print(f"Runs: {info['run_count']}")
    print(f"Evidence items: {info['evidence_count']}")
    print("API request: no")
    print("Model call: no")
    return 0


def cmd_resource_inspect(args: argparse.Namespace) -> int:
    info = inspect_resource_bundle(Path(args.path))
    print(f"Resource ID: {info['resource_id']}")
    print(f"Question: {info['question']}")
    print(f"Workspace: {info['workspace_id']}")
    print(f"Branch: {info['branch_id']}")
    print(f"Runs: {info['run_count']}")
    print(f"Evidence items: {info['evidence_count']}")
    sources = ", ".join(
        f"{name}={count}" for name, count in info["sources"].items()
    ) or "(none)"
    print(f"Sources: {sources}")
    print(f"Coverage: {info['coverage_status']}")
    if info["coverage_gaps"]:
        print("Coverage gaps:")
        for gap in info["coverage_gaps"]:
            print(f"- {gap}")
    else:
        print("Coverage gaps: (none recorded)")
    print(f"Claims: {info['claims_status']}")
    print(f"Graph: {info['graph_status']}")
    print("Brief reproducible: yes")
    return 0


def cmd_resource_rebuild_brief(args: argparse.Namespace) -> int:
    output_path = rebuild_research_brief(Path(args.path), Path(args.output))
    print(f"Research brief rebuilt: {output_path}")
    print("API request: no")
    print("Model call: no")
    return 0


def cmd_catalog_list(args: argparse.Namespace) -> int:
    catalog = _catalog_from_args(args)
    entries = list_datasets(catalog)
    if args.json:
        print(
            json.dumps(
                {
                    "catalog_id": catalog["catalog_id"],
                    "catalog_version": catalog["catalog_version"],
                    "checked_at": catalog["checked_at"],
                    "entries": entries,
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    print(f"Catalog: {catalog['catalog_id']} ({catalog['catalog_version']})")
    print(f"Metadata checked: {catalog['checked_at']}")
    for entry in entries:
        print(
            f"{entry['dataset_id']} [{entry['dataset_type']}; "
            f"{entry['availability']['state']}] - {entry['title']}"
        )
    print("Network requests: 0")
    print("Model calls: 0")
    return 0


def cmd_catalog_show(args: argparse.Namespace) -> int:
    entry = get_dataset(_catalog_from_args(args), args.dataset_id)
    if args.json:
        print(json.dumps(entry, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    depth = entry["coverage"]["depth"]
    temporal = entry["coverage"]["temporal"]
    print(f"Dataset ID: {entry['dataset_id']}")
    print(f"Title: {entry['title']}")
    print(f"Provider: {entry['provider']}")
    print(f"Type: {entry['dataset_type']}")
    print(f"Version: {entry['version']}")
    print(f"Availability: {entry['availability']['state']}")
    print(f"Time: {temporal['start']} to {temporal['end'] or 'present/ongoing'}")
    print(f"Depth: {depth['kind']} ({depth['min_m']:g}-{depth['max_m']:g} m)")
    print(
        "Variables: "
        + ", ".join(variable["canonical_name"] for variable in entry["variables"])
    )
    print(f"Metadata: {entry['source_metadata']['metadata_url']}")
    print("Network requests: 0")
    print("Model calls: 0")
    return 0


def cmd_catalog_query(args: argparse.Namespace) -> int:
    result = query_catalog(
        _catalog_from_args(args),
        variable=args.variable,
        start_date=args.start_date,
        end_date=args.end_date,
        min_depth_m=args.min_depth_m,
        max_depth_m=args.max_depth_m,
        dataset_type=args.dataset_type,
        availability=args.availability,
        region=args.region,
        bbox=args.bbox,
        include_excluded=args.include_excluded,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print(f"Catalog: {result['catalog_id']} ({result['catalog_version']})")
    print(
        "Matches: "
        f"full={result['counts']['full_match']}, "
        f"partial={result['counts']['partial_match']}, "
        f"excluded={result['counts']['excluded']}"
    )
    if not result["matches"]:
        print("No matching datasets.")
    for match in result["matches"]:
        print(f"{match['dataset_id']} [{match['match_status']}] - {match['title']}")
        dimensions = ", ".join(
            f"{name}={value}" for name, value in match["dimension_matches"].items()
        )
        print(f"  Dimensions: {dimensions}")
        for reason in match["reasons"]:
            print(f"  - {reason}")
    print("Network requests: 0")
    print("Model calls: 0")
    return 0


def cmd_catalog_check(args: argparse.Namespace) -> int:
    catalog = _catalog_from_args(args)
    validate_catalog(catalog)
    result = {
        "valid": True,
        "schema_version": catalog["schema_version"],
        "catalog_id": catalog["catalog_id"],
        "catalog_version": catalog["catalog_version"],
        "checked_at": catalog["checked_at"],
        "entry_count": len(catalog["entries"]),
        "network_requests": 0,
        "model_calls": 0,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("Dataset catalog: valid")
        print(f"Catalog ID: {result['catalog_id']}")
        print(f"Catalog version: {result['catalog_version']}")
        print(f"Metadata checked: {result['checked_at']}")
        print(f"Entries: {result['entry_count']}")
        print("Network requests: 0")
        print("Model calls: 0")
    return 0


def cmd_catalog_dictionary(args: argparse.Namespace) -> int:
    print(render_data_dictionary(_catalog_from_args(args)), end="")
    return 0


def cmd_dataset_match(args: argparse.Namespace) -> int:
    claim = load_dataset_match_claim(Path(args.claim))
    result = match_claim_to_datasets(claim, _catalog_from_args(args))
    output_path = None
    if args.output:
        output_path = write_dataset_match(Path(args.output), result)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print(f"Claim: {result['claim']['claim_id']} revision {result['claim']['revision']}")
    print(f"Overall status: {result['overall_status']}")
    print("Requirements:")
    for requirement in result["requirements"]["variables"]:
        print(
            f"- {requirement['role']}: {requirement['concept_id']} "
            f"(from {requirement['source_field']})"
        )
    for label, key in (
        ("Recommended", "recommendations"),
        ("Partial", "partial_matches"),
        ("Excluded", "excluded"),
    ):
        print(f"{label} datasets: {len(result[key])}")
        for match in result[key]:
            print(f"- {match['dataset_id']} score={match['score']:.3f}")
    if result["missing_requirements"]:
        print("Missing or proxy-only requirements:")
        for missing in result["missing_requirements"]:
            print(
                f"- {missing['role']}: {missing['concept_id']} "
                f"({missing['best_available_match']})"
            )
    if output_path is not None:
        print(f"Saved: {output_path}")
    print("Network requests: 0")
    print("Model calls: 0")
    return 0


def cmd_analysis_plan_create(args: argparse.Namespace) -> int:
    plan = create_analysis_plan(
        Path(args.input),
        variable=args.variable,
        operations=args.operation,
        group_by=args.group_by,
        baseline_mode=args.baseline,
        baseline_start_date=args.baseline_start_date,
        baseline_end_date=args.baseline_end_date,
        target_units=args.target_units,
        min_records=args.min_records,
        min_time_points=args.min_time_points,
        min_coverage_fraction=args.min_coverage_fraction,
        dataset_match_path=Path(args.dataset_match) if args.dataset_match else None,
    )
    output = write_analysis_plan(Path(args.output), plan)
    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print(f"Draft AnalysisPlan: {plan['plan_id']}")
    print(f"Dataset: {plan['input']['dataset_id']}")
    print(f"Variable: {plan['variable']['canonical_name']}")
    print(f"Operations: {', '.join(plan['operations'])}")
    print(f"Saved: {output}")
    print("Approval required before execution: yes")
    print("Network requests: 0")
    print("Model calls: 0")
    return 0


def cmd_analysis_plan_approve(args: argparse.Namespace) -> int:
    draft = load_analysis_plan(Path(args.plan))
    approved = approve_analysis_plan(draft)
    output = write_analysis_plan(Path(args.output), approved)
    if args.json:
        print(json.dumps(approved, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print(f"Approved AnalysisPlan: {approved['plan_id']}")
    print(f"Configuration fingerprint: {approved['configuration_fingerprint']}")
    print(f"Saved: {output}")
    print("Network requests: 0")
    print("Model calls: 0")
    return 0


def cmd_analysis_run(args: argparse.Namespace) -> int:
    result, run_dir = execute_analysis_plan(Path(args.plan), Path(args.output_dir))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"Analysis: {result['analysis_id']}")
        print(f"Status: {result['status']}")
        print(f"Variable: {result['variable']} [{result['output_units']}]")
        if result["summary"] is not None:
            print(
                f"Summary: n={result['summary']['record_count']}, "
                f"mean={result['summary']['mean']}"
            )
        if result["trend"] is not None:
            print(
                f"Trend: {result['trend']['slope_per_day']} per day, "
                f"R2={result['trend']['r_squared']}"
            )
        for error in result["errors"]:
            print(f"Error: {error}")
        print(f"Saved: {run_dir}")
        print("Network requests: 0")
        print("Model calls: 0")
    return 0 if result["status"] == "success" else 6


def _catalog_from_args(args: argparse.Namespace) -> Dict[str, Any]:
    catalog_path = getattr(args, "catalog", None)
    return load_catalog(Path(catalog_path) if catalog_path else None)


def cmd_argo_inspect(args: argparse.Namespace) -> int:
    result = inspect_argo_file(Path(args.path))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    summary = result["summary"]
    print(f"Argo file: {result['source']['path']}")
    print(f"SHA-256: {result['source']['sha256']}")
    print(f"Profiles: {summary['profile_count']}")
    print(f"Levels per profile: {summary['level_count']}")
    print(f"Time: {summary['time_start']} to {summary['time_end']}")
    print(f"Latitude: {summary['latitude_min']} to {summary['latitude_max']}")
    print(
        "Longitude (-180..180): "
        f"{summary['longitude_min_normalized']} to {summary['longitude_max_normalized']}"
    )
    print("Network requests: 0")
    print("Model calls: 0")
    return 0


def cmd_argo_query(args: argparse.Namespace) -> int:
    result = query_argo_file(
        Path(args.path),
        variables=args.variable,
        bbox=args.bbox,
        start_date=args.start_date,
        end_date=args.end_date,
        min_depth_m=args.min_depth_m,
        max_depth_m=args.max_depth_m,
        accepted_qc=args.qc or DEFAULT_ACCEPTED_QC,
    )
    output_path = None
    if args.output:
        output_path = write_argo_query_result(Path(args.output), result)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    summary = result["summary"]
    print(f"Argo source: {result['source']['file_name']}")
    print(
        f"Profiles: matched={summary['profiles_matched']}, "
        f"scanned={summary['profiles_scanned']}"
    )
    print(f"Observations: {summary['observations_returned']}")
    print(
        "Excluded: "
        f"profile_position={summary['profiles_excluded_position']}, "
        f"profile_time={summary['profiles_excluded_time']}, "
        f"profile_qc={summary['profiles_excluded_profile_qc']}, "
        f"pressure_missing={summary['levels_excluded_missing_pressure']}, "
        f"pressure_qc={summary['levels_excluded_pressure_qc']}, "
        f"depth={summary['levels_excluded_depth']}, "
        f"value_missing={summary['values_excluded_missing']}, "
        f"value_qc={summary['values_excluded_qc']}"
    )
    if output_path is not None:
        print(f"Saved: {output_path}")
    print("Network requests: 0")
    print("Model calls: 0")
    return 0


def cmd_grid_inspect(args: argparse.Namespace) -> int:
    result = inspect_grid_file(Path(args.path))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    coordinates = result["coordinates"]
    print(f"Grid file: {result['source']['path']}")
    print(f"SHA-256: {result['source']['sha256']}")
    print(f"CRS: {result['crs']}")
    print(
        f"Time: {coordinates['time']['start']} to {coordinates['time']['end']} "
        f"({coordinates['time']['count']} steps)"
    )
    print(
        f"Latitude: {coordinates['latitude']['minimum']} to "
        f"{coordinates['latitude']['maximum']} "
        f"({coordinates['latitude']['orientation']})"
    )
    print(
        "Longitude (-180..180): "
        f"{coordinates['longitude']['minimum_normalized']} to "
        f"{coordinates['longitude']['maximum_normalized']}"
    )
    for variable in result["variables"]:
        print(
            f"{variable['key']} -> {variable['canonical_name']} "
            f"[{variable['semantic_type']}; {variable['units']}]"
        )
    print("Network requests: 0")
    print("Model calls: 0")
    return 0


def cmd_grid_query(args: argparse.Namespace) -> int:
    result = query_grid_file(
        Path(args.path),
        variables=args.variable,
        bbox=args.bbox,
        start_date=args.start_date,
        end_date=args.end_date,
        aggregation=args.aggregation,
    )
    output_path = None
    if args.output:
        output_path = write_grid_result(Path(args.output), result)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    summary = result["summary"]
    print(f"Grid source: {result['source']['file_name']}")
    print(
        f"Subset: time={summary['time_steps_selected']}, "
        f"latitude={summary['latitude_cells_selected']}, "
        f"longitude={summary['longitude_cells_selected']}"
    )
    print(
        f"Values: valid={summary['valid_values']}, "
        f"missing={summary['missing_values']}, "
        f"coverage={summary['coverage_fraction']:.3f}"
    )
    for variable in result["per_variable"]:
        print(
            f"{variable['variable']} [{variable['semantic_type']}]: "
            f"valid={variable['valid_cells']}/{variable['candidate_cells']}, "
            f"coverage={variable['coverage_fraction']:.3f}"
        )
    if output_path is not None:
        print(f"Saved: {output_path}")
    print("Network requests: 0")
    print("Model calls: 0")
    return 0


def cmd_skill_list(args: argparse.Namespace) -> int:
    manifests = load_skill_manifests()
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "skill_id": value["skill_id"],
                        "display_name": value["display_name"],
                        "implementation_status": value["implementation_status"],
                        "description": value["description"],
                    }
                    for value in manifests.values()
                ],
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    for manifest in manifests.values():
        print(
            f"{manifest['skill_id']} [{manifest['implementation_status']}] "
            f"- {manifest['description']}"
        )
    return 0


def make_session_console(args, config, session, *, emit=print):
    """Use the same research runner and English presenter in terminal and Web Sessions."""
    from .sessions import SessionConsole
    from .session_presenter import SessionPresenter

    def runner(question, workspace_id, settings, inputs, approve):
        task = argparse.Namespace(**vars(args))
        task._runtime_config = config
        task.request, task.workspace_id = question, workspace_id
        task.workflow_mode, task.max_requests = settings["workflow_mode"], settings["max_requests"]
        task.input, task.approve = inputs, approve
        task.json = True
        task.plan_only = task.resume = task.new_topic = False
        task.analysis_artifact = task.output = None
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = cmd_ask(task)
            except OceanGraphClientError as exc:
                return {}, 2, str(exc)
            except requests.RequestException as exc:
                return {}, 3, str(exc)
            except FileNotFoundError as exc:
                return {}, 4, str(exc)
            except ValueError as exc:
                return {}, 5, str(exc)
        try:
            payload = json.loads(stdout.getvalue())
        except json.JSONDecodeError:
            return {}, 5, "The task did not return parseable JSON. No automatic retry was made."
        if not isinstance(payload, dict):
            return {}, 5, "The task did not return a valid result object."
        return payload, code, None

    presenter = SessionPresenter(OpenAICompatibleLLMClient(config), max_retries=config.session_summary_retries) if config.can_call_llm and config.session_summary else None
    return SessionConsole(session, runner, emit=emit, presenter=presenter)


def cmd_session(args: argparse.Namespace) -> int:
    from .sessions import NamedSession
    deleting = getattr(args, "delete", False)
    if args.json and args.question is None and not deleting:
        raise ValueError("--json requires a one-shot question; omit it for an interactive Session.")
    if getattr(args, "yes", False) and not deleting:
        raise ValueError("--yes requires --delete.")
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    session = NamedSession(store, args.name)

    if deleting:
        if args.question is not None or args.workspace_id or args.workflow_mode is not None or args.max_requests is not None:
            raise ValueError("Deletion cannot be combined with a question or Session settings.")
        if not session.path.is_file():
            raise ValueError("Session not found. Nothing was deleted.")
        if args.json and not args.yes:
            raise ValueError("Use --delete --yes with --json.")
        if not args.yes:
            try:
                answer = input("Move this Session to local trash? Research files will be kept. [y/N]: ")
            except (EOFError, KeyboardInterrupt):
                answer = ""
            if answer.strip().lower() not in {"y", "yes"}:
                print("Deletion cancelled.")
                return 0
        result = session.delete()
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else "Session deleted. History moved to local trash; research files kept.")
        return 0

    with session.opened(workspace_id=args.workspace_id, workflow_mode=args.workflow_mode, max_requests=args.max_requests):
        console = make_session_console(args, config, session)
        if args.question is not None:
            payload, code, error = console.send(args.question)
            if args.json:
                response = {**payload, "session": {"name": session.name, "workspace_id": session.state["workspace_id"], "turn_count": len(session.state["turns"])}}
                if error:
                    response["error"] = error
                print(json.dumps(response, ensure_ascii=False, indent=2))
            else:
                console.display(payload, code, error)
            return code
        return console.interact()


def cmd_ask(args: argparse.Namespace) -> int:
    if args.workspace_id and not args.plan_only:
        from .conversation import conversation_lock
        store = WorkspaceStore(_config_from_args(args).workspaces_dir)
        store.load(args.workspace_id)
        with conversation_lock(store.workspace_dir(args.workspace_id)):
            return _cmd_ask_with_conversation(args)
    return _cmd_ask_with_conversation(args)


def _cmd_ask_with_conversation(args: argparse.Namespace) -> int:
    if args.plan_only and args.resume:
        raise ValueError("Do not combine --plan-only with --resume.")
    if args.plan_only and args.approve:
        raise ValueError("Do not combine --plan-only with --approve.")
    if args.resume and args.approve:
        raise ValueError("Use --approve for a simple-mode checkpoint; do not add --resume.")
    if args.resume and not args.workspace_id:
        raise ValueError("--resume requires --workspace-id.")
    if args.output and not args.plan_only:
        raise ValueError("--output is only supported with --plan-only.")
    if getattr(args, "new_topic", False) and (args.resume or args.approve):
        raise ValueError("Do not combine --new-topic with --resume or --approve.")
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    args._conversation_resolution = None
    args._conversation_documents = []
    args._conversation_selected_ids = []
    if not args.resume and not args.approve:
        original = args.request
        if getattr(args, "new_topic", False) or re.match(r"^(?:新问题|另一个问题|换个研究方向|new topic)[:：\s]", original, re.I):
            args.workspace_id = None
        if args.workspace_id:
            resolution = ConversationStore(store, args.workspace_id).resolve(original, new_topic=getattr(args, "new_topic", False))
        else:
            resolution = {"original_request": original, "resolved_request": original, "mode": "new_topic", "base_revision": 0,
                          "parent_turn_id": None, "selected_document_ids": [], "reused_documents": [], "clarification": None,
                          "research_goal": original, "previous_gaps": []}
        args._conversation_resolution = resolution
        if resolution["mode"] == "history":
            conversation = ConversationStore(store, args.workspace_id)
            payload = conversation.history_response(resolution)
            if not args.plan_only:
                _record_ask_conversation(store, args, payload)
            if args.output:
                write_orchestration_preview(Path(args.output), payload["plan"])
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(payload["result"]["summary"]["conversation_response"]["answer"])
                for path in payload["result"]["artifacts"]:
                    print("Artifact: " + path)
            return 0
        if resolution["clarification"]:
            result = {"schema_version": "2.0", "orchestration_id": "SM-clarification", "workspace_id": args.workspace_id,
                      "workflow_id": "ocean-conversation", "status": "awaiting_input", "input_bindings": [], "artifacts": [],
                      "pending_requirements": [{"kind": "clarification", "role": "conversation", "message": resolution["clarification"]}],
                      "budget": {"api_requests_used": 0, "model_calls_used": 0}, "resume": None,
                      "summary": {"conversation": {"original_request": original, "resolved_request": None}}, "next_workflows": []}
            payload = {"plan": {"decision": "clarify", "request": original, "clarification_question": resolution["clarification"]}, "state": None, "result": result}
            if args.output:
                write_orchestration_preview(Path(args.output), payload["plan"])
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print("Status: awaiting_input")
                print("Clarification: " + resolution["clarification"])
                print("OceanGraph API request(s): 0")
                print("Client-side model call(s): 0")
            return 0 if args.plan_only else 1
        args.request = resolution["resolved_request"]
        if args.workspace_id:
            args._conversation_documents = prior_documents(resolution, store, args.workspace_id)
            args._conversation_selected_ids = resolution["selected_document_ids"]
            resolution["eligible_reused_document_ids"] = [doc["document_id"] for doc in args._conversation_documents]
        if not args.json and resolution["mode"] != "new_topic":
            print("Resolved request: " + args.request)

    simple = None
    if args.resume and not args.input:
        workspace = store.load(args.workspace_id)
        relative = workspace.get("artifacts", {}).get("latest_simple_task")
        current = ConversationStore(store, args.workspace_id).load()
        if relative and current["turns"]:
            turn = ConversationStore(store, args.workspace_id).latest_research_turn(current)
            latest = turn["result"] if turn else None
            saved = json.loads((store.workspace_dir(args.workspace_id) / relative / "task-result.json").read_text())
            if latest and latest["orchestration_id"] != saved["orchestration_id"]:
                relative = None
        if relative:
            directory = store.workspace_dir(args.workspace_id) / relative
            saved_result = json.loads((directory / "task-result.json").read_text())
            saved_plan = json.loads((directory / "orchestration-plan.json").read_text())
            original = saved_result.get("summary", {}).get("conversation", {}).get("original_request")
            if args.request not in {saved_plan["request"], original}:
                raise ValueError("Resume request differs from the saved task; use --workspace-id without --resume for a new follow-up.")
            simple = {"plan": saved_plan, "state": json.loads((directory / "orchestration-state.json").read_text()), "result": saved_result}
    if simple is None:
        simple = run_simple_mode(
            store=store,
            request=args.request,
            input_paths=args.input,
            workspace_id=args.workspace_id,
            approve=args.approve,
            workflow_mode=args.workflow_mode,
            max_requests=args.max_requests,
            plan_only=args.plan_only,
            evidence_source=_selected_evidence_source(config),
            llm_client=OpenAICompatibleLLMClient(config) if config.can_call_llm else None,
            conversation_context={"documents": args._conversation_documents, "selected_document_ids": args._conversation_selected_ids},
        )
    if simple is not None:
        _record_ask_conversation(store, args, simple)
        if args.output:
            output = Path(args.output)
            if output.exists():
                raise ValueError(f"Refusing to overwrite orchestration plan: {output}")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(simple["plan"], ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
        if args.json:
            print(json.dumps(simple, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            result = simple["result"]
            if result.get("summary", {}).get("conversation_response", {}).get("answer"):
                print(result["summary"]["conversation_response"]["answer"])
            print(f"Workflow: {result['workflow_id']}")
            print(f"Status: {result['status']}")
            print(f"Task acceptance: {result.get('summary', {}).get('task_acceptance', {}).get('status', 'not_evaluated')}")
            acceptance_report = result.get("summary", {}).get("task_acceptance", {}).get("report")
            if acceptance_report:
                print(f"Acceptance report: {acceptance_report}")
            if result.get("workspace_id"):
                print(f"Workspace: {result['workspace_id']}")
            for artifact in result.get("artifacts") or []:
                print(f"Artifact: {artifact}")
            for pending in result.get("pending_requirements") or []:
                print(f"Waiting: {pending['message']}")
            if result.get("resume"):
                print(f"Resume: {result['resume']}")
            print(f"OceanGraph API request(s): {result['budget']['api_requests_used']}")
            print(f"Client-side model call(s): {result['budget']['model_calls_used']}")
        return 0 if simple["result"]["status"] in {"ready", "completed"} else 1

    if args.resume:
        workspace_dir = store.workspace_dir(args.workspace_id)
        plan, state = read_orchestration_files(workspace_dir)
        if plan["request"] != args.request:
            raise ValueError("Resume request does not match the saved orchestration request.")
    else:
        plan = create_orchestration_plan(
            args.request,
            config,
            workspace_id=args.workspace_id,
            workflow_mode=args.workflow_mode,
            max_requests=args.max_requests,
        )
        if args.output:
            write_orchestration_plan(Path(args.output), plan)
        if args.plan_only or plan["decision"] != "execute":
            _print_orchestration_plan(plan, as_json=args.json)
            if args.output and not args.json:
                print(f"Plan: {args.output}")
            if not args.json:
                print("OceanGraph API request: no")
                print("Planner model call: no")
            return 0 if args.plan_only else 1

        if args.workspace_id:
            store.load(args.workspace_id)
            workspace_id = args.workspace_id
        else:
            workspace_id = store.create(goal=plan["normalized_goal"]).name
        plan = deepcopy(plan)
        plan["workspace_strategy"] = {
            "mode": "resume" if args.workspace_id else "create",
            "workspace_id": workspace_id,
        }
        validate_orchestration_plan(plan)
        state = create_orchestration_state(plan, workspace_id)
        workspace_dir = store.workspace_dir(workspace_id)
        if getattr(args, "_conversation_resolution", None) is not None:
            from .conversation import prepare_orchestration_turn
            prepare_orchestration_turn(store, workspace_id)
        write_orchestration_files(workspace_dir, plan, state)
        store.register_artifacts(
            workspace_id,
            {
                "orchestration_plan": ORCHESTRATION_PLAN_FILE,
                "orchestration_state": ORCHESTRATION_STATE_FILE,
            },
        )

    state_path = workspace_dir / ORCHESTRATION_STATE_FILE
    report_path = workspace_dir / ORCHESTRATOR_REPORT_FILE
    try:
        _execute_orchestration(args, config, store, workspace_dir, plan, state)
    except Exception as exc:
        _mark_current_orchestration_task_failed(state, str(exc))
        state["status"] = "failed"
        state["current_task_id"] = None
        state["updated_at"] = orchestration_utc_now_iso()
        update_orchestration_state(state_path, state)
        report_path.write_text(
            render_research_task_report(plan, state), encoding="utf-8"
        )
        store.register_artifacts(
            state["workspace_id"], {"orchestration_report": ORCHESTRATOR_REPORT_FILE}
        )
        failed_result, result_path = write_legacy_task_result(workspace_dir, plan, state)
        store.register_artifacts(
            state["workspace_id"], {"task_result": result_path.name}
        )
        _record_ask_conversation(store, args, {"plan": plan, "state": state, "result": failed_result})
        raise

    state["status"] = _final_orchestration_status(state)
    state["current_task_id"] = None
    state["updated_at"] = orchestration_utc_now_iso()
    update_orchestration_state(state_path, state)
    report_path.write_text(render_research_task_report(plan, state), encoding="utf-8")
    store.register_artifacts(
        state["workspace_id"], {"orchestration_report": ORCHESTRATOR_REPORT_FILE}
    )
    result, result_path = write_legacy_task_result(workspace_dir, plan, state)
    store.register_artifacts(
        state["workspace_id"], {"task_result": result_path.name}
    )
    _record_ask_conversation(store, args, {"plan": plan, "state": state, "result": result})
    if args.json:
        print(
            json.dumps(
                {"plan": plan, "state": state, "result": result},
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(f"Orchestration: {plan['orchestration_id']}")
        print(f"Workspace: {state['workspace_id']}")
        print(f"Status: {state['status']}")
        for plan_task, task_state in zip(plan["tasks"], state["tasks"]):
            print(
                f"- {plan_task['task_id']} {plan_task['skill_id']}: "
                f"{task_state['status']}"
            )
        print(f"Plan: {workspace_dir / ORCHESTRATION_PLAN_FILE}")
        print(f"State: {state_path}")
        print(f"Report: {report_path}")
        print(f"Result: {result_path}")
        acceptance = result.get("summary", {}).get("task_acceptance", {})
        print(f"Task acceptance: {acceptance.get('status', 'not_evaluated')}")
        if acceptance.get("report"):
            print(f"Acceptance report: {acceptance['report']}")
    return 0 if state["status"] == "completed" else 1


def _record_ask_conversation(store, args, payload):
    result = payload.get("result") or {}
    workspace_id = result.get("workspace_id")
    if args.plan_only or not workspace_id:
        return
    resolution = getattr(args, "_conversation_resolution", None)
    conversation = ConversationStore(store, workspace_id)
    if resolution is None:
        state = conversation.load()
        if args.approve:
            resolution = {"original_request": args.request, "resolved_request": payload["plan"]["request"], "mode": "approval_resume",
                          "research_goal": state["active"]["goal"], "base_revision": state["revision"],
                          "parent_turn_id": state["turns"][-1]["turn_id"] if state["turns"] else None,
                          "selected_document_ids": [], "reused_documents": [], "clarification": None, "previous_gaps": state["active"].get("unresolved", [])}
            conversation.record(resolution, payload)
        elif state["turns"]:
            for entry in reversed(state["turns"]):
                last = json.loads((conversation.root / entry["path"]).read_text())
                if last["result"].get("orchestration_id") != result.get("orchestration_id"):
                    continue
                result.setdefault("summary", {})["conversation"] = last["result"]["summary"]["conversation"]
                if last["result"]["summary"].get("conversation_response"):
                    result["summary"]["conversation_response"] = last["result"]["summary"]["conversation_response"]
                for path in last["result"].get("artifacts", []):
                    if Path(path).name == "report-conversation.md" and path not in result["artifacts"]:
                        result["artifacts"].append(path)
                break
    else:
        conversation.record(resolution, payload)
    workspace = store.load(workspace_id)
    # Only synchronize this task's current result, never older turn snapshots.
    for key in ("simple_task_result", "task_result"):
        raw = workspace.get("artifacts", {}).get(key)
        if not raw:
            continue
        path = Path(raw)
        path = path if path.is_absolute() else conversation.root / path
        if path.is_file():
            saved = json.loads(path.read_text())
            if saved.get("orchestration_id") == result.get("orchestration_id"):
                path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_orchestration_preview(path: Path, plan: Mapping[str, Any]) -> None:
    if path.exists():
        raise ValueError(f"Refusing to overwrite orchestration plan: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cmd_web(args: argparse.Namespace) -> int:
    from .web import serve

    serve(
        _config_from_args(args),
        host=args.host,
        port=args.port,
        open_browser=not args.no_browser,
        allow_remote=args.allow_remote,
    )
    return 0


def cmd_evaluate_benchmark(args: argparse.Namespace) -> int:
    result = evaluate_benchmark(args.tasks, args.references, args.predictions)
    output_dir = write_evaluation(args.output_dir, result)
    print(json.dumps({"output_dir": str(output_dir), "result": result}, ensure_ascii=False, indent=2))
    return 0


def _execute_orchestration(
    args: argparse.Namespace,
    config: Any,
    store: WorkspaceStore,
    workspace_dir: Path,
    plan: Dict[str, Any],
    state: Dict[str, Any],
) -> None:
    workspace_id = state["workspace_id"]
    state_path = workspace_dir / ORCHESTRATION_STATE_FILE
    plan_tasks = {task["task_id"]: task for task in plan["tasks"]}
    owner = next((task for task in plan["tasks"] if task["retrieval_owner"]), None)
    if owner and owner["skill_id"] not in {
        "ocean-quick-evidence",
        "ocean-claim-verifier",
        "ocean-hypothesis-grounding",
    }:
        _prepare_and_run_orchestration_retrieval(
            args, store, workspace_id, owner, plan["workflow_mode"]
        )
        research_plan = ResearchPlanStore(store).load(workspace_id)
        state["consumed_requests"] = int(research_plan["budget"]["used_requests"])
        state["updated_at"] = orchestration_utc_now_iso()
        update_orchestration_state(state_path, state)

    for task_state in state["tasks"]:
        if task_state["status"] in {"completed", "partial", "blocked", "skipped"}:
            continue
        task = plan_tasks[task_state["task_id"]]
        unmet = [
            dependency
            for dependency in task["depends_on"]
            if _state_task(state, dependency)["status"] not in {"completed", "partial"}
        ]
        if unmet:
            task_state["status"] = "skipped"
            task_state["error"] = "dependency not completed: " + ", ".join(unmet)
            continue
        state["status"] = "running"
        state["current_task_id"] = task["task_id"]
        task_state["status"] = "running"
        state["updated_at"] = orchestration_utc_now_iso()
        update_orchestration_state(state_path, state)
        rc = _run_orchestration_skill(
            args,
            workspace_id,
            task["skill_id"],
            workflow_mode=plan["workflow_mode"],
            request_budget=task["request_budget"],
        )
        task_state["status"] = "completed" if rc == 0 else "partial"
        task_state["artifact_paths"] = _orchestration_artifacts(
            store, workspace_id, task
        )
        task_state["error"] = None if rc == 0 else "Skill returned partial completion."
        if task["skill_id"] in {
            "ocean-quick-evidence",
            "ocean-claim-verifier",
            "ocean-hypothesis-grounding",
        }:
            state["consumed_requests"] = task["request_budget"]
        state["updated_at"] = orchestration_utc_now_iso()
        update_orchestration_state(state_path, state)


def _prepare_and_run_orchestration_retrieval(
    args: argparse.Namespace,
    store: WorkspaceStore,
    workspace_id: str,
    owner: Dict[str, Any],
    workflow_mode: str,
) -> None:
    plan_store = ResearchPlanStore(store)
    plan_path = store.workspace_dir(workspace_id) / "research-plan.json"
    if getattr(args, "_conversation_resolution", None) is not None and not args.resume:
        from .conversation import prepare_retrieval_turn
        prepare_retrieval_turn(store, workspace_id)
        research_plan = plan_store.create_profiled(
            workspace_id, skill_id=owner["skill_id"], workflow_mode=workflow_mode,
            max_requests=owner["request_budget"], replace=plan_path.exists(), goal=args.request,
        )
    elif plan_path.exists():
        research_plan = plan_store.load(workspace_id)
        profile = research_plan.get("workflow_profile") or {}
        if profile.get("skill_id") != owner["skill_id"]:
            raise ValueError(
                "Existing ResearchPlan belongs to a different retrieval-owning Skill."
            )
    else:
        research_plan = plan_store.create_profiled(
            workspace_id,
            skill_id=owner["skill_id"],
            workflow_mode=workflow_mode,
            max_requests=owner["request_budget"],
        )
    pending = any(
        action["enabled"] and action["status"] not in {"completed", "disabled"}
        for action in research_plan["actions"]
    )
    if not pending or research_plan["budget"]["used_requests"] >= research_plan["budget"]["max_requests"]:
        return
    checkpoint_exists = (store.workspace_dir(workspace_id) / "retrieval-checkpoint.json").exists()
    retrieve_args = argparse.Namespace(**vars(args))
    retrieve_args.workspace_id = workspace_id
    retrieve_args.resume = checkpoint_exists
    retrieve_args.max_actions = None
    retrieve_args.max_no_gain_rounds = None
    retrieve_args.min_new_documents = None
    rc, _ = _captured_call(cmd_workspace_retrieve_run, retrieve_args)
    if rc != 0:
        raise ValueError(f"Workspace retrieval failed with exit code {rc}.")


def _run_orchestration_skill(
    args: argparse.Namespace,
    workspace_id: str,
    skill_id: str,
    *,
    workflow_mode: str,
    request_budget: int,
) -> int:
    skill_args = argparse.Namespace(**vars(args))
    skill_args.skill_id = skill_id
    skill_args.workspace_id = workspace_id
    skill_args.query = args.request if skill_id == "ocean-quick-evidence" else None
    skill_args.run_id = None
    skill_args.source_preference = "auto" if skill_id == "ocean-quick-evidence" else None
    skill_args.top_k = 3 if skill_id == "ocean-quick-evidence" else None
    skill_args.time_range = None
    skill_args.start_date = None
    skill_args.end_date = None
    skill_args.region = None
    skill_args.types = None
    skill_args.branch = None
    skill_args.event_name = args.request if skill_id == "ocean-event-investigator" else None
    skill_args.alias = []
    skill_args.review_version = "1.1" if skill_id == "ocean-literature-review" else None
    skill_args.analysis_artifact = (
        args.analysis_artifact if skill_id == "ocean-trend-report" else None
    )
    skill_args.claim = args.request if skill_id == "ocean-claim-verifier" else None
    skill_args.claim_id = None
    skill_args.idea = args.request if skill_id == "ocean-hypothesis-grounding" else None
    skill_args.goal = args.request if skill_id == "ocean-hypothesis-generator" else None
    skill_args.card_id = None
    skill_args.dimension_config = None
    skill_args.hypothesis_count = 3
    skill_args.workflow_mode = workflow_mode
    skill_args.max_requests = (
        request_budget
        if skill_id in {"ocean-claim-verifier", "ocean-hypothesis-grounding", "ocean-hypothesis-generator"}
        else None
    )
    rc, _ = _captured_call(cmd_skill_run, skill_args)
    return rc


def _captured_call(func: Callable[[argparse.Namespace], int], args: argparse.Namespace) -> tuple[int, str]:
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        result = func(args)
    return result, buffer.getvalue()


def _orchestration_artifacts(
    store: WorkspaceStore, workspace_id: str, task: Dict[str, Any]
) -> List[str]:
    if task["skill_id"] == "ocean-quick-evidence":
        workspace = store.load(workspace_id)
        if not workspace.get("runs"):
            return []
        root = Path(str(workspace["runs"][-1]["run_dir"]))
    elif task["skill_id"] == "ocean-claim-verifier":
        workspace = store.load(workspace_id)
        latest = workspace.get("artifacts", {}).get("latest_claim_verification")
        if not latest:
            return []
        root = store.workspace_dir(workspace_id) / latest
    else:
        root = store.workspace_dir(workspace_id)
    return [
        str(root / name)
        for name in task["expected_artifacts"]
        if (root / name).exists()
    ]


def _state_task(state: Dict[str, Any], task_id: str) -> Dict[str, Any]:
    return next(task for task in state["tasks"] if task["task_id"] == task_id)


def _mark_current_orchestration_task_failed(state: Dict[str, Any], error: str) -> None:
    current = state.get("current_task_id")
    if current:
        task = _state_task(state, current)
        task["status"] = "failed"
        task["error"] = error


def _final_orchestration_status(state: Dict[str, Any]) -> str:
    statuses = [task["status"] for task in state["tasks"]]
    if "failed" in statuses:
        return "failed"
    completed = any(status == "completed" for status in statuses)
    if any(status in {"partial", "blocked", "skipped"} for status in statuses):
        return "partial" if completed or "partial" in statuses else "blocked"
    return "completed" if statuses and all(status == "completed" for status in statuses) else "blocked"


def _print_orchestration_plan(plan: Dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True))
        return
    print(f"Decision: {plan['decision']}")
    print(f"Workflow: {plan['workflow_mode']}")
    print(f"Request budget: {plan['budget']['effective_max_requests']}")
    if plan["clarification_question"]:
        print(f"Clarification: {plan['clarification_question']}")
    for task in plan["tasks"]:
        print(
            f"- {task['task_id']} {task['skill_id']} "
            f"[{task['status']}] requests={task['request_budget']}"
        )


def cmd_skill_show(args: argparse.Namespace) -> int:
    manifests = load_skill_manifests()
    if args.skill_id not in manifests:
        raise ValueError(f"OceanGraph Skill not found: {args.skill_id}")
    print(json.dumps(manifests[args.skill_id], ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def cmd_skill_route(args: argparse.Namespace) -> int:
    manifests = load_skill_manifests()
    result = route_request(
        args.request,
        workspace_id=args.workspace_id,
        workflow_mode=args.workflow_mode,
        max_requests=args.max_requests,
        manifests=manifests,
    )
    if result["status"] == "selected":
        selected_id = result["selected_skill"]["skill_id"]
        result["execution_contract"]["capability_check"] = check_skill_capabilities(
            manifests[selected_id], _config_from_args(args)
        )
    validate_route_result(result)
    if args.output:
        write_route_result(Path(args.output), result)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print(f"Route status: {result['status']}")
    if result["selected_skill"]:
        selected = result["selected_skill"]
        contract = result["execution_contract"]
        print(f"Selected Skill: {selected['skill_id']}")
        print(f"Implementation: {selected['implementation_status']}")
        print(f"Reason: {result['reason']}")
        print(
            "Capability check: "
            f"{contract['capability_check']['status']}"
        )
        print("Plan:")
        for step in contract["plan_steps"]:
            print(f"- {step}")
        print("Expected artifacts:")
        for artifact in contract["expected_artifacts"]:
            print(f"- {artifact}")
        next_skills = ", ".join(contract["next_skills"]) or "(none)"
        print(f"Next Skills: {next_skills}")
    else:
        print(f"Reason: {result['reason']}")
        if result["candidate_skills"]:
            print(f"Candidates: {', '.join(result['candidate_skills'])}")
    if args.output:
        print(f"Route result: {args.output}")
    print("API request: no")
    print("Model call: no")
    return 0


def cmd_skill_check(args: argparse.Namespace) -> int:
    manifests = load_skill_manifests()
    if args.skill_id not in manifests:
        raise ValueError(f"OceanGraph Skill not found: {args.skill_id}")
    result = check_skill_capabilities(
        manifests[args.skill_id], _config_from_args(args)
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print(f"Skill: {result['skill_id']}")
    print(f"Status: {result['status']}")
    print(f"Implementation: {result['implementation_status']}")
    print(f"Evidence source: {result['source']}")
    print(f"Network policy: {result['network_policy']}")
    missing = ", ".join(result["missing_required"]) or "(none)"
    print(f"Missing required capabilities: {missing}")
    if result["unsatisfied_any_groups"]:
        rendered = "; ".join(
            "one of " + ", ".join(group)
            for group in result["unsatisfied_any_groups"]
        )
        print(f"Unsatisfied alternatives: {rendered}")
    print("API request: no")
    print("Model call: no")
    return 0


def cmd_skill_run(args: argparse.Namespace) -> int:
    if args.skill_id == "ocean-data-validation":
        return _cmd_data_validation_skill(args)
    if args.skill_id == "ocean-claim-verifier":
        return _cmd_claim_verifier_skill(args)
    if args.skill_id == "ocean-hypothesis-grounding":
        return _cmd_hypothesis_grounding_skill(args)
    if args.skill_id == "ocean-hypothesis-generator":
        return _cmd_hypothesis_generator_skill(args)
    if args.skill_id == "ocean-research-gap-map":
        return _cmd_research_gap_map_skill(args)
    if args.skill_id == "ocean-observation-planner":
        return _cmd_observation_planner_skill(args)
    if args.skill_id == "ocean-literature-review":
        return _cmd_literature_review_skill(args)
    if args.skill_id == "ocean-event-investigator":
        return _cmd_event_investigator_skill(args)
    if args.skill_id == "ocean-trend-report":
        return _cmd_trend_report_skill(args)
    if args.skill_id != "ocean-quick-evidence":
        raise ValueError(
            f"OceanGraph Skill is not executable yet: {args.skill_id}"
        )
    if bool(args.query) == bool(args.run_id):
        raise ValueError(
            "ocean-quick-evidence requires exactly one of --query or --run-id."
        )
    if args.branch:
        raise ValueError("--branch is only supported by Workspace assembly Skills.")
    if args.event_name or args.alias:
        raise ValueError("--event-name and --alias are only supported by ocean-event-investigator.")
    if args.review_version:
        raise ValueError("--review-version is only supported by ocean-literature-review.")
    if args.analysis_artifact:
        raise ValueError("--analysis-artifact is only supported by ocean-trend-report.")
    requested_top_k = args.top_k if args.top_k is not None else 5
    if not 3 <= requested_top_k <= 5:
        raise ValueError("quick-evidence --top-k must be between 3 and 5.")
    config = _config_from_args(args)
    source_requests = 0
    if args.run_id:
        if args.workspace_id:
            raise ValueError("Do not combine --run-id with --workspace-id.")
        if args.source_preference:
            raise ValueError("Do not override --source-preference for a saved run.")
        run_dir = find_run_dir(config.runs_dir, args.run_id)
        source_mode = None
    else:
        manifests = load_skill_manifests()
        manifest = manifests["ocean-quick-evidence"]
        capability = check_skill_capabilities(manifest, config)
        if capability["status"] != "ready":
            raise ValueError(
                "ocean-quick-evidence capability check failed: "
                f"{capability['status']}"
            )
        source_mode = select_source_mode(
            args.query, args.source_preference or "auto"
        )
        workspace_store = None
        if args.workspace_id:
            workspace_store = WorkspaceStore(config.workspaces_dir)
            constraint_updates = {
                key: value
                for key, value in {
                    "time_range": args.time_range,
                    "start_date": args.start_date,
                    "end_date": args.end_date,
                    "region": args.region,
                    "types": args.types,
                }.items()
                if value not in (None, "")
            }
            context = workspace_store.prepare_run(
                args.workspace_id,
                constraint_updates=constraint_updates,
                trigger="skill_run",
            )
            inherited = context["inherited_constraints"]
            for attr in ("time_range", "start_date", "end_date", "region", "types"):
                if getattr(args, attr, None) in (None, "") and inherited.get(attr) not in (None, ""):
                    setattr(args, attr, inherited[attr])
            args.workspace_context = context
        if source_mode == "papers":
            search = _execute_single_search(
                args,
                command="skill run ocean-quick-evidence",
                endpoint="/v1/search",
                source=PAPER_SOURCE,
                search_kind=PAPER_SEARCH,
            )
            source_requests = 1
        elif source_mode == "events":
            search = _execute_single_search(
                args,
                command="skill run ocean-quick-evidence",
                endpoint="/v1/search/news",
                source=NEWS_SOURCE,
                search_kind=EVENT_SEARCH,
            )
            source_requests = 1
        else:
            search = _execute_combined_search(
                args, command="skill run ocean-quick-evidence"
            )
            source_requests = 2
        run_dir = search.run_dir
        if workspace_store is not None:
            workspace_store.record_run(args.workspace_id, run_dir)
    result = build_quick_evidence(
        run_dir,
        requested_top_k=requested_top_k,
        source_mode=source_mode,
    )
    print(f"Skill: {args.skill_id}")
    print(f"Status: {result['status']}")
    print(f"Selected documents: {result['counts']['selected_documents']}")
    print(f"Quick evidence: {run_dir / QUICK_EVIDENCE_FILE}")
    print(f"Report: {run_dir / QUICK_EVIDENCE_REPORT_FILE}")
    print(f"Source request(s): {source_requests}")
    print(f"Network request: {'yes' if source_requests and config.allows_network else 'no'}")
    print("Client-side model call: no")
    return 0 if result["status"] == "success" else 1


def _cmd_data_validation_skill(args: argparse.Namespace) -> int:
    required = {
        "--claim": args.claim,
        "--dataset-match": args.dataset_match,
        "--analysis-plan": args.analysis_plan,
        "--analysis-result": args.analysis_result,
        "--output-dir": args.output_dir,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise ValueError(
            "ocean-data-validation requires " + ", ".join(missing) + "."
        )
    if args.claim_id:
        raise ValueError("Use --claim with a Claim JSON path; do not use --claim-id.")
    if args.query or args.run_id or args.source_preference:
        raise ValueError(
            "ocean-data-validation reads frozen local artifacts and does not run retrieval."
        )
    if args.analysis_artifact:
        raise ValueError(
            "Use --analysis-result for ocean-data-validation; --analysis-artifact belongs to ocean-trend-report."
        )
    config = _config_from_args(args)
    manifests = load_skill_manifests()
    capability = check_skill_capabilities(
        manifests["ocean-data-validation"], config
    )
    if capability["status"] != "ready":
        raise ValueError(
            "ocean-data-validation capability check failed: "
            f"{capability['status']}"
        )
    validation, relation, output_dir = run_data_validation(
        claim_path=Path(args.claim),
        dataset_match_path=Path(args.dataset_match),
        analysis_plan_path=Path(args.analysis_plan),
        analysis_result_path=Path(args.analysis_result),
        output_dir=Path(args.output_dir),
    )
    if args.workspace_id:
        claim = load_dataset_match_claim(Path(args.claim))
        record_validation_in_workspace(
            workspace_store=WorkspaceStore(config.workspaces_dir),
            workspace_id=args.workspace_id,
            claim=claim,
            validation=validation,
            relation=relation,
            run_dir=output_dir,
        )
    print(f"Skill: {args.skill_id}")
    print(f"Status: {validation['status']}")
    print(f"Evidence level: {validation['evidence_level']}")
    print(f"Alignment: {validation['alignment']}")
    print(f"Validation: {output_dir / DATA_VALIDATION_FILE}")
    print(f"Relation: {output_dir / DATA_VALIDATION_RELATION_FILE}")
    print(f"Report: {output_dir / DATA_VALIDATION_REPORT_FILE}")
    if args.workspace_id:
        print(f"Workspace: {args.workspace_id}")
    print("Source request(s): 0")
    print("Network request: no")
    print("Client-side model call(s): 0")
    return 0 if validation["status"] != "unavailable" else 1


def _cmd_claim_verifier_skill(args: argparse.Namespace) -> int:
    if not args.workspace_id:
        raise ValueError("ocean-claim-verifier requires --workspace-id.")
    if bool(args.claim) == bool(args.claim_id):
        raise ValueError("ocean-claim-verifier requires exactly one of --claim or --claim-id.")
    if args.query or args.run_id:
        raise ValueError("Use --claim or --claim-id for ocean-claim-verifier.")
    config = _config_from_args(args)
    manifests = load_skill_manifests()
    capability = check_skill_capabilities(manifests["ocean-claim-verifier"], config)
    if capability["status"] != "ready":
        raise ValueError(f"ocean-claim-verifier capability check failed: {capability['status']}")
    source = _selected_evidence_source(config)
    _validate_source_credentials(config, source)
    llm_client = OpenAICompatibleLLMClient(config) if config.can_call_llm else None
    package, output_dir = run_claim_verification(
        store=WorkspaceStore(config.workspaces_dir),
        source=source,
        workspace_id=args.workspace_id,
        claim_text=args.claim,
        claim_id=args.claim_id,
        mode=args.workflow_mode,
        max_requests=args.max_requests,
        llm_client=llm_client,
        reused_documents=getattr(args, "_conversation_documents", []),
        selected_document_ids=getattr(args, "_conversation_selected_ids", []),
    )
    result = package["result"]
    print(f"Skill: {args.skill_id}")
    print(f"Status: {result['status']}")
    print(f"Verdict: {result['verdict']}")
    print(f"Evidence: {result['counts']['evidence']}")
    print(f"Artifacts: {output_dir}")
    print(f"Source request(s): {len(package['plan']['requests'])}")
    print(f"Client-side model call(s): {2 if result['model_used'] and result['counts']['evidence'] else (1 if result['model_used'] else 0)}")
    return 0 if result["status"] == "success" else 1


def _cmd_hypothesis_grounding_skill(args: argparse.Namespace) -> int:
    if not args.workspace_id:
        raise ValueError("ocean-hypothesis-grounding requires --workspace-id.")
    if not args.idea:
        raise ValueError("ocean-hypothesis-grounding requires --idea.")
    if args.query or args.run_id or args.claim or args.claim_id:
        raise ValueError("Use --idea for ocean-hypothesis-grounding.")
    config = _config_from_args(args)
    manifests = load_skill_manifests()
    capability = check_skill_capabilities(
        manifests["ocean-hypothesis-grounding"], config
    )
    if capability["status"] != "ready":
        raise ValueError(
            "ocean-hypothesis-grounding capability check failed: "
            f"{capability['status']}"
        )
    source = _selected_evidence_source(config)
    _validate_source_credentials(config, source)
    package, output_dir = run_hypothesis_grounding(
        store=WorkspaceStore(config.workspaces_dir),
        source=source,
        workspace_id=args.workspace_id,
        idea_text=args.idea,
        mode=args.workflow_mode,
        max_requests=args.max_requests,
        top_k=args.top_k or 5,
        llm_client=OpenAICompatibleLLMClient(config) if config.can_call_llm else None,
    )
    matrix = package["matrix"]
    print(f"Skill: {args.skill_id}")
    print(f"Status: {matrix['status']}")
    print(f"Threat: {matrix['threat_level']}")
    print(f"Conclusion: {matrix['conclusion']}")
    print(f"Artifacts: {output_dir}")
    print(f"Source request(s): {matrix['counts']['source_requests']}")
    print(f"Client-side model call(s): {len(package['model_audits'])}")
    return 0 if matrix["status"] == "success" else 1


def _cmd_hypothesis_generator_skill(args: argparse.Namespace) -> int:
    if not args.workspace_id:
        raise ValueError("ocean-hypothesis-generator requires --workspace-id.")
    if not args.goal:
        raise ValueError("ocean-hypothesis-generator requires --goal.")
    if any((args.query, args.run_id, args.claim, args.claim_id, args.idea)):
        raise ValueError("Use --goal for ocean-hypothesis-generator.")
    config = _config_from_args(args)
    manifests = load_skill_manifests()
    capability = check_skill_capabilities(
        manifests["ocean-hypothesis-generator"], config
    )
    if capability["status"] != "ready":
        raise ValueError(
            "ocean-hypothesis-generator capability check failed: "
            f"{capability['status']}"
        )
    source = _selected_evidence_source(config)
    _validate_source_credentials(config, source)
    package, output_dir = run_hypothesis_generation(
        store=WorkspaceStore(config.workspaces_dir),
        source=source,
        workspace_id=args.workspace_id,
        goal=args.goal,
        mode=args.workflow_mode,
        hypothesis_count=args.hypothesis_count,
        max_requests=args.max_requests,
        top_k=args.top_k or 5,
        llm_client=OpenAICompatibleLLMClient(config) if config.can_call_llm else None,
    )
    cards = package["cards"]
    print(f"Skill: {args.skill_id}")
    print(f"Status: {cards['status']}")
    print(f"Cards: {cards['counts']['cards']}")
    print(f"Recommended: {cards['counts']['recommended']}")
    print(f"Artifacts: {output_dir}")
    print(f"Source request(s): {cards['counts']['source_requests']}")
    print(f"Client-side model call(s): {cards['counts']['model_calls']}")
    return 0 if cards["status"] == "success" else 1


def _cmd_research_gap_map_skill(args: argparse.Namespace) -> int:
    if not args.workspace_id:
        raise ValueError("ocean-research-gap-map requires --workspace-id.")
    if any((args.query, args.run_id, args.claim, args.claim_id, args.idea, args.goal)):
        raise ValueError("ocean-research-gap-map reads its Workspace Claim ledger.")
    config = _config_from_args(args)
    manifests = load_skill_manifests()
    capability = check_skill_capabilities(
        manifests["ocean-research-gap-map"], config
    )
    if capability["status"] != "ready":
        raise ValueError(
            "ocean-research-gap-map capability check failed: "
            f"{capability['status']}"
        )
    dimension_config = (
        load_dimension_config(Path(args.dimension_config))
        if args.dimension_config
        else None
    )
    artifact, _, output_dir = run_gap_map(
        store=WorkspaceStore(config.workspaces_dir),
        workspace_id=args.workspace_id,
        dimension_config=dimension_config,
    )
    print(f"Skill: {args.skill_id}")
    print(f"Status: {artifact['status']}")
    print(f"Cells: {artifact['counts']['cells']}")
    print(f"Candidate gaps: {artifact['counts']['candidate_gaps']}")
    print(f"Artifacts: {output_dir}")
    print("Source request(s): 0")
    print("Client-side model call(s): 0")
    return 0 if artifact["status"] == "success" else 1


def _cmd_observation_planner_skill(args: argparse.Namespace) -> int:
    if not args.workspace_id:
        raise ValueError("ocean-observation-planner requires --workspace-id.")
    if any((args.query, args.run_id, args.claim, args.claim_id, args.idea, args.goal)):
        raise ValueError(
            "ocean-observation-planner reads a saved Workspace Hypothesis Card."
        )
    config = _config_from_args(args)
    manifests = load_skill_manifests()
    capability = check_skill_capabilities(
        manifests["ocean-observation-planner"], config
    )
    if capability["status"] != "ready":
        raise ValueError(
            "ocean-observation-planner capability check failed: "
            f"{capability['status']}"
        )
    plan, _, output_dir = run_observation_planner(
        store=WorkspaceStore(config.workspaces_dir),
        workspace_id=args.workspace_id,
        card_id=args.card_id,
    )
    print(f"Skill: {args.skill_id}")
    print(f"Status: {plan['status']}")
    print(f"Variables: {len(plan['variables'])}")
    print(f"Existing-data variables: {len(plan['existing_data'])}")
    print(f"New-observation variables: {len(plan['new_observations'])}")
    print(f"Artifacts: {output_dir}")
    print("Source request(s): 0")
    print("Client-side model call(s): 0")
    return 0


def _cmd_literature_review_skill(args: argparse.Namespace) -> int:
    if not args.workspace_id:
        raise ValueError("ocean-literature-review requires --workspace-id.")
    if args.query or args.run_id:
        raise ValueError(
            "ocean-literature-review reads a retrieved Workspace; do not provide --query or --run-id."
        )
    if args.source_preference:
        raise ValueError(
            "ocean-literature-review does not perform a source request during artifact assembly."
        )
    if args.event_name or args.alias:
        raise ValueError(
            "--event-name and --alias are only supported by ocean-event-investigator."
        )
    if args.analysis_artifact:
        raise ValueError("--analysis-artifact is only supported by ocean-trend-report.")
    if args.top_k is not None or any(
        getattr(args, name, None)
        for name in ("time_range", "start_date", "end_date", "region", "types")
    ):
        raise ValueError(
            "Set review scope and retrieval budget on the Workspace ResearchPlan before assembling the literature review."
        )
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    review_version = args.review_version or "1.1"
    if review_version == "1.0":
        result = build_literature_review(
            store,
            args.workspace_id,
            branch_id=args.branch,
        )
        review_plan_file = REVIEW_PLAN_FILE
        paper_map_file = PAPER_MAP_FILE
        evidence_matrix_file = EVIDENCE_MATRIX_FILE
        report_file = LITERATURE_REVIEW_REPORT_FILE
        followup_file = None
    else:
        result = build_literature_review_v11(
            store,
            args.workspace_id,
            branch_id=args.branch,
        )
        review_plan_file = REVIEW_PLAN_V11_FILE
        paper_map_file = PAPER_MAP_V11_FILE
        evidence_matrix_file = EVIDENCE_MATRIX_V11_FILE
        report_file = LITERATURE_REVIEW_V11_REPORT_FILE
        followup_file = FOLLOWUP_REVIEW_QUERIES_FILE
    root = config.workspaces_dir / args.workspace_id
    paper_map = result["paper_map"]
    print(f"Skill: {args.skill_id}")
    print(f"Review version: {review_version}")
    print(f"Status: {paper_map['status']}")
    print(f"Documents: {paper_map['counts']['documents']}")
    print(f"Sections: {paper_map['counts']['sections']}")
    print(f"Review plan: {root / review_plan_file}")
    print(f"Paper map: {root / paper_map_file}")
    print(f"Evidence matrix: {root / evidence_matrix_file}")
    if followup_file:
        print(f"Follow-up queries: {root / followup_file}")
    print(f"Coverage: {root / 'coverage.json'}")
    print(f"Report: {root / report_file}")
    print("Source request(s): 0")
    print("Network request: no")
    print("Client-side model call: no")
    return 0 if paper_map["status"] == "success" else 1


def _cmd_event_investigator_skill(args: argparse.Namespace) -> int:
    if not args.workspace_id:
        raise ValueError("ocean-event-investigator requires --workspace-id.")
    if args.query or args.run_id:
        raise ValueError(
            "ocean-event-investigator reads a retrieved Workspace; do not provide --query or --run-id."
        )
    if args.source_preference or args.review_version:
        raise ValueError(
            "ocean-event-investigator does not perform a source request or use a review version during assembly."
        )
    if args.analysis_artifact:
        raise ValueError("--analysis-artifact is only supported by ocean-trend-report.")
    if args.top_k is not None or any(
        getattr(args, name, None)
        for name in ("time_range", "start_date", "end_date", "region", "types")
    ):
        raise ValueError(
            "Set event scope and retrieval budget on the Workspace ResearchPlan before assembling the investigation."
        )
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    result = build_event_investigation(
        store,
        args.workspace_id,
        branch_id=args.branch,
        event_name=args.event_name,
        aliases=args.alias,
    )
    event = result["event"]
    root = config.workspaces_dir / args.workspace_id
    print(f"Skill: {args.skill_id}")
    print(f"Status: {event['status']}")
    print(f"News occurrences: {event['counts']['news_occurrences']}")
    print(f"Canonical source groups: {event['counts']['canonical_source_groups']}")
    print(f"Event: {root / EVENT_FILE}")
    print(f"Timeline: {root / EVENT_TIMELINE_FILE}")
    print(f"Source table: {root / SOURCE_TABLE_FILE}")
    print(f"Mechanism evidence: {root / MECHANISM_EVIDENCE_FILE}")
    print(f"Report: {root / EVENT_INVESTIGATION_REPORT_FILE}")
    print("Source request(s): 0")
    print("Network request: no")
    print("Client-side model call: no")
    return 0 if event["status"] == "success" else 1


def _cmd_trend_report_skill(args: argparse.Namespace) -> int:
    if not args.workspace_id:
        raise ValueError("ocean-trend-report requires --workspace-id.")
    if args.query or args.run_id:
        raise ValueError(
            "ocean-trend-report reads a retrieved Workspace; do not provide --query or --run-id."
        )
    if args.source_preference or args.review_version or args.event_name or args.alias:
        raise ValueError(
            "ocean-trend-report does not perform source requests or accept review/event assembly options."
        )
    if args.top_k is not None or any(
        getattr(args, name, None)
        for name in ("time_range", "start_date", "end_date", "region", "types")
    ):
        raise ValueError(
            "Set trend scope and retrieval budget on the Workspace ResearchPlan before assembling the report."
        )
    config = _config_from_args(args)
    store = WorkspaceStore(config.workspaces_dir)
    result = build_trend_report(
        store,
        args.workspace_id,
        branch_id=args.branch,
        analysis_artifact=Path(args.analysis_artifact) if args.analysis_artifact else None,
    )
    root = config.workspaces_dir / args.workspace_id
    layers = result["trend_layers"]
    print(f"Skill: {args.skill_id}")
    print(f"Status: {layers['status']}")
    print(f"Research evolution: {layers['research_evolution']['status']}")
    print(f"Recent public signals: {layers['recent_public_signals']['status']}")
    print(f"Observation trend: {layers['observation_trend']['status']}")
    print(f"Trend layers: {root / TREND_LAYERS_FILE}")
    print(f"Phase map: {root / PHASE_MAP_FILE}")
    print(f"Analysis reference: {root / ANALYSIS_REF_FILE}")
    print(f"Report: {root / TREND_REPORT_FILE}")
    print("Source request(s): 0")
    print("Network request: no")
    print("Client-side model call: no")
    return 0 if layers["status"] == "success" else 1


def cmd_resource_migrate_evidence(args: argparse.Namespace) -> int:
    input_path = Path(args.path)
    output_path = Path(args.output)
    if output_path.exists():
        raise ValueError(f"Refusing to overwrite existing resource: {output_path}")
    evidence = read_json(input_path)
    resource = migrate_evidence_v2(
        evidence,
        question=args.question,
        resource_id=args.resource_id,
        source_run_id=args.source_run_id,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(resource, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Resource created: {output_path}")
    print(f"Resource ID: {resource['resource_id']}")
    print(f"Migrated evidence items: {len(resource['evidence'])}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    if args.run_id and args.query and _report_should_use_run_id():
        print("Both run_id and --query were provided; using run_id and ignoring --query.")
    elif args.run_id and args.query:
        args.run_id = None

    if args.run_id:
        run_dir = find_run_dir(config.runs_dir, args.run_id)
        report_path = build_workflow_report(
            run_dir,
            args.report_type,
            config=config,
            llm_max_items=args.llm_max_items,
        )
        print("Input mode: saved run (no API request)")
        _print_report_synthesis_status(run_dir, args.report_type)
        print(f"Generated: {report_path}")
        return 0

    if not args.query:
        print("Error: provide either run_id or --query.", file=sys.stderr)
        return 2

    result = _execute_report_search(args)
    _print_search_result(result.status, result.evidence, result.run_dir)
    run_dir = result.run_dir
    report_path = build_workflow_report(
        run_dir,
        args.report_type,
        config=config,
        llm_max_items=args.llm_max_items,
    )
    print("Input mode: query (search run created)")
    _print_report_synthesis_status(run_dir, args.report_type)
    print(f"Generated: {report_path}")
    return result.exit_code


def _print_report_synthesis_status(run_dir: Path, report_type: str) -> None:
    if report_type not in {"literature", "event", "concept", "trend"}:
        return
    try:
        metadata = read_json(run_dir / "metadata.json")
    except (FileNotFoundError, ValueError):
        print("Synthesis: deterministic")
        return
    artifacts = [
        artifact
        for artifact in metadata.get("derived_artifacts", [])
        if artifact.get("kind") == "synthesis" and artifact.get("report_type") == report_type
    ]
    if not artifacts:
        if metadata.get("network_policy") == "offline":
            print("Synthesis: deterministic (LLM disabled by offline policy)")
        else:
            print("Synthesis: deterministic (LLM not configured)")
        return
    artifact = artifacts[-1]
    if artifact.get("status") == "success":
        model = artifact.get("model") or "configured model"
        print(f"Synthesis: LLM-assisted ({model})")
        return
    error = _terminal_synthesis_error(artifact.get("error", "unavailable"))
    print(f"Synthesis: unavailable ({error})")


def _terminal_synthesis_error(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value or "unavailable")).strip()
    text = re.sub(r"^LLM HTTP \d+:\s*", "", text)
    return text or "unavailable"


def _report_should_use_run_id() -> bool:
    if not sys.stdin.isatty():
        print("Both run_id and --query were provided; defaulting to run_id in non-interactive mode.")
        return True
    answer = input("Both run_id and --query were provided. Use run_id and ignore --query? [yes/no] ").strip().lower()
    return answer in {"y", "yes"}


def _execute_report_search(args: argparse.Namespace) -> SearchRunResult:
    report_type = str(args.report_type)
    if report_type == "literature":
        return _execute_single_search(
            args,
            command="report literature",
            endpoint="/v1/search",
            source=PAPER_SOURCE,
            search_kind=PAPER_SEARCH,
        )
    if report_type == "event":
        return _execute_single_search(
            args,
            command="report event",
            endpoint="/v1/search/news",
            source=NEWS_SOURCE,
            search_kind=EVENT_SEARCH,
        )
    return _execute_combined_search_for_report(args)


def _execute_combined_search_for_report(args: argparse.Namespace) -> SearchRunResult:
    return _execute_combined_search(args, command=f"report {args.report_type}")


def _search_request_body(args: argparse.Namespace) -> Dict[str, Any]:
    body = {"query": args.query, "top_k": args.top_k}
    body.update(_search_extra_body(args))
    return body


def _search_extra_body(args: argparse.Namespace) -> Dict[str, Any]:
    body: Dict[str, Any] = {}
    for attr, key in (
        ("time_range", "time_range"),
        ("start_date", "start_date"),
        ("end_date", "end_date"),
        ("region", "region"),
    ):
        value = getattr(args, attr, None)
        if value:
            body[key] = value
    if getattr(args, "types", None):
        body["types"] = [
            item.strip()
            for item in str(args.types).split(",")
            if item.strip()
        ]
    return body


def _parse_constraints(values: List[str]) -> Dict[str, Any]:
    constraints: Dict[str, Any] = {}
    for value in values:
        if "=" not in value:
            raise ValueError(
                f"Invalid constraint {value!r}; expected KEY=VALUE."
            )
        key, raw_value = value.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError("Constraint name must not be empty.")
        raw_value = raw_value.strip()
        try:
            constraints[key] = json.loads(raw_value)
        except json.JSONDecodeError:
            constraints[key] = raw_value
    return constraints


def _invocation_from_args(args: argparse.Namespace, command: str) -> Dict[str, str]:
    if command.startswith("report "):
        return {
            "kind": "report",
            "name": command.removeprefix("report "),
        }
    return {"kind": "command", "name": command}


def _print_compact_json(data: Any) -> None:
    data = _redact_sensitive_values(data)
    if isinstance(data, dict):
        for key, value in data.items():
            print(f"{key}: {value}")
    else:
        print(data)


def _redact_sensitive_values(data: Any) -> Any:
    if isinstance(data, dict):
        sanitized: Dict[str, Any] = {}
        for key, value in data.items():
            lowered = str(key).lower()
            safe_metadata_keys = {"tokentype", "token_type"}
            if (
                lowered not in safe_metadata_keys
                and any(term in lowered for term in ("token", "key", "secret", "authorization"))
            ):
                sanitized[key] = "[redacted]"
            else:
                sanitized[key] = _redact_sensitive_values(value)
        return sanitized
    if isinstance(data, list):
        return [_redact_sensitive_values(item) for item in data]
    return data


if __name__ == "__main__":
    raise SystemExit(main())
