# Task 662: adopt GraphTraj dev 4c33c112 (661's default task_graph view) into production

User decision `20261129T230429.588448+0900`: the old backups `tmp/653` and `tmp/660` are deleted; install the new
production. Only the graphtraj wheel changes. graftling stays `0.12.0` (`v0.12.0` = `84795a34`, 660's wheel): no
release, no push of graftling or GraphTraj, no tag, no PyPI. Nothing here starts agy or Antigravity.

The live Claude Main's completion check stays **paused** (the user's request). No step calls `bind_main_finalize`, a
resume, or writes the Main's binding `<runner>/main-sessions/finalize_<sha256("claude:"+Main)>/session.yml`.
00 snapshots its `user_pause` and `summary_issue`; I, Mr and done require both unchanged.

## Values (fixed in steps.zsh; paths derive from the Worktree's location)

| name | value |
|---|---|
| TARGET | `4c33c1126bbb05c819ec1ffe2aed3ec10496f9f9` = GraphTraj dev (661 correction 2). HEAD differs from it only under `scripts/adopt-662/` |
| production now | graphtraj from 660's `wheels-1cfc1a80` (sha256 `9f015506…`), graftling 0.12.0 from 660's `wheels-0.12.0` (sha256 `55d94100…`) |
| new wheel (B) | `<state>/tasks/662-production-adoption-661/adoption/wheels-4c33c112/` (`SHA256SUMS`, `COMMIT`) |
| graftling | 660's `wheels-0.12.0`, unchanged; RECORD, direct_url and package files must be byte-identical before and after |
| suite (GR) | REUSED: Task 661's `realhost/G-20261129T223510` on exactly TARGET, graftling wheel from git archive `84795a34`, TMPDIR `/tmp`, 6 shards: 1 failed (516-known), 3779 passed, NEW 0 |
| known non-blocking ids | ONLY those in Task 516's current definition (via 516's `task.yml` `current_definition`) |
| backup | `<Harness>/tmp/662/backup`: venv, hook copy, 3 entries, the 4 Antigravity files, `.agents/skills` manifest, R's tools. Kept until the user releases it |
| other backups | every other `<Harness>/tmp/*/backup` (possibly none now): listed at 00, required unchanged at I |
| raw output | `<state>/tasks/662-production-adoption-661/realhost/main-raw/` |
| scratch | `<Harness>/tmp/662`, `/private/tmp/vproject-662` (V, I: MCP and Codex entries) |
| child, done word, model | `n662`, `DONE-662`, `claude-opus-5-5` |

## Steps

Run each as `zsh <Worktree>/scripts/adopt-662/steps.zsh <step>`, in this order:

00 → B → GR (G only if GR fails) → V → Mpre → USER `/exit` + I → USER `claude --continue` → M → (turn end) → Mr → N → Nr → done.

Each step prints who runs it, its dialog and its login, then its `CHECK 662 …` lines (reused helpers print
`CHECK 593/503/617 …`), then its verdict, and the ready-to-paste next command last. Its own process waits for all its
work. Every started process gets the allowlist environment (`clean()`: HOME USER PATH TERM TMPDIR LANG); `cred_guard`
STOPs on any credential-like name.

