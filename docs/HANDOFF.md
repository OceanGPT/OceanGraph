# OceanGraph 交接说明

## 定位与技术路线

保留原 OceanGraph 检索与报告接口，在客户端增加 Agent 路由、10 个任务 Skill、持久 Workspace、多轮 Session、英文结果概括、HTML 汇总和本地网页输入。没有重新训练模型，也没有替换服务端向量库。

```text
网页 /chat 或终端 session / ask
    → 共用任务路由与 Skill
    → Hosted API 检索论文/新闻 + 用户配置的模型进行判定或概括
    → Workspace 保存证据、来源、图谱和产物
    → Session 保存多轮记录与英文展示
    → HTML journal / 报告 / Resource
```

## 安装与配置

在仓库根目录执行：

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ./oceangraph
# 需要本地 NetCDF 分析时，改用：
# python -m pip install -e './oceangraph[observations]'
cp .env.example .env
```

在 `.env` 填入自己的配置：

| 变量 | 用途 |
| --- | --- |
| `OCEANGRAPH_API_BASE_URL`、`OCEANGRAPH_API_KEY` | 在线检索地址与个人 Token。 |
| `OCEANGRAPH_LLM_BASE_URL`、`OCEANGRAPH_LLM_API_KEY`、`OCEANGRAPH_LLM_MODEL` | OpenAI-compatible 模型，用于科学语义判定和英文概括。 |
| `OCEANGRAPH_WORKSPACES_DIR`、`OCEANGRAPH_RUNS_DIR` | 本地状态与运行产物目录。 |
| `OCEANGRAPH_SESSION_SUMMARY` | 是否增加英文展示步骤，默认 true。 |
| `OCEANGRAPH_SESSION_SUMMARY_RETRIES` | 英文展示校验失败后的额外重试数，默认 2。 |

仅做基础检索、确定性报告、离线规划和状态管理可不配置模型；需要语义判定的 Skill 在无模型时不会给出已验证的科学结论。本地脚本自动读取 `.env`；安装后的 `oceangraph` 命令需要先导出环境变量。密钥仅保存在用户本地配置中，不应进入代码、产物或 Git。

## 使用入口

```bash
# 网页对话：http://127.0.0.1:8765/chat
# 原研究工作台：http://127.0.0.1:8765/
./scripts/oceangraph-local web --no-browser

# 终端持续对话；/exit 保存退出，同名重开可继续
./scripts/oceangraph-local session "coral research" --workflow-mode standard --max-requests 3

# 单次任务
./scripts/oceangraph-local ask 'Claim: Marine heatwaves will cause all corals to die.' --max-requests 3

