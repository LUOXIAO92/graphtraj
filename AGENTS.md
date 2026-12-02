# Repository Guidance

Keep this file limited to stable facts and constraints that apply to ordinary
work in this Source Repository. Harness orchestration, Task-and-Team delivery
policy, review findings, and task-specific instructions belong in Main-owned
Harness Project Documents.

## Project structure

- `src/graphtraj/` contains the Python package and generic Runtime integration.
- `skills/graphtraj/` contains the thin Skill overview for Runtime discovery.
  `manuals/` contains independently selected method guides and their references;
  these stay outside Skill discovery locations. `examples/coding-skills/` contains
  optional customized development samples. Guides and samples are not Python
  runtime resources.
- `tests/` contains behavior-focused pytest coverage.
- `README.md` is the short product-facing entry: positioning, installation,
  the Main host table, the workflow and documentation navigation.
- `guides/hosts/` holds one page per Main host and the shared Main
  continuation rules; `guides/runtimes.md` covers child Runtimes. Rules that
  belong to graftling are linked to graftling's documents, not copied.
- `desktop/README.md` covers the optional desktop app.
- User-facing documents (`README.md`, `guides/`, `desktop/README.md`,
  `manuals/`) describe only current public behaviour, configuration and honest
  known limits, separating what ran on a real host from what only tests show.
  They never record internal Task or Issue numbers, fixed-defect history or
  single acceptance logs; version changes belong in a changelog.
- `pyproject.toml` defines the GraphTraj distribution, the `graphtraj` CLI
  (including `graphtraj delivery`), and internal host/MCP entry points.
- New delivery uses `.graphtraj` configuration, Task/Team state, retained
  Batches, Session Traces, and the Project Worldline. Historical Run state is
  never migrated, read as fallback, or modified by supported commands.
- Reuse existing `CONTEXT.md` and `docs/` in linked Worktrees, preserving their
  contents and Git tracking. Missing paths may link to shared Project Documents.
  Delegated Agents retain read-only access; Main owns document updates.

Role `instructions` refer to optional external UTF-8 text files. The Runtime
owns Skill discovery and explicit selection; new dispatch does not accept the
retired task `skills` or role `harness_skills` / `required_skills` fields.
Preserve historical inputs and actual Runtime/permission configuration when
changing these interfaces. Setup and doctor do not install a Skill catalog.

## Python readability

- Give functions and methods docstrings explaining their purpose and relevant
  input/output semantics. A short summary suffices for simple functions. For
  more involved interfaces, use NumPy-style `Parameters`, `Returns` or `Yields`,
  and `Examples` sections as useful; explain shapes, units, conventions and side
  effects where they matter. Include formulas or small diagrams when they make
  an algorithm easier to understand.
- Separate distinct processing blocks with blank lines so the sequence of work
  is visible. Keep closely related statements together, and wrap long signatures
  and expressions across lines for readability.
- Align related assignments and similar adjacent statements into readable
  columns where practical. Use spaces around `=` and binary operators such as
  `+`, `-`, `*`, and `/`, including when alignment is impractical. In parameter
  and variable lists, separate items with commas followed by a space when the
  next item stays on the same line.
- Annotate function input parameters with their types. When a function
  definition has more than four parameters, put each parameter on its own line
  inside the parentheses; shorter signatures may also wrap for readability.
- Add `#` comments where a processing step, algorithmic choice or constraint
  needs explanation. Describe the intent, reasoning or relevant convention;
  keep the detail proportional to what the reader needs to understand the code.

Example:

```python
def calculate_total(
    unit_price: float,
    quantity: int,
    discount_rate: float,
    tax_rate: float,
    shipping: float = 0.0,
) -> float:
    """Return the discounted total with tax and shipping.

    Rates are fractions: 0.1 means 10 percent.
    """
    subtotal   = unit_price * quantity
    discounted = subtotal * (1 - discount_rate)

    # Shipping is excluded from the taxable amount.
    tax = discounted * tax_rate

    return discounted + tax + shipping
```

## Coordination and source investigation

Main may investigate to decompose work and gives each Task its scope,
recorded task-breakdown difficulty assessment, investigation findings, relevant
locations and reusable evidence. The Leader uses that assessment when selecting
methods; new evidence requiring a changed assessment returns to task-breakdown.
Coordination, status and recovery do not authorize reconstructing internal
execution flows; Engineers own remaining implementation questions. A specific
diff may be read when needed to assess supplied evidence.

