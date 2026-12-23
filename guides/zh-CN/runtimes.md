# 子 Agent Runtime

子 Agent 可以运行在不同的 Runtime 上，无需改动 Main Agent 所在的宿主。由于 GraphTraj 通过 Graftling 拉起子 Agent，所有子 Agent 共用的基础规则均以 Graftling 文档为唯一权威来源：

- [配置指南](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/configuration.md)：[连接（connections）](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/configuration.md#connections)、[DSH 子 Agent 的提供商、主目录与密钥](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/configuration.md#a-dsh-childs-provider-home-and-key)、[子 Agent 环境变量规则](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/configuration.md#what-a-childs-environment-holds)以及[模型与权限模式](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/configuration.md#models-and-permission-modes)。
- [Pi 子 Agent 所需依赖](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/install/pi.md#what-a-pi-child-needs)。
- [Windows 说明](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/windows.md)与[支持状态与限制](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/status-and-limits.md)。
- 各 Runtime 下子 Agent 可使用的工具，以及超出宿主默认权限的调用如何审批：[`PUBLIC_API.md` 第 2 节](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md#2-creating-a-child-runtime-preset-model-reasoning-effort)。

本页说明 GraphTraj 在此之上扩展的机制：角色（roles）、任务工作树（Task Worktrees）、`tasks` 工具以及各 Runtime 的专属配置。跨项目共享模型与提供商请使用 [`graphtraj connections`](../../manuals/setup-project/guide.md#share-runtime-connections-across-projects)。

<a id="prepare-each-runtime"></a>
## 准备各 Runtime

| Runtime | 前置准备与限制 |
| --- | --- |
| Codex (`codex`) | 已安装并完成登录认证的 Codex CLI。原生权限与审批规则保持有效。 |
| Claude Code (`claude`) | 官方 CLI 2.1.299 及以上版本，单独完成登录认证。采用结构化 CLI 输入/输出、原生权限审批提示及强制原生沙盒。在 `PATH` 或 `~/.local/bin/claude` 中查找 `claude`。 |
| Pi (`pi`) | 已安装 Pi 后端、现有 Pi 配置、安装了 `agent_sandbox` 的 Python，且子进程 `PATH` 中包含 `srt`、`node` 与 ripgrep；详见 [Pi 子 Agent 所需依赖](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/install/pi.md#what-a-pi-child-needs)。可通过角色上的可选字段 `pi.sandbox_python`、`pi.sandbox_path` 与 `pi.agent_dir` 指定对应路径。 |
| DeepSeek Harness (`dsh`) | 在支持其原生子进程沙盒的宿主上安装 DSH `0.2.0-rc.2` 及以上版本。提供商、端点与密钥处理遵循 Graftling 的 [DSH 子 Agent 规则](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/configuration.md#a-dsh-childs-provider-home-and-key)。不支持原生替换与恢复审批通道，且其原生文件工具可读取任务工作树之外的文件。 |
| Google Antigravity (`antigravity`) | 已单独登录的 Antigravity CLI（`agy`）；Graftling 在 `agy` 自身登录态下运行未经修改的官方 `agy acp --stdio`。支持作为 Runner 任务成员及 `subagents` `create` 子 Agent。详见[Antigravity 子 Agent](#antigravity-children)。 |

运行 GraphTraj 的宿主机必须能访问所选 Runtime 的可执行文件、凭据、项目文件及子进程沙盒。角色权限绝不会绕过 Runtime 自身的文件系统限制。受管子 Agent 会话会从用户的交互式 Runtime App 收件箱中保持隐藏（例如 Codex 的 `subAgent` 线程来源，以及 Antigravity 在保持使用默认 `~/.gemini/antigravity-cli` 目录而不触碰凭据的前提下，通过宿主内存中的 `ConversationService` 自动归档），并在退役时执行尽力而为的原生 Runtime 会话清理，同时完整保留 GraphTraj 轨迹与标准化 Session v5 归档。使用 `graphtraj sessions clean`（或 MCP `session_cleanup`）可以 fail-closed 方式预览或清理归属于本项目的历史原生会话残留（并在清空后顺带移除空的 `~/.gemini/graftling-children` 目录），绝不触碰 Main、活跃成员或普通用户对话。

<a id="where-a-task-members-child-starts"></a>
## Task 成员所创建子 Agent 的起始目录

当某个 Task 成员调用 `create` 且未显式传入 `workspace` 时，无论使用哪种 Runtime，新创建的子 Agent 都会在该成员的任务工作树（Worktree）中启动，返回结果与持久化记录中的 `workspace` 均报告该路径。后代节点继承该边界且只能向内收窄，调用方当前所在的工作目录不会覆盖这一设定。Main 及不归属任何 Task 的 Agent 所创建的子 Agent 则留在宿主工作目录中。若该成员的记录无法读取或其工作树缺失，`create` 会直接以 `workspace-denied` 失败退出，而不会回退到更宽泛的目录。

`codex.unix_sockets` 与 `local_websocket.worktrees` 按工作目录精确匹配，因此若要为某个 Task 成员的 Codex 子 Agent 配置这两项，必须填写该成员的工作树路径而非项目根目录。

当项目中有多个角色共用同一 Runtime 时，`subagents` `create` 必须在 `configuration` 中明确指定角色名。调用 `wait` 时必须同时传入 `agent` 与显式的有限 `timeout_seconds`。

<a id="the-tasks-tool-on-a-child"></a>
## 子 Agent 上的 `tasks` 工具

在 GraphTraj 项目中，凡通过 `subagents` 创建的子 Agent，在所有 Runtime 上都会在 GraphTraj 服务器名下同时获得 `tasks` 与 `subagents` 工具（名称与 Task 成员一致，为 `mcp__graphtraj__subagents` 与 `mcp__graphtraj__tasks`；在 `agy` 中显示为 `mcp_graphtraj_subagents` 与 `mcp_graphtraj_tasks`）。该服务器仅归其所属节点独占：Claude 子 Agent 不会加载任何其他 MCP 配置，Codex 子 Agent 的该条目也会覆盖捕获到的同名服务器。

对于这类子 Agent，`tasks` 仅通过与 Task 成员一致的 `discover` / `describe` 流程暴露通用方法文档（`setup-project`、`task-breakdown`、`task-delivery`、`research`、`concept-clarification`）：`describe` 返回已安装手册的 `manual_ref` 路径，Claude 成员与子 Agent 对该单一目录拥有只读访问权。各类执行功能（如 `submit_result`、`decide_result`、`swarm`、`task_graph` 等）均被省略，调用时会返回 `Unknown feature`；所有调用均以该子 Agent 自身身份执行，绝不会冒用 Main 或其父节点身份。除非被列入 `disallowed_tools`，调用 `tasks` 无需审批。

除上述规则外，子 Agent 的可用工具遵循对应 Runtime 的本地配置，除非在 `create`（或 `config.yml` 预设）中以该 Runtime 原生工具名指定了 `tools` 或 `disallowed_tools`。Task 成员始终保留其固定的 Claude 工具列表。

<a id="antigravity-children"></a>
## Antigravity 子 Agent

无论是 Runner 派发的 Task 成员，还是通过 `subagents` `create` 启动的子 Agent，`antigravity` 角色均运行 Graftling 的 Antigravity 执行驱动：启动官方 `agy acp --stdio`，且绝不读取或转发 `agy` 的登录凭据；协议交互、权限审批、中断、恢复与 Session 归档均遵循 Graftling 的 [Antigravity 指南](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/install/antigravity.md)。角色的 `model` 填写 `agy` 提供的模型 ID（思考等级包含在模型 ID 后缀中，如 `-high`），也可通过 `reasoning_effort` 设置 `agy` 的思考等级。可选的 `antigravity` 映射用于在每次启动时传递 Graftling 配置项：

```yaml
roles:
  explorer:
    runtime: antigravity
    model: gemini-4-neon-high
    antigravity:
      sandbox: true                 # agy acp --sandbox
      mode: plan                    # an ACP session mode agy offers
      add_dirs: [/absolute/shared]  # each --add-dir
      executable: /opt/agy/bin/agy  # default: agy on PATH; refused in inline roles
```

准备启动成员或子 Agent 时，Graftling 会校验这些配置并查找 `agy`；`graphtraj doctor` 也会在不启动任何进程的前提下执行相同检查：键名或取值非法返回 `invalid-config`，找不到 `agy` 则返回 `runtime-unavailable`。由于 ACP 协议没有独立的系统提示词字段，角色文本（`instructions`、`system_prompt`、`developer_prompt` 及 GraphTraj 角色指引）会拼接在新建 Session 首轮提示词的最前面；恢复已有 Session 时上下文中已包含该内容，不再重复注入。凡是 `agy` 无法兑现的角色字段一律显式拒绝而非静默忽略，包括：`worktree_access: read`（`agy` 无只读模式）、`allow_runtime_swarm`、密钥或端点字段，以及其他 Runtime 的专属配置。`antigravity` 成员不支持指定 Task `skills`（`agy` 会自行发现技能），`antigravity` 子 Agent 也不支持 `create` 的 `tools` 与 `disallowed_tools`。

`runtime: antigravity` 的[共享连接](../../manuals/setup-project/guide.md#share-runtime-connections-across-projects)条目仅声明模型列表，不接受 `home`、`base_url`、`api_key_env` 或 `api`——因为 `agy` 自行维护登录态，`discover` 也会直接向 `agy` 查询当前登录账号可用的模型。

Task 成员与 Pi、DSH 成员一样，通过 Runner 托管连接访问 `subagents` 与 `tasks`（含 `submit_report` 与 `submit_result`）；`create` 子 Agent 则通过各自的 Graftling 通道访问。`agy` 在执行每条 shell 命令与每次 MCP 工具调用（包括上述工具）前都会发起询问，由直接父节点通过 `requests` 与 `reply`（`{"optionId": "allow"}` 或 `"deny"`）逐次审批。Runner 的中断操作发送 `session/cancel` 并在 `agy` 结束当前轮次后返回；后续 `send` 通过 `session/load` 恢复同一 Session；预算中止与退役行为与其他成员一致。只允许提交报告的恢复运行（如预算耗尽中止后、`reports_only` 发送或任务结束后的追问）会附带 Runner 的只读报告限制，并以 `agy` 的 `default` 模式运行——该模式下 `agy` 在每次编辑与命令执行前均需向父节点申请许可；由于 `agy` 本身无法设为强制只读，成员的只汇报边界由父节点的审批回复予以约束。角色上配置的 `mode`、`sandbox` 与 `add_dirs` 仅对当次启动生效。

Session 归档记录 `native.runtime: antigravity` 以及 GraphTraj 的项目、Agent 与 Task 字段。`session_read`、成员树以及（针对 Task 成员的）桌面端活动与用量视图均从该归档读取数据——`agy` 自身不会为这些轮次另写其他记录。默认情况下 `agy acp` 运行在 `agy` 原生的 `~/.gemini/antigravity-cli` 应用数据目录中，使 Linux/WSL2 上的文件登录态与 macOS 钥匙串登录态均可直接使用而无需读取或复制凭据；若待命会话的原生文件仅存在于 `~/.gemini/graftling-children`，`session/load` 会自动回退到该目录续跑。当 GraphTraj Antigravity 宿主在内存中持有活跃的 `ConversationService` 端点（绝不传递给子进程环境，也不落盘）时，受管子 Agent 与 Runner 成员对话会在出现和轮次结束时自动归档（严格排除 Main 对话），并在退役或执行 `graphtraj sessions clean --apply` 时通过 `ConversationService` 配合 CLI 与文件清理一并删除（目录清空后顺带移除 `~/.gemini/graftling-children`）。用户自己在 Antigravity 中使用的 `/swarm` 与原生子 Agent 均不受 GraphTraj 托管或记录。

目前 `antigravity` 成员与子 Agent 仅通过针对替身 `agy acp` 的自动化测试验证，尚未在真实 `agy` 上实跑。

<a id="claude-children-sandbox-and-permission-mode"></a>
## Claude 子 Agent：沙盒与权限模式

Claude 子 Agent 以受限模式运行，启用带 `failIfUnavailable` 的原生沙盒（沙盒不可用时直接失败，绝不无沙盒重试），并通过 Runner 的 `requests` / `reply` 按 Claude 的 `behavior: allow` 或 `behavior: deny` 格式路由原生权限响应。原生权限与文件系统检查依然有效；外部只读资源路径可通过 `claude.read_paths` 显式列出。指定报告通过托管的 `submit_report` 工具按文件名或指定的 `.state/...` 路径提交，无需向子进程授予私有状态目录的写权限。受限子进程启动时会排除用户级设置与其他 MCP 服务器，仅保留托管设置生效；捕获的 Context 会完整记录生效的配置来源、模型、推理强度、CLI 版本与路径。

设置 `claude: {permission_mode: default}` 可采用手动工具审批，设置 `claude: {permission_mode: auto}` 可启用 Claude 原生工具分类器；显式设置会在恢复会话时持久保留。省略该字段时，Runner 既不传递权限模式命令行标志也不设置 `defaultMode`，交由 Claude 根据托管设置及其受限会话默认行为（含原生恢复行为）自行决定。由于 `--restricted` 会排除用户级、项目级与本地设置，请在角色配置上显式指定所需模式，而非修改全局设置。两种模式下的沙盒与文件访问边界完全一致。

Runner 的 `reports` 会分别记录所请求的权限模式、配置来源以及原生初始化实际回报的模式；缺失观测值记为 `unknown`，发生回退并不代表 `auto` 曾成功激活。原生 `auto` 模式是否可用取决于 Claude 策略与服务端支持。自动工具审批绝不会自动批准 GraphTraj 的预算恢复请求——预算恢复仍须经由调用方父节点选定的审查通道审批。

接续运行时，Runner 会保留原生 Session，在放行首条提示词前校验注册状态，并严格区分“已发出中断请求”与“已确认进程终止”。这些子 Agent 的原生辅助工具与后台任务均被禁用。受管输出及受支持的原生 Main 钩子记录会被采集至[项目本地 Session 归档](../../examples/sessions/README.md#claude-collection)；采集过程既不会自动安装钩子，也不会迁移既有历史。Claude 原生替换审批通道不可用，未知审批能力一律按默认拒绝（fail-closed）处理。

Claude 模型选择规则详见[共享连接](../../manuals/setup-project/guide.md#claude-model-versions)。

<a id="pi-children-custom-endpoints-and-extension-providers"></a>
## Pi 子 Agent：自定义端点与扩展 Provider

当 Pi Worker 连接指向自定义端点或由 Pi 扩展注册的 Provider 时，须在 `connections.yml` 中同时声明 `base_url` 与 `api`（`openai-completions`、`openai-responses` 或 `anthropic-messages`）。鉴权凭据既可通过 `api_key_env` 指定宿主环境变量（优先），也可省略 `api_key_env` 直接复用宿主 Pi 中已保存的同名 `provider` 登录（按单次执行以 `0600` 权限单独投射该 provider 凭据，退出时清理）。未声明 `base_url` 与 `api` 的纯扩展 Provider 不支持直接作为沙盒 Pi Worker 启动。

<a id="pi-children-on-macos"></a>
## macOS 上的 Pi 子 Agent

在 macOS 上，若底层沙盒运行时支持，`pi.allow_mach_lookup` 与 `pi.allow_mach_register` 可分别独立放行 Mach 服务查找与注册，支持精确服务名或窄范围尾部 `*` 前缀。设置 `pi.allow_local_binding` 允许在所有本地网卡接口与端口上进行绑定及接收本地入站连接。上述授权作用于 Pi Runtime 及其子进程，默认全部关闭，且不改变文件系统隔离规则。`pi.allow_unix_sockets` 在 macOS 上允许在所列路径下绑定和连接 Unix 套接字；该配置不授予普通文件读写权限，省略时不增加任何额外许可。
