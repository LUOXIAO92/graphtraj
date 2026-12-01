# Task 676 stage 2: release graftling 0.13.0 and adopt it with GraphTraj (668 + 673 + 675 + 677) into production

V is a parameter: **0.13.0** was the version the user confirmed (Worldline `user-decision`
`20261130T192724.703057+0900`; tag v0.13.0 = `da9e4ca` is published and stays unchanged). Since Stage 2b, 00 accepts
any x.y.z at or above 0.13.0 (for example 0.13.1, should the user choose a follow-up release); prep accepts only a
version and marking in `steps.zsh`'s RECORDED list (now `0.13.0:incompatible` and `0.13.1:compatible`, user-decision
`20261201T104804.639054+0900`: Main runs `00 0.13.1`, then `prep 0.13.1 compatible`). Stage 2c: T's Task 516 matcher
compares ids without `tests/` and reads ids written in Markdown bold (evidence `rehearsal-2c/T-516-matcher.txt`, Main's
T 0.13.0 record: NEW 6 -> 4, the two timing tests known).

**Stage 2b (release completeness).** Main's T on 0.13.0 found the bundled manifests `dsh/package.json`,
`pi/package.json` and `claude-plugin/.claude-plugin/plugin.json` still at 0.12.0 in v0.13.0 (the 672-inherited prep
changed only `__version__` and CHANGELOG). Now prep STOPs, writing nothing, unless both `PUBLIC_API.md` copies record
`- V is <marking>` in section 7, then sets `__version__`, the three manifests and the CHANGELOG heading; W fails unless
the built wheel's `__version__` and all three manifests equal V (`a676.py wheel-manifests`; the published v0.13.0 wheel
fails it). README and install-doc release edits remain the releaser's dev commit, as for 0.12.0. Rehearsal:
`rehearse-2b.zsh` → `rehearsal-2b/` (prep STOP, prep, merge+tag in a clone, W for 0.13.1).

Adapted from `scripts/adopt-672/` (Task 672's bundle). Nothing in this directory tags, merges or
pushes by itself, starts agy, agentapi, the Sidecar or Antigravity, or touches production or `~/.gemini` before the
USER's step I. Stage 1 ran it only against scratch copies (rehearsal below).

## Before Stage 2 can start

- **The real judge.** `scripts/verify-676/steps.zsh judge` must end `VERDICT 676 judge: PASS` first.
- **pyproject.toml.** This Worktree still requires `graftling>=0.12.0,<0.13`, which admits the published 0.12.0
  (no Sidecar, no handshake). Step 00 STOPs on it and prints the one-line change `"graftling>=0.13.0,<0.14",`.
  Stage 2 commits that line (and any `guides/hosts/antigravity.md` prerequisite version line) after the real judge
  passed; its HEAD is then TARGET, the graphtraj that W builds and I installs.
- **The marking.** graftling's CHANGELOG marks each version compatible or incompatible (PUBLIC_API.md section 7).
  0.13.0 is **incompatible**, the user's recorded decision (Worldline `user-decision`
  `20261201T005746.440353+0900`; since 674, `configuration --write` also writes a managed Sidecar into
  `~/.gemini/config` by default). 00 prints `prep 0.13.0 incompatible`; `prep` refuses any other marking.

## Steps (`zsh scripts/adopt-676/steps.zsh <step> 0.13.0 ...`)

