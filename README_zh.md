<h1 align="center">OceanGraph CLI</h1>

<p align="center">
  <b>面向托管 OceanGraph API 的 CLI-first Python 客户端</b>
</p>

<p align="center">
  🌐 <a href="./README.md">English</a>
</p>

<p align="center">
  🔑 <a href="http://111.228.56.206:8688/#quick-start">获取 API Token</a> ·
  🩺 <a href="http://111.228.56.206:8688/api/health">API Health</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.9-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Interface" src="https://img.shields.io/badge/interface-CLI--first-purple">
  <img alt="Artifacts" src="https://img.shields.io/badge/outputs-local%20artifacts-orange">
</p>

OceanGraph CLI 让用户可以在终端里调用托管 OceanGraph API，保存可复现的本地 run artifacts，并基于 evidence 生成 Markdown 报告，方便人类阅读、Notebook 处理，以及后续 Agent 工作流复用。

它**不是** OceanGraph 后端服务源码，不包含 Docker 服务、前端代码、服务端部署逻辑或共享密钥。

---

## ✨ 总览

OceanGraph CLI 关注一条清晰的用户路径：

1. 安装 `oceangraph` 命令。
2. 配置 OceanGraph API token。
3. 检查 API health 和本地配置。
4. 检索 paper 或 news evidence。
5. 把每次检索保存为 `runs/<run_id>/` 本地 artifact 包。
6. 基于已保存 evidence 生成 literature、event、concept 或 trend 报告。

报告一定会包含 deterministic、可核验的 evidence 部分。如果用户配置了自己的 OpenAI-compatible LLM provider，部分报告还会尝试生成基于 evidence 的 LLM synthesis。

## 📑 目录

