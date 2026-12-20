# Codex 作为 Main

为交互式 `codex` 会话配置提供 `subagents` 与 `tasks` 的 `graphtraj` MCP 服务器后，该会话即可作为 GraphTraj Main 运行。所有宿主通用的规则参见 [Main 宿主](README.md#continuing-main-from-any-runtime)。

<a id="configure"></a>
## 配置

在项目初始化时可直接一键挂载 Codex：

```bash
graphtraj setup --yes --host codex
```

该命令会将 `[mcp_servers.graphtraj]`（绑定当前 `graphtraj-mcp` 绝对路径）幂等合入 `.codex/config.toml`，将指向 `python -m graphtraj.runtimes.codex.stop_hook` 的 `SessionStart`、`Stop`、`SessionEnd` 钩子合入 `.codex/hooks.json`，复制入口 Skill 至 `.agents/skills/graphtraj/SKILL.md`，并将这些本地文件加入根目录 `.gitignore`，同时保留其他 Codex 配置与自定义钩子。执行 `graphtraj uninstall --project <dir>`（加 `--yes` 应用）会对称移除项目级 `.codex/config.toml`、`.codex/hooks.json` 中由 GraphTraj 写入的条目（文件变空时删除）及 `.agents/skills/graphtraj/`，绝不触碰 `~/.codex/`。

如需手动配置，请在你的全局 `config.toml` 或已信任项目的 `.codex/config.toml` 中，将 `graphtraj-mcp` 注册为 `cwd` 指向项目根目录的 stdio 服务器：

```toml
[mcp_servers.graphtraj]
command = "graphtraj-mcp"
args = []
cwd = "/absolute/path/to/your-project"
```

`graphtraj-mcp` 位于 GraphTraj 安装环境的 `bin` 目录下；若该目录不在 Codex 的 `PATH` 中，请填写完整绝对路径。按 Codex 常规的配置与目录信任机制确认后，打开或重新加载会话即可。

<a id="start-it"></a>
## 启动

从项目目录启动交互式 `codex` 会话。它会在 `SessionStart`（启动、恢复或清空会话）时接管 Main 控制权。

发往 Codex Main 的宿主事件经由 `codex app-server proxy` 转发给当前 `CODEX_HOME` 的共享后台服务器（shared background server），因此只有运行在该共享后台服务器上的 Session 才能收到实时事件。启动时请避免使用会绕过共享后台服务器的选项（`-c`、`--enable`、`--disable`、`--search`、`--oss` 或 `--no-daemon`）；一旦绕过，Codex 会在启动时打印 `"Running without the shared background server"`。

`codex exec` 执行单轮后即退出，作为 Main 使用时仅适合无人值守测试。它无法接收任何主动推送（无论是根 Agent 结束还是成员审批请求），因此必须主动调用 `subagents` 的 `status` 与 `requests` 进行轮询。

<a id="notices"></a>
## 通知

当成员结束运行、发起审批请求或提交结果时，Codex Main 会在轮次中以宿主事件形式实时接收。若推送失败，对应 Agent 的 `status` 会在 `last_result.notification` 中报告状态（例如 `unavailable`），并在 `last_result.notification_error` 中给出具体 `code` 与 `message`。若出现 `thread not found` 错误，说明当前 Session 未运行在共享后台服务器上——请去掉上文列出的命令行选项并重启 Main。

<a id="completion-checking"></a>
## 完结检查

为当前活跃的 Main 运行 `graphtraj bind-finalize --summary-issue <reference>`，会打印指向 `python -m graphtraj.runtimes.codex.stop_hook` 的 `SessionStart`、`Stop` 与 `SessionEnd` 钩子定义。请审阅输出内容并通过 Codex 自身的钩子配置与信任设置启用；GraphTraj 不会自动安装或信任钩子。对于已在运行中的 Codex Main，触发一次已受信任的 `Stop` 钩子即可在不重启会话的情况下补建缺失的绑定关联。详见[Main 完结检查](../../../manuals/task-delivery/guide.md#main-completion-checking)。

默认情况下，检查会在 Main 回合结束并静默 600 秒后才执行，`actionable` 结论随后在同一线程上开启新回合；详见[完成检查静默延迟](README.md#完成检查静默延迟)。

<a id="troubleshooting"></a>
## 故障排查

- **看不到 `graphtraj` 工具**：确认 MCP 条目已写入用户级或已信任的项目级配置，且 `graphtraj-mcp` 路径可正常执行。
- **始终收不到通知**：检查 `subagents` `status` 中的 `last_result.notification_error`；若报 `thread not found`，说明 Main 未运行在共享后台服务器上。
- **`main-continued`**：另一个宿主接续了 Main。重新恢复或启动 `codex` 即可重新接管控制权。
