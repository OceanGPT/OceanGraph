import argparse
import base64
import json
import re
import time
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, List

from predictor_runtime import SSHClient as SSHConnector, _load_config, _config_value

XIHE_VARIABLES = ["sst", "zos", "thetao", "so", "uo", "vo"]


def _make_connector(
    ssh_host: str = None,
    ssh_user: str = None,
    ssh_key: str = None,
    ssh_port: str = None,
) -> SSHConnector:
    """Create the SSH connector only when a XiHe run actually starts."""
    return SSHConnector(
        host=ssh_host,
        user=ssh_user,
        key_path=ssh_key,
        port=ssh_port,
    )


def _get_server_paths() -> dict:
    config = _load_config()
    return {
        "base_dir": _config_value(config, "XIHE_BASE_DIR", "XIHE_BASE_DIR"),
        "python_path": _config_value(config, "XIHE_PYTHON_PATH", "XIHE_PYTHON_PATH"),
    }


def _default_data_source_dir(init_date: str, base_dir: str) -> str:
    """Select /Data_YYYY from the initialization date."""
    year = datetime.strptime(init_date, "%Y-%m-%d").strftime("%Y")
    return str(Path(base_dir) / f"Data_{year}")


def _expected_output_files(init_date_str: str, lead_days: int, fcst_date_str: str) -> List[str]:
    """Return the six XiHe NetCDF outputs expected for one forecast lead."""
    return [
        f"{init_date_str}_lead{lead_days}d_{fcst_date_str}_{variable}.nc"
        for variable in XIHE_VARIABLES
    ]


def _check_output_files(
    ssh_connector: SSHConnector,
    output_dir: Path,
    init_date_str: str,
    lead_days: int,
    fcst_date_str: str,
    print_status: bool = False,
    indent: str = "  ",
    reuse_policy: str = "validated",
) -> Dict:
    """
    Check whether all expected XiHe outputs exist and are non-empty.

    Existing files are treated as reusable cache only after structural NetCDF
    validation when reuse_policy is ``validated``.
    """
    found_files = []
    missing_files = []
    invalid_files = []
    file_sizes = {}

    for filename in _expected_output_files(init_date_str, lead_days, fcst_date_str):
        filepath = output_dir / filename
        check_cmd = (
            f"if test -f {filepath}; then "
            f"size=$(stat -c %s {filepath}); "
            f"if [ \"$size\" -gt 0 ]; then echo OK:$size; else echo EMPTY:$size; fi; "
            f"else echo MISSING; fi"
        )
        check = ssh_connector.exec(check_cmd).strip()

        if check.startswith("OK:"):
            size = int(check.split(":", 1)[1])
            found_files.append(filename)
            file_sizes[filename] = size
            if print_status:
                print(f"{indent}✅ {filename} ({size} bytes)")
        elif check.startswith("EMPTY:"):
            invalid_files.append(filename)
            file_sizes[filename] = 0
            if print_status:
                print(f"{indent}❌ {filename} (empty file)")
        else:
            missing_files.append(filename)
            if print_status:
                print(f"{indent}❌ {filename} (not found)")

    result = {
        "success": len(found_files) == len(XIHE_VARIABLES),
        "files": found_files,
        "missing_files": missing_files,
        "invalid_files": invalid_files,
        "file_sizes": file_sizes,
    }
    if result["success"] and reuse_policy == "validated":
        structural = _validate_output_structure(
            ssh_connector,
            output_dir,
            init_date_str,
            lead_days,
            fcst_date_str,
        )
        result["structural_validation"] = structural
        result["manifest_path"] = structural.get("manifest_path")
        if not structural.get("success"):
            result["success"] = False
            result["invalid_files"] = sorted(
                set(result["invalid_files"] + structural.get("invalid_files", []))
            )
            if print_status:
                for error in structural.get("errors", []):
                    print(f"{indent}❌ structural validation: {error}")
        elif print_status:
            print(f"{indent}✅ validated NetCDF structure and coordinates")
            print(f"{indent}✅ provenance manifest: {structural.get('manifest_path')}")
    return result


