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

OceanGraph 通过 Codex、Claude Code 和命令行提供海洋研究与预报工具。

- **科研：**检索论文与新闻、对比研究想法、生成假设、核验科学主张。
- **预报：**运行 XiHe 预测、绘制海洋场图件、准备有证据支撑的预报报告。

提供一个统一入口和五个业务 Skill。完整功能见 [Skill 目录与任务说明](agent-skills/README_zh.md)，CLI 参数、使用例子和终端回放见[使用指南](docs/README_zh.md)。

## 📑 目录

- [✨ 项目简介](#overview)
- [🚀 快速开始](#quick-start)
- [🔑 注册 API Token](#api-token)
- [📝 TODO](#todo)
- [📄 License](#license)

<a id="quick-start"></a>

## 🚀 快速开始

### 1. 安装

准备 **Python 3.10+**，并安装、登录 Codex CLI 或 Claude Code。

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

XiHe 任务还需自行准备 Linux 部署、模型权重与输入数据，按需查看[预报配置指南](agent-skills/oceangraph-forecast/SETUP.zh-CN.md)。

### 4. 调用 Skill

选择一种 Agent 启动。脚本会准备 CLI、安装六个 Skill，并加载本地配置：

```bash
# Codex
python3 OceanGraph/scripts/connect-codex.py

# Claude Code
python3 OceanGraph/scripts/connect-claude.py
```

进入 Agent 对话后，Codex 使用 `$oceangraph`，Claude Code 使用 `/oceangraph`，再附上任务需求。单独安装业务 Skill 或接入已有 Agent 环境，见[安装与调用说明](agent-skills/README_zh.md#install)。

<a id="todo"></a>

## 📝 TODO

- [x] 提供海洋科研 CLI，以及适用于 Codex 和 Claude Code 的可移植 Skills。
- [x] 支持 XiHe 预报与区域／全球绘图。
- [ ] 扩充海洋知识、数据集与模型适配。
- [ ] 补充任务基准与预报评估示例。

<a id="license"></a>

## 📄 License

本项目采用 [MIT License](LICENSE)。
