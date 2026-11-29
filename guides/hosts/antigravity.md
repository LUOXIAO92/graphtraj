# Google Antigravity as Main

**Status.** Accepted in real sessions of the Antigravity CLI (`agy`) on macOS
and used in production there. The Antigravity 2.0 desktop app and the
Antigravity IDE use the same workspace plugin files, though neither has been
tried on a real host; Windows has not been tried either. See Graftling's
[Antigravity note](https://github.com/LUOXIAO92/graftling/blob/main/docs/install/antigravity.md#plugin-contract)
for the underlying plugin contract.

See [Main hosts](README.md#continuing-main-from-any-runtime) for rules shared
across all hosts.

## Antigravity is a Main host only

GraphTraj never launches Antigravity—not as a child, not headlessly, and not
through `agy -p`, ACP, `agentapi` or its SDK. Any `roles.yml` role, inline role
or Runtime connection naming `antigravity` (in any letter case) is rejected
before anything is created or started, and `subagents` `create` and `models`
reject it with `unsupported-runtime`. Each message states that Antigravity is
supported only as an interactive Main host; no setting overrides this.

## Configure

Preview (or write with `--write`) the workspace plugin from your GraphTraj
installation (the installed `graftling` must provide `graftling.antigravity`):

```bash
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project --write
```

Without `--write` nothing is written. With `--write` it writes:

- `.agents/plugins/graphtraj/plugin.json` (`name` `graphtraj`);
- `.agents/plugins/graphtraj/mcp_config.json`: the stdio `graphtraj` server
  serving `subagents` and `tasks` (both eager), launched in the project
  directory via this Python with
  `-P -m graphtraj.runtimes.antigravity.host serve --config <host configuration>`;
- `.agents/plugins/graphtraj/hooks.json`: the hook group `graphtraj` with
  `SessionStart`, `PreToolUse`, `PostToolUse` and `Stop`, each running
  `python -P -m graftling.antigravity.hook --config <host configuration>
  --plugin graphtraj --server graphtraj --tool subagents --tool tasks <event>`;
- `.graphtraj/antigravity-host/config.json`: the host configuration, containing
  only `root`, `cwd` and `channel_file`.

Re-running `--write` updates only these values and leaves everything else
intact—other servers, other hook groups, other keys at any depth, and your
`root` and `channel_file`. If an existing file fails to parse or does not hold
a JSON object, the command aborts with an error naming that file before
writing anything. Re-run `--write` after moving the project or reinstalling.

## Start it

Open the project in Antigravity yourself (for the CLI, start `agy` in the
project directory), trust the workspace, and make sure the `graphtraj` plugin
is enabled. The model sees `mcp_graphtraj_graphtraj_subagents` and
`mcp_graphtraj_graphtraj_tasks`, or invokes them through Antigravity's
`call_mcp_tool` with `ServerName` `graphtraj_graphtraj`.

Each call is served only for the top-level conversation whose `PreToolUse`
hook prepared that exact call, and hooks are accepted only from the
Antigravity process that started the server—never from a model's tool call
(`run_command`) or a child Agent. Because `agy` gives native subagents
(`invoke_subagent`, `/swarm`) no parent marker, the same hook input and the
same `agy` process, the host binds strictly to the first conversation in its
`agy` session whose `SessionStart` or `PreToolUse` reaches it with your prompt
(`PreToolUse` counts because `agy` can run `SessionStart` before the host is
listening). Every other conversation in that session is denied at `PreToolUse`
and never becomes Main—including a second conversation of your own, so exit
`agy` and start it again for a new session.

That conversation runs as a Main Session under Runtime `antigravity`. Its
first control call in the host process takes control; once another Main
continues the project, control calls here fail with `main-continued` until
Antigravity starts the host again.

## Notices and approvals

Member ends and requests arrive through `subagents` `wait` and `status`;
anything neither has shown yet arrives once on the next `subagents` or `tasks`
result under `main_notices`. No sidecar runs, and nothing injects messages into
an idle conversation.

Operations requiring review (budget recovery, role changes, retirement or
replacement across owners, and saving Runtime connections) prompt you through
MCP elicitation in Antigravity, and apply only if you accept. A client that
did not declare elicitation gets `native-approval-unavailable` and makes no
changes. There is no completion check for an Antigravity Main.

## Stop and refusals

When Antigravity closes the server's input or stops it with SIGINT or SIGTERM,
the host shuts down what it runs within 10 seconds and logs
`subagents host stopped: Antigravity ended the session (signal).` At startup,
the host strips Antigravity's `ANTIGRAVITY_*` environment variables so nothing
it launches inherits them.

If the host refuses to start, it still replies to every call with the refusal
reason and writes that reason to `.graphtraj/antigravity-host/host.log`. This
occurs when started under a child Agent, without a live parent, outside the
configured `cwd`, with an unreadable configuration, or while another GraphTraj
Antigravity host already serves the project (`host-busy`).

## Troubleshooting

- **`authority-denied` on every call.** No hook prepared the call. Before any
  hook has reached the host, the error mentions workspace trust and the
  plugin: trust the workspace and enable `graphtraj`. Note that the message
  cites Graftling's default log location; this host's log is
  `.graphtraj/antigravity-host/host.log`.
- **A second conversation is denied.** Only the first conversation of an `agy`
  session can act as Main. Exit `agy` and start it again.
- **`main-continued`.** Another host continued Main. Start Antigravity again to
  reclaim control.
