# OceanGraph Agent Skills 使用指南

[English](README.md) · [项目首页](../README_zh.md) · [配置与 CLI](../docs/README_zh.md)

OceanGraph 提供一个统一入口和五个业务 Skill，供 Codex 与 Claude Code 调用。本文帮助你选择任务、准备输入并发送请求。初次使用推荐先完成[首页快速开始](../README_zh.md#quick-start)，效果演示也位于首页。

[选择任务](#choose) · [安装与更新](#install) · [调用示例](#examples) · [执行与产出](#outputs)

<a id="choose"></a>

## 选择任务并准备输入

| 你的目标 | Skill | 需要提供 | 主要产出 |
| --- | --- | --- | --- |
| 组织多个研究或预报阶段 | [`oceangraph`](oceangraph/SKILL.md) | 研究目标、范围与已有材料；各阶段按任务检查依赖。 | 任务选择与阶段衔接。 |
| 查论文、写综述、调查事件或趋势 | [`oceangraph-research`](oceangraph-research/SKILL.md) | 主题或事件、区域和时间范围，以及检索服务配置。 | 来源证据、引用简报、综述或调查报告。 |
| 比较想法与已有工作 | [`oceangraph-idea-grounding`](oceangraph-idea-grounding/SKILL.md) | 研究对象、拟用方法、数据与希望比较的差异。 | 已有工作对照、重叠风险与证据缺口。 |
| 生成假设、分析覆盖或规划观测 | [`oceangraph-idea-generate`](oceangraph-idea-generate/SKILL.md) | 所选操作需要的研究证据、Workspace 或已保存的假设卡。 | 假设卡、研究覆盖分析或观测计划。 |
| 核验主张或分析结果 | [`oceangraph-claim-check`](oceangraph-claim-check/SKILL.md) | 明确的主张；分析验证还需数据集匹配、已批准分析计划与结果。 | 支持／反对证据、适用条件或分析与主张关系的验证报告。 |
| 预测、复用结果、绘图或准备报告 | [`oceangraph-forecast`](oceangraph-forecast/SKILL.md) | 区域、起报／目标日期、变量、已有文件与所需执行阶段。 | 预报场、图件、数值摘要、背景证据或报告。 |

论文／新闻检索需要 OceanGraph 服务 Token。部分结构化研究任务还需要单独的模型配置，见[配置说明](../docs/README_zh.md#api-access)。预测需要 XiHe 环境与输入，复用结果绘图需要相应文件与绘图环境，见[预报配置指南](oceangraph-forecast/SETUP.zh-CN.md)。

<a id="install"></a>

## 安装与更新

### 推荐：使用连接脚本

准备 Python 3.10+、本地仓库和已登录的 Codex CLI 或 Claude Code。完成[服务配置](../README_zh.md#api-token)后，从仓库根目录任选一条执行：

```bash
# Codex：准备环境、安装六个 Skills，并启动 Agent。
python3 OceanGraph/scripts/connect-codex.py

# Claude Code：同样准备完整环境并启动 Agent。
python3 OceanGraph/scripts/connect-claude.py
```

连接脚本会安装 CLI、加载 `.env` 并在仓库根目录启动 Agent。只准备环境、不启动 Agent 时加 `--setup-only`。

### 已有环境：选择性安装 Skills

已有可用的 CLI 和运行配置时，可只安装所需 Skill：

```bash
# 为 Codex 安装研究检索 Skill。
python3 scripts/install-skills.py --agent codex --skill oceangraph-research

# 为 Claude Code 安装想法对比 Skill。
python3 scripts/install-skills.py --agent claude --skill oceangraph-idea-grounding

# 安装统一入口时，会同时安装全部五个业务 Skill。
python3 scripts/install-skills.py --agent codex --skill oceangraph
```

将 `--agent codex` 换为 `--agent claude` 可安装到 Claude Code。项目级位置分别为 `.agents/skills/` 和 `.claude/skills/`；用户级安装加 `--scope user`。安装器只复制 Skills 与所需共享参考文件；CLI 安装和环境配置见[使用指南](../docs/README_zh.md#cli)。

更新仓库并审阅变更后，重新安装时加 `--replace`；连接脚本使用 `--replace-skill`。两者都会先备份有差异的已安装 Skill，再更新。完整参数见[安装选项](../docs/README_zh.md#installation)。

<a id="examples"></a>

## 在 Agent 对话框中调用

安装后启动新的 Agent 会话。Codex 使用 `$技能名`，Claude Code 使用 `/技能名`。下面以 Codex 为例；Claude Code 替换开头的 `$` 即可。

### 统一组织任务

```text
$oceangraph 我想研究南海春季暖池。请先整理形成与消退的文献证据，
再根据检索结果提出值得进一步核验的问题，并说明下一步需要哪些输入。
```

### 检索与研究综述

```text
$oceangraph-research 解释南海春季暖池如何形成与消退。
检索论文证据，比较主要机制，保存一份带来源引用的简报。
在最终回答中展示研究结论与来源引用。
```

效果见[文献研究演示](../README_zh.md#literature-demo)。

### 港口事件调查

提问时同时提供希望核对的官方资料。

```text
$oceangraph-research 调查新加坡港在 2024 年 5—6 月的集装箱船延误。
检索新闻证据，并使用提供的官方资料补充证据缺口。
说明延误原因、等待时间变化与港口应对措施，保存引用简报并展示结论。
```

效果见[港口调查演示](../README_zh.md#port-demo)。

### 海洋法规调查

提供官方法律资料，并区分检索得到的背景信息与正式法律依据。

```text
$oceangraph-research 调查地中海自 2025 年 5 月 1 日起适用的船舶燃油限硫要求。
结合 OceanGraph 检索证据与提供的官方资料，比较关键日期、限值与地理范围。
保存引用简报，并在最终回答中展示结论与来源引用。
```

效果见[海洋法规调查演示](../README_zh.md#law-demo)。

### 研究想法对比

```text
$oceangraph-idea-grounding 我想用夜间降温速率预测珊瑚白化。
请比较已有工作的研究对象、数据和方法，指出重叠之处与待验证问题。
```

### 从已有研究生成假设

先提供已有 Workspace 的 ID 或位置，并说明关注的问题。

```text
$oceangraph-idea-generate 基于我提供的 Workspace，检查当前研究的覆盖缺口，
生成有证据依据、可检验的假设，并列出各假设需要补充的观测。
```

为某个候选生成结构化观测计划时，还需提供已保存的假设卡。

### 核验科学主张

```text
$oceangraph-claim-check 请核验“海洋热浪会导致所有珊瑚死亡”。
整理支持证据与反例，区分物种、水深和暴露条件，并保留来源引用。
```

### 复用预报结果

先提供预报文件位置、起报日期、目标日期和区域范围。

```text
$oceangraph-forecast 复用经校验的 XiHe 预报结果，起报日期为 2024-03-20，目标日期为 2024-03-21。
绘制南海 105—121°E、3—24°N 范围的海表温度图，以及叠加表层海流的海面高度图。
保存图件与数值摘要，在最终回答中说明结果，不运行新的预测。
```

效果见 [XiHe 预报与图件演示](../README_zh.md#models)。

需要完整报告时，再提供已校验的图件、摘要和历史对照来源，按[报告参考](oceangraph-forecast/references/report.md)准备材料。

<a id="outputs"></a>

## 执行与产出

Agent 会检查输入和配置，调用工具，读取保存的证据或数值结果，再组织交付内容。缺少材料或某个阶段未完成时，应在交付中说明。

- **引用简报与研究对比**：核对来源及其支持范围，并按需要补查证据。
- **结构化研究产物**：使用对应流程生成 Workspace、假设卡或验证报告；以实际保存的产物为准。
- **预报图件与报告**：核对起报日期、有效日期、区域与变量；正文结合经校验的数值摘要和来源撰写。

`oceangraph-*` 是供宿主 Agent 调用的 Skill 名称；`ocean-*` 是 CLI 的结构化任务预设。两者映射、工作深度与检索预算见[研究工作流](../docs/README_zh.md#research-workflows)。

共用研究参考文件位于 `_shared/`，由安装器一起安装。`agents/openai.yaml` 提供 Codex 元数据，Claude Code 读取 `SKILL.md`。安装 Skills 不会下载 XiHe 权重或科学输入数据。
