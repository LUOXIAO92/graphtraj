---
name: graphtraj
description: Use GraphTraj to plan task dependencies, coordinate execution and follow retained results and traces in a user-owned project.
---

# GraphTraj

Use MCP `subagents` / `tasks` for every exposed Agent and Task operation.
Use `subagents` for Agent communication, hierarchy, execution and native permission
handling, including members participating in Tasks. Use `tasks` for Task graphs,
participation, scoped member queries and delivery. Independent Agent operations
must work without GraphTraj Tasks or Worldline. Report an installed entry that
violates this boundary as a defect; its presence does not establish ownership.
Discover only the needed feature, call MCP `tasks` `describe` on any executable
feature to obtain its `input_schema`, `examples`, and `manual_ref` in one call
(`schema: true` returns `input_schema` only), then execute through the entry
that exposes it. Do not shell out to CLI `--help` during normal MCP operation.
Known operations need no repeated discovery.

Project-local method guides are materialized under `.agents/manuals/` (in child
Task Worktrees where `.agents/manuals/` is absent, read `manual_ref` returned by
MCP `tasks` `describe`):
- `.agents/manuals/task-breakdown/guide.md`: read before decomposing goals or revising a Task Graph.
- `.agents/manuals/task-delivery/guide.md` (with `.agents/manuals/task-delivery/references/command-inputs.md` and `.agents/manuals/task-delivery/references/recovery.md`): read before dispatching, deciding results, integrating, recovering, or backing up Tasks.
- `.agents/manuals/setup-project/guide.md`: read when configuring or updating a project.
- `.agents/manuals/research/guide.md`: read when conducting source-backed research.
- `.agents/manuals/concept-clarification/guide.md`: read when clarifying ambiguous domain concepts.

Use the corresponding public CLI only when the needed MCP entry is unavailable
or has an observed failure. Retain that failure and limit fallback to the
affected operation, preserving caller identity and native permission checks.
A permission refusal is not authority to switch channels. Return to MCP when
it works; an earlier failure is not a standing CLI preference. Shell-running
a CLI is not an MCP call. Obtain fallback syntax from its current `--help`.

A feature may provide guidance without an executable action. Read its selected
guide and follow the project's requirements, roles, resources and authorization.
The host supplies project and caller context. This workflow introduces no extra
per-call approval role; native permission checks remain effective.

When host notice push is active, end the turn after dispatching child Agents
and await pushed notifications rather than scheduling background polling timers.
Before calling `task_extend_budget` with a positive increment
`additional_minutes`, inspect member `status`, `session_reports`, or recent
`session_read` events to confirm genuine progress; diagnose or replace stuck or
looping executions instead of stacking blind extensions.
