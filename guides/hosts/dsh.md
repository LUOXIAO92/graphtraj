# DSH as Main

A DSH session becomes GraphTraj Main when you start it with a one-off patch
that loads GraphTraj's DSH plugin. Nothing is installed into DSH and no profile
is modified. See [Main hosts](README.md#continuing-main-from-any-runtime) for
rules shared across all hosts.

## Configure

To wire DSH during one-command project setup—writing
`.graphtraj/dsh-main.patch.yml` with `finishCheck: true` enabled by default
(`--no-dsh-finish-check` to disable), copying the entry Skill to
`.agents/skills/graphtraj/SKILL.md`, updating the root `.gitignore`, and
printing the launch command—run:

```bash
graphtraj setup --yes --host dsh
```

Or generate the patch directly from your GraphTraj installation, then start DSH
with it from the project directory:

```bash
/path/to/graphtraj-venv/bin/python -m graphtraj.runtimes.dsh.main_entry patch \
  --finish-check \
  --write /path/to/project/.graphtraj/dsh-main.patch.yml
cd /path/to/project
dsh --profile headless --patch .graphtraj/dsh-main.patch.yml "<task>"
```

The patch inserts a single row, `graphtraj-main`, loading this installation's
`graphtraj/runtimes/dsh/tool.mjs` along with its `python`. Regenerate the patch
after moving or reinstalling GraphTraj. The GraphTraj venv need not be on
`PATH` because the plugin invokes that Python directly, though members' Runtime
commands (`claude`, `codex`, `pi`, `dsh`) still need to be on the `PATH` DSH
starts with.

`dsh --profile headless --patch .graphtraj/dsh-main.patch.yml --dump-config`
prints the composed profile with the new row and exits without starting a
session. The `headless` profile has been run on a real host; other profiles
(`tui`, `web`, `acp`, `sdk`) load the same patch identically, though they have
not yet been run on a real host.

### Completion checking

`graphtraj setup --yes --host dsh` enables `finishCheck: true` in the generated
patch by default (use `--no-dsh-finish-check` to omit it). When calling the
`dsh.main_entry` module CLI directly, `finishCheck` stays off by default; pass
`--finish-check` to include it in the `config` of the `graphtraj-main` row:

```yaml
- insert:
  - id: graphtraj-main
    name: /path/to/graphtraj-venv/lib/python3.X/site-packages/graphtraj/runtimes/dsh/tool.mjs
    config:
      python: /path/to/graphtraj-venv/bin/python
      finishCheck: true
```

With `finishCheck: true`, the check waits for the project's quiet delay after a
turn ends; see
[Main completion checking](../../manuals/task-delivery/guide.md#main-completion-checking)
and [Completion check quiet delay](README.md#completion-check-quiet-delay).

## Start it

At `agent/created`, the plugin:

- continues Main for the project (using `dsh:agent/created:startup`, or
  `resume` with `--session-id`); native subagents never do;
- attaches the `graphtraj` MCP server (`python -I -m graphtraj.interfaces.mcp`),
  exposing `mcp__graphtraj__subagents` and `mcp__graphtraj__tasks` under that
  Main identity, and passes the DSH host's non-`DSH_*` shell environment plus
  the current Session's `DSH_SESSION_ID` and `DSH_AGENT_SOURCE` so dispatched
  workers can resolve their configured `api_key_env` and `pass_env` variables
  while each worker still receives only its own declared variables;
- delivers the project's queued notices, including members' native approval
  requests, and archives the Session like other Main hooks.

**Confirm activation** from project records rather than what the model says.
After the session starts, the last line of
`.graphtraj/runner/main-sessions/continuity.jsonl` (`.graphtraj/core/runner/...`
in the core layout) records `"runtime": "dsh"`, the DSH session id and
`"entry": "dsh:agent/created:startup"`. With `--json`, the stream also shows
`mcp__graphtraj__tasks` calls. A Session missing the claim line did not load
the patch; one with the claim line but no `graphtraj` tools usually failed to
start the MCP server, which DSH reports on stderr.

## Notices

The plugin delivers queued notices through DSH's native inbox roughly every
five seconds and acknowledges each notice only after delivery succeeds. In a
long-lived profile (TUI, web, ACP or SDK), a notice arriving while the Main is
idle starts a new turn through the plugin's native send. A headless DSH Main
(`dsh --profile headless`) handles one task and exits, so any notice arriving
afterward stays queued until the Session is resumed with `--session-id`, or
until a Claude Code, Pi or DSH Main continues Main and takes over the queue.
GraphTraj never starts or resumes a DSH process by itself.

Any root Agent a DSH Main creates runs inside that Main's GraphTraj tool
server and stops when the DSH Main exits. When DSH shuts down the server
(closing input, then SIGTERM), the server interrupts running Agents and records
an `interrupted` end, which is queued once for the resumed DSH Session. A
server that crashes or is killed outright (SIGKILL) records no end.

## Keep graftling-dsh out of a GraphTraj Main profile

The `graftling-dsh` bundle (Graftling's DSH host; see Graftling's
[DSH note](https://github.com/LUOXIAO92/graftling/blob/main/docs/install/dsh.md))
adds a Task-free `subagents` tool and its own children to a DSH session, with
no `tasks` tool or GraphTraj Main integration. Because a GraphTraj Main already
provides `subagents`, a profile you launch as GraphTraj Main does not need
`graftling-dsh`. Where you do want `graftling-dsh`, add it only from your one
Graftling installation (`dsh plugin add` on its `graftling/dsh` directory, as
Graftling's DSH note explains); it starts its host on `<project>/.agents-control`
(or `GRAFTLING_DATA_ROOT`) in every main Session.

If `graftling-dsh` appears in the same profile as the GraphTraj Main patch
(observed on `headless`):

- **No error and no warning.** The Session starts and runs as GraphTraj Main
  without telling you a second host is running.
- **Two `subagents` hosts.** Both Graftling's host (`graftling.dsh.host`) and
  GraphTraj's MCP server (`graphtraj.interfaces.mcp`) run in the Session,
  offering `mcp__graftling__subagents` right next to
  `mcp__graphtraj__subagents`.
- **Children are not shared.** A child created via `mcp__graftling__subagents`
  is stored only under `<project>/.agents-control`; GraphTraj's `subagents` and
  `tasks` never list it, and it belongs to no Task, making it easy for the
  model to pick the wrong tool and spawn children GraphTraj cannot see.
- **With `GRAFTLING_DSH_CONFIG` set, GraphTraj drops out.** GraphTraj's plugin
  refuses to load when that variable is set: DSH prints
  `dsh: warning: 1 entry did not activate` and
  `Error: GraphTraj DSH Main: unset GRAFTLING_DSH_CONFIG; graftling-dsh must not host this Session too.`,
  then continues with `graftling-dsh` only—not as GraphTraj Main. This check is
  the only guard, and it does nothing when the variable is unset.

To inspect a profile from the project directory without starting a session,
dump the composed configuration and look for `graftling-dsh`'s `agents-host`
row:

```bash
dsh --profile headless --patch .graphtraj/dsh-main.patch.yml --dump-config \
  | grep -n -A1 -E 'id: (agents-host|graphtraj-main)'
```

A clean GraphTraj Main profile shows only `- id: graphtraj-main`. If
`- id: agents-host` (`name: graftling-dsh`) also appears, remove the bundle
from that profile (`dsh plugin` forwards subcommands to `pnpm` in the profile
directory) or start GraphTraj Main with a different profile, then run the check
again:

```bash
dsh plugin --profile headless remove graftling-dsh
```

In a shell that exports `GRAFTLING_DSH_CONFIG`, launch DSH without it:

```bash
env -u GRAFTLING_DSH_CONFIG dsh --profile headless --patch .graphtraj/dsh-main.patch.yml "<task>"
```

## Troubleshooting

- **No claim line in `continuity.jsonl`.** DSH did not load the patch: verify
  the `--patch` path and make sure you started DSH from the project directory.
- **A claim but no `graphtraj` tools.** The MCP server failed to start; check
  DSH's stderr.
- **`dsh: warning: 1 entry did not activate`.** `GRAFTLING_DSH_CONFIG` is set;
  launch DSH without it as shown above.
- **`main-continued`.** Another host continued Main. Start DSH again, or resume
  with `--session-id`, to reclaim control.
