# Pi as Main

A Pi session becomes GraphTraj Main when it loads GraphTraj's Pi extension,
`graphtraj/runtimes/pi/extension.mjs` of the GraphTraj installation. Rules
shared by every host are in [Main hosts](README.md#continuing-main-from-any-runtime).

## Configure

Find the extension of the GraphTraj installation and load it for a run:

```sh
GT_PI_EXTENSION="$(python -c 'import graphtraj.runtimes.pi, pathlib; print(pathlib.Path(graphtraj.runtimes.pi.__file__).parent / "extension.mjs")')"
cd /path/to/project
pi -e "$GT_PI_EXTENSION"
```

Loading the extension is Pi's native trust step; GraphTraj installs nothing
into Pi. The extension loads the `graftling` installed beside GraphTraj and
starts that installation's `graphtraj-mcp` and `graphtraj-session`, falling
back to `PATH`. Load it again from the new path after moving or reinstalling
GraphTraj.

GraphTraj's extension already provides `subagents`, so a GraphTraj Main does
not need Graftling's own Pi package. Do not start it with `--agents-config` or
with `GRAFTLING_CONNECTION` set: either hands the Session to Graftling's own
host, and it does not become GraphTraj Main.

## Start it

At `session_start` (startup, new or resume) the extension continues Main for
the project and shows `GraphTraj Main Session associated.` It then registers
the MCP server `graphtraj` (`graphtraj-mcp` in the session's directory), so the
Session has `subagents` and `tasks` acting as this Main, and it archives the
Session as other Main hooks do. Pi `reload` and `fork` do not take control.

The `--graphtraj-finish-check` flag checks Main completion using the current
native Session; see
[Main completion checking](../../manuals/task-delivery/guide.md#main-completion-checking).

## Notices

The extension reads the project's notice queue about every five seconds and
delivers each notice, including members' native approval requests, as a custom
message that starts a turn when Pi is idle. It acknowledges a notice only after
Pi took it. Delivery needs the Pi process to be running.

## Troubleshooting

- **A `graphtraj-mcp` error at start.** The extension could not find
  `graphtraj-mcp`; the Session keeps running without the GraphTraj tools.
  Load the extension from the GraphTraj installation, or put its `bin` on
  `PATH`.
- **No `GraphTraj Main Session associated.`** Check the error Pi shows, and
  that neither `--agents-config` nor `GRAFTLING_CONNECTION` is set.
- **`GraphTraj notice delivery failed: ...`.** Shown in Pi's UI; the notice
  stays queued and the next pass delivers it.
- **`main-continued`.** Another host continued Main. Start, resume or create a
  new Pi Session to take control back.
