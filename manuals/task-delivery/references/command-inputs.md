# Delivery operation inputs

Use MCP `subagents` / `tasks`, following the delivery guide. Call MCP `tasks`
`describe` on any executable feature to obtain its `input_schema`, `examples`,
and workspace-first `manual_ref` in one call (pass `schema: true` for
`input_schema` only), then execute with structured arguments. The
installed schema defines the supported fields: `subagents` handles Agent
communication and execution, while `tasks` handles Task policy, participation
and delivery. A duplicate control route in the environment is a defect, not an
ownership rule. Always read current Task state before making updates. The CLI
examples below apply only when that MCP entry is unavailable or failing; use
block-style YAML for fallback files.

| Outcome | MCP feature |
| --- | --- |
| Register / inspect / revise Tasks | `task_register` / `task_graph` / `task_revise` |
| Extend a Task execution budget | `task_extend_budget` |
| Record readiness / complete a non-file Task | `task_update` / `task_complete` |
| Dispatch Task participation | `tasks`: `swarm` |
| Communicate / observe Agent hierarchy | `subagents`: `send` / `status` |
| Wait / interrupt / resume / retire Agents | Discover the needed `subagents` feature |
| Handle native Agent permission requests | `subagents`: `requests` / `reply` |
| Deliver / read reports | `submit_report` / `session_reports` |
| Read or search another project Session's history | `subagents`: `session_read` (the last 5 conversation events by default; `start`/`stop` slice, `content`, `search`). `tasks` `session_read` is transitional and forwards to it |
| Submit / decide a result | `submit_result` / `decide_result` |
| Repair Task authorization / accounting | Discover the needed `tasks` recovery feature; Agent execution remains in `subagents` |
| Clean attributed historical native Runtime sessions | `tasks`: `session_cleanup` (preview by default; `apply: true` executes) |
| Integrate / clean up | `task_integrate` / `cleanup` |

Discover migration and host-maintenance capabilities when needed. An absent MCP
feature can justify its public CLI fallback; all other operations stay on MCP.

## Pass long arguments in a file

MCP discovers available features first and returns a feature's schema only when
requested. For long payloads, write the arguments object once to a UTF-8 JSON
file (at most 1 MiB) and pass `arguments_file` to `execute`—either instead of
or alongside `arguments` (inline `arguments` replace the file's top-level
fields).

The file must sit inside the caller's own workspace (the project root for Main,
its Worktree for a member; relative paths start there) and outside
`.graphtraj`. Links are resolved first, and any path resolving elsewhere is
refused with only the path named.

A rejected call returns `invalid-input` with every schema and feature-level
input problem listed together in `error.errors` as `{path, reason}` items. Fix
the file and call again; `describe` repeats this usage.

CLI `--*-file` options (`--task-file`, `--revision-file`, `--completion-file`,
`--state-file`, `--event-file`, `--request-file`, `--facts-file`,
`--change-file`, `--catalog-file`, `--changes-file`) uniformly accept both
`.json` and `.yml`/`.yaml` files. Pass `--json` to `graphtraj task`
subcommands (`graph`, `members`, `revise`, `complete`, `update`, `backup`,
`extend-budget`), `graphtraj sessions clean`, `graphtraj runtimes`,
`graphtraj roles organize`, or `graphtraj worldline read` to emit structured
JSON instead of YAML or JSONL.

`worldline_append` (and `graphtraj worldline append --event-file <path>`)
persists the complete event on disk (readable via `worldline_read` /
`worldline_render`) and returns a compact server receipt containing only
`event_id`, `captured_at`, `event`, and (when present) `task_id`, without
echoing caller-supplied body fields back into the context window.

The `graphtraj-tool` JSON-lines process is an internal host bridge for the
desktop app and event delivery, not another model tool.

## Register a missing Task (single or atomic batch)

Execute MCP `task_register` with either **one Task definition** (returning
`{"task_directory", "has_execution_budget"}`) or an **atomic batch**
`{"tasks": [<Task definition>, ...]}` (returning `{"tasks": [{"task_id",
"task_directory", "has_execution_budget"}, ...]}`). Batch registration validates
the full combined graph—including intra-batch `parent_id` and `dependencies`
references, duplicate `task_id` checks, `dependency_artifacts`, local Summary
hierarchy rules, causal connectivity, and cross-stage convergence—and rolls back
every directory and Worldline event if any check or write fails. CLI fallback
`graphtraj task register --task-file <path>` accepts either a single-Task YAML
mapping (echoing the registered directory) or a `{"tasks": [...]}` YAML mapping
(echoing the batch result as YAML).

