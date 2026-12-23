# GraphTraj

[English](README.md) · **简体中文** · [日本語](README.ja.md)

GraphTraj 在你的自有项目中统筹多 Agent 协作：追踪各任务所需的前置成果、调度已配置的 Agent 执行工作，并将提交版本、验收决策与执行历史完整留存。

在跨度长达数周的科学研究或多阶段软件交付等长程任务中，一旦项目记忆仅存于单次聊天上下文，协作很快就会失控：上下文压缩（compaction）会抹去早期方案被否决或实验失败的原因；一轮对话结束容易被误判为任务已通过验证；而触及模型配额上限或切换宿主客户端时，已有进展又会被困在单一对话缓冲区内。

GraphTraj 将项目记忆外化到磁盘上的四类关联本地记录中——**任务图（Task Graph）× 项目世界线（Worldline）× 统一会话轨迹（Unified Session Trace）× Git**（位于 `.graphtraj/` 与 `.git/` 下）。你的 **Main Agent** 负责对话沟通、范围决策、任务拆解与结果验收；**子 Agent** 则在隔离的 Git 工作树（Worktree）中逐项或跨就绪分支并行执行任务。由于项目状态沉淀在代码仓库而非聊天文本里，任何其他 Agent 或宿主都能直接接续推进，无需重新解释前情，也不会重蹈覆辙。

![横跨任务图、世界线、统一会话轨迹与 Git 的外化项目记忆](guides/assets/06-4d-project-memory-blueprint.svg)

<a id="core-concepts"></a>
## 核心概念

<a id="1-externalized-project-memory--rl--opd-ready-unified-session-traces"></a>
### 1. 外化项目记忆与面向 RL / OPD 的统一会话轨迹

GraphTraj 不依赖摘要压缩后的聊天记录，而是在磁盘上维护四类相互关联的项目记录：

- **任务图（Task Graph，`.graphtraj/`）**：追踪待办工作、依赖边、在消耗算力前即被否决的 `cancelled` 提案，以及已合入的 `integrated` 交付物。多任务阶段统一挂载在局部汇总任务（Summary Task）之下（支持通过 `task_register` 单条或原子批量注册），探索期允许并行前沿，收口与跨阶段推进时强制收敛。已完成的历史节点默认折叠，既保持活跃上下文精简，又可随时通过 `graphtraj task graph --view full` 完整查询，并可通过 `graphtraj task backup` 一键单向同步为三层多尺度 GitHub Issues DAG（宏观总览、中观局部 Summary DAG 与微观 1 跳邻域图）。
- **项目世界线（Project Worldline）**：以只追加（append-only）时间线记录任务图修订、任务派发、结果提交、验收裁定与集成事件。
- **统一会话轨迹（Unified Session Trace）**：将各受支持 Runtime（Claude Code、Codex、Antigravity、Pi、DSH）的对话归一化为统一的 `Session v5` 事件日志（[接口规范](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md)、[各 Runtime 支持状态](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/status-and-limits.md)）——完整保留原生记录的消息与工具调用因果顺序、`native` 来源溯源、显式 `missing` 缺失原因、分叉前缀切点、上下文压缩边界、互不重叠的输入/缓存 token 计数，以及 `encrypted` 推理/签名密文块。无需额外转换轨迹格式，同一份事件日志即内置了面向 **强化学习（RL）后训练与在线策略蒸馏（On-Policy Distillation, OPD）** 的只追加字段：
  - `score` —— 事件级、尝试级或 token 级奖励与评分准则（rubric）评估，附带显式生成来源（`native`、`recomputed`、`supplemented`）；
  - `logprobs` —— 区分 `raw` 与 `sampled`（含 `temperature`、`topP`、`topK`）分布，提供从零计数的 `position`、`tokenId` 与 UTF-8 字节区间 `span` 对齐（支持 RL 与 OPD 中采样轨迹与教师模型 `recomputed` 对数概率的精确对齐）；
  - `derived` —— 由教师模型或本地模型补充的推导内容，通过关联上下文事件挂载，绝不覆盖原始事件或 `encrypted` 密文块。
- **Git 与任务工作树（Task Worktrees）**：按任务隔离在途修改，仅将验收通过的结果合入 `dev`，保持 `main` 主检出目录始终干净。

