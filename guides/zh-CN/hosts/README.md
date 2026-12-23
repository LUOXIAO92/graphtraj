# Main 宿主

GraphTraj Main 是直接与你对话的主 Agent，也是单个项目的唯一中枢调度者。它运行在你自行启动的宿主进程内；GraphTraj 绝不会主动启动或恢复 Main 宿主进程。

| 宿主 | 指南 |
| --- | --- |
| Codex | [codex.md](codex.md) |
| Claude Code | [claude-code.md](claude-code.md) |
| Google Antigravity | [antigravity.md](antigravity.md) |
| Pi | [pi.md](pi.md) |
| DSH | [dsh.md](dsh.md) |

以下各页示例中的 `python` 均指你安装 GraphTraj 时所在环境的 Python——若通过 uv tool 安装，即为 `"$(uv tool dir)/graphtraj/bin/python"`。子 Agent 不必与 Main 宿主使用同一种 Runtime；详见[子 Agent Runtime](../runtimes.md)。

仅靠 CLI 或裸 MCP 接入无法将后台事件推送或完结检查钩子挂载到活跃对话中；这些能力必须完成对应宿主页面所述的宿主集成。另见[Main 完结检查](../../../manuals/task-delivery/guide.md#main-completion-checking)与[恢复机制](../../../manuals/task-delivery/references/recovery.md)。

<a id="one-command-host-setup"></a>
## 一键宿主初始化

可通过单条命令 `graphtraj setup --yes --host <host>`（可重复指定；`--host auto` 自动识别当前宿主环境）同时完成项目初始化与任意受支持 Main 宿主接入。即便不传 `--host`，`setup` 也会默认在项目内落盘 `.agents/manuals/` 下的内置方法手册与唯一的 `.agents/skills/graphtraj/SKILL.md` 入口 Skill，将其与本地宿主规则幂等加入仓库根目录 `.gitignore`，并在后续 `setup` 与 Main MCP 宿主启动时自动刷新未修改的受管副本（保留用户手改文件）；此外还可选地执行 Git 初始化（`--init-git`）、生成子角色（`--role`）、写入初始 `AGENTS.md`、配置 GitHub 备份（`--backup-repo`）、自动快进 `dev`（`--sync-dev`）以及运行 `graphtraj doctor`。使用 `graphtraj uninstall --project <dir>`（加 `--yes` 执行）可对称清理未修改的受管手册、入口 Skill 与宿主文件。

<a id="probe-installed-runtimes-and-host-integration"></a>
## 探测已安装的 Runtime 与宿主集成状态

要检查本机安装了哪些 Runtime、检视项目现有的宿主/钩子/MCP 配置文件（包括失效的旧解释器路径），并打印当前 GraphTraj 安装对应的精确初始化命令，请运行：

```bash
graphtraj runtimes --project /path/to/project
```

省略 `--project` 时默认探测当前工作目录；即便尚未执行 `graphtraj setup` 也可运行该命令。在已接入的宿主内部，只读的 `tasks` MCP 功能 `project_runtimes` 会返回相同的结构化结果（其可选参数 `project` 限定在服务器工作目录范围内）。探测过程严格只读：不写任何文件、不启动任何 Runtime 会话、不发起网络请求，也绝不读取凭据正文。

<a id="continuing-main-from-any-runtime"></a>
## 从任意 Runtime 接续 Main

每个项目只维护一份统一的 Main 工作状态：归属 Main 的根 Agent 及其层级树、待处理通知与提交结果，以及当前的汇总任务范围。任何通过身份校验的外部 Main Session——无论是 Codex、Claude Code、Pi、DSH 还是 Google Antigravity——都会直接接管这份共享状态，因此默认的 `subagents` `status` 与 `tasks` 视图会直接列出已有成员，而非从空白状态重新开始。接续操作会向 `.graphtraj/runner/main-sessions/continuity.jsonl` 追加一条关联记录，同时保持原有的 Session 记录、成员身份与父子关系不变。原生子 Agent、GraphTraj 任务成员与完结检查器绝不会成为 Main。

Main 在各宿主的原生入口处接管控制权：

| 宿主 | 接管控制权的时机 |
| --- | --- |
| Codex | `SessionStart`（启动、恢复或清空会话） |
| Pi | `session_start`（启动、新建或恢复会话） |
| DSH | `agent/created` |
| Claude Code | 每个宿主进程内的首次控制调用 |
| Google Antigravity | 每个宿主进程内的首次控制调用 |

上下文压缩（compaction）、Pi 的 `reload` 以及 `fork` 均不算入口事件，只读查询也绝不会抢占控制权。一旦另一个 Main 接续了该项目，先前的 Session 仍可读取状态，但其控制调用会以 `main-continued` 报错并指明当前活跃的 Main。若要在原宿主中重新夺回控制权，请通过其原生入口新建或恢复会话；Claude Code 与 Antigravity 需重新启动一个新的宿主进程。

成员事件与提交结果按各宿主机制路由至当前活跃的 Main：

- **Codex**：直接以宿主事件形式接收。
- **Claude Code、Pi 与 DSH**：从项目的持久化通知队列读取；宿主进程运行期间由宿主集成将每条通知注入 Main Session，仅在成功投递后才确认消费（acknowledge）。
- **Google Antigravity**：从同一持久化队列读取。一旦托管 Sidecar 或对话内的一次性握手将 `agentapi` 移交给宿主，宿主便会在所服务的对话空闲时通过 `agentapi send-message` 推送通知；否则通知会随下一次工具调用结果一并带回。

具体细节请查阅各宿主专页。

## 完成检查静默延迟

对于所有 Main 宿主（Codex、Claude Code、Google Antigravity、DSH 与 Pi），完成检查会等 Main 在回合结束后保持一段时间的静默再执行，避免连续对话时反复启动又被打断的付费检查。延迟时长在项目的 `.graphtraj/config.yml` 中配置：

```yaml
main_finalize:
  quiet_seconds: 600   # 省略时的默认值；0 表示在回合结束当下立即检查
```

`quiet_seconds` 为非负秒数；负数、布尔值或非数值在加载项目配置时即报配置错误。延迟大于 0 时：

- `Stop` 钩子从不等待。Main 已暂停、项目没有本地 Task、或当前回合结束已被仍有效的 `completed` / `waiting` 结论覆盖时，当下处理；其余回合结束为该 Main Session 记录一项待检（之后的回合结束会替换它）后立即返回。
- 出现新的 Main 回合（你的输入、已投递的通知或工具调用）、Main 被暂停、另一个 Main Session 接续项目、Main 的宿主进程退出，或 Codex、Claude Code 报告 `SessionEnd` 时，待检被丢弃，不启动 checker，也不发出模型请求。Antigravity 没有会话结束钩子，因此只有宿主进程退出才会结束它。
- 静默期满后，由一个独立后台进程再次确认上述条件并执行一次检查（先看直属子 Agent 的待处理请求与未决结果）。检查记录照常写入 `checks/*/execution.yml`；每项待检的结局在 `.graphtraj/runner/main-sessions/` 下该 Main 绑定旁的 `quiet.jsonl` 中各记一行。
- 只有 `actionable` 会唤醒 Main：它作为 `completion-check` 通知经宿主的空闲通道送达（Codex 为其自身线程上的宿主事件；Claude Code 插件或 Antigravity 宿主则从通知队列推送进空闲对话）。`completed`、`waiting` 与错误只做记录。
- 没有任何运行中的宿主为其登记插件通知推送的 Claude Code Main，以及运行中的宿主尚未持有 `agentapi` 的 Antigravity Main，之后无法被唤醒，因此其 `Stop` 钩子改为当下立即检查，与 `quiet_seconds: 0` 完全一致。已登记的推送在其宿主进程运行期间一直有效，与上次轮询相隔多久无关。

DSH 与 Pi Main 在各自进程内遵循同样的延迟，不写待检文件，也不另起等待进程：

- DSH 的 `agent/turn-stopping` 与 Pi 的 `agent_before_settle` 从不等待。Main 已暂停或项目没有本地 Task 时当下处理；其余回合结束为该 Main 启动一个静默计时器（之后的回合结束会重新计时），本回合随即结束。
- Main 再次运行（你的输入、送达的通知或工具调用）、DSH 销毁该 Session 或卸载插件、Pi 关闭或开始另一个 Session 时，计时器被丢弃，不启动任何 checker。
- 计时结束且 Main 仍空闲时执行一次检查：Main 已暂停或另一个 Main Session 已接续项目时跳过；先看直属子 Agent 的待处理请求与未决结果，否则照回合结束时的方式启动原生 checker。`completed`、`waiting` 与错误只出现在 DSH 日志或 Pi 通知中。`actionable` 唤醒空闲的 Main：DSH 以 `completion-check` 转递消息进入其下一回合，Pi 以开启回合的 `graphtraj:remaining-work` 消息送达。
- DSH 与 Pi 不记录可复用的完成边界，因此每次计时结束都会重新检查。

静默延迟目前仅在自动化测试中以替身宿主验证过。
