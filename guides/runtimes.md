# Child Runtimes

Child Agents can run on different Runtimes without changing your main Agent's
host. Because GraphTraj spawns children through Graftling, Graftling's
documentation is the single source for the baseline rules all children share:

- [Configuration](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md):
  [connections](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md#connections),
  [a DSH child's provider, home and key](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md#a-dsh-childs-provider-home-and-key),
  [what a child's environment holds](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md#what-a-childs-environment-holds)
  and [models and permission modes](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md#models-and-permission-modes).
- [What a Pi child needs](https://github.com/LUOXIAO92/graftling/blob/main/docs/install/pi.md#what-a-pi-child-needs).
- [Windows](https://github.com/LUOXIAO92/graftling/blob/main/docs/windows.md) and
  [status and limits](https://github.com/LUOXIAO92/graftling/blob/main/docs/status-and-limits.md).
- Tools a child may use per Runtime, and how calls beyond the host's settings
  are approved: [`PUBLIC_API.md` section 2](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md#2-creating-a-child-runtime-preset-model-reasoning-effort).

This page covers what GraphTraj adds: roles, Task Worktrees, the `tasks` tool
and Runtime-specific settings. Configure shared models and providers with
[`graphtraj connections`](../manuals/setup-project/guide.md#share-runtime-connections-across-projects).

## Prepare each Runtime

| Runtime | Preparation and limits |
| --- | --- |
| Codex (`codex`) | An installed, authenticated Codex CLI. Native permissions and approvals remain in effect. |
| Claude Code (`claude`) | Official CLI 2.1.299 or later, authenticated separately. Uses structured CLI input/output, native permission prompts and mandatory native sandboxing. Finds `claude` on PATH or `~/.local/bin/claude`. |
| Pi (`pi`) | An installed Pi backend, existing Pi configuration, a Python that has `agent_sandbox`, and `srt`, `node` and ripgrep on the child's PATH; see [what a Pi child needs](https://github.com/LUOXIAO92/graftling/blob/main/docs/install/pi.md#what-a-pi-child-needs). The role's optional `pi.sandbox_python`, `pi.sandbox_path` and `pi.agent_dir` select those locations. |
| DeepSeek Harness (`dsh`) | DSH `0.2.0-rc.2` or later on a host that supports its native subprocess sandbox. Provider, endpoint and key handling follow Graftling's [DSH child rules](https://github.com/LUOXIAO92/graftling/blob/main/docs/configuration.md#a-dsh-childs-provider-home-and-key). Native replacement and recovery approval routes are unavailable, and its native file tools can read outside the task worktree. |

Google Antigravity is never a child; see [Antigravity as Main](hosts/antigravity.md).

The host running GraphTraj must have access to the chosen Runtime executable,
credentials, project files and subprocess sandbox. Role permissions never
bypass the Runtime's filesystem restrictions.

## Where a Task member's child starts

When a Task member calls `create` without `workspace`, the child starts in that
member's Worktree across all four Runtimes, and both the result and launch
record report that path as `workspace`. Descendants inherit it and may only
narrow it; the caller's working directory does not override it. Children of Main
and Task-free Agents stay in the host's directory. If the member's record is
unreadable or its Worktree is missing, `create` fails with `workspace-denied`
rather than falling back to a broader directory.

`codex.unix_sockets` and `local_websocket.worktrees` match the exact working
directory, so entries for a member's Codex child must specify its Worktree
rather than the project root.

When multiple roles in the project share a Runtime, `subagents` `create` must
specify the role in `configuration`. Calls to `wait` require `agent` and an
explicit finite `timeout_seconds`.

## The `tasks` tool on a child

Every child created via `subagents` in a GraphTraj project receives `tasks`
alongside `subagents` on all four Runtimes under GraphTraj's server name
(`mcp__graphtraj__subagents` and `mcp__graphtraj__tasks`, matching Task
members). That server belongs to its owner alone: a Claude child loads no other
MCP configuration, and a Codex child's entry replaces any captured server of
the same name.

For these children, `tasks` exposes only the general methods (`setup-project`,
`task-breakdown`, `task-delivery`, `research`, `concept-clarification`) through
the same discover/describe flow as Task members: `describe` returns the
installed manual's `manual_ref`, which Claude members and children may read
(a read-only grant of that single directory). Execution features
(`submit_result`, `decide_result`, `swarm`, `task_graph` and the rest) are
omitted and fail with `Unknown feature`; calls run as the child's own Agent,
never as Main or its parent. Calling `tasks` requires no approval unless
`disallowed_tools` names it.

Otherwise, a child's tools follow its Runtime's local configuration unless
`create` (or a `config.yml` preset) lists `tools` or `disallowed_tools` using
that Runtime's tool names. Task members keep their fixed Claude tool list.

## Claude children: sandbox and permission mode

Claude children run in restricted mode using the native sandbox with
`failIfUnavailable` (no unsandboxed retry), routing native permission responses
through Runner `requests` / `reply` in Claude's `behavior: allow` or
`behavior: deny` format. Native permission and filesystem checks still apply;
`claude.read_paths` may list explicit external read-only resources. Assigned
reports go through the hosted `submit_report` tool by filename or assigned
`.state/...` path, without granting write access to private state. User
settings and other MCP servers are excluded from these restricted child
launches while managed settings remain active, and the captured Context records
those sources, model, effort, CLI version and paths.

Set `claude: {permission_mode: default}` for manual tool approval or
`claude: {permission_mode: auto}` for Claude's native tool classifier; explicit
choices persist on resume. When omitted, Runner passes neither a
permission-mode flag nor `defaultMode`, letting Claude choose from managed
settings and its restricted-session defaults (including its native resume
behavior). Because `--restricted` excludes user, project and local settings,
set your preferred choice explicitly on the role rather than changing global
settings. Sandbox and file restrictions remain identical in either mode.

Runner `reports` separates the requested mode, its source and the mode reported
by native initialization; missing observations appear as `unknown`, and a
fallback is not proof that `auto` became active. Native `auto` availability
depends on Claude policy and service support. Automatic tool approval never
approves GraphTraj budget recovery, which still requires the calling parent's
selected reviewer.

On continuation, Runner preserves the native Session, verifies registration
before releasing the first prompt, and separates interrupt requests from
verified termination. Native helpers and background tasks are disabled for
these children. Managed output and supported native Main hook records are
collected into [project-local Session archives](../examples/sessions/README.md#claude-collection);
collection neither installs hooks nor migrates existing history. Claude's
native replacement approval route is unavailable, and unknown approval
capabilities fail closed.

For Claude model selection, see
[shared connections](../manuals/setup-project/guide.md#claude-model-versions).

## Pi children on macOS

On macOS, `pi.allow_mach_lookup` and `pi.allow_mach_register` independently
permit service lookup and registration when supported by the sandbox runtime,
accepting exact names or narrowly scoped trailing-`*` prefixes. Setting
`pi.allow_local_binding` permits binding and inbound connections on all local
interfaces and ports. These grants apply to the Pi Runtime and its
subprocesses, default to off, and leave filesystem rules unchanged.
`pi.allow_unix_sockets` permits socket binding and connections beneath the
listed paths on macOS; it grants no file access and adds no permissions when
omitted.
