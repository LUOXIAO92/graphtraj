# GraphTraj

**English** · [简体中文](README.zh-CN.md) · [日本語](README.ja.md)

GraphTraj coordinates Agent work in your own project. It tracks which tasks
need which results, runs the Agents you configure, and keeps the submitted
versions, decisions and execution history together.

Long-horizon work—such as multi-week scientific research or multi-stage
software delivery—breaks down when project memory lives only inside a single
chat session. Context compaction erases why earlier ideas were rejected or
failed in experiments, a finished turn gets mistaken for verified completion,
and hitting model quota or switching hosts traps progress inside one
conversation buffer.

GraphTraj externalizes project memory on disk across four linked local
records—**Task Graph × Worldline × Unified Session Trace × Git** (under
`.graphtraj/` and `.git/`). Your **Main Agent** owns dialogue, decisions, task
breakdown and acceptance, while **child Agents** execute tasks in isolated Git
Worktrees—one task at a time or in parallel across ready branches. Because the
state lives in your repository rather than chat text, another Agent or host can
continue the project without re-explaining past work or repeating dead ends.

![Externalized project memory across Task Graph, Worldline, Unified Session Trace, and Git](guides/assets/06-4d-project-memory-blueprint.svg)

## Core concepts

### 1. Externalized project memory & RL / OPD-ready Unified Session Traces

Instead of relying on summarized chat transcripts, GraphTraj keeps four
connected project records on disk:

- **Task Graph (`.graphtraj/`)** tracks open work, dependencies, `cancelled`
  proposals that were ruled out before spending compute, and `integrated`
  deliverables. Multi-task stages group under local Summary Tasks (registered
  individually or atomically in a batch via `task_register`), allowing parallel
  frontier exploration while enforcing convergence when a stage completes or
  advances. Completed history folds out of the default view so active context
  stays small, while remaining queryable anytime with
  `graphtraj task graph --view full` and optionally mirrored one-way to GitHub
  Issues at three scales (Macro Overview, Meso Local Summary DAG, and Micro
  1-hop neighborhood) via `graphtraj task backup`.
- **Project Worldline** records an append-only timeline of graph revisions,
  dispatches, submissions, acceptance decisions and integrations.
