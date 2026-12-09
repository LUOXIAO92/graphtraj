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

`subagents` `send`, `resume`, `interrupt` and `retire` come from a verified caller, not a plain terminal: a headless
Claude Code Main (`claude -p`) in the isolated project. Preflight writes its host material there with
`graphtraj claude-host --project <P> --write` and lists those files in the project's own `.git/info/exclude`. Each
Main loads them for that session only, as verify-704's `live` step does: `--plugin-dir`, `--settings`,
`--mcp-config <P>/.mcp.json --strict-mcp-config`, and only `mcp__graphtraj__subagents` allowed. The judgement uses the
tool results and the Worker's report lines. A Worker is stopped only while it still holds its live-owner lock: first
`interrupt`, then, once it has ended, `retire`. A Worker that has already ended is left alone.

The Worker MCP checks rest on records, not process sampling. "No cwd" is read from the server definition the launch
passed on the Claude Code argv (`--mcp-config`). The installed `ClaudeExecution.native_settings` is applied to the
`adapter_request` the Runner kept in the Session's `launch.yml`. The env must name only `GRAPHTRAJ_CLI_CONNECTION`,
with no `cwd` field and no cwd-like variable. The `claude-diagnostics` launch projection must show
`--strict-mcp-config`. For the external start folder, the Worker itself runs the committed
`tools/mcp-probe-710.py`. It starts RT's `graphtraj.runtimes.claude.mcp` from `<RT>/bin`, outside the project, and sends
one `tasks` `submit_report` whose `arguments_file` is relative and exists only in the Worker Worktree. The check passes
when that call is served and the report holds `MCP-OUTSIDE-710`.

Where this host cannot produce a path honestly, the step prints `FACT 710 <label> BOUNDARY: <reason>` instead of a
CHECK, and the VERDICT names the BOUNDARY lines. Two cases lead there: the Worker cannot start the server outside the
project, or the verified Main's call is refused.

## Order

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-710/steps.zsh 00`, `W`, then (user) `I`, then `V` | see `scripts/adopt-710/README.md` | none | none |
| 2 | `VERIFY710_MODEL=<model> zsh scripts/verify-710/steps.zsh preflight` (recreates every project; writes the claude-host material into `single` and `sha256`) | Main | none | one short `claude -p` reply |
| 3 | `... layout`: (1) `discover_project_root` from the repository, `dev`, a Task Worktree and a subdirectory of it is `<repo>`; the Worktree checks out the committed configuration; no `<worktree>/docs` link; unquoted unknown-Task message | Main | none | none |
| 4 | `... artifacts`: (2) `task_register` and `task_revise` refuse missing, key-mismatched and perfunctory `dependency_artifacts` (`ok`, `none`, `#12`, `run after 1`, multi-line, over 80 characters), naming the field path; a valid artifact passes; `task_graph` edges carry `artifact`; the backup Mermaid edge is `T1 -->\|"…"\| T2` with escaping | Main | none | none |
| 5 | `... worker`: (3) a real Claude Worker launched by `graphtraj delivery --swarm-input` commits `docs/710-worker.md`, runs the graphtraj CLI in its sandbox and calls `submit_result` through the host-bound MCP channel. Its MCP definition has no cwd (launch record). An MCP server it starts outside the project serves a relative `arguments_file` from its Worktree. `send` and `resume` from the verified Main reach it | Main | none expected (headless Worker and Main) | model turns |
| 6 | `... budget`: (4) one rejection gives `corrections` +1, the idempotent repeat +0, and exceeding `correction_rounds: 0` gives one notice; the Worker is stopped only if live | Main | none expected | the rejected Worker may take turns |
| 7 | `... sha256`: (5) `git init --object-format=sha256`, then setup, register, Worktree, commit, `submit_result`, `decide_result`, `task_integrate`, cleanup and doctor; 40-hex OIDs refused | Main | none expected | model turns |
| 8 | `... cleanup` (stops only a Worker still live), then `zsh scripts/adopt-710/steps.zsh C` after acceptance | Main | none expected | only if a Worker is still live |

Each step waits for all its work, prints CHECK/FACT lines and a VERDICT, and last a ready-to-paste next command.
`VERIFY710_*` knobs are only for Engineer rehearsal; Main leaves them unset.
