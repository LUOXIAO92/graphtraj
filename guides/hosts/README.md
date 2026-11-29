# Main hosts

GraphTraj Main is the main Agent you talk to: the one central dispatcher of a
project. It runs in a host you start yourself. GraphTraj never starts or
resumes a Main host process.

| Host | Guide |
| --- | --- |
| Codex | [codex.md](codex.md) |
| Claude Code | [claude-code.md](claude-code.md) |
| Google Antigravity | [antigravity.md](antigravity.md) |
| Pi | [pi.md](pi.md) |
| DSH | [dsh.md](dsh.md) |

Commands on these pages use the Python of the GraphTraj installation, for a uv
tool install `"$(uv tool dir)/graphtraj/bin/python"`, written `python` below.
Child Agents can use other Runtimes than the Main's host; see
[Child Runtimes](../runtimes.md).

CLI or MCP access alone does not connect background events or completion hooks
to an existing conversation; those require the host integration each page
describes. See also [completion checking](../../manuals/task-delivery/guide.md#main-completion-checking)
and [recovery](../../manuals/task-delivery/references/recovery.md).

## Continuing Main from any Runtime

A project has one Main working state: the Main-owned root Agents and their
hierarchy, pending notices and results, and the current summary scope. Each
verified external Main Session, whether Codex, Claude Code, Pi, DSH or Google
Antigravity, continues that state, so default `subagents` status and `tasks`
views show the existing members rather than an empty list. Continuation is a
new associated record in `.graphtraj/runner/main-sessions/continuity.jsonl`;
original Sessions, member identities and parents stay unchanged. Native
subagents, GraphTraj members and completion checkers never become Main.

A Main takes control at its native entry:

| Host | Takes control at |
| --- | --- |
| Codex | `SessionStart` (startup, resume or clear) |
| Pi | `session_start` (startup, new or resume) |
| DSH | `agent/created` |
| Claude Code | the first control call of each host process |
| Google Antigravity | the first control call of each host process |

Compaction, Pi `reload` and `fork` are not entries. Reads never take control.
When another Main has continued the project, the earlier Session can still read
status, but its control calls fail with `main-continued` naming the current
Main. To continue Main there, start or resume it through its native entry; a
Claude Code or Antigravity Session needs a new host process.

Member events and results go to the current Main. A Codex Main receives them as
host events. A Claude Code, Pi or DSH Main finds them in the project's durable
notice queue, which its host integration delivers into the Main Session and
acknowledges only after delivery; delivery needs the Main's host process to be
running. An Antigravity Main receives them with its own tool calls. Each host
page says how.
