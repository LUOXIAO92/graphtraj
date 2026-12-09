# Task 704: graphtraj 0.14.1 | graftling 0.14.1 adoption and Claude Code 2.1.340 real-host checks

Under test: `<Harness>/.venv-runtime` after `scripts/adopt-704/steps.zsh` installed graftling 0.14.1 (built from
`<Harness>/graftling` tag `v0.14.1`) and graphtraj 0.14.1 (built from this Worktree's HEAD) and refreshed the
Harness's Claude Host material with `graphtraj claude-host --project <Harness> --write`.
Specs: `docs/specs/claude-host-tool-run-and-setup-ux.md` §3.3 and
`docs/specs/execution-budget-and-issue-backup-rendering.md`.

Nothing writes `~/.claude.json`, a trust store, a user setting, Conda or system Python. The Harness is only read.
Projects are `/tmp/graphtraj-704-{claude,uninstall,empty}` and evidence is in `<Harness>/tmp/704/verify`, each with
the mark `.made-by-verify-704`; cleanup removes only marked directories and keeps `<Harness>/tmp/704/backup`.
Claude Code runs in a clean environment; `VERIFY704_PASS_ENV` names variables to pass to it (default: none).

## Order

| # | Command | Who | Native dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-704/steps.zsh 00`, then `W` | Main | none | none |
| 2 | `zsh scripts/adopt-704/steps.zsh I` | the user, or Main under the standing exception | none | none |
| 3 | `zsh scripts/adopt-704/steps.zsh V` | Main | none | none |
| 4 | `zsh scripts/verify-704/steps.zsh preflight` | Main | none | one short `claude -p` reply |
| 5 | `... cli` (version, claude-host write/uninstall, runtimes, doctor, budget gate, Issue backup rendering) | Main | none | none |
| 6 | `... plugins` (`claude plugin validate`, `node --check`) | Main | none | none |
| 7 | `... roundtrip` (written `host_context.mjs` `tool.run` in node, real RT context process, NativeCalls) | Main | none | none |
| 8 | `... live` (`claude -p` calls `mcp__graphtraj__tasks` in the isolated project) | Main | none expected | model turns |
| 9 | `... cleanup`, then `zsh scripts/adopt-704/steps.zsh C` after acceptance | Main | none | none |

`live` prints `RESULT-704 live: ROUNDTRIP`, or `BOUNDARY` with the facts of where Claude Code stopped (folder
trust, MCP approval, login or plugin load in print mode); only a `No matching` refusal (an unprepared call reached
the host) is a FAIL. Rollback: `zsh <Harness>/tmp/704/backup/tools/steps.zsh R` restores the venv and the Claude
host files.
