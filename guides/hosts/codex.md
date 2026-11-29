# Codex as Main

An interactive `codex` session becomes GraphTraj Main when it has the
`graphtraj` MCP server, which serves `subagents` and `tasks`. Rules shared by
every host are in [Main hosts](README.md#continuing-main-from-any-runtime).

## Configure

Register `graphtraj-mcp` as a stdio server with the project root as its working
directory, in your `config.toml` or the trusted project's `.codex/config.toml`:

```toml
[mcp_servers.graphtraj]
command = "graphtraj-mcp"
args = []
cwd = "/absolute/path/to/your-project"
```

`graphtraj-mcp` comes from the GraphTraj installation; use its full path if
that installation's `bin` is not on Codex's `PATH`. Use Codex's normal
configuration and trust controls, and open or reload the session as Codex
requires.

## Start it

Start an interactive `codex` from the project. A Codex Main takes control at
`SessionStart` (startup, resume or clear).

A Codex Main's host events go through `codex app-server proxy` to Codex's
shared background server for its `CODEX_HOME`, so they reach only a Session that
runs on that server. Do not start the Main with options that make Codex run the
Session without the shared background server, such as `-c`, `--enable`,
`--disable`, `--search`, `--oss` or `--no-daemon`; Codex then prints
"Running without the shared background server" at startup.

`codex exec` runs one turn and exits, so as Main it is only for unattended
tests: it receives no pushes, neither root Agent ends nor member requests, and
you check them yourself with `subagents` `status` and `requests`.

## Notices

Members' ends, requests and results reach a Codex Main as host events during
its turn. When a push fails, the Agent's `status` shows
`last_result.notification` (for example `unavailable`) and
`last_result.notification_error`, the failure's `code` and `message`. A Session
the shared server does not hold gives `thread not found`: start the Main
without the options above.

## Completion checking

`graphtraj bind-finalize --summary-issue <reference>`, run for the current
Main, prints `SessionStart`, `Stop` and `SessionEnd` hook material that runs
`python -m graphtraj.runtimes.codex.stop_hook`. Review it and adopt it through
Codex's own hook configuration and trust; GraphTraj installs and trusts nothing
itself. For an already-running Codex Main, a trusted `Stop` can establish a
missing association without a restart. Details are in
[Main completion checking](../../manuals/task-delivery/guide.md#main-completion-checking).

## Troubleshooting

- **No `graphtraj` tools.** Check that the MCP entry is in the user or trusted
  project configuration and that `graphtraj-mcp` can be found.
- **Notices never arrive.** Check `last_result.notification_error` in
  `subagents` `status`; `thread not found` means the Main is not on the shared
  background server.
- **`main-continued`.** Another host continued Main. Resume or start `codex`
  again to take control back.
