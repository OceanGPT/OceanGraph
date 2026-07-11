# OceanGraph CLI

[English](README.md) | 简体中文

OceanGraph CLI 是面向托管OceanGraph的命令行客户端。普通用户可以在终端里调用 paper/wiki 和 news/wiki 证据检索，并把每次运行保存成本地 artifacts，方便人类复盘、Notebook 读取或后续 Agent 继续使用。

## 快速开始

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph/oceangraph
pip install -e .
oceangraph -h
```

从 OceanGraph 网站的 API Access 页面获取 API token，配置环境变量，然后运行：

```bash
oceangraph health
oceangraph config
oceangraph search-papers --query "How does salinity affect upper-ocean stratification?" --top-k 5
oceangraph search-events --query "recent coral bleaching caused by marine heatwaves" --top-k 5
```

检索命令会把产物保存到 `runs/<run_id>/`。

## 安装

### 本地开发安装

```bash
cd oceangraph
pip install -e .
```

### 从 GitHub 安装

```bash
pip install "git+https://github.com/OceanGPT/OceanGraph.git#subdirectory=oceangraph"
```

如果希望隔离安装 CLI，也可以使用：

```bash
pipx install "git+https://github.com/OceanGPT/OceanGraph.git#subdirectory=oceangraph"
```

## API Token

OceanGraph 检索接口需要个人 `og_live_...` API token。

1. 打开 OceanGraph 网站。
2. 进入 API Access 页面。
3. 完成邮箱验证码验证。
4. 创建 token 后复制保存。

token 明文只展示一次。不要把真实 token 提交到 git、写进 README 示例，或保存进运行产物。

## 配置环境变量

默认 API base URL：

```text
http://111.228.56.206:8688
```

### Windows CMD

```bat
set OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
set OCEANGRAPH_API_KEY=og_live_your_token_here
set OCEANGRAPH_RUNS_DIR=.\runs
set OCEANGRAPH_TIMEOUT=300
set OCEANGRAPH_LLM_BASE_URL=https://your-llm-provider.example/v1
set OCEANGRAPH_LLM_API_KEY=sk_your_llm_key_here
set OCEANGRAPH_LLM_MODEL=your-llm-model
set OCEANGRAPH_LLM_TIMEOUT=120
```

### Windows PowerShell

```powershell
$env:OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
$env:OCEANGRAPH_API_KEY="og_live_your_token_here"
$env:OCEANGRAPH_RUNS_DIR=".\runs"
$env:OCEANGRAPH_TIMEOUT="300"
$env:OCEANGRAPH_LLM_BASE_URL="https://your-llm-provider.example/v1"
$env:OCEANGRAPH_LLM_API_KEY="sk_your_llm_key_here"
$env:OCEANGRAPH_LLM_MODEL="your-llm-model"
$env:OCEANGRAPH_LLM_TIMEOUT="120"
```

### Linux / macOS

```bash
export OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
export OCEANGRAPH_API_KEY="og_live_your_token_here"
export OCEANGRAPH_RUNS_DIR="./runs"
export OCEANGRAPH_TIMEOUT=300
export OCEANGRAPH_LLM_BASE_URL="https://your-llm-provider.example/v1"
export OCEANGRAPH_LLM_API_KEY="sk_your_llm_key_here"
export OCEANGRAPH_LLM_MODEL="your-llm-model"
export OCEANGRAPH_LLM_TIMEOUT=120
```

如果 paper/wiki RAG 检索较慢，可以把 `OCEANGRAPH_TIMEOUT` 调到 `600` 秒。
LLM 相关变量是可选配置，会被 report 命令用于基于 evidence 的 synthesis。OceanGraph CLI 不会内置共享 LLM key；开源用户需要配置自己的 OpenAI-compatible provider key，并且不要提交真实 LLM API key。

## 检查配置

```bash
oceangraph health
oceangraph config
```

`oceangraph config` 不会打印完整 API/LLM token，只会显示类似 `og_live_...abcd` 或 `sk_you...here` 的 masked token。

## 运行检索

### Paper + Wiki 证据检索

```bash
oceangraph search-papers \
  --query "How does salinity affect upper-ocean stratification?" \
  --top-k 5
```

调用接口：

```text
POST /v1/search
```

### News + Wiki 事件证据检索

```bash
oceangraph search-events \
  --query "recent coral bleaching caused by marine heatwaves" \
  --top-k 5 \
  --time-range year
```

调用接口：

```text
POST /v1/search/news
```

### 跨源综合证据检索

```bash
oceangraph search-evidence \
  --query "marine heatwave impacts on coral bleaching" \
  --top-k 5
```

该命令会顺序调用两个检索接口，并保存到同一个 run 目录。

搜索命令也支持保存用户意图字段。这些字段会写入 `request.json`，并在提供时传给 API：

```bash
oceangraph search-events \
  --query "coral bleaching" \
  --top-k 5 \
  --time-range year \
  --start-date 2026-01-01 \
  --end-date 2026-12-31 \
  --types news_event,wiki_entity
