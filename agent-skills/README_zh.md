# OceanGraph Agent Skill Pack

[English](README.md) | [简体中文](README_zh.md)

用自然语言向 Agent 描述海洋研究或预报目标。OceanGraph 提供一个统一入口和五个业务 Skill，覆盖证据检索、研究构思、主张核验与海洋预报。Codex 和 Claude Code 共用同一份 `SKILL.md` 任务指引。

下面分别展示研究与预报两段终端回放，使用当前 Skill 调用指令。

### 1. 研究证据与引用简报

<p align="center">
  <img src="../docs/assets/oceangraph-research-terminal.gif" alt="研究终端回放：oceangraph-research、论文证据与引用简报" width="92%">
</p>

### 2. XiHe 预报与区域图件

<p align="center">
  <img src="../docs/assets/oceangraph-forecast-terminal.gif" alt="预报终端回放：oceangraph-forecast、XiHe 结果与区域海温及海流图" width="92%">
</p>

## 从这里开始

1. 按下表选择想要的结果；也可以选择 `oceangraph`，由 Agent 分配任务。
2. [安装](#install)所选 Skill，并在仓库中准备 CLI。
3. 在仓库目录启动新的 Agent 会话，说明目标、区域、日期和已有输入。

### 按任务配置

Agent 会先检查现有配置，再询问当前操作缺少的输入。服务 Token 的申请和保存方式见 [API 申请与配置](../docs/README_zh.md#api-access)。

| 操作 | 需要准备的内容 |
| --- | --- |
| 论文／新闻检索、已有工作对比 | `OCEANGRAPH_API_BASE_URL` 与 `OCEANGRAPH_API_KEY`。 |
| 结构化假设生成或模型评估 | 已有 Workspace，以及所选流程需要的服务和模型配置。 |
| 覆盖缺口分析、观测规划 | 已保存的 Workspace 或 Hypothesis Card；按具体操作检查依赖。 |
| 本地分析与主张的关系验证 | Claim、数据集匹配、已批准分析计划和分析结果文件。 |
| 预报与绘图 | 预测需要 SSH、XiHe 模型和输入数据；复用已有结果绘图需要对应数据和绘图环境。 |

## 按目标选择 Skill

| 你想要…… | 选择 | 得到什么 |
| --- | --- | --- |
| 描述一个涉及多个任务的目标 | [`oceangraph`](oceangraph/SKILL.md) | 选择合适任务，衔接多个业务 Skill。 |
| 查论文／新闻、梳理主题或调查事件 | [`oceangraph-research`](oceangraph-research/SKILL.md) | 检索证据、带引用的综述、事件调查或趋势报告。 |
| 对比一个想法与已有工作 | [`oceangraph-idea-grounding`](oceangraph-idea-grounding/SKILL.md) | 已有工作对照、重叠风险和仍需补充证据的问题。 |
| 生成假设、检查覆盖缺口或规划观测 | [`oceangraph-idea-generate`](oceangraph-idea-generate/SKILL.md) | Hypothesis Card、Workspace 覆盖图或观测计划。 |
| 核验科学主张或已有批准的本地分析 | [`oceangraph-claim-check`](oceangraph-claim-check/SKILL.md) | 支持／反对证据与适用条件，或分析与主张关系的验证报告。 |
| 做预测、复用结果、绘图或准备预报报告 | [`oceangraph-forecast`](oceangraph-forecast/SKILL.md) | 预处理输入、XiHe 预报、区域／全球图件、数值摘要、背景证据或报告。 |

## 执行流程与证据

Agent 选择已有工具，读取保存的结果，再据此组织所需交付物。结构化任务保留各自的输入要求和产物格式。

| Skill | 执行路径 |
| --- | --- |
| `oceangraph` | 分配给对应业务 Skill，按需求衔接多个阶段。 |
| `oceangraph-research` | 论文／事件检索；快速证据、文献综述、事件调查和趋势报告流程。 |
| `oceangraph-idea-grounding` | 论文检索，或结构化任务 `ocean-hypothesis-grounding`。 |
| `oceangraph-idea-generate` | `ocean-hypothesis-generator`、`ocean-research-gap-map` 或 `ocean-observation-planner`，分别检查所需研究状态。 |
| `oceangraph-claim-check` | 文献检索／`ocean-claim-verifier`，或基于已批准分析产物的确定性验证 `ocean-data-validation`。 |
| `oceangraph-forecast` | 配置、预处理、预测／复用、绘图、背景检索及报告资源，按请求执行所需阶段。 |

`oceangraph-*` 是 Agent Skill 名称；原有十个 `ocean-*` 是通过 `oceangraph skill run` 调用的 CLI 任务。具体命令和参数见[使用说明](../docs/README_zh.md)。

### 流程深度

结构化研究流程支持 `--workflow-mode flash|standard|full`，CLI 默认 `standard`。按问题选择深度和检索预算，无需安装额外的 `*-full` Skill。预报使用独立的阶段和日期选项。

### Agent 会完成什么

- 查找或准备 CLI，检查任务所需输入。
- 加载本地配置，避免在回答中展示凭证。
- 执行选定操作，读取证据、研究状态或图件。
- 交付简报、对照、计划、验证或预报结果，并说明未完成的步骤。

## 运行前提

准备 Python 3.10+ 和仓库副本，在仓库根目录安装研究 CLI：

```bash
python3 -m pip install -e ./OceanGraph/oceangraph
```

Agent 组织回答使用宿主 Agent 的模型；CLI 中需要模型评估的流程还需单独配置模型服务。预报运行环境见[预报配置说明](oceangraph-forecast/SETUP.zh-CN.md)；安装 Skill 不会安装模型权重和输入数据。

<a id="install"></a>

## 安装与使用

### Git

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
```

下列命令均从仓库根目录执行。更新时先 `git pull`，再为安装命令加 `--replace`，备份并更新已安装版本。

### Claude Code

```bash
# 为当前项目安装一个业务 Skill。
python3 scripts/install-skills.py --agent claude --skill oceangraph-research

# 或安装统一入口及全部五个业务 Skill。
python3 scripts/install-skills.py --agent claude --skill oceangraph
```

项目级安装位置为 `.claude/skills/`；加 `--scope user` 可安装到用户级目录。Windows PowerShell 中将 `python3` 换成 `python`。

在仓库目录启动新的 Claude Code 会话，调用自己已安装的 Skill：

```text
/oceangraph-research 请带引用解释南海春季暖池的形成和消退。
/oceangraph-forecast 用我已有的南海预报文件绘制海温和海流。
```

### Codex

```bash
python3 scripts/install-skills.py --agent codex --skill oceangraph-research

# 或安装统一入口及全部五个业务 Skill。
python3 scripts/install-skills.py --agent codex --skill oceangraph
```

项目级安装位置为 `.agents/skills/`；加 `--scope user` 可安装到用户级目录。在仓库目录启动新的 Codex 会话，调用自己已安装的 Skill：

```text
$oceangraph-research 请带引用解释南海春季暖池的形成和消退。
$oceangraph-forecast 用我已有的南海预报文件绘制海温和海流。
```

可将示例名称替换为表中其他业务 Skill。若需要自动准备 CLI 和加载本地 `.env`，使用[主页快速开始](../README_zh.md#quick-start)中的连接脚本。自行启动 Agent 时，请导出所需配置，或使用[附属文档](../docs/README_zh.md)中的项目 CLI 启动器。

## 设计说明

- 使用安装器，以便将共用研究参考文件一并装入各个 Skill。`_shared/` 是资源目录，不是额外的 Skill。
- `agents/openai.yaml` 是 Codex 的可选元数据；Claude Code 直接读取 `SKILL.md`。
- 凭证、模型／数据和运行产物保存在 `agent-skills/` 之外。
- 预报保留为一个支持多任务的 Skill，可分别选择预测、绘图或报告。

[详细用法与动图](../docs/README_zh.md) · [返回主页](../README_zh.md)
