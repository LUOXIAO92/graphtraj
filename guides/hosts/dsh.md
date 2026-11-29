# DSH as Main

A DSH session you start yourself becomes GraphTraj Main when it loads
GraphTraj's DSH plugin with a patch for that one invocation. Nothing is
installed into DSH and no profile is edited. Rules shared by every host are in
[Main hosts](README.md#continuing-main-from-any-runtime).

## Configure

Write the patch from the GraphTraj installation, then start DSH from the
project directory with it:

```bash
/path/to/graphtraj-venv/bin/python -m graphtraj.runtimes.dsh.main_entry patch \
  --write /path/to/project/.graphtraj/dsh-main.patch.yml
cd /path/to/project
dsh --profile headless --patch .graphtraj/dsh-main.patch.yml "<task>"
```

The patch inserts one row, `graphtraj-main`, that loads this installation's
`graphtraj/runtimes/dsh/tool.mjs` with its `python`. Write it again after
moving or reinstalling GraphTraj. The venv need not be on `PATH`: the plugin
starts the installation's own Python. Members' Runtime commands (`claude`,
`codex`, `pi`, `dsh`) must still be on the `PATH` DSH starts with.

`dsh --profile headless --patch .graphtraj/dsh-main.patch.yml --dump-config`
prints the composed profile with the row and exits without starting a session.
The headless profile has been run on a real host. Other profiles (`tui`, `web`,
`acp`, `sdk`) load the same patch the same way, but have not yet been run on a
real host.

## Start it

At `agent/created` the plugin:

- continues Main for the project (the entry `dsh:agent/created:startup`, or
  `resume` with `--session-id`); native subagents never do;
- attaches the MCP server `graphtraj` (`python -I -m graphtraj.interfaces.mcp`),
  so the Session has the tools `mcp__graphtraj__subagents` and
  `mcp__graphtraj__tasks`, both acting as this Main;
- delivers the project's queued notices, including members' native approval
  requests, and archives the Session as other Main hooks do.

**Confirm it took effect** from the project's records, not from what the model
says. After the session starts, the last line of
`.graphtraj/runner/main-sessions/continuity.jsonl` (`.graphtraj/core/runner/...`
in the core layout) has `"runtime": "dsh"`, the DSH session id and
`"entry": "dsh:agent/created:startup"`. With `--json`, the stream shows the
calls of `mcp__graphtraj__tasks`. A Session without the claim line did not load
the patch; one with the claim but no `graphtraj` tools usually failed to start
the MCP server, which DSH reports on stderr.

## Notices

The plugin delivers queued notices through DSH's native inbox within about five
seconds and acknowledges them only after delivery. A DSH Main in a long-lived
profile (TUI, web, ACP or SDK) receives a notice while idle, and the plugin's
native send starts a turn for it. A headless DSH Main (`dsh --profile headless`)
answers one task and exits, so a notice arriving after that stays queued until
the Session is resumed with `--session-id`, or until a Claude Code, Pi or DSH
Main continues Main and takes the queue over. GraphTraj never starts or resumes
a DSH process by itself.

A root Agent that a DSH Main creates runs inside that Main's GraphTraj tool
server, so it stops when the DSH Main exits. When DSH closes the server (input
end, then SIGTERM) the server interrupts the Agent and records an `interrupted`
end. That end is queued for the DSH Main, and the resumed Session receives it
once. A server killed outright (SIGKILL) or crashing records no end.

## Keep graftling-dsh out of a GraphTraj Main profile

The `graftling-dsh` bundle (Graftling's DSH host, see Graftling's
[DSH note](https://github.com/LUOXIAO92/graftling/blob/main/docs/install/dsh.md))
gives a DSH session a Task-free `subagents` tool and its own children; it never
makes the session GraphTraj Main and has no `tasks` tool. A GraphTraj Main
already has `subagents`, so the profile you start a GraphTraj Main with does not
need graftling-dsh. Where you do want it, add it only from the one Graftling
installation (`dsh plugin add` of that installation's `graftling/dsh`
directory, as Graftling's DSH note shows). It starts its host in every main
Session, on `<project>/.agents-control` or the directory `GRAFTLING_DATA_ROOT`
names.

If graftling-dsh is in the same profile as the GraphTraj Main patch (seen on
the `headless` profile):

- **No error and no warning.** The Session starts and runs as GraphTraj Main,
  and nothing tells you a second host is running.
- **Two subagents hosts.** The Session runs both Graftling's host
  (`graftling.dsh.host`) and GraphTraj's MCP server
  (`graphtraj.interfaces.mcp`), and the model is offered
  `mcp__graftling__subagents` next to `mcp__graphtraj__subagents`.
- **Children are not shared.** A child created through
  `mcp__graftling__subagents` is recorded only under `<project>/.agents-control`;
  GraphTraj's `subagents` and `tasks` do not list it, and it belongs to no Task.
  The model can pick the wrong tool and start children GraphTraj never sees.
- **With `GRAFTLING_DSH_CONFIG` set, GraphTraj drops out.** The GraphTraj plugin
  refuses to load with that variable: DSH prints
  `dsh: warning: 1 entry did not activate` and
  `Error: GraphTraj DSH Main: unset GRAFTLING_DSH_CONFIG; graftling-dsh must not host this Session too.`,
  then carries on with graftling-dsh only. That Session is not GraphTraj Main.
  This check is the only one, and it does nothing when the variable is unset.

To check a profile, compose it from the project directory without starting a
session and look for graftling-dsh's row, `agents-host`:

```bash
dsh --profile headless --patch .graphtraj/dsh-main.patch.yml --dump-config \
  | grep -n -A1 -E 'id: (agents-host|graphtraj-main)'
```

A clean GraphTraj Main profile shows only `- id: graphtraj-main`. If
`- id: agents-host` with `name: graftling-dsh` also appears, remove the bundle
from that profile (`dsh plugin` forwards the rest to pnpm in the profile
directory), or start the GraphTraj Main with another profile, then run the
check again:

```bash
dsh plugin --profile headless remove graftling-dsh
```

In a shell that exports `GRAFTLING_DSH_CONFIG`, start DSH without it:

```bash
env -u GRAFTLING_DSH_CONFIG dsh --profile headless --patch .graphtraj/dsh-main.patch.yml "<task>"
```

## Troubleshooting

- **No claim line in `continuity.jsonl`.** DSH did not load the patch: check
  the `--patch` path and that you started DSH from the project directory.
- **A claim but no `graphtraj` tools.** The MCP server did not start; read DSH's
  stderr.
- **`dsh: warning: 1 entry did not activate`.** `GRAFTLING_DSH_CONFIG` is set;
  start DSH without it as above.
- **`main-continued`.** Another host continued Main. Start DSH again, or resume
  with `--session-id`, to take control back.
