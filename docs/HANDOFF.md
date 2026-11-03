# OceanGraph 功能与运行交接

## 功能

OceanGraph 通过网页、终端 Session 和单次 `ask` 提供海洋科学研究服务。Agent 选择任务 Skill，调用托管 API 检索论文／新闻证据，并使用用户配置的模型完成相应判定和英文概括。Workspace 保存研究数据，Session 保存多轮交流，结果以报告、HTML 汇总和 Resource 交付。

| Skill | 功能 |
| --- | --- |
| ocean-quick-evidence | 收集少量可追溯的论文或事件证据。 |
| ocean-literature-review | 生成覆盖计划、论文地图、证据矩阵和综述。 |
| ocean-event-investigator | 整理事件时间线、新闻来源和机制证据。 |
| ocean-trend-report | 分析研究演变、公共信号和可评估的观测趋势。 |
| ocean-claim-verifier | 根据支持、反对和条件证据核验主张。 |
| ocean-research-gap-map | 展示研究覆盖、空白和未知区域。 |
| ocean-hypothesis-grounding | 比较研究想法与已有工作，评估限定范围内的重叠。 |
| ocean-hypothesis-generator | 根据证据和缺口生成可检验假设。 |
| ocean-observation-planner | 为已保存假设设计数据需求和观测计划。 |
| ocean-data-validation | 根据已批准的本地分析判断数据支持范围。 |

科学文件支持 PDF、XML/TEI、JSON/JSONL、NetCDF/CDF 和 Resource。产物包括文献与证据、报告、Claim／研究图谱、观测与分析计划、可复用 Resource。

## 配置与使用

在仓库根目录安装并配置：

```bash
python -m pip install -e ./oceangraph
cp .env.example .env
```

本地 NetCDF 分析使用 `python -m pip install -e './oceangraph[observations]'`。

| 配置 | 用途 |
| --- | --- |
| `OCEANGRAPH_API_BASE_URL`、`OCEANGRAPH_API_KEY` | OceanGraph 托管检索服务及个人 Token。 |
| `OCEANGRAPH_LLM_BASE_URL`、`OCEANGRAPH_LLM_API_KEY`、`OCEANGRAPH_LLM_MODEL` | 科学语义判定与英文概括所用的模型。 |
| `OCEANGRAPH_WORKSPACES_DIR`、`OCEANGRAPH_RUNS_DIR` | 持久状态与运行产物目录。 |
| `OCEANGRAPH_SESSION_SUMMARY`、`OCEANGRAPH_SESSION_SUMMARY_RETRIES` | 英文展示开关与校验重试次数，默认 `true`、`2`。 |

本地启动脚本读取 `.env`；安装后的 `oceangraph` 命令读取已导出的环境变量。在线检索需要 OceanGraph Token，依赖模型的评估需要完整模型配置。基础检索、确定性报告和本地状态管理可独立使用。

```bash
# 网页
./scripts/oceangraph-local web --no-browser
# 终端持续对话
./scripts/oceangraph-local session "coral research" --workflow-mode standard --max-requests 3
# 单次任务
./scripts/oceangraph-local ask 'Claim: Marine heatwaves will cause all corals to die.' --max-requests 3
```

网页聊天位于 `http://127.0.0.1:8765/chat`，研究工作台位于 `/`。聊天支持创建会话、提问、追问、查看英文证据概括与 HTML 汇总；工作台提供文件上传、研究视图和审批控件。

终端命令：`/exit` 保存退出，`/history` 查看提问，`/papers` 查看来源，`/html` 查看汇总，`/status` 查看设置，`/budget N` 设置检索上限，`/attach PATH` 附加文件，`/approve ID` 确认检查点。同名会话可恢复。会话管理支持 `session "名称" --delete`，经确认将历史移入本地回收目录，研究 Workspace 保留。

## 状态与执行

| 目录 | 内容 |
| --- | --- |
| `workspaces/<id>/` | 研究目标、证据、来源、图谱、任务状态、报告及 Resource。 |
| `workspaces/.sessions/<name-hash>/` | 命名会话、逐轮结果、英文视图与 HTML。 |
| `workspaces/.sessions/.trash/` | 会话回收目录。 |
| `runs/<id>/` | 检索请求、响应、标准化证据和运行记录。 |

网页和终端通过同一会话名称及 `OCEANGRAPH_WORKSPACES_DIR` 共享状态。写锁保护同名会话；网页发送前需退出持锁的终端。追问继承研究上下文并复用来源，历史查询读取缓存结果。

`--max-requests` 是每轮检索上限，受 Skill 和工作流档位共同约束；模型调用单独计数。英文展示的校验重试也计入模型调用。网页任务使用单 worker 队列，刷新页面可恢复当前服务器上的任务轮询。交流记录持久保存，排队／运行任务状态驻留内存；服务器重启后需检查保存状态再决定重试。

科学判定执行 Schema、来源 ID 与原文引句校验。英文展示保持科学判定、来源及交付状态。快速证据、综述、主张核验和想法查重具有自动交付检查；其他任务需人工验收。`partial` 表示仍有未满足条件，`met` 表示通过当前交付规则，科学结论仍需结合原始来源复核。科学文件分析遵循输入校验与审批流程。

## 接口

托管服务默认地址为 `http://111.228.56.206:8688`。论文检索使用 `POST /v1/search`，新闻检索使用 `POST /v1/search/news`；身份与用量查询使用 `/api/auth/me`、`/api/auth/usage`，认证方式为 Bearer Token。服务检查使用 `GET /api/health`。

本地网页接口由 `oceangraph web` 提供：

| 接口 | 功能 |
| --- | --- |
| `GET/POST /api/sessions` | 列出、创建、打开和设置会话。 |
| `GET /api/session?name=...` | 读取会话与英文展示。 |
| `POST /api/session-jobs` | 发送问题并获得任务 ID。 |
| `GET /api/jobs/<id>` | 查看执行状态和结果。 |
| `GET /api/session-journal?name=...` | 获取 HTML 汇总。 |
| `POST /api/session-delete` | 确认移除会话。 |

写请求使用 JSON；发送问题和移除会话使用 `confirmed: true`。凭据由服务端读取。服务默认监听 localhost；远程访问可使用 SSH 端口转发，公开部署需配置认证与访问控制。

## 维护入口

以下模块位于 `oceangraph/src/oceangraph/`：

| 模块 | 职责 |
| --- | --- |
| `cli.py`、`simple_mode.py`、`orchestration.py`、`skill_router.py` | 命令入口、任务编排与 Skill 路由。 |
| `sessions.py`、`conversation.py` | 命名会话、上下文解析、来源复用与写锁。 |
| `session_presenter.py`、`session_reports.py` | 英文展示、缓存与 HTML。 |
| `web.py`、`web_sessions.py`、`web_jobs.py`、`web/` | HTTP、异步任务与网页。 |
| `client.py`、`sources.py`、`retrieval.py` | 托管 API、来源适配与预算检索。 |
| `task_acceptance.py`、`quotes.py`、`evidence_requirements.py` | 交付验收、引句与证据校验。 |
| `workspace.py`、`graph_ledger.py`、`resource_bundle.py` | 研究状态、图谱和 Resource。 |
| `data/`、`schema/` | Skill 规则、提示词、公开数据目录元信息与产物契约。 |

本地运行自检：`python scripts/verify-minimal-release.py`。最小运行包生成：`python scripts/build-minimal-release.py --output dist/release-candidate`，输出目录需不存在。凭据使用本地环境配置，交付文件由白名单和敏感内容检查约束。

用户操作与配置示例见 [README](../README_zh.md)。
