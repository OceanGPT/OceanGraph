# OceanSkill 外发版配置指南

本目录提供 Codex skill、三份空白配置文件和 XiHe Linux 适配脚本。请自行准备 Linux 服务器、XiHe 权重和输入数据，并向 OceanGraph 服务运营方申请访问。只使用某个阶段时，完成对应阶段的配置即可。

## 1. 在 macOS 或 Linux 上安装

使用支持本地执行的 Codex，准备 Python 3.10 或更高版本以及 OpenSSH 的 `ssh` 和 `scp`。在仓库中找到直接包含 `SKILL.md` 的 `oceanskill` 目录。把下方的 `/ABSOLUTE/PATH/TO/REPOSITORY/oceanskill` 换成该目录的绝对路径。命令优先使用已设置的 `CODEX_HOME`，否则使用 `~/.codex`。如有同名 skill，命令会先将它移到技能发现目录之外的备份位置。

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

安装后新开 Codex 对话，用 `$oceanskill` 调用。安装目录应位于 Codex 运行时实际使用的 home 下，即 `skills/oceanskill`。如果仅在终端设置了 `CODEX_HOME`，从其他位置启动的 Codex 桌面应用可能仍使用默认目录。

## 2. 配置 SSH 别名

在本机 `~/.ssh/config` 中添加一个不带点或冒号的短别名。将 `YOUR_SERVER_FQDN_OR_IP`、`YOUR_LINUX_USER`、`YOUR_PRIVATE_KEY_FILENAME` 和端口替换为自己的连接信息，按服务器的正常授权流程安装对应的**公钥**。

```sshconfig
Host oceanskill-xihe
    HostName YOUR_SERVER_FQDN_OR_IP
    User YOUR_LINUX_USER
    Port 22
    IdentityFile ~/.ssh/YOUR_PRIVATE_KEY_FILENAME
    IdentitiesOnly yes
```

在本机终端运行 `ssh oceanskill-xihe true`。首次连接时，先向服务器管理员核对服务器指纹再接受。然后运行 `ssh -o BatchMode=yes oceanskill-xihe true`，确认可以无交互连接。若私钥有口令，先将它载入本机 SSH agent。可视化使用独立服务器时，另外设置并检查一个别名。

## 3. 在 Linux 服务器部署 XiHe

