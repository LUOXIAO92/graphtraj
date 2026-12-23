# Google Antigravity as Main

**Status.** Accepted in real sessions of the Antigravity CLI (`agy`) on macOS
and used in production there. The Antigravity 2.0 desktop app and the
Antigravity IDE use the same workspace plugin files, though neither has been
tried on a real host; Windows has not been tried either. See Graftling's
[Antigravity note](https://github.com/LUOXIAO92/graftling/blob/main/docs/install/antigravity.md#plugin-contract)
for the underlying plugin contract.

See [Main hosts](README.md#continuing-main-from-any-runtime) for rules shared
across all hosts.

## What this host launches

As Main, GraphTraj never launches an Antigravity conversation: the only
`agentapi` command it runs is `send-message` to the conversation it already
serves (see [Notices](#notices-and-approvals)), and it never runs `agy -p` or
Antigravity's SDK. It also starts the official, unmodified `agy acp --stdio`
as the separate checker of the [completion check](#completion-checking).
Antigravity can also be a child Runtime: a Runner Task member or a
`subagents` `create` child with an `antigravity` role runs the official
`agy acp --stdio` through Graftling, as described in
[Antigravity children](../runtimes.md#antigravity-children). The Runtime
name is exact: `Antigravity` in another letter case names no Runtime.

## Configure

To wire Google Antigravity during one-command project setup—writing the
workspace plugin, copying the entry Skill to
`.agents/skills/graphtraj/SKILL.md`, and adding local files to the root
`.gitignore`—run:

```bash
graphtraj setup --yes --host antigravity          # add --no-sidecar to skip managed Sidecar
```

Or preview/write the workspace plugin directly from your GraphTraj installation
(the installed `graftling` must provide `graftling.antigravity`):

```bash
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project --write
```

Both accept `--gemini-config-dir <dir>` (Antigravity's user configuration
directory, default `~/.gemini/config`) and `--no-sidecar` (leave that
directory alone; see [How the host gets agentapi](#how-the-host-gets-agentapi)).

Without `--write` nothing is written. With `--write` it writes:

- `.agents/plugins/graphtraj/plugin.json` (`name` `graphtraj`);
- `.agents/plugins/graphtraj/mcp_config.json`: the stdio `graphtraj` server
  serving `subagents` and `tasks` (both eager), launched in the project
  directory via this Python with
  `-P -m graphtraj.runtimes.antigravity.host serve --config <host configuration>`;
  on POSIX it also writes an idempotent, deduplicated `env.PATH` preserving
  existing entries in order and appending any existing standard user or
  package-manager binary directories (`~/.local/bin`, `/opt/homebrew/bin`,
  `/opt/homebrew/sbin`, `/usr/local/bin`), while keeping any other custom `env`
  keys on re-run. When `serve` starts on POSIX it applies the same `PATH`
  normalization to its process environment (and `task_backup` also falls back to
  those standard POSIX directories if `gh` is absent from `PATH`), so tools such
  as `gh` and `agy` resolve even when Antigravity launches the host with a
  minimal `PATH`. **Verified so far:** this POSIX `PATH` normalization and `gh`
  fallback have been exercised in automated tests; real Antigravity end-to-end
  runs remain to be observed;
- `.agents/plugins/graphtraj/hooks.json`: the hook group `graphtraj` with
  `SessionStart`, `PreInvocation`, `PreToolUse` (timeout 60 seconds) and
  `PostToolUse`, each running
  `python -P -m graftling.antigravity.hook --config <host configuration> --plugin graphtraj --server graphtraj --tool subagents --tool tasks <event>`,
  and `Stop`, running the
  [completion check](#completion-checking)
  `python -P -m graphtraj.runtimes.antigravity.stop_hook --config <host
  configuration>` (timeout 600 seconds), which then hands the event to that
  same Graftling command;
- `.agents/plugins/graphtraj/register_agentapi.py` (not on Windows), a script
  that needs only the Python standard library; it is written with
  `--no-sidecar` too;
- `.graphtraj/antigravity-host/config.json`: the host configuration with
  `root`, `cwd` and `channel_file`, plus the optional `checker` you may add
  (see [Completion checking](#completion-checking));
- unless `--no-sidecar` is given (and not on Windows), the managed Sidecar in
  Antigravity's user configuration directory:
  `sidecars/graphtraj-<16 hex digits>/sidecar.json` with only `command`,
  `args` (this Python with `-P -m graphtraj.runtimes.antigravity.host sidecar
  --project <absolute project>`), `restart_policy` `on-failure` and
  `description`, and `config.json` merged with
  `"sidecars": {"graphtraj-<16 hex digits>": {"enabled": true}}`. The id is
  derived from the project's absolute path, so each project has its own.

Re-running `--write` updates only these values and leaves everything else
intact—other servers, other hook groups, other keys at any depth, your
`root` and `channel_file`, and every other setting and Sidecar in
Antigravity's `config.json`. If an existing file fails to parse or does not
hold a JSON object, the command aborts with an error naming that file before
writing anything. Re-run `--write` after moving the project or reinstalling.

To take the Sidecar back out:

```bash
python -m graphtraj.runtimes.antigravity.host uninstall --project /path/to/project
```

It removes this project's `sidecar.json`, its folder when nothing else is in
it, its `config.json` entry and the plugin's `register_agentapi.py`, and prints
the paths it removed or changed (`config.json` is edited) as a JSON list. Other settings and Sidecars, the rest of the
plugin and the host configuration stay. It takes the same
`--gemini-config-dir`; with `--no-sidecar` it removes only the script.

To remove both the workspace plugin (`.agents/plugins/graphtraj/` and empty
parent directories) and this project's managed Sidecar, desktop project index
entry and usage cache together—or to clean Sidecars left behind by deleted
projects—use `graphtraj uninstall`:

```bash
graphtraj uninstall --project /path/to/project        # read-only preview
graphtraj uninstall --project /path/to/project --yes  # apply (keeps .graphtraj/)
graphtraj uninstall --orphans --yes                   # clean Sidecars and index entries for deleted projects
graphtraj uninstall --global --yes                    # remove all graphtraj-* Sidecars and ~/.graphtraj/
```

Without `--yes` nothing is written. `--yes` refuses to run while a GraphTraj
host channel or Runner worker is active for the target project (or any indexed
project under `--global`), leaves `<project>/.graphtraj/` and Antigravity's
other settings and non-`graphtraj-*` Sidecars untouched, and never modifies
`~/.gemini/antigravity-cli/`. Under `--global`, a malformed
`~/.graphtraj/projects.json` is refused and must be fixed or removed by the
user first.

## Start it

Open the project in Antigravity yourself (for the CLI, start `agy` in the
project directory), trust the workspace, and make sure the `graphtraj` plugin
is enabled. In a folder where you have not used the plugin before, trusting
the workspace turns on only its hooks: type `/plugin` and enable `graphtraj`,
then `/mcp` to load its tools, before your first prompt. The model sees
`mcp_graphtraj_graphtraj_subagents` and `mcp_graphtraj_graphtraj_tasks`, or invokes them through Antigravity's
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

Member ends and requests arrive through `subagents` `wait` and `status`.
Anything neither has shown yet reaches the served conversation once, by
whichever comes first:

- **Push into the idle conversation.** Once the conversation's turn has ended
  (its `Stop` hook) and none of its calls is prepared or running, the host runs
  `agentapi send-message <conversationId> <text>`. The message goes to that
  conversation only, and it starts a new turn there. This covers every notice
  queued for this Main: member ends and failures, `submit_report` with
  `notify_parent`, `submit_result`, permission and dialog requests and
  execution-budget notices, including those that Runner workers in other
  processes queue. Notices that arrive together, or during a turn, go out as
  one message after that turn's `Stop`. The `ANTIGRAVITY_*` variables the
  host holds (see below) are passed to that `agentapi` process only; they are
  never logged or written to a file. No other `agentapi` command runs. While
  the host holds a live `ConversationService` endpoint in memory, its watcher
  also archives managed Antigravity child and Runner member conversations on
  discovery and turn completion (strictly excluding the served conversation and
  every Main session recorded in `main-sessions/` or `continuity.jsonl`), and
  retirement or `graphtraj sessions clean --apply` forwards that in-memory
  endpoint for `DeleteConversation` cleanup.
- **`main_notices`.** The next `subagents` or `tasks` result the host runs
  carries them, whether the call succeeded or returned a business error.

If the `agentapi` the host holds cannot be found, is refused (it is checked
again at every send) or cannot be started, or if it does not finish within 30
seconds or exits non-zero, the host returns the notices to the queue in their order and writes one
`subagents-notice push failed: <reason>` line to `host.log`. That line holds no
variable value and no output of the command. The notices then come with
`wait`, `status`, the next result's `main_notices` or the push after the next
`Stop`; a failed push is not retried on its own. Nothing is pushed before a
conversation is served or after the host starts stopping.

### How the host gets agentapi

The `agy` CLI starts the plugin's server without `agentapi` on `PATH` and
without any `ANTIGRAVITY_*` variable, so the host starts with nothing to push
with. Until it gets them, notices simply wait in the queue for `wait`, `status`
or `main_notices`, and are pushed at once when the host gets them. Two
processes that Antigravity starts with these variables can hand them over, in
memory only, through Graftling's handshake: an empty lock file and two named
pipes beside the host's channel file, each mode 0600. No socket is used and no
value is written to any file.

- **The managed Sidecar (main path).** Antigravity starts the Sidecar that
  `configuration --write` enabled. It waits for this project's host and
  registers `agentapi` with each new host process that has none, so the
  conversation needs no command at all.
- **A one-time handshake in the conversation (fallback).** While the host has
  no usable `agentapi` (for example with `--no-sidecar`), the `SessionStart`
  or `PreInvocation` hook of the served top-level conversation adds one system
  message asking it to run, once, with `run_command` in the standard sandbox:
  `/usr/bin/python3 -I <project>/.agents/plugins/graphtraj/register_agentapi.py
  --config <host configuration>` (else `python3` or this Python). The same can
  be done by hand with
  `python -m graphtraj.runtimes.antigravity.host register-agentapi --project
  <dir>`; when the plugin has no `register_agentapi.py` (for example after
  `uninstall`), the guidance names this command instead. Each prints whether
  the host took `agentapi` and never prints a value. Each conversation is asked at most once; once the host holds
  `agentapi`, the hooks add nothing.

The host refuses a registration that does not come from a process under the
Antigravity process that started it, that names another conversation than the
served one, or whose `agentapi` lies in the project, a temporary directory or
a directory others can write. If Antigravity starts the server with these
variables already set, the host uses them directly.

**Verified so far.** The push, the Sidecar and the handshake of this host have
run only against stand-ins in automated tests (server started without any
`ANTIGRAVITY_*` variable and without `agentapi` on `PATH`). Graftling's own
host has shown the handshake's building blocks on a real `agy` session;
GraphTraj's wiring has not been tried on a real Antigravity host yet.

Operations requiring review (role changes with a diff, retirement or
replacement across owners, saving Runtime connections with a diff, and—when
`execution_budget.require_human_approval: true` is opted into in `config.yml`,
default `false` for unattended runs—live `task_extend_budget` calls and
`approved_recovery` calls with positive `additional_minutes`) prompt you
through the workspace plugin's
native `PreToolUse` `force_ask` confirmation dialog instead of MCP elicitation,
so the same confirmation flow works across the `agy` CLI, Remote Control, the
Antigravity 2.0 desktop app and the IDE. During `PreToolUse`, the host builds
the exact localized review summary without side effects and binds a single-use
snapshot of the resolved request and target state to that call association. If
you deny the dialog, the tool call never runs and nothing is written; if you
allow it, the host verifies when `tools/call` executes that the preapproval is
unused, that any `arguments_file` matches what was reviewed and that the target
state has not drifted, failing closed without writing if anything changed.
Unconsumed preapprovals are discarded on `PostToolUse`, `Stop` or
`SessionStart`. **Verified so far:** this `PreToolUse` `force_ask` approval
flow has run in automated tests with stand-in hosts and hooks; real Antigravity
end-to-end runs remain to be observed.

## Completion checking

The plugin's `Stop` hook runs after every turn. It checks only a top-level
Main conversation; it skips, and records why in the Runner directory's
`main-sessions/antigravity-stop-skips.jsonl`, a completion checker, a GraphTraj
member, an Antigravity subagent (a `rootConversationId` other than its own, a
`parentConversationId`, or no user input) and a turn you cancelled
(`terminationReason` `USER_CANCELED`). The first checked `Stop` associates the
conversation, as for Claude Code. After the check, the event goes on to
Graftling's own `Stop` handling, so the turn end still pushes notices.

No checker starts, and no model is asked, when:

- the project has no local Task (a brief `completed` result);
- a child Agent this Main created directly has a pending request or an
  undecided submitted result (`actionable`, naming it);
- the same turn end, a turn of only assistant text or a member notice that
  changed no Task or member fact already has a valid result (it is reused,
  never shown twice);
- you paused the work: Main records an explicit pause or resume with the
  `tasks` tool's `bind_main_finalize` (`paused` `true` or `false`).

Otherwise the hook starts a separate checker: the official `agy acp --stdio`
found on `PATH`, in an empty temporary directory, with `--add-dir` naming the
project's Task state, and without any
`ANTIGRAVITY_*`, `GRAFTLING_*` or `GRAPHTRAJ_*` variable. It opens a new
Session with `session/new`; Main's own conversation is never loaded or
continued. agy may still load the project's workspace plugin into the checker;
its `Stop` hook skips the checker and the host refuses its MCP server there,
so the checker has no project tools and starts no check of its own. When agy
asks permission for a read-only tool (kind `read` or
`search`, such as reading a project file or Main's transcript), the checker
allows it once. It refuses every other kind, so it never writes, changes or runs
anything. A checker that ends without a verdict is an error naming its stop
reason and the refused kinds. A verdict may follow a preamble in a ```json
fence. Its one prompt holds, after agy's own system prompt, the fixed checker
instructions and Task-state access note first, then Main's recent turns since
the latest `<CONTEXT_SUMMARY>` up to the snapshot: user input, assistant text
and one line per tool call (its name and summary; tool results and thinking are
left out), with the `transcriptPath` and the snapshot's byte offset. Successive
checks therefore start with the same text.

The checker uses the model the turn's last model step recorded in Main's
transcript (agy's model ids end with their thinking level). To use another,
add to `.graphtraj/antigravity-host/config.json`, which is local to your
checkout and kept by `configuration --write`:

```json
"checker": {"model": "<a model id your agy offers>", "reasoning_effort": "low"}
```

Both keys are optional; `reasoning_effort` sets agy's `thought_level`.

While the host holds `agentapi`, the check described here runs only after
Main has stayed quiet for 600 seconds by default, in a detached process rather
than in the `Stop` hook, and an `actionable` result is pushed into the idle
conversation as a notice instead of the `continue` answer below; see the
[completion check quiet delay](README.md#completion-check-quiet-delay).
Without `agentapi` the hook checks at once and answers as below. agy's
workspace hooks have no session-end event, so a conversation that ends while
its host keeps running leaves its pending check to run once the quiet period
ends.

Results:

- **actionable**: the hook answers `{"decision": "continue", "reason":
  <message>}` and the same Main goes on with the named work.
- **completed**, **waiting** and **error**: the hook answers `{}` and the
  turn ends. agy's documented `Stop` output has no field that shows a message
  while allowing the stop, so the message is written to the Runner directory's
  `main-sessions/antigravity-stop-messages.jsonl`; a checker's full record,
  with its usage, is kept in its `checks/*/execution.yml` beside the Main
  binding.
- If you type a new request while the check runs, the hook sends
  `session/cancel` to the checker and the check ends silently as `cancelled`;
  the next turn end checks again. A checker left by a hook that ended early is
  stopped and recorded by the next `Stop`. When the hook process has a live
  `ConversationService` endpoint in memory (while still stripping all
  `ANTIGRAVITY_*` variables from the spawned `agy acp` process), it archives
  the checker's conversation immediately after `session/new` so it does not
  surface in the App Inbox while running. On exit (normal, error, timeout or
  cancellation), the checker runs best-effort cleanup of its ephemeral native
  `agy` conversation (`DeleteConversation` when an endpoint is available,
  `agy conversations clean --yes` and `brain/<id>` removal) while preserving
  `checks/<sha256>/` evidence and Main's conversation; `graphtraj sessions
  clean` previews or removes any historical attributed residue fail-closed.

The usage line covers only this check: input is agy's `inputTokens` plus
`cachedReadTokens` (agy reports them separately), cached is
`cachedReadTokens`, reasoning is `thoughtTokens` (part of output), and tools
counts the checker's tool calls. agy does not report model requests, so those
stay unknown.

**Verified so far.** The completion check has run only against an `agy acp`
stand-in in automated tests. Whether a real agy honours the 600-second hook
timeout and `{"decision": "continue"}`, and the exact form of its compaction
step, have not been observed yet.

## Stop and refusals

When Antigravity closes the server's input or stops it with SIGINT or SIGTERM,
the host first removes its handshake files and stops its notice push, then
shuts down what it runs within 10 seconds and logs `subagents host stopped:
Antigravity ended the session (signal).` At startup, the host keeps any
`ANTIGRAVITY_*` environment variables it was started with for its `agentapi
send-message` process only, then strips them from its own environment; the
variables a Sidecar or the handshake hands over are held in memory the same
way. Nothing else it launches inherits them.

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
