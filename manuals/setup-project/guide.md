---
name: setup-project
description: Establish a project's GraphTraj paths, task tracker, available execution resources and shared conventions while preserving existing choices.
---

# Setup Project

Read the project's existing guidance, layout, Runtime settings, tracker binding
and relevant decisions. Reuse choices already established by the user. A Git
repository can manage Markdown, LaTeX, data or software results; its presence
does not classify the work or select professional methods.

## Probe Runtimes and project integration

Before initializing a new project or taking over an existing one, run
`graphtraj runtimes [--project <dir>]` (or call the read-only `project_runtimes`
feature on the `tasks` MCP tool, omitting `project` or passing a path inside the
server working directory). It works in ordinary directories that have not run
`graphtraj setup` yet, performs no file writes, network calls or model sessions,
and checks native login markers by file existence only without reading
credential contents.

The structured YAML output (pass `--json` for formatted JSON) covers all five supported Runtimes (`antigravity`,
`claude`, `codex`, `dsh`, `pi`) together with the project's `.graphtraj` setup
and `roles.yml` state:

- **`machine`**: whether each Runtime executable and its prerequisites (such as
  `srt`, `node` and `agent_sandbox` for Pi children, or platform limits on
  Windows) are available on this machine, whether a native login marker or
  configured connection exists (`managed_by_client` where login cannot be judged
  statically), and `main_host` / `child_runtime` capabilities.
- **`project_integration`**: which host plugins, hooks, MCP entries, patches or
  Sidecars are already present for the target directory, and warnings when
  recorded Python, `graphtraj-mcp` or Runtime executable paths are missing or do
  not match the active GraphTraj installation.
- **`setup_guide`**: exact commands or configuration snippets bound to the
  active Python interpreter and the target project's absolute path, along with
  the native workspace-trust or approval steps required the first time that host
  opens the directory.

## Establish only missing configuration

Identify the Harness Project Root, Source Repository, document location and
existing GraphTraj configuration. Use the installed `graphtraj` command help
for its setup and doctor options, and `graphtraj --version` for the installed
version. Preserve established layouts and user files; initialization does not
require or install a fixed set of Skills.

### One-command project initialization

`graphtraj setup` (and the `project_setup` MCP feature on `tasks`) can
initialize a repository, wire one or more Main hosts, scaffold initial child
roles, write a starter `AGENTS.md`, record default GitHub backup settings, align
`dev`, and run `graphtraj doctor` in a single command:

```bash
graphtraj setup --yes --init-git \
  --host auto \
  --role researcher=codex:your-selected-model@write \
  --backup-repo auto
```

Key options (all repeatable/optional; rerun safely on existing projects):

- `--project <dir>` / `--source-repository <dir>`: target Harness root and
  Source Repository (defaults to the current directory).
- `--yes` / `-y`: apply without interactive `dev` confirmation prompts (MCP
  `project_setup` uses `apply: true, create_dev: true`).
- `--init-git`: when the target directory has no `.git` or no commits yet,
  initializes Git on `main`, stages initial project files (`.graphtraj/`,
  starter `AGENTS.md`, and host `.gitignore` rules), and creates the initial
  commit on `main` before creating `dev` so both branches start aligned
  (requires Git `user.name` and `user.email`). Without `--init-git`, setup
  requires an existing Git repository with at least one commit.