- [🚀 快速开始](#-快速开始)
- [🔑 API Token](#-api-token)
- [🤖 可选 LLM Synthesis](#-可选-llm-synthesis)
- [⚙️ 配置](#️-配置)
- [🧪 环境与认证检查](#-环境与认证检查)
- [🧩 支持的用户服务](#-支持的用户服务)
- [🔎 Evidence 检索命令](#-evidence-检索命令)
- [🧠 报告命令](#-报告命令)
- [🛠 CLI-First 工作流](#-cli-first-工作流)
- [📦 输出与 Artifacts](#-输出与-artifacts)
- [🚨 常见问题](#-常见问题)
- [🗂 仓库结构](#-仓库结构)
- [🧭 Roadmap](#-roadmap)
- [📄 License](#-license)

## 🚀 快速开始

### 1. 安装

从 GitHub 安装：

```bash
pip install "git+https://github.com/OceanGPT/OceanGraph.git#subdirectory=oceangraph"
```

本地开发安装：

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
python -m pip install -e ./oceangraph
```

安装后应能运行：

```bash
oceangraph -h
```

### 2. 获取 API Token

打开 [OceanGraph API Access 页面](http://111.228.56.206:8688/#quick-start)，创建个人 `og_live_...` token，并妥善保存。

> 详细说明见 [🔑 API Token](#-api-token)。

### 3. 配置

设置托管 API 地址和个人 token：

```bash
export OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
export OCEANGRAPH_API_KEY="og_live_your_token_here"
export OCEANGRAPH_RUNS_DIR="./runs"
export OCEANGRAPH_TIMEOUT=300
export OCEANGRAPH_LLM_BASE_URL="https://your-provider.example/v1"  # optional
export OCEANGRAPH_LLM_API_KEY="your_llm_api_key_here"              # optional
export OCEANGRAPH_LLM_MODEL="your-model-name"                     # optional
export OCEANGRAPH_LLM_TIMEOUT=120                                 # optional
```

> 详细说明见 [🤖 可选 LLM Synthesis](#-可选-llm-synthesis) 和 [⚙️ 配置](#️-配置)。

### 4. 检查

```bash
oceangraph health
oceangraph config
oceangraph auth status
oceangraph auth usage
```

> 详细说明见 [🧪 环境与认证检查](#-环境与认证检查)。

### 5. 第一次检索

```bash
oceangraph search-events \
  --query "recent coral bleaching caused by marine heatwaves" \
  --top-k 5 \
  --time-range year
```

命令会把完整 artifact 包保存到 `runs/<run_id>/`。

### 6. 生成报告

```bash
oceangraph report trend \
  --query "coral bleaching trends under warming oceans" \
  --top-k 5
```

报告会保存为 `runs/<run_id>/report-trend.md`。

## 🔑 API Token

OceanGraph 检索需要个人 `og_live_...` API token。

1. 打开 [OceanGraph API Access 页面](http://111.228.56.206:8688/#quick-start)。
2. 进入页面中的 **API Access** 区域。
3. 完成邮箱验证。
4. 创建 token，并在展示时复制保存。

token 明文只展示一次。不要把真实 token 提交到 git、写进 README 示例，或保存进运行产物。

## 🤖 可选 LLM Synthesis

OceanGraph CLI **不会**内置共享 LLM key。希望使用 LLM-assisted synthesis 的用户，需要配置自己的 OpenAI-compatible provider。

如果只需要 deterministic evidence report，可以保持这些变量为空。

```bash
export OCEANGRAPH_LLM_BASE_URL="https://your-provider.example/v1"
export OCEANGRAPH_LLM_API_KEY="your_llm_api_key_here"
export OCEANGRAPH_LLM_MODEL="your-model-name"
export OCEANGRAPH_LLM_TIMEOUT=120
```

配置后，report 命令会尝试基于 evidence 生成 synthesis，并保存已脱敏的 LLM provenance 文件。如果 provider 不可用，deterministic 报告仍会生成，终端会显示简短失败原因。

## ⚙️ 配置

### 运行时环境变量

| 变量 | 是否必需 | 默认值 | 含义 |
| --- | --- | --- | --- |
| `OCEANGRAPH_API_BASE_URL` | 否 | `http://111.228.56.206:8688` | 托管 OceanGraph API 地址。 |
| `OCEANGRAPH_API_KEY` | 检索、报告、auth 需要 | 空 | 个人 `og_live_...` token。 |
| `OCEANGRAPH_RUNS_DIR` | 否 | `./runs` | 本地 run artifacts 保存目录。 |
| `OCEANGRAPH_TIMEOUT` | 否 | `300` | HTTP 超时时间，单位秒；paper RAG 慢时可调大。 |
| `OCEANGRAPH_LLM_BASE_URL` | 可选 | 空 | 用于 synthesis 的 OpenAI-compatible LLM base URL。 |
| `OCEANGRAPH_LLM_API_KEY` | 可选 | 空 | 用户自己的 LLM provider key。 |
| `OCEANGRAPH_LLM_MODEL` | 可选 | 空 | provider 中的模型名。 |
| `OCEANGRAPH_LLM_TIMEOUT` | 可选 | `120` | LLM 请求超时时间，单位秒。 |

### Windows CMD

```bat
set OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
set OCEANGRAPH_API_KEY=og_live_your_token_here
set OCEANGRAPH_RUNS_DIR=.\runs
set OCEANGRAPH_TIMEOUT=300
```

### Windows PowerShell

```powershell
$env:OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
$env:OCEANGRAPH_API_KEY="og_live_your_token_here"
$env:OCEANGRAPH_RUNS_DIR=".\runs"
$env:OCEANGRAPH_TIMEOUT="300"
```

### Linux / macOS

```bash
export OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
export OCEANGRAPH_API_KEY="og_live_your_token_here"
export OCEANGRAPH_RUNS_DIR="./runs"
export OCEANGRAPH_TIMEOUT=300
```

## 🧪 环境与认证检查

安装和配置后，建议先运行这些检查，尤其是在第一次 evidence 检索前。

| 命令 | 什么时候使用 | 正常结果 |
| --- | --- | --- |
| `oceangraph health` | 检查托管 OceanGraph 服务是否可访问。 | 打印 API 状态和 base URL。 |
| `oceangraph config` | 确认 CLI 实际读取到的本地配置。 | 打印 base URL、runs 目录、timeout 和脱敏 key 状态。 |
| `oceangraph auth status` | 验证当前 `og_live_...` token 是否被服务端接受。 | 打印认证状态，不暴露完整 token。 |
| `oceangraph auth usage` | 服务端返回 usage 信息时查看 token 用量。 | 打印紧凑 usage 摘要。 |

+ 如果 `config` 显示 API key 缺失，请设置 `OCEANGRAPH_API_KEY`。
+ 如果 auth 命令返回 `401`，请从 API Access 页面重新创建 token。
> 更多修复方式见 [🚨 常见问题](#-常见问题)。

## 🧩 支持的用户服务

### Evidence 检索

| 命令 | 使用场景 | 主要输出 |
| --- | --- | --- |
| `oceangraph search-papers` | 围绕科学问题检索 paper 证据，并定位到 matched section 粒度。 | 带论文证据的 run artifacts。 |
| `oceangraph search-events` | 围绕海洋事件和近期公共信号检索 news 证据。 | 带新闻证据的 run artifacts。 |
| `oceangraph search-evidence` | 围绕同一主题一次性检索论文侧和新闻侧证据。 | 一个 combined evidence run。 |

参数和用例详见 [🔎 Evidence 检索命令](#-evidence-检索命令)。

### 专题报告

| 命令 | 使用场景 | 主要输出 |
| --- | --- | --- |
| `oceangraph report literature` | 把 paper section evidence 组织成文献综述材料。 | `report-literature.md`。 |
| `oceangraph report event` | 把 news evidence 组织成海洋事件分析报告。 | `report-event.md`。 |
| `oceangraph report concept` | 围绕明确概念解释定义、相关实体、科学证据和公共信号。 | `report-concept.md`。 |
| `oceangraph report trend` | 结合长期研究线索和近期事件信号讨论趋势主题。 | `report-trend.md`。 |

参数和用例详见 [🧠 报告命令](#-报告命令)。

### 现有输出管理

| 命令 | 使用场景 | 主要输出 |
| --- | --- | --- |
| `oceangraph run list` | 不手动打开文件夹，也能找到历史检索。 | 按时间排序的 run 列表。 |
| `oceangraph run show <run_id>` | 查看某次 run 的 query、状态、evidence 数量和 artifact 路径。 | 紧凑 run 摘要。 |
| `oceangraph run report <run_id>` | 不重新搜索，直接从已有 artifacts 重新生成基础 `summary.md`。 | 更新后的 `summary.md`。 |

## 🔎 Evidence 检索命令

检索命令是收集 OceanGraph evidence 并保存本地 artifacts 的最轻量入口。它们只生成基础 `summary.md`；如果需要任务型 Markdown 报告，请使用 [🧠 报告命令](#-报告命令)。

### 检索命令总表

| 命令 | 适合场景 | 保存的 evidence |
| --- | --- | --- |
| `oceangraph search-papers` | 需要论文证据和 matched sections 的科学问题。 | `evidence.json` 中的 paper evidence。 |
| `oceangraph search-events` | 近期海洋事件、新闻报道和公共信号。 | `evidence.json` 中的 news evidence。 |
| `oceangraph search-evidence` | 同一主题下同时需要论文侧和新闻侧证据。 | 一个 run 中的 combined paper + news evidence。 |

### 检索示例

```bash
oceangraph search-papers \
  --query "How does ocean acidification affect coral reef calcification?" \
  --top-k 5

oceangraph search-events \
  --query "recent coral bleaching caused by marine heatwaves" \
  --top-k 5 \
  --time-range year

oceangraph search-evidence \
  --query "marine heatwave impacts on coral bleaching" \
  --top-k 5
```

### 检索参数

| 参数 | 适用命令 | 含义 |
| --- | --- | --- |
| `--query` | 所有 search 命令 | 用户主题或问题。 |
| `--top-k` | 所有 search 命令 | 每类来源请求的 evidence 数量。 |
| `--time-range` | news 和 combined search | 可选时间意图，例如服务支持时使用 `year`。 |
| `--start-date`, `--end-date` | news 和 combined search | 可选日期边界。 |
| `--types` | search 命令 | 可选 evidence type hints。 |

每个 search 命令都会创建完整的 `runs/<run_id>/` 包，包含 `request.json`、`response.json`、`evidence.json`、`summary.md` 和 `metadata.json`。

## 🧠 报告命令

### 报告总表

| 报告 | 输入方式 | 检索策略 | 主要内容 | 输出 |
| --- | --- | --- | --- | --- |
| `report literature` | `--query` 或已有 `run_id` | Paper evidence | evidence map、核心论文、matched sections、source links、可选 synthesis | `report-literature.md` |
| `report event` | `--query` 或已有 `run_id` | News evidence | coverage、event clusters、source articles、timeline、可选 synthesis | `report-event.md` |
| `report concept` | 仅 `--query` | Paper + news evidence | working definition、相关实体、科学证据、公共信号、可选 synthesis | `report-concept.md` |
| `report trend` | 仅 `--query` | Paper + news evidence | 时间语义、长期研究信号、近期事件信号、变化方向判断、证据缺口 | `report-trend.md` |

### 报告示例

```bash
oceangraph report literature \
  --query "How does ocean acidification affect coral reef calcification?" \
  --top-k 5

oceangraph report event \
  --query "recent coral bleaching caused by marine heatwaves" \
  --top-k 5 \
  --time-range year

oceangraph report concept \
  --query "ocean acidification" \
  --top-k 5

oceangraph report trend \
  --query "coral bleaching trends under warming oceans" \
  --top-k 5
```

`report literature` 和 `report event` 也可以从已有 run 重新生成：

```bash
oceangraph report literature <run_id>
oceangraph report event <run_id>
```

`report concept` 和 `report trend` 有意只接受 `--query`。已有 search query 不一定是一个干净概念或明确时间问题，因此需要用户显式写出概念或趋势主题。

### 常用参数

| 参数 | 适用命令 | 含义 |
| --- | --- | --- |
| `--query` | 所有 report 命令 | 用户主题或问题。 |
| `run_id` | literature、event | 读取已有 run，不重新请求 API。 |
| `--top-k` | query 入口 | 每个 search endpoint 请求的 evidence 数量。 |
| `--time-range` | event/trend/news search | 传给 API 的可选时间意图。 |
| `--start-date`, `--end-date` | event/trend/news search | 传给 API 的可选日期边界。 |
| `--types` | search 命令 | 传给 API 的可选 evidence type hints。 |
| `--llm-max-items` | report 命令 | 打包给可选 LLM synthesis 的 evidence 上限，默认 `12`。 |

## 🛠 CLI-First 工作流

```bash
# 1. 检查托管 API
oceangraph health

# 2. 检查本地配置，不泄漏 token
oceangraph config

# 3. 检索 paper section evidence
oceangraph search-papers --query "How does ocean acidification affect coral reef calcification?" --top-k 5

# 4. 检索 news event evidence
oceangraph search-events --query "recent coral bleaching caused by marine heatwaves" --top-k 5 --time-range year

# 5. 同时检索两类来源
oceangraph search-evidence --query "marine heatwave impacts on coral bleaching" --top-k 5

# 6. 浏览本地 artifacts
oceangraph run list
oceangraph run show <run_id>
```

检索命令始终保存本地 run 包。后续命令读取这些 artifacts，而不是把所有结果只留在终端输出里。

## 📦 输出与 Artifacts

每次 evidence search 会创建：

```text
runs/<run_id>/
  request.json
  response.json
  evidence.json
  summary.md
  metadata.json
```

报告命令会新增派生文件：

```text
runs/<run_id>/
  report-literature.md
  report-event.md
  report-concept.md
  report-trend.md
  synthesis*.json              # 仅在 LLM synthesis 成功时出现
  llm-request*.json            # 已脱敏的请求 provenance
  llm-response*.json           # provider 原始响应
```

### Artifact 文件说明

| 文件 | 作用 |
| --- | --- |
| `request.json` | 用于复现本次 run 的用户输入和请求 metadata；不保存 bearer token。 |
| `response.json` | API 原始响应，便于复现和排查。 |
| `evidence.json` | normalized evidence schema v2，包含公共字段和 `paper`/`news` 专属 metadata。 |
| `summary.md` | base search 的人类/Agent 可读简短报告。 |
| `metadata.json` | run provenance、状态、时间戳、evidence 数量和派生 artifact 索引。 |
| `report-*.md` | 面向具体任务的 Markdown 报告。 |
| `synthesis*.json` | LLM synthesis 成功时保存的结构化生成结果。 |

### Evidence 来源

| Source | 用户可读 evidence | 主要用于 |
| --- | --- | --- |
| `paper_wiki` | 论文与 matched section evidence。 | 论文检索、文献报告、concept/trend 报告。 |
| `news_wiki` | 新闻文章与 event cluster evidence。 | 事件检索、事件报告、concept/trend 报告。 |

Schema v2 会固定保留 `summary`、`url`、`keywords`、`graph_path` 等必要公共字段，即使值为空。论文专属 metadata 放在 `paper`，新闻专属 metadata 放在 `news`，不会输出跨来源不适用字段。

```json
{
  "schema_version": "2.0",
  "items": [
    {
      "rank": 1,
      "source": "paper_wiki",
      "type": "paper_section",
      "title": "Example paper title",
      "summary": "Matched section evidence...",
      "url": "",
      "paper": {
        "publication": {"year": 2019, "provenance": "raw.paper.year"},
        "study_period": {"start_year": 1986, "end_year": 2017, "provenance": "text_inferred"}
      },
      "raw": {}
    }
  ]
}
```

Schema v2 有意不兼容旧 workflow report 重建。旧 run 如果没有 `schema_version: "2.0"`，建议使用当前 CLI 重新运行 query。

## 🚨 常见问题

| 现象 | 检查方式 |
| --- | --- |
| `oceangraph: command not found` | 用 `python -m pip install -e ./oceangraph` 重新安装，并确认 Python Scripts 目录在 `PATH` 中。 |
| `OCEANGRAPH_API_KEY configured: no` | 设置 `OCEANGRAPH_API_KEY` 为个人 `og_live_...` token。 |
| `401 Unauthorized` | token 缺失、过期或复制错误；从 API Access 页面重新创建 token。 |
| search timeout | 增大 `OCEANGRAPH_TIMEOUT`，例如 `600`。 |
| LLM synthesis unavailable | 配置 `OCEANGRAPH_LLM_BASE_URL`、`OCEANGRAPH_LLM_API_KEY`、`OCEANGRAPH_LLM_MODEL`，或直接使用无 LLM 的 deterministic report。 |
| 旧 run 无法重建新报告 | 用当前 CLI 重新运行 query，使 `evidence.json` 使用 schema v2。 |

## 🗂 仓库结构

```text
README.md
README_zh.md
.env.example
.gitignore
LICENSE
run_oceangraph.py
oceangraph/
  pyproject.toml
  README.md
  src/oceangraph/
    cli.py
    client.py
    config.py
    artifacts.py
    evidence.py
    reports.py
  tests/
```

## 🧭 Roadmap

- 更丰富的 report export，例如 Markdown bundle 和 CSV evidence index。
- 后续可读取 OceanGraph run artifacts 的 Agent/Skill 工作流。
- 当托管 API 暴露更多结构化 graph/entity metadata 后，进一步强化相关实体和图谱解释。

## 📄 License

This project is licensed under the MIT License. See [LICENSE](./LICENSE) for details.
