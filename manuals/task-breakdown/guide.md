---
name: task-breakdown
description: Break an agreed goal into independently verifiable tasks, recursively sizing them for available resources and connecting the results each task needs.
---

# Task Breakdown

Read the agreed goal, constraints, existing graph and retained results. Separate
user requirements from proposals and implementation choices. Reuse established
findings; investigate a missing fact when it changes the decomposition.

## Work backward from results

Identify the final observable outcome and the inputs needed to establish it.
Each node needs a result its user or next consumer can inspect, use or falsify.
Keep the operations necessary for one independently useful result together.

For each node record its result and consumer, scope and exclusions, completion
criteria, investigation findings and remaining uncertainties. Include relevant
locations, reusable evidence, inherited constraints and each required input.
Distinguish required predecessor results from background sources or chronology.
A dependency does not transfer the consumer's acceptance criteria upstream.

## Assess difficulty and recurse to fit available resources

Assess the resources actually available: permitted executors and their observed
capabilities, context, time, cost, concurrency and the effort of combining work.
A model mentioned as an example is not an available preset. Preserve the user's
resource choices; model names alone do not establish capability.

During breakdown, record each node's difficulty judgment and concrete reasons:
the expertise or reasoning needed, uncertainty, interacting constraints and
validation effort. State how the available executor fits that work, whether
further decomposition would help, and why the chosen granularity is sufficient.
Distinguish difficulty from workload; file counts, time estimates and model
names alone are not an assessment. Use the project's ordinary descriptions or
rating scale without introducing a mandatory grading schema.

Include this assessment in the node's existing description and carry it into
the Task definition before dispatch. Delivery uses the recorded assessment rather
than creating a separate one. When new evidence changes scope, resource fit or
difficulty, update the assessment and affected decomposition through this skill;
a changed estimate does not authorize more time or different user settings.

### Record the execution budget of a dispatched Task

A Task that Agents will execute must carry an execution budget: Runner refuses
to dispatch Agents onto a registered Task without one. A Task the user completes
with assistance, a summary or ledger node, or any Task finished directly with
`task_complete` dispatches no Agent and may omit it. Write the budget as YAML
front matter at the very top of the Task `body`:

```yaml
---
difficulty: medium
difficulty_reason: Two modules interact and need a cross-module regression check.
execution_budget:
  estimated_minutes:
    implementation: 40
    review: 20
    total: 60
  planned_sessions:
    team_leader: 1
    engineer: 1
    reviewer: 1
  correction_rounds: 2
  estimation_note: Includes one review round and its validation.
  on_exceed: Keep the elapsed time and results; report the missing work and the extra time needed.
---
```

| Key | Meaning |
| --- | --- |
| `difficulty` | Free-text difficulty judgment in the project's own words. |
| `difficulty_reason` | Free-text reasons for that judgment. |
| `execution_budget.estimated_minutes.total` | Planned execution minutes; other positive entries name its parts. |
| `execution_budget.planned_sessions` | Planned Sessions per role, keyed by a role name configured in `roles.yml`. |
| `execution_budget.correction_rounds` | Planned rework rounds. |
| `execution_budget.estimation_note` | How the estimate was reached. |
| `execution_budget.on_exceed` | What the team does when a limit is reached. |

All keys are required, and no other top-level key is allowed. `difficulty` and
`difficulty_reason` are free text: there is no fixed grading scale. A role in
`planned_sessions` may be written with `-` or `_` and with a `<group>.` prefix;
these spellings count against the same role, so one role must not appear twice.
Any front matter at the top of a body must be this complete budget, so a
misspelt key such as `execution-budget` is refused instead of being ignored.

For every proposed assignment ask whether it still contains separable results
that would be better handled independently by the available executors. If so,
repeat the decomposition on that node, connect its real inputs and outputs, and
check the resulting children together. One level of splitting is not a stopping
condition. Stop when the executor can complete and verify the scoped result
with its available resources, and further splitting adds coordination or
integration cost without a useful independent outcome.

Distinguish a large collection of simpler work from intrinsically difficult
reasoning. Several independent modules may suit smaller assignments; a hard
proof, integral or algorithm may still need a stronger specialist after all
useful decomposition. Artificially splitting that reasoning does not lower its
difficulty. If no available resource can handle the remaining core, report the
specific resource gap rather than silently assigning an unsuitable executor.

