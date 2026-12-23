---
name: task-delivery
description: Coordinate accepted tasks through dispatch, result submission, acceptance, integration and recovery.
---

# Task Delivery

Read the project's guidance, current task graph and accepted requirements. Use
the configured paths, roles, Runtime settings and execution limits.
Use MCP `subagents` / `tasks` and the installed feature schemas.
Use the corresponding CLI only for an unavailable or failing MCP entry; retain
the failure, preserve identity and native permissions, and limit fallback to
that operation. Return to MCP when it works. CLI examples in references are
fallback syntax, not the default model workflow.

For executable features, calling MCP `tasks` `describe` returns `input_schema`,
`examples`, and a workspace-first `manual_ref` in one call (resolving
`<project>/.agents/manuals/...` when present in the project workspace and
falling back to the installed manual path in child Task Worktrees); pass
`schema: true` to return `input_schema` only. For method-only features,
`describe` returns `manual_ref` without empty schemas. Read the referenced
guide as needed and do not shell out to CLI `--help` during normal MCP
operation. Known authorized operations need no prior describe call.

## Assign ready work

Select tasks whose required predecessor results are integrated. Read the current
Task definition and provide its scope, recorded difficulty assessment,
resource assumptions, findings, inputs and acceptance criteria. Use that assessment
to select the actual expertise and professional methods the task needs. A Team can
have one member. Role names do not grant task acceptance or control authority;
role_tree permits dispatch edges, while real Session bindings determine parents.
Apply the project's assigned validation responsibilities.

Difficulty assessment belongs to [task-breakdown](../task-breakdown/guide.md).
Use it to complete a missing assessment or revise one when new evidence changes
scope, resource fit or granularity; delivery consumes that result rather than
running a second assessment. Consume the registered node's required artifacts
and preserved evidence; use the project's selected professional methods without
changing the common completion protocol.

Formal dispatch uses MCP `swarm` with the selected role, instruction and ready
Task ID, following its installed input schema. Reuse the registered definition and
the returned `alias` or `agent`: the `subagents` tool's `status`, `wait`, `send`,
`interrupt` and `retire` accept either, and `execution_id` names the launched
execution. Each end notice names its execution in `execution`. `subagents` `status`
without an Agent lists a member's `subagents` children in its `task_sessions` node. Supply external role instructions and explicitly selected
resources through the configured Runtime's supported mechanisms; GraphTraj
does not choose a professional Skill by its name.
If child dispatch returns `registered`, end that dispatch turn so the existing
Driver can start the child.

For a failure before Session registration, preserve and retry the unchanged
original swarm input. Reuse is limited to a clean canonical Worktree with
matching recorded ownership and branch. Dirty, foreign or unmarked leftovers
remain refused. Direct cleanup still requires integration or cancellation. After successful
retry, use ordinary delivery and cleanup.

Keep one execution per Session and communicate only with direct parents/children.

Delegated Agents read the Project Documents (`paths.docs`) but cannot change
them, including their copy or `docs` link inside a Worktree. Other Worktree
paths are the repository's. In a single repository the default
`.graphtraj/docs` keeps Main's specifications apart from the repository's own
`docs/`, which a Worker changes and commits as part of its result.

## Receive and decide results

Wait for completion, failure and budget events. When host notice push is active,
end the turn after dispatching child Agents and await pushed notifications
rather than scheduling background polling timers. Apply the project's polling limit
when an additional observation is necessary. Public status gives cross-level
summaries; private reports stay within the direct relationship. Send changed
instructions through the existing execution rather than waking another copy.

The executing Session commits its file results and uses MCP `submit_result` to record
the version, result references, completion statement, evidence and unresolved work.
A Session with read-only Worktree access may name its own submitted report as its
result instead of committed files (see `references/command-inputs.md`).
Use assigned report destinations. No role-specific filename or prose format is a
universal submission or acceptance condition. Session completion alone does not
accept or finish a Task.

`submit_report` names one of your assigned reports by its filename
(`engineer.md`), by its assigned path as the dispatch prompt gives it
(`.state/teams/1/rounds/1/engineer.md`, or a trailing part such as
`rounds/1/engineer.md`), or by its absolute location. The write always goes to
that assigned file; another directory, `..`, or an unassigned name is refused
with `authority-denied`, and the refusal lists your assigned report names.

When an assigned report needs the direct parent's action, use `submit_report`
through MCP with `notify_parent: true`. This includes an acceptance
handoff or a blocker discovered while handling a child event. The default is
`false`: saving a report alone does not wake the parent. The notice names the
report and its path, without copying its body; check the returned delivery
receipt. The parent reads it through `session_reports`. Formal result submission
and permission requests keep their existing operations.

