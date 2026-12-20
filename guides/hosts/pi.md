# Pi as Main

A Pi session becomes GraphTraj Main by loading GraphTraj's Pi extension
(`graphtraj/runtimes/pi/extension.mjs`) from your GraphTraj installation. See
[Main hosts](README.md#continuing-main-from-any-runtime) for rules shared across
all hosts.

## Configure

Running `graphtraj setup --yes --host pi` copies the entry Skill to
`.agents/skills/graphtraj/SKILL.md`, adds `.agents/skills/graphtraj/` to the
root `.gitignore`, and prints the ready-to-run `pi -e <extension.mjs>
--graphtraj-finish-check` launch command for your installation.

You can also locate the extension manually inside your GraphTraj installation
and pass it to `pi`:

```sh
GT_PI_EXTENSION="$(python -c 'import graphtraj.runtimes.pi, pathlib; print(pathlib.Path(graphtraj.runtimes.pi.__file__).parent / "extension.mjs")')"
cd /path/to/project
pi -e "$GT_PI_EXTENSION"
```

Loading the extension is Pi's native trust step; GraphTraj installs nothing
into Pi. The extension loads the `graftling` package installed alongside
GraphTraj and starts that installation's `graphtraj-mcp` and
`graphtraj-session`, falling back to `PATH`. Load it again from the new path
whenever you move or reinstall GraphTraj.

Because GraphTraj's extension already provides `subagents`, a GraphTraj Main
does not need Graftling's own Pi package. Do not start Pi with
`--agents-config` or with `GRAFTLING_CONNECTION` set—either routes the Session
to Graftling's own host instead of making it GraphTraj Main.

## Start it

At `session_start` (startup, new or resume), the extension continues Main for
the project and prints `GraphTraj Main Session associated.` It then registers
the `graphtraj` MCP server (`graphtraj-mcp` in the session's directory), giving
the Session `subagents` and `tasks` under that Main identity, and archives the
Session like other Main hooks. Pi `reload` and `fork` do not take control.

Pass `--graphtraj-finish-check` to run Main completion checking against the
current native Session; see
[Main completion checking](../../manuals/task-delivery/guide.md#main-completion-checking).
The check waits for the project's quiet delay after a run settles; see
[Completion check quiet delay](README.md#completion-check-quiet-delay).

## Notices

The extension polls the project's notice queue roughly every five seconds and
delivers each queued notice—including members' native approval requests—as a
custom message that starts a turn when Pi is idle. It acknowledges a notice
only after Pi accepts it, and delivery requires the Pi process to be running.

## Troubleshooting

- **A `graphtraj-mcp` error at start.** The extension could not locate
  `graphtraj-mcp`, so the Session continues without GraphTraj tools. Load the
  extension from your GraphTraj installation or add its `bin` directory to
  `PATH`.
- **No `GraphTraj Main Session associated.`** Inspect the error Pi prints, and
  verify that neither `--agents-config` nor `GRAFTLING_CONNECTION` is set.
- **`GraphTraj notice delivery failed: ...`.** Displayed in Pi's UI; the notice
  stays queued and will be retried on the next pass.
- **`main-continued`.** Another host continued Main. Start, resume or create a
  new Pi Session to reclaim control.
