# OceanSkill setup for external users

This directory supplies the Codex skill, three blank configuration files, and Linux adapters for XiHe. Arrange your own Linux host, XiHe weights and input data, and OceanGraph API access. Each stage can be used separately after its own setup.

## 1. Install locally on macOS or Linux

Use a local Codex runtime with Python 3.10 or newer and OpenSSH `ssh` and `scp`. Use the repository's `oceanskill` directory, which directly contains `SKILL.md`. Replace `/ABSOLUTE/PATH/TO/REPOSITORY/oceanskill` below with that directory. The command respects an existing `CODEX_HOME` and otherwise uses `~/.codex`. An existing copy is moved to a backup directory outside the skill discovery path.

```bash
python3 -B --version
command -v ssh
command -v scp

(
  set -eu
  release_skill="/ABSOLUTE/PATH/TO/REPOSITORY/oceanskill"
  codex_root="${CODEX_HOME:-$HOME/.codex}"
  skill_dir="$codex_root/skills/oceanskill"
  test -f "$release_skill/SKILL.md"
  mkdir -p "$codex_root/skills"
  if [ -e "$skill_dir" ] || [ -L "$skill_dir" ]; then
    mkdir -p "$codex_root/oceanskill-backups"
    backup_dir="$(mktemp -d "$codex_root/oceanskill-backups/install.XXXXXXXX")"
    mv "$skill_dir" "$backup_dir/oceanskill"
    printf 'Backup: %s\n' "$backup_dir/oceanskill"
  fi
  cp -R "$release_skill" "$skill_dir"
  test -f "$skill_dir/SKILL.md"
)
```

Start a fresh Codex chat after installation. Invoke the skill with `$oceanskill`. The installed directory should be `skills/oceanskill` under the Codex home that your runtime actually uses. If you set `CODEX_HOME` only in a terminal, a Codex app launched separately may still use its default home.

## 2. Set up an SSH alias

In your local `~/.ssh/config`, add a short alias without dots or colons. Replace `YOUR_SERVER_FQDN_OR_IP`, `YOUR_LINUX_USER`, `YOUR_PRIVATE_KEY_FILENAME`, and the port with your own connection details. Install the corresponding **public** key on the server using your normal access procedure.

```sshconfig
Host oceanskill-xihe
    HostName YOUR_SERVER_FQDN_OR_IP
    User YOUR_LINUX_USER
    Port 22
    IdentityFile ~/.ssh/YOUR_PRIVATE_KEY_FILENAME
    IdentitiesOnly yes
```

Run `ssh oceanskill-xihe true` in your local terminal. On first contact, verify the server fingerprint with the server administrator before accepting it. Then run `ssh -o BatchMode=yes oceanskill-xihe true` to verify unattended access. If the key is encrypted, load it into your local SSH agent first. For a separate visualization server, repeat these steps with a second alias.

## 3. Set up XiHe on the Linux server