def _validate_output_structure(
    ssh_connector: SSHConnector,
    output_dir: Path,
    init_date_str: str,
    lead_days: int,
    fcst_date_str: str,
) -> Dict:
    server_paths = _get_server_paths()
    python_path = server_paths["python_path"]
    prefix = f"{init_date_str}_lead{lead_days}d_{fcst_date_str}"
    manifest_path = output_dir / f"{prefix}_xihe_output_manifest.json"
    script = f'''
import hashlib
import json
from pathlib import Path
import numpy as np
import xarray as xr

root = Path({str(output_dir)!r})
prefix = {prefix!r}
expected = {XIHE_VARIABLES!r}
manifest_path = Path({str(manifest_path)!r})
errors = []
invalid_files = []
files = {{}}

for variable in expected:
    path = root / f"{{prefix}}_{{variable}}.nc"
    try:
        stat = path.stat()
        with xr.open_dataset(path, decode_times=False) as ds:
            if variable not in ds.data_vars:
                raise ValueError(f"missing data variable {{variable}}")
            da = ds[variable]
            lon_name = "longitude" if "longitude" in da.coords else "lon" if "lon" in da.coords else None
            lat_name = "latitude" if "latitude" in da.coords else "lat" if "lat" in da.coords else None
            if lon_name is None or lat_name is None:
                raise ValueError("missing longitude/latitude coordinates")
            lon_min = float(da[lon_name].min())
            lon_max = float(da[lon_name].max())
            lat_min = float(da[lat_name].min())
            lat_max = float(da[lat_name].max())
            sample = da
            for time_name in ("time", "valid_time", "time_counter"):
                if time_name in sample.dims:
                    sample = sample.isel({{time_name: -1}})
                    break
            for depth_name in ("depth", "deptho", "olevel", "lev", "st_ocean", "z"):
                if depth_name in sample.dims:
                    sample = sample.isel({{depth_name: 0}})
                    break
            finite_count = int(np.isfinite(np.asarray(sample.values, dtype=float)).sum())
            if finite_count == 0:
                raise ValueError("no finite values at target surface")
            files[variable] = {{
                "path": str(path),
                "size": int(stat.st_size),
                "mtime": int(stat.st_mtime),
                "data_variable": variable,
                "dims": list(da.dims),
                "shape": [int(value) for value in da.shape],
                "longitude_range": [lon_min, lon_max],
                "latitude_range": [lat_min, lat_max],
                "finite_surface_count": finite_count,
            }}
    except Exception as exc:
        invalid_files.append(path.name)
        errors.append(f"{{path.name}}: {{exc}}")

payload = {{
    "schema_version": "xihe_output_manifest.v1",
    "init_date": {init_date_str!r},
    "target_date": {fcst_date_str!r},
    "lead_days": {int(lead_days)},
    "files": files,
    "errors": errors,
}}
fingerprint_source = json.dumps(files, sort_keys=True, separators=(",", ":"))
payload["header_fingerprint"] = hashlib.sha256(fingerprint_source.encode()).hexdigest()
payload["success"] = not errors and len(files) == len(expected)
manifest_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
print(json.dumps({{"success": payload["success"], "manifest_path": str(manifest_path), "invalid_files": invalid_files, "errors": errors, "header_fingerprint": payload["header_fingerprint"]}}))
'''
    payload = base64.b64encode(script.encode("utf-8")).decode("ascii")
    output = ssh_connector.exec(
        f"echo {payload} | base64 -d | {python_path} -",
        timeout=180,
    )
    try:
        return json.loads(output.splitlines()[-1])
    except Exception:
        return {
            "success": False,
            "manifest_path": str(manifest_path),
            "invalid_files": _expected_output_files(init_date_str, lead_days, fcst_date_str),
            "errors": [f"unable to parse structural validation output: {output[:500]}"],
        }


def _format_single_result(
    init_dt: datetime,
    target_dt: datetime,
    lead_days: int,
    ssh_user: str,
    ssh_host: str,
    output_dir: Path,
    output_check: Dict,
    reused: bool,
) -> str:
    """Build the human-readable single-run result while keeping parsing stable."""
    success_count = len(output_check["files"])
    total_count = len(XIHE_VARIABLES)
    status_title = "✅ XiHe results available!" if output_check["success"] else "❌ XiHe output incomplete"
    reuse_line = "♻️  Reused existing results on server" if reused else "🆕 Ran XiHe inference on server"

    result_msg = f"""
{'='*70}
{status_title}
{'='*70}

📅 Forecast info:
   - Init date: {init_dt.strftime('%Y-%m-%d')}
   - Lead time: {lead_days} days
   - Target date: {target_dt.strftime('%Y-%m-%d')}

🔐 SSH connection: {ssh_user}@{ssh_host}
📂 Output directory (server): {output_dir}
{reuse_line}

📊 File availability:
   - Success: {success_count}/{total_count}
"""

    if output_check["missing_files"]:
        result_msg += "\n⚠️  Missing files:\n"
        for filename in output_check["missing_files"]:
            result_msg += f"   * {filename}\n"

    if output_check["invalid_files"]:
        result_msg += "\n⚠️  Invalid files (exist but empty):\n"
        for filename in output_check["invalid_files"]:
            result_msg += f"   * {filename}\n"

    if output_check["success"]:
        result_msg += "\n✅ All required files generated\n"

    result_msg += "\n📁 Available files:\n"
    for filename in output_check["files"]:
        result_msg += f"   - {filename}\n"

    result_msg += """
🔗 Next steps:
   - Use Ocean Data Visualizer to generate charts
   - Use Scientific Reporter to generate report input package
"""

    print(result_msg)
    return result_msg.strip()