An ordinary `completed` notice from an execution the direct parent did not
start is retained without resuming a Runner parent. For a Codex external Main,
it is displayed once at the next normal hook rather than starting a model turn.
Parent-initiated execution completions, formal results, errors, interruptions,
permission/dialog requests, budget events and explicit report notifications
keep their immediate delivery paths.

Task notices identify their existing Agent alias and carry the recorded event
and message, with `source: graphtraj`. They do not need duplicate Task or
Session identity fields. A mapped Agent notifies its actual direct parent; root
notifications require the owning host's existing parent Session connection.
Keep that host binding alive while Agents can still produce events, including
after an individual tool call or `send` acknowledgement returns. The selected
Runtime delivers input to the parent's current turn or continues its idle
Session. A channel write or forwarding acknowledgement is not evidence that
the parent processed the event. Handle the event's result or explicit request
through the existing result/reply operation.

A root Agent can use MCP `parent_status` to observe
its recorded owning host without sending input. With a positive finite timeout,
the operation waits on native events for that host to become idle. Choose the
timeout within the remaining execution budget. The caller supplies no parent
identity or connection; Main cannot synchronously wait for its own turn to end.
An unavailable operation, timeout or failed observation is not proof of idle.
After observing idle, notification validation still needs an ordinary event to
reach the same Main and be handled there.

The authorized parent or task-authorized caller assesses the submitted version
against the task's criteria, reusing valid evidence. Use MCP `decide_result` to record
the exact submission/version, accepted or rejected decision, reason and evidence.
Record `decide_result` before calling `retire` or `replace` on a member with an
undecided current-Round submission (`retire` refuses with `undecided-submission`
while a submission awaits decision; if a member of the current active Team was
already retired, its verified direct parent can still record `decide_result`).
Acceptance advances the Task's formal result. Use it only when the submitted
result meets the complete Task definition; record partial development readiness
in a report instead.
Use actual caller identity; a role label is not permission. Return concrete missing
behavior or evidence for correction and preserve the earlier decision. Read
[command inputs](references/command-inputs.md) for current operations.

## Integrate and continue

Before integration, identify the accepted input versions, target and task-specific
checks. Git can combine Markdown, LaTeX, data and software results. A clean text
merge alone does not establish that the result satisfies the task: preserve
citations, definitions, data meaning or behavior as applicable. For incompatible
content, resolve against the accepted requirements and source evidence; do not
invent a new outcome. Use a specialist only when the actual conflict needs one.
Commit changed tracked results and retain their version and provenance. Reuse
valid evidence for unchanged inputs and verify the affected combined result
through the project's assigned executor. No coding review or named merge role
is a universal integration requirement.

Integrate the accepted result with MCP `task_integrate`, using the task's
necessary validation and its assigned executor. If integration changes the accepted
result, confirm the affected behavior before completion and reuse unaffected
checks. For an actual conflict, use a permitted specialist and the retained evidence.

After integration use MCP `cleanup` with the Task ID, retain original
Batches/Sessions/Traces, regenerate the task graph and continue newly ready work. A completed input
remains a dependency. A later node absorbs an earlier result only when it
actually contains the artifact its consumer needs; retain independent inputs.
A failed integration or necessary check does not complete the Task or unlock its
successors. Finish when the accepted scope is integrated or authorized progress is
blocked; report exact results and remaining obstacles.

