<h1 align="center">OceanGraph：面向海洋科学的研究与预报技能</h1>

<p align="center">🌐 <a href="README.md">English</a></p>

<p align="center">科研证据、研究想法、主张核验与海洋预报。</p>

<p align="center">
  <a href="http://111.228.56.206:8688/">🔑 获取 API Token</a>
  · <a href="agent-skills/README_zh.md">🧩 Agent Skills</a>
  · <a href="docs/README_zh.md">📖 使用指南</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.10-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Agents" src="https://img.shields.io/badge/agents-Codex%20%7C%20Claude%20Code-purple">
</p>

<a id="overview"></a>

## ✨ 项目简介

OceanGraph 是面向海洋科学的研究与预报工具。给定研究主题或预报需求，它可以检索相关文献与新闻、整理研究证据，并结合 XiHe 完成海洋预报、绘图与报告生成。用户可以直接使用 CLI，也可以在 Codex 或 Claude Code 中通过 Skills 调用这些能力。

## 📑 目录

- [✨ 项目简介](#overview)
- [🚀 快速开始](#quick-start)
- [🧩 支持任务](#supported-tasks)
- [📝 TODO](#todo)
- [📄 License](#license)

<a id="quick-start"></a>

## 🚀 快速开始

### 1. 安装

准备 **Python 3.10+**。使用 Agent Skills 时，还需安装并登录 Codex CLI 或 Claude Code；只用[独立 CLI](docs/README_zh.md)时无需安装 Agent。

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
python3 -m pip install -e ./OceanGraph/oceangraph
cp .env.example .env
```

<a id="api-token"></a>

### 2. 注册 API Token

打开 [OceanGraph API Token 申请页面](http://111.228.56.206:8688/)，完成邮箱验证并复制个人 Token。在线证据检索需要该 Token；本地预报操作按对应任务配置。

如需通过 CLI 申请，见 [API 申请与配置](docs/README_zh.md#api-access)。

### 3. 配置

在本地 `.env` 中填写服务地址和 Token：

```dotenv
OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

运行新的 XiHe 预测还需自行准备 Linux 部署、模型权重与输入数据；复用结果或绘图时，按[预报配置指南](agent-skills/oceangraph-forecast/SETUP.zh-CN.md)中的对应阶段配置。

### 4. 调用 Skill

选择一种 Agent 启动。脚本会准备 CLI、安装六个 Skill，并加载本地配置：

```bash
# Codex
python3 OceanGraph/scripts/connect-codex.py

# Claude Code
python3 OceanGraph/scripts/connect-claude.py
```

进入 Agent 对话后，Codex 使用 `$oceangraph`，Claude Code 使用 `/oceangraph`，再附上任务需求。单独安装业务 Skill 或接入已有 Agent 环境，见[安装与调用说明](agent-skills/README_zh.md#install)。

在 Agent 对话框中试一个任务：

```text
$oceangraph-research 查找南海春季暖池形成与消退的研究，保存一份带来源引用的简报。
```

Claude Code 将 `$oceangraph-research` 换成 `/oceangraph-research`。

**预期结果：**得到包含来源引用的简短回答，以及保存的简报文件位置。

<a id="supported-tasks"></a>

## 🧩 支持任务

提供一个统一入口和五个业务 Skill：

| Skill | 支持的任务 |
| --- | --- |
| [`oceangraph`](agent-skills/oceangraph/SKILL.md) | 统一选择并衔接科研与预报任务。 |
| [`oceangraph-research`](agent-skills/oceangraph-research/SKILL.md) | 论文／新闻检索、综述、事件调查与趋势分析。 |
| [`oceangraph-idea-grounding`](agent-skills/oceangraph-idea-grounding/SKILL.md) | 已有工作对比与研究想法重叠检查。 |
| [`oceangraph-idea-generate`](agent-skills/oceangraph-idea-generate/SKILL.md) | 假设生成、研究覆盖分析与观测规划。 |
| [`oceangraph-claim-check`](agent-skills/oceangraph-claim-check/SKILL.md) | 文献主张核验与已批准分析验证。 |
| [`oceangraph-forecast`](agent-skills/oceangraph-forecast/SKILL.md) | XiHe 预报、结果复用、海洋绘图与报告。 |

详细任务说明见 [Skill 目录](agent-skills/README_zh.md)，CLI 参数、使用例子和终端回放见[使用指南](docs/README_zh.md)。

<a id="todo"></a>

## 📝 TODO

- [x] 提供海洋科研 CLI，以及适用于 Codex 和 Claude Code 的可移植 Skills。
- [x] 支持 XiHe 预报与区域／全球绘图。
- [ ] 扩充海洋知识、数据集与模型适配。
- [ ] 补充任务基准与预报评估示例。

<a id="license"></a>

## 📄 License

本项目采用 [MIT License](LICENSE)。
