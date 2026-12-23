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

## One-command host setup

You can initialize a project and wire any supported Main host in one command
with `graphtraj setup --yes --host <host>` (repeatable; `--host auto` detects
the active host environment). Even without `--host`, setup materializes the
delivered method guides under `.agents/manuals/` and the single entry Skill at
`.agents/skills/graphtraj/SKILL.md`, maintains root `.gitignore` entries for
those paths and local host files, and refreshes unmodified GraphTraj-managed
copies automatically on `setup` and at Main MCP host startup while preserving
user edits. Setup also optionally initializes Git (`--init-git`), scaffolds
roles (`--role`), writes starter `AGENTS.md`, configures GitHub backup
(`--backup-repo`), aligns `dev` (`--sync-dev`), and runs `graphtraj doctor`.
Use `graphtraj uninstall --project <dir>` (`--yes` to apply) to remove
unmodified GraphTraj-managed manuals, entry Skills, and host files cleanly.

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

## Completion check quiet delay

For every Main host (Codex, Claude Code, Google Antigravity, DSH and Pi), the
completion check waits until Main has stayed quiet for a while after its turn
ends, so continuing a conversation does not start and then interrupt paid
checks. The delay is set
in the project's `.graphtraj/config.yml`:

```yaml
main_finalize:
  quiet_seconds: 600   # the default when omitted; 0 checks at the turn end itself
```

`quiet_seconds` is a non-negative number of seconds; a negative, boolean or
non-numeric value is a configuration error when the project loads. With a
positive delay:

- The `Stop` hook never waits. A paused Main, a project without local Tasks
  and a turn end that a still-valid `completed` or `waiting` result covers are
  handled at once. Any other turn end records one pending check for
  that Main Session (a later turn end replaces it) and the hook returns.
- The pending check is dropped, with no checker and no model request, when a
  new Main turn starts (your input, a delivered notice or tool work), Main is
  paused, another Main Session continues the project, the Main's host process
  exits, or Codex or Claude Code reports `SessionEnd`. Antigravity has no
  session-end hook, so there only the host process exit ends it.
- After the full quiet period, a detached process confirms the same
  conditions again and runs one check, pending child requests and undecided
  results first. Its record goes to `checks/*/execution.yml` as usual, and
  every pending check's outcome is one line in `quiet.jsonl` beside the Main
  binding under `.graphtraj/runner/main-sessions/`.
- Only `actionable` wakes Main: it is delivered as a `completion-check`
  notice through the host's idle channel (a host event on Codex's own
  thread; the notice queue that the Claude Code plugin or the Antigravity
  host pushes into the idle conversation). `completed`, `waiting` and errors
  are recorded only. Consecutive identical pre-filter wakeups (pending direct
  child requests or undecided submissions with unchanged user input and
  Worldline state) are capped at two wakeups and reset automatically whenever
  new user input, Worldline progress or request/submission changes arrive.
- A Claude Code Main for which no running host has registered the plugin's
  notice push, and an Antigravity Main whose running host does not yet hold
  `agentapi`, cannot be woken later, so their `Stop` hook checks at once
  instead, exactly as with `quiet_seconds: 0`. A registered push counts for as
  long as its host process runs, however long ago it last polled.

A DSH or Pi Main follows the same delay inside its own process, without a
pending-check file or a separate waiting process:

- DSH `agent/turn-stopping` and Pi `agent_before_settle` never wait. A paused
  Main or a project without local Tasks is handled at once; any other turn end
  starts one quiet timer for that Main (a later turn end restarts it) and the
  turn ends.
- The timer is dropped, with no checker, when Main runs again (your input, a
  delivered notice or tool work), when DSH disposes the Session or unloads the
  plugin, or when Pi shuts down or starts another Session.
- When the timer ends with Main still idle, the check runs once: it is skipped
  if Main was paused or another Main Session continues the project, pending
  child requests and undecided results come first, and otherwise the native
  checker runs as at the turn end. `completed`, `waiting` and errors appear
  only in the DSH log or as a Pi notification. `actionable` wakes the idle
  Main: DSH receives it as a `completion-check` relay into its next turn, Pi
  as a `graphtraj:remaining-work` message that starts a turn.
- DSH and Pi record no reusable completion boundary, so every timer that runs
  out checks again.

The quiet delay has been exercised only with stand-in hosts in automated tests
so far.