![长对话漂移对比 GraphTraj 外化项目记忆](guides/assets/02-before-after-blueprint.svg)

<a id="2-one-main-coordinator-one-child-or-parallel-teams"></a>
### 2. 单一 Main 统筹全局，单子 Agent 或并行团队按需执行

**Main Agent** 直接运行在你日常使用的交互式 CLI 或编辑器中，专注于用户沟通、范围界定、任务图动态演进与交付物验收，避免原始试错日志塞满主上下文窗口。

执行层面，单个子角色（`1-Agent Team`）就足以按任务稳步推进数周规模的科研或工程项目——并非所有工作都需要多角色编码或审查流水线。当多个独立任务同时进入 `ready` 状态时，Main 可在并发上限与预算范围内，跨隔离的 `.agent-worktrees/` 并行派发执行。

![Main 统筹决策，单个子 Agent 或并行团队负责执行](guides/assets/07-solo-vs-parallel-blueprint.svg)

<a id="3-explicit-acceptance-and-validated-integration"></a>
### 3. 显式验收与受检集成

Agent 结束单轮回复并不等于任务完成：

1. **定义工作**：注册任务，明确完成标准及其所依赖的前置交付物。
2. **执行就绪任务**：已配置的 Agent 在隔离的任务工作树中工作；独立任务可在项目并发与预算上限内并行运行。
3. **评估结果**：子 Agent 提交已 commit 的版本与证据（`submit_result`），由其授权父节点裁定验收通过或退回修正（`decide_result`）。
4. **集成合入**：验收通过的结果合入 `dev` 并完成验证（`task_integrate`）。集成通过后即满足下游依赖并解锁后续任务。

![从提交、验收到合入 dev 的任务交付生命周期](guides/assets/01-delivery-loop-blueprint.svg)

<a id="long-horizon-research-scenarios"></a>
## 长程科研场景

科学研究横跨文献调研、数学建模或奖励设计、探索性代码、诊断基线、规模扩展与消融实验，直至论文综合成稿。在此过程中，有两类截然不同的“负向结果”必须长期可见，而不能在上下文压缩中丢失：

- **规划期否决的提案（`cancelled`）**：在投入算力前即被叫停，同时记录否决依据，防止后续会话重复提出同一死胡同方案。
- **实验证伪的诊断基线（`integrated` 诊断证据）**：通过实跑证明朴素方法为何失效。将该基线报告与曲线合入 `dev` 保留，既能作为论文中方法转向的动机依据，也能触发任务图实时修订（`task_register`）以派生新阶段任务。

<a id="computational-physics-2d-u1-gaugehiggs-at-θ--π"></a>
### 计算物理：拓扑角 θ = π 处的二维 U(1) 规范–Higgs 模型

研究二维 `U(1)` 规范–Higgs（Gauge–Higgs）模型在拓扑角 `θ = π` 处的临界终点：

1. **Task 1（`integrated`）**：调研 `θ` 项在场基与特征标基（character-basis）下的表象形式（`notes/u1-higgs.md`）。
2. **Task 2（`cancelled`）**：在提交计算作业前否决从虚数 `θ`（`θ² < 0`）做解析延拓的方案，记录平滑延拓无法捕获 `θ = π` 处非解析终点奇异性的推导结论。
3. **Task 3（`integrated` 诊断基线）**：运行重加权蒙特卡洛模拟，实测确认 `θ = π` 处相因子呈指数衰减 `⟨exp(iθQ)⟩ ~ exp(−cV)`，并将符号问题衰减报告合入 `dev`。
4. **实时转向（`Tasks 4–6`）**：Main 在线修订任务图，依次注册无符号问题的**特征标基张量重整化群（Character-Basis Tensor Renormalization Group, TRG）**实现并在严格可解纯 `U(1)` 极限下完成校验（**Task 4**）、**Ising 有限尺寸标度与键维数 `χ` 拟合**（**Task 5**），以及同时引用 Task 3 基线失效证据与 Task 5 标度坍缩数据的**论文图表绘制**（**Task 6**）。

![二维 U(1) 规范-Higgs 模型在 θ = π 处的长程物理研究 DAG](guides/assets/05-research-dag-blueprint.svg)

