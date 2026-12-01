# Task 680 scope 2: graftling 0.14.0 release and production adoption

These steps adapt `scripts/adopt-676`. The step list, who runs each step, and what each step checks are at the
top of `steps.zsh`. Every step prints its CHECK lines and its VERDICT. Last, it prints the next command to paste.

## Prerequisites (in order)

1. `scripts/verify-680`'s `judge` reports `RESULT all PASS` on the real host.
2. Stage 2's one-line change is committed in this Worktree only after step 1. `00` STOPs and prints the line:
   `"graftling>=0.14.0,<0.15",`
3. **The user's decisions** (Worldline user-decision `20261201T213421.240565+0900`):
   - **The member hook fix is approved.** `cda8049f` (graftling `agent/680-member-hook`) is merged into dev and
     released in 0.14.0. If dev lacks it, `00` STOPs and prints the exact fast-forward command:
     `git -C <graftling-dev> merge --ff-only agent/680-member-hook`.
   - **0.14.0 is INCOMPATIBLE.** `prep 0.14.0 incompatible` writes the section 7 record into both
     `PUBLIC_API.md` copies itself (the packaged copy is a symlink) and corrects the stale `Unreleased (674)` label
     to `0.13.0 (674)`. It does this in the same release commit as `__version__`, the three manifests and the
     CHANGELOG heading `## 0.14.0 (incompatible)`. The commit message cites the event. prep refuses any other
     marking.

4. `P`, `I` and `done` need the local lightweight checker model and thinking level. By default they read
   `V680_CHECK_MODEL` and `V680_CHECK_LEVEL` from the untracked `<Harness>/tmp/680/run-values.env`, which
   `scripts/verify-680`'s `values` step writes (mode 600, outside Git). Exported `ADOPT680_CHECK_MODEL` and
   `ADOPT680_CHECK_LEVEL` still win. So the printed next commands, and the user's `I` in a fresh Terminal, need
   no exported variable. The values are written only into the untracked
   `<Harness>/.graphtraj/antigravity-host/config.json`, as `"checker": {"model", "reasoning_effort"}`. They are
   never printed: P's diff shows `<run-time value>` instead.

## Order

```
(verify-680 values, once) -> 00 0.14.0 -> prep 0.14.0 <the recorded marking> -> [user confirms; Main runs the printed merge/tag/push]
-> W 0.14.0 -> T 0.14.0 (Runtime background) -> P 0.14.0 -> [Main exits] USER: I 0.14.0 -> USER resumes Main
-> done 0.14.0          rollback: zsh <Harness>/tmp/680/backup/tools/steps.zsh R
```

## Changes from adopt-676

- **The excluded version** is now the published 0.13.1, which lacks the antigravity child hooks.
- **The marking** is an argument, not a recorded table.
- **The new backup** goes in `<Harness>/tmp/680/backup`. The 662 and 676 backups are never touched.
- **P maps this project's existing Sidecar id** into its scratch copy of `config.json`. Production has had that
  Sidecar since 676. Without this, the prediction would duplicate the entry, and I's compare would fail. The
  rehearsal showed this.
- **P and I write the local checker override idempotently**, after the product's `configuration --write`.
  681's `configuration --write` keeps it.
- **`done` also checks:**
  - the antigravity child Runtime is available: graftling's `AntigravityDriver`, `antigravity_child_driver`
    and `AntigravityExecution`, GraphTraj's role mapping, the managed session and the Stop hook import in
    production;
  - production `hooks.json` names the Stop hook;
  - the override holds the given values;
  - 683: a default `worldline_read` through `graphtraj-mcp` answers a bounded slice (at most 20 events, at most
    256 KiB, with `total`/`start`/`stop`).

## Rehearsal

`zsh scripts/adopt-680/rehearse.zsh` runs every step against scratch copies under `$TMPDIR/r680a`:

- a graftling clone;
- a GraphTraj clone with the pyproject change;
- a fake production of graftling v0.13.1 and GraphTraj `96e502ba`, with a Sidecar;
- a scratch `~/.gemini/config`.

The checker values come only from a values file written by verify-680's `values` step. `values-grep.txt`
shows that the production override equals the file and that no value string appears in `rehearsal/`.

It runs prep once without a record (an expected STOP). For the second run it adds a scratch-only section 7 line
marked "REHEARSAL ONLY", an arbitrary choice that is not a decision. T runs 44 real tests through
`scripts/run_test_shards.py` with repository fixtures. The outputs are in `rehearsal/`.
