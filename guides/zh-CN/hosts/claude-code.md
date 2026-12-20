# Claude Code 作为 Main

Claude Code 宿主通过单一项目级 MCP 服务器同时暴露 `subagents` 与 `tasks`，使 Claude Code 获得与 Codex Main 完全一致的 Agent 可见性、跨 Runtime 操控、Task 成员管理及 Main 权限。配套的 Claude Code 插件负责将原生 Session 绑定到每次调用上。所有宿主通用的规则参见 [Main 宿主](README.md#continuing-main-from-any-runtime)。

<a id="configure"></a>
## 配置

请先在主分支提交项目的初始文档与配置，再运行 `graphtraj setup`。setup 之后才在主分支提交的内容不会出现在 Agent 工作所基于的 `dev` 集成工作树中，需将其快进或合并到 `dev`，例如 `git -C <dev worktree> merge --ff-only main`；只要主分支存在 `dev` 尚未包含的提交，`graphtraj doctor` 就会给出告警。

先用 `graphtraj --version` 确认已安装版本。可在项目初始化时直接通过 `graphtraj setup --yes --host claude` 一键接入（同步维护根目录 `.gitignore`），或单独预览／写入宿主配置文件：

```bash
graphtraj claude-host --project /path/to/project --write
```

省略 `--claude` 时，该命令会记录本机发现的全部 Claude Code 可执行文件：CLI（`PATH` 上的 `claude` 与 `~/.local/bin/claude`），以及 macOS 上 Claude Desktop App 自带的 Claude Code 二进制（`~/Library/Application Support/Claude/claude-code-fixed/` 下的各槽位）。若一个也未发现，命令会中止并提示传入 `--claude`。也可传入一次或多次 `--claude <path>` 自行指定可执行文件。宿主接受任一已记录的可执行文件作为其直接父进程；对于 Desktop App 二进制，应用更新将其移至同一 `claude-code-fixed` 目录下的其他槽位后同样接受；`graphtraj runtimes` 会将这种绑定报告为当前有效，并给出当前所用的槽位。若已记录的可执行文件均已不存在且也没有这样的槽位，它会将绑定报告为过期并给出告警，此时请重新运行该命令。模块入口 `python -m graphtraj.runtimes.claude.host configuration` 仍可使用，选项相同。

生成的产物包括：

- `.graphtraj/claude-host/config.json`：宿主配置文件，其 `claude` 字段记录允许直接拉起该宿主的 Claude Code 可执行文件（单个路径）或可执行文件列表；
- `.mcp.json`：单个同时提供两个工具的 `graphtraj` 服务器，在 Claude Code 中显示为 `mcp__graphtraj__subagents` 与 `mcp__graphtraj__tasks`。传入 `--write` 时会自动移除指向该宿主的旧版 `mcpServers.agents` 服务器条目，同时保留指向其他目标的 `mcpServers.agents` 条目；
- `.claude/settings.local.json` 中的 `env`：`GRAFTLING_CLAUDE_HOST_PYTHON` 与 `GRAFTLING_CLAUDE_HOST_CONFIG`；
- 位于 `.claude/skills/graphtraj-claude-host/` 的插件目录（Claude Code 在会话启动时加载）：包含 `.claude-plugin/plugin.json`、`hooks/hooks.json`（`{"modules": ["./host_context.mjs"]}`）与 `hooks/host_context.mjs`；
- 入口 Skill `.claude/skills/graphtraj/SKILL.md`：从 GraphTraj 安装环境复制，与已安装版本一致。

这些文件包含本机绝对路径或本地宿主绑定，请将其加入 `.gitignore`，不要提交到共享仓库：

```gitignore
.mcp.json
.claude/settings.local.json
.claude/skills/graphtraj-claude-host/
.claude/skills/graphtraj/
.graphtraj/claude-host/
```

写入配置后，请重启 Claude Code CLI 进程，或完全退出并重新打开 Claude Desktop App。在正在运行的 Claude Code 中仅新建会话标签页，不会加载新的 `.mcp.json` 与插件钩子。

在已配置过的项目上重新运行该命令，仅会更新归其管理的字段：`graphtraj` 服务器的 `command` 与 `args`、上述两个 `env` 条目、宿主配置中的 `cwd` 与 `claude`，以及插件文件。其余内容一律保留——包括 `graphtraj` 服务器上的其他键（如自定义 `env`）、其他 MCP 服务器，以及 `config.json` 中既有的 `root` 与 `channel_file` 路径。如果项目目录发生了迁移，原本位于旧目录内的 `root` 或 `channel_file` 会按相同相对路径重定位到新目录下。若已有 JSON 文件解析失败或顶层不是 JSON 对象，命令会在写入前报错中止并指明问题文件。手动添加到 `config.json` 的额外键在重新生成时也会保留，但宿主启动时仅接受 `root`、`cwd`、`claude` 与 `channel_file` 四个键，出现任何其他键都会拒绝启动。每当迁移项目目录或重装 GraphTraj 后，请重新运行一次该命令。

可使用 `claude plugin validate .claude/skills/graphtraj-claude-host` 校验插件，或通过 `claude --plugin-dir <dir>` 在临时会话中加载。是否启用完全取决于 Claude Code 自身的项目 MCP 审批与目录信任提示；GraphTraj 绝不会自动绕过信任确认。

若要移除 `graphtraj claude-host --write` 为项目安装的 Claude Code 集成文件，可先预览再执行 `graphtraj uninstall`：

```bash
graphtraj uninstall --project /path/to/project        # read-only preview
graphtraj uninstall --project /path/to/project --yes  # apply
```

该操作会移除 `.claude/skills/graphtraj-claude-host/` 及 GraphTraj 写入的入口 Skill `.claude/skills/graphtraj/`（并顺带清理空的父目录），从 `.claude/settings.local.json` 中剥离 `GRAFTLING_CLAUDE_HOST_PYTHON`、`GRAFTLING_CLAUDE_HOST_CONFIG` 及 GraphTraj 的 `Stop` 完结检查钩子，并从 `.mcp.json` 中移除 GraphTraj 的 `mcpServers.graphtraj`（以及指向 `graphtraj.runtimes.claude.host` 的旧版 `mcpServers.agents`）；仅当这两个 JSON 文件中不再包含任何其他用户键或服务器时，才会将空文件一并删除。`<project>/.graphtraj/` 完整保留；若项目仍有活跃的宿主通道或 Runner 工作进程，卸载命令会拒绝执行；用户主目录下的 `~/.claude/settings.json` 绝不会被修改（若其中引用了 `graphtraj`，仅在 `reminders` 中列出提示）。

<a id="start-it"></a>
## 启动

请务必从项目根目录启动或恢复 Claude Code。由于 Claude Code 会从启动目录及其祖先目录读取 `.mcp.json`，在其他目录启动会加载对应目录的服务器，而非当前项目的 `graphtraj` 服务器。每个 Claude Code 宿主进程会在其首次控制调用时接管 Main 控制权；若此后其他宿主的 Main 接续了该项目，需启动一个新的 Claude Code 进程才能重新接管控制权。

在会话内输入 `/agents-context` 可查看当前 Session、确认 `subagents` 与 `tasks` 是否已注册，以及通知主动推送是否可用。

<a id="notices"></a>
## 通知

发往该 Main 的成员通知会追加到 `.graphtraj/runner/main-sessions/inbox/` 下按 Session 隔离的持久化队列中。插件通过 Claude Code 的提示词提交通道将通知注入进行中的轮次或空闲 Session，且仅在投递成功后才确认消费；在确认消费之前，通知也会附带在下一次 `subagents` / `tasks` 工具调用结果中返回。当提示词提交通道不可用时，通知仅随下一次工具调用送达。由 Claude Code Main 创建的所有根 Agent 会在其宿主进程退出时一并停止。

插件推送通知期间，完成检查会等待 Main 保持静默（默认 600 秒），并经同一推送通道投递 `actionable` 结论；详见[完成检查静默延迟](README.md#完成检查静默延迟)。插件的 `SessionEnd` 钩子会在 Session 结束时丢弃待检。已知限制：在不支持提示词提交的 Claude Code 版本上，插件仍会登记其推送，因此第一个延迟的 `actionable` 结论不会唤醒空闲 Main，而是留在队列中，直到 Main 的下一次 `subagents` 或 `tasks` 结果。

<a id="troubleshooting"></a>
## 故障排查

如果在子目录中启动 Claude Code，或从其他目录显式传入当前项目的 `.mcp.json`，宿主虽然会建立连接但拒绝提供服务：不会绑定任何控制通道、Agent 或 Main 身份，所有 `subagents` 与 `tasks` 调用均返回 `host-unavailable: The subagents host did not start: Claude Code was started in <actual>, but this host is configured for <expected>. Start or resume Claude Code from <expected>.`。

以下情形同样会触发启动拒绝并返回具体原因：该项目已有另一个宿主在运行（`host-busy`，并指明 `.graphtraj/claude-host/live/channel.json`）、在受控子 Agent 进程下启动、并非由所配置的任一 Claude Code 可执行文件直接拉起，或配置文件无法读取。父进程不匹配时，报错会列出实际父进程的可执行文件、允许的可执行文件及修改方法；请重新运行 `graphtraj claude-host --write`，必要时追加 `--claude <path>`。每次拒绝都会以带时间戳的 JSON 行写入 `.graphtraj/claude-host/host.log`（可搜索 `did not start`），并在宿主运行期间显示在插件的上下文错误提示中。当 Claude Code 正常结束会话（发送 `SIGINT`）时，日志会记录一行 `subagents host stopped: Claude Code ended the session (SIGINT).`。排查修复后，请回到项目根目录重新启动 Claude Code。

`host.log` 只记录到达宿主的调用。Claude Code 会先由插件检查每次工具调用（`tool.check`）；在该阶段被拒绝的调用根本不会到达 MCP Host，因此 `.graphtraj/claude-host/host.log` 中不会有对应记录。请查看 Claude Code 会话中显示的工具报错，并用 `/plugin` 检查插件状态。若 `graphtraj` 工具或插件完全没有出现，请确认写入配置后已重启 Claude Code。