Each Task definition provides:

- `task_id`: stable Task ID.
- `task_name`: Task name.
- `source`: a nonempty reference to the accepted work, such as `local:task/12`
  or an external Issue URL. It does not determine the local Task ID.
- `title` and `body`: complete accepted Task, including acceptance criteria.
  A Task that Agents will execute starts its `body` with the execution budget
  front matter below; a Task completed with the user's assistance, without
  dispatched Agents, may omit it. A Summary Task that owns children must NOT
  carry an `execution_budget`. Swarm dispatch onto a registered Task without a
  budget is refused before any Session starts.

  ```yaml
  ---
  difficulty: medium
  difficulty_reason: Two modules interact and need a cross-module regression check.
  execution_budget:
    estimated_minutes:
      total: 60
    planned_sessions:
      team_leader: 1
      engineer: 1
    correction_rounds: 2
    estimation_note: Includes one review round and its validation.
    on_exceed: Keep the elapsed time and results; report the missing work and the extra time needed.
  ---
  ```

  `difficulty`, `difficulty_reason` and every `execution_budget` key shown are
  required; `difficulty` and `difficulty_reason` are free text without a fixed
  scale. With a valid `roles.yml`, each `planned_sessions` key must name a
  configured role (`-`, `_` and a `<group>.` prefix are ignored when matching);
  otherwise registration is refused with the configured role names. Other
  front matter, such as a misspelt `execution-budget`, is refused. The result
  reports `has_execution_budget`, as do `task_graph` entries. See
  [Task Breakdown](../../task-breakdown/guide.md) for each key.