```

## Auth 命令

```bash
oceangraph auth status
oceangraph auth usage
```

这两个命令使用当前配置的 bearer token，不会打印完整 token。

## 输出与 Artifacts

每次检索命令都会创建：

```text
runs/<run_id>/
  request.json
  response.json
  evidence.json
  summary.md
  metadata.json
```

文件说明：

- `request.json`：保存 endpoint、method 和 JSON body，不保存 API token。
- `response.json`：保存 API 原始响应。
- `evidence.json`：使用 normalized evidence schema v2，保存稳定公共字段、`paper` 或 `news` 专属 metadata，并在 `raw` 中保留原始 item。
- `summary.md`：面向人类和 Agent 的简短报告。
- `metadata.json`：作为 provenance 和 artifact 索引，保存 evidence 数量、调用入口、状态、时间及派生报告。

`health`、`config`、`auth status`、`run list`、`run show` 等诊断或浏览命令只打印结果，不创建 run。凡是实际发起 evidence 检索的命令，都创建完整五件套；可以安全记录错误时，失败检索也会留下 run 供排查。

Evidence schema v2 会固定保留 `summary`、`url`、`keywords`、`graph_path` 等必要公共字段，即使值为空。论文专属 metadata 放在 `paper` 中，新闻专属 metadata 放在 `news` 中，不再输出跨来源不适用字段。

```json
{
  "schema_version": "2.0",
  "items": [
    {
      "source": "paper_wiki",
      "url": "",
      "graph_path": [],
      "paper": {
        "publication": {"year": 2019, "provenance": "raw.paper.year"},
        "study_period": {"start_year": 1986, "end_year": 2017, "provenance": "text_inferred"}
      }
    }
  ]
}
```

Schema v2 有意不兼容旧 workflow report 重建。旧 run 如果没有 `schema_version: "2.0"`，需要使用当前 CLI 重新运行 query。

## Run 管理

```bash
oceangraph run list
oceangraph run show <run_id>
oceangraph run report <run_id>
```

`run report` 会基于已有本地产物重新生成 `summary.md`，不会重新请求 API。

## 报告命令

大多数报告命令支持两种入口：

- 传入 `--query`：CLI 会先运行匹配的检索流程，再在新 run 目录里生成 Markdown 报告。
- 传入已有 `run_id`：CLI 只读取本地 artifacts 重新生成报告，不会重新请求 API。

```bash
oceangraph report literature --query "How does ocean acidification affect coral reef calcification?" --top-k 5
oceangraph report event --query "recent coral bleaching caused by marine heatwaves" --top-k 5 --time-range year
oceangraph report concept --query "ocean acidification" --top-k 5
oceangraph report trend --query "coral bleaching trends under warming oceans" --top-k 5

oceangraph report literature <run_id>
oceangraph report event <run_id>
```

如果同时提供 `run_id` 和 `--query`，非交互环境会默认使用已有 `run_id`；交互式终端会询问是否使用 `run_id`。

`report concept` 有意只支持 `--query`。已有 search 的 query 不一定是一个明确概念，因此必须由用户显式写出概念，CLI 再为它创建一次 concept-focused combined search run。

`report trend` 也只支持 `--query`，要求用户明确写出时间问题。时间线会区分论文发表年份、结构化或推断的研究区间、明确事件日期、新闻发布时间以及其他上下文年份；不会把新闻发布时间当成事件日期，也不会把 evidence timeline 宣称为统计趋势。

`report concept` 会展示 `wiki_context` 中明确的知识图谱关系；论文和新闻 evidence 会分别作为科学证据与公共信号保留。

生成文件会保存在对应 run 目录下，例如 `report-literature.md`，同时登记到 `metadata.json` 的 `derived_artifacts`。`report literature`、`report event`、`report concept` 和 `report trend` 一定会生成 deterministic evidence report；如果配置了 `OCEANGRAPH_LLM_API_KEY`，还会尝试 LLM synthesis。若 LLM 不可用，deterministic 报告仍会生成，终端会显示失败原因且不会泄漏 key。可以用 `--llm-max-items` 控制 synthesis 最多打包多少条 evidence，默认值是 `12`。


## 常见问题

### 缺少 token 或 401

先运行：

```bash
oceangraph config
```

确认 `OCEANGRAPH_API_KEY configured` 是 `yes`。如果 API 返回 401，请从 OceanGraph API Access 页面重新创建 token，并更新环境变量。

### 请求超时

Paper/wiki 检索可能比较慢。可以增大：

```bash
export OCEANGRAPH_TIMEOUT=600
```

Windows PowerShell：

```powershell
$env:OCEANGRAPH_TIMEOUT="600"
```

### Windows 上 command not found

可以先用：

```powershell
python -m pip install -e .\oceangraph
python .\run_oceangraph.py -h
```

如果仍然找不到 `oceangraph`，检查 Python Scripts 目录是否已经加入 `PATH`。

## 仓库结构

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

## Roadmap

- 后续可读取 OceanGraph run artifacts 的 Agent/Skill 工作流。
- 面向文献综述、事件报告、概念 brief 和趋势 evidence report 的报告命令。
- 可选 CSV、Markdown bundle 等导出格式。

## License

MIT