- `--host auto|claude|antigravity|codex|dsh|pi` (repeatable): configures the
  selected Main host(s) deterministically, copies the entry Skill
  `SKILL.md` to `.agents/skills/graphtraj/SKILL.md` (and
  `.claude/skills/graphtraj/SKILL.md` for Claude Code), and idempotently adds
  local host files to the repository root `.gitignore`. Even when `--host` is
  omitted or `--host auto` finds no active host markers, `graphtraj setup`
  materializes all delivered method guides under `.agents/manuals/` (tracked by
  `.agents/manuals/.graphtraj-managed`), writes the single entry Skill
  `.agents/skills/graphtraj/SKILL.md` (never adding extra `/xxx` skills), and
  adds `.agents/manuals/` and `.agents/skills/graphtraj/` to root `.gitignore`.
  Unmodified GraphTraj-managed manuals and entry Skills refresh automatically
  across `graphtraj` upgrades on re-running `setup` and at Main MCP host
  startup while preserving any user-edited file (tracked by SHA-256):
  - `auto`: inspects host environment markers (`ANTIGRAVITY_*`, `CLAUDECODE` /
    `CLAUDE_CODE_*`, `CODEX_*`, `DSH_*`, `PI_*`); in a plain terminal without
    markers it reports a notice without failing setup.
  - `claude`: writes `.mcp.json`, `.claude/settings.local.json`, plugin files,
    entry Skill, and `.graphtraj/claude-host/config.json`.
  - `antigravity`: writes `.agents/plugins/graphtraj/`, entry Skill, and
    managed Sidecar unless `--no-sidecar` (or on platforms without Sidecars).
  - `codex`: merges `[mcp_servers.graphtraj]` into `.codex/config.toml`,
    merges `SessionStart`/`Stop`/`SessionEnd` completion-check hooks into
    `.codex/hooks.json`, and copies the entry Skill.
  - `dsh`: writes `.graphtraj/dsh-main.patch.yml` with `finishCheck: true` by
    default (`--no-dsh-finish-check` to disable), copies the entry Skill, and
    prints the `dsh --patch` launch command.
  - `pi`: copies the entry Skill and prints the `pi -e <extension.mjs>
    --graphtraj-finish-check` launch command.
- `--role <name>=<spec>` (repeatable): declares or merges child role presets in
  `roles.yml` and adds each role at the root of `role_tree` (`<name>` may be a
  top-level name or `<group>.<role>`). Supported forms are
  `<name>=<runtime>/<provider>/<model_key>[@read|@write]` (sets `connection`)
  and `<name>=<runtime>:<model_id>[@read|@write]` (sets `runtime` and `model`;
  default access is `write`). When no `--role` is given and `roles.yml` is
  missing or empty, setup copies a valid `${HOME}/.graphtraj/default-roles.yml`
  if present.
- `--agents-md / --no-agents-md` (default `--agents-md`): writes an editable
  starter `<harness_root>/AGENTS.md` when absent (pointing to project-local
  `.agents/manuals/task-breakdown/guide.md` and `.agents/manuals/task-delivery/guide.md`,
  reminding Main to use MCP `tasks` `describe` instead of CLI `--help`, await
  pushed host notices instead of scheduling polling timers, and inspect member
  progress before calling `task_extend_budget`); never overwrites an existing
  file or symlink.
- `--backup-repo <owner/name|auto>` and `--backup-host <host>`: persists an
  optional top-level `backup:` block (`repository`, `host`, `overview_issue`)
  in `config.yml` for one-way GitHub Issue backup. Passing `auto` parses
  `git remote get-url origin` (SSH or HTTPS) and records a non-fatal warning if
  no suitable `origin` remote is configured.
- `--sync-dev / --no-sync-dev` (default `--sync-dev`): after setup applies,
  fast-forwards a clean `dev` Integration Worktree when `dev` is strictly
  behind Source Repository `HEAD`, and reports `fast-forwarded`,
  `already-up-to-date`, or `skipped` (when `dev` is dirty or has diverged).

After applying, `graphtraj setup` runs `graphtraj doctor` automatically and
includes its summary in the output. `graphtraj uninstall --project <dir>`
symmetrically removes unmodified GraphTraj-managed files under
`.agents/manuals/` and `.agents/skills/graphtraj/` (preserving user-edited
files with a reminder) along with GraphTraj entries in project
`.codex/config.toml` and `.codex/hooks.json` (never touching `~/.codex/`).

Commit the initial documents and configuration on the Source Repository's main
branch before running `graphtraj setup` (or use `--init-git` on a fresh
directory): Agents start from the `dev` Integration Worktree, which does not
see main-branch commits made after setup until they are fast-forwarded or
merged into `dev` (for example `git -C <dev worktree> merge --ff-only main`, or
re-running `graphtraj setup --yes` with `--sync-dev`). `graphtraj doctor`
warns, without failing, while the checked-out or default branch has commits
`dev` does not contain.