- `dependencies`: prerequisite Task IDs, registered first. Once the project
  has a Task, every new Task, including a summary and the starting child
  inside it, lists the Tasks whose results it consumes and stays connected to
  the existing graph; see [Causal inputs and connection](#causal-inputs-and-connection).
- `dependency_artifacts`: required object mapping each ID in `dependencies` to
  the concrete deliverable consumed from it; `{}` when `dependencies` is empty.
  See [Dependency artifacts](#dependency-artifacts).
- `schema_version: 2`, `parent_id`, `disposition`, `replaced_by`, and
  `retirement_reason`: explicit task relationships and retirement facts.
  `parent_id: null` means a confirmed project root. Active tasks use
  `disposition: active`, `replaced_by: []` and `retirement_reason: null`.
  Superseded tasks name their direct replacements and reason; cancelled tasks
  have a reason and no replacements. Both retain their parent.

Describe MCP `task_graph` for the common task projection schema.
The default graph expands open work in the caller's Task, or the whole project
for Main, with its necessary inputs, and folds completed history into summaries.
Open top-level Tasks stay listed. A finished top-level Task that this work
reaches is a coarse node with only `task_id`, `title`, `status`, `outcome` and
`dependency_artifacts`;
the other finished top-level Tasks are only counted, by outcome, in
`history`. Use `--view full` to list
all Tasks, `--task-id <id>` to select another scope, `--details <id>` to include
full definitions and execution facts, or `export_file` (CLI `--export-revision <path>`)
together with `details` or `task_id` to write a clean `task_revise`-compatible
JSON file inside the workspace and outside `.graphtraj` (omitting read-only
runtime fields such as `status` and `worktree`). The returned document includes
`exported_file` with the resolved path so you can edit it locally with `python`
or `sed` and pass it directly back to `task_revise(arguments_file=...)` or
`graphtraj task revise --revision-file <path>`. Each dependency edge of the default graph
has `artifact`: the recorded deliverable, or for an edge folded from several
dependencies their distinct deliverables in Task ID order joined by ` · `;
`null` when none is recorded.
Children, progress and `active` are derived. Existing Tasks use their
`current_definition`. Every definition version, including the initial text, is
a read-only file `definitions/<event_id>.md` in the Task directory, named by the
Worldline event that recorded it (`task-registered` for the initial text,
`task-graph-revised` for a revision). Event IDs are capture times such as
`20261122T021401.150004+0900`, so names sort oldest to newest. Read the current
version through `current_definition` in `task.yml` or `task_graph --details`,
never by choosing a file name. Do not register an existing Task again.

For a project retaining the old Ticket format, complete the explicit migration
before adopting the Task interfaces. Keep the old installation with its old data
until the cutover; installing a CLI alone does not upgrade an already-running
host. Normal Task operations use the current format rather than old field or
command aliases. Migration must preserve actual relationships; an unknown parent
cannot be silently changed to a confirmed root.

### Migrate a retained Ticket project

Use the candidate's `graphtraj migrate-tickets` command on a representative
project copy first, then verify the converted objects and relationships through
the new public Task entries. The command converts explicit structural fields,
event names and state paths, including `state/tickets` to `state/tasks`,
`ticket.yml` to `task.yml`, and `ticket.md` to `task.md`. User text and native
Runtime content retain their original meaning.

Stop project writers before the actual cutover. The command retains a backup
under `.graphtraj/backups` and restores the previous data if conversion fails.
Keep the matching old installation available with that backup. A successful
sample is not a full-project migration or permission to switch active Workers;
complete the project's planned full-data validation and coordinated adoption.
If an old definition lacks required relationship facts, resolve those facts from
the retained evidence and record them through the old installation's public
revision operation before conversion. Migration must report unresolved IDs and
leave the old data usable rather than inventing parents or treating them as roots.
The conversion also gives each converted first definition its versioned name
as described below.

### Rename unversioned Task definitions

State written before versioned names keeps each Task's initial text in
`task.md`; Task reads refuse such a Task and name this command. Run
`graphtraj migrate-task-definitions --preview` from the Harness Project Root,
then the same command without `--preview` after project writers stop. Each
`task.md` moves unchanged and read-only to `definitions/<event_id>.md`, using
the Worldline event that created the Task, and `current_definition` is updated
where it named `task.md`. One `task-definitions-renamed` event maps each old path
to its new path, so earlier events that cite `task.md` still resolve. Changed
files and the Worldline are first copied under `.graphtraj/backups`. Running it
again after success reports that nothing remains. A Task without a matching
creation event, with irregular definition files or links, or without
`task.yml`, stops the command before any change.

## Record readiness

Execute MCP `task_update` for a selected pending
Task whose prerequisites have validated integration. Supply:

- `task_id` and `status: ready`.
- Current `active_team_ordinal`, `worktree`, `branch`, and `current_candidate`.
  Preserve these values; all four are null for a new Task.
- `caused_by_event_ids` and `evidence_refs` supporting the authorized caller's readiness decision.

## Revise the graph

Execute MCP `task_revise` with:

- `product_preserving: true`.
- `caused_by_event_ids` and Harness-root-relative `evidence_refs`.
- `tasks`: every affected Task item:
  - **Existing Task (partial or full patch)**: supply `task_id`, the observed
    non-null `current_definition` (optimistic-concurrency check), and only the
    fields that change. Omitted definition fields—including `body`—are inherited
    from the verified stored definition inside the revision lock. When
    `dependencies` changes and `dependency_artifacts` is omitted, artifact
    descriptions for retained dependencies are inherited automatically (supply
    entries for newly added dependencies). Optional `execution_budget_patch`
    (`{"additional_minutes": <positive number>, "revision_reason": "<text>"}`)
    increments `estimated_minutes.total` and updates `revision_reason` in front
    matter while preserving the Markdown prose below `---` byte-for-byte
    (cannot be combined with `body` in the same item).
  - **New Task inside a revision**: set `current_definition: null` and supply
    all 12 registration fields (`execution_budget_patch` is not allowed when
    `current_definition` is `null`).
  - **Zero-retype local edit workflow**: export selected Tasks with
    `task_graph(details=[...], export_file="tmp/rev.json")` (or
    `graphtraj task graph --details <id> --export-revision tmp/rev.json`), apply
    targeted local edits via `python` or `sed`, and submit with
    `task_revise(arguments_file="tmp/rev.json")` (or
    `graphtraj task revise --revision-file tmp/rev.json --json`).
- `reopen_task_ids`: explicitly include completed tasks and affected ancestors
  that must reopen when required work or relationships change.
- Optional `dry_run: true` (or CLI `--dry-run`) validates without writing.
- Optional `completed_input_corrections`: a map from an integrated Task ID to
  the evidence-backed reason for adding already-completed inputs it consumed,
  without reopening it or changing its accepted scope.
- A changed `execution_budget`, or one added to a Task that had none, states
  its reason as `execution_budget.revision_reason` in that task's `body` front
  matter; without it the revision is rejected. Once set, a budget cannot be
  removed by a revision. A new or changed budget is checked like a registered
  one, including its `planned_sessions` roles:

  ```yaml
  ---
  execution_budget:
    estimated_minutes:
      total: 105
    revision_reason: 45 minutes moved to another Task by the recorded decision.
    # remaining existing budget fields unchanged
  ---
  ```

Include definitions whose relationships change and evidence for parentage,
retirement and scope changes. Cancelling a Task whose Team has started follows
[Cancel a Task with a Team](recovery.md#cancel-a-task-with-a-team). A stale definition fails instead of overwriting
newer work. Apply confirmed relations through the native revision, preserving
original definitions and delivery history.

<a id="causal-inputs-and-connection"></a>
### Local Summary hierarchy, causal inputs, and convergence

Once a project has a Task, `task_register` and `task_revise` (including
`dry_run`) refuse a change before writing any file or Worldline event when:

- a Task with children carries an `execution_budget` (or a child attaches to a
  parent that carries an `execution_budget`);
- a second unfinished standalone top-level budgeted Task (`parent_id: null`,
  `status != "integrated"`) is added, or a top-level budgeted Task depends on
  another unfinished top-level Task, instead of grouping multi-task work under
  a local Summary Task (`parent_id`);
- a Task it adds or revises has empty `dependencies`, whether top-level, a
  summary, or a starting child inside a summary;
- such a Task is not connected to the existing graph, counting
  `dependencies`, `parent_id` and `replaced_by` in either direction;
- the revision removes edges so that Tasks connected before become separate; or
- a new top-level stage branches sideways from an older Task behind a completed
  unconsumed frontier stage, or consumes one completed sibling stage while
  leaving a parallel completed sibling stage forked from the same frontier
  unconsumed.

The error names the Task and the reason. Only the start of a graph may omit
`dependencies`: the first Task of an empty project, the first chain of children
under it while no other Task exists, and a direct replacement of such a
starting Task. Tools never fill in `dependencies`.

Untouched older Tasks without inputs do not block reading the graph, state
updates, completion, integration or registering connected new Tasks. To revise
one, add its real inputs; an integrated Task adds already-completed inputs
through `completed_input_corrections`.

A standing independent Task, such as a ledger of occasional low-priority test
failures, is exempt only when the project configuration lists it.
In `.graphtraj/core/config.yml` (`.graphtraj/config.yml` in the older layout):

```yaml
task_graph:
  exempt_tasks:
    - "42"
```

`exempt_tasks` is a list of distinct Task IDs; any other shape makes the
configuration invalid. Tool arguments offer no exemption.

### Dependency artifacts

Every Task definition that `task_register` or `task_revise` writes, including
`dry_run`, carries `dependency_artifacts`. The change is refused before any
file or Worldline event is written, with an `invalid-input` error at each
`dependency_artifacts.<id>` path, when:

- a key is missing for an ID in `dependencies`, or a key is not in
  `dependencies`;
- a value contains a line break or another control character, or has fewer
  than 4 or more than 80 characters after trimming surrounding spaces;
- a value has no letter or ideograph; or
- a value, ignoring case and surrounding spaces, is a placeholder (`none`,
  `null`, `n/a`, `na`, `nil`, `tbd`, `todo`, `temp`, `placeholder`, `artifact`,
  `dependency`, `output`, `result`, `无`, `空`, `待定`, `无产物`, `依赖产物`), a bare
  Task reference such as `#12` or `task 12`, or only an ordering or
  conflict-avoidance reason such as `run after …`, `wait first`,
  `avoid merge conflicts`, `顺序执行` or `避免冲突`.

Name what is consumed: a file or module, a function or protocol interface, a
release package or tag, a standalone report or an environment state.

Tasks stored before this field existed read with `{}`, or with only their
recorded text entries, and stay usable unchanged for the graph, state updates,
result submission and decisions, completion, integration, cleanup and backup.
Revising such a Task writes a new definition, so it must then supply every
artifact.

## Complete a task without a file result

Use MCP `task_complete` for an active v2 task with its own accepted outcome and no
file-delivery history. Supply `task_id`, observed `current_definition`, a
nonempty `reason`, `caused_by_event_ids`, existing `evidence_refs`, and
`cancelled_scope`: a map of each required cancelled task ID to the reason that
scope is no longer required, or `{}` when none applies.

The operation checks required child and dependency results through replacement
chains. Child completion alone does not accept the parent. For a non-exempt
Summary Task with children, at most one active direct child may remain
unconsumed within that Summary when `task_complete` runs: active parallel
branches must converge into a single terminal synthesis, verification, or
acceptance child (or withdrawn branches must be `cancelled`). Tasks with a Team,
worktree, branch, candidate or file-delivery history continue through submission,
acceptance and integration below; `complete` cannot replace those steps.

## Submit and decide a result

The executing Session commits its file results, then uses MCP `submit_result`
to record the exact version. CLI fallback:

```text
graphtraj delivery submit-result --commit <commit> --result-ref <result-path> --completion <statement> [--evidence-ref <evidence-path>] [--unresolved <remaining-work>]
```

Use the Session's assigned report/result destinations and actual task binding.
Keep unresolved work explicit. A report does not substitute for the submission.
For versioned results, `result_refs` must name files or directories present in
the submitted commit. Put retained reports, test logs and installation evidence
in `evidence_refs`; a report stored outside Git is not a committed result path.
Exception: a Session launched with read Worktree access (`worktree_access: read`,
for example an investigator) changes no file, so it may name its own assigned
report, already written with `submit_report`, in `result_refs` in the same
`.state/...` form, alone or beside committed files. Runner takes the access from
the Session's own records: the explicit value in its launch record (DSH
`sandbox: read-only` counts as read), otherwise the role preset its mapping
names; a missing or inconsistent record counts as write. It also checks the
assignment and that the report exists, and retains a copy in the
submission's `evidence_refs`. The commit is still the Worktree `HEAD`. A Session
with write access must name committed files.

Within a managed Session, use MCP with its prepared caller context. If that
entry is unavailable or fails, the public CLI must use the host connection
prepared by the Runner. Both paths verify the same caller and authority.
This does not permit direct access to
private control records or caller-selected identity. A refused or broken prepared
connection must not fall back to executing the operation with broader authority.
Installing a new CLI alone does not establish adoption by an existing Session;
use supported Runner preparation and verify an actual call in that Session.

The authorized caller assesses that version and uses MCP `decide_result`
to record its decision. CLI fallback:

```text
graphtraj delivery decide-result --submission-id <submission-event> --commit <commit> --decision accepted|rejected --reason <reason> --evidence-ref <evidence-path>
```

Use the returned submission identity and real caller authority; a role name or
report filename grants neither authority nor completion. Record `decide_result`
before calling `retire` or `replace` on a member with an undecided current-Round
submission (`retire` refuses with `undecided-submission` while a latest
current-Round submission remains undecided; an already-retired member of the
current active Team still allows its verified direct parent to record
`decide_result`). Preserve previous submissions, decisions and evidence. A
missing acceptance fact must come from its authorized owner, not inferred text
or direct state-file edits.

## Clean attributed native Runtime sessions

Use MCP `session_cleanup` (Main only; `apply: false` by default for a read-only
dry-run preview, `apply: true` to execute, optional `runtimes` list from
`antigravity`, `codex`, `claude`, `dsh`, `pi`) or CLI fallback:

```text
graphtraj sessions clean [--apply | --dry-run] [--runtime <antigravity|codex|claude|dsh|pi>...] [--json]
```

Cleanup is strictly fail-closed and matches only native Runtime sessions
positively proven to be:

- **ephemeral checkers or probes** (`ephemeral_checker_or_probe`): recorded
  under `<runner>/main-sessions/*/checks/*` (when not currently running) or
  carrying a workspace/`cwd` basename prefixed with
  `graphtraj-antigravity-checker-` or `graftling-agy-models-`; or
- **retired or cleaned-Task children** (`retired_or_cleaned_child`): recorded as
  child/member sessions in this project's `.graphtraj` records where the member
  is retired or its owning Task is `integrated` or `cancelled` with its Task
  Worktree already cleaned up.

Every Main session recorded in `<runner>/main-sessions/*/session.yml` or
`continuity.jsonl`, the active caller's own session, every active or standby
member of an unfinished Task or a Task whose Worktree still exists, every live
check, and every unattributed user conversation are unconditionally excluded
(`skipped_protected`) and never modified or deleted. When applied for
`antigravity`, cleanup also removes `~/.gemini/graftling-children` if that
directory exists and holds no remaining native session files. GraphTraj Traces
and graftling Session v5 archives remain untouched.

## Observe the owning host

From a bound root Agent, MCP `parent_status` reads its recorded host
parent's activity and latest turn metadata once. The shared `parent_status`
operation takes `timeout_seconds`, defaulting to zero. A finite positive value,
also available as CLI `--timeout-seconds`, waits for native idle events up to
that duration. Keep the wait within the execution budget. No alias, recipient
or connection override is accepted, and no input is sent to the parent.
Timeout and observation errors are returned as failures, not successful idle
observations. Main and children without a recorded Runtime host parent cannot
use this operation to choose another Session to observe.

## Extend a Task execution budget

Use MCP `task_extend_budget` (Main only) to add a positive increment of minutes
to an active, non-integrated Task without retyping its definition or interrupting
a running worker. CLI fallback:

```text
graphtraj task extend-budget --task-id <id> --additional-minutes <minutes> --reason <reason> [--caused-by <event_id>...] [--resume/--no-resume] [--json]
```

Arguments:

- `task_id`: active, non-integrated Task ID.
- `additional_minutes`: positive finite increment in minutes (`> 0`), added on
  top of existing budget—never a new total.
- `reason`: concrete investigation summary of observed member progress and
  remaining work (trimmed length at least 8 characters; bare placeholders are
  rejected). Inspect `status`, `session_reports`, or `session_read` first.
- `caused_by_event_ids` (optional; CLI repeatable `--caused-by`): unique
  retained Project Worldline event IDs.
- `resume` (optional boolean, default `false`; CLI `--resume/--no-resume`): on a
  live dispatched Task, resume stopped root Sessions while leaving already-running
  roots undisturbed.

Returns `task_id`, `mode` (`"live"` or `"pre_dispatch"`), `initial_minutes`,
`previous_approved_minutes`, `added_minutes`, `total_budget_minutes`,
`elapsed_minutes`, `extension_count`, `stopped_cleared`, `resumed_aliases`,
`already_running_aliases`, and `event_id`. By default
`execution_budget.require_human_approval` is `false` in `config.yml`; set it to
`true` to gate live extensions behind native host review. See
[recovery decisions](recovery.md#extend-a-task-budget-incremental-unattended-by-default).

## Approved recovery

Use MCP `approved_recovery` with the original Session alias, exact repair
reason, permitted work and continuation instruction. CLI fallback:

```text
graphtraj delivery recover <alias> --reason <reason> --instruction <continuation> --allowed-scope <allowed-work> --forbidden-scope <excluded-work> --caused-by-event-ids '["<actual-authority-event>"]' [--additional-minutes <increment>] [--restore-active] [--no-resume]
```

`--caused-by-event-ids` takes one JSON array of strings, such as
`'["event-a", "event-b"]'`, for all actual causal references. The
shared `approved_recovery` operation uses `alias`, `reason`, `instruction`,
`allowed_scope`, `forbidden_scope`, `caused_by_event_ids`, optional
`additional_minutes`, `restore_active` and `resume` with the same semantics.
`resume` defaults to true; CLI `--no-resume` sets it to false for a repair that
must leave the original execution stopped.

This one operation obtains any required human or automatic review and then
executes the approved repair. Recovery within existing spending authority,
including an ordinary parent interruption, does not require another approval.
Additional spending invokes the selected reviewer when
`execution_budget.require_human_approval: true` is configured in `config.yml`
(default `false`, keeping unattended extensions non-blocking while retaining
direct-parent authority, stopped-subtree checks, and Worldline auditing); when
enabled, refusal or review failure does not apply the unapproved repair. There
is no separate `recover-apply`
command, caller-supplied approval flag or proposal execution step. Codex HTTP
review reuses `codex.approval`. Managed Codex executions configured for human
review use the existing request/reply channel. Plain CLI calls require the
selected HTTP route; other local hosts must bind an actual selected reviewer.
An unavailable selected reviewer is reported rather than bypassed.

For administrative repair only, use `--restore-active --no-resume` without a
time increment. This restores the retained delivery state while preserving the
budget stop. Restoring delivery state does not itself authorize execution;
use the existing public budget continuation only with explicit authorization.
An `applied` result reports the repair and its `recovery_event_id`; it does not
mean the Session resumed. A zero-minute administrative repair never clears a
budget stop, even if continuation was requested.

Keep the returned applied changes and `recovery_event_id`. A `stale` result
does not apply an outdated proposal. For `resume-stale` or `resume-failed`,
inspect which changes were already applied and the actual continuation failure.
Retry an applied recovery using only the original alias and its event:

```text
graphtraj delivery recover <alias> --retry-event-id <applied-recovery-event>
```

The corresponding tool arguments are `alias` and `retry_event_id`; do not add
another time increment or repair request to that retry. `resumed` reports the
continuation outcome, not that the task is complete. See
[recovery decisions](recovery.md#recover-with-the-selected-reviewer)
for retained history, native rejection and changed-state handling.

## Integrate accepted files

Use MCP `task_integrate`. CLI fallback:

```text
graphtraj task integrate --task-id <id> -- <validation-command> <arguments>
```

Use the task's necessary validation and the project's assigned executor. For a
retained committed integration escalation, the existing operation validates the
accepted candidate, retained ancestry and original validation command before
adopting the result. Keep the original argv and causal/stop history; it is not a
shortcut for missing acceptance or failed validation. Use `--resolve-conflict`
only for an actual conflict requiring a specialist.

After successful integration use MCP `cleanup` with the Task ID and
regenerate the task graph. These operations retain the original task evidence.
If the Task Worktree is checked out on another branch that contains the accepted
candidate, name it in `worktree_branch` (CLI `--worktree-branch`); the clean,
integrated Worktree is removed and both branches are kept.

For a retained integration conflict, select the permitted role explicitly:

```bash
graphtraj task integrate --task-id <id> --resolve-conflict '<diagnosis>' --role <role-reference> -- <validation-command> <arguments>
```

`--role` also accepts the same inline YAML role definition as swarm, which refuses
`api_key_env` and `pass_env`: select `connection: runtime/provider/model` instead. The role's
configured instructions, Skills, reports and access apply. The call returns once
the member is launched, with the Task in `resolving-integration`; the member's
notices and permission requests reach its parent, which answers them as for any
child. The selected member commits and submits its result, its actual parent uses
MCP `decide_result`, and the integrator repeats the original validation command to
complete integration. If the member ends without submitting a result, that repeated
call escalates the integration instead. A Session's final message cannot accept a
result.

When the member ended before submitting, continue by the Task's state. See
[recovery decisions](recovery.md#continue-after-a-conflict-resolver-ended):

- `resolving-integration`: resume it with plain `approved_recovery`. To dispatch a
  new member instead, first repeat the original call, which escalates.
- `escalated`: resume it with `approved_recovery` and `restore_active`, or dispatch a
  new member with `--resolve-conflict` and `--role`. The role and diagnosis may
  change once every earlier member has ended.
- `escalated` with a committed result: adopt it as below.

To adopt an already committed escalated integration without starting work, inspect
the changed contents and supply `--confirm-resolution <full-commit>` with the
original validation command. This confirms that exact version under the caller's
task authority; it does not resume or reset a stopped execution budget.

To fast-forward push `dev` to a configured Git remote immediately after local
integration succeeds, pass optional `push_remote` (CLI `--push-remote <remote>`),
and optionally `push_worktree` (CLI `--push-worktree <path>`). Both default to
`null` (no remote push):

- `push_remote` must be a valid configured Git remote name (non-empty, not
  starting with `-`, without whitespace, control characters, path separators or
  a URL) listed by `git remote` in the target worktree.
- `push_worktree` may only be set when `push_remote` is also set; when omitted,
  the project's configured `dev` Integration Worktree is pushed. When supplied
  (relative to the Harness Project Root or absolute), its resolved path must lie
  strictly inside `<Harness>/.graphtraj/core/worktrees/` and name the root of a
  clean Git worktree (no uncommitted changes and no `MERGE_HEAD`) checked out on
  `dev`. Any violation is rejected as `invalid-input` before any merge or state
  change runs.
- The push runs only after local integration reaches `status: integrated` (never
  on merge conflict, validation failure, escalation or conflict-resolver
  dispatch) using the fixed non-forced refspec
  `git push <remote> refs/heads/dev:refs/heads/dev` (never `--force`, never
  `main`, never tags).
- Remote push is decoupled from local integration state: on success the result
  adds `"push": {"outcome": "pushed", "remote", "branch": "dev", "worktree",
  "commit"}`; on non-zero exit or timeout, local `status: integrated`, recorded
  Worldline events and unlocked dependents stay intact and the result reports
  `"push": {"outcome": "failed", "remote", "branch": "dev", "worktree",
  "commit", "error"}`.

## Back up Tasks to Issues

The local Task is the original, authoritative record. Backing it up to an Issue
platform is optional and one-way. The current adapter is GitHub. Requests go
through the installed `gh` login or `GH_TOKEN` / `GITHUB_TOKEN`. Registering a
Task needs no Issue, an Issue number is not the Task ID, and closing an Issue is
not local acceptance or integration.

### Default backup configuration and invocation modes

Configure an optional default target in `.graphtraj/config.yml` (or
`.graphtraj/core/config.yml`), or via `graphtraj setup --backup-repo
<owner/name|auto>`:

```yaml
backup:
  repository: owner/name       # optional default repository
  host: github.com             # optional host (default: github.com)
  overview_issue: true         # optional boolean (default: true)
```

Use MCP `tasks` feature `task_backup` (or CLI `graphtraj task backup`):

- **Zero-arg or batch mode** (omit `task_id`, or pass `all: true` / CLI
  `--all`, or `task_ids: [...]` in MCP): synchronizes all eligible local Tasks
  in two passes—Pass 1 assigns `#N` to unmapped Tasks, Pass 2 publishes final
  cross-linked bodies and Sub-issue links—and updates the standing Macro
  Overview Issue unless `overview: false` / `--no-overview` (or
  `backup.overview_issue: false`). Tasks already uniquely mapped to another
  repository on the same host are skipped automatically unless named in
  `task_ids`, preserving dual-repository isolation.
- **Single-Task mode** (`task_id` / `--task-id <id>`, with optional
  `repository` / `--repository` defaulting to `backup.repository`, optional
  `host` / `--host` defaulting to `backup.host` or `github.com`, optional
  `confirm_remote`, and optional `overview` / `--overview` / `--no-overview`):
  publishes that Task, links Sub-issues, silently cascades updates to
  already-mapped ancestor Summary Issues (and, after creation or recreation, to
  already-mapped 1-hop neighbors whose `#N` links changed), and refreshes the
  standing Overview Issue when `overview: true`, when an overview mapping
  already exists for `(host, repository)`, or when targeting the configured
  primary `backup.repository` with `overview_issue: true`.
- Conflicting argument combinations (`task_id` with `all: true` or `task_ids`,
  `all: true` with `task_ids`, or `confirm_remote` without a single `task_id`)
  are rejected as `invalid-input`.

### Three-scale DAG rendering and clickable `#N` links

Mapped Issues render at three complementary scales, with clickable `#N` (or
`owner/name#N` across repositories) links in `Parent`, `Dependencies`,
`Replaced by` rows, index tables, and Mermaid nodes:

1. **Macro Project Overview Issue** (`[GraphTraj] Project Task Graph Overview`,
   stored under reserved `task_id: "__overview__"`, always `open`): summary
   metrics table, `## Macro Task Graph` (`flowchart LR`) folding each top-level
   Summary into one node with child progress and folding older history beyond
   25 top-level units into a single `Earlier History` node, plus a clickable
   `## Stage & Top-Level Index`.
2. **Meso Local Summary DAG** (on every Task with `children`): integrated /
   required child counts, `## Local Summary DAG` (`flowchart LR`) with `#N`
   references, nested sub-Summary progress, dependency artifact arrow labels,
   and a clickable Children Table.
3. **Micro 1-Hop Neighborhood** (on leaf Tasks with at least one direct
   neighbor): default-collapsed `<details><summary>Local Dependency Subgraph
   (1-hop)</summary>` diagram highlighting the current Task and its immediate
   upstream/downstream neighbors.

The project's state keeps one mapping per Task, host and repository with a
creation marker in the Issue body; repeat the call to retry or update the same
Issue, including one whose creation response was lost. Each Task Issue holds
only the explicit definition and state fields (including live approved budget
extensions rendered as `<effective total> min (<initial> min + <approved> min approved)`
when `execution-budget.yml` has positive `approved_minutes`), and is closed when
the Task is integrated, superseded or cancelled.

Single-Task `outcome` is `created`, `recreated`, `updated`, `unchanged`,
`conflict` or `failed` (batch mode returns `outcome: completed | partial` with
`summary`, `results`, and `overview`). `recreated` means GitHub answered that
the mapped Issue was deleted (HTTP 410): a new Issue was created, the mapping
now names it, and `replaced_issue` gives the deleted Issue's `number` and
`url`. The intent is recorded before creating, so repeating a call whose
response was lost adopts that Issue instead of creating another. Any other
error on the mapped Issue (not found, no permission, network, a number that now
names another object) is `failed` and changes nothing remote. `failed` records
the error in the mapping and leaves local Tasks unchanged; repeat the call.
`conflict` means the Issue changed since the last backup: remote edits are
reported in `differences` with a `remote_digest` and never imported. Revise the
local Task through Task operations when the evidence warrants it, then repeat
with `confirm_remote` set to that digest. It applies only to that exact remote
copy.

Parent-child relations become GitHub Sub-issues between mapped Issues, reported
in `hierarchy`:

- `linked`: the child Issue is placed under its parent's Issue.
- `unchanged`: it already was.
- `moved`: it was under another mapped Issue and now follows the local parent.
- `unlinked`: the local Task has no parent, so its link to a mapped remote parent
  is removed.
- `other-parent`: the remote parent maps to no Task; reported, never changed.
- `pending`: the parent's Issue is not resolved; nothing is written.

A related Task's Issue comes from its mapping on the same host in the backed-up
repository, otherwise its only mapping on that host, once that mapping has an
Issue; both sides must resolve each other this way. A Task mapped only on
another host, or in two or more other repositories, is not resolved, so keep each
Task backed up to one repository. An Issue number in another repository comes
with `parent_repository`, `child_repository`, `previous_parent_repository` or
`remote_parent_repository`. Unmapped children are not published automatically
in single-Task mode and unresolved children are omitted from a parent's
`hierarchy`. Read `hierarchy` rather than inferring links from the Issue body.
A recreated Issue is linked under its mapped parent and its mapped children
under it the same way.
