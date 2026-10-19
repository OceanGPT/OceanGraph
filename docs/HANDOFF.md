# OceanGraph Agent 工作流交接文档

本文面向后续维护者，说明新增功能、运行依赖、数据流、隔离边界和最小验证步骤。文档结构参考 [SciAtlas API/CLI 文档](http://sciatlas.openkg.cn/api/docs/#api-config)的“配置—CLI—Skill—产物”路径，以及 [Mechanist 文档](http://mechanist.openkg.cn/docs/index.html#isolation)的“研究循环—多轮—产物—隔离”路径。

## 1. 功能定位

原版 OceanGraph CLI 提供论文、新闻证据检索和四类报告。新增实现保留这些接口，并在其上增加一个有状态的研究层：

```text
自然语言问题 + 可选本地文件
        -> Agent 解析目标并选择 Skill
        -> Hosted API 检索论文/新闻证据
        -> 本地处理、验证和产物生成
        -> Workspace 保存多轮状态
        -> Resource 导出复用
```

本项目没有重新训练或微调 OceanGraph 模型，也没有替换服务端向量库。Hosted API 继续负责在线检索；本地新增代码负责路由、编排、状态、来源记录、文件分析和交付产物。

## 2. 运行所需输入

| 输入 | 是否必需 | 说明 |
| --- | --- | --- |
| Python 3.9+ | 是 | 运行 CLI、测试和 Web 工作台。 |
| `OCEANGRAPH_API_BASE_URL` | 在线时是 | Hosted API 地址。 |
| `OCEANGRAPH_API_KEY` | 在线时是 | 个人 `og_live_...` Token。 |
| 自然语言问题 | 是 | `oceangraph ask` 的第一个位置参数。 |
| 本地文件 | 否 | PDF、XML/TEI、JSON/JSONL、NetCDF/CDF 或 Resource。 |
| OpenAI-compatible LLM | 否 | 仅供需要模型推理的综合、判定和假设任务使用。 |

最小环境变量：

```bash
export OCEANGRAPH_API_BASE_URL="http://111.228.56.206:8688"
export OCEANGRAPH_API_KEY="og_live_your_token_here"
export OCEANGRAPH_SOURCE="hosted"
export OCEANGRAPH_NETWORK_POLICY="online"
export OCEANGRAPH_RUNS_DIR="./runs"
export OCEANGRAPH_WORKSPACES_DIR="./workspaces"
export OCEANGRAPH_TIMEOUT=300
```

可选模型配置：

```bash
export OCEANGRAPH_LLM_BASE_URL="https://your-provider.example/v1"
export OCEANGRAPH_LLM_API_KEY="your_llm_api_key_here"
export OCEANGRAPH_LLM_MODEL="your-model-name"
export OCEANGRAPH_LLM_TIMEOUT=120
```

真实密钥只能放在环境变量或未提交的 `.env` 中。`scripts/oceangraph-local` 会自动读取仓库根目录的 `.env`；直接运行安装后的 `oceangraph` 时，需要由 Shell 先导入这些变量。

## 3. 安装与第一次运行

```bash
git clone https://github.com/OceanGPT/OceanGraph.git
cd OceanGraph
python -m venv .venv
source .venv/bin/activate
python -m pip install -e "./oceangraph[observations]"

cp .env.example .env
# 编辑 .env，填入个人 OCEANGRAPH_API_KEY

./scripts/oceangraph-local health
./scripts/oceangraph-local auth status
./scripts/oceangraph-local ask \
  "查找海洋热浪导致珊瑚白化的关键证据" \
  --workflow-mode standard \
  --max-requests 4
```

安装完成后，所有 `./scripts/oceangraph-local` 都可以换成 `oceangraph`。

## 4. 统一接口与研究循环

推荐入口是：

```bash
oceangraph ask "<研究问题>" [选项]
```

关键选项：

| 选项 | 含义 |
| --- | --- |
| `--workflow-mode auto|flash|standard|full` | 自动判断或显式控制工作流深度。 |
| `--max-requests N` | 限制本轮 Hosted API 请求预算。 |
| `--workspace-id WS-...` | 把续问接到已有 Workspace。 |
| `--input PATH` | 添加本地输入，可重复使用。 |
| `--plan-only` | 只生成路由计划，不执行检索。 |
| `--resume` | 恢复 Workspace 中保存的编排状态。 |
| `--approve AP-...` | 批准一个等待中的分析检查点。 |
| `--json` | 输出机器可读结果。 |

一次任务通常经历：

```text
route -> plan -> retrieve -> normalize evidence -> task processing
      -> persist Workspace -> report/audit/resource
```

Agent 先使用确定性路由；配置了 LLM 时，可在有明确契约的步骤中使用模型。网络、模型或证据不足时，工作流应返回可解释的失败或不确定状态，而不是生成虚构证据。

## 5. Supported Tasks

| Skill ID | 使用场景 | 典型产物 |
| --- | --- | --- |
| `ocean-quick-evidence` | 快速回答一个小范围证据问题。 | 精简证据集与快速报告。 |
| `ocean-literature-review` | 系统整理一个海洋科学问题的研究进展。 | Review Plan、Paper Map、Evidence Matrix、综述。 |
| `ocean-event-investigator` | 调查命名海洋事件及其时间和机制。 | Event、Timeline、Source Table、事件报告。 |
| `ocean-trend-report` | 区分文献趋势、公共信号与观测趋势。 | Trend Layers、分析与趋势报告。 |
| `ocean-claim-verifier` | 检查一个科学 Claim 是否得到证据支持。 | 验证计划、Claim-Evidence Matrix、Verdict。 |
| `ocean-research-gap-map` | 找出检索空间中证据稀疏或未检索区域。 | Gap Map 与视图。 |
| `ocean-hypothesis-grounding` | 检查新想法与已有工作的重合和边界。 | Idea Structure、Prior-Art Matrix、Grounding Summary。 |
| `ocean-hypothesis-generator` | 从研究图谱和缺口提出可检验假设。 | Hypothesis Cards。 |
| `ocean-observation-planner` | 为假设匹配数据和观测方案。 | Observation Plan、变量映射。 |
| `ocean-data-validation` | 用经过批准的本地数据分析验证 Claim。 | Analysis Plan、Result、Claim Relation。 |

用户通常不需要记住 Skill ID。查看路由可运行：

```bash
oceangraph --offline ask "调查 2024 年全球珊瑚白化事件" --plan-only --json
oceangraph skill list
oceangraph skill route --request "调查 2024 年全球珊瑚白化事件"
```

## 6. 多轮研究

首轮 `ask` 会创建并返回 `WS-...`。后续问题复用该 ID：

```bash
oceangraph ask \
  "继续检查 2015 年后的反向证据和适用边界" \
  --workspace-id WS-... \
  --max-requests 2

oceangraph workspace show WS-...
oceangraph workspace audit WS-...
```

Workspace 保存研究目标、分支、历史 run、证据状态、开放问题、Claim、Claim-Evidence Link、研究图节点/边和审计事件。续问读取已有状态，再生成增量计划；它不是把上一轮自然语言答案简单拼到提示词里。

## 7. Workspace 隔离

每个问题空间对应独立目录：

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

隔离规则：

1. 只有显式传入的 `--workspace-id` 会被读取和修改。
2. 独立任务使用不同 Workspace ID，不共享可变状态。
3. 分支、证据状态、Claim 修订和图谱变更都记录来源与事件。
4. `runs/<run_id>/` 保存单次请求原始产物，Workspace 只登记与当前研究相关的 run。
5. 导出的 Resource 是只包含所选 Workspace/branch 的自包含目录。

这里的隔离是应用层路径和状态隔离，不是操作系统沙箱。若本地文件含敏感数据，应由部署环境另行配置文件权限、容器或独立用户。

## 8. 本地文件、审批与 Resource

```bash
# 文档进入 Claim/研究图流程
oceangraph --offline ask \
  "提取主要 Claim 并构建研究图谱" \
  --input paper.pdf

# NetCDF 分析先生成计划，再等待审批
oceangraph --offline ask \
  "使用观测数据验证这个 Claim" \
  --input claim.json \
  --input observations.nc

# 使用命令返回的精确检查点 ID 继续
oceangraph ask \
  "继续已批准的分析" \
  --workspace-id WS-... \
  --approve AP-...

# 打包交付
oceangraph resource export WS-... --output my-resource
oceangraph resource validate my-resource
```

审批点用于阻止本地分析在用户尚未确认变量、范围和方法时直接执行。

## 9. 产物与读取顺序

单次检索仍保留原版产物：

```text
runs/<run_id>/
  request.json
  response.json
  evidence.json
  metadata.json
  summary.md
  report-*.md
```

建议接手者按以下顺序排查任务：

1. `workspace show WS-...`：确认目标、状态、分支和关联 run。
2. `workspace audit WS-...`：查看执行与来源记录。
3. `evidence-ledger.json`：检查保留、拒绝和注释的证据。
4. `claims.jsonl` 与 `claim-evidence-links.jsonl`：核对结论和证据关系。
5. 对应 `runs/<run_id>/metadata.json`、`evidence.json` 和 `report-*.md`：定位单轮输入输出。

## 10. Web 与本地 HTTP 接口

```bash
oceangraph web
```

默认打开 `http://127.0.0.1:8765/`。主要本地接口：

| Route | 用途 |
| --- | --- |
| `POST /api/ask` | 生成统一任务计划。 |
| `POST /api/jobs` | 提交已确认任务。 |
| `GET /api/jobs/<job_id>` | 查询任务状态。 |
| `GET /api/workspaces/<workspace_id>` | 读取 Workspace。 |
| `POST /api/uploads` | 上传本地科学文件。 |

Web 与 CLI 共用同一编排路径。服务默认仅绑定 `127.0.0.1`；只有显式使用 `--allow-remote` 才允许非回环地址。

## 11. 最小复现与验收

不需要网络和真实密钥的检查：

```bash
python -m pip install -e "./oceangraph[test,observations]"
oceangraph --offline ask \
  "调查 2024 年全球珊瑚白化事件" \
  --plan-only --json
python -m pytest oceangraph/tests -q
```

在线链路检查：

```bash
oceangraph health
oceangraph auth status
oceangraph ask "查找珊瑚白化的关键论文证据" --max-requests 1
```

验收标准：离线计划能返回合法 Skill 和 Workspace 策略；测试套件通过；在线任务能返回 Workspace ID、run ID 和可读取的 evidence/report 路径；任何产物都不包含明文 Token。

## 12. 代码入口与扩展方式

| 文件/目录 | 职责 |
| --- | --- |
| `oceangraph/src/oceangraph/cli.py` | 所有 CLI 参数和命令入口。 |
| `orchestration.py`、`simple_mode.py` | 统一 Agent 规划、执行和恢复。 |
| `skill_router.py`、`data/skills/` | Skill 注册、路由规则与能力声明。 |
| `workspace.py`、`claim_ledger.py`、`graph_ledger.py` | 多轮状态、Claim 与研究图谱。 |
| `retrieval.py`、`client.py` | Hosted API 调用与检索。 |
| `resource_bundle.py`、`resource_schema.py` | Resource 导出和校验。 |
| `document_ingest.py`、`argo_adapter.py`、`grid_adapter.py` | 本地论文和观测数据适配。 |
| `web.py`、`web_*`、`web/` | 本地 Web 工作台。 |
| `schema/` | 所有稳定 JSON 产物契约。 |
| `tests/` | 最小可复现 fixtures 与回归测试。 |

新增 Skill 时至少需要：Skill manifest、路由词表、执行适配器、产物 Schema、CLI/统一 Agent 接线和覆盖成功/不足/失败状态的测试。不要把本地 run、评测输出、源码快照或阶段归档提交到仓库。

## 13. 已知边界

- 在线检索质量和可用性受 Hosted API 约束。
- 不配置 LLM 时，检索、Workspace、图谱、确定性报告和 Resource 仍可用；依赖模型判定的步骤会降级或返回不确定状态。
- Workspace 研究图谱来自本次研究中摄取的文档、Claim、证据和分析关系，不会写回服务端全局知识图谱。
- NetCDF 分析采用明确、经审批的确定性分析计划，不等同于自动完成任意科研计算。
- `--max-requests` 是客户端请求预算，不代表服务端 Token 或账户配额。
