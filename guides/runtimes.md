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
| Google Antigravity (`antigravity`) | The Antigravity CLI (`agy`), logged in separately; Graftling runs the official, unmodified `agy acp --stdio` under its own login. Runner members and `subagents` `create` children. See [Antigravity children](#antigravity-children). |

The host running GraphTraj must have access to the chosen Runtime executable,
credentials, project files and subprocess sandbox. Role permissions never
bypass the Runtime's filesystem restrictions. Managed child Sessions stay
hidden from the user's interactive Runtime App Inbox (for example Codex's
`subAgent` thread source, and Antigravity's in-memory `ConversationService`
archiving while running against `agy`'s default `~/.gemini/antigravity-cli`
store without touching credentials) and run best-effort native Runtime session
cleanup when retired, while preserving GraphTraj Traces and normalized Session
v5 archives. Use `graphtraj sessions clean` (or MCP `session_cleanup`) to
preview or clean attributed historical native Runtime residue fail-closed—and
sweep any empty `~/.gemini/graftling-children` directory—without touching Main,
active members or user conversations.

## Where a Task member's child starts

When a Task member calls `create` without `workspace`, the child starts in that
member's Worktree on every Runtime, and both the result and the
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
alongside `subagents` on every Runtime under GraphTraj's server name
(`mcp__graphtraj__subagents` and `mcp__graphtraj__tasks`, matching Task
members; agy names them `mcp_graphtraj_subagents` and `mcp_graphtraj_tasks`). That server belongs to its owner alone: a Claude child loads no other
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

## Antigravity children

An `antigravity` role, whether Runner dispatches it as a Task member or
`subagents` `create` starts it, runs Graftling's Antigravity execution, which
starts the official `agy acp --stdio` and never reads or forwards agy's login;
the protocol, approvals, interrupt, resume and Session archive follow Graftling's
[Antigravity note](https://github.com/LUOXIAO92/graftling/blob/main/docs/install/antigravity.md).
The role's `model` is an id agy offers (its thinking level is part of the id,
such as `-high`), and `reasoning_effort` may set agy's thinking level. An
optional `antigravity` mapping passes Graftling's settings for each launch:

```yaml
roles:
  explorer:
    runtime: antigravity
    model: gemini-4-neon-high
    antigravity:
      sandbox: true                 # agy acp --sandbox
      mode: plan                    # an ACP session mode agy offers
      add_dirs: [/absolute/shared]  # each --add-dir
      executable: /opt/agy/bin/agy  # default: agy on PATH; refused in inline roles
```

Graftling checks these settings and finds `agy` when a member or child is
prepared, and `graphtraj doctor` runs the same check without starting anything:
a wrong key or value fails with `invalid-config`, a missing `agy` with
`runtime-unavailable`. ACP has no system prompt, so the role text
(`instructions`, `system_prompt`, `developer_prompt` and GraphTraj's role
guidance) leads the first prompt of a new Session; a resumed Session already
holds it. A role field agy cannot apply is refused rather than ignored:
`worktree_access: read` (agy has no read-only mode), `allow_runtime_swarm`, a
key or endpoint, or another Runtime's settings. Task `skills` are refused for an
antigravity member (agy discovers its own), and `create`'s `tools` and
`disallowed_tools` are unavailable for an antigravity child.

A [shared connection](../manuals/setup-project/guide.md#share-runtime-connections-across-projects)
entry with `runtime: antigravity` names models only: it takes no `home`,
`base_url`, `api_key_env` or `api`, because agy keeps its own login, and
`discover` asks agy for this login's models.

A Task member reaches `subagents` and `tasks` (including `submit_report` and
`submit_result`) through Runner's hosted connection, as Pi and DSH members do;
a `create` child through its own Graftling channel. agy asks before every shell
command and every MCP tool call, including these; the direct parent answers
each one with `requests` and `reply` (`{"optionId": "allow"}` or `"deny"`).
Runner's interrupt sends `session/cancel` and returns once agy has ended the
turn; a later `send` resumes the same Session with `session/load`; budget
stops and retirement work as for other members. A reports-only resume (after a
budget stop, a `reports_only` send, or a follow-up to a finished Task) carries
Runner's report-only restriction and runs in agy's `default` mode, in which agy
asks the parent before each edit and command: agy itself cannot be made
read-only, so the parent's replies are what hold the member to reporting. The
role's `mode`, `sandbox` and `add_dirs` apply to that launch only.

The Session archive records `native.runtime: antigravity` with GraphTraj's
project, Agent and Task fields. `session_read`, the member tree and, for a Task
member, the desktop Activity and Usage views read it: agy writes no other
record of its turns. By default `agy acp` runs against `agy`'s native
`~/.gemini/antigravity-cli` application-data directory so file-backed logins on
Linux/WSL2 and Keychain logins on macOS work without reading or copying
credentials; resuming a standby Session whose native files reside only under
`~/.gemini/graftling-children` falls back to that directory for `session/load`.
When a GraphTraj Antigravity host holds a live `ConversationService` endpoint
in memory (never exported to child environments or written to disk), managed
child and Runner member conversations are archived automatically while Main
conversations stay excluded, and retirement or `graphtraj sessions clean
--apply` deletes them through `ConversationService` alongside CLI/file cleanup
(removing `~/.gemini/graftling-children` once empty). The user's own
Antigravity `/swarm` and native subagents are never managed or recorded by
GraphTraj.

Members and children are shown by tests against a stand-in `agy acp` only; none
has yet run on a real `agy`.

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

## Pi children: custom endpoints and extension providers

When a Pi worker connection targets a custom endpoint or a provider registered
by a Pi extension, declare both `base_url` and `api` (`openai-completions`,
`openai-responses` or `anthropic-messages`) in `connections.yml`. Credentials
accept `api_key_env` (from the host environment, preferred) or omitting
`api_key_env` to reuse the host Pi's stored login for the same `provider` name
(projected per execution as a single-provider `0600` file and deleted on exit).
Extension-only providers without `base_url` and `api` are not supported for
direct launch as a sandboxed Pi worker.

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
