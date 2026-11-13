#!/usr/bin/env python3
"""Run OceanGraph Forecast tools with the repository's local environment."""
from pathlib import Path
import argparse
import importlib.util
import json
import os
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["predict", "plot", "context"])
    if not arguments or arguments[0] in {"-h", "--help"}:
        parser.parse_args(arguments)
        return 0
    task = parser.parse_args(arguments[:1]).task
    source = ROOT / "OceanGraph/scripts/connect-codex.py"
    spec = importlib.util.spec_from_file_location("oceangraph_local_environment", source)
    connector = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(connector)
    path = Path(os.environ.get("OCEANGRAPH_ENV_FILE") or ROOT / ".env")
    os.environ.update(connector.load_environment(path, os.environ))
    scripts = ROOT / "agent-skills/oceangraph-forecast/scripts"
    sys.path.insert(0, str(ROOT / "OceanGraph/oceangraph/src"))
    sys.path.insert(0, str(scripts))
    if task in {"predict", "plot"}:
        filename = "xihe_inference_engine.py" if task == "predict" else "visualizer.py"
        sys.argv = [str(scripts / filename), *arguments[1:]]
        runpy.run_path(str(scripts / filename), run_name="__main__")
        return 0
    context = argparse.ArgumentParser(description="Retrieve forecast background with the initialization date as cutoff.")
    context.add_argument("--init-date", required=True)
    context.add_argument("--target-date", required=True)
    context.add_argument("--region-name")
    context.add_argument("--bbox", nargs=4, type=float, metavar=("LON_MIN", "LON_MAX", "LAT_MIN", "LAT_MAX"))
    args = context.parse_args(arguments[1:])
    from ocean_context_retriever import retrieve_ocean_context_with_metadata
    scope = {"information_cutoff_date": args.init_date}
    if args.region_name:
        scope.update(scope_type="regional", region_name=args.region_name, region_query_name=args.region_name)
    if args.bbox:
        scope["bbox"] = dict(zip(["lon_min", "lon_max", "lat_min", "lat_max"], args.bbox))
    result = retrieve_ocean_context_with_metadata(args.target_date, forecast_scope=scope)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