For the same multi-part goal:

- With a capable executor and ample context/time, keep coherent larger results.
- With a smaller local model, separate more bounded results, supply clear inputs
  and completion evidence, and retain a task that combines the needed outputs.
- With mixed or fast models, judge the actual task and available evidence; use
  smaller executors for bounded work and stronger ones for irreducible reasoning
  or difficult integration. There is no fixed model-tier or recursion-depth table.

For example, a software feature with many modules can be decomposed into small
module behaviors for several inexpensive coders, with a coordinator, conflict
resolver and two review axes when the project chooses that method. These are
optional task-specific roles. A researcher may instead complete a task alone.
The organization tree records who can dispatch whom; the task DAG records
required results. Neither graph determines the other, and task decomposition
does not override configured dispatch depth or permissions.

### Multi-scale Summary hierarchy, atomic batch registration, and convergence

Keep multi-task stages organized under local Summary Tasks so every stage has
its own readable local DAG and clear completion boundary:

- **Summary Tasks carry no `execution_budget`.** A Task that owns children
  (`parent_id` pointing to it) is a non-dispatched Summary / Milestone Task
  completed with `task_complete`. `task_register` and `task_revise` refuse to
  attach a child to a parent that carries an `execution_budget`, or to add an
  `execution_budget` to a Task that already has children.
- **Multi-task top-level stages require a local Summary parent.** Outside
  `task_graph.exempt_tasks`, at most one unfinished standalone top-level
  budgeted executable Task (`parent_id: null`, `status != "integrated"`) may
  exist at a time, and a top-level budgeted Task cannot depend directly on
  another unfinished top-level Task or be batch-registered alongside another
  top-level budgeted Task. For any multi-task stage, register a top-level
  Summary Task (without `execution_budget`) first and attach its executable
  child Tasks via `parent_id`.
- **Atomic batch registration.** `task_register` (and `graphtraj task register
  --task-file`) accepts either a single Task definition or
  `{"tasks": [<Task definition>, ...]}` so a Summary Task and its initial child
  DAG validate and commit atomically in one call (supporting intra-batch
  `parent_id` and `dependencies` references and rolling back completely on any
  error).
- **Frontier parallelism with convergence at stage completion and advancement.**
  - *During an open stage*: multiple active parallel frontier children under a
    Summary Task are allowed to remain open with zero downstream consumers while
    parallel exploration or implementation is underway.
  - *At local Summary completion (`task_complete`)*: before a Summary Task with
    children can complete, at most one active direct child may remain
    unconsumed within that Summary. Converge parallel active branches into a
    single terminal synthesis, verification, or acceptance Task (budgeted or
    non-budgeted), or explicitly mark withdrawn branches `cancelled`.
  - *At cross-stage advancement (`task_register` / `task_revise`)*: new
    top-level stage work must build from the current completed frontier rather
    than branching sideways from an older ancestor behind a completed
    unconsumed frontier stage, and when parallel sibling top-level stages forked
    from the same frontier have completed, new stage work must consume all of
    them rather than leaving a completed sibling stranded.

## Draw only required result dependencies

For each edge A → C, name the result C directly needs from A. Check whether an
intermediate B actually includes that result in the form C needs. A path from
A through B to C alone neither proves nor disproves the direct edge. Inspect
the deliverables, not just the ancestry of commits or the order of execution.

**Positive example — independently produced paper summaries.** A reads paper 1,
summarizes it and finds links to papers 2, 3 and 4. B consumes those links and
summarizes papers 2–4. C explains paper 1 and its relationship to those papers.
B's deliverable contains only its own summaries, so C needs A's paper-1 summary
as well as B's summaries. All three edges are necessary:

```mermaid
flowchart LR
  A["A: paper 1 summary + links to 2–4"] --> B["B: independent summaries of 2–4"]
  B --> C["C: synthesis of paper 1 and its references"]
  A --> C
```

**Negative example — the needed result is already included.** A produces the
same paper-1 summary and links. B delivers a complete collection containing the
paper-1 summary, summaries 2–4 and the source references C needs. C consumes
that collection. A → B → C suffices: another A → C edge contributes no required
input. If B merely points to A's separate file, that file remains an independent
input; a reference is not the file's inclusion in B's deliverable.

