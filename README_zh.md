<h1 align="center">OceanGraph: Research and Forecasting Skills for Ocean Science</h1>

<p align="center">🌐 <a href="README.md">English</a></p>

<p align="center">科研证据、研究想法、主张核验与海洋预报。</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.10-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Agents" src="https://img.shields.io/badge/agents-Codex%20%7C%20Claude%20Code-purple">
</p>

## ✨ 项目简介

OceanGraph 提供一个统一 Skill 入口，以及科研资料检索、想法查重、假设与方案设计、主张核验、XiHe 预报五个业务入口。预报 Skill 内同时支持预测、绘图、数值摘要和报告，各任务可以单独调用。Codex 和 Claude Code 共用任务说明与执行工具。

**申请 API：**向 OceanGraph 维护者获取公开的服务／注册入口，完成邮箱验证后取得 Token。如果已有服务地址，也可按[API 申请指南](docs/README_zh.md#api-access)使用邮箱验证码脚本申请。把服务地址与 Token 填入本地 `.env`；只有需要在线检索证据的任务才需要这些配置。

| Skill | 支持的任务 |
| --- | --- |
| [`oceangraph`](agent-skills/oceangraph/SKILL.md) | 统一入口：根据需求选择业务 Skill，组织跨阶段任务。 |
| [`oceangraph-research`](agent-skills/oceangraph-research/SKILL.md) | 论文／新闻检索、文献综述、具体事件调查、研究与事件趋势报告。 |
| [`oceangraph-idea-grounding`](agent-skills/oceangraph-idea-grounding/SKILL.md) | 查找已有先例、比较方法重叠、分析差异与创新边界。 |
| [`oceangraph-idea-generate`](agent-skills/oceangraph-idea-generate/SKILL.md) | 研究覆盖缺口分析、可检验假设生成、基于已有假设的观测与数据需求规划。 |
| [`oceangraph-claim-check`](agent-skills/oceangraph-claim-check/SKILL.md) | 科学主张的支持证据、反例与成立条件核验；已批准的数据分析与主张的关系验证。 |
| [`oceangraph-forecast`](agent-skills/oceangraph-forecast/SKILL.md) | 配置检查、输入预处理、XiHe 单日／多日预报、结果校验与复用、全球／区域绘图、数值摘要、背景检索及预报报告。 |

完整功能见 [Skill 目录](agent-skills/README_zh.md)，CLI 参数、使用例子和动图见[使用指南](docs/README_zh.md)。项目采用 [MIT License](LICENSE)。

<a id="quick-start"></a>

## 🚀 快速开始

准备 **Python 3.10+**，并安装、登录 Codex CLI 或 Claude Code。XiHe 任务还需要自行准备 Linux 部署、权重和输入数据，详见[预报配置指南](agent-skills/oceangraph-forecast/SETUP.zh-CN.md)。

下载仓库并创建本地配置：

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
cp .env.example .env
```

填写申请到的服务地址和 Token：

```dotenv
OCEANGRAPH_API_BASE_URL=https://your-oceangraph-service.example
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

选择一种 Agent 启动。脚本会准备 CLI、安装六个 Skill，并加载本地配置：

```bash
# Codex
python3 OceanGraph/scripts/connect-codex.py

# Claude Code
python3 OceanGraph/scripts/connect-claude.py
```

进入 Agent 对话后，Codex 使用 `$oceangraph`，Claude Code 使用 `/oceangraph`，再附上任务需求。也可以直接调用具体的业务 Skill。

只安装一个入口时，在连接命令后加 `--skill <名称>`。例如 `--skill oceangraph-forecast` 只安装支持多任务的预报 Skill，启动时不强制要求检索 Token。已有 Agent 环境的用户也可使用[独立安装器](agent-skills/README_zh.md#install)。完整调用例子、可选配置和动图放在[使用指南](docs/README_zh.md)。