以下示例使用独立部署目录、Linux x86_64、Git 和带 `venv` 的 Python 3.11。skill 安装目录、远端部署目录和解释器路径建议避开空格和 shell 元字符，因为现有调度脚本会把这些路径传给 shell。示例在新检出的上游代码中安装随包附带的适配脚本，替换上游的示例推理入口。参考部署使用已有的 Python 3.9.18 环境。下方固定版本的 CPU 安装示例用于新建 Python 3.11 环境，请按第 5 节检查自己的解释器和资源。 [固定版本的 XiHe 安装说明和权重下载](https://github.com/Ocean-Intelligent-Forecasting/XiHe-GlobalOceanForecasting/blob/2df64a13d0e08f08d238e33ae3e9be30519d329a/README.md) · [PyTorch CPU 安装说明](https://pytorch.org/get-started/previous-versions/#v220)

在参考 Linux 环境中，一次完整的全球 CPU 推理实测进程内存峰值约为 32.4 GiB。请为模型、预处理和系统留足内存及临时磁盘空间，先用一个时效验证。并行运行多日预报需要额外内存。

在**本机**上传两个适配脚本，然后进入服务器。

```bash
oceanskill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
ssh oceanskill-xihe 'mkdir -p "$HOME/oceanskill-xihe/adapters"'
scp "$oceanskill_dir/server/xihe/preprocess_xihe_data.py" \
    "$oceanskill_dir/server/xihe/inference.py" \
    oceanskill-xihe:oceanskill-xihe/adapters/
ssh oceanskill-xihe
```

在 **Linux 服务器**终端执行以下命令。若相同仓库目录已经存在，请另选目录，或按现有部署路径调整后执行。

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

通过固定版本的上游 README 下载模型。每个预报时效 `N` 都需要 `models/` 中的两份 ONNX 文件。上游提供 1–10 天权重，实际可用时效取决于是否已安装对应的两份文件。从同一版本的上游发行资源取得归一化和掩膜文件。将 `normalize_mean_50.npz`、`normalize_std_50.npz`、`mask_surface.npy`、`mask_deep.npy` 下载到 `src/`。Git 检出已提供 `data_process.py`、`data.yaml` 和两份 `mercator_*.npy` 坐标文件。适配脚本依赖部署根目录下固定的 `XiHe-GlobalOceanForecasting` 子目录名。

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

`input_data/` 中的两份 NumPy 文件由预处理脚本生成。请从数据提供方获取起报日期的海洋初始场和 10 米风场。业务 GLO12 可从 Copernicus Marine 的分析和预报产品入手，GLORYS12 是上游模型参考的再分析数据。IFS Open Data 提供滚动更新的实时 GRIB2 数据，需将风场转换为 NetCDF。历史日期请使用自己有权访问的档案。 [Copernicus 业务 GLO12](https://data.marine.copernicus.eu/product/GLOBAL_ANALYSISFORECAST_PHY_001_024/description) · [Copernicus GLORYS12](https://data.marine.copernicus.eu/product/GLOBAL_MULTIYEAR_PHY_001_030/description) · [ECMWF IFS Open Data](https://www.ecmwf.int/en/forecasts/datasets/open-data)

整理后的 GLO12 文件必须使用模型的 **2041 × 4320** 网格，经纬度顺序与 `src/mercator_lat.npy`、`src/mercator_lon.npy` 一致。使用一维 `latitude` 和 `longitude` 坐标，并使选用的深度层与模型匹配。适配脚本使用从 0 开始的深度索引 `0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 21` 和 `22–32`。选出的 23 层与 XiHe 模型深度的偏差须在 0.01 m 内。

| 输入文件 | 必需的数据和单位 |
|---|---|
| `GLO12_YYYYMMDD.nc` | `thetao`（°C）、`so`（实用盐度）、`uo` 和 `vo`（m/s）。选取时间记录后，变量的维度顺序为 `depth, latitude, longitude`，至少提供 33 个按正确顺序排列的深度层。`zos`（m）的维度为 `latitude, longitude`。适配脚本用 `thetao` 第一层生成 SST。 |
| `IFS_YYYYMMDD.nc` | 10 米东西向和南北向风速（m/s），变量名为 `sowinu10`、`sowinv10`，或 `u10`、`v10`。适配脚本会把风场线性插值到海洋网格。提供覆盖全球的规则经度网格，纬度轴覆盖整个海洋网格。适配脚本接受 0–360° 或 −180–180° 经度，并在周期边界做插值。覆盖不完整或插值后出现非有限风速时会报错。 |

如有 `time_counter` 或 `time` 维度，脚本使用首条记录，请将起报状态放在该记录中。若 IFS 风场仍为三维，脚本会沿第一维取平均。第一维为 `valid_time` 时，所有记录均应属于预期的平均时段。数据提供方的变量排列或单位不同时，先整理和转换。适配脚本会生成形状为 `(1, 52, 2041, 4320)` 和 `(1, 48, 2041, 4320)` 的两个 float32 张量。推理生成 `<init>_lead<N>d_<target>_<var>.nc`，字段为 `sst`、`thetao`、`so`、`zos`、`uo`、`vo`。输出时间坐标为目标日期。四个次表层变量含 23 个深度层，SST 和海表高度按表层场保存。

可视化解释器需要 NumPy、xarray、NetCDF 读取后端、Matplotlib 和 Cartopy。若服务器首次绘图时无法联网，请提前准备 Cartopy 所需的 Natural Earth 地图资源。使用独立绘图服务器时，请让该服务器能从配置的 `SERVER_DATA_DIR` 读取预报数据，并准备可写的临时目录。

## 4. 填写本机三份配置文件

部署后回到本机终端，用文本编辑器修改已安装的配置副本。服务器路径填写 Linux 上实际存在的绝对路径，并用 Python 字符串表示。示例部署的根目录和解释器路径可从自己的 Linux home 目录确认。OceanGraph 请向实际使用的 **Paper/Wiki 和 News/Event 检索服务**运营方申请访问权限，取得 API 基础地址及支持这两个检索路由的令牌。申请入口和访问条件以运营方提供的信息为准。

| `scripts/` 中的文件 | 要填写的设置 |
|---|---|
| `predictor_config.py` | `OFR_SSH_HOST` 填 `"oceanskill-xihe"`。 `XIHE_BASE_DIR` 填 Linux 上 `oceanskill-xihe` 的绝对路径，`XIHE_PYTHON_PATH` 填其中 `.venv/bin/python` 的绝对路径。 |
| `visualizer_config.py` | `OFR_SSH_HOST` 填可视化服务器的 SSH 别名。 `SERVER_DATA_DIR` 填该服务器上 `XiHe-GlobalOceanForecasting/output_data` 的绝对路径，`SERVER_PYTHON` 填绘图解释器的绝对路径。共用服务器时可沿用相同的别名和解释器。 |
| `retriever_config.py` | `OCEANGRAPH_BASE_URL` 填服务运营方提供的 API 基础地址，不含检索路由后缀。 `OCEANGRAPH_TOKEN` 填自己申请的令牌。 |

使用 SSH 别名时，两份 Python 配置中的 `OFR_SSH_PORT`、`OFR_SSH_USER`、`OFR_SSH_KEY` 可留空，由 OpenSSH 读取本机 SSH 配置。直接使用 IPv4 地址或完整域名时，在相应 Python 文件中填写主机、用户名、本机私钥路径，以及非 22 的端口。

同一设置在 Python 文件中填写非空值后，优先于同名环境变量。若采用环境变量，请将模板中的对应项留空，并确保运行 skill 的 Codex 进程能够读取这些变量。skill 不会自动加载 `.env`。预测和可视化使用不同服务器时，分别填写各自的 Python 配置文件。

若 OceanGraph 运营方使用邮箱验证，请按其流程申请令牌。客户端支持 `OCEANGRAPH_EMAIL`、`OCEANGRAPH_EMAIL_CODE`，以及运营方要求时的 `OCEANGRAPH_NAME`、`OCEANGRAPH_ORGANIZATION` 和 `OCEANGRAPH_USE_CASE`。如需用客户端主动申请验证码，先填写运营方提供的基础地址，再运行 `python3 -B "$oceanskill_dir/scripts/ocean_context_retriever.py" --send-code "YOUR_EMAIL"`，把邮箱占位符换成自己的邮箱，并使用下方本机命令定义的 `oceanskill_dir`。将 `OCEANGRAPH_EMAIL` 填成同一地址。将收到的验证码填入 `OCEANGRAPH_EMAIL_CODE`，客户端会在检索时换取内存中的令牌。`OCEANGRAPH_AUTO_SEND_CODE` 保持空白或关闭。令牌和私钥路径只存入本地配置。

```bash
oceanskill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
chmod 600 "$oceanskill_dir/scripts/predictor_config.py" \
          "$oceanskill_dir/scripts/visualizer_config.py" \
          "$oceanskill_dir/scripts/retriever_config.py"
```

## 5. 检查安装和访问

在**本机**运行以下命令。帮助命令和单元测试不会启动预报或连接真实服务。本机没有可选的科学计算库时，依赖这些库的测试可能跳过。

```bash
oceanskill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
python3 -B "$oceanskill_dir/scripts/xihe_inference_engine.py" --help
python3 -B "$oceanskill_dir/scripts/visualizer.py" --help
python3 -B -m unittest discover -s "$oceanskill_dir/tests"
```

用 `ssh -o BatchMode=yes ALIAS true` 分别检查已配置的服务器别名，将 `ALIAS` 换成实际值。对于上述 XiHe 示例，在 **Linux 服务器**终端将 `YYYYMMDD` 和 `lead_day` 换成已经准备好输入与权重的起报日和时效，再运行以下命令。命令检查权限、模型文件、依赖，以及输入网格、深度和字段的元数据，不执行预处理或推理。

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

若使用独立可视化服务器，检查其 Python 可以导入 `numpy`、`xarray`、`netCDF4`、`matplotlib` 和 `cartopy`，并确认能读取预报数据、写入临时文件。

拿到自己的 OceanGraph 令牌后，可以在**本机**执行以下可选检查。它只发送一条 `top_k=1` 的 Paper 查询，输出状态和故障提示，省略地址、令牌、响应正文和验证码。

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
        raise SystemExit("请将 OCEANGRAPH_BASE_URL 设为运营方提供的 API 基础地址。")
    if not cfg["token"].strip():
        raise SystemExit("请先填入自己申请的 OCEANGRAPH_TOKEN。")
    client = OceanGraphClient(
        base_url=cfg["base_url"], token=cfg["token"],
        timeout=20, max_retries=1, auto_send_code=False,
    )
    result = client.search_paper(query="global ocean circulation", top_k=1)
    if not isinstance(result, dict) or not isinstance(result.get("route"), str):
        raise SystemExit("响应格式不符，请向运营方核对 API 基础地址和 Paper 检索权限。")
except Exception as exc:
    match = re.match(r"^OceanGraph HTTP (\d{3}):", str(exc))
    status = int(match.group(1)) if match else None
    hints = {
        401: "HTTP 401：请确认令牌有效且未过期。",
        403: "HTTP 403：请运营方核对令牌权限。",
        404: "HTTP 404：请检查 API 基础地址及 Paper 检索是否已启用。",
        429: "HTTP 429：请稍后重试，或向运营方核对配额。",
    }
    raise SystemExit(hints.get(status, "OceanGraph 检查失败，请核对本地配置、网络、TLS 和服务状态。")) from None
print("OceanGraph Paper 检索已响应。")
PY
```

## 6. 运行单日预报并生成完整报告

在**本机**将示例起报日换成已经准备好两份 NetCDF 输入的日期，选择已安装两份模型权重的时效。命令会复用通过校验的现有结果。如果没有可用结果，则在服务器执行预处理和推理。

```bash
oceanskill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
init_date="2026-08-29"
python3 -B "$oceanskill_dir/scripts/xihe_inference_engine.py" \
  --init-date "$init_date" --mode single --lead-days 1
```

2026-08-29 起报、提前期 1 天，对应目标日 2026-08-30。正常完成后，服务器应有六份非空字段文件。需要同时生成可视化、证据和报告时，在 Codex 发送类似以下请求，并按实际情况替换日期和输出目录。

> 用 $oceanskill 生成 2026-08-29 起报、提前期 1 天、目标日 2026-08-30 的南海中文预报报告，重点是海表温度和表层盐度。若有通过校验的 XiHe 结果，请复用。把执行计划和报告工件保存到 /ABSOLUTE/PATH/TO/REPORTS。

各阶段成功后，本机应有执行计划、三张图、图件解读、海洋场摘要 JSON、筛选后的证据和检索审计、Markdown/JSON 报告包及最终 Markdown 报告。完整报告的 OceanGraph 信息截止日为起报日，并需要一项有证据支持的历史比较。本地工件默认写入任务工作目录下的 `reports/`，可用明确的输出目录或 `OCEAN_FORECAST_REPORTS_DIR` 更改。

## 7. 常见问题

| 现象 | 检查项 |
|---|---|
| Codex 找不到 skill | 确认安装目录直接包含 `SKILL.md`，核对运行中的 Codex 实际使用的 home，然后新开对话。 |
| SSH 询问口令或连接失败 | 核对别名、服务器指纹、账号、端口、SSH agent 和密钥权限，用 `BatchMode=yes` 验证。 |
| 找不到数据、张量形状错误或 ONNX 加载失败 | 核对起报日、NetCDF 变量和维度、网格和深度顺序，以及相应时效的两份权重。 |
| 服务器提示不认识 `--date` | 确认随包提供的两个适配脚本已复制到上述准确位置，再运行帮助命令。 |
| 图件下载失败 | 检查 `SERVER_DATA_DIR`、服务器 Python 依赖、Cartopy 地图资源、远端临时目录权限和本机写权限。 |
| 证据检索不可用 | 核对运营方提供的地址、令牌和权限。Paper 检查成功后，News/Event 权限和合格的历史来源还需分别确认。 |
| 报告校验失败 | 补齐摘要、修正日期或历史证据，保留报告包要求的数值表和历史比较段落。 |