This example uses a dedicated directory, Linux x86_64, Git, and Python 3.11 with `venv`. Choose paths without whitespace or shell metacharacters for the installed skill, remote base directory, and interpreter, as the existing dispatch scripts pass those paths to shell commands. The example installs the included adapters over the sample upstream inference entry point in a fresh checkout. The reference deployment uses an existing Python 3.9.18 environment. The pinned CPU recipe below is for a fresh Python 3.11 deployment. Run the checks in section 5 against your interpreter and assets. [Pinned XiHe installation and model downloads](https://github.com/Ocean-Intelligent-Forecasting/XiHe-GlobalOceanForecasting/blob/2df64a13d0e08f08d238e33ae3e9be30519d329a/README.md) · [PyTorch CPU wheel instructions](https://pytorch.org/get-started/previous-versions/#v220)

The reference Linux run for one global CPU forecast lead reached about 32.4 GiB of peak process memory. Allow memory and temporary disk space for the model, preprocessing, and the operating system. Start with one lead. Parallel multi-day inference requires additional memory.

On your **local machine**, upload the two adapters and open a server shell.

```bash
oceanskill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
ssh oceanskill-xihe 'mkdir -p "$HOME/oceanskill-xihe/adapters"'
scp "$oceanskill_dir/server/xihe/preprocess_xihe_data.py" \
    "$oceanskill_dir/server/xihe/inference.py" \
    oceanskill-xihe:oceanskill-xihe/adapters/
ssh oceanskill-xihe
```

In the **Linux server shell**, run the following in a fresh deployment directory. If that checkout already exists, use a separate directory or adapt the steps deliberately.

```bash
(
  set -eu
  xihe_base="$HOME/oceanskill-xihe"
  xihe_repo="$xihe_base/XiHe-GlobalOceanForecasting"
  xihe_commit=2df64a13d0e08f08d238e33ae3e9be30519d329a

  git clone https://github.com/Ocean-Intelligent-Forecasting/XiHe-GlobalOceanForecasting.git "$xihe_repo"
  git -C "$xihe_repo" checkout --detach "$xihe_commit"
  test "$(git -C "$xihe_repo" rev-parse HEAD)" = "$xihe_commit"
  cp "$xihe_base/adapters/preprocess_xihe_data.py" "$xihe_base/preprocess_xihe_data.py"
  cp "$xihe_base/adapters/inference.py" "$xihe_repo/src/inference.py"
  mkdir -p "$xihe_repo/models" "$xihe_repo/input_data" "$xihe_repo/output_data"

  python3.11 -m venv "$xihe_base/.venv"
  server_python="$xihe_base/.venv/bin/python"
  "$server_python" -m pip install \
    "numpy==1.26.4" "scipy==1.11.4" "pandas==2.2.1" \
    "xarray==2024.2.0" "netCDF4==1.6.5" "PyYAML==6.0.1" \
    "onnxruntime==1.16.3" "matplotlib==3.8.4" "Cartopy==0.23.0"
  "$server_python" -m pip install --index-url https://download.pytorch.org/whl/cpu \
    "torch==2.2.0" "torchvision==0.17.0"
  "$server_python" -m pip check
)
```

Follow the pinned upstream README's model download links. For lead `N`, place both ONNX weights named below in `models/`. The upstream weights cover leads 1–10, and your installation supports only the leads for which you have both files. Obtain the matching upstream normalization and mask assets from the same release distribution. Place `normalize_mean_50.npz`, `normalize_std_50.npz`, `mask_surface.npy`, and `mask_deep.npy` in `src/`. The checkout already provides `data_process.py`, `data.yaml`, and the two `mercator_*.npy` coordinate assets. The adapters use the fixed `XiHe-GlobalOceanForecasting` checkout name under the base directory.

```text
$XIHE_BASE_DIR/
├── preprocess_xihe_data.py
├── Data_YYYY/
│   ├── GLO12/GLO12_YYYYMMDD.nc
│   └── IFS/IFS_YYYYMMDD.nc
└── XiHe-GlobalOceanForecasting/
    ├── src/inference.py
    ├── models/
    │   ├── xihe_1to22_Nday.onnx
    │   └── xihe_23to33_Nday.onnx
    ├── input_data/
    │   ├── input_surface_data/input_surface_YYYYMMDD.npy
    │   └── input_deep_data/input_deep_YYYYMMDD.npy
    └── output_data/
```

The two NumPy files under `input_data/` are created by preprocessing. Obtain the ocean fields and 10 m winds for the initialization date from your data providers. For operational GLO12, start with Copernicus Marine's analysis and forecast product. GLORYS12 is the upstream model's reference reanalysis. IFS Open Data is a rolling real-time archive in GRIB2. Convert the wind inputs to NetCDF and use your own archive access if you need an older date. [Copernicus operational GLO12](https://data.marine.copernicus.eu/product/GLOBAL_ANALYSISFORECAST_PHY_001_024/description) · [Copernicus GLORYS12](https://data.marine.copernicus.eu/product/GLOBAL_MULTIYEAR_PHY_001_030/description) · [ECMWF IFS Open Data](https://www.ecmwf.int/en/forecasts/datasets/open-data)

The prepared GLO12 file must use the upstream model's **2041 × 4320** ocean grid, in the same latitude and longitude order as `src/mercator_lat.npy` and `src/mercator_lon.npy`. Use one-dimensional `latitude` and `longitude` coordinates. Match the selected depth levels to the model's assets. The adapter takes depth indices `0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 21` and `22–32`, using zero-based indexing. The 23 selected depths must match the XiHe model within 0.01 m.

| Input | Required data and units |
|---|---|
| `GLO12_YYYYMMDD.nc` | `thetao` (°C), `so` (practical salinity), `uo` and `vo` (m/s) in `depth, latitude, longitude` order after time selection. Supply at least 33 correctly ordered depth levels. `zos` (m) has `latitude, longitude` dimensions. The adapter uses the first `thetao` level for SST. |
| `IFS_YYYYMMDD.nc` | Ten-meter zonal and meridional wind in m/s, named `sowinu10` and `sowinv10`, or `u10` and `v10`. The adapter linearly interpolates the wind to the ocean grid. Supply a regular, full-globe longitude grid and a latitude axis covering the ocean grid. The adapter accepts both 0–360° and −180–180° longitude conventions and interpolates across the periodic boundary. It rejects incomplete coverage or nonfinite interpolated winds. |

For both inputs, the adapter selects the first `time_counter` or `time` record when present. Supply the intended initialization state in that record. An IFS field that still has three dimensions is averaged along the first axis. If you supply `valid_time` as that axis, all its records must describe the intended averaging window. Reorder variables and convert units upstream if your provider uses a different format. The adapter prepares two float32 tensors of shape `(1, 52, 2041, 4320)` and `(1, 48, 2041, 4320)`. Inference writes `<init>_lead<N>d_<target>_<var>.nc` for `sst`, `thetao`, `so`, `zos`, `uo`, and `vo`. The time coordinate is the target date. The four subsurface fields carry 23 depth levels, with SST and sea-surface height stored as surface fields.

The visualization interpreter needs NumPy, xarray, a NetCDF backend, Matplotlib, and Cartopy. Provision Cartopy's Natural Earth map data if the server cannot download those assets on first render. If rendering runs on a different Linux server, make the forecast directory available there under that server's `SERVER_DATA_DIR` and provide a writable temporary directory.

## 4. Fill in the three local configuration files

Return to your local shell after the server setup. Use a text editor on the installed copies. Type actual absolute server paths as Python string literals. For the example deployment, obtain the base and interpreter paths by inspecting your own Linux home directory. For OceanGraph, apply for access with the operator of the **Paper/Wiki and News/Event search service** you intend to use. Ask for the API base and a token authorized for both routes. The operator is the source for its application link and access requirements.

| File in `scripts/` | Settings |
|---|---|
| `predictor_config.py` | Set `OFR_SSH_HOST` to `"oceanskill-xihe"`. Set `XIHE_BASE_DIR` to the absolute Linux path of `oceanskill-xihe` and `XIHE_PYTHON_PATH` to the absolute path of its `.venv/bin/python`. |
| `visualizer_config.py` | Set `OFR_SSH_HOST` to the visualization alias. Set `SERVER_DATA_DIR` to the absolute path of `XiHe-GlobalOceanForecasting/output_data` on that server and `SERVER_PYTHON` to the absolute path of its plotting interpreter. A shared host can use the same alias and interpreter. |
| `retriever_config.py` | Set `OCEANGRAPH_BASE_URL` to the API base supplied by the OceanGraph operator, without a search route suffix. Set `OCEANGRAPH_TOKEN` to your own issued token. |

With SSH aliases, leave `OFR_SSH_PORT`, `OFR_SSH_USER`, and `OFR_SSH_KEY` blank in both Python files because OpenSSH resolves them from its own configuration. For a direct IPv4 address or fully qualified hostname instead, set the host, user, local private-key path, and port if different from 22 in each applicable Python file.

A populated value in a Python file takes priority over the environment variable of the same name. To use environment variables, leave the corresponding template entries blank and provide the variables to the Codex process that runs the skill. The skill does not read `.env` files. When prediction and visualization use different servers, keep their SSH settings in the separate configuration files.

If the OceanGraph operator uses email verification, follow its token issuance instructions. The optional client flow uses `OCEANGRAPH_EMAIL`, `OCEANGRAPH_EMAIL_CODE`, and, if required by the operator, `OCEANGRAPH_NAME`, `OCEANGRAPH_ORGANIZATION`, and `OCEANGRAPH_USE_CASE`. To request a code explicitly with this client, set the operator-provided base URL, then run `python3 -B "$oceanskill_dir/scripts/ocean_context_retriever.py" --send-code "YOUR_EMAIL"` with your actual email and the `oceanskill_dir` from the local commands below. Set `OCEANGRAPH_EMAIL` to that same address. Store the received code in `OCEANGRAPH_EMAIL_CODE`; the client exchanges it for a token in memory when retrieving evidence. Keep `OCEANGRAPH_AUTO_SEND_CODE` blank or disabled. Store tokens and private-key paths only in local configuration.

```bash
oceanskill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
chmod 600 "$oceanskill_dir/scripts/predictor_config.py" \
          "$oceanskill_dir/scripts/visualizer_config.py" \
          "$oceanskill_dir/scripts/retriever_config.py"
```

## 5. Check the installation and access

Run the following on your **local machine**. Help commands and unit tests do not start a forecast or contact a live service. Tests that need optional scientific libraries may be skipped on a standard local installation.

```bash
oceanskill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
python3 -B "$oceanskill_dir/scripts/xihe_inference_engine.py" --help
python3 -B "$oceanskill_dir/scripts/visualizer.py" --help
python3 -B -m unittest discover -s "$oceanskill_dir/tests"
```

Check both aliases with `ssh -o BatchMode=yes ALIAS true`, replacing `ALIAS` with each configured alias. For the sample XiHe installation, open the **Linux server shell** and replace `YYYYMMDD` and `lead_day` with a day and lead you have prepared. The following checks permissions, model assets, dependencies, and input metadata against the model grid and depths. It runs no preprocessing or inference.

```bash
(
  set -eu
  xihe_base="$HOME/oceanskill-xihe"
  xihe_repo="$xihe_base/XiHe-GlobalOceanForecasting"
  server_python="$xihe_base/.venv/bin/python"
  init_day="YYYYMMDD"
  lead_day=1
  init_year="${init_day:0:4}"

  test -x "$server_python"
  test -w "$xihe_repo/input_data"
  test -w "$xihe_repo/output_data"
  test -w /tmp
  test -r "$xihe_base/Data_$init_year/GLO12/GLO12_$init_day.nc"
  test -r "$xihe_base/Data_$init_year/IFS/IFS_$init_day.nc"
  for asset in data_process.py data.yaml normalize_mean_50.npz normalize_std_50.npz \
      mask_surface.npy mask_deep.npy mercator_lat.npy mercator_lon.npy; do
    test -r "$xihe_repo/src/$asset"
  done
  test -r "$xihe_repo/models/xihe_1to22_${lead_day}day.onnx"
  test -r "$xihe_repo/models/xihe_23to33_${lead_day}day.onnx"
  "$server_python" -B -c 'import cartopy, matplotlib, netCDF4, numpy, onnxruntime, pandas, scipy, torch, torchvision, xarray, yaml; assert "CPUExecutionProvider" in onnxruntime.get_available_providers(); print("Server dependencies OK")'
  "$server_python" -B "$xihe_base/preprocess_xihe_data.py" --help
  "$server_python" -B "$xihe_repo/src/inference.py" --help | grep -F -- '--date'
  "$server_python" -B - "$xihe_base" "$xihe_repo" "$init_day" <<'PY'
from pathlib import Path
import sys
import numpy as np
import xarray as xr

base, repo = map(Path, sys.argv[1:3])
day = sys.argv[3]
inputs = base / f"Data_{day[:4]}"
indices = [0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 21, *range(22, 33)]
depths = [
    0.4940, 2.6457, 5.0782, 7.9296, 11.4050, 15.8101, 21.5988, 29.4447,
    40.3441, 55.7643, 77.8539, 92.3261, 109.7293, 130.6660, 155.8507,
    186.1256, 222.4752, 266.0403, 318.1274, 380.2130, 453.9377, 541.0889, 643.5668,
]

def first_record(data):
    for name in ("time_counter", "time"):
        if name in data.dims:
            return data.isel({name: 0})
    return data

with xr.open_dataset(inputs / "GLO12" / f"GLO12_{day}.nc", decode_times=False) as raw:
    ocean = first_record(raw)
    for name, asset in (("latitude", "mercator_lat.npy"), ("longitude", "mercator_lon.npy")):
        coord = ocean[name].values
        expected = np.load(repo / "src" / asset)
        if coord.shape != expected.shape or not np.allclose(coord, expected, rtol=0, atol=1e-5):
            raise SystemExit(f"GLO12 {name} differs from the XiHe grid")
    if ocean.sizes.get("depth", 0) < 33 or not np.allclose(
        ocean["depth"].values[indices], depths, rtol=0, atol=0.01
    ):
        raise SystemExit("GLO12 depth levels do not match XiHe")
    for name in ("thetao", "so", "uo", "vo", "zos"):
        expected = ("latitude", "longitude") if name == "zos" else ("depth", "latitude", "longitude")
        if name not in ocean or ocean[name].squeeze().dims != expected:
            raise SystemExit(f"GLO12 missing field or wrong dimension order: {name}")

with xr.open_dataset(inputs / "IFS" / f"IFS_{day}.nc", decode_times=False) as raw:
    wind = first_record(raw)
    for names in (("sowinu10", "u10"), ("sowinv10", "v10")):
        field = next((wind[name].squeeze() for name in names if name in wind), None)
        if field is None or field.ndim not in (2, 3) or field.dims[-2:] != ("latitude", "longitude"):
            raise SystemExit(f"IFS missing field or wrong dimension order: {names[0]}/{names[1]}")
print("XiHe input grid, depth, and field metadata OK")
PY
)
```

For a separate visualization server, check its interpreter can import `numpy`, `xarray`, `netCDF4`, `matplotlib`, and `cartopy`. Confirm it can read the forecast directory and write temporary files.

After you have an issued OceanGraph token, run this optional check on your **local machine**. It sends one Paper query with `top_k=1`. It prints status and troubleshooting hints while keeping the URL, token, response body, and any verification codes out of its output.

```bash
oceanskill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
python3 -B - "$oceanskill_dir/scripts" <<'PY'
import re
import sys
from urllib.parse import urlsplit

sys.path.insert(0, sys.argv[1])
from ocean_context_retriever import OceanGraphClient, _load_oceangraph_config

try:
    cfg = _load_oceangraph_config()
    url = urlsplit(cfg["base_url"])
    if url.scheme not in ("http", "https") or not url.hostname:
        raise SystemExit("Set OCEANGRAPH_BASE_URL to the API base supplied by the operator.")
    if not cfg["token"].strip():
        raise SystemExit("Set your issued OCEANGRAPH_TOKEN before this test.")
    client = OceanGraphClient(
        base_url=cfg["base_url"], token=cfg["token"],
        timeout=20, max_retries=1, auto_send_code=False,
    )
    result = client.search_paper(query="global ocean circulation", top_k=1)
    if not isinstance(result, dict) or not isinstance(result.get("route"), str):
        raise SystemExit("Unexpected response format. Confirm the API base and Paper search access with the operator.")
except Exception as exc:
    match = re.match(r"^OceanGraph HTTP (\d{3}):", str(exc))
    status = int(match.group(1)) if match else None
    hints = {
        401: "HTTP 401: verify that the token is valid and current.",
        403: "HTTP 403: ask the operator to verify the token permissions.",
        404: "HTTP 404: check the API base and whether Paper search is enabled.",
        429: "HTTP 429: wait or check your quota with the operator.",
    }
    raise SystemExit(hints.get(status, "OceanGraph check failed. Verify local settings, connectivity, TLS, and service status.")) from None
print("OceanGraph Paper search responded.")
PY
```

## 6. Run a forecast and request a complete report

On your **local machine**, replace the example initialization date with a day for which both NetCDF inputs are present. Select a lead for which you installed both weights. The command reuses complete validated fields if available and otherwise runs server preprocessing and inference.

```bash
oceanskill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
init_date="2026-08-29"
python3 -B "$oceanskill_dir/scripts/xihe_inference_engine.py" \
  --init-date "$init_date" --mode single --lead-days 1
```

A one-day lead from 2026-08-29 gives a target date of 2026-08-30. The expected XiHe output is six nonempty field files on the server. For visualization, evidence, and reporting together, send a prompt like this in Codex after replacing the dates and output path as needed.

> Use $oceanskill to create a Chinese South China Sea forecast report initialized on 2026-08-29 for a 1-day lead ending on 2026-08-30. Focus on sea surface temperature and surface salinity. Reuse valid XiHe outputs if available. Save the plan and report artifacts under /ABSOLUTE/PATH/TO/REPORTS.

Expect an execution plan, three figures, a Figure Interpretation Summary, an ocean-field summary JSON file, curated evidence and retrieval audit files, the Markdown/JSON report package, and the final Markdown report when all stages succeed. OceanGraph evidence for a full forecast uses the initialization date as the information cutoff. Complete reports require a supported historical comparison. By default, local artifacts go under `reports/` in the task working directory. An explicit output directory or `OCEAN_FORECAST_REPORTS_DIR` can change the root.

## 7. Troubleshoot

| Symptom | Check |
|---|---|
| Skill missing in Codex | Confirm that the installed directory contains `SKILL.md` directly. Check the Codex home used by the running app and start a fresh chat. |
| SSH prompts or fails | Verify the alias, trusted server fingerprint, account, port, SSH agent and key permissions. Test with `BatchMode=yes`. |
| Missing data, wrong tensor shape, or ONNX load failure | Check the initialization date, exact NetCDF variables and dimensions, grid and depth alignment, and the matching pair of model files for the selected lead. |
| Server reports an unknown `--date` argument | Confirm the two included adapters were copied to the exact locations above and rerun their help commands. |
| Figures fail to download | Verify `SERVER_DATA_DIR`, interpreter imports, Cartopy map assets, remote temporary-directory permissions, and local write access. |
| Evidence unavailable | Check the operator-issued base URL, token and service permissions. A successful Paper check does not establish News/Event access or a qualifying historical source. |
| Report validation fails | Correct missing summaries, dates, or historical evidence and preserve the report package's required table and comparison block. |
