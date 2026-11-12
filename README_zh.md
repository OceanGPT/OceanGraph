<h1 align="center">OceanGraph: Research and Forecasting Skills for Ocean Science</h1>

<p align="center">🌐 <a href="./README.md">English</a></p>

<p align="center">OceanGraph 科研证据检索 · OceanSkill 海洋预报。</p>

<p align="center">
  <a href="#quick-start">本地开始</a> · <a href="oceanskill/SETUP.zh-CN.md">OceanSkill 配置指南</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-%3E%3D3.10-blue">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Interface" src="https://img.shields.io/badge/interface-CLI%20%7C%20Codex%20%7C%20Claude-purple">
</p>

## ✨ 项目简介

本仓库提供两套独立的 Skill：**OceanGraph Research** 用于查找和综合科研证据；**OceanSkill** 用于运行 XiHe 预报、绘制海洋场，并准备有来源支撑的预报报告。可以按需使用其中一套。

Agent 负责规划任务、判断证据和撰写回答；配套工具负责检索、预测、绘图和产物校验。

## 🧩 Skills 与支持的任务

### OceanGraph Research · `oceangraph-research`

通过 Codex 或 Claude Code 检索和综合科研证据，也可直接使用 OceanGraph CLI。

| 任务 | 可以做什么 |
| --- | --- |
| 快速找证据 | 检索论文／新闻文段，保留标题、日期和来源。 |
| 文献综述 | 综合研究方法、主要发现与证据缺口，形成带引用的综述。 |
| 事件调查 | 比较事件报道、时间线与可能解释。 |
| 趋势报告 | 梳理研究与事件信号，说明证据覆盖范围和局限。 |
| 主张核验 | 查找支持证据、反例和成立条件。 |
| 已有研究比较 | 对比已有方法，说明想法的重叠与创新边界。 |
| 假设生成（CLI） | 基于检索证据提出可检验的研究假设。 |
| 研究空白图（CLI） | 检查已有研究 Workspace 的覆盖缺口和后续问题。 |
| 观测规划（CLI） | 为保存的假设制定数据、变量与采样需求。 |
| 数据验证（CLI） | 将已批准的本地分析结果与待检验主张对应起来。 |

结构化 CLI 任务可能需要模型配置、已有研究状态或本地文件，详见[高级接口说明](OceanGraph/docs/HANDOFF.md)。

### OceanSkill · `oceanskill`

通过 Codex 完成海洋预报工作流，也可单独调用预测和绘图脚本。

| 任务 | 可以做什么 |
| --- | --- |
| 访问配置 | 配置或排查预测服务器、绘图服务器和证据检索服务的访问。 |
| 数据预处理与预报 | 处理 GLO12／IFS 输入，运行 XiHe 全球单日或连续多日预报。 |
| 结果校验与复用 | 检查已有预报文件的变量、坐标和有效值，复用完整结果。 |
| 全球／区域绘图 | 输出海温、海面高度与表层海流、阈值分布三类 PNG 图；区域可按经纬度范围指定。 |
| 多日变化分析 | 绘制全球海温时空变化、首末日差值和海面高度演变；区域分析按日绘图。 |
| 数值摘要 | 提取预报场统计、极值位置、区域分布和表层流速，为报告提供数值依据。 |
| 背景证据检索 | 补充论文与新闻来源，按起报日期限制报告可用的信息。 |
| 预报报告 | 结合预报数值、图件、背景证据和历史对照，撰写或修订单日／多日报告。 |

XiHe 输出 `sst`、`thetao`、`so`、`zos`、`uo`、`vo` 六类预报场，可用时效取决于已安装的权重。区域绘图在全球预测后裁剪，阈值图用于筛查关注区域；报告数值来自结构化数据摘要。

<a id="quick-start"></a>

## 🚀 快速开始

准备 **Python 3.10+**。使用 Skill 时，还需安装并登录对应的 Agent。OceanGraph 在线检索需要自己的服务地址和 API Token；XiHe 预报还需要 SSH 访问、Linux 部署、模型权重和输入数据。

以下命令均从本仓库根目录执行。

### OceanGraph Research：Codex 或 Claude Code

```bash
cp OceanGraph/.env.example OceanGraph/.env
```

填写服务运营方提供的地址和令牌：

```dotenv
OCEANGRAPH_API_BASE_URL=https://your-oceangraph-service.example
OCEANGRAPH_API_KEY=YOUR_OCEANGRAPH_TOKEN
```

选择一个 Agent 启动。脚本会准备 CLI、安装项目级 Skill，并读取 `OceanGraph/.env`：

