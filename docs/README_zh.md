# OceanGraph 详细使用指南

[English](README.md) · [项目首页](../README_zh.md) · [Skill 使用指南](../agent-skills/README_zh.md)

本文集中说明配置、安装参数、CLI 与预报脚本。初次通过 Agent 使用，请先完成[首页快速开始](../README_zh.md#quick-start)。以下命令从仓库根目录执行，Shell 示例面向 Linux/macOS；Windows 的 Python 命令可将 `python3` 换为 `python`。

[基础配置](#api-access) · [安装选项](#installation) · [独立 CLI](#cli) · [研究工作流](#research-workflows) · [预报与报告](#forecast) · [输出与排错](#outputs)

<a id="api-access"></a>

## 基础配置：检索、模型与预报

三类配置服务于不同阶段：

| 使用场景 | 所需配置 |
| --- | --- |
| 论文／新闻检索，含预报背景检索 | `OCEANGRAPH_API_BASE_URL`、`OCEANGRAPH_API_KEY`。 |
| 宿主 Agent 综合检索结果 | 使用 Codex 或 Claude Code 已配置的模型。 |
| CLI 内部的模型科学评估 | 同时设置 `OCEANGRAPH_LLM_BASE_URL`、`OCEANGRAPH_LLM_API_KEY`、`OCEANGRAPH_LLM_MODEL`。 |
| 新的 XiHe 预测 | SSH 访问、模型部署、权重和输入数据，见[预报配置指南](../agent-skills/oceangraph-forecast/SETUP.zh-CN.md)。 |
| 已有结果绘图 | 预报文件和绘图环境；可按需配置背景检索。 |

### 申请检索 Token

打开 [Token 申请页面](https://oceangraph.zjukg.cn/quick-start/)，完成邮箱验证。首次配置时，从根目录 `.env.example` 创建 `.env`；已有文件时保留原配置。填写：

```dotenv
OCEANGRAPH_API_BASE_URL=https://oceangraph.zjukg.cn
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

也可在[安装 CLI](#cli)后使用邮箱验证码脚本：

```bash
python3 scripts/get-api-token.py --base-url https://oceangraph.zjukg.cn --email YOUR_EMAIL --send-code
python3 scripts/get-api-token.py --base-url https://oceangraph.zjukg.cn --email YOUR_EMAIL --get-token
```

只有 `--send-code` 会请求发送邮件；`--get-token` 隐藏输入验证码，将地址和 Token 保存到本地 `.env`，不会打印 Token。

### 配置结构化评估使用的模型

仅在所选 CLI 工作流需要模型评估时添加：

```dotenv
OCEANGRAPH_LLM_BASE_URL=https://your-provider.example/v1
OCEANGRAPH_LLM_API_KEY=YOUR_MODEL_KEY
OCEANGRAPH_LLM_MODEL=YOUR_MODEL_NAME
```

模型地址使用兼容 OpenAI API 的服务基址，不包含 `/chat/completions`。直接检索与宿主 Agent 综合无需这三项。

### 配置如何加载

- 连接脚本加载根目录 `.env`，并传给启动的 Agent。
- 项目 CLI 启动器 `./OceanGraph/scripts/oceangraph-local` 同样加载根目录 `.env`；没有该文件时兼容 `OceanGraph/.env`。
- 安装后的 `oceangraph` 命令读取已导出的环境变量。
- `scripts/forecast.py` 加载根目录 `.env`，也可用 `OCEANGRAPH_ENV_FILE` 指定配置文件。

旧名称 `OCEANGRAPH_BASE_URL`、`OCEANGRAPH_TOKEN` 仍兼容；正式名称有值时优先使用正式名称。

<a id="installation"></a>

## 安装与连接选项

常规 Agent 安装见 [Skill 安装指南](../agent-skills/README_zh.md#install)。连接脚本和 Skill 安装器承担不同工作：

| 工具 | 作用 | 常用选项 |
| --- | --- | --- |
| `OceanGraph/scripts/connect-codex.py` / `connect-claude.py` | 准备 Python 环境与 CLI、安装 Skills、加载配置并启动 Agent。 | `--setup-only`、`--python`、`--env-file`、`--skill`、`--replace-skill`。 |
| `scripts/install-skills.py` | 向选定位置安装 Skills 与共享参考文件。 | `--agent`、`--skill`、`--all`、`--scope`、`--project-dir`、`--destination`、`--replace`。 |

```bash
# 仅准备环境，使用已有 Python 解释器，不启动 Agent。
python3 OceanGraph/scripts/connect-codex.py --setup-only --python /PATH/TO/PYTHON --skill oceangraph

# 为 Claude Code 安装全部 Skills。
python3 scripts/install-skills.py --agent claude --all

# 用户级安装或更新一个 Skill，先备份有差异的版本。
python3 scripts/install-skills.py --agent claude --skill oceangraph-forecast --scope user --replace
```

`oceangraph` 统一入口会一并安装五个业务 Skill。项目级位置为 `.agents/skills/`（Codex）与 `.claude/skills/`（Claude Code）。用户级安装分别尊重 `CODEX_HOME` 与 `CLAUDE_CONFIG_DIR`。

`--project-dir` 指定安装目标项目，`--destination` 直接指定 Skills 目录。连接脚本的 Agent 参数放在 `--` 后。更新时，安装器使用 `--replace`，连接脚本使用 `--replace-skill`。

<a id="cli"></a>

## 独立 CLI：安装与检索

只用 CLI 无需安装 Codex 或 Claude Code。推荐 Python 3.10+；在仓库根目录安装：

```bash
python3 -m pip install -e ./OceanGraph/oceangraph
```

按[基础配置](#api-access)准备 `.env` 后，可使用项目启动器：

```bash
# 查论文。
./OceanGraph/scripts/oceangraph-local search-papers --query "coral bleaching" --top-k 5

# 查新闻事件。
./OceanGraph/scripts/oceangraph-local search-events --query "marine heatwave" --top-k 5

# 同时检索论文与新闻。
./OceanGraph/scripts/oceangraph-local search-evidence --query "marine heatwave impacts on coral bleaching" --top-k 5

# 查看结构化任务及其参数。
./OceanGraph/scripts/oceangraph-local skill list
./OceanGraph/scripts/oceangraph-local skill run --help
```

Linux/macOS 启动器会优先使用连接脚本准备的 `OceanGraph/.venv`；没有时使用可用的系统 Python。安装后的 `oceangraph` 命令也可执行同样的子命令，但需先导出环境变量。

处理 PDF 或本地经典 NetCDF 时，可安装相应可选依赖：

```bash
python3 -m pip install -e './OceanGraph/oceangraph[full]'
```

PDF 需包含可提取文本；扫描件需先 OCR。NetCDF 适配的文件要求见[技术交接文档](../OceanGraph/docs/HANDOFF.md)。

<a id="research-workflows"></a>

## 研究工作流与参数

### Agent Skill 与 CLI 预设的对应

`oceangraph-*` 是宿主 Agent 的 Skill 名称；`skill run` 使用 `ocean-*` 结构化预设。普通自然语言回答与结构化任务产物应分别核对。

| Agent Skill | 对应工具或 CLI 预设 |
| --- | --- |
| `oceangraph` | 选择并组合业务 Skills。 |
| `oceangraph-research` | `search-papers` / `search-events` / `search-evidence`；`ocean-quick-evidence`、`ocean-literature-review`、`ocean-event-investigator`、`ocean-trend-report`。 |
| `oceangraph-idea-grounding` | `ocean-hypothesis-grounding`。 |
| `oceangraph-idea-generate` | `ocean-hypothesis-generator`、`ocean-research-gap-map`、`ocean-observation-planner`。 |
| `oceangraph-claim-check` | `ocean-claim-verifier`、`ocean-data-validation`。 |
| `oceangraph-forecast` | 预测、绘图、背景检索脚本及报告准备工具。 |

十个结构化预设保留各自的输入要求。覆盖分析需要已有研究状态，观测规划需要已保存的假设，分析验证需要相应文件与已批准分析。Agent 调用示例见 [Skill 使用指南](../agent-skills/README_zh.md#examples)。

### 常用选项

| 选项 | 含义 |
| --- | --- |
| `--top-k` | 请求的匹配条数，不是 API 调用次数。 |
| `--time-range` / `--start-date` / `--end-date` | 检索时间筛选；实际支持以所选命令 `--help` 为准。 |
| `--workflow-mode flash\|standard\|full` | 结构化研究的工作深度，默认 `standard`；预报使用独立参数。 |
| `--max-requests` | 当前任务的检索请求上限，模型调用另计。 |
| `--workspace-id` / `--card-id` | 选择已有研究状态或假设卡。 |
| `--hypothesis-count` | 假设数量，CLI 默认 3。 |
| `OCEANGRAPH_TIMEOUT` | 检索 HTTP 请求超时。 |
| `OCEANGRAPH_RUNS_DIR` / `OCEANGRAPH_WORKSPACES_DIR` | 运行记录与研究状态目录。 |

<a id="forecast"></a>

## 预报、绘图与报告

先按[预报配置指南](../agent-skills/oceangraph-forecast/SETUP.zh-CN.md)准备所需阶段。预测使用 `OFR_SSH_*`、`XIHE_BASE_DIR`、`XIHE_PYTHON_PATH`；绘图还需 `SERVER_DATA_DIR` 与 `SERVER_PYTHON`，可以使用同一服务器。

### 新的预测

```bash
# 单次预测。
python3 scripts/forecast.py predict --init-date 2024-03-20 --mode single --lead-days 1

# 批量预测。
python3 scripts/forecast.py predict --init-date 2024-03-20 --mode batch --num-days 3
```

日期须替换为服务器具备输入数据的起报日期。XiHe 执行全球推理，区域范围在绘图阶段裁剪。

### 区域绘图与背景证据

```bash
python3 scripts/forecast.py plot --init 2024-03-20 --lead 1 --target 2024-03-21 --region-name "South China Sea" --region-slug south_china_sea --bbox 105 121 3 24
python3 scripts/forecast.py context --init-date 2024-03-20 --target-date 2024-03-21 --region-name "South China Sea"
```

单日绘图生成三类 PNG：海温、海面高度与表层海流、阈值分布，并保存数值摘要。多日报告逐日收集摘要；全球演变绘图接口不接收区域 bbox 参数。

### 准备报告

报告正文由当前 Agent 撰写，使用经校验的预报结果、图件、数值摘要及背景来源。Python 准备入口、输入要求和数值校验见[报告参考](../agent-skills/oceangraph-forecast/references/report.md)。图件与报告默认保存在当前工作目录的 `reports/`，可通过 `OCEAN_FORECAST_REPORTS_DIR` 指定。

<a id="outputs"></a>

## 查看输出与排查问题

检索运行记录与研究状态分别保存到配置的 runs 和 workspaces 目录；以命令返回的实际路径为准。检查引用来源、任务状态及未完成阶段，再决定是否补查或继续分析。

| 情况 | 检查方向 |
| --- | --- |
| 提示缺少检索 Token | 检查根目录 `.env` 和配置加载方式；直接运行 `oceangraph` 时需导出变量。 |
| Agent 找不到 Skill | 确认安装目标和当前项目一致，安装后启动新会话；按所用 Agent 使用 `$` 或 `/`。 |
| 提示已安装 Skill 存在差异 | 审阅修改后，安装器加 `--replace`，连接脚本加 `--replace-skill`。 |
| 结构化任务缺少模型或研究输入 | 对照所选任务补齐模型配置、Workspace、假设卡或批准后的分析产物。 |
| 预报或绘图缺少文件 | 核对起报日期、目标日期、服务器路径和已完成阶段，参见[预报排错指南](../agent-skills/oceangraph-forecast/SETUP.zh-CN.md)。 |

研究与预报动图见[项目首页](../README_zh.md#knowledge)。会话、Web 接口和维护模块说明见[技术交接文档](../OceanGraph/docs/HANDOFF.md)。