- **Unified Session Trace** normalizes conversations across supported Runtimes
  (Claude Code, Codex, Antigravity, Pi, DSH) into one Session v5 event log
  ([interface](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md),
  [per-Runtime status](https://github.com/LUOXIAO92/graftling/blob/main/docs/status-and-limits.md))—preserving
  recorded native message/tool causal order, `native` provenance, explicit
  `missing` reasons, fork prefix cuts, compaction boundaries, disjoint
  token/cache usage, and `encrypted` reasoning/signature blocks. Without
  requiring a separate trajectory format, the same event log retains
  append-only fields designed for **RL post-training and On-Policy Distillation
  (OPD)**:
  - `score` — event-, attempt-, or token-level rewards and rubric evaluations
    with explicit producer provenance (`native`, `recomputed`, `supplemented`);
  - `logprobs` — distinguishing `raw` vs. `sampled` (`temperature`, `topP`,
    `topK`) distributions with zero-based `position`, `tokenId`, and UTF-8 byte
    `span` alignment (enabling rollout vs. teacher-`recomputed` logprob
    alignment for RL and OPD);
  - `derived` — teacher or local-model supplemented content linked to context
    events without overwriting original events or `encrypted` ciphertext.
- **Git & Task Worktrees** isolate in-progress work per task and merge accepted
  results into `dev`, keeping your primary checkout on `main` clean.

![Long chat drift vs. GraphTraj externalized memory](guides/assets/02-before-after-blueprint.svg)

### 2. One Main coordinator, one child or parallel teams

Your **Main Agent** runs in the interactive CLI or editor you already use,
staying focused on user conversation, scope decisions, live task-graph updates
and result acceptance rather than filling its context window with raw trial
runs.

For execution, a single child role (`1-Agent Team`) is enough to carry a
multi-week research or engineering project steadily task by task—not every kind
of work needs a multi-role coding or review pipeline. Whenever independent
tasks become `ready` together, Main can dispatch them in parallel across
isolated `.agent-worktrees/` within your concurrency and budget limits.

![Main coordinates decisions while one child or parallel teams execute](guides/assets/07-solo-vs-parallel-blueprint.svg)

### 3. Explicit acceptance and validated integration

Finishing an Agent turn does not by itself complete a task:

1. **Define the work.** Register tasks with completion criteria and
   dependencies on the results they need.
2. **Run ready tasks.** Configured Agents work in isolated Task Worktrees.
   Independent tasks can run in parallel within the project's concurrency and
   budget limits.
3. **Assess the result.** An Agent submits a committed version and evidence
   (`submit_result`), and its authorized parent accepts it or requests a
   correction (`decide_result`).
4. **Integrate.** Accepted results are merged and validated in `dev`
   (`task_integrate`). Passing integration satisfies dependencies and unlocks
   downstream work.

![Task delivery lifecycle from submission through acceptance and dev integration](guides/assets/01-delivery-loop-blueprint.svg)

## Long-horizon research scenarios

Scientific research spans surveys, mathematical or reward design, exploratory
code, diagnostic baselines, scaling or ablation studies, and paper synthesis.
Along the way, two distinct kinds of negative outcomes must stay visible rather
than disappearing into compacted chat history:

- **Vetoed proposals (`cancelled`)** stopped during planning—spending zero
  compute while recording why the approach was ruled out so a later session
  does not propose it again.
- **Empirically falsified baselines (`integrated` diagnostic evidence)** whose
  run proves why a naive method fails. Retaining that baseline report and curve
  in `dev` motivates the methodological pivot in the paper while triggering live
  graph revision (`task_register`) to spawn the next tasks.

### Computational physics: 2D U(1) Gauge–Higgs at θ = π

Investigating the critical endpoint of the 2D `U(1)` Gauge–Higgs model at
topological angle `θ = π`:

1. **Task 1 (`integrated`)** surveys field vs. character-basis formulations of
   the `θ`-term (`notes/u1-higgs.md`).
2. **Task 2 (`cancelled`)** rules out analytic continuation from imaginary `θ`
   (`θ² < 0`) before running jobs, recording that smooth continuation misses the
   non-analytic endpoint singularity at `θ = π`.
3. **Task 3 (`integrated` diagnostic baseline)** runs reweighted Monte Carlo,
   confirming exponential phase decay `⟨exp(iθQ)⟩ ~ exp(−cV)` at `θ = π`, and
   integrates the sign-decay report into `dev`.
4. **Live pivot (`Tasks 4–6`)**: Main revises the task graph to register a
   sign-problem-free **Character-Basis Tensor Renormalization Group (TRG)**
   implementation validated against the exact pure-`U(1)` limit (**Task 4**),
   **Ising finite-size scaling and bond-dimension `χ`-fit** (**Task 5**), and
   **paper figures** (**Task 6**) consuming both Task 3's baseline failure and
   Task 5's collapse data.

![Long-horizon physics research DAG for 2D U(1) Gauge-Higgs at theta = pi](guides/assets/05-research-dag-blueprint.svg)

### Multimodal LLM + RL: Grounded GRPO vs. shortcut learning

Training a vision-language model with Group Relative Policy Optimization (GRPO)
without collapsing visual grounding:

1. **Task 1 (`integrated`)** audits reasoning failures and curates ground-truth
   region boxes (`data/boxes.parquet`).
2. **Task 2 (`cancelled`)** vetoes training a separate 7B step-level PRM before
   allocating GPUs due to step-label cost and reward gaming.
3. **Task 3 (`integrated` diagnostic baseline)** runs answer-only GRPO and
   uncovers a shortcut divergence: final answer accuracy rises while bounding-box
   IoU drops to `0.18`. Its learning curve and config merge to `baselines/` in
   `dev` to serve as Figure 2's motivation without entering the main training
   recipe.
4. **Live pivot (`Tasks 4–6`)**: Main spawns a controlled single-variable pivot
   adding a **continuous soft BBox-IoU bonus** (**Task 4**, lifting both answer
   accuracy and grounding IoU to `0.74`), a **hyperparameter-aligned ablation on
   MathVista** (**Task 5**), and **paper synthesis** (**Task 6**).

![MLLM + RL research DAG catching shortcut learning and pivoting cleanly](guides/assets/08-mllm-rl-research-blueprint.svg)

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
Start from an existing Git repository on `main`, or pass `--init-git` to
bootstrap a brand-new directory with an initial commit on `main` and an aligned
`dev` Integration Worktree.

### Let your Agent set it up for you

You do not need to memorize host flags or YAML fields by hand. GraphTraj never
reads, copies, or stores logins or API keys—even `base_url` and `api_key_env` on
roles are optional overrides. Once you have signed in or added providers inside
Claude Code, Codex, Pi, DSH, or Antigravity yourself, your existing Agent can
handle installation, read-only Runtime probing (`graphtraj runtimes`), project
initialization, host wiring, and `.graphtraj/roles.yml` setup end to end:

```text
Read https://github.com/LUOXIAO92/graphtraj (README.md and manuals/setup-project/guide.md).
Install GraphTraj + Graftling with uv, run `graphtraj runtimes` to see which Runtimes I already
have available, initialize this repo with `graphtraj setup`, attach my current host, draft
`.graphtraj/roles.yml` using my signed-in Runtimes, and verify with `graphtraj doctor`.
```

Only Runtime sign-in and your host's workspace-trust prompt stay in your hands.

### Manual CLI steps

Install GraphTraj and Graftling together into one uv tool environment:

```sh
uv tool install --managed-python \
  --with "graftling @ git+https://github.com/LUOXIAO92/graftling.git" \
  "git+https://github.com/LUOXIAO92/graphtraj.git"
cd /path/to/your-project
graphtraj setup --yes --init-git --host auto --backup-repo auto \
  --role researcher=codex:your-selected-model@write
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

Without `--yes`, `graphtraj setup` previews its plan and asks before creating
the `dev` branch. With or without `--host`, setup materializes the delivered
method guides under `.agents/manuals/` and the single `/graphtraj` entry Skill
at `.agents/skills/graphtraj/SKILL.md` (adding both to root `.gitignore`,
auto-refreshing unmodified managed copies on `setup` and Main MCP host startup
while preserving user edits, and cleaning them up symmetrically on
`graphtraj uninstall`). With the flags above it also initializes Git on `main`
if needed (`--init-git`), creates an aligned `dev` Integration Worktree
(`--sync-dev`), writes starter `AGENTS.md` pointing to `.agents/manuals/`
(never overwriting an existing one), scaffolds child roles (or copies
`~/.graphtraj/default-roles.yml` when present), wires the selected Main host
(`--host auto|claude|antigravity|codex|dsh|pi`) and root `.gitignore` rules,
records optional GitHub backup settings (`--backup-repo`), and runs
`graphtraj doctor` automatically. Inside MCP, `tasks` `describe` resolves
`manual_ref` workspace-first to `.agents/manuals/...` and returns
`input_schema` and `examples` in one call for executable features (`schema:
true` returns `input_schema` only). Re-running setup preserves existing
configuration and history; see the [setup guide](manuals/setup-project/guide.md)
for all options and layouts.

## Connect your main Agent

Your main Agent runs in the host you already use. `graphtraj setup --yes
--host <host>` (or `--host auto`) wires any supported host, copies the entry
Skill, and maintains root `.gitignore` rules; each host also has direct
commands and details in its guide:

| Host | One-command setup / direct host integration | Guide |
| --- | --- | --- |
| Codex | `graphtraj setup --yes --host codex` merges `[mcp_servers.graphtraj]` into `.codex/config.toml` and hooks into `.codex/hooks.json`; an interactive `codex` on Codex's shared background server receives notices as host events | [Codex](guides/hosts/codex.md) |
| Claude Code | `graphtraj setup --yes --host claude` (or `graphtraj claude-host --write`) writes `.mcp.json`, a project plugin and the entry Skill | [Claude Code](guides/hosts/claude-code.md) |
| Google Antigravity | `graphtraj setup --yes --host antigravity` (or `python -m graphtraj.runtimes.antigravity.host configuration --write`) writes the workspace plugin under `.agents/plugins/graphtraj/` and, unless `--no-sidecar`, GraphTraj's Sidecar in Antigravity's config directory (default `~/.gemini/config`) | [Antigravity](guides/hosts/antigravity.md) |
| Pi | `graphtraj setup --yes --host pi` copies the entry Skill and prints `pi -e <extension.mjs> --graphtraj-finish-check` | [Pi](guides/hosts/pi.md) |
| DSH | `graphtraj setup --yes --host dsh` (or `python -m graphtraj.runtimes.dsh.main_entry patch --finish-check --write ...`) writes `.graphtraj/dsh-main.patch.yml`, then run `dsh --patch` | [DSH](guides/hosts/dsh.md) |

Here, `python` is the Python inside GraphTraj's environment. A project has one
Main at a time, and any supported host can
[continue](guides/hosts/README.md#continuing-main-from-any-runtime) it. The
optional [GraphTraj Skill](skills/graphtraj/SKILL.md) introduces the workflow;
installing the Skill alone does not register the tools.

![Keep your Main host and configure single-role or multi-Runtime child teams](guides/assets/03-multi-runtime-blueprint.svg)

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
roles. You can also set `instructions` to a UTF-8 role file. Fields like
`base_url` and `api_key_env` are optional overrides: once you have signed in or
added a provider inside Claude Code, Codex, Pi, DSH, or Antigravity, roles call
it directly with just `runtime` and `model` (and your Agent can write or update
`.graphtraj/roles.yml` for you). Share models across projects with
[`graphtraj connections`](manuals/setup-project/guide.md#share-runtime-connections-across-projects);
see [Child Runtimes](guides/runtimes.md) for each Runtime's prerequisites.

Next, start from an agreed task, for example:

> Use GraphTraj to register and deliver this research task: [agreed scope].
> Use the researcher role, retain the sources with the document, and show me
> the result and any remaining work.

Tasks belong to your local project under stable local IDs. Supply the accepted
scope and completion criteria; a GitHub Issue URL works as a source reference,
not as the task's identity.

## Inspecting state from the CLI

GraphTraj keeps the original inputs, reports, native Session records and
project event history so you can inspect or continue work from any terminal:

```sh
graphtraj task graph          # Open work with folded history (add --json or --export-revision <path>)
graphtraj task extend-budget  # Add minutes incrementally to an active Task after inspecting progress
graphtraj task backup         # One-way sync of Task Graph & Macro Overview to configured GitHub repo
graphtraj sessions clean      # Preview fail-closed cleanup of attributed native Runtime sessions (--apply to run)
graphtraj runtimes --json     # Probe local Runtimes and project host integration as structured JSON
graphtraj worldline read      # Recorded project events (JSONL, or --json for one JSON document)
graphtraj uninstall           # Preview cleanup of GraphTraj host files and user-dir residue (--yes to apply)
```

![Host prompts alongside YAML and JSONL CLI state inspection](guides/assets/04-terminal-workflow-blueprint.svg)

To inspect the Agent tree and current activity, use the `subagents` tool (or
the `subagents` CLI). Pass `--view full` to `graphtraj task graph` to list every
Task, `--task-id <id>` to narrow the scope, `--details <id>` for definitions
and execution facts, or `--export-revision <path>` (MCP `export_file`) to write
a clean `task_revise`-compatible JSON file for local `python`/`sed` edits;
`task_revise` also supports partial-field patches on existing Tasks, and CLI
`--*-file` options accept both `.json` and `.yml`/`.yaml` while `--json`
emits structured JSON across core commands (see `--help` for all options).
`task_extend_budget` adds minutes incrementally without interrupting running
workers (unattended by default; set `execution_budget.require_human_approval:
true` in `config.yml` to opt into native host review) and requires a concrete
progress reason after inspecting member status or reports. `graphtraj uninstall` supports `--project <dir>` (default: current
directory, including already-deleted paths), `--orphans` (missing projects) and
`--global` (all GraphTraj Sidecars and `~/.graphtraj/`). It previews without
writing unless `--yes` is passed, leaves `<project>/.graphtraj/` untouched, and
only lists user-maintained host files as read-only reminders.
`graphtraj sessions clean` (MCP `session_cleanup`, dry-run by default; pass
`--apply` to execute) removes only historical native Runtime sessions positively
attributed to this project's ephemeral checkers/probes or retired/cleaned-Task
children while unconditionally protecting Main sessions, active/standby members
of unfinished Tasks, unattributed user conversations, GraphTraj Traces and
Session v5 archives.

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
