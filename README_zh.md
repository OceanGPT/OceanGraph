<h1 align="center">OceanGraph：从海洋知识到研究与预报</h1>

<p align="center">连接专业知识、科学模型与科研工具，让自然语言问题走向有依据的研究产出。</p>

<p align="center">
  <a href="README.md">🌐 English</a> ·
  <a href="http://111.228.56.206:8688/">🔑 获取 API Token</a> ·
  <a href="#quick-start">🚀 快速开始</a> ·
  <a href="docs/README_zh.md">📖 使用指南</a>
</p>

<p align="center">
  <img alt="Python 3.10+ recommended" src="https://img.shields.io/badge/Python-3.10%2B-blue">
  <img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-green">
  <img alt="Codex and Claude Code" src="https://img.shields.io/badge/Agents-Codex%20%7C%20Claude%20Code-purple">
</p>

<a id="overview"></a>

## ✨ 为什么需要 OceanGraph？

海洋研究需要连接文献证据、观测数据与专业模型。**OceanGraph 面向海洋科学提供研究与预报工具**：以海洋知识图谱及其检索服务提供专业证据，通过 Agent Skills 组织研究任务，并结合 XiHe 开展预报、绘图与报告准备。

研究人员可以在 **Codex 或 Claude Code** 中用自然语言描述目标、补充条件和审阅结果，也可以通过独立 CLI 调用工具。本仓库提供 CLI、Skills 和本地工作流；在线文献与新闻检索使用托管服务。

