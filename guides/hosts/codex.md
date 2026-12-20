# Codex as Main

An interactive `codex` session becomes GraphTraj Main when configured with the
`graphtraj` MCP server, which provides `subagents` and `tasks`. See
[Main hosts](README.md#continuing-main-from-any-runtime) for rules shared across
all hosts.

## Configure

To wire Codex automatically during project setup, run:

```bash
graphtraj setup --yes --host codex
```

This merges `[mcp_servers.graphtraj]` (using the active `graphtraj-mcp`
absolute path) into `.codex/config.toml`, merges `SessionStart`, `Stop`, and
`SessionEnd` hooks for `python -m graphtraj.runtimes.codex.stop_hook` into
`.codex/hooks.json`, copies the entry Skill to
`.agents/skills/graphtraj/SKILL.md`, and adds those local files to the root
`.gitignore` while preserving any other Codex settings or user hooks.
`graphtraj uninstall --project <dir>` (`--yes` to apply) removes GraphTraj's
project `.codex/config.toml` and `.codex/hooks.json` entries (deleting either
file only when empty) and `.agents/skills/graphtraj/`, never touching
`~/.codex/`.

To configure manually instead, register `graphtraj-mcp` as a stdio server with
`cwd` set to the project root, either in your `config.toml` or in the trusted
project's `.codex/config.toml`:

```toml
[mcp_servers.graphtraj]
command = "graphtraj-mcp"
args = []
cwd = "/absolute/path/to/your-project"
```

`graphtraj-mcp` lives in your GraphTraj installation's `bin` directory; use its
full path if that directory is not on Codex's `PATH`. Apply Codex's normal
configuration and trust controls, then open or reload the session.

## Start it

Launch an interactive `codex` session from the project directory. It takes
control as Main on `SessionStart` (startup, resume or clear).

Host events for a Codex Main travel through `codex app-server proxy` to the
shared background server for that `CODEX_HOME`, so events reach only Sessions
running on that server. Avoid options that bypass the shared background server
(`-c`, `--enable`, `--disable`, `--search`, `--oss` or `--no-daemon`); when
bypassed, Codex prints "Running without the shared background server" at
startup.

`codex exec` runs one turn and exits, making it suitable only for unattended
tests when used as Main. It receives no pushes—neither root Agent ends nor
member requests—so you must poll them with `subagents` `status` and `requests`.

## Notices

When members end, send requests or return results, the Codex Main receives them
as host events during its turn. If a push fails, the Agent's `status` reports
`last_result.notification` (for example `unavailable`) along with
`last_result.notification_error` (`code` and `message`). A `thread not found`
error means the Session is not on the shared background server—restart Main
without the options listed above.

## Completion checking

Running `graphtraj bind-finalize --summary-issue <reference>` for the active
Main prints `SessionStart`, `Stop` and `SessionEnd` hook definitions pointing to
`python -m graphtraj.runtimes.codex.stop_hook`. Review the output and adopt it
through Codex's own hook configuration and trust settings; GraphTraj does not
install or trust hooks automatically. On an already-running Codex Main, firing
a trusted `Stop` hook can establish a missing association without a restart.
See [Main completion checking](../../manuals/task-delivery/guide.md#main-completion-checking)
for details.

By default the check runs only after Main has stayed quiet for 600 seconds
after its turn ends, and an `actionable` result then starts a new turn on the
same thread; see the
[completion check quiet delay](README.md#completion-check-quiet-delay).

## Troubleshooting

- **No `graphtraj` tools.** Verify that the MCP entry is in your user or
  trusted project configuration and that `graphtraj-mcp` is reachable.
- **Notices never arrive.** Inspect `last_result.notification_error` in
  `subagents` `status`; `thread not found` means Main is not running on the
  shared background server.
- **`main-continued`.** Another host continued Main. Resume or start `codex`
  again to reclaim control.
