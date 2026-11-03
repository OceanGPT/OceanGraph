<h1 align="center">OceanGraph: 面向海洋科学的知识图谱研究工作流</h1>

<p align="center">
  🌐 <a href="./README.md">English</a>
</p>

<p align="center">
  一个可通过 pip 安装的 OceanGraph client / CLI，用于基于托管 OceanGraph 知识图谱开展海洋科学研究工作流。
</p>

<p align="center">
  🌊 <a href="https://precise-broadcast-editing-dietary.trycloudflare.com/"><strong>在线体验 OceanGraph</strong></a> · <a href="http://111.228.56.206:8688/">检索服务与 Token</a> · <a href="#-快速开始">本地开始</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.9-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Interface" src="https://img.shields.io/badge/interface-Web%20%2B%20CLI-purple">
  <img alt="Artifacts" src="https://img.shields.io/badge/outputs-local%20artifacts-orange">
</p>


---

## ✨ 总览

OceanGraph 帮助你把一个海洋科学问题变成有来源的研究记录：查找论文与新闻证据，核验主张、比较研究想法，在同一会话中继续追问，并保存可查阅的报告和 HTML 汇总。

你可以通过网页 Session、终端 Session 或单次 `ask` 调用进入共用的 Agent 流程：

- **统一 Agent（推荐）：** 在本地网页直接提问，使用 `oceangraph session` 连续交流，或用 `oceangraph ask` 描述研究目标。内置 Agent 会选择 Skills、检索证据、生成任务产物，并把多轮状态保存在 Workspace 中。
- **直接 CLI（可选）：** 当你已经确定要执行哪一种检索或报告时，可以直接使用 `search-*` 或 `report *`。

报告记录获得的证据、来源和局限；配置自己的 OpenAI-compatible 模型后，可进行相应的科学语义判定和英文概括。证据不足时，结果会保留缺口与未完成状态。

<a id="oceangraph-service"></a>

## 🌊 OceanGraph 服务与研究入口

