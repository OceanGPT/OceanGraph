<h1 align="center">OceanGraph: Knowledge-Graph Research Workflows for Ocean Science</h1>

<p align="center">🌐 <a href="./README.md">English</a></p>

<p align="center">面向命令行、Codex 与 Claude Code 的海洋科学证据检索。</p>

<p align="center">
  <a href="http://111.228.56.206:8688/">检索服务与 Token</a> · <a href="#quick-start">本地开始</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.9-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Interface" src="https://img.shields.io/badge/interface-CLI%20%7C%20Codex%20%7C%20Claude-purple">
</p>

## ✨ 项目简介

OceanGraph 帮助你查找海洋科学论文与新闻证据、比较已有研究、核验主张，并保存可追溯的研究记录。检索接入 [OceanGraph 托管服务](http://111.228.56.206:8688/)。

在 Codex 或 Claude Code 中，`oceangraph-research` Skill 提供查询设计、证据缺口补查、来源去重与引用指导，**规划、多轮追问和综合交给宿主 Agent**。命令行还提供直接检索与可选的结构化研究工作流。

## 🧩 支持的任务

| 任务 | 可以做什么 |
| --- | --- |
| 快速找证据 | 检索论文／新闻文段及其来源。 |
| 文献综述 | 组织研究方法、发现与证据缺口。 |
| 事件调查 | 比较事件报道、时间线与可能解释。 |
| 趋势报告 | 查看研究与事件信号，并保留证据边界。 |
| 主张核验 | 寻找支持、反例与成立条件。 |
| 已有研究比较 | 对比方法，说明想法的重叠与创新边界。 |
| 假设生成 | 基于检索证据提出可检验的想法。 |
| 研究空白图 | 检查已有研究 Workspace 的覆盖缺口。 |
| 观测规划 | 为保存的假设制定数据、变量与采样需求。 |
| 数据验证 | 判断已批准的本地分析检验了主张的哪些部分。 |

两个 Agent 都通过一个 Skill 探索证据。结构化 CLI 任务可能需要模型、已有研究状态或本地文件；本地分析需提供相应输入和审批。保存的研究还可导出为可复用的 Resource。

<a id="quick-start"></a>

## 🚀 快速开始

启动前准备：

- **Python 3.9+** 和网络连接。
- **OceanGraph API Token**：两种入口的在线检索都需要。[获取 Token](http://111.228.56.206:8688/)。
- **使用 Agent 时**：已安装并配置好 Codex CLI 或 Claude Code，且能正常调用模型。

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
```

选择下面一种入口即可。

### 在 Codex 或 Claude Code 中使用

下面是**项目级接入**：脚本在这个 OceanGraph 项目中安装 Skill、读取 `.env` 并启动 Agent。示例命令接着上一步 `cd OceanGraph` 执行。也可从其他目录用脚本的绝对路径启动，但 Agent 仍会进入 OceanGraph 目录，不会自动配置其他项目。

按提示粘贴你的 **OceanGraph API Token**。脚本会将其保存到本地 `.env`，安装 CLI 和 Skill，然后打开对应 Agent；已有配置会直接复用。

**模型由对应 Agent 提供，证据检索使用 OceanGraph API Token。**

**Codex**

接着上一步 `cd OceanGraph`，在终端运行：

```bash
python scripts/connect-codex.py
```

Codex 打开后，在它的对话输入框中输入下面整段内容并发送：

```text
$oceangraph-research I've got an idea: use nighttime cooling rate to predict coral bleaching. Could you do a novelty check and see what's already been tried?
```

**Claude Code**

接着上一步 `cd OceanGraph`，在终端运行：

```bash
python scripts/connect-claude.py
```

Claude Code 打开后，在它的对话输入框中输入下面整段内容并发送：

```text
/oceangraph-research I've got an idea: use nighttime cooling rate to predict coral bleaching. Could you do a novelty check and see what's already been tried?
```

在同一条 Agent 对话中继续追问，缩小范围或补查缺失证据。需要交付文件时，让它保存带来源的报告。

更新已有安装时，在对应接入命令后加 `--replace-skill`，脚本会先备份，再更新不同版本的本地 Skill。

### 在命令行中使用

```bash
python -m pip install -e ./oceangraph
```

如果还没有 `.env`，从 [.env.example](.env.example) 创建一份，填写：

```dotenv
OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
OCEANGRAPH_API_KEY=your_oceangraph_token
```

检索论文证据：

```bash
./scripts/oceangraph-local search-papers --query "coral bleaching" --top-k 5
```

Linux/macOS 项目启动器会自动读取 `.env`；安装后的 `oceangraph` 命令读取已导出的环境变量。新闻使用 `search-events`，两类来源一起检索使用 `search-evidence`；`--top-k` 表示请求返回的匹配数量。

<details>
<summary>可选：结构化 CLI 任务</summary>

需要模型科学判定时，在 `.env` 中额外配置兼容 OpenAI 接口的模型：

```dotenv
OCEANGRAPH_LLM_BASE_URL=https://your-provider.example/v1
OCEANGRAPH_LLM_API_KEY=your_model_key
OCEANGRAPH_LLM_MODEL=your_model_name
```

执行结构化任务：

```bash
./scripts/oceangraph-local ask "Claim: Marine heatwaves will cause all corals to die." --workflow-mode standard --max-requests 3
```

`--max-requests` 是每轮检索上限，具体任务可能用得更少，模型调用单独计数。

本地 PDF/NetCDF 处理需安装可选依赖并提供任务输入。文件要求和高级接口见[交接说明](docs/HANDOFF.md)。

</details>

## 🎬 效果展示

### Codex：已有研究查找与比较

![Codex 使用 OceanGraph Skill 检索和比较已有研究](docs/assets/codex-session.gif)

真实终端录制：选择 Skill、提问、扩展检索词、查看证据并给出带来源的回答，等待时间已压缩。录制中还使用了可选的 CLI 报告。

### Claude Code：研究想法查新

![Claude Code 使用 OceanGraph Skill 的在线日志回放](docs/assets/claude-deepseek-replay.gif)

52 秒的真实在线测试日志回放：调用 Skill、执行两次检索、读取证据并查看已保存的回答片段。这是日志回放，并非实时终端录屏；末帧注明了输出限制和计数修正。

<details>
<summary>OceanGraph 资源统计</summary>

![OceanGraph 资源构成与分类统计](docs/assets/oceangraph-statistics.png)

</details>

## 📦 查看和复用结果

- 检索记录保存在 `runs/`，包括 `metadata.json`、`evidence.json` 和 `summary.md`。
- Agent 可保存 Markdown 报告与 `agent-synthesis.json`，注明来源 run IDs 和证据引用。
- 结构化 CLI 研究保存在 `workspaces/`。

项目采用 [MIT License](LICENSE)。
