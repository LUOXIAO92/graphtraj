# Claude Code as Main

The Claude Code host serves both `subagents` and `tasks` from one project MCP
server, with the same Agent view and control as a Codex Main (every Runtime,
Task member Sessions) and Main authority for Task operations. A Claude Code
plugin supplies each call's native Session. Rules shared by every host are in
[Main hosts](README.md#continuing-main-from-any-runtime).

## Configure

Print, or with `--write` write, the adoption material from the GraphTraj
installation:

```bash
python -m graphtraj.runtimes.claude.host configuration --write \
  --project /path/to/project --claude "$(command -v claude)"
```

It produces:

- `.graphtraj/claude-host/config.json`: the host configuration naming the
  Claude CLI that must launch the host directly;
- `.mcp.json`: one `graphtraj` server serving both tools, which Claude Code
  shows as `mcp__graphtraj__subagents` and `mcp__graphtraj__tasks`. With `--write` it
  removes an older `agents` server entry that starts this host and keeps any other `agents` entry;
- `.claude/settings.local.json` `env`: `GRAFTLING_CLAUDE_HOST_PYTHON` and
  `GRAFTLING_CLAUDE_HOST_CONFIG`;
- the plugin `.claude/skills/graphtraj-claude-host/`, which Claude Code loads
  at session start: `.claude-plugin/plugin.json`, `hooks/hooks.json`
  (`{"modules": ["./host_context.mjs"]}`) and `hooks/host_context.mjs`.

Running it again on a configured project updates only what the command owns:
`command` and `args` of the `graphtraj` server, those two `env` entries, `cwd`
and `claude` in the host configuration, and the plugin files. Everything else
stays, including other keys of the `graphtraj` server such as `env`, other
servers, and `root` and `channel_file` in the host configuration. If the project
moved, a `root` or `channel_file` inside its old directory moves to the same
relative place in the new one. An existing JSON file that does not parse or does
not hold an object stops the command with an error naming the file, and nothing
is written. A key you add by hand to `config.json` also stays, but the host
accepts exactly `root`, `cwd`, `claude` and `channel_file` and refuses to start
with any other key. Run it again after moving the project or reinstalling.

Check the plugin with `claude plugin validate .claude/skills/graphtraj-claude-host`;
`claude --plugin-dir <dir>` loads it for a temporary session. Claude Code's own
project MCP approval and trust prompts decide adoption; GraphTraj trusts
nothing itself.

## Start it

Start or resume Claude Code from the project directory. Claude Code reads
`.mcp.json` from its start directory and the directories above it, so in an
unrelated directory it loads that directory's own servers, not this project's
`graphtraj`. A Claude Code Main takes control at the first control call of each
host process; to take control back after another Main continued the project,
start a new Claude Code process.

In a session, `/agents-context` shows the current Session, whether the
`subagents` and `tasks` entries are registered, and whether notice push is
available.

## Notices

Member notices for this Main are appended to a durable per-Session queue in
`.graphtraj/runner/main-sessions/inbox/`. The plugin submits them into the
Main's turn or idle Session through Claude Code's prompt submission and
acknowledges them only afterwards; until then they are also returned with the
next `subagents`/`tasks` result. Without prompt submission they arrive only
with that next result. Root Agents a Claude Code Main creates stop with its host.

## Troubleshooting

Started in a subdirectory, or given this project's `.mcp.json` explicitly, the
host connects but refuses: it binds no control, Agent or Main, and every
`subagents` and `tasks` call returns `host-unavailable: The subagents host did
not start: Claude Code was started in <actual>, but this host is configured for
<expected>. Start or resume Claude Code from <expected>.`

A host already running for the project (`host-busy`, naming
`.graphtraj/claude-host/live/channel.json`), a bound child, a host not launched
by the configured `claude`, or an unreadable configuration are refused the same
way with their own reason. The reason also goes to
`.graphtraj/claude-host/host.log` as one timestamped JSON line (search for
`did not start`) and, while that host runs, to the plugin's context failures.
When Claude Code ends the session (SIGINT) the log gets one
`subagents host stopped: Claude Code ended the session (SIGINT).` line. Fix the
cause, then start Claude Code again from the project.
