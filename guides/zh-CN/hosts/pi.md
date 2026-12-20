# Pi 作为 Main

从 GraphTraj 安装环境中加载配套的 Pi 扩展（`graphtraj/runtimes/pi/extension.mjs`），即可将 Pi 会话作为 GraphTraj Main 运行。所有宿主通用的规则参见 [Main 宿主](README.md#continuing-main-from-any-runtime)。

<a id="configure"></a>
## 配置

运行 `graphtraj setup --yes --host pi` 会将入口 Skill 复制至 `.agents/skills/graphtraj/SKILL.md`、将 `.agents/skills/graphtraj/` 加入根目录 `.gitignore`，并直接打印适配当前安装环境的 `pi -e <extension.mjs> --graphtraj-finish-check` 启动命令。

也可手动定位 GraphTraj 安装环境内的扩展脚本路径并传给 `pi`：

```sh
GT_PI_EXTENSION="$(python -c 'import graphtraj.runtimes.pi, pathlib; print(pathlib.Path(graphtraj.runtimes.pi.__file__).parent / "extension.mjs")')"
cd /path/to/project
pi -e "$GT_PI_EXTENSION"
```

显式加载该扩展即完成了 Pi 原生的信任确认步骤；GraphTraj 不会向 Pi 写入任何持久化安装项。该扩展会加载与 GraphTraj 同环境安装的 `graftling` 包，并优先启动同一安装环境下的 `graphtraj-mcp` 与 `graphtraj-session`（找不到时回退至 `PATH`）。迁移或重装 GraphTraj 后，请从新路径重新加载该扩展。

由于 GraphTraj 扩展本身已提供 `subagents`，GraphTraj Main 无需再加载 Graftling 独立的 Pi 扩展包。启动 Pi 时切勿传入 `--agents-config` 或设置 `GRAFTLING_CONNECTION`——这两者都会将当前 Session 路由到 Graftling 独立宿主，而非接入为 GraphTraj Main。

<a id="start-it"></a>
## 启动

在 `session_start`（启动、新建或恢复会话）时，扩展会为当前项目接续 Main 身份并打印 `GraphTraj Main Session associated.`，随后在会话目录下注册 `graphtraj` MCP 服务器（运行 `graphtraj-mcp`），在该 Main 身份下提供 `subagents` 与 `tasks` 工具，并像其他 Main 钩子一样归档当前 Session。Pi 的 `reload` 与 `fork` 操作不会接管控制权。

传入 `--graphtraj-finish-check` 可针对当前原生 Session 启用 Main 完结检查；详见[Main 完结检查](../../../manuals/task-delivery/guide.md#main-completion-checking)。运行结束后，检查会等待项目的静默延迟，见[完成检查静默延迟](README.md#完成检查静默延迟)。

<a id="notices"></a>
## 通知

扩展约每 5 秒轮询一次项目的通知队列，并将每条待处理通知（含成员的原生审批请求）作为自定义消息投递——当 Pi 处于空闲状态时会自动触发新一轮回复。仅当 Pi 接收该消息后，扩展才会确认消费该通知；通知投递要求 Pi 进程处于运行状态。

<a id="troubleshooting"></a>
## 故障排查

- **启动时报 `graphtraj-mcp` 错误**：扩展未能找到 `graphtraj-mcp`，导致 Session 在缺少 GraphTraj 工具的情况下继续运行。请确认从 GraphTraj 安装环境加载扩展，或将该环境的 `bin` 目录加入 `PATH`。
- **未打印 `GraphTraj Main Session associated.`**：查看 Pi 打印的报错信息，并确认未传入 `--agents-config` 且未设置 `GRAFTLING_CONNECTION`。
- **`GraphTraj notice delivery failed: ...`**：显示在 Pi 界面中；该通知会保留在队列内，待下一轮轮询时自动重试。
- **`main-continued`**：另一个宿主接续了 Main。重新启动、恢复或新建一个 Pi Session 即可重新接管控制权。
