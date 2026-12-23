# Google Antigravity 作为 Main

**当前状态**：已在 macOS 上的真实 Antigravity CLI（`agy`）会话中通过验收并投入日常生产使用。Antigravity 2.0 桌面应用与 Antigravity IDE 共用相同的工作区插件文件，但二者尚未在真机上实测；Windows 也尚未实测。底层插件契约详见 Graftling 的 [Antigravity 指南](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/install/antigravity.md#plugin-contract)。

所有宿主通用的规则参见 [Main 宿主](README.md#continuing-main-from-any-runtime)。

<a id="what-this-host-launches"></a>
## 该宿主会启动什么进程

作为 Main 时，GraphTraj 绝不会主动新建 Antigravity 对话：它唯一执行的 `agentapi` 命令是向当前所服务的对话调用 `send-message`（见[通知与审批](#notices-and-approvals)），绝不运行 `agy -p` 或 Antigravity SDK。此外，它会启动未经修改的官方 `agy acp --stdio` 作为独立的[完结检查](#completion-checking)器进程。Antigravity 同时也可作为子 Agent Runtime：配置为 `antigravity` 角色的 Runner Task 成员或 `subagents` `create` 子 Agent 会通过 Graftling 运行官方 `agy acp --stdio`，详见 [Antigravity 子 Agent](../runtimes.md#antigravity-children)。Runtime 名称严格区分大小写，其他大小写形式的 `Antigravity` 均无效。

<a id="configure"></a>
## 配置

可在项目初始化时一键接入 Google Antigravity——同时写入工作区插件、复制入口 Skill 至 `.agents/skills/graphtraj/SKILL.md` 并更新根目录 `.gitignore`：

```bash
graphtraj setup --yes --host antigravity          # 如需跳过托管 Sidecar 可加 --no-sidecar
```

也可直接使用 GraphTraj 安装环境中的 Python 预览（或传入 `--write` 写入）工作区插件（所安装的 `graftling` 必须包含 `graftling.antigravity` 模块）：

```bash
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project --write
```

两条命令均支持 `--gemini-config-dir <dir>`（Antigravity 用户配置目录，默认 `~/.gemini/config`）与 `--no-sidecar`（不触碰该用户配置目录；详见[宿主如何获取 agentapi](#how-the-host-gets-agentapi)）。

不传 `--write` 时不会写入任何文件；传入 `--write` 时会生成：

- `.agents/plugins/graphtraj/plugin.json`（`name` 为 `graphtraj`）；
- `.agents/plugins/graphtraj/mcp_config.json`：stdio 模式的 `graphtraj` 服务器，暴露 `subagents` 与 `tasks`（均为 eager 模式），在项目目录下通过当前 Python 以 `-P -m graphtraj.runtimes.antigravity.host serve --config <host configuration>` 启动；在 POSIX 平台上还会写入幂等去重的 `env.PATH`，保留既有条目顺序并按序追加磁盘上实际存在的常用用户／包管理器二进制目录（`~/.local/bin`、`/opt/homebrew/bin`、`/opt/homebrew/sbin`、`/usr/local/bin`），重新运行 `--write` 时会保留 `env` 中的其他自定义键。`serve` 在 POSIX 上启动时也会对自身进程环境应用相同的 `PATH` 补齐（`task_backup` 在 `PATH` 中找不到 `gh` 时同样按上述标准 POSIX 目录回退查找），从而在 Antigravity 传入精简环境时仍能正常解析 `gh` 与 `agy` 等工具。**当前验证范围**：该 POSIX `PATH` 规范化与 `gh` 兜底查找目前仅在自动化测试中验证，真实 Antigravity 宿主端到端运行尚待实测；
- `.agents/plugins/graphtraj/hooks.json`：钩子组 `graphtraj`，其中 `SessionStart`、`PreInvocation`、`PreToolUse`（超时 60 秒）与 `PostToolUse` 分别运行 `python -P -m graftling.antigravity.hook --config <host configuration> --plugin graphtraj --server graphtraj --tool subagents --tool tasks <event>`；`Stop` 则运行[完结检查](#completion-checking) `python -P -m graphtraj.runtimes.antigravity.stop_hook --config <host configuration>`（超时 600 秒），检查结束后再将事件移交给同一条 Graftling 钩子命令；
- `.agents/plugins/graphtraj/register_agentapi.py`（Windows 上不生成）：仅依赖 Python 标准库的辅助脚本，即使指定 `--no-sidecar` 也会一并写入；
- `.graphtraj/antigravity-host/config.json`：宿主配置文件，包含 `root`、`cwd` 与 `channel_file`，以及你可自行添加的可选字段 `checker`（见[完结检查](#completion-checking)）；
- 未指定 `--no-sidecar` 时（且非 Windows 平台），还会在 Antigravity 用户配置目录下写入托管 Sidecar：`sidecars/graphtraj-<16 hex digits>/sidecar.json`（仅含 `command`、指向当前 Python `-P -m graphtraj.runtimes.antigravity.host sidecar --project <absolute project>` 的 `args`、取值为 `on-failure` 的 `restart_policy` 以及 `description`），并向 `config.json` 合并 `"sidecars": {"graphtraj-<16 hex digits>": {"enabled": true}}`。该 ID 由项目绝对路径派生，因此每个项目各有一份独立配置。

重复运行 `--write` 仅更新上述由其管理的字段，其余一切内容原样保留——包括其他 MCP 服务器、其他钩子组、任意层级的其他自定义键、你设定的 `root` 与 `channel_file`，以及 Antigravity `config.json` 中的所有其他配置项与 Sidecar。若已有文件解析失败或顶层不是 JSON 对象，命令会在写入任何内容前报错中止并指明问题文件。迁移项目目录或重装 GraphTraj 后，请重新运行 `--write`。

若要单独移除 Sidecar：

```bash
python -m graphtraj.runtimes.antigravity.host uninstall --project /path/to/project
```

该命令会移除当前项目的 `sidecar.json`（目录为空时一并删除目录）、`config.json` 中的对应条目以及插件目录下的 `register_agentapi.py`，并以 JSON 列表打印删除或修改过的路径（`config.json` 为原地编辑）。其他配置、其他 Sidecar、其余插件文件及宿主配置均保留不变。支持相同的 `--gemini-config-dir` 参数；传入 `--no-sidecar` 时仅移除上述注册脚本。

若要一次性清理工作区插件（`.agents/plugins/graphtraj/` 及空的父目录）、当前项目的托管 Sidecar、桌面端项目索引条目与用量缓存——或者清理已删除项目残留的 Sidecar——请使用 `graphtraj uninstall`：

```bash
graphtraj uninstall --project /path/to/project        # read-only preview
graphtraj uninstall --project /path/to/project --yes  # apply (keeps .graphtraj/)
graphtraj uninstall --orphans --yes                   # clean Sidecars and index entries for deleted projects
graphtraj uninstall --global --yes                    # remove all graphtraj-* Sidecars and ~/.graphtraj/
```

不传 `--yes` 时不写入任何更改。当目标项目（或 `--global` 模式下任意已索引项目）存在活跃的 GraphTraj 宿主通道或 Runner 工作进程时，`--yes` 会拒绝执行；执行清理时不会触碰 `<project>/.graphtraj/`、Antigravity 的其他配置与非 `graphtraj-*` 前缀的 Sidecar，也绝不修改 `~/.gemini/antigravity-cli/`。在 `--global` 模式下，若 `~/.graphtraj/projects.json` 格式损坏，命令会拒绝执行，须先由用户手动修复或删除。

<a id="start-it"></a>
## 启动

请自行在 Antigravity 中打开项目（使用 CLI 时在项目目录下运行 `agy`），信任该工作区，并确认 `graphtraj` 插件已启用。在首次使用该插件的目录中，仅信任工作区只会激活插件钩子：请在发送首条消息前输入 `/plugin` 启用 `graphtraj`，再输入 `/mcp` 加载工具。模型会直接看到 `mcp_graphtraj_graphtraj_subagents` 与 `mcp_graphtraj_graphtraj_tasks`，或通过 Antigravity 的 `call_mcp_tool`（`ServerName` 设为 `graphtraj_graphtraj`）调用它们。

每次调用仅服务于其 `PreToolUse` 钩子事先准备了该精确调用的顶层对话，且宿主仅接受启动该服务器的同一个 Antigravity 进程发来的钩子请求——绝不接受模型工具调用（如 `run_command`）或子 Agent 发来的请求。由于 `agy` 为原生子 Agent（`invoke_subagent`、`/swarm`）触发钩子时不附带父会话标记，且使用相同的钩子输入结构与同一个 `agy` 进程，宿主会严格绑定到当前 `agy` 会话中首个携带用户提示词到达 `SessionStart` 或 `PreToolUse` 的对话（之所以计入 `PreToolUse`，是因为 `agy` 可能在宿主完成监听前就已触发了 `SessionStart`）。同一会话内的所有其他对话都会在 `PreToolUse` 阶段被拒绝，绝不会成为 Main——包括你自己新建的第二个对话；如需开启新会话，请退出 `agy` 后重新启动。

绑定后的对话以 `antigravity` Runtime 下的 Main Session 身份运行，并在宿主进程内的首次控制调用时接管控制权；一旦其他宿主的 Main 接续了该项目，此处的控制调用便会返回 `main-continued`，直至重启 Antigravity 重新拉起宿主为止。

<a id="notices-and-approvals"></a>
## 通知与审批

成员运行结束与待决请求可通过 `subagents` 的 `wait` 与 `status` 读取。凡尚未经这两者展示的通知，会按先到者为准向当前受服务的对话投递一次：

- **空闲对话主动推送**：当对话的当前轮次结束（触发 `Stop` 钩子）且没有任何已准备或执行中的调用时，宿主会运行 `agentapi send-message <conversationId> <text>`。消息仅发往该绑定对话并在其中拉起新一轮回复。这涵盖了排入该 Main 队列的所有通知：成员完成与失败、携带 `notify_parent` 的 `submit_report`、`submit_result`、权限与对话请求，以及执行预算通知（包括其他进程中的 Runner 工作器入队的通知）。同时到达或在轮次进行期间到达的多条通知，会在该轮 `Stop` 之后合并为一条消息发出。宿主所持有的 `ANTIGRAVITY_*` 变量（见下文）仅传递给该 `agentapi` 子进程，绝不写入日志或落盘文件，也不会执行任何其他 `agentapi` 命令。在宿主于内存中持有活跃 `ConversationService` 端点期间，其监听线程还会对新发现或轮次状态变更的 Antigravity 子 Agent 与 Runner 成员对话自动执行归档（严格排除当前受服务的对话以及 `main-sessions/` 与 `continuity.jsonl` 中记录的全部 Main 会话），并在成员退役或执行 `graphtraj sessions clean --apply` 时在内存中复用该端点执行 `DeleteConversation` 清理。
- **`main_notices` 附带返回**：宿主执行的下一次 `subagents` 或 `tasks` 调用（无论业务成功或返回业务错误）都会在结果中附带这些通知。

若宿主所持有的 `agentapi` 找不到、未通过校验（每次发送前都会重新检查）、无法启动、超过 30 秒未结束或返回非零退出码，宿主会将这批通知按原顺序退回队列，并向 `host.log` 写入一行 `subagents-notice push failed: <reason>`（不含任何环境变量值或命令输出）。随后这些通知会通过 `wait`、`status`、下次调用结果的 `main_notices` 或下一次 `Stop` 后的推送送达；失败的推送不会自行后台重试。在对话完成绑定之前或宿主开始停机之后，不会发起任何推送。

<a id="how-the-host-gets-agentapi"></a>
### 宿主如何获取 agentapi

`agy` CLI 启动插件服务器时，`PATH` 中既没有 `agentapi`，环境中也没有任何 `ANTIGRAVITY_*` 变量，因此宿主刚启动时并不具备主动推送能力。在获取到推送通道前，通知只会在队列中等待 `wait`、`status` 或 `main_notices` 消费；一旦获取成功便会立即推送。由 Antigravity 携带上述变量启动的两类进程可以通过 Graftling 的握手协议仅在内存中完成移交：使用位于宿主通道文件旁的一个空锁文件和两条命名管道（权限均为 `0600`），不使用套接字，也不将任何变量值写入磁盘文件。

- **托管 Sidecar（主路径）**：Antigravity 会自动启动 `configuration --write` 所启用的 Sidecar。它等待当前项目的宿主上线，并向每一个尚未持有 `agentapi` 的新宿主进程自动完成注册，无需对话内运行任何命令。
- **对话内一次性握手（兜底路径）**：当宿主尚无可用的 `agentapi` 时（例如使用了 `--no-sidecar`），受服务顶层对话的 `SessionStart` 或 `PreInvocation` 钩子会注入一条系统消息，请求模型在标准沙盒内通过 `run_command` 运行一次 `/usr/bin/python3 -I <project>/.agents/plugins/graphtraj/register_agentapi.py --config <host configuration>`（若无该解释器则依次回退至 `python3` 或当前 Python）。也可手动执行 `python -m graphtraj.runtimes.antigravity.host register-agentapi --project <dir>`；若插件目录中已无 `register_agentapi.py`（如执行过 `uninstall` 后），系统提示词会直接给出这条手动命令。两条命令均只打印宿主是否接收了 `agentapi`，绝不打印变量值。每个对话至多提示一次；宿主一旦持有 `agentapi`，钩子便不再注入任何提示。

若发起注册的进程并非启动宿主的那个 Antigravity 进程的后代、声明的对话 ID 与受服务对话不符，或者其提供的 `agentapi` 位于项目目录、临时目录或其他用户可写的目录中，宿主一律拒绝注册。如果 Antigravity 启动服务器时本就传入了这些变量，宿主会直接使用。

**当前验证范围**：本宿主的通知推送、Sidecar 与握手流程目前仅在自动化测试中针对替身进程运行过（服务器在无 `ANTIGRAVITY_*` 变量且 `PATH` 无 `agentapi` 的条件下启动）。Graftling 自身的宿主已在真实 `agy` 会话中验证了该握手协议的底层组件；GraphTraj 侧的串联接线尚未在真实 Antigravity 宿主上实测。

需要人工审批的操作（存在实际差异的角色变更、跨归属节点清退或替换、存在实际差异的 Runtime 连接保存，以及仅在 `config.yml` 中显式启用 `execution_budget.require_human_approval: true` 时的运行期 `task_extend_budget` 与追加正数执行时间的 `approved_recovery`——该开关默认 `false` 以支持无人值守增量续时）通过工作区插件原生的 `PreToolUse` `force_ask` 确认弹窗向你确认，而不使用 MCP elicitation，因此可在 `agy` CLI、Remote Control、Antigravity 2.0 桌面应用与 IDE 中一致工作。在 `PreToolUse` 阶段，宿主以零副作用方式预构建精确的本地化审查摘要，并将已解析请求与目标状态的单次快照绑定到该次调用关联。若你拒绝弹窗，工具调用不会被执行且不会写入任何内容；若你放行，宿主在 `tools/call` 执行时会复核该预批准记录尚未消费、所引用的 `arguments_file` 未被篡改且目标状态未发生漂移，任一条件不符均按 fail-closed 拒绝写入并提示重试。未消费的预批准关联会在 `PostToolUse`、`Stop` 或 `SessionStart` 时直接丢弃。**当前验证范围**：该 `PreToolUse` `force_ask` 审批链路目前仅在自动化测试中针对宿主与钩子替身验证，尚未在真实 Antigravity 宿主上完成端到端实测。

<a id="completion-checking"></a>
## 完结检查

插件的 `Stop` 钩子在每一轮对话结束时运行。它仅检查顶层 Main 对话；对于完结检查器自身、GraphTraj 成员、Antigravity 原生子 Agent（`rootConversationId` 与自身不同、带有 `parentConversationId` 或无用户输入）以及由你主动取消的轮次（`terminationReason` 为 `USER_CANCELED`），钩子会直接跳过并在 Runner 目录的 `main-sessions/antigravity-stop-skips.jsonl` 中记录原因。与 Claude Code 一样，首次执行检查的 `Stop` 会完成会话关联。检查结束后，事件继续流转给 Graftling 自身的 `Stop` 处理逻辑，因此轮次结束时的通知推送照常运作。

满足以下任一条件时，不会拉起检查器进程，也不会请求任何模型：

- 项目中尚无本地 Task（直接得出简短的 `completed` 结果）；
- 该 Main 直接创建的子 Agent 存在待处理的请求或尚未裁定的提交结果（直接判定为 `actionable` 并指明对应节点）；
- 同一轮结束、仅含助手文本的回复，或未改变任何 Task / 成员事实的通知轮次已存在有效检查结果（直接复用，绝不重复提示）；
- 你已显式暂停工作：Main 通过 `tasks` 工具的 `bind_main_finalize` 记录了显式暂停或恢复（`paused` 为 `true` 或 `false`）。

除上述情况外，钩子会在空临时目录中启动一个独立的检查器进程：调用 `PATH` 中的官方 `agy acp --stdio`，通过 `--add-dir` 挂载项目的 Task 状态目录，并剥离所有 `ANTIGRAVITY_*`、`GRAFTLING_*` 与 `GRAPHTRAJ_*` 环境变量。检查器通过 `session/new` 开启全新 Session，绝不加载或续写 Main 自身的对话。尽管 `agy` 仍可能把项目的工作区插件加载进检查器，但其 `Stop` 钩子会跳过检查器，宿主也会拒绝那里的 MCP 连接，因此检查器没有任何项目控制工具，也不会递归触发新的检查。当 `agy` 为只读工具（类别为 `read` 或 `search`，如读取项目文件或 Main 的对话记录）申请权限时，检查器单次放行；其余所有类别一律拒绝，确保检查器绝不写入、修改或执行任何命令。若检查器结束时未给出裁定，则记为错误并列出其停止原因及被拒绝的工具类别。裁定结果可跟在导言之后的 ```json 代码围栏中。其单轮提示词紧接在 `agy` 自身的系统提示词之后，开头是固定的检查器指令与 Task 状态读取说明，随后是 Main 自最近一次 `<CONTEXT_SUMMARY>` 起直至当前快照的近期轮次：包含用户输入、助手正文，以及每次工具调用的一行摘要（工具名与简述，省略工具返回正文与思考过程），并附上 `transcriptPath` 与快照字节偏移量。因此连续多次检查的前缀文本保持一致。

检查器默认沿用 Main 对话记录中该轮最后一步模型调用所记录的模型（`agy` 模型 ID 末尾自带思考等级）。如需改用其他模型，可在当前检出目录本地的 `.graphtraj/antigravity-host/config.json` 中添加（`configuration --write` 会保留该字段）：

```json
"checker": {"model": "<a model id your agy offers>", "reasoning_effort": "low"}
```

两个键均为可选；`reasoning_effort` 用于设置 `agy` 的 `thought_level`。

宿主持有 `agentapi` 期间，此处所述的检查默认在 Main 静默 600 秒后才由独立后台进程（而非 `Stop` 钩子）执行，`actionable` 结论以通知形式推送进空闲对话，而不是下方的 `continue` 应答；详见[完成检查静默延迟](README.md#完成检查静默延迟)。没有 `agentapi` 时，钩子当下立即检查并按下方方式应答。agy 的工作区钩子没有会话结束事件，因此对话结束而宿主仍在运行时，其待检会在静默期满后照常执行。

检查裁定结果处理方式：

- **actionable**：钩子返回 `{"decision": "continue", "reason": <message>}`，同一个 Main 继续推进所指明的待办工作。
- **completed**、**waiting** 与 **error**：钩子返回 `{}`，当前轮次正常结束。由于 `agy` 文档化的 `Stop` 输出在放行停止时没有可向界面展示提示文本的字段，消息会写入 Runner 目录下的 `main-sessions/antigravity-stop-messages.jsonl`；检查器的完整记录（含 token 用量）保存在 Main 绑定记录旁的 `checks/*/execution.yml` 中。
- 若检查运行期间你输入了新请求，钩子会向检查器发送 `session/cancel`，本次检查静默记为 `cancelled` 结束，待下一轮结束时再重新检查。若前一次钩子提前退出遗留了检查器进程，下一次 `Stop` 会将其停止并记录在案。当钩子进程在内存中持有活跃的 `ConversationService` 端点时（同时仍从拉起的 `agy acp` 子进程环境中剥离全部 `ANTIGRAVITY_*` 变量），会在 `session/new` 返回后立即归档检查器对话，避免其运行期间出现在 App 收件箱中；退出时（正常结束、错误、超时或取消）均会对该临时原生 `agy` 对话执行尽力清理（可用时调用 `DeleteConversation`，配合 `agy conversations clean --yes` 与 `brain/<id>` 删除），同时完整保留 `checks/<sha256>/` 证据与 Main 对话；历史归属残留可通过 `graphtraj sessions clean` 以 fail-closed 方式预览或清理。

用量统计行仅统计当次检查：输入用量为 `agy` 的 `inputTokens` 与 `cachedReadTokens` 之和（`agy` 将二者分开报告），缓存读取为 `cachedReadTokens`，推理用量为 `thoughtTokens`（计入输出用量的一部分），工具计数为检查器的工具调用次数。`agy` 不报告模型请求次数，故该项保持未知。

**当前验证范围**：完结检查目前仅在自动化测试中针对 `agy acp` 替身进程运行过。真实 `agy` 是否严格遵循 600 秒钩子超时与 `{"decision": "continue"}`，以及其上下文压缩步骤的确切产物形态，尚未在真机运行中观测。

<a id="stop-and-refusals"></a>
## 停机与启动拒绝

当 Antigravity 关闭服务器的标准输入或通过 `SIGINT` / `SIGTERM` 停止服务器时，宿主会先清理握手文件并停止通知推送，再于 10 秒内关闭其管理的所有运行任务，并写入日志 `subagents host stopped: Antigravity ended the session (signal).`。启动时，宿主会将初始传入的 `ANTIGRAVITY_*` 环境变量仅保留给 `agentapi send-message` 子进程使用，随即从自身进程环境中剥离；经由 Sidecar 或握手移交的变量同样仅保存在内存中，绝不会被宿主拉起的任何其他子进程继承。

若宿主拒绝启动，它仍会对每次工具调用返回拒绝原因，并将原因写入 `.graphtraj/antigravity-host/host.log`。触发拒绝的情形包括：在子 Agent 下启动、无存活父进程、在所配置的 `cwd` 之外启动、配置文件不可读，或已有另一个 GraphTraj Antigravity 宿主正在服务该项目（`host-busy`）。

<a id="troubleshooting"></a>
## 故障排查

- **每次调用都报 `authority-denied`**：没有任何钩子为该调用做前置准备。在尚未有任何钩子到达宿主前，报错信息会提示检查工作区信任与插件开关：请信任工作区并启用 `graphtraj` 插件。注意该通用错误文本引用的是 Graftling 的默认日志位置；当前宿主的实际日志位于 `.graphtraj/antigravity-host/host.log`。
- **第二个对话被拒绝**：单次 `agy` 会话中只有第一个对话能担任 Main。请退出 `agy` 后重新启动。
- **`main-continued`**：另一个宿主接续了 Main。重启 Antigravity 即可重新接管控制权。