00 → prep → [user confirms the release; Main runs prep's three printed commands] → W → T → P → [Main exits] → USER I
→ USER resumes Main → done. Rollback: R. Every step prints who runs it, its dialog (none), its `CHECK 676` lines, its
verdict, and LAST the ready-to-paste next command with real values. Raw outputs go to `<Harness>/tmp/676/raw/`.

| step | who | what |
| --- | --- | --- |
| `00 V` | Main, read only | TMPDIR outside the Harness; V = 0.13.0; graftling dev checkout on dev at/after `d5445ad7` (677), clean, main an ancestor of dev, `<Harness>/graftling` on main and clean, no tag vV; TARGET = this Worktree's HEAD contains `3adf26cb` (677 bundle), clean; the pyproject requirement (STOP + one-line change); no backup yet; production config present; production versions and `~/.gemini/config/config.json` presence (information) |
| `prep V M` | Main | In `<Harness>/.graphtraj/core/worktrees/graftling-dev`: `__version__ = V`, CHANGELOG `## Unreleased` → `## V (M)`, one commit on dev. Prints, for after the user confirms: `git -C <Harness>/graftling merge --ff-only dev`, `tag -a vV`, `push origin dev main vV` (the user authorized merging the release into main) |
| `W V` | Main | tag vV = main = dev; wheels from `git archive vV` and `git archive TARGET` into `<Harness>/tmp/676/wheels-V` (SHA256SUMS, COMMITS); graftling wheel version V; graphtraj Requires-Dist admits V, excludes 0.12.0 |
| `T V` | Main, Runtime background command (waits for every shard) | Reuses a finished record `<Harness>/tmp/676/suite-<TARGET>` for exactly TARGET and the same graftling wheel; otherwise the full suite through `scripts/run_test_shards.py`, 6 shards, in this Worktree (clean, HEAD = TARGET) installed editable in a scratch venv with the vV wheel; pytest temp under `TMPDIR=${TMPDIR:-/tmp}`, outside the Harness (checked, and said in its output). FAILED/ERROR ids against Task 516's CURRENT definition only (its `task.yml` `current_definition`); ABNORMAL shards fail |
| `P V` | Main, scratch only | Scratch venv with both wheels; a scratch project with copies of production's 5 Antigravity files (now with `register_agentapi.py`) and its project config; a scratch `--gemini-config-dir` with a read-only copy of `~/.gemini/config/config.json` (and this project's Sidecar directory, when present); the NEW product's `configuration --project <scratch> --write --gemini-config-dir <scratch>` and the exempt append; mapped back (scratch venv → `.venv-runtime`, scratch project → Harness, scratch Sidecar id → this project's id) → `<Harness>/tmp/676/predict/{harness,gemini}/`; lists UNCHANGED/CHANGED/NEW against production and `~/.gemini/config` |
| `I V` | **USER**, normal Terminal, after Main exited, no agy running | Needs W, T and P passed. Strict guard (any process naming `.venv-runtime`, or any `agy`, blocks; never killed). Backup to `<Harness>/tmp/676/backup` (whole venv, the 5 files, the config, `~/.gemini/config/config.json`, this project's `sidecars/<id>/`; absent ones listed; R's tools; kept until the user releases it). ONE `pip install --force-reinstall --no-deps --no-index` of both wheels; Antigravity `configuration --project <Harness> --write` WITH the managed Sidecar into `~/.gemini/config`; THEN `task_graph.exempt_tasks: ["516"]` appended to `.graphtraj/core/config.yml`; `graphtraj doctor`; versions; wheel files; pip check; every written file (Harness and `~/.gemini/config`) equals P's prediction. A failure after the install began prints R |
| `done V` | Main (resumed), read only | production graftling V and the TARGET graphtraj from the wheels; `NoticePush`, `AgentapiHandshake`, `run_sidecar` importable; the exempt key; `graphtraj doctor`; `graphtraj task graph --view current`; `graphtraj-mcp` initialize + tools/list names subagents and tasks; the Sidecar's `command` is production's executable Python; files still = prediction; backup kept |
| `R` | **USER**, after Main exited, no agy running | `zsh <Harness>/tmp/676/backup/tools/steps.zsh R`: restores the venv, the 5 files, the config, `config.json` and the Sidecar directory, removing what was absent before; the replaced ones go to `backup/after-install-<time>` |

The config edit appends text, so comments and other keys stay; `a676.py exempt` refuses (changes nothing) when
`task_graph` already has another value. `<Harness>/tmp/662/backup` and every other backup are never touched. The
Sidecar is only configured: it starts with the next agy launch and registers agentapi with this project's host.

## Rehearsal (`zsh rehearse.zsh [V]`; outputs in `rehearsal/`, paths replaced)

Scratch only, under `$TMPDIR/r676a`: a clone of the graftling dev checkout (dev, main worktree, tags); a clone of this
Worktree's HEAD with the one-line pyproject change committed; a fake Harness (a git project after `graphtraj setup`)
whose `.venv-runtime` holds graftling v0.12.0 and GraphTraj `4c33c112` (what production runs now, Task 662) with that
product's Antigravity files; a scratch HOME (`ADOPT676_HOME`) whose `.gemini/config` holds an unrelated key and
Sidecar; a `ps` stub (the sandbox refuses `ps`). T runs only `-k "connectivity or sidecar"` in 1 shard through the
same `run_test_shards.py` entry (real tests using the repository fixtures; other shards would collect nothing).

| run | verdict |
| --- | --- |
| `00` on this Worktree's own pyproject | FAIL + STOP with `CHANGE NEEDED ... "graftling>=0.13.0,<0.14",` (as intended) |
| `00`, `prep 0.13.0 incompatible`, merge + tag in the clone, `W`, `T`, `T` again (REUSED), `P`, `I`, `done` | PASS each (see `rehearsal/`) |
| `I` again with the backup present | FAIL: STOP before anything, next "tell Main (production unchanged)" |
| `R` | PASS: graphtraj `4c33c112` and graftling 0.12.0 back, the key, `register_agentapi.py` and the Sidecar gone, `config.json` as before (`after-R.txt`) |

Not rehearsed: real production, its processes and `ps`; the real `~/.gemini/config`; the push; the full suite; Claude
Code's resume; the Sidecar actually running under agy.
