# Task 697 scope 1: real-host acceptance of the completion-check quiet delay

Under test: GraphTraj built from this Worktree's HEAD, which contains `8f4fe8b4` (695 + 696), with production
graftling 0.14.0 copied from `<Harness>/.venv-runtime`. Spec: `docs/specs/main-session-entry-and-finish-check.md`,
「全宿主 Main 完成检查默认 10 分钟静默延迟」, acceptance 2. Each isolated project sets `main_finalize.quiet_seconds: 20`.

## Run-time values (never committed or printed)

Main gives them once on the `values` command line; the step writes `<Harness>/tmp/697/run-values.env` (mode 600):

| Variable | Meaning |
| --- | --- |
| `V697_CODEX_ARGS` … `V697_PI_ARGS` | extra launch arguments per host (for example the model option); optional |
| `V697_DSH_PROFILE` | the long-lived DSH profile for the interactive Main (default `tui`) |
| `V697_HOSTS` | hosts to run (default `codex claude agy dsh pi`) |

## Order (`zsh scripts/verify-697/steps.zsh <step> [host]`)

| # | Step | Who | Native dialog |
| --- | --- | --- | --- |
| 0 | `values` | Main, once | none |
| 1 | `preflight` | Main | none |
| 2 | `setup` | Main | none (writes agy's managed Sidecar entry; `cleanup` uninstalls it) |
| 3 | `probe` | Main | none: each host answers one line in an empty project. Prints RUNNABLE / NOT RUNNABLE with the cause class |
| 4 | `trust <host>` | **USER** | one: the host's folder/workspace trust |
| 5 | `user <host>` | **USER** | one: Allow the probe-file write if the host asks |
| 6 | `judge <host>` | Main | none |
| 6b | `dsh-pause` (DSH only, same open session) | **USER** | one: Allow the `tasks` MCP call if DSH asks |
| 7 | `cleanup` | Main | none |

Steps 4–6 repeat for each runnable host. The user starts every host with `zsh steps.zsh launch <host>`. It runs the
host in its project through the recording proxy `ROOT/bin/<host>` (`proxy697.py` records each start and execs the real
program in the same pid) and adds the run-time arguments without printing them.

## How each criterion is observed (`judge697.py`)

The user sends R1…R6 prompts, each as soon as the previous reply appears, for at least two quiet windows, then waits.

- **(a) Non-blocking turn end.** Each next prompt is accepted less than one window after the previous one. The times
  come from the host's own Session file, matched by this run's nonce. For Codex, Claude Code and agy, `quiet.jsonl`
  also shows a later turn end armed inside the earlier window.
- **(b) Reset with zero checkers.** The prompts span more than one window, so a timer that was not reset would have
  fired. Zero `checks/*` checker records and zero checker-marked proxy starts appear before the last prompt plus the
  window. `quiet.jsonl` also shows each pending check `replaced` or `cancelled`.
- **(c) Only `actionable` wakes Main.**
  - The first checker is `actionable` (`delivered: true` in `quiet.jsonl`).
  - `probe-697.txt` then holds `DONE-697`, with no user prompt in between.
  - A later `completed` or `waiting` checker is followed for two windows by no checker, no new armed turn end and
    no probe change.
- **DSH pause.**
  - The binding records `user_pause.paused: true`.
  - After the PAUSE and STILL turns, zero checkers start for two windows. Without the pause, DSH would check after
    each turn end, because it keeps no completion boundary.
- The DSH idle wake through `agent.send(..., 'next-turn', true)` and `agent.status`, and the Pi wake through
  `ctx.isIdle()`, `ctx.hasPendingMessages()` and the captured `ctx`, are what (c) exercises on those hosts.
- Resets on those hosts come through `agent/status` and `agent/inbox/claimed` (DSH) and through input or a new turn
  (Pi).

`RESULT <host> WAIT` means a window is still running; run `judge <host>` again after two minutes.

A host whose `probe` says NOT RUNNABLE stays unexecuted with that reason; no stand-in replaces it.