| step | who | dialog | login | what it checks or does |
|---|---|---|---|---|
| 00 | Main (read only; creates `tmp/662`) | none | one `claude -p` probe | zsh, TMPDIR outside the Harness; dev = TARGET; product guard; production = 660's wheels by sha256; both wheel directories verify; graftling fingerprint; the Claude hook copy and entries, 655's Stop hook in `settings.local.json`, `.mcp.json`'s host; Codex hooks file (information); the 4 Antigravity files present; backups listed; Task 662 ready; the probe (READY-662, model, `apiKeySource none`); Main's Session; the **pause snapshot** (`user_pause.paused` true) and the checker directory names |
| B | Main | none | no | graphtraj wheel from git archive TARGET: wheel = archive; no desktop files; Antigravity host and Stop hook present; **661 marker** (`graph["history"]`, coarse finished roots, the tools description); data files = archive manuals; entry points and Requires-Dist identical to 660's `wheels-1cfc1a80` (`graftling<0.13,>=0.12.0`); the reused graftling wheel's sha256 and COMMIT |
| GR | Main, read only | none | no | 661's record: candidate = TARGET exactly; graftling wheel from git archive `84795a34` (v0.12.0); the test interpreter's graftling 0.12.0; temp root outside the Harness; launch environment names; 6 shard logs; failures classified against 516 only. `RESULT 662 G/GR` |
| G (fallback) | Main, Runtime background command | none | no | Only if GR fails: the full suite through `run_test_shards.py`, 6 shards, `-rA`, this Worktree + 660's graftling wheel, TMPDIR outside the Harness; waits for its shards, then runs `GR g` and prints the RESULT last |
| V | Main (scratch only) | none | no | Scratch venv (new graphtraj wheel + 660's graftling wheel). A scratch project gets copies of production's 10 files with production paths mapped to scratch ones; the **new wheel's** Claude host `configuration --write` and Antigravity host `configuration --project <scratch> --write` run there; the output mapped back is the prediction `adoption/vpred/`. Each file is named UNCHANGED, CHANGED or NEW. MCP and Codex hook entries in `/private/tmp/vproject-662` |
| Mpre | Main | none | no | B, GR, V passed; no member Worker or swarm batch; `a_guard`: nothing but the live Main's own Claude host (exempt, information) uses production. Then Main tells the USER to `/exit` and run I |
| I | **USER**, Terminal after `/exit` | none (one Enter) | no | STOPs if `tmp/662/backup` exists; strict guard (any process on `.venv-runtime` blocks); backup; ONE `pip install --force-reinstall --no-deps --no-index` of the graphtraj wheel only; graftling byte-identical; installed files = wheel; manuals; pip check; 661 marker; both `configuration --write`; **every one of the 10 files = V's prediction**; `.agents/skills`, other backups and the pause unchanged; MCP and Codex entries. A failure after INSTALL-STARTED prints the R command. Prints the USER's next line `cd <Harness> && claude --continue` |
| `claude --continue` | **USER** | **none expected** | the running Main | If the graphtraj-claude-host trust dialog appears: trust, tell Main. Any other dialog: Esc, tell Main |
| M | Main (resumed) | none | no | [a] tool list: only `mcp__graphtraj__subagents` and `tasks`. [b] one `subagents status` and ONE `tasks` `task_graph` with DEFAULT arguments `{}`, both inline, no file opened. [c] the paused Stop hook (below); Main ends its turn after [b]; the USER says "continue" |
| Mr | Main, read only | none | no | rec593.py: both calls after I without error. **`v662.py judge`** (661's x661 rule, correction 2): exactly one default-argument task_graph call, a main-chain assistant tool_use timed after I; other record types counted, never calls; result inline, not saved; bytes (before 155,093; 661: 7,736); view current; ids, coarse nodes (only task_id/title/status/outcome) and history equal 661's expectation computed from the production state; 662 open. **Stop hook observable** and the pause |
| N / Nr | Main | none | approved Claude login | As 660: one advisor member creates `n662` without tools; DONE-662; one notice; retire |
| done | Main, read only | none | no | Every CHECK of 00, B, GR, V, Mpre, I, Mr, Nr (plus I0 after a set-aside run); production graphtraj from `wheels-4c33c112`, graftling from 660's `wheels-0.12.0`; graftling byte-identical; the pause unchanged; the backup kept |
| R | **USER** (Main asks first; `/exit`) | none (one Enter) | no | From `tmp/662/backup/tools/steps.zsh`: the whole venv (graphtraj from 660's `wheels-1cfc1a80`, sha256 in direct_url; graftling 660's), hook copy, entries, Antigravity files |
| I0 | Main | none | no | As 660: moves a rolled-back backup and its I/R records aside |

## What the Stop hook does while paused (from the code)

- `runtimes/claude/stop_hook.py` `native_event`: the verified Main's binding exists, so `_retain` appends one line to
  `stop-events.jsonl`, then `check_main_finalize` runs.
- `execution/main_finalize.py`: `no_task_result` returns None when paused; `_recover_stale_checks` may record an
  earlier unrecorded check as ended; then the Claude adapter's `check()` returns None because
  `user_pause.paused` is true, so the response is empty (`{}`).
- So no `checks/<child>` directory is created, no model runs, nothing is shown, Main is not continued.
  The real binding shows this: its `stop-events.jsonl` keeps growing while paused.
- **Mr checks exactly that:** at least one Stop event after I's install end, the checker directory names equal 00's
  list, no skipped Stop of this Session, and `user_pause`/`summary_issue` equal 00's snapshot.

## What changes in production

| file | change (V predicts it; I requires it) |
|---|---|
| `.venv-runtime` graphtraj | 1cfc1a80 → 4c33c112 (`task_graph.py`, `interfaces/tools.py`, `manuals/task-delivery/references/command-inputs.md`) |
| `.venv-runtime` graftling | **unchanged** |
| hook copy (3 files), `.mcp.json`, `.claude/settings.local.json` (655's Stop hook kept), `.graphtraj/claude-host/config.json` | **UNCHANGED** in the rehearsal (no runtime, plugin or settings code changed 1cfc1a80..4c33c112) |
| `.agents/plugins/graphtraj/` (3), `.graphtraj/antigravity-host/config.json` | **UNCHANGED** in the rehearsal |

V's CHECK requires all 10 UNCHANGED. If real production differs (for example a user edit since 660), V FAILs,
names the file and STOPs before anything is installed.

## Rehearsal (`zsh rehearse.zsh`; outputs in `rehearsal/`, user paths replaced)

Everything runs through `zsh steps.zsh <step>` against scratch copies under `$TMPDIR/r662`. Real production and the
Harness state are only read.

**Setup**
- **Fake production**, built by the real product from 660's **real** wheels: `graphtraj setup`, then the 1cfc1a80
  product's own Claude `configuration --write` (with 655's Stop hook) and Antigravity `configuration --write`.
- Every Task's `task.yml` and definitions are copied, so the Task graph has production's shape (569 Tasks).
- FIXTURES:
  - another backup `tmp/653/backup` and `.agents/skills/fixture`;
  - a continuity record;
  - the Claude Main's **PAUSED** binding, shaped as the real one: `user_pause {paused: true, revision: 1}`,
    `summary_issue '661'`, one earlier unrecorded checker directory and one Stop event.
- Stubs: `claude` and `ps`.
- **The Main's turn end:** the REAL Stop hook command from `settings.local.json`, run with a Stop event against the
  paused binding. It answered `{}`, appended one Stop event, recorded the stale fixture checker as ended, and
  created no checker.
- **M[b]:** `standin662.py` calls the REAL `graphtraj-mcp` of the fake production after I (`task_graph`,
  arguments `{}`). It writes native-like records, including the untimed `api-request-blob` and `last-prompt`
  copies.

**Results**
- **00, B and GR (on 661's REAL record): PASS.** GR: `1 failed, 3779 passed, 48 skipped`, the failure 516-known,
  NEW 0.
- **G fallback** through `run_test_shards.py` with `-k`: 4 REAL tests passed, then `GR g` PASS. The tests:
  - `test_runtime_distribution.py::test_wheels_have_separate_owners` (repository fixtures);
  - `test_task_index.py::test_hot_read_uses_the_index_and_native_writes_advance_it`;
  - `test_current_view_expands_scope_and_folds_history`;
  - `test_current_view_keeps_reached_finished_roots_coarse_and_counts_the_rest`.
- **V:** all 10 files UNCHANGED; MCP and Codex entries pass.
- **Mpre:** PASS, with the live Main's host exempt.
- **I:** one pip call; graftling byte-identical; 10/10 files EQUAL to V's prediction; skills, other backup and
  pause unchanged.
- **Mr: PASS.** 2,134 bytes inline; 5 Tasks (516, 662 open; 502 input; 493, 661 coarse); history 133; ids equal
  the expectation; 1 Stop event since I, no new checker.
- **N and Nr** (fixture records as 660): PASS.
- **done: 136 CHECK PASS, 0 not passed.**
- **R** from the backup's own copy: graphtraj back to `wheels-1cfc1a80`. Then I0 (moves `run1` aside), then I0 again.

**Rehearsed STOPs (`rehearsal/raw-stop/`, console)**
- GR with a NEW failure: a COPY of 661's record with `test_wheels_have_separate_owners` turned FAILED.
  `RESULT 662 G/GR: FAIL … NEW ids: 1`.
- Mpre with a member Worker (ps fixture).
- I with a stray `$RT` process (the Main's host still running). STOP before the backup; production unchanged.
- I with the backup present.
- Mr with the task_graph result **saved to a file**: the notice ends with a period after the path. The fixed
  `SAVED` pattern still names the file correctly, and the judge reads it for information. Then FAIL "shown inline".
- Mr with the **pause changed** (fixture `paused: false, revision: 2`, restored after): FAIL.

**Not rehearsed**
- Real production, its real backups and `ps`.
- Real Claude Code: the probe, `/exit`, `claude --continue`, M, N, and Claude Code's real display limit and record
  shapes.
- The full suite (GR reuses 661's real run).
- `/private/tmp` scratch paths.