Every Agent communicates only with its direct parent and direct children.
Cross-level observation uses status summaries, not raw Sessions or reports.
Runner interruption of one's own descendant subtree is the control exception;
it does not permit cross-level messages, approvals or replacement. Only the
target's direct parent or the user may replace it, after the target and all
descendants are confirmed stopped. Report missing tool capabilities through
the direct hierarchy instead of bypassing it.

Small fixes and test modifications do not use TDD or code-review Skills. Each
Review axis runs at most once per Task, including later Rounds, Sessions and
Teams; the Leader verifies corrections using retained evidence. Do not wake an
Agent that is already executing merely to collect reports or status. Preserve
ponytail and reports with concrete supporting evidence.

## Standard checks

This project includes programming work. Main must not run tests. Engineers may
run development tests and report the candidate, environment, commands and
results. The Leader alone owns test acceptance and runs any acceptance checks
still needed, reusing valid development evidence. Reviewers use controlled
read-only queries and write their evidence report; they may not execute project
code, tests, builds, installations or validation probes, or modify candidates.
Wrappers and temporary environments do not change those responsibilities.

Instruction-only changes to prompts, Skills and guidance end with consistency
checking and a commit where tracked; no tests or Reviewers. The commands below
are for the authorized test executors when source changes require them.

- Run focused tests with `pytest -p no:cacheprovider -q <paths>`.
- Run the complete suite with `pytest -p no:cacheprovider -q` only when the
  change can affect the wider product.
- Use `python -m compileall -q src tests` for a syntax pass and
  `git diff --check` for patch hygiene.
- A change that adds or alters a GraphTraj import from `graftling` uses only
  the names in graftling's `PUBLIC_API.md` section 1.3 (the graftling
  repository root; the installed package ships it as `graftling/PUBLIC_API.md`)
  and runs `tests/test_graphtraj_public_agents_api.py`, which reads the
  installed copy.

## Working constraints

- Commit all authorized tracked project changes before ending a modifying turn
  or handing off, including documentation, Skills, configuration and resources.
  Mark incomplete or failing work honestly. Continuous user-interactive drafting
  may batch adjacent turns; commit before that editing segment ends or changes
  owner. Do not initialize Git or force-add ignored state for this rule.
  Immediately commit completed merges/conflict resolutions; an existing merge
  commit or fast-forward satisfies this requirement.
- Prefer the smallest direct implementation that satisfies the accepted
  requirement. Do not add speculative abstractions, compatibility layers,
  configuration switches, fallback paths, or defense-in-depth work.
- Test observable behavior through public Setup, Runner, or Runtime
  seams. Do not freeze prose tokens, source text, private helper structure,
  absent code, or unsupported corruption scenarios.
- Preserve existing user changes and keep unrelated cleanup outside the active
  task.
- Do not modify, replace, move, or delete the Worktree `CONTEXT.md` or `docs/`
  views or their Harness-root targets.
- Project Tasks are retained locally and managed through GraphTraj's public
  operations. Remote Issues are separate references; their numbers do not
  determine local Task identity.

## Plain language and problem checks

These rules apply to every Agent doing implementation, review, investigation,
documentation, or other work in this Source Repository.

- Use established project terms and ordinary language. Do not invent jargon,
  synonyms, ownership labels, lifecycle concepts, layers, or named mechanisms
  merely to discuss or implement something. This applies to prompts, code,
  schemas, filenames, documentation, and review findings.
- Introduce a new term only when existing language cannot express a real
  distinction. Describe the concrete behavior and the need for the distinction
  before naming it.
- Before reporting a problem, creating rework, challenging a decision, or
  asking a question, check the assigned task, Session or handoff, repository
  guidance, accepted decisions and available evidence for an answer. Engineers
  and Reviewers inspect implementation and tests within their assigned scope. Use an existing answer instead of asking someone to
  repeat it.
- A suspicion is not a problem. Identify a concrete conflicting requirement,
  missing fact, or observable failure before raising it or changing work for
  it. If none exists, do not raise it.
- Resolve ordinary implementation details within the assigned scope using the
  smallest reasonable choice. Do not repeatedly ask an upstream Agent or the
  user to decide them.
- Never reopen or relabel an accepted decision as unresolved. If new evidence
  genuinely conflicts with it, show the evidence and exact conflict before
  requesting another decision or changing the implementation.
