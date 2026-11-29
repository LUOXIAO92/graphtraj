# GraphTraj

GraphTraj coordinates Agent work in your own project. It tracks which tasks
need which results, runs the Agents you configure, and keeps the submitted
versions, decisions and execution history together.

Use it when work spans several tasks or Agents and you need to know what is
ready, what is still blocked, and which results have actually been accepted and
integrated. Research, documents, data and software can use the same workflow.
A task can have a single Agent; you choose the roles and methods.

## Get started

You need Python 3.12+, Git, and [uv](https://docs.astral.sh/uv/getting-started/installation/)
for the installation below. Start with an existing Git repository that has a
commit and whose primary worktree is on `main`.

Choose a GraphTraj tag or commit to install, replacing `<tag-or-commit>`, and a
[Graftling](https://github.com/LUOXIAO92/graftling) tag in the range GraphTraj
declares, replacing `<graftling-tag>`:

```sh
uv tool install --with "graftling @ git+https://github.com/LUOXIAO92/graftling.git@<graftling-tag>" \
  "git+https://github.com/LUOXIAO92/graphtraj.git@<tag-or-commit>"
cd /path/to/your-project
graphtraj setup
graphtraj doctor
graphtraj task graph
```

GraphTraj and `graftling` are separate distributions from separate repositories.
GraphTraj declares the `graftling` versions it supports (currently `>=0.8.0,<0.9`).
The command above installs both into one uv tool environment, and that environment's
graftling is your one graftling installation: where Graftling's host notes use
`$AGENTS_PYTHON`, use its Python, `"$(uv tool dir)/graphtraj/bin/python"`, and do not
install graftling a second time. From checkouts of both repositories, the same command
takes their paths: `uv tool install --with /path/to/graftling /path/to/graphtraj`.
The independent distribution can also be installed on its own; see
[Independent agents](#independent-agents-without-graphtraj).

Setup shows its plan and asks before creating the `dev` branch. It creates or
registers a separate worktree for integration and stores configuration and task
history under `.graphtraj/`. Your primary worktree stays on `main`. A new
project has no tasks or Agent roles yet, so its first graph is empty.

Once setup is done, you can ask your Agent, for example:

- Use GraphTraj to show which tasks are ready and which are still blocked.
- Use GraphTraj to break this goal into tasks with their dependencies, and show
  me the graph before dispatching anything.

Running setup again preserves existing configuration and history. For a layout
with a separate source repository, or other project conventions, see the
[setup guide](manuals/setup-project/guide.md).

## Independent agents without GraphTraj

The `graftling` distribution (Graftling) lets the main Agent of Claude Code, Codex, Pi or DSH
create and control child Agents through one `subagents` tool (named `agents` before
graftling 0.9.0). No GraphTraj installation,
project, Task or Git repository is needed. Its installation, configuration and
capability table are in the [Graftling README](https://github.com/LUOXIAO92/graftling/blob/main/README.md), with one note
per host. Its stable interface and version rules are in
[`PUBLIC_API.md`](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md) and its history in the
[changelog](https://github.com/LUOXIAO92/graftling/blob/main/CHANGELOG.md). The wheel ships `PUBLIC_API.md`
and the install guides beside its code; the README and changelog stay in the repository.

On its own, Graftling is installed once with
`uv tool install "git+https://github.com/LUOXIAO92/graftling.git@<graftling-tag>"`, and
every host's MCP server and hook plugin (Claude Code, Codex, Pi, DSH) come from that
one installation. If GraphTraj is installed as in [Get started](#get-started), its
environment already holds graftling: attach the hosts from that environment instead
of installing graftling again.

## Use it with your Agent

Your main Agent runs in the host you already use. To delegate work, install and
authenticate the chosen Agent Runtime separately; GraphTraj does not supply
model credentials or change your host's global settings.

For a first Codex child Agent, add this preset to `.graphtraj/roles.yml`, replacing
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

Merge it into existing configuration if the file already contains roles.
`role_tree` allows this role to receive work directly from your main Agent; an
empty child mapping gives it no further dispatch roles. Run `graphtraj doctor`
after editing. Optional `instructions` can point to your own UTF-8 role file.
Keep credentials in the Runtime's native configuration or an environment
variable named by `api_key_env`.

To share models and providers across projects, use `graphtraj connections`.
Project roles can reference this user-level catalog while login stays in the
original Runtime. See [shared connections](manuals/setup-project/guide.md#share-runtime-connections-across-projects).

Your host must expose the `graphtraj` tool. If it supports MCP, register
`graphtraj-mcp` as a stdio server with the project root as its working directory.
For hosts using TOML MCP configuration:

```toml
[mcp_servers.graphtraj]
command = "graphtraj-mcp"
args = []
cwd = "/absolute/path/to/your-project"
```

Use your host's normal configuration and trust controls, and open or reload the
session as that host requires. The optional [GraphTraj Skill](skills/graphtraj/SKILL.md)
introduces the workflow; installing a Skill alone does not register the tool.

With the tool available, start from a task you have agreed to do, for example:

> Use GraphTraj to register and deliver this research task: [agreed scope].
> Use the researcher role, retain the sources with the document, and show me
> the result and any remaining work.

The [task delivery guide](manuals/task-delivery/guide.md) covers registration,
dispatch, result decisions and integration. The tool can describe each operation
and its inputs when needed. Tasks belong to your local project and have stable
local IDs. Provide the accepted scope and completion criteria; a GitHub Issue
URL can be a source reference, but is not required or used as the task's identity.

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

Use `--view full` to list every Task, `--task-id <id>` to select a scope,
or `--details <id>` to include definitions and execution facts.

For direct CLI use, start with `graphtraj --help` and `agent-runner --help`.
Individual command help includes its input schema; the
[command input reference](manuals/task-delivery/references/command-inputs.md)
explains the files used for registration, result decisions and integration.

## Runtimes and host integration

Child Agents can use different Runtimes without changing your main Agent's host.

| Runtime | Preparation and limits |
| --- | --- |
| Codex (`codex`) | An installed, authenticated Codex CLI. Native permissions and approvals remain in effect. |
| Claude Code (`claude`) | Official CLI 2.1.299 or later, authenticated separately. Uses structured CLI input/output, native permission prompts and mandatory native sandboxing. Finds `claude` on PATH or `~/.local/bin/claude`. |
| Pi (`pi`) | An installed Pi backend, existing Pi configuration, a Python that has `agent_sandbox`, and `srt`, `node` and ripgrep on the child's PATH; see [what a Pi child needs](https://github.com/LUOXIAO92/graftling/blob/main/README.md#what-a-pi-child-needs). The role's optional `pi.sandbox_python`, `pi.sandbox_path` and `pi.agent_dir` select those locations. |
| DeepSeek Harness (`dsh`) | DSH `0.2.0-rc.2` or later for child members and a host that supports its native subprocess sandbox. Members ignore `DEEPSEEK_BASE_URL` and `DEEPSEEK_SEARCH_BASE_URL` in the environment; declare `base_url` on the connection to use another endpoint. A catalog provider without `base_url`, such as `opencode-go`, runs as that DSH provider with only its `api_key_env`. With `DEEPSEEK_API_KEY` as that connection's key, web search goes to the same endpoint. Native replacement and recovery approval routes are unavailable; its native file tools can read outside the task worktree. |

A Task member's `create` without `workspace` starts the child in the member's
Worktree on all four Runtimes, and the result and record report that path as
`workspace`. Descendants inherit it and may only narrow it; the caller's working
directory no longer sets it. Main's children and Task-free Agents keep the host's
directory. If the member's record is unreadable or its Worktree is gone, `create`
fails with `workspace-denied` rather than starting wider.

Every child created through `subagents` in a GraphTraj project also gets a `tasks`
tool beside `subagents`, on all four Runtimes under GraphTraj's server name, as
`mcp__graphtraj__subagents` and `mcp__graphtraj__tasks` like a Task member's. The
child's server is its owner's alone: a Claude child loads no other MCP
configuration, and a Codex child's entry replaces any captured one of that name. It offers only the general methods (`setup-project`,
`task-breakdown`, `task-delivery`, `research`, `concept-clarification`) through
the same discover/describe as Task members: `describe` returns the installed
manual's `manual_ref`, which Claude members and children may read (a read-only
grant of that one directory). This is a deliberate limit: no execution feature
(`submit_result`, `decide_result`, `swarm`, `task_graph` and the rest) is
offered to such a child, and each answers `Unknown feature`; calls run as the
child's own Agent, never as Main or its parent. `task_graph` stays out because
some of its revision branches would not provably refuse a Task-free caller.

A child's tools follow its own Runtime's configuration on this machine (that
Runtime's local settings, not the parent's) unless `create` (or a
`config.yml` preset) names `tools` or `disallowed_tools`. Names are each
Runtime's own; there is no shared tool model: Claude `WebSearch`, Codex
`web_search`, MCP tools `mcp__<server>__<tool>`, Pi `bash`, DSH its `tool-web`
preset rows. A name the child's Runtime does not know is refused at `create`
(Codex, DSH) or, for Claude, whose tool set depends on its version, reported
in the child's `status` as `tool_check` after start; it is never silently
ignored. Calling `tasks` needs no approval unless `disallowed_tools` names it; Task members keep
their fixed Claude tool list. What each Runtime can express, and how a use
beyond the host's settings is approved, is in Graftling's
[`PUBLIC_API.md`](https://github.com/LUOXIAO92/graftling/blob/main/src/graftling/PUBLIC_API.md)
section 2 (Tools). `codex.unix_sockets` and
`local_websocket.worktrees` match the exact working directory, so an entry for a
member's Codex child must name the Worktree, not the project root.

For Claude Code, select the exact model `claude-opus-5-5` and
`reasoning_effort: high` in a role, or save an explicit model entry through
`graphtraj connections` and reference it from `graphtraj roles organize`.
Discovery returns native catalog metadata; it does not test account access.
Claude's `opus` alias is not a version pin. Other model IDs require an explicit
connection; GraphTraj does not substitute a model or effort.

Claude child execution uses restricted mode, the native sandbox with
`failIfUnavailable` and no unsandboxed retry, and native permission
responses through Runner `requests` / `reply`. A reply uses Claude's
`behavior: allow` or `behavior: deny` shape. The native permission and filesystem
checks still apply. `claude.read_paths` may list explicit external read-only
resources. Assigned reports use the hosted `submit_report` tool, named by
filename or assigned `.state/...` path, without granting
write access to private state. User settings and other MCP servers are excluded
from these restricted child launches; managed settings remain effective. The
captured Context records these sources, model, effort, CLI version and paths.

Set `claude: {permission_mode: default}` for manual tool approval or
`claude: {permission_mode: auto}` for Claude's native tool classifier. Explicit
choices are retained on resume. When omitted, Runner supplies no permission-mode
flag or `defaultMode`: Claude selects from managed settings and its native
restricted-session defaults, including its native resume behavior. This does
**not** inherit user, project or local settings, which `--restricted` excludes;
represent a desired choice explicitly in the role instead of changing global
settings. Sandbox and file restrictions remain the same in either mode.
Runner `reports` distinguishes requested mode, its source and the mode reported
by native initialization; missing observations are `unknown`, and a fallback is
not evidence that auto became active. Native auto availability depends on Claude
policy and service support. Tool auto approval does not approve GraphTraj budget
recovery; recovery still requires the calling parent's selected reviewer.

Runner retains the native Session on continuation, checks registration before
releasing the first prompt, and distinguishes an interrupt request from verified
termination. Native helpers and background tasks are disabled for these children.
Managed output and supported native Main hook records are collected into
[project-local Session archives](examples/sessions/README.md#claude-collection).
Collection does not install hooks or migrate existing history. Claude's native
replacement approval route is explicitly unavailable. Unknown approval
capability fails closed.

### Continuing Main from any Runtime

A project has one Main working state: the Main-owned root Agents and their
hierarchy, pending notices and results, and the current summary scope. Each
verified external Main Session, whether Codex, Claude Code, Pi, DSH or Google
Antigravity, continues that state, so default `subagents` status and `tasks` views show the existing members
rather than an empty list. Continuation is a new associated record in
`.graphtraj/runner/main-sessions/continuity.jsonl`; original Sessions, member
identities and parents stay unchanged. Native subagents, GraphTraj members and
completion checkers never become Main.

Main is the one central dispatcher. A Main takes control at its native entry:
a Codex `SessionStart` (startup, resume or clear), a Pi `session_start`
(startup, new or resume) or a DSH `agent/created`; compaction, Pi `reload` and
`fork` are not entries. Claude Code and Antigravity take control at the first
control call of each host process. Reads never take control. When another Main has continued
the project, the earlier Session can still read status, but its control calls
fail with `main-continued` naming the current Main. To continue Main there,
start or resume it through its native entry; a Claude Code Session needs a new
Claude Code process. Member events and results go to the current Main. A Codex
Main receives them as host events; a Claude Code, Pi or DSH Main finds them in the
project's durable notice queue, which its host integration delivers into the Main
Session (the Pi extension as a custom message, the DSH plugin through the native
inbox, within about five seconds) and acknowledges only after delivery.
Delivery needs the Main's host process to be running. A DSH Main in a
long-lived profile (TUI, web, ACP or SDK) receives a notice while idle, and the
plugin's native send starts a turn for it. A headless DSH Main
(`dsh --profile headless`) answers one task and exits, so a notice arriving
after that stays queued until the Session is resumed with `--session-id`, or
until a Claude Code, Pi or DSH Main continues Main and takes the queue over.
GraphTraj never starts or resumes a DSH process by itself.
A root Agent that a DSH Main creates runs inside that Main's GraphTraj tool
server, so it stops when the DSH Main exits, as a Claude Code Main's root
Agents stop with its host. When DSH closes the server (input end, then
SIGTERM) the server interrupts the Agent and records an `interrupted` end.
That end is queued for the DSH Main, and the resumed Session receives it
once. A server killed outright (SIGKILL) or crashing records no end.

A Codex Main's host events go through `codex app-server proxy` to Codex's
shared background server for its `CODEX_HOME`, so they reach only a Session
that runs on that server. Start an interactive `codex` Main with the
`graphtraj` MCP server in `config.toml` (the user's or the trusted project's
`.codex/config.toml`) and without options that make Codex run the Session
without the shared background server, such as `-c`, `--enable`, `--disable`,
`--search`, `--oss` or `--no-daemon`; Codex then prints
"Running without the shared background server" at startup. `codex exec`
runs one turn and exits, so as Main it is only for unattended tests: it
receives no pushes, neither root Agent ends nor member requests, and you check
them yourself with `subagents` `status` and `requests`. When a push fails, the
Agent's `status` shows `last_result.notification` (for example `unavailable`)
and `last_result.notification_error`, the failure's `code` and `message`
(a Session the shared server does not hold gives `thread not found`).

### Claude Code as Main

The Claude Code host serves both `subagents` and `tasks` from one project MCP
server, with the same Agent view and control as a Codex Main (every Runtime,
Task member Sessions) and Main authority for Task operations. A Claude Code
plugin supplies each call's native Session. Print, or with `--write` write, the
adoption material from the GraphTraj installation:

```bash
python -m graphtraj.runtimes.claude.host configuration --write \
  --project /path/to/project --claude "$(command -v claude)"
```

It produces:

- `.graphtraj/claude-host/config.json`: the host configuration naming the
  Claude CLI that must launch the host directly;
- `.mcp.json`: one `graphtraj` server serving both tools, which Claude Code
  shows as `mcp__graphtraj__subagents` and `mcp__graphtraj__tasks` (with
  `--write`, an `agents` entry that starts this host, as written before 514, is
  removed; any other `agents` entry stays);
- `.claude/settings.local.json` `env`: `GRAFTLING_CLAUDE_HOST_PYTHON` and
  `GRAFTLING_CLAUDE_HOST_CONFIG`;
- the plugin `.claude/skills/graphtraj-claude-host/`, which Claude Code loads
  at session start: `.claude-plugin/plugin.json`, `hooks/hooks.json`
  (`{"modules": ["./host_context.mjs"]}`) and `hooks/host_context.mjs`.

Running it again on a configured project updates only what the command owns:
`command` and `args` of the `graphtraj` server, those two `env` entries, `cwd` and
`claude` in the host configuration, and the plugin files. Everything else stays,
including other keys of the `graphtraj` server such as `env`, other servers, and
`root` and `channel_file` in the host configuration. If the project moved, a
`root` or `channel_file` inside its old directory moves to the same relative
place in the new one. An existing JSON file that does not parse or does not hold
an object stops the command with an error naming the file, and nothing is
written. A key you add by hand to `config.json` also stays, but the host accepts
exactly `root`, `cwd`, `claude` and `channel_file` and refuses to start with any
other key.

Check it with `claude plugin validate .claude/skills/graphtraj-claude-host`;
`claude --plugin-dir <dir>` loads it for a temporary session. Claude Code's own
project MCP approval and trust prompts decide adoption; GraphTraj trusts nothing
itself. In a session, `/agents-context` shows the current Session, whether the
`subagents` and `tasks` entries are registered, and whether notice push is available.

Start or resume Claude Code from the project directory. Claude Code reads
`.mcp.json` from its start directory and the directories above it, so in an
unrelated directory it loads that directory's own servers, not this project's
`graphtraj`. Started in a subdirectory, or given this project's `.mcp.json`
explicitly, the host connects but refuses: it binds no control, Agent or Main,
and every `subagents` and `tasks` call returns `host-unavailable: The subagents host
did not start: Claude Code was started in <actual>, but this host is configured
for <expected>. Start or resume Claude Code from <expected>.` A host already
running for the project (`host-busy`, naming
`.graphtraj/claude-host/live/channel.json`), a bound child, a host not launched
by the configured `claude`, or an unreadable configuration are refused the same
way with their own reason. The reason also goes to
`.graphtraj/claude-host/host.log` as one timestamped JSON line (search for
`did not start`) and, while that host runs, to the plugin's context failures.
When Claude Code ends the session (SIGINT) the log gets one
`subagents host stopped: Claude Code ended the session (SIGINT).` line, not a
traceback. Fix the cause, then start Claude Code again from the project.

Member notices for this Main are appended to a durable per-Session queue in
`.graphtraj/runner/main-sessions/inbox/`. The plugin submits them into the
Main's turn or idle Session through Claude Code's prompt submission and
acknowledges them only afterwards; until then they are also returned with the
next `subagents`/`tasks` result. Without prompt submission they arrive only with
that next result.

### Google Antigravity as Main

**Status (Task 658, unreleased).** Implemented on graftling's Antigravity host
parts and shown only by automated tests in which a test process stands in for
Antigravity. No Antigravity has run with it yet; a real interactive session is
Task 659. The Antigravity CLI (`agy`), the Antigravity 2.0 desktop app and the
Antigravity IDE use the same workspace plugin files; none of them has been
tried.

Antigravity is a Main host only. GraphTraj never starts it: not as a child, not
headless, not through `agy -p`, ACP, `agentapi` or its SDK. A `roles.yml` role,
an inline role or a Runtime connection naming `antigravity` (in any letter case)
is refused before anything is created or started, and `subagents` `create` and
`models` refuse it with `unsupported-runtime`. Each message says Antigravity is
supported only as an interactive Main host. Nothing turns this on.

Print, or with `--write` write, the plugin from the GraphTraj installation
(the installed graftling must include `graftling.antigravity`):

```bash
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project --write
```

Without `--write` nothing is written. With `--write` it writes:

- `.agents/plugins/graphtraj/plugin.json` (`name` `graphtraj`);
- `.agents/plugins/graphtraj/mcp_config.json`: the stdio server `graphtraj`
  serving `subagents` and `tasks`, both eager, started as this Python with
  `-P -m graphtraj.runtimes.antigravity.host serve --config <host configuration>`
  in the project directory;
- `.agents/plugins/graphtraj/hooks.json`: the hook group `graphtraj` with
  `SessionStart`, `PreToolUse`, `PostToolUse` and `Stop`, each running
  `python -P -m graftling.antigravity.hook --config <host configuration>
  --plugin graphtraj --server graphtraj --tool subagents --tool tasks <event>`;
- `.graphtraj/antigravity-host/config.json`: the host configuration, exactly
  `root`, `cwd` and `channel_file`.

A re-run updates only these values and keeps everything else: other servers,
other hook groups, other keys at any depth, and your `root` and `channel_file`.
An existing file that does not parse or hold an object stops it naming the
file, and nothing is written. Run it again after moving the project or
reinstalling.

Open the project in Antigravity yourself (for the CLI, start `agy` in the
project directory), trust the workspace and make sure the plugin `graphtraj` is
enabled. The model sees `mcp_graphtraj_graphtraj_subagents` and
`mcp_graphtraj_graphtraj_tasks`, or calls them through Antigravity's
`call_mcp_tool` with `ServerName` `graphtraj_graphtraj`.

Each call is served only for the top-level conversation whose `PreToolUse`
hook prepared that exact call, and a hook is accepted only from the
Antigravity process that started the server, not from a model's tool call
(`run_command`) or a child Agent. The host serves only the first conversation
of its agy session: the first whose `SessionStart` or `PreToolUse` reached it
with your prompt. A `PreToolUse` counts too because agy can run `SessionStart`
before this host listens. In Task 659's second run it did, and that start never
reached this host. Real agy gives a native subagent (`invoke_subagent`, `/swarm`) no parent marker,
the same hook input and the same agy process, so every other conversation is
denied at `PreToolUse` and never becomes Main. That includes a second
conversation of your own in the same agy session: exit agy and start it again.
A call no hook
prepared fails with `authority-denied`; before any hook reached the host its
message names workspace trust and the plugin. That message names graftling's
default log location; this host's log is `.graphtraj/antigravity-host/host.log`.

The conversation is a Main Session with Runtime `antigravity` and continues
the project's Main as above: reads never take control, its first control call
in this host process does, and after another Main continues the project its
control calls fail with `main-continued` until Antigravity starts the host
again. Its members' ends and requests come with `subagents` `wait` and `status`,
and what neither showed comes once with the next `subagents` or `tasks` result
as `main_notices`. No sidecar runs and nothing sends a message into an idle
conversation. A reviewed change (budget recovery, role change, retirement or
replacement across owners, Runtime connection save) asks you through MCP
elicitation in Antigravity, and only your accept applies it; a client that did
not declare elicitation gets `native-approval-unavailable` and nothing is
applied. There is no completion check for an Antigravity Main.

A refused start still answers every call with its reason, also written to
`.graphtraj/antigravity-host/host.log`: a server started under a child Agent,
without a live parent, outside the configured `cwd`, with an unreadable
configuration, or while another GraphTraj Antigravity host serves the project
(`host-busy`). When Antigravity closes the server's input or ends it with
SIGINT or SIGTERM, the host stops what it runs within 10 seconds and logs
`subagents host stopped: Antigravity ended the session (signal).` The host
removes Antigravity's own `ANTIGRAVITY_*` variables from its environment when
it starts, so nothing it starts inherits one.

What real agy CLI sessions (Task 659, against graftling's independent host and
this host) showed of the facts taken from Antigravity's documentation or the
specification. The full list is graftling's `docs/install/antigravity.md`,
*What a real session must confirm*.
- Confirmed: the plugin layout under `.agents/plugins/`; the `mcp_config.json`
  and `hooks.json` formats; the eager tool name `mcp_<plugin>_<server>_<tool>`;
  the hook input fields (`conversationId`, `workspacePaths`, `toolCall`, and
  more); that the process starting the MCP server also runs the hooks.
- Contradicted: that the hook's `args` equal the MCP call's arguments (agy adds
  `toolSummary`, which graftling now drops); and that a subagent's hook input
  carries `rootConversationId` or `parentConversationId` (it carries no parent
  marker, hence the first-conversation rule above); and that `SessionStart`
  runs once the server listens (this host missed it, hence the `PreToolUse`
  binding).
- Not observed yet: this host serving a real agy session end to end (the second
  run's host had only the `SessionStart` binding and served nothing); the 2.0
  app and the IDE; whether `allow` only defers to your approval policy; whether
  `trustedWorkspaces` gates the hooks; whether this MCP client declares
  elicitation.

### DSH as Main

A DSH session you start yourself becomes GraphTraj Main when it loads
GraphTraj's DSH plugin with a patch for that one invocation. Nothing is
installed into DSH and no profile is edited. Write the patch from the GraphTraj
installation, then start DSH from the project directory with it:

```bash
/path/to/graphtraj-venv/bin/python -m graphtraj.runtimes.dsh.main_entry patch \
  --write /path/to/project/.graphtraj/dsh-main.patch.yml
cd /path/to/project
dsh --profile headless --patch .graphtraj/dsh-main.patch.yml "<task>"
```

`dsh --profile headless --patch .graphtraj/dsh-main.patch.yml --dump-config`
prints the composed profile with the row and exits without starting a session.
The headless profile is the one walked on a real host. Other profiles (`tui`,
`web`, `acp`, `sdk`) load the same patch the same way, but have not yet been
walked on a real host. The patch inserts
one row, `graphtraj-main`, that loads this installation's
`graphtraj/runtimes/dsh/tool.mjs` with its `python`. Write it again after
moving or reinstalling GraphTraj. At `agent/created` the plugin:

- continues Main for the project (the entry `dsh:agent/created:startup`, or
  `resume` with `--session-id`); native subagents never do;
- attaches the MCP server `graphtraj` (`python -I -m graphtraj.interfaces.mcp`),
  so the Session has the tools `mcp__graphtraj__subagents` and
  `mcp__graphtraj__tasks`, both acting as this Main;
- delivers the project's queued notices, including members' native approval
  requests, as described above, and archives the Session as other Main hooks do.

The venv need not be on `PATH`: the plugin starts the installation's own
Python. Members' Runtime commands (`claude`, `codex`, `pi`, `dsh`) must still
be on the `PATH` DSH starts with.

**graftling-dsh.** The `graftling-dsh` bundle (Graftling's subagents host, see
[Independent agents](#independent-agents-without-graphtraj)) gives a DSH
session a Task-free `subagents` tool and its own children; it never makes the
session GraphTraj Main and has no `tasks` tool. A GraphTraj Main already has
`subagents`, so the profile you start a GraphTraj Main with does not need
graftling-dsh: keep it out of that profile. Where you do want it, add it only
from the one graftling installation (`dsh plugin add` of that installation's
`graftling/dsh` directory, as Graftling's DSH note shows); from graftling 0.8.0
(graftling Task 581) it is no longer installed from the graftling GitHub address
and builds no copy of its own graftling under the DSH home. With graftling 0.7.0
it could stay installed in the same profile: without `GRAFTLING_DSH_CONFIG` its
row started no agents host and attached no tool (it still installed its message
relay). From graftling 0.8.0 (graftling Tasks 570 and 577) it starts its host in
every main Session even without that variable, on `<project>/.agents-control` or
the directory `GRAFTLING_DATA_ROOT` names.

What happens if graftling-dsh 0.8.0 is in the same profile as the GraphTraj Main
patch (observed in GraphTraj Task 580 on the `headless` profile with DSH
0.2.2-rc.5; other profiles were not run). The tool names below are the ones
observed then; from graftling 0.9.0 and GraphTraj Task 592 the same tools are
`mcp__graftling__subagents` and `mcp__graphtraj__subagents`:

- **No error and no warning.** The Session starts and runs as GraphTraj Main:
  the continuity claim is written and `mcp__graphtraj__agents` and
  `mcp__graphtraj__tasks` work. Nothing tells you a second host is running.
- **Two agents hosts and two `agents` tools.** The Session runs both
  graftling's host (`graftling.dsh.host`) and GraphTraj's MCP server
  (`graphtraj.interfaces.mcp`), and the model is offered
  `mcp__graftling__agents` next to `mcp__graphtraj__agents`.
- **Children are not shared.** A child created through
  `mcp__graftling__agents` is recorded only under `<project>/.agents-control`;
  GraphTraj's `agents` and `tasks` do not list it, and it belongs to no Task.
  The model can pick the wrong tool and start children GraphTraj never sees.
- **With `GRAFTLING_DSH_CONFIG` set, GraphTraj drops out.** The GraphTraj
  plugin refuses to load with that variable: DSH prints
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

**Confirm it took effect** from the project's records, not from what the model
says. After the session starts, the last line of
`.graphtraj/runner/main-sessions/continuity.jsonl` (`.graphtraj/core/runner/...`
in the core layout) has `"runtime": "dsh"`, the DSH session id and
`"entry": "dsh:agent/created:startup"`. With `--json`, the stream shows a
call of `mcp__graphtraj__tasks` and its result (the exact record shape is to be
confirmed by the real-host run). A Session without the
claim line did not load the patch; one with the claim but no `graphtraj`
tools usually failed to start the MCP server, which DSH reports on stderr.

The execution host needs access to the chosen Runtime executable, credentials,
project files and subprocess sandbox. Role permissions do not replace the
Runtime's filesystem restrictions.

On macOS, `pi.allow_mach_lookup` and `pi.allow_mach_register` separately allow
service lookup and registration when supported by the sandbox runtime. Entries
can be exact names or narrowly scoped trailing-`*` prefixes. The optional
`pi.allow_local_binding` can allow binding and inbound connections on all local
interfaces and ports. These grants apply to the Pi Runtime and its subprocesses;
they are off by default and do not change filesystem rules.
`pi.allow_unix_sockets` allows socket binding and connections beneath the listed
paths on macOS; it grants no file access and adds no permissions when omitted.

Use the CLI or local stdio MCP entries `subagents` and `tasks`. MCP discovers
features first and returns a selected feature's schema only when requested.
When several roles in the project use the same Runtime, `subagents` `create` must
name the role in `configuration`. `wait` takes `agent` and an explicit finite
`timeout_seconds`.
For long arguments, write them once to a UTF-8 JSON file holding the arguments
object (at most 1 MiB) and call `execute` with `arguments_file` instead of, or
beside, `arguments`; inline `arguments` replace the file's top-level fields.
The file must lie inside the caller's own workspace (the project for Main, its
Worktree for a member; a relative path starts there) and outside `.graphtraj`;
links that resolve elsewhere are refused, and a refusal names only the path.
A rejected call lists every input problem at once, schema and the feature's own
checks together, as `error.errors` items `{path, reason}` under the code
`invalid-input`; fix the file and call again. `describe` repeats this usage.
The `graphtraj-tool` JSON-lines process is an internal host bridge for the
desktop and event delivery, not another model tool. CLI or MCP access alone
does not connect background events or
completion hooks to an existing conversation; those require integration with
the host that owns the session. See
[completion checking](manuals/task-delivery/guide.md#main-completion-checking)
and [recovery](manuals/task-delivery/references/recovery.md).

GraphTraj currently manages one source repository per project. It does not
provide a job queue, automatic crash recovery, or automatic promotion from
`dev` to `main`.

## Optional desktop

The app in [desktop/](desktop/) offers a project graph, recorded
Agent activity, a usage dashboard, shared model connections and project team
configuration.
Select a task and expand chat to read its Agents in parallel columns. Each column
scrolls independently; the bottom scrollbar reaches offscreen Agents. Hide the
sidebar for more room, expand tool results, copy text or pause following new
activity. Returning from another page preserves your reading position.
The project list is stored in `~/.graphtraj/projects.json`; removing an entry
leaves its project files intact. Unavailable records remain explicitly unknown.
The CLI works without
Node or Electron; the desktop is an optional monitoring and configuration window.
It does not provide task execution controls.

For Apple Silicon macOS, extract the ZIP and open `GraphTraj.app` from the
extracted folder to try it; copying it to `/Applications` is optional. Electron
is included, but Python is separate. Install the accompanying GraphTraj and
graftling wheels in a Python environment, and make `graphtraj-tool` available on the app's
launch `PATH` or set `GRAPHTRAJ_TOOL` to that executable. Use the matching CLI
package rather than an older global installation. The macOS build is unsigned.

For the Windows x64 ZIP, install Git, extract the archive, and run
`.\Install-GraphTraj.ps1` from its folder in PowerShell. Then open GraphTraj from
the Start menu and add an existing project. The installer copies the app to
`%LOCALAPPDATA%\Programs\GraphTraj`; Python and Electron are included, so the
extracted archive is no longer needed after installation. Desktop support does
not add Windows execution support to Agent Runtimes that lack it.

On Ubuntu 24.04 amd64, install the package with
`sudo apt install ./graphtraj-desktop_0.1.0_amd64.deb`, then run
`graphtraj-desktop`. The app and its matching Python environment are installed
under `/opt/graphtraj-desktop`.

Open **Global usage** to compare projects, or **Project usage** to filter the
selected project's records by task, Agent or model. Choose a start and end date;
the default covers today and the preceding six local calendar days. Normalized
history is saved under `~/.graphtraj/usage-history` and survives reopening the
app. It contains usage facts, not copies of conversations.

Cache-hit rates are weighted by input tokens. Missing usage—including unrecorded
Main calls—and quantities without a known price stay visible. Date totals exclude
records whose time is unknown; totals cover only the available records.

Cost estimates use bundled prices from the original model vendor, in USD per
million tokens. They are not provider bills, especially for third-party routes.
When historical prices cannot be established, the app labels the estimate as a
current-rate approximation. Unsupported models or unresolved pricing conditions
remain unpriced. The snapshot's official sources are [OpenAI pricing](https://developers.openai.com/api/docs/pricing),
[Astra context rates](https://developers.openai.com/api/docs/models/gpt-6-astra),
[OpenAI cache accounting](https://developers.openai.com/api/docs/guides/prompt-caching)
and [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/).

Open **Settings → Agents & models** to manage Runtime Homes, providers and
models. Refresh models through the Runtime's public interface or add a manual
connection; API keys are referenced by environment variable name only. Login
stays in the original Runtime, and discovering a model does not establish
account access. If discovery is unavailable, follow the displayed client setup
guidance rather than entering credentials into GraphTraj.

Open **Teams & roles** for the selected project to add or rename teams, connect
Agent nodes, select shared models and edit instructions. When deleting a node,
choose whether to remove its branch or reconnect its children; an empty team
can be rebuilt with a new root. Both settings pages provide **Save** to persist
changes once and **Cancel** to discard unsaved edits. Invalid input, write
failures and external changes leave the saved configuration intact and show
the reason; reload to resolve an external change. Agent-initiated configuration
changes still require their existing native authorization. Effort choices use
saved model capabilities when available; otherwise they show the native Runtime
configuration values, with model support explicitly unreported. Reselecting a
model retains its effort. These settings apply to future dispatch; editing them does not stop running Agents.

To run it from a source checkout, install the matching Python GraphTraj version
and make `graphtraj-tool` available on `PATH` (or set `GRAPHTRAJ_TOOL` to its
executable). With Node 22.18+ and a graphical desktop session:

```sh
cd desktop
npm ci
npm exec -- install-electron
npm start
```

Choose **Add project** and select an existing GraphTraj project root. Removing
an entry removes it from the app's list; it does not delete the project.
You can also launch with `npm start -- --project=/absolute/project/path` to
validate and select a project directly. Without it, the saved selection is used.

## More documentation

- [Project setup](manuals/setup-project/guide.md): paths, tracking and resources.
- [Task breakdown](manuals/task-breakdown/guide.md): scope, dependencies and work sizing.
- [Task delivery](manuals/task-delivery/guide.md): execution through integration.
- [Recovery](manuals/task-delivery/references/recovery.md): interruptions, failures and continuation.
- [Research](manuals/research/guide.md) and [concept clarification](manuals/concept-clarification/guide.md): optional methods for your project.
- [Coding Skill examples](examples/coding-skills/README.md): optional development methods, separate from the Runtime installation.

## License

GraphTraj is licensed under the [Apache License, Version 2.0](LICENSE).