Optional Issue backup copies local Tasks one way to a remote platform; the local
Task stays authoritative. See [Back up Tasks to Issues](references/command-inputs.md#back-up-tasks-to-issues).

## Main completion checking

Use the selected Runtime's session-entry integration to recognize the external
Main and carry its current Session association through CLI, Tool and MCP calls.
GraphTraj members retain their existing identities and parent relationships.
Runtime-native and supported plugin children, including the checker, must not
register as Main or recursively activate its completion hook. Unknown sources
remain explicitly unrecognized. Review installation material through the
Runtime's normal configuration and trust mechanism before enabling the hook.

For an already-running Codex Main, a trusted Stop can reuse the native entry
checks to establish a missing association when its ownership of existing root
Agents is verified. No restart, fabricated startup event or manual binding is
required.

The Adapter runs and collects the checker using Main's current native context
and actual Runtime settings. Main does not relay prepare, spawn or collect
operations. The checker identifies the current task from inherited context and
verifies the applicable local Task, DAG and required Tasks. A supplied Issue
reference is a hint to verify, not a permanent task binding.

Every activation visibly reports its start and outcome. Completed work or
legitimate waiting permits the turn to end without another Main input or reply.
Actionable unfinished work returns to the same Main with the concrete next work.
Consecutive identical pre-filter wakeups (pending direct-child requests or
undecided submissions with no new user input or Worldline progress) are capped
at two wakeups and reset automatically on any state change; ephemeral one-shot
completion-checker native sessions are cleaned up on exit while preserving
GraphTraj `checks/` evidence.
Unreadable task sources and execution errors are visible failures. Preserve user
stops, permissions and execution limits: a check grants no time, approval or
acceptance. It does not redo code Review or create another task ledger.

Validate actual host behavior after adopting a fixed installation. Configuration
material and controlled checks alone do not prove live Session recognition,
configuration inheritance or the absence of duplicate Main replies.

The visible usage summary covers only the current check after its fork/start,
including later requests within that check. Read Adapter-provided input,
cached input, output and `reasoning_tokens` without adding a reasoning subset
twice. Cached/input is the whole-check ratio; tool calls and model requests are
distinct. Missing fields and undefined ratios are `none`, not zero. Do not infer
cache expiry or reasons for the checker's behavior from these metrics alone.

For Codex cache-reuse adoption, compare retained first-response usage with the
whole-check summary. The native ephemeral fork preserves the applicable parent
cache affinity and fixes the history boundary; its public usage notifications
can supply evidence without a persistent rollout. Establish first-response
attribution from the native protocol and observed sequence; do not invent IDs
or equate the first observed update with the first response. Keep task queries
focused rather than attaching the entire graph to every check.

## Limits and recovery

Honor the existing Task budget and Runner's enforced stop. Budget notices go to
the task's actual parent, which coordinates its children; stopping does not wait
for the notice to be processed. A timed Session's elapsed notices (planned end, then
additional allowance) also arrive while every member is idle: when its execution
ends, a light Runner timer that runs no model delivers each once to that
Session's own direct parent (Main for a Leader, the Leader for an Engineer). A
cancelled or superseded Task's budget sends no further notice. Keep elapsed accounting and stop history. An
interruption, recovery or replacement does not authorize more time.

Agents are dispatched only onto a Task with an execution budget; see
[Register a missing Task](references/command-inputs.md#register-a-missing-task).
Runner applies that budget as follows:

- Time is wall-clock time from the first observed execution of the Task. After
  `task_extend_budget` or an approved recovery grants more minutes, counting
  resumes when the new window starts, so time spent waiting while stopped is not
  counted.
- To add minutes incrementally without interrupting a running worker (or before
  dispatch), Main uses MCP `task_extend_budget` after inspecting member
  `status`, `session_reports`, or recent `session_read` events to confirm
  genuine progress; diagnose or replace stuck or looping executions instead of
  stacking blind extensions. By default `execution_budget.require_human_approval`
  is `false` in `config.yml` for unattended runs; set it to `true` to require
  native host approval for live budget extensions.
- On reaching `estimated_minutes.total` plus any approved minutes, the parent
  receives the planned-end notice.
- Each Task draws one additional allowance once:
  `min(20, 0.2 × total) × (1 + U(-0.5, 0.5))` minutes, between half and one and a
  half times the base allowance. When it is used up, the parent receives a
  second notice to review progress and remaining work.
- After the allowance, Runner checks a running execution every `2` minutes. The
  `k`-th check, `2k` minutes past the allowance, stops the Task with probability
  `1 - exp(-0.25 × 2k)`; the cumulative stop probability over the first three
  checks is about 39%, 78% and 95%. An idle Task is not sampled.
- When the Sessions created for a role listed in `planned_sessions` exceed its
  planned count, or rework rounds exceed `correction_rounds`, the parent
  receives one notice for that limit. Roles are matched ignoring `-`, `_` and a
  `<group>.` prefix. Each newly recorded `decide_result` rejection counts one
  rework round against the rejected author's role; repeating the same decision
  does not count again. The `correction_rounds` notice goes to that author's
  direct parent (the Leader of a Team, or Main for a Worker it dispatched).

For a failure, stop or replacement, read [recovery](references/recovery.md).
Identify the failing action and its responsible direct parent, retain useful work,
and use public continuation/replacement operations. Replace only after the target
and descendants are stopped and the real parent or user has authority. Preserve
native approvals and file/report boundaries.

When evidence changes task boundaries or reveals a common prerequisite, use
the project's decomposition method and MCP `task_revise` to correct the graph before dependent
work. Preserve original inputs and causal evidence. Product changes need user
direction; ordinary product-preserving graph corrections follow project guidance.

To cancel a Task whose Team has started, stop and confirm its executions, retire
its members, record `disposition: cancelled` with `task_revise`, then `cleanup`
and `task_backup`. See [Cancel a Task with a Team](references/recovery.md#cancel-a-task-with-a-team).
