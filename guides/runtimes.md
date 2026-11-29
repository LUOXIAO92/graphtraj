# Child Runtimes

Child Agents can use different Runtimes without changing your main Agent's
host. GraphTraj starts children through Graftling, so Graftling's documents
are the single source for the rules all its children share:

- [Configuration](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md):
  [connections](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md#connections),
  [a DSH child's provider, home and key](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md#a-dsh-childs-provider-home-and-key),
  [what a child's environment holds](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md#what-a-childs-environment-holds)
  and [models and permission modes](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md#models-and-permission-modes).
- [What a Pi child needs](https://github.com/LUOXIAO92/graftling/blob/main/docs/install/pi.md#what-a-pi-child-needs).
- [Windows](https://github.com/LUOXIAO92/graftling/blob/main/docs/windows.md) and
  [status and limits](https://github.com/LUOXIAO92/graftling/blob/main/docs/status-and-limits.md).
- Tools a child may use, per Runtime, and how a use beyond the host's settings is
  approved: [`PUBLIC_API.md` section 2](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md#2-creating-a-child-runtime-preset-model-reasoning-effort).

This page covers what GraphTraj adds: roles, Task Worktrees, the `tasks` tool
and its own settings. Shared models and providers are set up with
[`graphtraj connections`](../manuals/setup-project/guide.md#share-runtime-connections-across-projects).

## Prepare each Runtime

| Runtime | Preparation and limits |
| --- | --- |
| Codex (`codex`) | An installed, authenticated Codex CLI. Native permissions and approvals remain in effect. |
| Claude Code (`claude`) | Official CLI 2.1.299 or later, authenticated separately. Uses structured CLI input/output, native permission prompts and mandatory native sandboxing. Finds `claude` on PATH or `~/.local/bin/claude`. |
| Pi (`pi`) | An installed Pi backend, existing Pi configuration, a Python that has `agent_sandbox`, and `srt`, `node` and ripgrep on the child's PATH; see [what a Pi child needs](https://github.com/LUOXIAO92/graftling/blob/main/docs/install/pi.md#what-a-pi-child-needs). The role's optional `pi.sandbox_python`, `pi.sandbox_path` and `pi.agent_dir` select those locations. |
| DeepSeek Harness (`dsh`) | DSH `0.2.0-rc.2` or later and a host that supports its native subprocess sandbox. Provider, endpoint and key rules are Graftling's [DSH child rules](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md#a-dsh-childs-provider-home-and-key). Native replacement and recovery approval routes are unavailable; its native file tools can read outside the task worktree. |

Google Antigravity is never a child; see [Antigravity as Main](hosts/antigravity.md).

The execution host needs access to the chosen Runtime executable, credentials,
project files and subprocess sandbox. Role permissions do not replace the
Runtime's filesystem restrictions.

## Where a Task member's child starts

A Task member's `create` without `workspace` starts the child in the member's
Worktree on all four Runtimes, and the result and record report that path as
`workspace`. Descendants inherit it and may only narrow it; the caller's working
directory does not set it. Main's children and Task-free Agents keep the host's
directory. If the member's record is unreadable or its Worktree is gone,
`create` fails with `workspace-denied` rather than starting wider.

`codex.unix_sockets` and `local_websocket.worktrees` match the exact working
directory, so an entry for a member's Codex child must name the Worktree, not
the project root.

When several roles in the project use the same Runtime, `subagents` `create`
must name the role in `configuration`. `wait` takes `agent` and an explicit
finite `timeout_seconds`.

## The `tasks` tool on a child

Every child created through `subagents` in a GraphTraj project also gets a
`tasks` tool beside `subagents`, on all four Runtimes under GraphTraj's server
name, as `mcp__graphtraj__subagents` and `mcp__graphtraj__tasks` like a Task
member's. The child's server is its owner's alone: a Claude child loads no other
MCP configuration, and a Codex child's entry replaces any captured one of that
name.

On such a child, `tasks` offers only the general methods (`setup-project`,
`task-breakdown`, `task-delivery`, `research`, `concept-clarification`) through
the same discover/describe as Task members: `describe` returns the installed
manual's `manual_ref`, which Claude members and children may read (a read-only
grant of that one directory). No execution feature (`submit_result`,
`decide_result`, `swarm`, `task_graph` and the rest) is offered to such a child,
and each answers `Unknown feature`; calls run as the child's own Agent, never as
Main or its parent. Calling `tasks` needs no approval unless `disallowed_tools`
names it.

A child's tools otherwise follow its own Runtime's configuration on this
machine unless `create` (or a `config.yml` preset) names `tools` or
`disallowed_tools`; names are each Runtime's own. Task members keep their fixed
Claude tool list.

## Claude children: sandbox and permission mode

Claude child execution uses restricted mode, the native sandbox with
`failIfUnavailable` and no unsandboxed retry, and native permission responses
through Runner `requests` / `reply`. A reply uses Claude's `behavior: allow` or
`behavior: deny` shape. The native permission and filesystem checks still
apply. `claude.read_paths` may list explicit external read-only resources.
Assigned reports use the hosted `submit_report` tool, named by filename or
assigned `.state/...` path, without granting write access to private state.
User settings and other MCP servers are excluded from these restricted child
launches; managed settings remain effective. The captured Context records these
sources, model, effort, CLI version and paths.

Set `claude: {permission_mode: default}` for manual tool approval or
`claude: {permission_mode: auto}` for Claude's native tool classifier. Explicit
choices are retained on resume. When omitted, Runner supplies no
permission-mode flag or `defaultMode`: Claude selects from managed settings and
its native restricted-session defaults, including its native resume behavior.
This does **not** inherit user, project or local settings, which `--restricted`
excludes; represent a desired choice explicitly in the role instead of changing
global settings. Sandbox and file restrictions remain the same in either mode.

Runner `reports` distinguishes requested mode, its source and the mode reported
by native initialization; missing observations are `unknown`, and a fallback is
not evidence that auto became active. Native auto availability depends on
Claude policy and service support. Tool auto approval does not approve
GraphTraj budget recovery; recovery still requires the calling parent's
selected reviewer.

Runner retains the native Session on continuation, checks registration before
releasing the first prompt, and distinguishes an interrupt request from
verified termination. Native helpers and background tasks are disabled for
these children. Managed output and supported native Main hook records are
collected into [project-local Session archives](../examples/sessions/README.md#claude-collection).
Collection does not install hooks or migrate existing history. Claude's native
replacement approval route is unavailable. Unknown approval capability fails
closed.

For Claude model selection, see
[shared connections](../manuals/setup-project/guide.md#claude-model-versions).

## Pi children on macOS

On macOS, `pi.allow_mach_lookup` and `pi.allow_mach_register` separately allow
service lookup and registration when supported by the sandbox runtime. Entries
can be exact names or narrowly scoped trailing-`*` prefixes. The optional
`pi.allow_local_binding` can allow binding and inbound connections on all local
interfaces and ports. These grants apply to the Pi Runtime and its
subprocesses; they are off by default and do not change filesystem rules.
`pi.allow_unix_sockets` allows socket binding and connections beneath the
listed paths on macOS; it grants no file access and adds no permissions when
omitted.
