# Google Antigravity as Main

**Status.** Accepted in real sessions of the Antigravity CLI (`agy`) on macOS
and used in production there. The Antigravity 2.0 desktop app and the
Antigravity IDE use the same workspace plugin files, but have not been tried on
a real host. Windows has not been tried. Graftling's
[Antigravity note](https://github.com/LUOXIAO92/graftling/blob/main/docs/install/antigravity.md#plugin-contract)
describes the plugin contract the host relies on.

Rules shared by every host are in
[Main hosts](README.md#continuing-main-from-any-runtime).

## Antigravity is a Main host only

GraphTraj never starts Antigravity: not as a child, not headless, not through
`agy -p`, ACP, `agentapi` or its SDK. A `roles.yml` role, an inline role or a
Runtime connection naming `antigravity` (in any letter case) is refused before
anything is created or started, and `subagents` `create` and `models` refuse it
with `unsupported-runtime`. Each message says Antigravity is supported only as
an interactive Main host. Nothing turns this on.

## Configure

Print, or with `--write` write, the plugin from the GraphTraj installation
(the installed graftling must include `graftling.antigravity`):

```bash
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project --write
```

Without `--write` nothing is written. With `--write` it writes:

- `.agents/plugins/graphtraj/plugin.json` (`name` `graphtraj`);
- `.agents/plugins/graphtraj/mcp_config.json`: the stdio server `graphtraj`
  serving `subagents` and `tasks`, both eager, started as this Python with
  `-P -m graphtraj.runtimes.antigravity.host serve --config <host configuration>`
  in the project directory;
- `.agents/plugins/graphtraj/hooks.json`: the hook group `graphtraj` with
  `SessionStart`, `PreToolUse`, `PostToolUse` and `Stop`, each running
  `python -P -m graftling.antigravity.hook --config <host configuration>
  --plugin graphtraj --server graphtraj --tool subagents --tool tasks <event>`;
- `.graphtraj/antigravity-host/config.json`: the host configuration, exactly
  `root`, `cwd` and `channel_file`.

A re-run updates only these values and keeps everything else: other servers,
other hook groups, other keys at any depth, and your `root` and `channel_file`.
An existing file that does not parse or hold an object stops it naming the
file, and nothing is written. Run it again after moving the project or
reinstalling.

## Start it

Open the project in Antigravity yourself (for the CLI, start `agy` in the
project directory), trust the workspace and make sure the plugin `graphtraj` is
enabled. The model sees `mcp_graphtraj_graphtraj_subagents` and
`mcp_graphtraj_graphtraj_tasks`, or calls them through Antigravity's
`call_mcp_tool` with `ServerName` `graphtraj_graphtraj`.

Each call is served only for the top-level conversation whose `PreToolUse`
hook prepared that exact call, and a hook is accepted only from the Antigravity
process that started the server, not from a model's tool call (`run_command`)
or a child Agent. The host serves only the first conversation of its agy
session: the first whose `SessionStart` or `PreToolUse` reached it with your
prompt. A `PreToolUse` counts too because agy can run `SessionStart` before the
host listens. agy gives a native subagent (`invoke_subagent`, `/swarm`) no
parent marker, the same hook input and the same agy process, so every other
conversation is denied at `PreToolUse` and never becomes Main. That includes a
second conversation of your own in the same agy session: exit agy and start it
again.

The conversation is a Main Session with Runtime `antigravity`. Its first
control call in this host process takes control; after another Main continues
the project, its control calls fail with `main-continued` until Antigravity
starts the host again.

## Notices and approvals

Members' ends and requests come with `subagents` `wait` and `status`, and what
neither showed comes once with the next `subagents` or `tasks` result as
`main_notices`. No sidecar runs and nothing sends a message into an idle
conversation.

A reviewed change (budget recovery, role change, retirement or replacement
across owners, Runtime connection save) asks you through MCP elicitation in
Antigravity, and only your accept applies it; a client that did not declare
elicitation gets `native-approval-unavailable` and nothing is applied. There is
no completion check for an Antigravity Main.

## Stop and refusals

When Antigravity closes the server's input or ends it with SIGINT or SIGTERM,
the host stops what it runs within 10 seconds and logs
`subagents host stopped: Antigravity ended the session (signal).` The host
removes Antigravity's own `ANTIGRAVITY_*` variables from its environment when
it starts, so nothing it starts inherits one.

A refused start still answers every call with its reason, also written to
`.graphtraj/antigravity-host/host.log`: a server started under a child Agent,
without a live parent, outside the configured `cwd`, with an unreadable
configuration, or while another GraphTraj Antigravity host serves the project
(`host-busy`).

## Troubleshooting

- **`authority-denied` on every call.** No hook prepared the call. Before any
  hook reached the host, the message names workspace trust and the plugin:
  trust the workspace and enable the plugin `graphtraj`. The message names
  graftling's default log location; this host's log is
  `.graphtraj/antigravity-host/host.log`.
- **A second conversation is denied.** Only the first conversation of an agy
  session is Main. Exit agy and start it again.
- **`main-continued`.** Another host continued Main. Start Antigravity again to
  take control back.
