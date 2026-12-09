# Task 710: graphtraj 0.15.0 | graftling 0.14.2 real-host checks

Under test: `<Harness>/.venv-runtime` after `scripts/adopt-710/steps.zsh` installed graphtraj 0.15.0 and graftling
0.14.2, with this machine's real Claude Code 2.1.340. Specs: `docs/specs/claude-worker-and-single-repo-layout-v0-14-2.md`
and `docs/specs/task-dag-dependency-artifacts-v0-15-0.md`.

Nothing here writes `~/.claude.json`, a trust store, a user setting, Conda or system Python. The Harness is not used as a
project. Projects are `/tmp/graphtraj-710-{single,gate,sha256,empty}`. Each is a marked single repository that commits
its `.graphtraj/config.yml` (default `paths.docs: .graphtraj/docs`) and `roles.yml` before `graphtraj setup`. Evidence
goes to `<Harness>/tmp/710/verify`. Cleanup removes only marked directories and keeps `<Harness>/tmp/710/backup`.
`VERIFY710_MODEL` is required from Main's environment. It names the Claude model of the Worker role `probe710.engineer`
(roles.yml requires a model for a role without a connection), and no model is written in these files. Every step except
cleanup prints it as a FACT. It stops, naming the variable, when the value is unset or is not a version-pinned
`claude-<family>-<version>` model, which the installed runtime requires. Each printed next command carries the current
value. Commands run in a clean environment; `VERIFY710_PASS_ENV` names variables to pass on (default: none). `v710.py` is the
step helper; it runs in RT's python with `-I`. No step runs pytest.

## Order

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-710/steps.zsh 00`, `W`, then (user) `I`, then `V` | see `scripts/adopt-710/README.md` | none | none |
| 2 | `VERIFY710_MODEL=<model> zsh scripts/verify-710/steps.zsh preflight` | Main | none | one short `claude -p` reply |
| 3 | `... layout`: (1) `discover_project_root` from the repository, `dev`, a Task Worktree and a subdirectory of it is `<repo>`; the Worktree checks out the committed configuration; no `<worktree>/docs` link; unquoted unknown-Task message | Main | none | none |
| 4 | `... artifacts`: (2) `task_register` and `task_revise` refuse missing, key-mismatched and perfunctory `dependency_artifacts` (`ok`, `none`, `#12`, `run after 1`, multi-line, over 80 characters), naming the field path; a valid artifact passes; `task_graph` edges carry `artifact`; the backup Mermaid edge is `T1 -->\|"…"\| T2` with escaping | Main | none | none |
| 5 | `... worker`: (3) a real Claude Worker launched by `graphtraj delivery --swarm-input` commits `docs/710-worker.md`, runs the graphtraj CLI in its sandbox and calls `submit_result` through the host-bound MCP channel (start folder and environment sampled); the parent's `subagents` `send` and `resume` reach it | Main | none expected | model turns |
| 6 | `... budget`: (4) one rejection gives `corrections` +1, the idempotent repeat +0, and exceeding `correction_rounds: 0` gives one notice | Main | none | the rejected Worker may take turns |
| 7 | `... sha256`: (5) `git init --object-format=sha256`, then setup, register, Worktree, commit, `submit_result`, `decide_result`, `task_integrate`, cleanup and doctor; 40-hex OIDs refused | Main | none expected | model turns |
| 8 | `... cleanup`, then `zsh scripts/adopt-710/steps.zsh C` after acceptance | Main | none | none |

Each step waits for all its work, prints CHECK/FACT lines and a VERDICT, and last a ready-to-paste next command.
`VERIFY710_*` knobs are only for Engineer rehearsal; Main leaves them unset.
