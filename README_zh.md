<p align="center">
  <img src="docs/assets/oceangraph-wordmark.svg" alt="OceanGraph" width="560">
</p>

<h1 align="center">OceanGraph：从海洋知识到研究与预报</h1>

<p align="center">连接专业知识、科学模型与科研工具，让自然语言问题走向有依据的研究产出。</p>

<p align="center">
  <a href="README.md">🌐 English</a> ·
  <a href="https://oceangraph.zjukg.cn/quick-start/">🔑 获取 API Token</a> ·
  <a href="#quick-start">🚀 快速开始</a>
  <br>
  <a href="https://oceangraph.zjukg.cn/">🌐 项目主页</a> ·
  <a href="https://oceangraph.zjukg.cn/docs/">📚 在线文档</a> ·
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

## 📑 目录

- [🧩 核心能力](#supported-tasks)
- [🚀 快速开始](#quick-start)
- [🌊 专业知识与证据](#knowledge)
- [🤝 模型与工具协同](#models)
- [🧠 OceanRSI](#oceanrsi)
- [📖 文档导航](#documentation)
- [📝 TODO](#todo)
- [📄 License](#license)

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

打开 [API Token 申请页面](https://oceangraph.zjukg.cn/quick-start/)，完成邮箱验证并复制个人 Token。在 `.env` 中填写：

```dotenv
OCEANGRAPH_API_BASE_URL=https://oceangraph.zjukg.cn
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

服务配置、模型设置与 CLI 调用方式见[配置与命令行指南](docs/README_zh.md)。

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

选择性安装、更新与调用方式见 [Agent Skills 使用指南](agent-skills/README_zh.md)。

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

系统架构、研究状态与开发接口见[架构与接口说明（英文）](OceanGraph/docs/HANDOFF.md)。

以下示例展示文献研究、港航调查与海洋政策影响分析。结论结合检索得到的证据，并保留来源分歧与证据局限。

<a id="literature-demo"></a>

### 海洋科学推理

```text
$oceangraph-research 解释南海春季暖池如何形成与消退。
检索论文证据，比较主要机制，保存一份带来源引用的简报。
在最终回答中展示研究结论与来源引用。
```

![OceanGraph 研究检索、来源核对与引用简报演示](docs/assets/oceangraph-research-terminal-dual.gif)

*展示机制比较、来源引用与最终研究结论。*

<a id="port-demo"></a>

### 港口与海事运营

```text
$oceangraph-research 调查新加坡港甲醇加注如何从试点发展到技术标准与许可管理。
检索 OceanGraph 新闻证据，比较运营与监管方面的关键进展，区分公告日期和实施日期。
保存引用简报，并在最终回答中展示简明结论与检索来源清单。
```

![OceanGraph 新加坡港甲醇加注试点、技术标准与许可管理调查演示](docs/assets/oceangraph-port-terminal-dual.gif)

<a id="law-demo"></a>

### 海洋法律与治理

```text
$oceangraph-research 调查公海条约（BBNJ）的海洋保护机制与实施难点。
检索 OceanGraph 新闻和论文证据，比较主要治理工具与实施挑战，区分谈判、通过和生效阶段。
保存引用简报，并在最终回答中展示简明结论与检索来源清单。
```

![OceanGraph 公海条约保护机制、实施难点与来源比较演示](docs/assets/oceangraph-law-terminal-dual.gif)

<a id="models"></a>

## 🤝 让通用 Agent 与专业模型协同

OceanGraph 通过 Skills 连接通用 Agent、海洋专业模型与科研工具，支持研究分析、海洋预报、可视化与报告生成。

### 海洋预报

例如，提供已有 XiHe 预报文件后，可以请求：

```text
$oceangraph-forecast 复用经校验的 XiHe 预报结果，起报日期为 2024-03-20，目标日期为 2024-03-21。
绘制南海 105—121°E、3—24°N 范围的海表温度图，以及叠加表层海流的海面高度图。
保存图件与数值摘要，在最终回答中说明结果，不运行新的预测。
```

![OceanGraph XiHe 预报结果复用、数值分析与预测图展示](docs/assets/oceangraph-forecast-terminal-dual.gif)

*示例复用已有 XiHe 预报结果，结尾展示海表温度、海面高度与表层海流图。*

模型部署、输入数据与绘图环境的准备方式见[预报环境配置指南](agent-skills/oceangraph-forecast/SETUP.zh-CN.md)。生成报告时，按[预报报告生成指南](agent-skills/oceangraph-forecast/references/report.md)准备材料并校验结果。

<a id="oceanrsi"></a>

## 🧠 OceanRSI：让科研工具与 Agent 运行框架持续改进

我们正在基于 OceanGraph 与 [HarnessGrad](https://github.com/zjunlp/HarnessGrad) 构建 **OceanRSI（Ocean Research Self-Improvement）**，让海洋研究中的执行反馈用于改进后续任务所依赖的工具与 Agent 运行框架。OceanGraph 提供专业知识与证据，Skills 连接研究任务、专业模型与工具；改进范围覆盖 **Skills 与提示词、工具代码，以及任务规划、记忆和执行流程**。

![OceanRSI：连接海洋知识、科研探索与持续改进](docs/assets/oceanrsi-overview.png)

*当前已开始运行 HarnessGrad，完整迭代闭环仍在开发中。*

在这一设计中，优化方法读取开发任务的执行轨迹、评分与历史版本，修改 Agent 工程并提交可运行的候选版本。HarnessGrad 负责运行候选、独立评分和记录版本变化与成本；优化方法根据开发集反馈决定后续修改与版本选择。选定版本再通过留出任务检验泛化表现与原有能力的保持情况，验证后的 Skills、工具和运行框架用于后续研究。

例如，南海春季暖池研究若遗漏消退过程与反向证据，候选修改可以同时涉及检索 Skill、证据整理工具的代码，以及 Agent 的检索与核验流程，再通过其他研究任务评估这些修改的效果。研究人员参与目标设定、领域反馈和证据审阅。可复现案例与跨任务评估结果见[后续计划](#todo)。

<a id="documentation"></a>

## 📖 文档导航

| 使用场景 | 相关文档 |
| --- | --- |
| 在线浏览完整使用文档 | [在线文档](https://oceangraph.zjukg.cn/docs/) |
| 安装与使用 Skills | [Agent Skills 使用指南](agent-skills/README_zh.md) |
| 配置服务与运行 CLI | [配置与命令行指南](docs/README_zh.md) |
| 部署预报模型与准备运行环境 | [预报环境配置指南](agent-skills/oceangraph-forecast/SETUP.zh-CN.md) |
| 生成与校验预报报告 | [预报报告生成指南](agent-skills/oceangraph-forecast/references/report.md) |
| 了解系统架构与开发接口 | [架构与接口说明（英文）](OceanGraph/docs/HANDOFF.md) |

<a id="todo"></a>

## 📝 TODO

- [x] **命令行工具。** 提供面向海洋研究与检索流程的 CLI 工具。
- [x] **Agent Skills。** 封装可复用的海洋科研 Skills，支持 Codex 和 Claude Code。
- [x] **海洋预报。** 支持 XiHe 预报、结果复用与区域／全球可视化。
- [ ] **知识扩充与更新。** 扩充海洋知识与数据集覆盖范围，支持知识图谱的定期更新。
- [ ] **更多专业模型。** 接入 Wenhai，扩展海洋专业模型支持。
- [ ] **基准与评估。** 补充科研任务基准、预报评估与可复现示例。
- [ ] **OceanRSI。** 打通候选修改、评估与反馈迭代闭环，发布可复现改进案例与跨任务评估结果。

<a id="license"></a>

## 📄 License

本项目采用 [MIT License](LICENSE)。