<a id="multimodal-llm--rl-grounded-grpo-vs-shortcut-learning"></a>
### 多模态 LLM + RL：具备视觉定位约束的 GRPO 与捷径学习防治

使用群组相对策略优化（Group Relative Policy Optimization, GRPO）训练视觉语言模型，同时防止视觉定位能力坍缩：

1. **Task 1（`integrated`）**：审计推理失效样本并整理真值区域边界框（`data/boxes.parquet`）。
2. **Task 2（`cancelled`）**：鉴于步骤级标注成本过高且易引发奖励投机（reward gaming），在分配 GPU 前否决单独训练 7B 步骤级过程奖励模型（PRM）的提案。
3. **Task 3（`integrated` 诊断基线）**：运行仅含答案奖励的 GRPO，暴露出捷径分化现象——最终答案准确率上升，但边界框 IoU 跌至 `0.18`。其训练曲线与配置合入 `dev` 的 `baselines/` 目录，作为论文图 2 的核心动机，而不混入主训练配方。
4. **实时转向（`Tasks 4–6`）**：Main 派生受控单变量改进分支，引入**连续软性 BBox-IoU 奖励项**（**Task 4**，使答案准确率与定位 IoU 同步提升至 `0.74`）、**MathVista 超参数对齐消融实验**（**Task 5**）及**论文成稿综合**（**Task 6**）。

![捕获捷径学习并干净转向的多模态 LLM + RL 研究 DAG](guides/assets/08-mllm-rl-research-blueprint.svg)

<a id="graphtraj-or-graftling-alone"></a>
## 选择 GraphTraj 还是单独使用 Graftling

