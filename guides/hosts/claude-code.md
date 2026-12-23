# Claude Code as Main

The Claude Code host exposes both `subagents` and `tasks` from one project MCP
server, giving Claude Code the same Agent visibility, cross-Runtime control,
Task member access and Main authority as a Codex Main. A Claude Code plugin
attaches the native Session to each call. See
[Main hosts](README.md#continuing-main-from-any-runtime) for rules shared across
all hosts.

## Configure

Commit the project's initial documents and configuration on the main branch
before `graphtraj setup`. Main-branch commits made after setup are not in the
`dev` Integration Worktree that Agents start from until you fast-forward or
merge them, for example `git -C <dev worktree> merge --ff-only main`;
`graphtraj doctor` warns while the main branch has commits `dev` does not
contain.

Check the installed version with `graphtraj --version`. You can wire Claude
Code during one-command project setup (`graphtraj setup --yes --host claude`,
which also updates the root `.gitignore`), or preview/write the host files
directly:

```bash
graphtraj claude-host --project /path/to/project --write
```

Without `--claude`, the command records every Claude Code executable it finds
on this machine: the CLI (`claude` on `PATH` and `~/.local/bin/claude`) and, on
macOS, the Claude Desktop App's own Claude Code binary in each slot under
`~/Library/Application Support/Claude/claude-code-fixed/`. If none is found it
stops and asks for `--claude`. Pass `--claude <path>` once or several times to
name the executables yourself. The host accepts any recorded executable as its
direct parent, and a Desktop App binary also after an App update moves it to
another slot of the same `claude-code-fixed` directory; `graphtraj runtimes`
reports such a binding as current and names the slot now in use. If no
recorded executable remains and no such slot exists, it reports the binding as
stale with a warning; re-run the command. The module entry
`python -m graphtraj.runtimes.claude.host configuration` remains available with
the same options.

It produces:

- `.graphtraj/claude-host/config.json`: host configuration recording, in
  `claude`, the Claude Code executable (one path) or executables (a list) that
  may launch the host directly;
- `.mcp.json`: one `graphtraj` server serving both tools, which Claude Code
  shows as `mcp__graphtraj__subagents` and `mcp__graphtraj__tasks`. With `--write` it
  removes an older `agents` server entry that starts this host and keeps any other `agents` entry;
- `.claude/settings.local.json` `env`: `GRAFTLING_CLAUDE_HOST_PYTHON` and
  `GRAFTLING_CLAUDE_HOST_CONFIG`;
- the plugin `.claude/skills/graphtraj-claude-host/`, which Claude Code loads
  at session start: `.claude-plugin/plugin.json`, `hooks/hooks.json`
  (`{"modules": ["./host_context.mjs"]}`) and `hooks/host_context.mjs`;
- the entry Skill `.claude/skills/graphtraj/SKILL.md`, copied from your
  GraphTraj installation so it matches the installed version.

These files hold absolute paths of this machine or local host bindings. Add
them to `.gitignore` rather than committing them to a shared repository:

```gitignore
.mcp.json
.claude/settings.local.json
.claude/skills/graphtraj-claude-host/
.claude/skills/graphtraj/
.graphtraj/claude-host/
```

After writing the configuration, restart the Claude Code CLI process, or quit
and reopen the Claude Desktop App. A new session tab in a running Claude Code
does not load the new `.mcp.json` or plugin hooks.

Re-running the command on an already-configured project updates only the fields
it owns: `command` and `args` on the `graphtraj` server, those two `env`
entries, `cwd` and `claude` in the host configuration, and the plugin files.
Everything else is preserved—other keys on the `graphtraj` server (such as
`env`), other MCP servers, and existing `root` and `channel_file` paths in
`config.json`. If the project directory moved, any `root` or `channel_file`
inside the old directory is rebased to the same relative location under the new
one. If an existing JSON file fails to parse or does not hold a JSON object,
the command aborts with an error naming that file before writing anything.
Extra keys you add by hand to `config.json` also stay, though the host accepts
only `root`, `cwd`, `claude` and `channel_file` and refuses to start if any
other key is present. Re-run the command whenever you move the project or
reinstall GraphTraj.

Validate the plugin with `claude plugin validate .claude/skills/graphtraj-claude-host`,
or load it for a temporary session with `claude --plugin-dir <dir>`. Adoption
is decided by Claude Code's own project MCP approval and trust prompts;
GraphTraj trusts nothing automatically.

To remove the Claude Code integration that `graphtraj claude-host --write` installed
for a project, preview and apply `graphtraj uninstall`:

```bash
graphtraj uninstall --project /path/to/project        # read-only preview
graphtraj uninstall --project /path/to/project --yes  # apply
```

This removes `.claude/skills/graphtraj-claude-host/` and the entry Skill
GraphTraj wrote at `.claude/skills/graphtraj/` (pruning empty parent
directories), strips `GRAFTLING_CLAUDE_HOST_PYTHON`,
`GRAFTLING_CLAUDE_HOST_CONFIG` and GraphTraj's `Stop` completion-check hook
from `.claude/settings.local.json`, and removes GraphTraj's `mcpServers.graphtraj`
(and legacy `mcpServers.agents` pointing at `graphtraj.runtimes.claude.host`)
from `.mcp.json`, deleting either JSON file only when no other user keys or
servers remain. It preserves `<project>/.graphtraj/`, refuses to run while a
host channel or Runner worker is active for the project, and never modifies
`~/.claude/settings.json` (which is only listed in `reminders` if it references
`graphtraj`).

## Start it

Start or resume Claude Code from the project directory. Because Claude Code
reads `.mcp.json` from its launch directory and ancestor directories, starting
it elsewhere loads that directory's servers instead of this project's
`graphtraj` server. Each Claude Code host process takes control as Main on its
first control call; if another Main continues the project, start a fresh
Claude Code process to reclaim control.

Inside a session, `/agents-context` shows the current Session, whether
`subagents` and `tasks` are registered, and whether notice push is available.

## Notices

Member notices for this Main are appended to a durable per-Session queue under
`.graphtraj/runner/main-sessions/inbox/`. The plugin injects them into an
active turn or idle Session via Claude Code's prompt submission and
acknowledges each notice only after delivery succeeds; until acknowledged,
notices are also attached to the next `subagents`/`tasks` tool result. When
prompt submission is unavailable, notices arrive only on that next tool call.
Any root Agents a Claude Code Main creates stop when its host exits.

While the plugin pushes notices, the completion check waits for Main to stay
quiet (600 seconds by default) and delivers an `actionable` result through this
same push; see the
[completion check quiet delay](README.md#completion-check-quiet-delay).
The plugin's `SessionEnd` hook drops a pending check when the Session ends.
Each one-shot forked completion checker removes its own forked native `.jsonl`
transcript on exit while leaving Main's transcript and GraphTraj `checks/`
evidence intact.
Known limit: on a Claude Code build without prompt submission the plugin
still registers its push, so the first delayed `actionable` result stays
queued until Main's next `subagents` or `tasks` result instead of waking the
idle Main.

## Troubleshooting

If started in a subdirectory or passed this project's `.mcp.json` explicitly
from elsewhere, the host connects but refuses to serve: it binds no control,
Agent or Main, and every `subagents` and `tasks` call returns
`host-unavailable: The subagents host did not start: Claude Code was started in <actual>, but this host is configured for <expected>. Start or resume Claude Code from <expected>.`

The host fails the same way—returning its specific reason—if another host is
already running for the project (`host-busy`, naming
`.graphtraj/claude-host/live/channel.json`), if launched under a bound child,
if not started directly by one of the configured Claude Code executables, or if
the configuration file cannot be read. A parent mismatch names the parent's
executable, the allowed ones and how to change them; re-run
`graphtraj claude-host --write`, adding `--claude <path>` when needed. Each refusal is also written to
`.graphtraj/claude-host/host.log` as a timestamped JSON line (search for
`did not start`) and surfaced in the plugin's context errors while the host
runs. When Claude Code ends the session (SIGINT), the log records one
`subagents host stopped: Claude Code ended the session (SIGINT).` line. Resolve
the cause and restart Claude Code from the project directory.

`host.log` records only calls that reach the host. Claude Code checks each tool
call with the plugin first (`tool.check`); a call refused at that stage never
reaches the MCP Host, so `.graphtraj/claude-host/host.log` has no line for it.
Read the tool error shown in the Claude Code session and check the plugin's
state with `/plugin`. If the `graphtraj` tools or the plugin are missing
altogether, confirm that Claude Code was restarted after the configuration was
written.