The document location (`paths.docs`) holds Main's Project Documents, such as
specifications, which delegated Agents read but cannot change. Setup creates
it. A single repository (`paths.project_root: .`) defaults to
`paths.docs: .graphtraj/docs`; `.graphtraj/.gitignore` keeps that directory
visible to Git so it can be committed with the configuration. The repository's
own `docs/` is then ordinary source that Workers create, edit and commit as
deliverables. A separate Harness with the repository in a subdirectory defaults
to `paths.docs: docs` at the Harness root, and each Worktree shows those
documents as a read-only `docs` link. Setup keeps the `paths.docs` an existing
configuration declares. When a single repository still declares
`paths.docs: docs` and Workers should change its `docs/`, move the Project
Documents to `.graphtraj/docs` (or another directory, such as `specs`), change
`paths.docs` to match, rerun setup, and delete any `docs` link an earlier setup
left in the dev Integration Worktree.

Resolve missing choices that change project behavior or access. Ordinary path
and wording details can follow existing conventions. Do not ask an answered
question again or make an optional preference a prerequisite for setup.

- **Tracker:** retain the project's existing binding. If absent, establish where
  the user wants tasks and dependencies recorded; a remote suggests a provider
  but does not choose it. Record its actual creation, update and lookup workflow
  using the selected tool or local-file convention. Keep stable task identities,
  completion criteria and artifact dependencies. Native dependency links are
  useful where supported; readable input references suffice otherwise.
  GraphTraj requires every Task added after the first to consume an existing
  result; only Tasks the user names as standing independent lists go in the
  GraphTraj configuration's `task_graph.exempt_tasks` (see
  [Causal inputs and connection](../task-delivery/references/command-inputs.md#causal-inputs-and-connection)).
- **Execution resources:** preserve the user's models, providers, permissions,
  budgets and Runtime settings. Record the roles and allowed dispatch tree the
  user actually selects, including a single participant when appropriate. No
  leader, coder, reviewer or dedicated acceptance role is universally required.
  Optional `execution_budget.require_human_approval` in `config.yml` defaults to
  `false` so unattended runs can extend budgets incrementally via
  `task_extend_budget` without modal popups; set it to `true` to require native
  host review on live budget extensions and positive-minute `approved_recovery`.
- **Instructions and Skills:** reference selected external role instructions and
  use the Runtime's supported Skill discovery or explicit selection. GraphTraj's
  general methods may be selected independently. Professional methods are the
  user's optional resources, not a catalog this setup installs or routes by
  domain. Keep content selection separate from the task completion protocol.
- **Shared language:** follow existing glossary and decision locations. Use
  [concept-clarification](../concept-clarification/guide.md) when a real term or
  relationship needs clarification. A missing glossary alone is not a problem;
  create records only for content the work actually needs.
- **Project conventions:** preserve document ownership, result locations,
  acceptance responsibilities and tracker labels. Establish missing conventions
  needed by this project without introducing a standard team or review process.

## Host Claude Code Main

`graphtraj claude-host --project <dir>` previews the Claude Code host files and
`--write` writes them; `python -m graphtraj.runtimes.claude.host configuration`
remains the equivalent module entry. Without `--claude`, it records every Claude
Code executable found on this machine, the CLI and the macOS Claude Desktop App
binary alike, and it also installs the entry Skill
`.claude/skills/graphtraj/SKILL.md` matching the installed GraphTraj.
`graphtraj runtimes` reports the executables found and whether the recorded ones
are current; a recorded Desktop App binary that an App update moved to another
slot of the same `claude-code-fixed` directory counts as current, as the host
accepts it.

The generated files hold this machine's absolute paths or local host bindings.
Add them to `.gitignore` instead of committing them to a shared repository:
`.mcp.json`, `.claude/settings.local.json`,
`.claude/skills/graphtraj-claude-host/`, `.claude/skills/graphtraj/` and
`.graphtraj/claude-host/`. After writing them, restart the Claude Code CLI
process or quit and reopen the Claude Desktop App; a new session tab does not
load `.mcp.json` or the plugin hooks.

A call refused by the Claude Code plugin's permission check (`tool.check`) never
reaches the host, so `.graphtraj/claude-host/host.log` has no record of it; read
the tool error in the Claude Code session and check the plugin with `/plugin`.

## Share Runtime connections across projects

Use `graphtraj connections` or the `runtime_connections` tool to inspect,
preview, save or discover the user catalog at `${HOME}/.graphtraj/connections.yml`
(the desktop settings interface uses the same operations with `scope: user`).
Consult command help or the selected tool schema for the complete field list.

The catalog has `version: 1` and a `runtimes` mapping. Each named entry selects
`runtime` (`codex`, `pi`, `dsh` or `claude`), an optional absolute `home`, and
`providers`. Providers share that Home and define `models`, along with optional
`base_url` and `api_key_env` fields. Each model entry carries its native `id`,
`source` (`native` or `manual`), and optional display `alias` and
`supported_efforts`. For a gateway model absent from a Runtime's native list—for
example behind a Claude or Codex gateway—declare it under that provider's
`models` with `source: manual`.

A Codex provider without `base_url` or `api_key_env` resolves by name and must
be either a built-in provider or defined in that Home's `config.toml`. With
either override set, GraphTraj writes its own Codex provider entry while keeping
the catalog provider name in the launch record.

A DSH provider without `base_url` maps to the provider ID served by the
installed DSH (such as `opencode-go` or `openrouter`), keyed only by its
`api_key_env`; `deepseek-official` retains DSH's DeepSeek route and default key.
A DSH provider with `base_url` remains a Messages endpoint behind DSH's DeepSeek
route. Discovery and dispatch reject any DSH provider not served by the
installed DSH, or any provider other than `deepseek-official` lacking
`api_key_env`.

Sign in through the original Runtime first. Discovery queries public metadata
without inference, so a listed model is not proof of account access or
available credit. You can discover a Runtime entry's whole catalog, or pass
`provider` to query a single provider using the `base_url` and key variable
declared on that entry; results also come back grouped by provider. Manual
connections accept environment variable names only, never key values. Custom Pi
endpoints and providers registered by Pi extensions require `base_url` and a
supported `api` (`openai-completions`, `openai-responses` or
`anthropic-messages`); an extension-only provider without `base_url` and `api`
cannot be launched directly as a sandboxed Pi worker. For Pi credentials,
`api_key_env` (read from the host environment) takes priority; when
`api_key_env` is omitted, GraphTraj projects only the matching named `provider`
entry from the host Pi `auth.json` into a per-execution `0600` file that is
removed on exit, without modifying shared Home files.

Project roles can specify `connection: runtime-name/provider-name/model-key`
instead of inline Runtime, model and connection fields, and pick a separate
`reasoning_effort` from the model's supported values; existing inline roles
stay valid. A `subagents` `create` call may also pass `provider` instead of a
role, selecting the Runtime role whose connection uses that provider. Convert
only the roles the user chooses and keep their other fields. Fresh dispatches
capture the resolved connection and revision, and resumes keep that captured
routing even if the catalog later changes. Use this connection provenance to
identify the provider rather than a Runtime's internal label.

Always read the current catalog and revision before editing, preview the
complete draft, then save with that `expected_revision` through native host
review. To update only selected Runtime entries, pass `changes`
(`--changes-file`) instead of the complete catalog: each named entry is replaced
whole, or removed when set to `null`, in the catalog at `expected_revision`.
Denied review or a changed revision leaves the original catalog intact. Saving
configuration does not start, stop or reconfigure running Agents.

### Claude model versions

For a Claude Code role without a connection, set an official version-pinned
model ID of the form `claude-<family>-<version>`, such as `claude-opus-5-5`,
`claude-sonnet-5-5` or `claude-haiku-5-5`, together with a supported
`reasoning_effort` such as `high`. Otherwise save an explicit model entry with
`graphtraj connections` and reference it from `graphtraj roles organize`.
Discovery queries native catalog metadata and does not test account access.
Floating aliases such as `opus`, `sonnet`, `haiku`, `default` or `claude-opus`
are not version pins, and they and other model IDs require an explicit
connection; `graphtraj doctor` reports such a role. GraphTraj never substitutes
a model or effort.

## Apply and check

Apply authorized configuration and guidance changes using existing project
locations and permissions. Keep concise pointers to the selected tracker,
resources and shared vocabulary rather than duplicating their contents into
multiple files. Preserve unrelated content and native Runtime configuration.

Check configured paths and reference targets, and use the installed project's
configuration diagnostics through the authorized executor. Absence of bundled
Skills does not invalidate a project; malformed settings or inaccessible paths
still need correction. Report the actual changes, successful checks and any
unresolved configuration choices. File creation alone does not demonstrate that
an Agent can execute under the chosen Runtime and permissions.