- **单独使用 [Graftling](https://github.com/LUOXIAO92/graftling)**（独立发行包）：为 Claude Code、Codex、Pi、DSH 或 Google Antigravity 中的主 Agent 提供单一的 `subagents` 工具以创建并操控子 Agent——无需安装 GraphTraj，也无需项目结构、Task 或 Git 仓库。
- **使用 GraphTraj**：在此基础上增加带依赖关系的本地任务图、任务工作树与团队编排、结果验收与集成，以及持久化项目历史。Main 同时获得 `subagents` 与 `tasks` 两个工具。安装 GraphTraj 已包含 Graftling，请勿重复单独安装 Graftling。

<a id="get-started"></a>
## 快速上手

需准备 Python 3.12+、Git 以及 [uv](https://docs.astral.sh/uv/getting-started/installation/)。既可从位于 `main` 分支的现有 Git 仓库开始，也可在空目录中传入 `--init-git` 一键完成 Git 初始化、首个 `main` 提交与对齐的 `dev` 集成工作树创建。

<a id="let-your-agent-set-it-up-for-you"></a>
### 让你的 Agent 帮你完成初始化与配置

你无需手动背诵各宿主参数或 YAML 字段。GraphTraj 在配置全程绝不读取、复制或保存任何登录态与密钥——就连角色里的 `base_url` 和 `api_key_env` 也只是可选覆盖项。只要你先在 Claude Code、Codex、Pi、DSH 或 Antigravity 中完成日常登录或手动添好供应商，就可以直接把下面这段话发给你当前正在用的 Agent，让它代劳安装、`graphtraj runtimes` 只读环境探测、`graphtraj setup` 初始化、宿主挂载与 `.graphtraj/roles.yml` 编写：

```text
请阅读 https://github.com/LUOXIAO92/graphtraj（README.md 与 manuals/setup-project/guide.md），
用 uv 安装 GraphTraj + Graftling，运行 `graphtraj runtimes` 探测我本机已安装的 Runtime，
对当前仓库执行 `graphtraj setup` 初始化，挂载我当前使用的宿主，基于我已登录/配置好供应商的
Runtime 生成 `.graphtraj/roles.yml`，最后运行 `graphtraj doctor` 验证并告诉我仅需我本人确认的步骤。
```

你本人只需负责各 Runtime 自身的登录，以及首次打开目录时的工作区信任确认。

<a id="manual-cli-steps"></a>
### 手动命令行步骤

将 GraphTraj 与 Graftling 一并安装到同一个 uv 工具环境中：

```sh
uv tool install --managed-python \
  --with "graftling @ git+https://github.com/LUOXIAO92/graftling.git" \
  "git+https://github.com/LUOXIAO92/graphtraj.git"
cd /path/to/your-project
graphtraj setup --yes --init-git --host auto --backup-repo auto \
  --role researcher=codex:your-selected-model@write
graphtraj task graph
```

默认情况下，上述命令会将两个仓库的最新 `main` 分支安装进同一个 uv 工具环境（确保只有一份 `graftling` 安装）。如需锁定特定版本，可在 `.git` 后追加 `@<tag>`（需确保 Graftling 版本满足 GraphTraj [`pyproject.toml`](pyproject.toml) 中声明的 `graftling` 版本范围）。凡是 Graftling 宿主文档提及 `$AGENTS_PYTHON` 之处，均请使用该环境内的 Python（`"$(uv tool dir)/graphtraj/bin/python"`）。若要从两个仓库的本地检出目录安装，请运行 `uv tool install --managed-python --with /path/to/graftling /path/to/graphtraj`。

不带 `--yes` 时，`graphtraj setup` 会先预览执行计划并在创建 `dev` 分支前征询确认。无论是否传入 `--host`，`setup` 都会默认在项目内落盘全部内置方法手册（`.agents/manuals/`）与唯一的 `/graphtraj` 入口 Skill（`.agents/skills/graphtraj/SKILL.md`），将其自动加入根目录 `.gitignore`，并在后续重跑 `setup` 与 Main MCP 宿主启动时自动刷新未修改的受管副本（保留任何用户手改文件），同时支持由 `graphtraj uninstall` 对称清理。配合上述参数可在单条命令内完成 Git 初始化（`--init-git`）、对齐 `dev` 集成工作树（`--sync-dev`）、生成指向 `.agents/manuals/` 的初始 `AGENTS.md`（绝不覆盖已有文件）、脚手架生成子角色（未传 `--role` 时若存在 `~/.graphtraj/default-roles.yml` 则自动沿用）、挂载所选 Main 宿主（`--host auto|claude|antigravity|codex|dsh|pi`）与根目录 `.gitignore` 规则、写入可选 GitHub 备份配置（`--backup-repo`），并在末尾自动运行 `graphtraj doctor`。通过 MCP 调用 `tasks` `describe` 时，可执行功能会一步返回 `input_schema`、`examples` 与工作区优先的 `manual_ref`（传入 `schema: true` 时仅返回 `input_schema`）。重复运行 `setup` 会保留现有配置与历史记录，完整参数与目录布局参见[项目初始化指南](manuals/setup-project/guide.md)。

<a id="connect-your-main-agent"></a>
## 连接你的 Main Agent

Main Agent 直接运行在你现有的宿主中。通过 `graphtraj setup --yes --host <host>`（或 `--host auto`）可一键完成任意受支持宿主的接入、入口 Skill 复制与根目录 `.gitignore` 维护；各宿主亦支持单独命令配置，详见对应指南：

| 宿主 | 一键初始化／独立宿主接入方式 | 指南 |
| --- | --- | --- |
| Codex | `graphtraj setup --yes --host codex` 将 `[mcp_servers.graphtraj]` 合入 `.codex/config.toml` 并写入 `.codex/hooks.json` 钩子；运行在 Codex 共享后台服务上的交互式 `codex` 以宿主事件接收通知 | [Codex](guides/zh-CN/hosts/codex.md) |
| Claude Code | `graphtraj setup --yes --host claude`（或 `graphtraj claude-host --write`）生成 `.mcp.json`、项目插件与入口 Skill | [Claude Code](guides/zh-CN/hosts/claude-code.md) |
| Google Antigravity | `graphtraj setup --yes --host antigravity`（或 `python -m graphtraj.runtimes.antigravity.host configuration --write`）在 `.agents/plugins/graphtraj/` 下写入工作区插件，并在未指定 `--no-sidecar` 时向 Antigravity 配置目录（默认 `~/.gemini/config`）写入 GraphTraj Sidecar | [Antigravity](guides/zh-CN/hosts/antigravity.md) |
| Pi | `graphtraj setup --yes --host pi` 复制入口 Skill 并打印 `pi -e <extension.mjs> --graphtraj-finish-check` 启动命令 | [Pi](guides/zh-CN/hosts/pi.md) |
| DSH | `graphtraj setup --yes --host dsh`（或 `python -m graphtraj.runtimes.dsh.main_entry patch --finish-check --write ...`）写入 `.graphtraj/dsh-main.patch.yml`，随后以 `dsh --patch` 启动 | [DSH](guides/zh-CN/hosts/dsh.md) |

表中的 `python` 指 GraphTraj 环境内的 Python 解释器。每个项目同一时刻只有一个活跃 Main，且任何受支持的宿主均可[接续](guides/zh-CN/hosts/README.md#continuing-main-from-any-runtime)该状态。可选的 [GraphTraj Skill](skills/graphtraj/SKILL.md) 用于向模型介绍工作流约定；仅安装 Skill 本身不会注册工具。

![保留常用 Main 宿主，按需配置单角色或多 Runtime 子团队](guides/assets/03-multi-runtime-blueprint.svg)

工具注册就绪后，可以试着向你的 Agent 提问：

- 使用 GraphTraj 查看当前哪些任务已就绪、哪些仍被依赖阻塞。
- 使用 GraphTraj 将这个目标拆解为带依赖关系的任务，先向我展示任务图，暂不派发执行。

<a id="add-a-first-child-role"></a>
## 添加第一个子角色

要派发任务，请先单独安装并完成各子 Agent Runtime 的登录认证——GraphTraj 不提供模型凭据，也不会修改宿主的全局配置。要添加第一个 Codex 子 Agent，可将以下内容写入 `.graphtraj/roles.yml`，并将 `your-selected-model` 替换为你本地 Codex 可用的模型名称：

```yaml
roles:
  researcher:
    runtime: codex
    model: your-selected-model
    worktree_access: write
role_tree:
  researcher: {}
```

若 `.graphtraj/roles.yml` 中已有其他角色，请将上述配置合并进去，然后运行 `graphtraj doctor`。将 `researcher` 挂在 `role_tree` 顶层允许 Main Agent 直接派发该角色，而 `{}` 表示该角色不能继续向下派发其他角色。你也可以将 `instructions` 指向一个 UTF-8 编码的角色说明文件。`base_url` 与 `api_key_env` 均为可选覆盖项：只要你已在 Claude Code、Codex、Pi、DSH 或 Antigravity 内部完成登录或添加好供应商，角色仅需填写 `runtime` 与 `model` 即可直接调用（也可直接让 Agent 帮你生成或调整 `.graphtraj/roles.yml`）。跨项目共享模型配置可使用 [`graphtraj connections`](manuals/setup-project/guide.md#share-runtime-connections-across-projects)；各 Runtime 的前置条件详见[子 Agent Runtime](guides/zh-CN/runtimes.md)。

接下来即可从已商定的任务出发，例如：

> 使用 GraphTraj 注册并交付这项调研任务：[商定范围]。使用 researcher 角色，随文档一并保留信息来源，完成后向我展示结论及剩余待办。

任务归属于本地项目并拥有稳定的本地 ID。请明确提供已确认的任务范围与完成标准；GitHub Issue 链接可作为需求来源引用，但不充当任务本身的身份标识。

<a id="inspecting-state-from-the-cli"></a>
## 从命令行检视状态

GraphTraj 完整保留原始输入、报告、原生 Session 记录与项目事件历史，便于你随时在任意终端中检视或接续工作：

```sh
graphtraj task graph          # Open work with folded history (add --json or --export-revision <path>)
graphtraj task extend-budget  # Add minutes incrementally to an active Task after inspecting progress
graphtraj task backup         # One-way sync of Task Graph & Macro Overview to configured GitHub repo
graphtraj sessions clean      # Preview fail-closed cleanup of attributed native Runtime sessions (--apply to run)
graphtraj runtimes --json     # Probe local Runtimes and project host integration as structured JSON
graphtraj worldline read      # Recorded project events (JSONL, or --json for one JSON document)
graphtraj uninstall           # Preview cleanup of GraphTraj host files and user-dir residue (--yes to apply)
```

![宿主交互提示词与 YAML / JSONL 命令行状态检视](guides/assets/04-terminal-workflow-blueprint.svg)

如需查看 Agent 层级树与当前活动状态，请使用 `subagents` 工具（或 `subagents` CLI）。运行 `graphtraj task graph` 时，传入 `--view full` 可列出全部任务，传入 `--task-id <id>` 可收窄查看范围，传入 `--details <id>` 可查看任务定义与执行事实，传入 `--export-revision <path>`（MCP `export_file`）可导出可直接供 `python`/`sed` 局部修改的 `task_revise` JSON 文件；`task_revise` 亦支持仅传变更字段的局部修订，CLI 的 `--*-file` 选项统一支持 `.json` 与 `.yml`/`.yaml`，核心命令均可通过 `--json` 输出结构化 JSON（完整参数见 `--help`）。`task_extend_budget` 支持在不打断运行中子 Agent 的前提下按增量分钟数热续时（默认免弹窗以适配无人值守长程运行，亦可在 `config.yml` 中配置 `execution_budget.require_human_approval: true` 开启原生审批），并要求在核查成员状态或报告后写明具体进展与剩余工作。`graphtraj uninstall` 支持 `--project <dir>`（默认当前目录，也支持已删除的项目路径）、`--orphans`（清理目录已不存在的残留项目）与 `--global`（清理全部 GraphTraj Sidecar 及 `~/.graphtraj/`）。未传入 `--yes` 时仅做无写入预览，不会触碰 `<project>/.graphtraj/`，对用户自行维护的宿主配置文件也仅作只读提示列出。`graphtraj sessions clean`（MCP `session_cleanup`，默认只读预览，传入 `--apply` 执行）采用严格正向溯源（fail-closed）策略，仅清理归属于本项目的一次性检查器／探测会话或已退役／工作树已清理任务的原生子会话，并绝对保护 Main 会话、未完成任务的活跃／待命成员、所有普通用户对话、GraphTraj 轨迹与 Session v5 归档。

每个 GraphTraj 项目对应管理一个源码仓库，不内置后台作业队列、崩溃自动恢复或从 `dev` 到 `main` 的自动晋升。

<a id="optional-desktop"></a>
## 可选桌面端

[desktop/](desktop/README.zh-CN.md) 目录下的桌面应用是可选的图形化监控与配置界面；CLI 本身不依赖 Node 或 Electron 即可独立运行。桌面端支持查看项目任务图、以并排分栏展示各任务下多个 Agent 的活动记录、带费用估算的用量仪表盘、跨项目共享的模型连接，以及项目级团队与角色配置，且不暴露任务执行控制入口。官方提供 Apple Silicon macOS、Windows x64 与 Ubuntu 24.04 amd64 安装包，也可直接从源码启动；详见[桌面端 README](desktop/README.zh-CN.md)。

<a id="documentation"></a>
## 文档导航

**宿主与 Runtime**

- [Main 宿主](guides/zh-CN/hosts/README.md)：各宿主的接入指南，以及跨宿主接续 Main 的规则。
- [子 Agent Runtime](guides/zh-CN/runtimes.md)：各子 Runtime 的前置依赖、工作树与工具边界、Claude 沙盒与权限模式。
- [桌面端](desktop/README.zh-CN.md)：安装方式、用量仪表盘与设置页面说明。

**工作方法论**

- [项目初始化](manuals/setup-project/guide.md)：目录路径、版本追踪、资源配置与共享连接。
- [任务拆解](manuals/task-breakdown/guide.md)：范围界定、依赖连接与工作粒度划分。
- [任务交付](manuals/task-delivery/guide.md)：从派发执行到合入验证的全流程，以及 Main 完结检查。
- [命令输入规范](manuals/task-delivery/references/command-inputs.md)：操作入参、参数文件与输入错误处理。
- [恢复机制](manuals/task-delivery/references/recovery.md)：中断、故障与后续接续处理。
- [调研方法](manuals/research/guide.md)与[概念澄清](manuals/concept-clarification/guide.md)：可供项目选用的辅助方法。
- [编码 Skill 示例](examples/coding-skills/README.md)：独立于 Runtime 安装的可选工程实践方法。

**Graftling**：[README](https://github.com/LUOXIAO92/graftling/blob/main/README.zh-CN.md)、[配置指南](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/configuration.md)、[支持状态与限制](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/status-and-limits.md)、[`PUBLIC_API.md`](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md)。

<a id="license"></a>
## 许可证

GraphTraj 基于 [Apache License, Version 2.0](LICENSE) 开源许可发布。