def _lead_result_from_check(
    lead_days: int,
    target_date: str,
    output_check: Dict,
    reused: bool,
) -> Dict:
    """Convert an output check into the per-lead result contract."""
    result = {
        "lead_days": lead_days,
        "target_date": target_date,
        "success": output_check["success"],
        "files": output_check["files"],
        "reused": reused,
    }
    if output_check["missing_files"]:
        result["missing_files"] = output_check["missing_files"]
    if output_check["invalid_files"]:
        result["invalid_files"] = output_check["invalid_files"]
    if not output_check["success"]:
        result["error"] = "Target output missing or empty"
    return result


def _finish_batch_result(
    init_date: str,
    init_dt: datetime,
    num_days: int,
    results: List[Dict],
    start_time: float,
    ssh_user: str,
    ssh_host: str,
    output_dir: Path,
) -> Dict:
    """Print and return the unified batch result payload."""
    elapsed = time.time() - start_time
    hours = int(elapsed // 3600)
    minutes = int((elapsed % 3600) // 60)
    total_files = sum(len(r["files"]) for r in results)
    all_success = all(r["success"] for r in results)
    reused_count = sum(1 for r in results if r.get("reused"))
    computed_count = num_days - reused_count

    summary = f"""
{'='*70}
✅ XiHe batch result check complete!
{'='*70}

📅 Forecast info:
   - Init date: {init_dt.strftime('%Y-%m-%d')}
   - Consecutive forecast: {num_days} days (lead_days = 1 ~ {num_days})
   - Target range: {(init_dt + timedelta(days=1)).strftime('%Y-%m-%d')} ~ {(init_dt + timedelta(days=num_days)).strftime('%Y-%m-%d')}
   - Total elapsed: {hours}h {minutes}m

🔐 SSH connection: {ssh_user}@{ssh_host}
📂 Output directory (server): {output_dir}
♻️  Reused rounds: {reused_count}
🆕 New inference rounds: {computed_count}

📊 Per-round results:
"""
    for result in results:
        status = "✅" if result["success"] else "❌"
        source = "reused" if result.get("reused") else "new"
        summary += (
            f"   {status} lead_{result['lead_days']}d → {result['target_date']} "
            f"({len(result['files'])}/6 files, {source})\n"
        )

    summary += f"\n📁 Total files: {total_files}/{num_days * len(XIHE_VARIABLES)}\n"

    print(summary)

    return {
        "mode": "batch",
        "init_date": init_date,
        "num_days": num_days,
        "success": all_success,
        "results": results,
        "total_files": total_files,
        "elapsed_seconds": elapsed,
        "reused_count": reused_count,
        "computed_count": computed_count,
        "error": None if all_success else "Some rounds failed; see results for details",
    }


def run_xihe_inference(
    init_date: str,
    lead_days: int = 7,
    ssh_host: str = None,
    ssh_user: str = None,
    ssh_key: str = None,
    ssh_port: str = None,
    base_dir: str = None,
    python_path: str = None,
    data_source_dir: str = None,
    reuse_policy: str = "validated",
) -> str:
    """
    Trigger XiHe global ocean model for real inference prediction (SSH remote execution v2.0).

    ⚠️ **Important**: Each invocation first establishes an SSH session to the configured
    remote OceanModel server; all computation runs on the server.

    Args:
        init_date: Initialization date in YYYY-MM-DD format.
        lead_days: Forecast lead time in days, default 7.
        ssh_host: SSH host address; defaults to the value in this skill's predictor_config.py or env vars.
        ssh_user: SSH username; defaults to the value in this skill's predictor_config.py.
        ssh_key: SSH key path; defaults to the value in this skill's predictor_config.py or env vars.
        ssh_port: SSH port; defaults to the value in this skill's predictor_config.py or env vars.
        base_dir: XiHe model base directory; defaults to XIHE_BASE_DIR from predictor_config.py or env var.
        python_path: Python interpreter path; defaults to XIHE_PYTHON_PATH from predictor_config.py or env var.
        data_source_dir: Raw data source directory; defaults to {base_dir}/Data_YYYY
            based on the initialization year.

    Returns:
        Result string containing the output directory path.

    Raises:
        RuntimeError: When the SSH connection fails or the inference script errors out.
        FileNotFoundError: When a script file or data source does not exist.

    SSH configuration:
        Read from predictor_config.py or environment variables by default.
        To override temporarily, pass ssh_host, ssh_user, or ssh_key.
    """
    print(f"⚙️  Starting XiHe inference engine (SSH remote execution), init date: {init_date}...")

    # ========== 1. SSH configuration ==========
    try:
        connector = _make_connector(
            ssh_host=ssh_host,
            ssh_user=ssh_user,
            ssh_key=ssh_key,
            ssh_port=ssh_port,
        )
    except Exception as e:
        error_msg = f"❌ SSH connector initialization failed: {str(e)}"
        print(error_msg)
        return error_msg

    ssh_host = connector.host
    ssh_user = connector.user
    
    # ========== 2. Server path configuration (only valid on the server) ==========
    server_paths = _get_server_paths()
    if base_dir is None:
        base_dir = server_paths["base_dir"]

    if python_path is None:
        python_path = server_paths["python_path"]
    
    # Script paths (absolute paths on the server)
    preprocess_script = Path(base_dir) / "preprocess_xihe_data.py"
    inference_script = Path(base_dir) / "XiHe-GlobalOceanForecasting/src/inference.py"
    
    # Output directory (absolute path on the server)
    output_dir = Path(base_dir) / "XiHe-GlobalOceanForecasting/output_data"
    
    # ========== 3. Test SSH connection ==========
    print(f"\n🔐 Testing SSH connection to {ssh_user}@{ssh_host}...")
    try:
        ssh_test = connector.exec("echo SSH_OK", timeout=30)
        if ssh_test != "SSH_OK":
            error_msg = f"❌ SSH connection failed: {ssh_host}"
            print(error_msg)
            print(f"\n💡 Please check:")
            print(f"   1. SSH config or key is available")
            print(f"   2. Server added to known_hosts")
            print(f"   3. Server is reachable")
            return error_msg
        print(f"   ✅ SSH connection successful")
    except Exception as e:
        error_msg = f"❌ SSH connection timed out (>30s): {ssh_host}\n{str(e)}"
        print(error_msg)
        return error_msg
    
    # ========== 4. Date conversion ==========
    # Convert "YYYY-MM-DD" to "YYYYMMDD"
    try:
        init_dt = datetime.strptime(init_date, "%Y-%m-%d")
        init_date_str = init_date.replace("-", "")

        # Compute target date (init date + lead time)
        target_dt = init_dt + timedelta(days=lead_days)
        fcst_date_str = target_dt.strftime("%Y%m%d")

        print(f"   Init date: {init_dt.strftime('%Y-%m-%d')}")
        print(f"   Lead time: {lead_days} days")
        print(f"   Target date: {target_dt.strftime('%Y-%m-%d')}")
    except ValueError as e:
        error_msg = f"❌ Invalid date format: {init_date}, please use YYYY-MM-DD"
        print(error_msg)
        return error_msg

    if data_source_dir is None:
        data_source_dir = _default_data_source_dir(init_date, base_dir)
    print(f"   Data source directory: {data_source_dir}")

    # ========== 4.5 Prefer reusing existing output ==========
    print(f"\n📦 Checking for reusable XiHe output...")
    output_check = _check_output_files(
        connector,
        output_dir,
        init_date_str,
        lead_days,
        fcst_date_str,
        print_status=True,
        reuse_policy=reuse_policy,
    )
    if output_check["success"]:
        print("   ✅ All 6 target files passed structural validation; skipping preprocessing and inference")
        return _format_single_result(
            init_dt, target_dt, lead_days, ssh_user, ssh_host, output_dir, output_check, reused=True
        )

    print("   ℹ️  Target output incomplete; will run server-side XiHe inference to fill gaps")

    # ========== 5. Check whether scripts exist on the server (via SSH) ==========
    print(f"\n📂 Checking scripts on server...")
    
    preprocess_check = connector.exec(f"test -f {preprocess_script} && echo EXISTS || echo MISSING")
    inference_check = connector.exec(f"test -f {inference_script} && echo EXISTS || echo MISSING")
    python_check = connector.exec(f"test -x {python_path} && echo EXISTS || echo MISSING")
    
    if preprocess_check.strip() != "EXISTS":
        error_msg = f"❌ Preprocessing script not found: {preprocess_script}\n   Please verify that the XiHe model is properly installed on the server"
        print(error_msg)
        return error_msg

    if inference_check.strip() != "EXISTS":
        error_msg = f"❌ Inference script not found: {inference_script}\n   Please verify that the XiHe model is properly installed on the server"
        print(error_msg)
        return error_msg

    if python_check.strip() != "EXISTS":
        error_msg = f"❌ Python interpreter not found: {python_path}\n   Please verify that the xihe_env environment is properly configured on the server"
        print(error_msg)
        return error_msg

    print(f"   ✅ Preprocessing script: {preprocess_script}")
    print(f"   ✅ Inference script: {inference_script}")
    print(f"   ✅ Python environment: {python_path}")
    
    # ========== 6. Check raw data sources (GLO12 + IFS, via SSH) ==========
    print(f"\n📂 Checking raw data sources on server...")
    glo12_file = Path(data_source_dir) / "GLO12" / f"GLO12_{init_date_str}.nc"
    ifs_file = Path(data_source_dir) / "IFS" / f"IFS_{init_date_str}.nc"

    print(f"   GLO12 data: {glo12_file}")
    print(f"   IFS data: {ifs_file}")
    
    glo12_check = connector.exec(f"test -f {glo12_file} && echo EXISTS || echo MISSING")
    ifs_check = connector.exec(f"test -f {ifs_file} && echo EXISTS || echo MISSING")
    
    if glo12_check.strip() != "EXISTS":
        error_msg = f"❌ GLO12 ocean data not found: {glo12_file}\n   Please verify the data source directory: {data_source_dir}/GLO12/"
        print(error_msg)
        return error_msg

    if ifs_check.strip() != "EXISTS":
        error_msg = f"❌ IFS atmospheric wind data not found: {ifs_file}\n   Please verify the data source directory: {data_source_dir}/IFS/"
        print(error_msg)
        return error_msg

    # Get file sizes (via SSH)
    glo12_size_bytes = int(connector.exec(f"stat -c %s {glo12_file}").strip())
    glo12_size_gb = glo12_size_bytes / (1024**3)
    
    ifs_size_bytes = int(connector.exec(f"stat -c %s {ifs_file}").strip())
    ifs_size_gb = ifs_size_bytes / (1024**3)
    
    print(f"   ✅ GLO12: {glo12_file.name} ({glo12_size_gb:.1f} GB)")
    print(f"   ✅ IFS: {ifs_file.name} ({ifs_size_gb:.1f} GB)")
    print(f"\n✅ Raw data source check passed; ready for preprocessing")

    # ========== 7. Run preprocessing script (via SSH remote execution) ==========
    print(f"\n{'='*70}")
    print("Step 1/2: Running data preprocessing (SSH remote)...")
    print(f"{'='*70}")
    
    preprocess_cmd = (
        f"cd {base_dir} && {python_path} {preprocess_script} --date {init_date_str} "
        f"--glo12_dir {Path(data_source_dir) / 'GLO12'} --ifs_dir {Path(data_source_dir) / 'IFS'}"
    )
    print(f"🔧 Preprocessing command: {preprocess_cmd}")
    print(f"   Timeout: 30 minutes")

    try:
        result_preprocess = connector.exec(preprocess_cmd, timeout=1800)

        if "Error" in result_preprocess or "Exception" in result_preprocess or "Traceback" in result_preprocess:
            error_msg = f"❌ Preprocessing failed\n{result_preprocess}"
            print(error_msg)
            return error_msg

        print("✅ Preprocessing complete")
        if result_preprocess:
            print(f"Output:\n{result_preprocess[:500]}")

    except Exception as e:
        error_msg = f"❌ Preprocessing error: {str(e)}"
        print(error_msg)
        return error_msg
    
    # ========== 8. Run inference script (via SSH remote execution) ==========
    print(f"\n{'='*70}")
    print("Step 2/2: Running model inference (SSH remote)...")
    print(f"{'='*70}")

    # Inference script (long-running; uses background execution + polling)
    # ⚠️ Note: conda activate is unavailable in non-interactive shells; use the full Python path instead
    inference_cmd = (
        f"cd {base_dir}/XiHe-GlobalOceanForecasting && "
        f"{python_path} {inference_script} --date {init_date_str} --lead_day {lead_days}"
    )
    
    print(f"🔧 Inference command: {inference_cmd}")
    print(f"   Environment: xihe_env")
    print(f"   Timeout: 2 hours")
    
    inference_cmd = (
        f"cd {base_dir}/XiHe-GlobalOceanForecasting && "
        f"{python_path} {inference_script} --date {init_date_str} --lead_day {lead_days} 2>&1"
    )
    
    print(f"🔄 Running inference (timeout 10 minutes)...")
    try:
        result = connector.exec(inference_cmd, timeout=1800)
        if "Error" in result or "Exception" in result or "Traceback" in result:
            error_msg = f"❌ Inference failed\n{result[:500]}"
            print(error_msg)
            return error_msg
        print(f"✅ Inference complete")
    except Exception as e:
        error_msg = f"❌ Inference error: {str(e)}"
        print(error_msg)
        return error_msg
    
    # ========== 9. Verify output files (via SSH check) ==========
    print(f"\n{'='*70}")
    print("Verifying output files (SSH remote check)...")
    print(f"{'='*70}")
    output_check = _check_output_files(
        connector,
        output_dir,
        init_date_str,
        lead_days,
        fcst_date_str,
        print_status=True,
        reuse_policy=reuse_policy,
    )

    # ========== 10. Generate result report ==========
    return _format_single_result(
        init_dt, target_dt, lead_days, ssh_user, ssh_host, output_dir, output_check, reused=False
    )


# =============================================================================
# Multi-day consecutive forecast (added in v3.0)
# =============================================================================

def batch_run_xihe_inference(
    init_date: str,
    num_days: int,
    ssh_host: str = None,
    ssh_user: str = None,
    ssh_key: str = None,
    ssh_port: str = None,
    base_dir: str = None,
    python_path: str = None,
    data_source_dir: str = None
) -> Dict:
    """
    Multi-day consecutive forecast: fixed init date, iterate lead_days=1,2,...,N.

    Preprocessing runs once; inference loops over each lead day.

    Args:
        init_date: Initialization date in YYYY-MM-DD format.
        num_days: Number of consecutive forecast days (e.g. 7 -> lead_days 1 to 7).
        Remaining SSH/path parameters are the same as run_xihe_inference().

    Returns:
        dict:
        {
            "mode": "batch",
            "init_date": "YYYY-MM-DD",
            "num_days": 7,
            "success": True/False,
            "results": [
                {"lead_days": 1, "target_date": "2024-03-21", "success": True, "files": [...]},
                {"lead_days": 2, "target_date": "2024-03-22", "success": True, "files": [...]},
                ...
            ],
            "total_files": int,
            "error": str or None
        }
    """
    start_time = time.time()
    
    print(f"⚙️  Starting XiHe batch inference engine (SSH remote execution), init date: {init_date}, {num_days} consecutive days...")

    # ========== 1. Base configuration ==========
    try:
        connector = _make_connector(
            ssh_host=ssh_host,
            ssh_user=ssh_user,
            ssh_key=ssh_key,
            ssh_port=ssh_port,
        )
    except Exception as e:
        error_msg = f"❌ SSH connector initialization failed: {str(e)}"
        print(error_msg)
        return {"mode": "batch", "success": False, "error": error_msg, "results": []}

    ssh_host = connector.host
    ssh_user = connector.user
    
    server_paths = _get_server_paths()
    if base_dir is None:
        base_dir = server_paths["base_dir"]
    if python_path is None:
        python_path = server_paths["python_path"]

    preprocess_script = Path(base_dir) / "preprocess_xihe_data.py"
    inference_script = Path(base_dir) / "XiHe-GlobalOceanForecasting/src/inference.py"
    output_dir = Path(base_dir) / "XiHe-GlobalOceanForecasting/output_data"

    # Date
    try:
        init_dt = datetime.strptime(init_date, "%Y-%m-%d")
        init_date_str = init_date.replace("-", "")
    except ValueError:
        error_msg = f"❌ Invalid date format: {init_date}, please use YYYY-MM-DD"
        return {"mode": "batch", "success": False, "error": error_msg, "results": []}

    if data_source_dir is None:
        data_source_dir = _default_data_source_dir(init_date, base_dir)
    print(f"   Data source directory: {data_source_dir}")

    # ========== 2. SSH connection test ==========
    print(f"\n🔐 Testing SSH connection to {ssh_user}@{ssh_host}...")
    try:
        ssh_test = connector.exec("echo SSH_OK", timeout=30)
        if ssh_test != "SSH_OK":
            return {"mode": "batch", "success": False, "error": f"❌ SSH connection failed: {ssh_host}", "results": []}
        print(f"   ✅ SSH connection successful")
    except Exception as e:
        return {"mode": "batch", "success": False, "error": f"❌ SSH connection timed out: {ssh_host}\n{str(e)}", "results": []}

    # ========== 3. Prefer reusing existing output ==========
    print(f"\n📦 Checking for reusable XiHe output...")
    results = [None] * num_days
    pending_leads = []

    for lead_day in range(1, num_days + 1):
        target_dt = init_dt + timedelta(days=lead_day)
        fcst_date_str = target_dt.strftime("%Y%m%d")
        target_date_str = target_dt.strftime("%Y-%m-%d")
        output_check = _check_output_files(
            connector, output_dir, init_date_str, lead_day, fcst_date_str
        )

        if output_check["success"]:
            results[lead_day - 1] = _lead_result_from_check(
                lead_day, target_date_str, output_check, reused=True
            )
            print(f"  ♻️  lead_{lead_day}d → {target_date_str}: reused ({len(output_check['files'])}/6 files)")
        else:
            pending_leads.append(lead_day)
            missing_count = len(output_check["missing_files"]) + len(output_check["invalid_files"])
            print(f"  🆕 lead_{lead_day}d → {target_date_str}: needs inference (missing/invalid {missing_count}/6)")

    if not pending_leads:
        print("   ✅ All target outputs already exist and are non-empty; skipping preprocessing and inference")
        return _finish_batch_result(
            init_date, init_dt, num_days, results, start_time, ssh_user, ssh_host, output_dir
        )
    
    # ========== 4. Check scripts and environment (batch mode checks once) ==========
    print(f"\n📂 Checking server environment...")
    if connector.exec(f"test -f {preprocess_script} && echo EXISTS || echo MISSING").strip() != "EXISTS":
        error_msg = f"❌ Preprocessing script not found: {preprocess_script}"
        return {"mode": "batch", "success": False, "error": error_msg, "results": []}
    if connector.exec(f"test -f {inference_script} && echo EXISTS || echo MISSING").strip() != "EXISTS":
        error_msg = f"❌ Inference script not found: {inference_script}"
        return {"mode": "batch", "success": False, "error": error_msg, "results": []}
    if connector.exec(f"test -x {python_path} && echo EXISTS || echo MISSING").strip() != "EXISTS":
        error_msg = f"❌ Python interpreter not found: {python_path}"
        return {"mode": "batch", "success": False, "error": error_msg, "results": []}
    
    print(f"   ✅ Preprocessing script: {preprocess_script}")
    print(f"   ✅ Inference script: {inference_script}")
    print(f"   ✅ Python environment: {python_path}")

    # ========== 5. Check data sources (batch mode checks once) ==========
    print(f"\n📂 Checking raw data sources...")
    glo12_file = Path(data_source_dir) / "GLO12" / f"GLO12_{init_date_str}.nc"
    ifs_file = Path(data_source_dir) / "IFS" / f"IFS_{init_date_str}.nc"
    
    if connector.exec(f"test -f {glo12_file} && echo EXISTS || echo MISSING").strip() != "EXISTS":
        error_msg = f"❌ GLO12 data not found: {glo12_file}"
        return {"mode": "batch", "success": False, "error": error_msg, "results": []}
    if connector.exec(f"test -f {ifs_file} && echo EXISTS || echo MISSING").strip() != "EXISTS":
        error_msg = f"❌ IFS data not found: {ifs_file}"
        return {"mode": "batch", "success": False, "error": error_msg, "results": []}
    
    glo12_size_gb = int(connector.exec(f"stat -c %s {glo12_file}").strip()) / (1024**3)
    
    ifs_size_gb = int(connector.exec(f"stat -c %s {ifs_file}").strip()) / (1024**3)
    
    print(f"   ✅ GLO12: {glo12_file.name} ({glo12_size_gb:.1f} GB)")
    print(f"   ✅ IFS: {ifs_file.name} ({ifs_size_gb:.1f} GB)")
    
    # ========== 6. Preprocessing (run once when missing leads exist) ==========
    print(f"\n{'='*70}")
    print("Step 1/2: Running data preprocessing (once, reused by missing leads)")
    print(f"{'='*70}")
    
    preprocess_cmd = (
        f"cd {base_dir} && {python_path} {preprocess_script} --date {init_date_str} "
        f"--glo12_dir {Path(data_source_dir) / 'GLO12'} --ifs_dir {Path(data_source_dir) / 'IFS'}"
    )
    print(f"🔧 Preprocessing: {preprocess_cmd}")
    print(f"   Timeout: 30 minutes")

    try:
        result_preprocess = connector.exec(preprocess_cmd, timeout=1800)
        if "Error" in result_preprocess or "Exception" in result_preprocess or "Traceback" in result_preprocess:
            return {"mode": "batch", "success": False, "error": f"❌ Preprocessing failed\n{result_preprocess}", "results": []}
        print("✅ Preprocessing complete (subsequent inferences reuse this result)")
    except Exception as e:
        return {"mode": "batch", "success": False, "error": f"❌ Preprocessing error: {str(e)}", "results": []}
    
    # ========== 7. Concurrent inference (only missing/invalid leads, max 2 workers) ==========
    print(f"\n{'='*70}")
    print(f"Step 2/2: Concurrent inference for {len(pending_leads)} rounds (max_workers=2)")
    print(f"{'='*70}")

    def _run_single_lead(lead_day: int, init_dt, init_date_str, init_date_display,
                         base_dir, python_path, inference_script,
                         output_dir, connector) -> Dict:
        """Run inference + file validation for a single lead_day; called by the thread pool."""
        target_dt = init_dt + timedelta(days=lead_day)
        fcst_date_str = target_dt.strftime("%Y%m%d")
        target_date_str = target_dt.strftime("%Y-%m-%d")
        
        print(f"\n  🚀 Starting lead_day={lead_day} → {target_date_str}")
        
        try:
            inference_cmd = (
                f"cd {base_dir}/XiHe-GlobalOceanForecasting && "
                f"{python_path} {inference_script} --date {init_date_str} --lead_day {lead_day} 2>&1"
            )
            
            print(f"  🔄 lead_day={lead_day} running inference...")
            result = connector.exec(inference_cmd, timeout=1800)

            if "Error" in result or "Exception" in result or "Traceback" in result:
                print(f"  ❌ lead_day={lead_day} inference failed")
                return {
                    "lead_days": lead_day,
                    "target_date": target_date_str,
                    "success": False,
                    "files": [],
                    "reused": False,
                    "error": result[:500],
                }
            
            print(f"  ✅ lead_day={lead_day} inference complete")
        except Exception as e:
            print(f"  ❌ lead_day={lead_day} inference error: {str(e)}")
            return {
                "lead_days": lead_day,
                "target_date": target_date_str,
                "success": False,
                "files": [],
                "reused": False,
                "error": str(e),
            }
        
        # Verify output
        output_check = _check_output_files(
            connector, output_dir, init_date_str, lead_day, fcst_date_str, print_status=True, indent="    "
        )
        return _lead_result_from_check(lead_day, target_date_str, output_check, reused=False)
    
    # Build task list
    tasks = pending_leads
    
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        future_to_lead = {}
        for lead_day in tasks:
            future = executor.submit(
                _run_single_lead,
                lead_day=lead_day,
                init_dt=init_dt,
                init_date_str=init_date_str,
                init_date_display=init_date,
                base_dir=base_dir,
                python_path=python_path,
                inference_script=inference_script,
                output_dir=output_dir,
                connector=connector
            )
            future_to_lead[future] = lead_day
        
        # Collect results (in completion order)
        completed = 0
        for future in concurrent.futures.as_completed(future_to_lead):
            lead_day = future_to_lead[future]
            try:
                result = future.result()
                results[lead_day - 1] = result  # store at corresponding position
                completed += 1
                status = "✅" if result["success"] else "❌"
                print(f"  [{completed}/{len(tasks)}] {status} lead_{lead_day}d → {result['target_date']} ({len(result['files'])}/6 files)")
            except Exception as e:
                results[lead_day - 1] = {
                    "lead_days": lead_day,
                    "target_date": (init_dt + timedelta(days=lead_day)).strftime("%Y-%m-%d"),
                    "success": False, "files": [], "reused": False, "error": str(e)
                }
                completed += 1
                print(f"  [{completed}/{len(tasks)}] ❌ lead_{lead_day}d task error: {str(e)}")

    # ========== 8. Summary report ==========
    return _finish_batch_result(
        init_date, init_dt, num_days, results, start_time, ssh_user, ssh_host, output_dir
    )


# =============================================================================
# Unified dispatch entry point (added in v3.0)
# =============================================================================

def run_xihe(
    init_date: str,
    mode: str = "single",
    lead_days: int = 7,
    num_days: int = 7,
    **kwargs
) -> Dict:
    """
    Unified XiHe inference entry point: supports single-day and multi-day modes.

    Args:
        init_date: Initialization date in YYYY-MM-DD format.
        mode: "single" = single-day forecast, "batch" = multi-day consecutive forecast.
        lead_days: Forecast lead time for single mode (default 7).
        num_days: Number of consecutive forecast days for batch mode (default 7).
        **kwargs: Additional parameters passed through to the underlying function (ssh_host, ssh_user, etc.).

    Returns:
        dict: Unified return format.
        - single mode:
          {
            "mode": "single",
            "success": True/False,
            "init_date": "YYYY-MM-DD",
            "target_date": "YYYY-MM-DD",
            "lead_days": 7,
            "results": [{"lead_days": 7, "target_date": "2024-03-27", "success": True, "files": [...]}],
            "total_files": int
          }
        - batch mode:
          {
            "mode": "batch",
            "success": True/False,
            "init_date": "YYYY-MM-DD",
            "num_days": 7,
            "results": [
              {"lead_days": 1, "target_date": "YYYY-MM-DD", "success": True, "files": [...]},
              {"lead_days": 2, "target_date": "YYYY-MM-DD", "success": True, "files": [...]},
              ...
            ],
            "total_files": int
          }
    """
    if mode == "single":
        # Call the original function (backward-compatible)
        result_str = run_xihe_inference(
            init_date=init_date, lead_days=lead_days, **kwargs
        )
        
        # Wrap into unified return format
        target_dt = datetime.strptime(init_date, "%Y-%m-%d") + timedelta(days=lead_days)
        target_date = target_dt.strftime("%Y-%m-%d")
        
        # Parse result string to extract file list
        files = re.findall(r'\s+-\s+(\S+\.nc)', result_str)
        all_success = "✅ All required files generated" in result_str or len(files) == 6
        reused = "Reused existing results on server" in result_str
        
        return {
            "mode": "single",
            "success": all_success,
            "init_date": init_date,
            "target_date": target_date,
            "lead_days": lead_days,
            "results": [{
                "lead_days": lead_days,
                "target_date": target_date,
                "success": all_success,
                "files": files,
                "reused": reused,
            }],
            "total_files": len(files),
            "reused": reused,
            "raw_output": result_str
        }
    
    elif mode == "batch":
        return batch_run_xihe_inference(
            init_date=init_date, num_days=num_days, **kwargs
        )
    
    else:
        error_msg = f"❌ Unknown mode: {mode}, supported values are 'single' or 'batch'"
        print(error_msg)
        return {"mode": mode, "success": False, "error": error_msg, "results": []}


def _main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run XiHe ocean forecast inference through the configured remote "
            "server. SSH and server paths are read from predictor_config.py or env vars."
        )
    )
    parser.add_argument("--init-date", required=True, help="Initialization date in YYYY-MM-DD format.")
    parser.add_argument("--mode", choices=["single", "batch"], default="single")
    parser.add_argument("--lead-days", type=int, default=7, help="Forecast lead days for single mode.")
    parser.add_argument("--num-days", type=int, default=7, help="Number of consecutive lead days for batch mode.")
    args = parser.parse_args()

    result = run_xihe(
        init_date=args.init_date,
        mode=args.mode,
        lead_days=args.lead_days,
        num_days=args.num_days,
    )
    print(result)
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(_main())