# 退出会话后删除；输入 y 确认
./scripts/oceangraph-local session "coral research" --delete
```

网页：New session → 命名 → 输入问题 → Send。右侧提问、左侧英文概括与证据，HTML journal 汇总交流记录。终端：`/html` 查看 HTML 链接，`/papers` 查看来源，`/history` 查看历史，`/status` 查看设置。原工作台继续提供文件上传、研究视图和审批控件。动图位于 README，介质为 `docs/assets/` 中的两个 GIF；它们回放历史在线答案，不是新一轮在线效果测试。

网页与终端使用同一会话名称、同一个 `OCEANGRAPH_WORKSPACES_DIR` 即可共享状态。切换到网页发送前，先 `/exit` 退出持有写锁的终端。`--max-requests` 是每轮检索上限，工作流可使用更低上限，不限制模型调用次数。

远程服务器可通过 SSH 端口转发访问：`ssh -L 8765:127.0.0.1:8765 user@server`。默认只绑定 localhost。此服务没有多用户登录机制，公开部署需要自行增加认证和访问控制。

## Skill 与执行边界

| Skill | 用途 |
| --- | --- |
| ocean-quick-evidence | 快速收集可追溯证据。 |
| ocean-literature-review | 文献覆盖、综述、证据矩阵。 |
| ocean-event-investigator | 事件时间线及机制证据。 |
| ocean-trend-report | 区分研究变化、公共信号及可评估的观测趋势。 |
| ocean-claim-verifier | 支持、反对、条件和不足证据的主张核验。 |
| ocean-research-gap-map | 检索覆盖、空白与未知区域。 |
| ocean-hypothesis-grounding | 想法与既有方法比较，限定范围内评估重叠。 |
| ocean-hypothesis-generator | 从已有证据和缺口形成可检验假设。 |
| ocean-observation-planner | 为已有假设设计数据与观测计划。 |
| ocean-data-validation | 根据已批准的本地分析判断数据支持范围。 |

执行状态与科研交付验收分开。快速证据、综述、主张核验和想法查重具备自动交付检查；其他任务仍可能需要人工验收。运行成功或 `met` 不等于科学真理已被独立验证。证据不足时保留 partial，不能把检索命中或词项覆盖当作新颖性证明。

涉及模型判定的结构化输出需通过 Schema、来源 ID 和原文引句验证。英文概括只能改展示，不能改科学判定、来源或验收状态。历史读取复用缓存，不应重新调用模型。普通任务失败不自动重发；英文概括的有限校验重试单独计费和记录。

## 状态、删除与安全边界

- `workspaces/<id>/` 保存研究状态、证据、图谱、会话关联和产物。
- `workspaces/.sessions/<name-hash>/` 保存命名 Session、逐轮结果、英文视图和 HTML。
- 删除会话将整个 Session 目录原子移入 `.sessions/.trash/<hash>-<unique-id>/`，保留研究 Workspace、论文、证据、报告与外部附件；不是安全擦除。重用已删除名称会新建会话。
- 写锁阻止终端与网页同时改写同名会话。网页有排队或运行中的任务时拒绝删除。网页提交需要确认字段、JSON 请求和来源检查；不自动批准科学分析检查点。
- 网页任务在单 worker 队列中运行。刷新可恢复当前服务器的任务轮询，不会自动重发问题；完成的交流记录持久保存。排队/运行任务状态仅在内存，服务器重启不能自动续跑，需先检查保存记录再决定重试。
- 本地文件解析和分析采用路径、Schema、输入哈希及审批约束；这是应用层隔离，不是操作系统沙箱。

## 主要代码入口

| 路径 | 职责 |
| --- | --- |
| `oceangraph/src/oceangraph/cli.py` | CLI；网页与终端共用 Session runner 和 presenter。 |
| `sessions.py`、`conversation.py` | 命名会话、写锁、删除、多轮解析及来源复用。 |
| `session_presenter.py`、`session_reports.py` | 英文展示、缓存、HTML 汇总。 |
| `web.py`、`web_sessions.py`、`web_jobs.py`、`web/` | HTTP、会话适配、异步队列、聊天页面及原工作台。 |
| `simple_mode.py`、`orchestration.py`、`skill_router.py` | 统一入口、任务编排、Skill 路由。 |
| `client.py`、`sources.py`、`retrieval.py` | Hosted API、来源适配、预算检索。 |
| `task_acceptance.py`、`quotes.py`、`evidence_requirements.py` | 交付检查、引句验证、证据需求。 |
| `workspace.py`、`graph_ledger.py`、`resource_bundle.py` | 持久状态、图谱与 Resource 导出。 |
| `data/skills/`、`data/workflow/`、`data/routing/`、`schema/` | 运行规则、Schema；属于必需程序资源。 |

本地会话接口：`GET/POST /api/sessions`、`GET /api/session?name=...`、`POST /api/session-jobs`、`GET /api/jobs/<id>`、`GET /api/session-journal?name=...`、`POST /api/session-delete`。写接口需 `application/json`；发送问题和删除需 `confirmed: true`。凭据只由服务端读取，不返回给浏览器。

## 最小交付包与自检

最小包保留源码、运行规则、提示词、Schema、公开数据目录元信息、网页静态文件、启动脚本、中英文 README、本说明和两个教学 GIF。排除 `.git`、真实 `.env`、缓存、虚拟环境、运行记录、会话、测试目录、原始测试数据、合成 benchmark、离线示例答案及合成 NetCDF 文件。

最小包不提供离线示例检索数据；离线规划、本地 Session 管理和用户自己的文件仍可使用。真实检索需配置自己的 Hosted API。缺少示例数据不会阻断在线入口，也不会伪造离线证据。NetCDF 分析使用用户提供的科学文件，运行规则中的公开数据目录不携带观测值。

```bash
# 本地规划，不检索、不调用模型
./scripts/oceangraph-local --offline ask \
  'Claim: Marine heatwaves will cause all corals to die.' --plan-only --json

# 安装/源码、本地 HTTP、会话恢复和删除自检，无需密钥
python scripts/verify-minimal-release.py

# 以白名单重新生成干净交付目录及 ZIP；输出目录必须不存在
python scripts/build-minimal-release.py --output dist/my-release-candidate
```

发布工具会扫描文件清单、敏感 Token、私有路径及本地实际密钥，但不会上传 GitHub。开发测试和验证报告留在交付目录之外。最小包的运行自检不代表新的在线科研质量评估。