[OceanGraph 托管服务](http://111.228.56.206:8688/)提供本项目接入的海洋科学证据检索能力。围绕珊瑚白化、海洋热浪、海草恢复与蓝碳等主题，客户端调用其论文和新闻检索接口，获得匹配文段及来源信息，用于进一步查阅、比较和分析。服务首页同时提供 API 访问入口，用户在此获取自己的 Token。

本仓库将这些检索结果接入可持续开展的研究工作流：Agent 选择任务 Skill，Session 保存研究目标和历次交流，Workspace 记录证据及产物。用户可以从一个问题出发，接着追问反例、补充条件、比较已有方法，再查看带来源和局限的报告。

### 网页公开资源统计

![OceanGraph 网页公开的知识图谱资源构成和分类统计](docs/assets/oceangraph-statistics.png)

来源：[OceanGraph 服务首页](http://111.228.56.206:8688/)，截取于 2026-11-03。图中为上游项目公布的发布资源概览，包含概念、论文、新闻及图谱节点／关系统计；在线检索与地图可能使用不同部署版本。

### 服务地址分别做什么？

| 入口 | 负责什么 | 何时使用 |
| --- | --- | --- |
| [OceanGraph 检索服务与 Token 入口](http://111.228.56.206:8688/) | 提供论文、新闻证据检索；对应 `OCEANGRAPH_API_BASE_URL` 和 `OCEANGRAPH_API_KEY`。 | 获取个人 Token、连接托管检索服务。 |
| [本地 Session 网页](http://127.0.0.1:8765/chat) | 输入问题、连续追问、阅读英文概括与证据、查看 HTML 汇总。 | 完成配置并启动 `web` 后，在浏览器开展研究。 |
| [本地研究工作台](http://127.0.0.1:8765/) | 上传科学文件、检查研究视图和产物、处理分析审批。 | 任务需要文件或高级操作时。 |
| 用户配置的模型服务 | 进行所需的科学语义判定和英文概括；使用 `OCEANGRAPH_LLM_*` 配置。 | 任务涉及主张核验、想法比较、假设生成或模型辅助表达时。 |

网页、终端 Session 和单次 `ask` 共用本地 Agent 流程。上游检索服务负责返回证据，本地层负责任务组织、多轮状态和结果交付；所需的模型判定调用用户配置的模型。

### 从哪条路径开始？

| 你的目标 | 建议入口 | 先看哪里 |
| --- | --- | --- |
| 直接输入问题，接着追问 | 网页 Session | [快速开始](#-快速开始)中的网页动图。 |
| 在终端持续开展研究 | `session "名称"` | [快速开始](#-快速开始)中的命令行动图。 |
| 完成一次任务或写脚本调用 | `ask "问题"`，或直接调用检索 API | [任务菜单](#-支持的任务与用户服务)、[API 接入参考](#hosted-api)。 |

例如：先核验“海洋热浪会导致所有珊瑚死亡”，再追问“重点寻找存活反例，并区分物种和水深”，最后询问“目前结论是什么”。Session 会继承研究上下文；读取已保存的结论时使用已有记录。

## 📑 目录

- [🌊 服务与研究入口](#oceangraph-service)
- [🚀 快速开始](#-快速开始)
- [🧾 阅读结果与继续探索](#reading-results)
- [🔌 托管 API 与本地会话接口](#hosted-api)
- [🔑 API Token](#-api-token)
- [🤖 可选 LLM Synthesis](#-可选-llm-synthesis)
- [⚙️ 配置](#️-配置)
- [🧪 环境与认证检查](#-环境与认证检查)
- [🧩 支持的任务与用户服务](#-支持的任务与用户服务)
- [🧭 统一 Agent 工作流](#-统一-agent-工作流)
- [🔎 Evidence 检索命令](#-evidence-检索命令)
- [🧠 Evidence 报告命令](#-evidence-报告命令)
- [🛠 可选的直接 CLI 工作流](#-可选的直接-cli-工作流)
- [📦 输出与 Artifacts](#-输出与-artifacts)
- [🧑‍💻 Agent Skills](#agent-skills)
- [🚨 常见问题](#-常见问题)
- [🗂 仓库结构](#-仓库结构)
- [🧭 Roadmap](#-roadmap)
- [📄 License](#-license)

## 🚀 快速开始

### 哪些是必需条件？

| 项目 | 要求 |
| --- | --- |
| Python 3.9+ 和 `oceangraph` 包 | **必需。** |
| OceanGraph API Token | **在线检索时必需。** `--offline --plan-only` 不需要。 |
| 研究问题 | 使用 `ask` 时**必需**。 |
| OpenAI-compatible LLM | **科学语义判定和英文概括需要。** 基础检索、路由、确定性报告和 Resource 管理可不配置。 |
| 本地 PDF/XML/JSON/NetCDF/Resource 文件 | **可选。** 只有任务需要本地材料时才输入。 |
| `--workspace-id` | **首次提问不需要。** 继续同一项研究时才复用返回的 ID。 |
| `search-*` 和 `report *` 命令 | 按需直接调用检索或报告接口。 |
| Observation 依赖 | **可选。** 只有本地 NetCDF 分析需要安装 `observations` extra。 |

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

需要本地 NetCDF/观测分析时，再安装可选依赖：

```bash
python -m pip install -e "./oceangraph[observations]"
```

安装后应能运行：

```bash
oceangraph -h
```

### 2. 获取 API Token

打开 [OceanGraph API Access 页面](http://111.228.56.206:8688/#quick-start)，创建个人 `og_live_...` token，并妥善保存。

> 详细说明见 [🔑 API Token](#-api-token)。

### 3. 配置检索与模型

本地仓库用户先复制配置模板：

```bash
cp .env.example .env
```

在 `.env` 中填写自己的配置。下面所有密钥与模型名均为占位符：

```dotenv
OCEANGRAPH_API_BASE_URL=http://111.228.56.206:8688
OCEANGRAPH_API_KEY=your_oceangraph_token
OCEANGRAPH_LLM_BASE_URL=https://your-provider.example/v1
OCEANGRAPH_LLM_API_KEY=your_llm_api_key
OCEANGRAPH_LLM_MODEL=your-model-name
```

| 使用目标 | 所需配置 |
| --- | --- |
| 在线论文／新闻检索、基础证据报告 | OceanGraph 地址和个人 Token。 |
| 使用在线证据做科学判定、比较想法，并生成英文概括 | 检索配置，加上模型地址、模型密钥和模型名。 |
| 打开会话、查看已保存记录、恢复或删除会话 | 使用原来的状态目录；这些本地操作不新增 API／模型调用。 |
| 本地 NetCDF 分析 | 用户提供的文件和 `observations` 可选依赖；所需审批仍需确认。 |

`./scripts/oceangraph-local` 自动读取 `.env`。使用安装后的 `oceangraph` 时，在终端导出相同环境变量；各平台示例见[配置](#️-配置)。未配置所需模型时，依赖它的科学评估不能视为已完成。

> 配置模板使用自己的凭据填写；`.env` 留在本机。更详细的接口接入见 [API 参考](#hosted-api)。

### 4. 检查连接（推荐）

```bash
./scripts/oceangraph-local health
./scripts/oceangraph-local config
./scripts/oceangraph-local auth status
./scripts/oceangraph-local auth usage
```

在线任务开始前建议运行前三项检查；`auth usage` 只是可选的账户用量查询。

> 详细说明见 [🧪 环境与认证检查](#-环境与认证检查)。

### 5. 使用统一 Agent（推荐）

配置好 API 和模型后，选择网页或终端进行连续对话。两种入口共用命名 Session。

**网页对话**

```bash
./scripts/oceangraph-local web --no-browser
```

打开 **http://127.0.0.1:8765/chat**，点击 **New session**，填入名称后直接提问。右侧是问题，左侧是英文概括、证据和局限；继续输入即可追问。**HTML journal** 汇总完整过程，刷新或重新打开可恢复记录。右上角 **Delete session** 经确认后删除会话。研究工作台位于 `/`，提供文件上传和高级操作。服务运行在远程机器时，先用 SSH 转发 8765 端口，再在本地浏览器打开。

![网页端完整操作：创建、提问、追问、恢复和删除](docs/assets/web-session.gif)

**命令行对话**

```bash
./scripts/oceangraph-local session "seagrass-demo" --workflow-mode standard --max-requests 3
```

进入后输入问题并按 Enter，可按顺序尝试动图中的三次提问：

```text
Could you give me a short literature review on how seagrass restoration affects blue carbon storage?
And can you focus on field studies, especially how long the extra carbon stays stored?
So, what's the takeaway so far?
```

`/html` 返回 HTML 汇总链接，`/papers` 查看文献，`/exit` 保存退出。之后运行同名命令继续，`/history` 查看历史。退出后可删除会话：

```bash
./scripts/oceangraph-local session "seagrass-demo" --delete
# 输入 y 确认；直接回车或 n 取消。
```

![命令行完整操作：提问、追问、HTML、恢复和删除](docs/assets/cli-session.gif)

动图使用此前在线验证过的答案做本地回放，终端输出作了节选，等待时间缩短。画面中的调用计数属于原测试；录制本身未新增 API 或模型调用。

本地启动脚本自动读取 `.env`；安装后的 `oceangraph` 命令读取已导出的环境变量。两端使用同一个 `OCEANGRAPH_WORKSPACES_DIR` 即可共享会话。切换到网页发送前，先退出占用该会话的终端。删除只把会话历史移入本地 `.sessions/.trash`，研究 Workspace、论文、证据和报告保留；再次使用已删除的名称会新建会话。

`--max-requests` 是**每轮检索上限**，不限制模型调用次数；工作流可能使用更低的上限。配置 LLM 后，英文展示最多重试两次，保留原科学判定、来源和交付状态。读取历史、重新打开和 `/html` 使用缓存，不新增模型调用；可用 `OCEANGRAPH_SESSION_SUMMARY=false` 关闭额外的英文展示步骤。

单次任务：

```bash
oceangraph ask "Claim: Marine heatwaves will cause all corals to die." --max-requests 3
```

`Status` 表示执行状态，`Task acceptance` 表示交付验收。`met` 表示通过当前自动规则，`needs_more_evidence`、`needs_review` 仍需补充证据或人工复核；这些检查不能替代原文核验和专家判断。

### 6. 继续同一项研究（可选）

使用 Session 时，重新进入同名 Session 即可。下面的 `--workspace-id` 用法适用于单次 `ask` 调用。

只有需要让后续问题复用相同证据和研究状态时，才使用返回的 Workspace ID：

```bash
oceangraph ask \
  "继续检查 2015 年后的反向证据和适用边界" \
  --workspace-id WS-... \
  --max-requests 2
```

用 `--workflow-mode flash`、`standard` 或 `full` 控制研究深度；用 `--plan-only` 在不调用 Hosted API 的情况下预览路由。

同一工作区保存会话状态，支持“继续查”“那夜间冷却速度呢？”和“第二篇有什么不足？”等有明确上下文的续问：

```bash
oceangraph ask "那夜间冷却速度呢？" --workspace-id WS-... --max-requests 2
oceangraph ask "第二篇有什么不足？" --workspace-id WS-... --max-requests 0
```

后一条在想法查重流程中只复用保存的片段，仍可能调用已配置的模型进行新判定；`--max-requests 0` 不代表关闭模型。“还缺什么证据？”和“目前结论是什么？”只读取历史记录，不调用检索或模型。指标替换不明确时，可写“把夜间海表温度恢复速度换成盐度变化率”。查看 `report-conversation.md` 可核对解析后的问题、文献编号和复用情况。

当前是规则约束的会话层，不能保证理解任意省略句；指代不唯一时会请求澄清。文献不足分析限于保存片段与当前研究想法的比较。用 `--new-topic` 为新主题创建独立 Workspace；普通续问不用 `--resume`。

### 可选：直接检索

当你明确只需要一次检索、不需要 Agent 规划研究任务时，使用这条路径：

```bash
oceangraph search-events \
  --query "coral bleaching" \
  --top-k 5
```

命令会把检索产物保存到 `runs/<run_id>/`。

### 可选：生成固定报告

当你明确需要某一种预定义报告时，使用这条路径：

```bash
oceangraph report trend \
  --query "coral bleaching trends under warming oceans" \
  --top-k 5
```

报告保存为 `runs/<run_id>/report-trend.md`。

<a id="reading-results"></a>

## 🧾 阅读结果与继续探索

每轮先看**概括和结论**，再核对**证据与局限**。打开 HTML journal 查看完整轨迹。

| 看到的内容 | 表示什么 | 下一步 |
| --- | --- | --- |
| Conclusion / Verdict | 当前证据支持范围内的判定。 | 对照来源，检查对象、时间、区域和条件。 |
| Evidence | 支持、反对或限定结论的文段与来源。 | 展开原文片段，必要时阅读原论文。 |
| Limits | 未覆盖范围、证据不足或未通过的检查。 | 针对一个明确缺口追问。 |
| Next question | 基于当前结果提出的探索方向。 | 按自己的研究目标决定是否继续。 |
| `success` / `completed` | 当前执行步骤完成。 | 继续看交付验收；单纯历史读取完成也会出现该状态。 |
| `partial` | 有部分产物，仍存在未完成的检索、判定或交付要求。 | 查看局限，补充证据、配置或输入。 |
| `met` / `needs_more_evidence` / `needs_review` | 任务交付通过当前规则、仍缺证据、或需人工复核。 | 自动规则通过后仍需核对科学来源。 |

例如 `not_supported_by_current_evidence` 表示当前检索证据不支持该主张。需要结合反例和适用条件解释这个判定；不能仅凭一次检索把它扩大到所有海域和情形。

### 三种常见的下一步

- **补证据**：`Continue verification, focusing on survival counterexamples and water depth.` 在当前主题上继续搜索和评估。
- **读已有结论**：`What is the current conclusion?` 使用保存的结果，不新增检索或科学判定。
- **换研究主题**：新建一个不同名称的 Session，让目标和状态分别保存。

### 预算与调用计数

| 设置或计数 | 含义 |
| --- | --- |
| `--max-requests N` / 网页 Retrieval ceiling | 每轮检索上限；实际还受当前 Skill 与工作流档位限制。 |
| `--workflow-mode auto/flash/standard/full` | 选择研究档位；不同任务的检索深度和上限各自定义。 |
| Retrieval requests | 本轮实际发生的检索请求。 |
| Model calls | 科学判定与英文展示所用的模型调用；英文展示校验重试也计入。 |
| Reused sources | 当前轮次复用的既有来源。 |

较高的检索上限不保证产生更强结论。`--max-requests 0` 可在有可复用证据的任务中进行新判定，因此仍可能调用模型。历史读取则使用保存结果。预算与任务交付是否达标，需要分别查看。

<a id="hosted-api"></a>

## 🔌 托管 API 接入参考

这一节面向需要直接集成接口的开发者。网页和 Session 用户按快速开始配置；本地客户端封装认证、请求和证据保存。

<details>
<summary><strong>展开：认证、接口、请求示例和返回内容</strong></summary>

**服务地址与认证**

Base URL：`http://111.228.56.206:8688`。个人 Token 放在 `OCEANGRAPH_API_KEY`，受保护接口使用以下请求头：

```http
Authorization: Bearer YOUR_OCEANGRAPH_TOKEN
```

JSON 检索请求同时使用 `Content-Type: application/json`。OceanGraph Token 授权托管检索与账户接口；模型服务使用单独的 `OCEANGRAPH_LLM_API_KEY`。

**客户端当前使用的上游接口**

| 方法与路径 | 用途 | 认证 |
| --- | --- | --- |
| `GET /api/health` | 服务可达性检查。 | 不需要 Token。 |
| `GET /api/auth/me` | 查看当前 Token 状态。 | Bearer Token。 |
| `GET /api/auth/usage` | 查看服务返回的账户用量。 | Bearer Token。 |
| `POST /v1/search` | 论文与匹配文段检索。 | Bearer Token。 |
| `POST /v1/search/news` | 新闻和事件相关证据检索。 | Bearer Token。 |

**最小论文检索示例**

先在当前终端导出自己的 `OCEANGRAPH_API_BASE_URL` 和 `OCEANGRAPH_API_KEY`，然后执行：

```bash
curl "$OCEANGRAPH_API_BASE_URL/v1/search" \
  -H "Authorization: Bearer $OCEANGRAPH_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"marine heatwaves and coral bleaching","top_k":3}'
```

| 输入 | 含义 |
| --- | --- |
| `query` | 需要检索的主题或科学问题。 |
| `top_k` | 请求返回的候选证据条目数，与多轮检索次数分别控制。 |

原始响应由上游服务返回。通过本地 CLI 调用时，它保存在 `response.json`，并转换成 `evidence.json`；后者中的常用字段包括：

| 本地标准化字段 | 含义 |
| --- | --- |
| `title`、`summary` | 标题和可见证据内容。 |
| `url`、`source` | 来源链接与论文/新闻来源类别。 |
| `score`、`rank` | 服务返回的相关性分数与本地记录顺序；分数缺失时使用默认值。 |
| `paper` 或 `news` | 可获得的论文、文段或事件元信息。 |
| `provenance` | 客户端记录的提供方、时间和原始位置等来源信息。 |

服务没有提供的字段可能为空；匹配文段也可能只覆盖论文的一部分。需要结合证据检查，才能形成有范围限制的结论。

**连接或认证失败时**

`401/403` 时检查 Token 与服务授权；`429` 时检查账户用量并降低请求频率；超时或 `5xx` 时检查服务状态。账户额度和可用能力以服务实际返回为准。

</details>

<a id="local-session-api"></a>

### 本地 Session 接口

以下路径由 `oceangraph web` 启动的本地服务器提供，默认地址为 `http://127.0.0.1:8765`。浏览器的 Send 按钮通过这些接口进入共用的 Session 流程。

<details>
<summary><strong>展开：本地会话接口与最小发送示例</strong></summary>

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/sessions` | 列出保存的会话。 |
| `POST /api/sessions` | 用名称创建、重新打开或设置会话。 |
| `GET /api/session?name=...` | 获取当前会话及已保存的英文展示。 |
| `POST /api/session-jobs` | 发送问题，返回异步任务 ID。 |
| `GET /api/jobs/<id>` | 查看任务状态和结果。 |
| `GET /api/session-journal?name=...` | 获取交流记录的 HTML 汇总。 |
| `POST /api/session-delete` | 经确认将会话移到本地回收目录。 |

使用 JSON 请求，先创建会话，再发送问题：

```bash
curl http://127.0.0.1:8765/api/sessions \
  -H 'Content-Type: application/json' \
  -d '{"name":"coral-research","workflow_mode":"standard","max_requests":3}'

curl http://127.0.0.1:8765/api/session-jobs \
  -H 'Content-Type: application/json' \
  -d '{"name":"coral-research","request":"Claim: Marine heatwaves will cause all corals to die.","confirmed":true}'
```

发送后读取返回的 `job_id`，通过 `/api/jobs/<id>` 查询完成情况。这些本地接口由服务端读取已配置的检索和模型凭据。默认只绑定 localhost，适合本机使用或 SSH 端口转发；多人部署需另行配置认证与访问控制。

</details>

## 🔑 API Token

通过 `ask`、`search-*` 或 query 模式 `report` 进行在线检索时，需要个人 `og_live_...` API token；离线规划和纯本地操作不需要。

1. 打开 [OceanGraph API Access 页面](http://111.228.56.206:8688/#quick-start)。
2. 进入页面中的 **API Access** 区域。
3. 完成邮箱验证。
4. 创建 token，并在展示时复制保存。

token 明文只展示一次。不要把真实 token 提交到 git、写进 README 示例，或保存进运行产物。

## 🤖 可选 LLM Synthesis

OceanGraph CLI **不会**内置共享 LLM key。内置 Agent 的确定性路由和 Hosted API 检索不依赖 LLM；只有需要 LLM-assisted synthesis 或 adjudication 时，才配置自己的 OpenAI-compatible provider。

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
| `OCEANGRAPH_WORKSPACES_DIR` | 否 | `./workspaces` | 持久化多轮 Workspace 的保存目录。 |
| `OCEANGRAPH_SOURCE` | 否 | `hosted` | Agent 工作流使用的检索来源。 |
| `OCEANGRAPH_NETWORK_POLICY` | 否 | `online` | 设为 `offline` 时禁止网络检索。 |
| `OCEANGRAPH_TIMEOUT` | 否 | `300` | HTTP 超时时间，单位秒；paper RAG 慢时可调大。 |
| `OCEANGRAPH_LLM_BASE_URL` | 可选 | 空 | 用于 synthesis 的 OpenAI-compatible LLM base URL。 |
| `OCEANGRAPH_LLM_API_KEY` | 可选 | 空 | 用户自己的 LLM provider key。 |
| `OCEANGRAPH_LLM_MODEL` | 可选 | 空 | provider 中的模型名。 |
| `OCEANGRAPH_LLM_TIMEOUT` | 可选 | `120` | LLM 请求超时时间，单位秒。 |
| `OCEANGRAPH_SESSION_SUMMARY` | 可选 | `true` | 配置 LLM 后启用 Session 英文概括；历史读取不新增调用。 |
| `OCEANGRAPH_SESSION_SUMMARY_RETRIES` | 可选 | `2` | 概括输出校验失败后的额外重试次数，只能为 `0`、`1`、`2`；每次尝试均计入模型调用。 |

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

`$env:...` 只在当前 PowerShell 窗口临时生效。若希望以后每次打开终端或 Codex 桌面端都能直接使用 OceanGraph，可以一次性设置 Windows 用户级环境变量：

```powershell
[Environment]::SetEnvironmentVariable("OCEANGRAPH_API_BASE_URL", "http://111.228.56.206:8688", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_API_KEY", "og_live_your_token_here", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_RUNS_DIR", "D:\oceangraph-test\runs", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_TIMEOUT", "300", "User")
```

修改用户级环境变量后，需要重新打开终端或重启 Codex 桌面端。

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

## 🧩 支持的任务与用户服务

### Evidence 检索

| 命令 | 使用场景 | 主要输出 |
| --- | --- | --- |
| `oceangraph search-papers` | 围绕科学问题检索 paper 证据，并定位到 matched section 粒度。 | 带论文证据的 run artifacts。 |
| `oceangraph search-events` | 围绕海洋事件和近期公共信号检索 news 证据。 | 带新闻证据的 run artifacts。 |
| `oceangraph search-evidence` | 围绕同一主题一次性检索论文侧和新闻侧证据。 | 一个 combined evidence run。 |

> 参数和用例详见 [🔎 Evidence 检索命令](#-evidence-检索命令)。

### 专题报告

| 命令 | 使用场景 | 主要输出 |
| --- | --- | --- |
| `oceangraph report literature` | 把 paper section evidence 组织成文献综述材料。 | `report-literature.md`。 |
| `oceangraph report event` | 把 news evidence 组织成海洋事件分析报告。 | `report-event.md`。 |
| `oceangraph report concept` | 围绕明确概念解释定义、相关实体、科学证据和公共信号。 | `report-concept.md`。 |
| `oceangraph report trend` | 结合长期研究线索和近期事件信号讨论趋势主题。 | `report-trend.md`。 |

> 参数和用例详见 [🧠 Evidence 报告命令](#-evidence-报告命令)。

### 现有输出管理

| 命令 | 使用场景 | 主要输出 |
| --- | --- | --- |
| `oceangraph web` | 在 `/chat` 直接提问、追问；`/` 保留高级工作台。 | 持久会话、直接回答、HTML 汇总。 |
| `oceangraph session "name"` | 在终端用名称继续研究。 | 与网页共享 Session 和 Workspace。 |
| `oceangraph session "name" --delete` | 经确认后移除已结束的会话。 | 历史移入本地回收目录，研究产物保留。 |
| `oceangraph run list` | 不手动打开文件夹，也能找到历史检索。 | 按时间排序的 run 列表。 |
| `oceangraph run show <run_id>` | 查看某次 run 的 query、状态、evidence 数量和 artifact 路径。 | 紧凑 run 摘要。 |
| `oceangraph run report <run_id>` | 不重新搜索，直接从已有 artifacts 重新生成基础 `summary.md`。 | 更新后的 `summary.md`。 |

### Agent 编排的研究任务

网页、终端 Session 和 `ask` 共用以下任务。说明研究目标即可让 Agent 选择；后续问题应明确指出关注的条件或对象。表中的续问用于说明探索方向，具体执行仍取决于当前证据和已提供的输入。

| 任务 | 什么时候用／输入示例 | 主要产物 | 可以接着探索什么 |
| --- | --- | --- | --- |
| 快速证据 | “找三篇关于珊瑚白化的论文。” | 少量论文或事件证据及来源。 | 补充关键词，或转入综述。 |
| 文献综述 | “写一份海草恢复与蓝碳的文献综述。” | 覆盖计划、论文地图、证据矩阵、综述报告。 | 聚焦野外研究、时间尺度或争议。 |
| 事件调查 | “调查 2023 年北大西洋海洋热浪事件。” | 事件时间线、新闻来源、机制证据。 | 补查特定时段、地区或不同解释。 |
| 趋势报告 | “海洋热浪趋势是否增强？” | 研究演变、公共信号、可评估的观测趋势。 | 缩小区域、年代或观测指标。 |
| 主张核验 | “核验主张：海洋热浪会导致所有珊瑚死亡。” | 判定、支持／反对／条件证据及缺口。 | 查存活反例，区分物种和水深。 |
| 想法查重 | “检查利用夜间海温恢复速度预测珊瑚白化是否已有先例。” | 既有工作比较和限定范围的重叠风险。 | 对比具体方法、数据和时间尺度。 |
| 假设生成 | “根据珊瑚白化证据生成可检验假设。” | 带依据与检验方向的 Hypothesis Cards。 | 收敛一个候选，补充研究边界。 |
| 研究缺口图 | 在已有研究中：“生成当前主题的研究空白地图。” | 已检索、未检索、稀疏和未知区域。 | 补查一个明确的覆盖空缺。 |
| 观测规划 | 提供已保存假设：“为当前假设生成观测计划。” | 数据需求、变量、采样及分析草案。 | 准备适合的科学数据并审查计划。 |
| 数据验证 | 提供所需文件与已批准分析：“验证分析结果。” | 数据支持范围、分析关系及局限。 | 审查指标、适用范围和未检验部分。 |

主张核验、想法查重和假设生成的科学语义判定需要配置模型。研究缺口图需要已有研究状态；观测规划需要假设输入；数据验证需要相应文件与审批。缺少条件时，流程会请求输入或保留未完成状态。用 `ask --input` 或研究工作台提供 PDF、XML/TEI、JSON/JSONL、NetCDF/CDF、Resource 等文件；终端 Session 可使用 `/attach PATH`。

## 🧭 统一 Agent 工作流

```text
问题 + 可选本地文件
        -> Agent 路由
        -> 一个或多个任务 Skill
        -> 托管论文/新闻检索与本地分析
        -> 持久化 Workspace
        -> 报告、证据、图谱、审计记录与 Resource
```

托管 OceanGraph API 提供检索；本地 Agent 层负责任务路由、请求预算、多轮状态、本地科学文件处理、证据来源记录和可复用产物。

```bash
# 不联网，预览 Agent 选择的任务
oceangraph --offline ask \
  "调查 2024 年全球珊瑚白化事件" \
  --plan-only --json

# 查看已保存的 Workspace
oceangraph workspace show WS-...

# 导出并校验可复用 Resource
oceangraph resource export WS-... --output my-resource
oceangraph resource validate my-resource

# 启动本地浏览器界面
oceangraph web
```

网页对话位于 `http://127.0.0.1:8765/chat`，研究工作台位于 `/`。两者复用 Agent 流程，网页对话还与终端共享命名 Session 状态。

## 🔎 Evidence 检索命令

检索命令是收集 OceanGraph evidence 并保存本地 artifacts 的最轻量入口。它们只生成基础 `summary.md`；如果需要任务型 Markdown 报告，请使用 [🧠 Evidence 报告命令](#-evidence-报告命令)。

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
  --query "coral bleaching" \
  --top-k 5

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

## 🧠 Evidence 报告命令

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
  --query "coral bleaching" \
  --top-k 5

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

## 🛠 可选的直接 CLI 工作流

使用这条路径可自行选择各次检索和报告命令。

```bash
# 1. 检查托管 API
oceangraph health

# 2. 检查本地配置，不泄漏 token
oceangraph config

# 3. 检索 paper section evidence
oceangraph search-papers --query "How does ocean acidification affect coral reef calcification?" --top-k 5

# 4. 检索 news event evidence
oceangraph search-events --query "coral bleaching" --top-k 5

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

多轮研究还会为每个 Workspace 创建独立目录：

```text
workspaces/<workspace_id>/
  workspace.json
  evidence-ledger.json
  open-questions.json
  claims.jsonl
  claim-evidence-links.jsonl
  graph-nodes.jsonl
  graph-edges.jsonl
  queries.jsonl
  events.jsonl
```

每个 Workspace 独立保存目标、请求预算、检索证据、决策和输出。续问只会修改 `--workspace-id` 指定的 Workspace，因此不同研究任务不会共享可变状态。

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

`evidence.json` 主要面向 notebook、脚本和 Agent 工作流读取。普通用户可以优先阅读 `summary.md` 或 `report-*.md`；只有需要结构化 source records 时，再打开 `evidence.json`。

<a id="codex-skill"></a>
<a id="agent-skills"></a>

## 🧑‍💻 Agent Skills

OceanGraph 包含两层 Agent 能力。内置 `oceangraph ask` 路由器是默认产品入口，在 CLI 内选择任务 Skills；可选的 Codex 和 Claude Code 入口允许外部编程 Agent 在更广泛的对话中调用同一 CLI。两层都使用相同的托管检索 API 与本地产物。

### CLI with LLM API vs Agent Skill

| CLI with LLM API | Agent Skill |
| --- | --- |
| 用户输入精确命令。 | Agent 可根据用户自然语言判断何时使用 Skill、调用哪些命令、如何编排顺序。 |
| report 编排结构固定。 | Agent 可根据用户具体要求，灵活调整 report 结构和内容。 |
| 程序化。 | 灵活便捷。 |

### Skill 目录结构

平台入口很薄，真正的 OceanGraph 工作流规则只维护一份：

```text
agent-skills/
  shared/oceangraph-research/references/
  codex/oceangraph-research/
  claude/oceangraph-research/
```

### 设置

Codex 和 Claude Code 使用同一套 OceanGraph CLI 配置。先按照 [🚀 快速开始](#-快速开始) 中的步骤安装 CLI。

对于桌面端或长期使用的 Agent client，建议一次性设置 Windows 用户级环境变量，然后重启 Codex Desktop、Claude Code、终端或 IDE：

```powershell
[Environment]::SetEnvironmentVariable("OCEANGRAPH_API_BASE_URL", "http://111.228.56.206:8688", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_API_KEY", "og_live_your_token_here", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_RUNS_DIR", "D:\oceangraph-test\runs", "User")
[Environment]::SetEnvironmentVariable("OCEANGRAPH_TIMEOUT", "300", "User")
```

安装需要的 Agent Skill 入口：

```powershell
# Codex
New-Item -ItemType Directory -Force "$env:USERPROFILE\.codex\skills\oceangraph-research\references" | Out-Null
Copy-Item -Recurse -Force ".\agent-skills\codex\oceangraph-research\*" "$env:USERPROFILE\.codex\skills\oceangraph-research"
Copy-Item -Recurse -Force ".\agent-skills\shared\oceangraph-research\references\*" "$env:USERPROFILE\.codex\skills\oceangraph-research\references"

# Claude Code 项目级 skill
New-Item -ItemType Directory -Force ".\.claude\skills\oceangraph-research\references" | Out-Null
Copy-Item -Force ".\agent-skills\claude\oceangraph-research\skill.md" ".\.claude\skills\oceangraph-research\skill.md"
Copy-Item -Recurse -Force ".\agent-skills\shared\oceangraph-research\references\*" ".\.claude\skills\oceangraph-research\references"
```

如果只是一次性终端测试，也可以使用临时 `$env:...`，但需要从同一个 PowerShell 窗口启动 Codex CLI 或 Claude Code。

### 使用

在 Codex Desktop、Codex CLI 或 Claude Code 中打开项目后，先检查配置：

```text
请检查当前项目里的 OceanGraph CLI 配置。请运行 oceangraph config、oceangraph health、oceangraph auth status，不要做检索，不要生成报告。
```

确认通过后，就可以直接提出研究任务：

```text
请围绕 ocean acidification 写一份面向海洋方向研究生的概念说明。需要解释概念、列出论文证据和新闻信号、说明证据局限，并保存一份 Agent 加强版报告。
```

### Skill 输出

当 Skill 处理报告类任务时，run 目录里可能会出现：

```text
runs/<run_id>/
  report-concept.md             # CLI deterministic 报告
  report-concept.agent.md       # Agent 增强报告
  agent-synthesis.json          # Agent 使用了哪些 artifacts 的机器可读记录
```

> Agent 增强报告应明确区分 normalized evidence 和 Agent synthesis，并在关键判断旁标注 `P1`、`P2`、`N1` 等 evidence ID，方便用户核验。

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
agent-skills/
  shared/oceangraph-research/references/
  codex/oceangraph-research/
  claude/oceangraph-research/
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
docs/
  HANDOFF.md
  assets/
    web-session.gif
    cli-session.gif
scripts/
  oceangraph-local
```

## 🧭 Roadmap

- 更丰富的 report export，例如 Markdown bundle 和 CSV evidence index。
- 基于现有 Workspace 和 Resource 契约扩展 Agent/Skill 工作流。
- 当托管 API 暴露更多结构化 graph/entity metadata 后，进一步强化相关实体和图谱解释。

## 📄 License

This project is licensed under the MIT License. See [LICENSE](./LICENSE) for details.

维护者可以从精简的[交接文档](docs/HANDOFF.md)开始，了解配置、架构、隔离机制、验证方式和扩展入口。