[🧩 核心能力](#supported-tasks) · [🚀 快速开始](#quick-start) · [🌊 专业知识与证据](#knowledge) · [🤝 模型与工具协同](#models) · [🔬 进阶研究任务](#research-workflows) · [📖 文档导航](#documentation) · [📝 路线图](#todo)

<a id="supported-tasks"></a>

## 🧩 核心能力概览

OceanGraph 提供 **一个统一入口与五个业务 Skill**。直接调用 [`oceangraph`](agent-skills/oceangraph/SKILL.md) 可让 Agent 选择并衔接任务，也可以按目标指定业务 Skill：

| 你想完成的工作 | 对应 Skill |
| --- | --- |
| 检索论文与新闻，形成带引用的综述、调查或趋势报告 | [`oceangraph-research`](agent-skills/oceangraph-research/SKILL.md) |
| 比较研究想法与已有工作，识别重叠与待验证问题 | [`oceangraph-idea-grounding`](agent-skills/oceangraph-idea-grounding/SKILL.md) |
| 分析覆盖缺口，生成可检验假设或观测计划 | [`oceangraph-idea-generate`](agent-skills/oceangraph-idea-generate/SKILL.md) |
| 核验科学主张，或验证已批准分析与主张的关系 | [`oceangraph-claim-check`](agent-skills/oceangraph-claim-check/SKILL.md) |
| 运行或复用预报，生成图件、数值摘要与报告 | [`oceangraph-forecast`](agent-skills/oceangraph-forecast/SKILL.md) |

<a id="quick-start"></a>

## 🚀 快速开始

先完成一个文献检索任务，再按需要配置预报与其他研究流程。推荐 **Python 3.10+**；使用 Skills 时，需要已安装并登录 **Codex CLI 或 Claude Code**。以下终端命令以 Linux/macOS 为例。

### 1. 获取项目

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
cp -n .env.example .env
```

以下命令均从仓库根目录执行。已有 `.env` 时保留现有配置。

<a id="api-token"></a>

### 2. 配置检索服务

打开 [API Token 申请页面](http://111.228.56.206:8688/)，完成邮箱验证并复制个人 Token。在 `.env` 中填写：

```dotenv
OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

### 3. 启动 Agent

选择一种入口。连接脚本会准备项目 Python 环境、安装 CLI 和六个 Skills、加载本地配置，然后启动对应 Agent。

**Codex：**

```bash
python3 OceanGraph/scripts/connect-codex.py
```

**或 Claude Code：**

```bash
python3 OceanGraph/scripts/connect-claude.py
```

### 4. 发送第一个任务

在 Codex 对话框中输入：

```text
$oceangraph-research 查找南海春季暖池形成与消退的研究，保存一份带来源引用的简报。
```

Claude Code 使用 `/oceangraph-research` 代替 `$oceangraph-research`。

**预期结果：**包含来源引用的简短回答，以及保存到本地的简报位置。继续追问时，可指定要补查的机制、地区或证据缺口。

此类直接检索与宿主 Agent 综合使用上述配置即可；部分 CLI 结构化评估需要额外配置模型服务。只使用 CLI 时无需安装 Agent，见[独立 CLI 使用](docs/README_zh.md#cli)。

<a id="knowledge"></a>

## 🌊 让专业知识进入研究过程

OceanGraph 将海洋概念、科学文献与新闻事件关联起来，为研究问题提供可追溯的知识与证据。围绕具体主题，研究工具可以检索论文和新闻，整理已有发现、研究分歧与适用条件，并将来源保留在简报或结构化产物中。

例如，研究“南海春季暖池的形成与消退”时，可以先检索相关工作，再比较不同机制解释、检查一个研究想法与已有方法的重叠，或寻找某项判断的支持证据与反例。已有研究状态还可用于覆盖分析、假设生成和观测规划。

```text
$oceangraph-research 查找南海春季暖池形成与消退的研究，
梳理主要机制与尚存分歧，保存一份带来源引用的简报。
```

![OceanGraph 研究检索、来源核对与引用简报演示](docs/assets/oceangraph-research-terminal.gif)

*研究终端回放使用已有真实运行产物与当前 Skill 指令，等待时间已压缩。*

<a id="models"></a>

## 🤝 让通用 Agent 与专业模型协同

OceanGraph 通过 Skills 连接通用 Agent、海洋专业模型与科研工具，支持研究分析、海洋预报、可视化与报告生成。

例如，提供已有预报文件的位置、起报日期与目标日期后，可以请求：

```text
$oceangraph-forecast 使用我已有的南海预报文件，绘制目标日期的海温图，
以及叠加表层海流的海面高度图，整理结果说明，不运行新的预测。
```

![OceanGraph 海洋预报与区域绘图演示](docs/assets/oceangraph-forecast-terminal.gif)

*预报回放使用 2024-03-20 起报、目标日期为 2024-03-21 的已有真实产物，展示当前预测与绘图入口。等待时间已压缩。*

模型部署、输入数据与绘图环境的准备方式见[预报配置指南](agent-skills/oceangraph-forecast/SETUP.zh-CN.md)。

<a id="research-workflows"></a>

## 🔬 进阶研究任务

得到初步证据后，可以进一步比较研究想法、生成假设或核验判断。以下请求用于 Codex；Claude Code 将 Skill 名称前的 `$` 换为 `/`。

**比较研究想法：**

```text
$oceangraph-idea-grounding 我想用夜间降温速率预测珊瑚白化。
请比较已有工作的研究对象、数据和方法，指出重叠之处。
```

**生成可检验假设：** 先提供已有研究工作区（Workspace）的 ID 或位置。覆盖分析需要其中保存的主张与检索历史。

```text
$oceangraph-idea-generate 基于我提供的 Workspace，检查覆盖缺口，
生成有证据依据的可检验假设，并说明需要补充哪些观测。
```

**核验科学主张：**

```text
$oceangraph-claim-check 核验“海洋热浪会导致所有珊瑚死亡”，
整理支持证据与反例，并区分物种、水深和暴露条件。
```

在同一条宿主 Agent 对话中，可以沿着已有结果继续追问：

> 比较这些文献使用的数据和分析方法，指出哪些机制解释仍有分歧。
>
> 针对其中一个争议，整理支持证据、反例，以及需要补充的观测。

结构化任务会检查相应的 Workspace、假设卡或已批准分析等输入。各 Skill 的输入要求、完整调用与产出说明见 [Skill 使用指南](agent-skills/README_zh.md)。

<a id="documentation"></a>

## 📖 文档导航

| 使用场景 | 相关文档 |
| --- | --- |
| 安装与使用 Skills | [Agent Skills 使用指南](agent-skills/README_zh.md) |
| 配置服务与运行 CLI | [配置与命令行指南](docs/README_zh.md) |
| 部署预报模型与准备运行环境 | [预报环境配置指南](agent-skills/oceangraph-forecast/SETUP.zh-CN.md) |
| 生成与校验预报报告 | [预报报告生成指南](agent-skills/oceangraph-forecast/references/report.md) |
| 了解系统架构与开发接口 | [架构与接口说明（英文）](OceanGraph/docs/HANDOFF.md) |

<a id="todo"></a>

## 📝 路线图

- [x] 提供海洋科研 CLI，以及适用于 Codex 和 Claude Code 的 Skills。
- [x] 支持 XiHe 预报、结果复用与区域／全球绘图。
- [ ] 支持 Wenhai 模型。
- [ ] 支持知识库动态更新。
- [ ] 扩充海洋知识、数据集与专业模型适配。
- [ ] 补充任务基准、预报评估与可复现示例。

在现有知识、模型与工具能力之上，后续还将探索 **OceanRSI**：面向科研任务执行、评估反馈与持续改进的智能体研究方向。

<a id="license"></a>

## 📄 License

本项目采用 [MIT License](LICENSE)。
