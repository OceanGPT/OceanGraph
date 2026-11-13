# OceanGraph 使用指南

[主页](../README_zh.md) · [Skill 目录](../agent-skills/README_zh.md)

<a id="api-access"></a>

## API 申请与配置

打开 [OceanGraph API Token 申请页面](http://111.228.56.206:8688/)，完成邮箱验证并复制 Token。也可在安装 CLI 后使用下面的邮箱验证码脚本。仅显式的 `--send-code` 会请求发送邮件；`--get-token` 隐藏输入验证码，并将地址和 Token 写入本地 `.env`，不会打印 Token。

```bash
python3 -m pip install -e ./OceanGraph/oceangraph
python3 scripts/get-api-token.py --base-url http://111.228.56.206:8688 --email YOUR_EMAIL --send-code
python3 scripts/get-api-token.py --base-url http://111.228.56.206:8688 --email YOUR_EMAIL --get-token
```

研究检索和预报背景检索共用 `OCEANGRAPH_API_BASE_URL`、`OCEANGRAPH_API_KEY` 以及 HTTP 客户端。旧的 `OCEANGRAPH_BASE_URL`、`OCEANGRAPH_TOKEN` 仍兼容；两者都有值时使用正式名称。模型科学判定工作流按需设置 `OCEANGRAPH_LLM_BASE_URL`、`OCEANGRAPH_LLM_API_KEY`、`OCEANGRAPH_LLM_MODEL`，直接检索和宿主 Agent 综合无需这三项。

## 六个入口与现有 CLI 的对应

| Skill | 任务／工具 |
| --- | --- |
| `oceangraph` | 选择并组合下列任务。 |
| `oceangraph-research` | 检索 `search-papers` / `search-events` / `search-evidence`；结构化预设 `ocean-quick-evidence`、`ocean-literature-review`、`ocean-event-investigator`、`ocean-trend-report`。 |
| `oceangraph-idea-grounding` | 已有工作对比预设 `ocean-hypothesis-grounding`。 |
| `oceangraph-idea-generate` | `ocean-hypothesis-generator`、`ocean-research-gap-map`、`ocean-observation-planner`。 |
| `oceangraph-claim-check` | `ocean-claim-verifier`；已批准分析验证 `ocean-data-validation`。 |
| `oceangraph-forecast` | 预测、绘图和背景检索脚本；Python 报告准备、校验与保存。 |

`oceangraph-*` 是 Agent Skill 名称；CLI 的 `skill run` 使用右侧的 `ocean-*` 预设 ID。原来的十个预设继续保留。Workspace、假设卡及数据分析前置条件按原工作流检查，不能将普通对话回答冒充结构化产物。

## 安装与连接参数

```bash
# Install one selected task for a project:
python3 scripts/install-skills.py --agent codex --skill oceangraph-idea-grounding
# Install the whole pack for Claude Code:
python3 scripts/install-skills.py --agent claude --all
# User-level install; update changed versions with backup:
python3 scripts/install-skills.py --agent claude --skill oceangraph-forecast --scope user --replace
# Prepare without starting an agent, using an existing Python environment:
python3 OceanGraph/scripts/connect-codex.py --setup-only --python /PATH/TO/PYTHON --skill oceangraph
```

项目级目标是 `.agents/skills/`（Codex）或 `.claude/skills/`（Claude Code）。用户级 Codex 安装尊重 `CODEX_HOME`，Claude Code 安装尊重 `CLAUDE_CONFIG_DIR`。安装器 `--project-dir` 可指定项目，`--destination` 可指定技能目录；`--replace` 先备份再更新。连接脚本另支持 `--env-file`、`--replace-skill`，Agent 自身参数放在 `--` 后。

## CLI 与参数

```bash
./OceanGraph/scripts/oceangraph-local search-papers --query "coral bleaching" --top-k 5
./OceanGraph/scripts/oceangraph-local search-events --query "marine heatwave" --top-k 5
./OceanGraph/scripts/oceangraph-local skill list
./OceanGraph/scripts/oceangraph-local skill run --help
```

| 选项 | 含义 |
| --- | --- |
| `--top-k` | 请求的匹配条数，不是 API 调用次数。 |
| `--time-range` / `--start-date` / `--end-date` | 检索时间筛选，实际可用选项以对应命令 `--help` 为准。 |
| `--workflow-mode flash|standard|full` | 结构化任务的工作深度；默认 standard。 |
| `--max-requests` | 当前任务的检索请求上限，模型调用另计。 |
| `--workspace-id` / `--card-id` | 选择已有研究状态或假设卡。 |
| `--hypothesis-count` | 假设生成数量，CLI 默认 3。 |
| `OCEANGRAPH_TIMEOUT` | HTTP 请求超时。 |
| `OCEANGRAPH_RUNS_DIR` / `OCEANGRAPH_WORKSPACES_DIR` | 研究运行记录和状态目录。 |

项目启动器加载根目录 `.env`，没有该文件时兼容 `OceanGraph/.env`。安装后的 `oceangraph` 命令读取导出的环境变量。结构化参数和输入的完整说明见 [HANDOFF](../OceanGraph/docs/HANDOFF.md)。

## Agent 使用例子

以下写在 Agent 对话框中；Claude Code 将开头的 `$` 换为 `/`。

```text
$oceangraph-research Find papers on marine heatwave prediction and save a cited review.
$oceangraph-idea-grounding Check prior work on nighttime cooling rate as a coral bleaching predictor.
$oceangraph-idea-generate Inspect coverage gaps in this Workspace, then generate testable hypotheses.
$oceangraph-claim-check Find support and counterexamples for this ocean-science claim.
$oceangraph-forecast Use existing South China Sea forecast files to plot SST and currents; do not run new inference.
$oceangraph-forecast Prepare a report from these validated forecasts, figures and historical sources.
```

## 预报、绘图与报告

完整配置见[预报指南](../agent-skills/oceangraph-forecast/SETUP.zh-CN.md)。预测使用 `OFR_SSH_*`、`XIHE_BASE_DIR`、`XIHE_PYTHON_PATH`；绘图还需 `SERVER_DATA_DIR`、`SERVER_PYTHON`，可以与预测使用同一服务器。脚本入口加载根目录 `.env`。

```bash
python3 scripts/forecast.py predict --init-date 2024-03-20 --mode single --lead-days 1
python3 scripts/forecast.py predict --init-date 2024-03-20 --mode batch --num-days 3
python3 scripts/forecast.py plot --init 2024-03-20 --lead 1 --target 2024-03-21 --region-name "South China Sea" --region-slug south_china_sea --bbox 105 121 3 24
python3 scripts/forecast.py context --init-date 2024-03-20 --target-date 2024-03-21 --region-name "South China Sea"
```

日期应换成服务器有输入的数据日期。XiHe 总是全球推理，区域在绘图时裁剪。单日流程生成三张 PNG：海温、海面高度与表层海流、阈值分布，并保存数值摘要。多日报告逐日收集摘要；全球演变绘图接口没有区域 bbox 参数。

报告的 Python 入口、输入与数值校验见[报告参考](../agent-skills/oceangraph-forecast/references/report.md)，正文由当前 Agent 撰写。图件与报告默认位于当前工作目录的 `reports/`，可用 `OCEAN_FORECAST_REPORTS_DIR` 指定。

## 效果展示

### 科研检索与带来源的简报

Codex 使用 `$oceangraph-research`，Claude Code 使用 `/oceangraph-research`。动图展示当前检索命令、来源核对和带引用的研究简报。

![OceanGraph 研究终端回放](assets/oceangraph-research-terminal.gif)

### XiHe 预报与区域绘图

Codex 使用 `$oceangraph-forecast`，Claude Code 使用 `/oceangraph-forecast`。回放使用以 2024-03-20 起报、目标为 2024-03-21 的已有真实产物，展示当前预测和绘图入口、南海海温图及海面高度与表层海流图。

![OceanGraph 预报终端回放](assets/oceangraph-forecast-terminal.gif)

两张终端回放使用已有真实运行产物和当前 Skill 指令，等待时间已压缩。
