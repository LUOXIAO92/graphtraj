# Task 698 scope 3: real `pi --mode rpc` acceptance of the Pi Main completion check

Under test: GraphTraj built from this Worktree's HEAD with the Pi checker fix (`extension.mjs` passes the running
Pi's `agentDir` to `DefaultResourceLoader`), with production graftling 0.14.0 copied from `<Harness>/.venv-runtime`.
Spec: `docs/specs/main-session-entry-and-finish-check.md`, 「全宿主 Main 完成检查默认 10 分钟静默延迟」.
The isolated project sets `main_finalize.quiet_seconds: 20`.

Pi only. `steps.zsh` is `scripts/verify-697/steps.zsh` with its own layout (`<Harness>/tmp/698/verify`,
`/tmp/graphtraj-698-pi`, `/tmp/graphtraj-698-empty`, mark `.made-by-verify-698`, values file
`<Harness>/tmp/698/run-values.env`). It reuses the unchanged driver, judge, diagnosis and recording proxy in
`scripts/verify-697` (`drive697.py`, `judge697.py`, `diag697.py`, `proxy697.py`). The criteria and their
observation are those in `scripts/verify-697/README.md`, and the summary line is `RESULT-697 pi PASS|FAIL`.

## Order (`zsh scripts/verify-698/steps.zsh <step> [pi]`)

| # | Step | Native dialog | Network |
| --- | --- | --- | --- |
| 0 | `values` (optional, once; `V698_PI_ARGS`, `V698_PASS_ENV`) | none | none |
| 1 | `preflight` | none | none |
| 2 | `setup` | none | none |
| 3 | `auto` (unattended, at most 16 min) | none (Pi runs with `--no-approve`) | model turns |
| 3b | `diag pi` (only after a FAIL) | none | none |
| 4 | `cleanup`, then `zsh scripts/adopt-698/steps.zsh C` | none | none |

`scripts/adopt-698/steps.zsh` (`00`, `W`, `I`, `V`, then `C`; `R` rolls back) installs the same commit's wheel into
`<Harness>/.venv-runtime`, keeping a rollback copy in `<Harness>/tmp/698/backup`. It never touches
`<Harness>/tmp/697/backup` or any older backup.