The same distinction applies to implementation: if task 167 needs task 163,
and task 169 needs both 167's fix and 163's independent report, retain
163 → 169 alongside 163 → 167 → 169. If 167 contains every result from 163 that
169 actually needs, omit the redundant direct edge. Merging code does not by
itself establish that a separate report was included. Never apply automatic
transitive reduction as a substitute for checking the required artifacts.

### Name the artifact each edge carries

Every Task written with `task_register` or `task_revise` carries
`dependency_artifacts`: an object mapping each ID in `dependencies` to the
concrete deliverable the Task consumes from it. Its keys must equal
`dependencies` exactly, and a Task without dependencies writes `{}`. Each value
is one line of 4–80 characters naming a file or module, a function or protocol
interface, a release package or tag, a standalone report or an environment
state. Placeholders such as `none`, `TBD` or `output`, bare Task references
such as `#12`, and pure ordering or conflict-avoidance reasons such as
`run after …` or `avoid merge conflicts` are refused before anything is
written, each at its own `dependency_artifacts.<id>` path. If you cannot name
what crosses an edge, the edge is probably not a required input.

```yaml
# A new child built on the current integrated frontier and on a sibling.
dependencies: ["40", "41"]
dependency_artifacts:
  "40": "dev with the 0.14 protocol and its tests merged"
  "41": "task_graph edge projection with artifact field"
```

The first entry is a frontier-baseline edge: it names the integrated state the
new work starts from. The second is a sibling edge: it names the exact
interface consumed. The task graph shows each value on its dependency edge
(`artifact`), and remote Issue backups label the summary diagram's arrows
with it.

### Every added Task consumes an existing result

Edges carry results, so a Task without inputs would produce its result from
nothing. Once a project has a Task, `task_register` and `task_revise` reject a
change, before writing anything, when a Task it adds or revises lists no
`dependencies`, or is not connected to the existing graph through
`dependencies`, `parent_id` or `replaced_by`. A revision, including `dry_run`,
also cannot empty a Task's `dependencies` or remove edges so that connected
Tasks fall apart.

When adding new work, connect the new summary Task and its starting child Tasks
to the current completed and integrated frontier delivery or adoption Task
rather than reaching back to older finished work. Because that frontier node
already includes earlier merged repository and environment results:

- omit direct edges to earlier completed Tasks whose merged results it already
  contains—add an earlier Task only when directly consuming an unmerged
  standalone artifact such as an independent report;
- omit parallel edges to a non-file summary parent alongside its integrated
  delivery child; and
- omit cross-level jump edges whose required results are already carried by an
  intermediate Task on the path.

Only the start of a graph may omit `dependencies`: the first Task of an empty
project, the first chain of children under it while no other Task exists, and
a direct replacement of such a starting Task. The tools never guess or add a
missing edge; name the real inputs.

Older Tasks without inputs, or stored without `dependency_artifacts`, stay
readable and can still be completed or integrated while they are left
unchanged; their edges show no artifact. Revising one requires adding its real
inputs and their artifacts; for an integrated Task, add already-completed inputs with
`completed_input_corrections`. A standing independent list, such as a ledger of
occasional low-priority test failures, is declared in the project
configuration, not in a tool call:

```yaml
task_graph:
  exempt_tasks:
    - "42"
```

A completed predecessor remains a dependency but no longer blocks readiness.
Shared files, dispatch order and provenance alone do not create blocking edges.
When shared behavior requires a common prerequisite, assign that result once
and connect its consumers. Keep genuinely independent work available in parallel.

## Check and deliver the graph

Trace every accepted requirement to completion criteria. Check cycles, missing
inputs, duplicated results and supposedly parallel nodes with incompatible
assumptions. Resolve a known prerequisite gap before dispatching its consumers.
Check that each `dependency_artifacts` value names what the consumer actually
uses. Reuse the existing graph format and evidence records; a separate
artifact ledger is unnecessary.

When delivery evidence changes a boundary, revise affected nodes and edges while
preserving useful results, stable identities and original inputs elsewhere.
Record the cause. Product-preserving details belong to the executor; unresolved
changes to the promised outcome or authority return to the user.

Present the nodes with their difficulty assessments, dependency reasons,
resource assumptions and remaining uncertainties. Register tasks and execute
only within the user's authorization.
