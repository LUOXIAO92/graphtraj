# GraphTraj

GraphTraj coordinates Agent work in your own project. It tracks which tasks
need which results, runs the Agents you configure, and keeps the submitted
versions, decisions and execution history together.

Use it when work spans multiple tasks or Agents and you need to track what is
ready, what is blocked, and which results have been accepted and integrated.
The same workflow fits research, documents, data and software. A task can use
just one Agent; you choose the roles and methods.

## GraphTraj or Graftling alone

- **[Graftling](https://github.com/LUOXIAO92/graftling) alone** (a separate
  distribution) gives the main Agent in Claude Code, Codex, Pi, DSH or Google
  Antigravity a single `subagents` tool to create and control child Agents—with
  no GraphTraj installation, project, Task or Git repository required.
- **GraphTraj** adds a local task graph with dependencies, Task Worktrees and
  teams, result acceptance and integration, and retained project history.
  Its Main gets both `subagents` and `tasks`. Installing GraphTraj already
  includes Graftling; do not install Graftling separately.

## Get started

You need Python 3.12+, Git, and [uv](https://docs.astral.sh/uv/getting-started/installation/).
Start with an existing Git repository that has at least one commit and whose
primary worktree is on `main`.

Install GraphTraj and Graftling together into one uv tool environment:

```sh
uv tool install --managed-python \
  --with "graftling @ git+https://github.com/LUOXIAO92/graftling.git" \
  "git+https://github.com/LUOXIAO92/graphtraj.git"
cd /path/to/your-project
graphtraj setup
graphtraj doctor
graphtraj task graph
```

By default this installs the latest `main` branch of both repositories into a
single uv tool environment (giving you one `graftling` installation). To pin a
specific version, append `@<tag>` after `.git` (keeping the Graftling version
within the `graftling` range declared in GraphTraj's
[`pyproject.toml`](pyproject.toml)). Wherever Graftling's host notes reference
`$AGENTS_PYTHON`, use this environment's Python
(`"$(uv tool dir)/graphtraj/bin/python"`). To install from local checkouts of
both repositories instead, run
`uv tool install --managed-python --with /path/to/graftling /path/to/graphtraj`.

`graphtraj setup` previews its plan and asks before creating the `dev` branch.
It creates or registers a separate integration worktree and keeps configuration
and task history under `.graphtraj/`, leaving your primary worktree on `main`.
A new project starts with an empty graph. Re-running setup preserves existing
configuration and history; see the [setup guide](manuals/setup-project/guide.md)
for other layouts.

## Connect your main Agent

Your main Agent runs in the host you already use. Only Codex connects via a
plain `graphtraj-mcp` entry; the other hosts use the files or extension
described in their guides.

| Host | How it becomes GraphTraj Main | Guide |
| --- | --- | --- |
| Codex | `graphtraj` MCP server in Codex's `config.toml`; an interactive `codex` on Codex's shared background server receives notices as host events | [Codex](guides/hosts/codex.md) |
| Claude Code | `python -m graphtraj.runtimes.claude.host configuration --write` writes `.mcp.json` and a project plugin | [Claude Code](guides/hosts/claude-code.md) |
| Google Antigravity | `python -m graphtraj.runtimes.antigravity.host configuration --write` writes the workspace plugin under `.agents/plugins/graphtraj/` and, unless `--no-sidecar`, GraphTraj's Sidecar in Antigravity's config directory (default `~/.gemini/config`) | [Antigravity](guides/hosts/antigravity.md) |
| Pi | Load GraphTraj's Pi extension, for example `pi -e <extension.mjs>` | [Pi](guides/hosts/pi.md) |
| DSH | `python -m graphtraj.runtimes.dsh.main_entry patch --write ...`, then `dsh --patch` | [DSH](guides/hosts/dsh.md) |

Here, `python` is the Python inside GraphTraj's environment. A project has one
Main at a time, and any supported host can
[continue](guides/hosts/README.md#continuing-main-from-any-runtime) it. The
optional [GraphTraj Skill](skills/graphtraj/SKILL.md) introduces the workflow;
installing the Skill alone does not register the tools.

Once the tools are registered, try asking your Agent:

- Use GraphTraj to show which tasks are ready and which are still blocked.
- Use GraphTraj to break this goal into tasks with their dependencies, and show
  me the graph before dispatching anything.

## Add a first child role

To delegate work, install and authenticate each child Agent Runtime separately—GraphTraj
does not supply model credentials or change your host's global settings. To add
a first Codex child Agent, place this in `.graphtraj/roles.yml`, replacing
`your-selected-model` with a model available to your Codex installation:

```yaml
roles:
  researcher:
    runtime: codex
    model: your-selected-model
    worktree_access: write
role_tree:
  researcher: {}
```

Merge this into `.graphtraj/roles.yml` if it already has roles, then run
`graphtraj doctor`. Adding `researcher` under `role_tree` lets your main Agent
dispatch it directly, while `{}` means this role cannot dispatch further
roles. You can also set `instructions` to a UTF-8 role file. Keep credentials
in the Runtime's native configuration or reference an environment variable via
`api_key_env`. Share models across projects with
[`graphtraj connections`](manuals/setup-project/guide.md#share-runtime-connections-across-projects);
see [Child Runtimes](guides/runtimes.md) for each Runtime's prerequisites.

Next, start from an agreed task, for example:

> Use GraphTraj to register and deliver this research task: [agreed scope].
> Use the researcher role, retain the sources with the document, and show me
> the result and any remaining work.

Tasks belong to your local project under stable local IDs. Supply the accepted
scope and completion criteria; a GitHub Issue URL works as a source reference,
not as the task's identity.

## How work progresses

1. **Define the work.** Register tasks with completion criteria and
   dependencies on the results they need.
2. **Run ready tasks.** Configured Agents work in Task worktrees. Independent
   tasks can run in parallel within the project's concurrency and budget limits.
3. **Assess the result.** An Agent submits a committed version and evidence,
   and its authorized parent accepts it or requests a correction. Finishing a
   turn does not by itself complete a task.
4. **Integrate.** Accepted results are merged and validated in `dev`. Passing
   integration satisfies dependencies and makes downstream work ready.

GraphTraj keeps the original inputs, reports, native Session records and
project event history so you can inspect or continue work. Your
project decides who validates and accepts results; not every kind of work
needs a coding team or review pipeline.

From the project root, these commands summarize current state:

```sh
graphtraj task graph      # Open work with folded history
graphtraj runtimes        # Probe local Runtimes and project host integration
graphtraj worldline read  # Recorded project events
graphtraj uninstall       # Preview cleanup of GraphTraj host files and user-dir residue (--yes to apply)
```

To inspect the Agent tree and current activity, use the `subagents` tool (or
the `subagents` CLI). Pass `--view full` to `graphtraj task graph` to list every
Task, `--task-id <id>` to narrow the scope, or `--details <id>` for definitions
and execution facts (see `--help` for all options). `graphtraj uninstall` supports `--project <dir>` (default: current
directory, including already-deleted paths), `--orphans` (missing projects) and
`--global` (all GraphTraj Sidecars and `~/.graphtraj/`). It previews without
writing unless `--yes` is passed, leaves `<project>/.graphtraj/` untouched, and
only lists user-maintained host files as read-only reminders.

Each GraphTraj project manages one source repository. It provides no job queue,
automatic crash recovery, or automatic promotion from `dev` to `main`.

## Optional desktop

The app in [desktop/](desktop/README.md) is an optional GUI for monitoring and
configuration; the CLI runs without Node or Electron. It displays the project
graph, recorded activity for each task's Agents in parallel columns, a usage
dashboard with cost estimates, shared model connections, and per-project teams
and roles, without exposing task execution controls. Packages are built for
Apple Silicon macOS, Windows x64 and Ubuntu 24.04 amd64, or you can run it
from a source checkout; see the [desktop README](desktop/README.md).

## Documentation

**Hosts and Runtimes**

- [Main hosts](guides/hosts/README.md): one page per host, and continuing Main across hosts.
- [Child Runtimes](guides/runtimes.md): what each child Runtime needs, Worktree and tool boundaries, Claude sandbox and permission mode.
- [Desktop](desktop/README.md): installation, usage dashboard and settings pages.

**Methods**

- [Project setup](manuals/setup-project/guide.md): paths, tracking, resources and shared connections.
- [Task breakdown](manuals/task-breakdown/guide.md): scope, dependencies and work sizing.
- [Task delivery](manuals/task-delivery/guide.md): execution through integration, and Main completion checking.
- [Command inputs](manuals/task-delivery/references/command-inputs.md): operation inputs, argument files and input errors.
- [Recovery](manuals/task-delivery/references/recovery.md): interruptions, failures and continuation.
- [Research](manuals/research/guide.md) and [concept clarification](manuals/concept-clarification/guide.md): optional methods for your project.
- [Coding Skill examples](examples/coding-skills/README.md): optional development methods, separate from the Runtime installation.

**Graftling:** [README](https://github.com/LUOXIAO92/graftling/blob/main/README.md),
[configuration](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md),
[status and limits](https://github.com/LUOXIAO92/graftling/blob/main/docs/status-and-limits.md),
[`PUBLIC_API.md`](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md).

## License

GraphTraj is licensed under the [Apache License, Version 2.0](LICENSE).
