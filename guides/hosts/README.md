# Main hosts

GraphTraj Main is the main Agent you talk to: the single central dispatcher for
a project. It runs inside a host you launch yourself; GraphTraj never starts or
resumes a Main host process.

| Host | Guide |
| --- | --- |
| Codex | [codex.md](codex.md) |
| Claude Code | [claude-code.md](claude-code.md) |
| Google Antigravity | [antigravity.md](antigravity.md) |
| Pi | [pi.md](pi.md) |
| DSH | [dsh.md](dsh.md) |

Examples on these pages use the `python` from your GraphTraj installation—for a
uv tool install, `"$(uv tool dir)/graphtraj/bin/python"`. Child Agents do not
have to use the Main host's Runtime; see [Child Runtimes](../runtimes.md).

CLI or MCP access alone will not wire background events or completion hooks into
an active conversation; those require the host integration described on each
page. See also
[completion checking](../../manuals/task-delivery/guide.md#main-completion-checking)
and [recovery](../../manuals/task-delivery/references/recovery.md).

## Probe installed Runtimes and host integration

To check which Runtimes are installed on this machine, inspect a project's
existing host/hook/MCP files (including stale interpreter paths), and print
exact initialization commands for the current GraphTraj installation, run:

```bash
graphtraj runtimes --project /path/to/project
```

Omit `--project` to probe the current working directory; the command works even
before `graphtraj setup`. Inside a connected host, the read-only `tasks` MCP
feature `project_runtimes` returns the same structured result (its optional
`project` argument stays within the server working directory). The probe is
strictly read-only: it writes no files, starts no Runtime sessions, makes no
network calls, and never reads credential contents.

## Continuing Main from any Runtime

A project keeps one Main working state: its Main-owned root Agents and
hierarchy, pending notices and results, and the current summary scope. Any
verified external Main Session—Codex, Claude Code, Pi, DSH or Google
Antigravity—picks up that shared state, so default `subagents` status and
`tasks` views list existing members rather than starting empty. Continuing
writes a new association record to
`.graphtraj/runner/main-sessions/continuity.jsonl` while leaving original
Sessions, member identities and parent links untouched. Native subagents,
GraphTraj members and completion checkers never become Main.

A Main takes control at its native entry:

| Host | Takes control at |
| --- | --- |
| Codex | `SessionStart` (startup, resume or clear) |
| Pi | `session_start` (startup, new or resume) |
| DSH | `agent/created` |
| Claude Code | the first control call of each host process |
| Google Antigravity | the first control call of each host process |

Compaction, Pi `reload` and `fork` are not entries, and reads never take
control. Once another Main continues the project, the earlier Session can still
read status, while control calls fail with `main-continued` naming the active
Main. To reclaim Main in that host, start or resume a session through its
native entry; Claude Code and Antigravity require launching a new host process.

Member events and results route to the active Main according to the host:

- **Codex** receives them directly as host events.
- **Claude Code, Pi and DSH** read them from the project's durable notice
  queue; the host integration delivers each notice into the Main Session while
  the host process is running and acknowledges it only afterward.
- **Google Antigravity** reads them from the same durable queue. The host
  pushes them into the served conversation with `agentapi send-message` while
  that conversation is idle, once a managed Sidecar or a one-time handshake
  in the conversation has handed it `agentapi`. Otherwise they arrive with its
  next tool result.

See each host page for details.
