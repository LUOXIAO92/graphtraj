# DSH 作为 Main

在启动 DSH 会话时挂载加载 GraphTraj DSH 插件的单次补丁（patch），该会话即可作为 GraphTraj Main 运行——无需向 DSH 安装任何包，也不会修改任何现有 profile。所有宿主通用的规则参见 [Main 宿主](README.md#continuing-main-from-any-runtime)。

<a id="configure"></a>
## 配置

可在项目初始化时一键接入 DSH——自动写入默认开启 `finishCheck: true` 的 `.graphtraj/dsh-main.patch.yml`（可传 `--no-dsh-finish-check` 关闭）、复制入口 Skill 至 `.agents/skills/graphtraj/SKILL.md`、维护根目录 `.gitignore` 并打印启动命令：

```bash
graphtraj setup --yes --host dsh
```

也可单独使用 GraphTraj 安装环境生成补丁文件，随后在项目目录下携带该补丁启动 DSH：

```bash
/path/to/graphtraj-venv/bin/python -m graphtraj.runtimes.dsh.main_entry patch \
  --finish-check \
  --write /path/to/project/.graphtraj/dsh-main.patch.yml
cd /path/to/project
dsh --profile headless --patch .graphtraj/dsh-main.patch.yml "<task>"
```

该补丁会插入单条记录 `graphtraj-main`，直接加载当前安装环境下的 `graphtraj/runtimes/dsh/tool.mjs` 及其配套 `python`。迁移或重装 GraphTraj 后请重新生成补丁。由于插件直接调用该固定路径的 Python，GraphTraj 虚拟环境无需加入 `PATH`，但各成员所需的 Runtime 命令（`claude`、`codex`、`pi`、`dsh`）仍须位于 DSH 启动时的 `PATH` 中。

执行 `dsh --profile headless --patch .graphtraj/dsh-main.patch.yml --dump-config` 可打印合并该条目后的完整 profile 并直接退出，不会启动会话。`headless` profile 已在真实宿主机上实跑验证；其余 profile（`tui`、`web`、`acp`、`sdk`）加载同一补丁的方式完全一致，但尚未在真机上实跑。

<a id="completion-checking"></a>
### 完成检查

`graphtraj setup --yes --host dsh` 默认在生成的补丁中写入 `finishCheck: true`（传入 `--no-dsh-finish-check` 可关闭）。直接调用 `dsh.main_entry` 模块 CLI 时默认不启用 `finishCheck`，传入 `--finish-check` 即可在 `graphtraj-main` 的 `config` 中自动写入该项：

```yaml
- insert:
  - id: graphtraj-main
    name: /path/to/graphtraj-venv/lib/python3.X/site-packages/graphtraj/runtimes/dsh/tool.mjs
    config:
      python: /path/to/graphtraj-venv/bin/python
      finishCheck: true
```

启用后，回合结束时检查会先等待项目的静默延迟；详见[Main 完结检查](../../../manuals/task-delivery/guide.md#main-completion-checking)与[完成检查静默延迟](README.md#完成检查静默延迟)。

<a id="start-it"></a>
## 启动

在 `agent/created` 事件触发时，插件会执行以下初始化：

- 为当前项目接续 Main 身份（入口记为 `dsh:agent/created:startup`，使用 `--session-id` 恢复时则为 `resume`）；DSH 原生子 Agent 绝不会触发此逻辑；
- 挂载 `graphtraj` MCP 服务器（`python -I -m graphtraj.interfaces.mcp`），在该 Main 身份下暴露 `mcp__graphtraj__subagents` 与 `mcp__graphtraj__tasks`，并将 DSH 宿主中除 `DSH_*` 以外的环境变量与当前 Session 的 `DSH_SESSION_ID`、`DSH_AGENT_SOURCE` 传递给该 MCP 服务器，使派发 Worker 时可解析各自配置的 `api_key_env` 与 `pass_env`（各 Worker 子进程仍仅接收自身声明的变量）；
- 投递项目队列中的待处理通知（包括各成员发来的原生审批请求），并像其他 Main 钩子一样归档当前 Session。

**请依据项目落盘记录而非模型的口头自述来确认激活状态**：会话启动后，`.graphtraj/runner/main-sessions/continuity.jsonl`（core 布局下为 `.graphtraj/core/runner/...`）的最后一行应记录 `"runtime": "dsh"`、DSH 会话 ID 以及 `"entry": "dsh:agent/created:startup"`。配合 `--json` 输出流还可直接看到 `mcp__graphtraj__tasks` 调用记录。若缺少该接管记录行，说明未成功加载补丁；若有接管记录但看不到 `graphtraj` 工具，通常是 MCP 服务器启动失败，可在 DSH 的 `stderr` 中查看具体报错。

<a id="notices"></a>
## 通知

插件约每 5 秒通过 DSH 原生收件箱投递一次队列中的通知，且仅在投递成功后才确认消费。在常驻型 profile（TUI、web、ACP 或 SDK）中，Main 空闲期间到达的通知会通过插件原生发送接口拉起新一轮对话。无头模式的 DSH Main（`dsh --profile headless`）执行完单次任务后即退出，此后到达的通知会继续留在队列中，直至使用 `--session-id` 恢复该 Session，或由 Claude Code、Pi、DSH 等其他 Main 接续项目并接管队列。GraphTraj 绝不会自行启动或恢复 DSH 进程。

由 DSH Main 创建的所有根 Agent 均运行在该 Main 的 GraphTraj 工具服务器内，并随 DSH Main 退出而停止。当 DSH 关闭该服务器时（先关闭标准输入，随后发送 `SIGTERM`），服务器会中断运行中的 Agent 并记录一次 `interrupted` 结束事件，排入队列供后续恢复的 DSH Session 读取一次。若服务器崩溃或被强制杀死（`SIGKILL`），则无法写入结束记录。

<a id="keep-graftling-dsh-out-of-a-graphtraj-main-profile"></a>
## 切勿在 GraphTraj Main 的 profile 中混装 graftling-dsh

`graftling-dsh` 插件包（即 Graftling 自身的 DSH 宿主，详见 Graftling 的 [DSH 指南](https://github.com/LUOXIAO92/graftling/blob/main/docs/zh-CN/install/dsh.md)）用于向普通 DSH 会话提供不带 Task 概念的 `subagents` 工具及独立的子 Agent 管理，不包含 `tasks` 工具，也没有 GraphTraj Main 集成。由于 GraphTraj Main 本身已提供 `subagents`，用作 GraphTraj Main 的 profile 无需安装 `graftling-dsh`。在确实需要单独使用 `graftling-dsh` 的场景下，请仅从你唯一的 Graftling 安装目录添加（按 Graftling DSH 指南对该目录下的 `graftling/dsh` 执行 `dsh plugin add`）；它会在每个主 Session 启动时在 `<project>/.agents-control`（或 `GRAFTLING_DATA_ROOT`）上拉起独立宿主。

若同一个 profile 中同时存在 `graftling-dsh` 与 GraphTraj Main 补丁（已在 `headless` 上实测观测到此现象）：

- **无报错也无警告**：Session 会正常作为 GraphTraj Main 启动，不会提示后台还运行着第二个宿主。
- **并存两个 `subagents` 宿主**：Graftling 的宿主（`graftling.dsh.host`）与 GraphTraj 的 MCP 服务器（`graphtraj.interfaces.mcp`）在同一 Session 内同时运行，模型会同时看到紧挨着的 `mcp__graftling__subagents` 与 `mcp__graphtraj__subagents`。
- **子 Agent 互不相通**：通过 `mcp__graftling__subagents` 创建的子 Agent 仅保存在 `<project>/.agents-control` 下，GraphTraj 的 `subagents` 与 `tasks` 完全看不到它，它也不归属任何 Task——模型极易选错工具，派生出脱离 GraphTraj 管控的子 Agent。
- **设置了 `GRAFTLING_DSH_CONFIG` 时 GraphTraj 会主动退出**：检测到该环境变量时，GraphTraj 插件会拒绝加载，DSH 打印 `dsh: warning: 1 entry did not activate` 与 `Error: GraphTraj DSH Main: unset GRAFTLING_DSH_CONFIG; graftling-dsh must not host this Session too.`，随后仅带着 `graftling-dsh` 继续运行（不再是 GraphTraj Main）。这是唯一的自动防护检查；当该变量未设置时不会触发拦截。

若要在不启动会话的前提下从项目目录检查某个 profile，可导出合并后的配置并检索 `graftling-dsh` 的 `agents-host` 条目：

```bash
dsh --profile headless --patch .graphtraj/dsh-main.patch.yml --dump-config \
  | grep -n -A1 -E 'id: (agents-host|graphtraj-main)'
```

干净的 GraphTraj Main profile 应只出现 `- id: graphtraj-main`。如果同时出现了 `- id: agents-host`（`name: graftling-dsh`），请从该 profile 中移除该插件包（`dsh plugin` 会将子命令转发给 profile 目录下的 `pnpm`），或改用另一个干净的 profile 启动 GraphTraj Main，然后重新执行检查：

```bash
dsh plugin --profile headless remove graftling-dsh
```

若当前 shell 已导出了 `GRAFTLING_DSH_CONFIG`，启动 DSH 时请将其剔除：

```bash
env -u GRAFTLING_DSH_CONFIG dsh --profile headless --patch .graphtraj/dsh-main.patch.yml "<task>"
```

<a id="troubleshooting"></a>
## 故障排查

- **`continuity.jsonl` 中没有接管记录行**：DSH 未加载补丁；请核对 `--patch` 路径，并确认是在项目根目录下启动的 DSH。
- **有接管记录但没有 `graphtraj` 工具**：MCP 服务器启动失败；请检查 DSH 的 `stderr` 输出。
- **`dsh: warning: 1 entry did not activate`**：环境中设置了 `GRAFTLING_DSH_CONFIG`；请按上文命令剔除该变量后启动。
- **`main-continued`**：另一个宿主接续了 Main。重新启动 DSH 或通过 `--session-id` 恢复会话即可重新接管控制权。
