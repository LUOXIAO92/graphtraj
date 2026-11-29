# GraphTraj

GraphTraj coordinates Agent work in your own project. It tracks which tasks
need which results, runs the Agents you configure, and keeps the submitted
versions, decisions and execution history together.

Use it when work spans several tasks or Agents and you need to know what is
ready, what is still blocked, and which results have actually been accepted and
integrated. Research, documents, data and software can use the same workflow.
A task can have a single Agent; you choose the roles and methods.

## GraphTraj or Graftling alone

- **[Graftling](https://github.com/LUOXIAO92/graftling) alone**, a separate
  distribution, gives the main Agent of Claude Code, Codex, Pi, DSH or Google
  Antigravity one `subagents` tool to create and control child Agents, with no
  GraphTraj installation, project, Task or Git repository.
- **GraphTraj** adds a local task graph with dependencies, Task Worktrees and
  teams, result acceptance and integration, and the retained project history.
  Its Main gets `subagents` and a `tasks` tool. Its installation already
  contains Graftling; do not install Graftling again.

## Get started

You need Python 3.12+, Git, and [uv](https://docs.astral.sh/uv/getting-started/installation/).
Start with an existing Git repository that has a commit and whose primary
worktree is on `main`.

Choose a GraphTraj tag or commit, replacing `<tag-or-commit>`, and a Graftling
tag inside the `graftling` range that GraphTraj's
[`pyproject.toml`](pyproject.toml) declares, replacing `<graftling-tag>`:

```sh
uv tool install --with "graftling @ git+https://github.com/LUOXIAO92/graftling.git@<graftling-tag>" \
  "git+https://github.com/LUOXIAO92/graphtraj.git@<tag-or-commit>"
cd /path/to/your-project
graphtraj setup
graphtraj doctor
graphtraj task graph
```

This puts GraphTraj and Graftling into one uv tool environment, and that
environment's `graftling` is your only Graftling installation. Where Graftling's
host notes use `$AGENTS_PYTHON`, use this environment's Python,
`"$(uv tool dir)/graphtraj/bin/python"`. From checkouts of both repositories:
`uv tool install --with /path/to/graftling /path/to/graphtraj`.

Setup shows its plan and asks before creating the `dev` branch. It creates or
registers a separate integration worktree and stores configuration and task
history under `.graphtraj/`; your primary worktree stays on `main`. A new
project's first graph is empty. Running setup again preserves existing
configuration and history; for other layouts see the [setup guide](manuals/setup-project/guide.md).

## Connect your main Agent

Your main Agent runs in the host you already use, and each host becomes GraphTraj
Main in its own way. Only Codex takes a plain `graphtraj-mcp` entry; for the
others, use the material their guide generates.

| Host | How it becomes GraphTraj Main | Guide |
| --- | --- | --- |
| Codex | `graphtraj` MCP server in Codex's `config.toml`; an interactive `codex` on Codex's shared background server receives notices as host events | [Codex](guides/hosts/codex.md) |
| Claude Code | `python -m graphtraj.runtimes.claude.host configuration --write` writes `.mcp.json` and a project plugin | [Claude Code](guides/hosts/claude-code.md) |
| Google Antigravity | `python -m graphtraj.runtimes.antigravity.host configuration --write` writes the workspace plugin under `.agents/plugins/graphtraj/` | [Antigravity](guides/hosts/antigravity.md) |
| Pi | Load GraphTraj's Pi extension, for example `pi -e <extension.mjs>` | [Pi](guides/hosts/pi.md) |
| DSH | `python -m graphtraj.runtimes.dsh.main_entry patch --write ...`, then `dsh --patch` | [DSH](guides/hosts/dsh.md) |

`python` is the GraphTraj environment's Python. A project has one Main at a time,
which any of these hosts can [continue](guides/hosts/README.md#continuing-main-from-any-runtime).
The optional [GraphTraj Skill](skills/graphtraj/SKILL.md) introduces the
workflow; installing a Skill alone does not register the tools.

Once the tools are available, you can ask your Agent, for example:

- Use GraphTraj to show which tasks are ready and which are still blocked.
- Use GraphTraj to break this goal into tasks with their dependencies, and show
  me the graph before dispatching anything.

## Add a first child role

To delegate work, install and authenticate the chosen Agent Runtime separately;
GraphTraj does not supply model credentials or change your host's global
settings. For a first Codex child Agent, add this to `.graphtraj/roles.yml`,
replacing `your-selected-model` with a model available to your Codex installation:

```yaml
roles:
  researcher:
    runtime: codex
    model: your-selected-model
    worktree_access: write
role_tree:
  researcher: {}
```

Merge it into existing roles if the file has any, and run `graphtraj doctor`
after editing. `role_tree` lets your main Agent dispatch this role directly; an
empty mapping gives it no further dispatch roles. Optional `instructions` can
point to your own UTF-8 role file. Keep credentials in the Runtime's native
configuration or an environment variable named by `api_key_env`. Share models
across projects with [`graphtraj connections`](manuals/setup-project/guide.md#share-runtime-connections-across-projects);
see [Child Runtimes](guides/runtimes.md) for what each Runtime needs.

Then start from a task you have agreed to do, for example:

> Use GraphTraj to register and deliver this research task: [agreed scope].
> Use the researcher role, retain the sources with the document, and show me
> the result and any remaining work.

Tasks belong to your local project and have stable local IDs. Provide the
accepted scope and completion criteria; a GitHub Issue URL can be a source
reference, but is not the task's identity.

## How work progresses

1. **Define the work.** Register tasks with completion criteria
   and dependencies on the results they need.
2. **Run ready tasks.** Configured Agents work in Task worktrees. Independent
   tasks can run in parallel within the project's concurrency and budget limits.
3. **Assess the result.** An Agent submits a committed version and evidence;
   its authorized parent accepts it or requests a correction. An Agent finishing
   its turn does not by itself complete the task.
4. **Integrate.** Accepted results are merged and validated in `dev`. Successful
   integration satisfies dependencies and makes subsequent work ready.

GraphTraj retains the original inputs, reports, native Session records and
project event history so work can be inspected or continued. Your project
chooses who validates and accepts results; a coding team or review process is
not required for every kind of work.

These commands give you an overview from the project root:

```sh
graphtraj task graph      # Open work with folded history
agent-runner status      # Agent tree and current activity
graphtraj worldline read # Recorded project events
```

Use `--view full` to list every Task, `--task-id <id>` to select a scope, or
`--details <id>` for definitions and execution facts; see also `--help`.

GraphTraj manages one source repository per project. It provides no job queue,
automatic crash recovery, or automatic promotion from `dev` to `main`.

## Optional desktop

The app in [desktop/](desktop/README.md) is an optional window for monitoring
and configuration; the CLI works without Node or Electron. It shows the project
graph and the recorded activity of each task's Agents in parallel columns, a
usage dashboard with cost estimates, shared model connections, and each
project's teams and roles. It has no task execution controls. Packages exist for
Apple Silicon macOS, Windows x64 and Ubuntu 24.04 amd64, and it also runs from a
source checkout; see the [desktop README](desktop/README.md).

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