```bash
python3 OceanGraph/scripts/connect-codex.py
# 或：
python3 OceanGraph/scripts/connect-claude.py
```

在 **Agent 对话框**中发送对应的内容：

**Codex**

```text
$oceangraph-research 帮我查一下用夜间降温速率预测珊瑚白化有哪些已有工作，保存一份带来源的简报。
```

**Claude Code**

```text
/oceangraph-research 帮我查一下用夜间降温速率预测珊瑚白化有哪些已有工作，保存一份带来源的简报。
```

脚本会在 `OceanGraph/` 中启动 Agent。在同一对话中继续追问即可复用上下文；更新已有项目级 Skill 时加 `--replace-skill`。

### OceanSkill：Codex

Linux/macOS 首次安装时，将 Skill 复制到自己的 Codex home：

```bash
skill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
mkdir -p "$(dirname "$skill_dir")"
test ! -e "$skill_dir" && test ! -L "$skill_dir" && cp -R oceanskill "$skill_dir"
```

按[配置指南](oceanskill/SETUP.zh-CN.md)设置安装副本：`predictor_config.py` 配置预测，`visualizer_config.py` 配置绘图，`retriever_config.py` 配置证据检索。指南也说明了已有版本更新、服务器部署和环境变量配置。

新开 Codex 对话，发送：

```text
$oceanskill 以 2024-03-20 为起报日期，运行一天 XiHe 预报，绘制南海海温和表层海流图。
```

请选用服务器已有输入数据的起报日期。也可以只请求预测、绘图、检索或报告；完整报告还需要起报日期之前可获得、带来源的历史对照。

## 🛠️ 命令行使用

### OceanGraph CLI

只使用 CLI 时，安装包并按上文配置 `OceanGraph/.env`：

```bash
python3 -m pip install -e ./OceanGraph/oceangraph
./OceanGraph/scripts/oceangraph-local search-papers --query "coral bleaching" --top-k 5
```

| 命令 | 用途 |
| --- | --- |
| `oceangraph search-papers` / `search-events` / `search-evidence` | 检索论文、新闻或两类证据。 |
| `oceangraph report literature` / `event` / `concept` / `trend` | 生成对应任务的报告。 |
| `oceangraph ask` / `session` | 执行结构化任务或进行持续科研对话。 |
| `oceangraph skill list` / `skill run` | 查看和运行结构化任务预设。 |
| `oceangraph health` / `config` / `auth status` | 检查服务、配置和访问权限。 |

CLI 中的 `skill` 子命令运行任务预设，与上面的两套 Agent Skill 分开。

项目启动器自动读取 `OceanGraph/.env`；安装后的 `oceangraph` 命令读取已导出的环境变量。把表中的 `oceangraph` 换成 `./OceanGraph/scripts/oceangraph-local`，即可使用项目配置。

<details>
<summary>可选：需要模型的 CLI 任务</summary>

需要模型科学判定时，一起配置 `OCEANGRAPH_LLM_BASE_URL`、`OCEANGRAPH_LLM_API_KEY`、`OCEANGRAPH_LLM_MODEL`。直接检索和 Agent 自行综合无需这些设置。PDF／NetCDF 分析还需要相应依赖和输入，详见[高级说明](OceanGraph/docs/HANDOFF.md)。

</details>

### OceanSkill 脚本入口

配置好安装副本后，可以直接运行预测、绘图脚本：

```bash
skill_dir="${CODEX_HOME:-$HOME/.codex}/skills/oceanskill"
python3 "$skill_dir/scripts/xihe_inference_engine.py" --init-date 2024-03-20 --mode single --lead-days 1
python3 "$skill_dir/scripts/visualizer.py" --init 2024-03-20 --lead 1 --target 2024-03-21
```

批量预报和区域绘图参数见 `--help`。这些脚本读取安装副本的配置或环境变量，不会自动读取 `OceanGraph/.env`。

## 🎬 效果展示

### OceanGraph Research：从证据检索到带来源的简报

![OceanGraph Research 工作流回放](docs/assets/oceangraph-research-demo.gif)

### OceanSkill：XiHe 推理与区域绘图

示例以 2024-03-20 起报、2024-03-21 为目标日期。动图后半段展示实际生成的南海海温图，以及海面高度与表层海流图。

![OceanSkill 预报与绘图工作流回放](docs/assets/oceanskill-forecast-demo.gif)

两张动图使用真实运行产物，配以示例提问，等待时间已压缩。

项目采用 [MIT License](LICENSE)。服务访问、模型权重和输入数据需另行准备。
