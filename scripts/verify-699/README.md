# Task 699: real `pi --mode rpc` acceptance of the Pi Main completion check

Under test: GraphTraj built from this Worktree's HEAD, with production graftling 0.14.0 copied from
`<Harness>/.venv-runtime`. HEAD carries the Pi checker fix: the forked checker gets its own `session_start`
(`bindExtensions`) and Pi's built-in MCP extension, so it reads the task graph through the `graphtraj` CLI
(bash) and the `graphtraj` MCP server as its own Session, never as Main.
Spec: `docs/specs/main-session-entry-and-finish-check.md`, 「全宿主 Main 完成检查默认 10 分钟静默延迟」.
The isolated project sets `main_finalize.quiet_seconds: 20`.

Pi only. `steps.zsh` is `scripts/verify-698/steps.zsh` with its own layout (`<Harness>/tmp/699/verify`,
`/tmp/graphtraj-699-pi`, `/tmp/graphtraj-699-empty`, mark `.made-by-verify-699`, values file
`<Harness>/tmp/699/run-values.env`). Setup also links the candidate venv's `graphtraj` into
`<Harness>/tmp/699/verify/bin`, which is first on the Pi process's `PATH`. It reuses the unchanged driver,
judge, diagnosis and recording proxy in `scripts/verify-697` (`drive697.py`, `judge697.py`, `diag697.py`,
`proxy697.py`). The criteria and their observation are those in `scripts/verify-697/README.md`, and the
summary line is `RESULT-697 pi PASS|FAIL`.

`V699_PASS_ENV` names the variables passed from Main's environment into the Pi process (for example the
configured provider's key name). It has no default: when unset, none is passed.

## Order (`zsh scripts/verify-699/steps.zsh <step> [pi]`)

| # | Step | Native dialog | Network |
| --- | --- | --- | --- |
| 0 | `values` (optional, once; `V699_PI_ARGS`, `V699_PASS_ENV`) | none | none |
| 1 | `preflight` | none | none |
| 2 | `setup` | none | none |
| 3 | `auto` (unattended, at most 16 min) | none (Pi runs with `--no-approve`) | model turns |
| 3b | `diag pi` (only after a FAIL) | none | none |
| 4 | `cleanup`, then `zsh scripts/adopt-699/steps.zsh 00` | none | none |

`scripts/adopt-699/steps.zsh` (`00`, `W`, `I`, `V`, then `C` after acceptance; `R` rolls back) installs the
same commit's wheel into `<Harness>/.venv-runtime`, keeping a rollback copy in `<Harness>/tmp/699/backup`. It
never touches `<Harness>/tmp/697/backup` or any older backup; `V` checks that their files are unchanged since `00`.
