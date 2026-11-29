# Task 660: release graftling 0.12.0 (the Google Antigravity host) and adopt it, with GraphTraj's Antigravity Main host at the Harness root

User decisions (Worldline):
- `20261129T180045.565475+0900`: dispatch, covering the release (graftling dev, main, the tag and their push) and the production adoption. There is no PyPI or npm release.
- `20261129T180754.573774+0900`: the version is **0.12.0**, recorded as **incompatible** because of the `ANTIGRAVITY_*` removal (precedent 433), not because of the new host. GraphTraj's range is `graftling>=0.12.0,<0.13`.
- `20261127T190418.319112+0900`: the long-term authority to push agent branches and run the Windows workflow. P, W and X rely on it.

## Correction 1 (Main's real A STOPped on the live Claude Main's own host)

**Cause.**
- `members_idle A` ran 593-653's strict `guard()`, under which every process naming `$RT/` blocks.
- A runs, by design, with the Claude Main open. So the Main's own MCP host blocked: pid 15330, `<RT>/bin/python -m graphtraj.runtimes.claude.host serve --config <HOSTCFG>`, child of `claude --continue`.
- There were 0 member Workers or swarm batches.
- The rehearsal's ps fixture had no live Main during A.

**Fix (only `scripts/adopt-660/`; the product, TARGET, bundle, wheels and every other step are unchanged).**

1. **A uses `a_guard`.** It is guard with one exception, printed as information: the live Claude Main's own host.
   - The exempt process is exactly `$RT/bin/python -m graphtraj.runtimes.claude.host serve --config $HOSTCFG`, the command the product writes into `.mcp.json` (`claude/host.py` `adoption_material`), whose parent is a `claude` process. That parent is exempt too.
   - Only one such host is exempt. Two hosts exempt none.
   - Every other process naming `$RT/`, `$HOSTCFG` or Main's id still BLOCKS: a second Claude host, an Antigravity host, a runner_worker, a pytest, and so on. Budget timers stay non-blocking.
   - The member Worker and swarm batch check is unchanged. I and R keep the strict `guard`.
2. **Ar counts only what agy's host and conversation can cause** (`ag660.py judge`, read only). Between A and Ar the live Main's turn ends, 655's Stop hook runs a real checker, and Main makes its [A-c] call.
   - **Where the live Main's own activity writes.** The Stop hook and checker records (`<runner>/main-sessions/finalize_<sha>/` `session.yml`, `stop-events.jsonl`, `checks/<child>/`, and `claude-stop-skips.jsonl`) and the Claude transcripts are NOT in A's snapshot. The Claude Main's own inbox and cursor are in it, as information only. Ar prints this list.
   - **Continuity:** a claim by antigravity FAILs. The Claude Main's own calls write no claim, because it is already the current Main.
   - **Agent records:** a new Agent FAILs, and so does a change to anything but a read's own housekeeping. Housekeeping is graftling `_locked`/`_reconcile`: ending an execution whose owner died, releasing a dead wait or push holder, settling delivery. Any Main's status does it, [A-c] included. A new execution (a send or resume) or any other field FAILs. Housekeeping and byte-only rewrites are `INFO`.
   - **Runner member Sessions:** `budget-timer.yml*` and `parent-notices.jsonl` (the Runner's budget timer and parent-notice delivery) are `INFO`. Any other member Session activity FAILs when the Antigravity host served a control call, or when the member's `mapping.yml` names an `antigravity` parent, because only then can agy have caused it. Otherwise it is `INFO`, naming the member and its parent runtime, for Main to judge; for example, a budget notice can resume an idle parent member.
   - **Notices and host.log:** a notice queued for the agy conversation FAILs, and so does any host.log call beyond the reads.
3. **A tells Main what to do between A and Ar.** After printing, Main ends its turn and does nothing in the project until the USER says "agy closed". If the Stop check is actionable and Main is continued, Main only acknowledges that it is waiting and ends the turn again. Then [A-c], then Ar. The USER's text is otherwise unchanged.

**Rehearsed.**
- A with a ps fixture holding `claude --continue`, its host child and a budget timer: **A PASS**, with `a_guard: the live Claude Main's own host (NON-BLOCKING, information): pid 15330, parent 15320`.
- The same plus a stray `<RT>` Antigravity host: **A STOP** (`raw-stop/a-stray/`).
- The same plus a second, identical Claude host: **A STOP**, "2 found … exempts none" (`raw-stop/a-second-host/`).
- Between A and Ar: the REAL Stop hook run twice (after A, and after [A-c]; its checker is the stub claude) and a budget-timer write. Then **Ar PASS**: budget-timer.yml is INFO, Stop events since A: 2.
- **The woken-session STOP still FAILs** (a control call, the antigravity claim, the member file attributed to agy, route_notice).
- **done: 201 CHECK PASS, 0 not passed.**

**What Main reruns.** Nothing before A is rerun; A overwrites its own snapshot.
1. `zsh <Worktree>/scripts/adopt-660/steps.zsh A`.
2. Main ends its turn and waits.
3. The USER's agy session, as printed.
4. [A-c].
5. `zsh <Worktree>/scripts/adopt-660/steps.zsh Ar`.
6. `zsh <Worktree>/scripts/adopt-660/steps.zsh done`.

**Red line (spec D1.3).** Nothing here starts Antigravity, a session of it, or any `agy` subcommand. The only agy is the USER's own interactive `agy`, which the USER starts in their own terminal in step A. The rehearsal stands in for it with `standin660.py`.

## The Harness root's Claude Main and GraphTraj's Antigravity host (answered from the code)

**Summary.** The read-only agy check (`tasks` task_graph and agentless `subagents status`) does not claim Main. It runs while the Claude Main is open and idle. Nothing needs restoring after it.

**1. Only a control call claims Main.**
- The Antigravity host serves each call through the Claude host's per-call path: `src/graphtraj/runtimes/antigravity/host.py` `main_host_calls` → `runtimes/claude/host.py` `main_calls(..., 'antigravity')`.
- `claimable(entry)` only permits a claim. The claim itself is written by `execution/main_continuity.py` `require_control`, which only control paths call:
  - `tasks` task_graph is in `READ_FEATURES` (`require_feature_control` returns before it);
  - `subagents status` and `wait` skip `roots.require_control` in `interfaces/agents.py` `_operate_action`;
  - graftling's `_require_control` is reached only from send, resume, interrupt, requests, reply and retire (`control.py`).
- **The rehearsal also showed a refused control call claims Main.** The stand-in's `subagents create` failed, yet `continuity.jsonl` gained `antigravity:first-control`. The claim comes before the failure.

**2. Notices keep going to the Claude Main.**
- `route_notice` addresses every notice to `current_main`. That stays the Claude Session, because no claim was written.
- The agy session takes notices only from its own queue, `claim_main_notices(runner, session, 'antigravity')`, which stays empty.
- `acknowledge_ends` runs only for `wait`/`status` with an `agent`, and only on the caller's own queue.

**3. 655's Stop hook is unaffected.**
- `runtimes/claude/stop_hook.py` keys on the Claude `session_id` and its `finalize_<sha256("claude:"+session)>` binding. It reads no continuity record.

**4. The two hosts do not compete.**
- The Antigravity host has its own channel, `.graphtraj/antigravity-host/live/channel.json`, and `require_free_channel` checks per file.
- At exit it stops only what its own process owns (`stop_owned`). After reads that is nothing.

**If a control call happens anyway (Ar FAILs and prints RECOVERY):**
- The open Claude Code process's control calls are refused with `main-continued`.
- The USER `/exit`s the Claude Main and runs `claude --continue`, a new process.
- That process's first control call claims Main back (`claude:first-control`), and `_transfer_notices` moves any notices queued for the agy conversation to it.

**What agy's `subagents status` shows.**
- It lists the Main-created root Agents that `MainRoots` lets any verified Main see.
- It does not list the Task member Sessions the Claude Main dispatched: `_hierarchy` filters `task_sessions` by the caller's own `owner_connection`.
- `tasks` task_graph shows the whole project state.

**A read may rewrite an Agent record without changing it.** `AgentControl._locked` writes a record back when its text differs from the product's own serialization, or when `_reconcile` ends an execution whose owner died. Ar compares content (canonical JSON) and reports byte-only rewrites as `INFO`.

## What 0.12.0 is

graftling dev `ebf20b4e` (657, and 659's three fixes) plus one release commit.

**Release commit** `84795a34af07b1ea62972cda3676b41b48bb5e48`, "graftling 0.12.0 (660)":
- One commit on `ebf20b4e`, made in a sandbox clone.
- Author and committer `LUOXIAO92 <89069722+LUOXIAO92@users.noreply.github.com>`.
- Exactly 8 files:
  - `src/graftling/__init__.py`, `claude-plugin/.claude-plugin/plugin.json`, `dsh/package.json` and `pi/package.json`: 0.11.0 → 0.12.0. No other version string exists: `pyproject.toml` reads `__version__`, and the Antigravity `plugin.json` has none.
  - `CHANGELOG.md`: `## Unreleased` → `## 0.12.0 (incompatible)`, with a lead citing the decision, the `ANTIGRAVITY_*` reason, precedent 433 and the range.
  - `PUBLIC_API.md`:
    - a `Recorded classifications` entry for 0.12.0 (incompatible, the decision, the range `graftling>=0.12.0,<0.13`);
    - the three `(657, unreleased)` markers;
    - 1.8's "no Antigravity has run with it";
    - 1.8's `main_notices` wording.
  - `docs/install/antigravity.md`: the status marker and the same `main_notices` wording.
  - `README.md`: the two `unreleased` markers, "in progress", and "the fixed host has not yet run under a real agy".
- **The `main_notices` wording, from the code.**
  - graftling's `claude/host.py` `IndependentCalls.make_call` is shared by the Claude Code and Antigravity hosts. It attaches the claimed notices to every result it executes, a failed one included: `AgentsResult(..., failed=result.failed)`.
  - A call refused before it runs carries none: `AntigravityCalls.call` / `NativeCalls` raise `authority-denied` before `make_call`'s call.
  - GraphTraj's `main_calls` does the same.
  - So 1.8 and the install guide now say: "the next `subagents` result the host executes, a failed one included". The real 659 agy session received one on a refused `create`.
  - Section 4 already said "the next `subagents` result", so it is unchanged. The spec's D4.1 is Main's file and was not touched.
- Bundle `graftling-0.12.0.bundle`: range `ebf20b4e..agent/660-graftling-0.12.0`, sha256 `a815a31a2f313894d9f3b2d0cd11d2e825292ddc9e02a3f892d3c1cf1e859f12`.

**graftling's full suite.** It ran with `TMPDIR` outside the Harness, from an editable checkout, on both commits:

| commit | failed | passed | skipped |
|---|---|---|---|
| release commit | 13 | 910 | 178 |
| GBASE | 13 | 910 | 178 |

The same 13 ids fail on both, so there is no new failure. All 13 are `node` missing from the suite's clean `PATH`; both files pass with node on PATH (24 passed on each commit). Evidence: `rehearsal/graftling-suite-{release,gbase}.txt`, `graftling-suite-compare.txt` and `graftling-node-rerun.txt`.

**Windows (step P for Main).** No job in `windows.yml` starts Antigravity or agy. Its jobs are the suite with stand-ins, DSH from npm, and real Claude Code. The sandbox could not push or dispatch:
- `git push https://github.com/LUOXIAO92/graftling.git` was refused with "could not read Username" (no credential helper reachable);
- `gh` cannot read its own configuration, because the sandbox denies `~/.config/gh`.

So P runs as in 653:
- it pushes `agent/660-graftling-0.12.0` fast-forward only and dispatches `gh workflow run windows.yml --ref`;
- it judges `windows-expected.txt` (632's `wincheck.py`);
- it judges **`new-tests.txt`**, which is new: 652's 5 ids plus the 39 non-POSIX-only tests of `test_antigravity_host_657.py` and `test_antigravity_agy_659.py`, each of which must PASS. The one excluded test calls `require_posix`;
- it judges dsh-windows-tests and claude-real-entry (652's `wincheck652.py`), and takes each job's evidence attempt from `adopt-653/evidence653.py`.

The test files that 657/659 add need no entry in `windows-expected.txt`: any unlisted failure or hang already FAILs.

**GraphTraj TARGET** `1cfc1a80da23fd642bd7d6541b363549ce776deb`:
- It is GraphTraj dev `56326b02` (655, 657, 658, 659) with only `pyproject.toml` changed: `graftling>=0.10.0,<0.12` → `graftling>=0.12.0,<0.13`. The lower bound rises because 658 imports `graftling.antigravity`.
- No other version reference exists. The README's `@<graftling-tag>` lines are placeholders.
- No GraphTraj test needed a fix.
- HEAD differs from TARGET only under `scripts/adopt-660/`.

## What changes in production (V predicts it; I requires it)

Today `.venv-runtime` has graphtraj from 653's `wheels-afaaca41` (sha256 `08aa2b29…`) and graftling 0.11.0 from 653's `wheels-0.11.0` (sha256 `037a2c1d…`). I installs both new wheels in ONE `pip install --force-reinstall --no-deps --no-index`.

| file | change | written by |
|---|---|---|
| `.claude/skills/graphtraj-claude-host/` (`plugin.json`, `hooks/hooks.json`, `hooks/host_context.mjs`) | **unchanged**: graftling's `claude/plugin.py` and `host_context.mjs` are identical in v0.11.0 and v0.12.0 | Claude host `configuration --write` |
| `.mcp.json` | **unchanged** (SAME) | the same |
| `.graphtraj/claude-host/config.json` | **unchanged** (SAME) | the same |
| `.claude/settings.local.json` | **changed: `hooks.Stop` only**, 655's Stop hook `<Harness>/.venv-runtime/bin/python -m graphtraj.runtimes.claude.stop_hook` (timeout 600, status "GraphTraj: checking task completion"); every other key kept | the same |
| `.agents/plugins/graphtraj/plugin.json`, `mcp_config.json`, `hooks.json` | **new** | GraphTraj Antigravity host `configuration --project <Harness> --write` |
| `.graphtraj/antigravity-host/config.json` | **new** (`root`, `cwd` = the Harness, its own channel) | the same |
| new directories | `.agents/plugins`, `.agents/plugins/graphtraj`, `.graphtraj/antigravity-host` (those absent now; V and I list them) | the same |
| at run time | `.graphtraj/antigravity-host/host.log`, `live/` | the agy-started host |

- The plugin's server is `<Harness>/.venv-runtime/bin/python -P -m graphtraj.runtimes.antigravity.host serve --config <Harness>/.graphtraj/antigravity-host/config.json`, with `cwd` the Harness and eager tools `subagents` and `tasks`.
- The hook group is `graphtraj`, with SessionStart, PreToolUse, PostToolUse and Stop.
- `.agents/skills` is never touched: I fingerprints it before and after.
- R removes every Antigravity file and directory that was absent before I.

**At `claude --continue`: no dialog is expected.**
- The hook copy and `.mcp.json` are unchanged, so 653's plugin/hooks trust dialog has no cause.
- The Stop hook is a project-settings hook, which 655's real runs loaded without a dialog in already trusted projects; folder trust was the only dialog there, and the Harness is trusted.
- If the graphtraj-claude-host trust dialog appears anyway: trust it, and tell Main. Any other dialog: Esc, and tell Main.

**What 655's Stop hook does at this Main's turn ends in production.**
- At every end of a Claude Main turn it runs the completion check.
- The Harness has a non-empty Task graph, so it starts **one checker fork with the Main's own model and effort**. That costs requests on the user's Claude login.
- The result is shown in layers (`Completion Check · …`). The Main continues by itself only when the result is actionable; completed or waiting ends the turn.
- A user pause stops the paid checks.
- Its proof is the Main's binding `finalize_<sha256("claude:"+Main)>/`:
  - `session.yml`;
  - one `stop-events.jsonl` line per Stop;
  - `checks/<child>/` per checker;
  - no line for this Session in `claude-stop-skips.jsonl`.
- Mr (after M) and Ar (after A) check those records.

## Values (fixed in steps.zsh; paths derive from the Worktree's location)

| name | value |
|---|---|
| GBASE / GMAIN0 | `ebf20b4e02eb…` (graftling dev) / `67b0fe9aacc8…` (main = v0.11.0) |
| GCOMMIT, branch | `84795a34af07b1ea62972cda3676b41b48bb5e48`, `agent/660-graftling-0.12.0` |
| tag | annotated `v0.12.0`, noreply tagger; the message names Antigravity, incompatible and the decision `20261129T180754.573774+0900` |
| TARGET / DEV0 | `1cfc1a80da23…` / `56326b024e4c…` |
| wheels (B writes them) | `<state>/tasks/660-…/adoption/wheels-0.12.0/` and `wheels-1cfc1a80/` |
| R's wheels (production now) | 653's `wheels-afaaca41` and `wheels-0.11.0` |
| backup | `<Harness>/tmp/660/backup`: the venv, the hook copy, the 3 entries, the Antigravity files present (`ag/`) and absent (`ag-absent.txt`, `ag-absent-dirs.txt`), the `.agents/skills` manifest, and R's tools (steps.zsh, ag660.py, adopt_tree.py, pkgdiff532.py, HARNESS, WORKTREE). It stays until the user releases it |
| other backups | every `<Harness>/tmp/*/backup` (653's included): reported, fingerprinted before and after I, required unchanged |
| raw output | `<state>/tasks/660-…/realhost/main-raw/` |
| scratch | `<Harness>/tmp/660`, `/private/tmp/uvtool-660` (C5), `/private/tmp/vproject-660` (V, I) |
| child, done word, model | `n660`, `DONE-660`, `claude-opus-5-5` |
| known non-blocking ids | ONLY those in Task 516's current definition (through 516's task.yml `current_definition`) |

## Steps

Run each as `zsh <Worktree>/scripts/adopt-660/steps.zsh <step>`, in this order:

00 → P → rel → B → G (background; ends with GR) → rp → gh → C5 → V → Mpre → USER `/exit` + I → USER `claude --continue` → M → Mr → N → Nr → A (then the USER's agy) → [A-c] → Ar → done.

- rp STOPs until P/W/X and G/GR have passed and `ADOPT660_PUSH_CONFIRMED=yes` is set.
- rel, B and V may run while P or G wait.
- SR and suite-base run only for NEW ids.
- Each step prints who runs it, its dialog and its login; then its `CHECK 660 …` lines (reused helpers print `CHECK 593 …`); then its verdict; and the ready-to-paste next command last.
- Its own process waits for all of its work.
- Every started process gets the allowlist environment (`clean()`: HOME USER PATH TERM TMPDIR LANG), and `cred_guard` STOPs on any credential-like name.
- pytest runs with `TMPDIR=${TMPDIR:-/tmp}` outside the Harness, and G and suite-base check it.

| step | who | dialog | login | what it checks or does |
|---|---|---|---|---|
| 00 | Main (read only; creates `tmp/660`) | none | one `claude -p` probe (approved Claude login); gh status | As 653, with 660's values. graftling pre-rel or post-rel; GitHub main = v0.11.0, tag absent, dev ≤ GBASE; bundle; the release commit's 8 files; README's tagless line; production = 653's wheels; backups; the Antigravity files' presence and `.agents/skills`; the product guard; Task ready; the probe; Main's Session id |
| P / W / X | Main | none | git credential helper; gh's stored login | As 653: push the branch (fast-forward only), dispatch, wait, judge with `new-tests.txt`. W observes; X re-runs failed jobs for a transient fault only |
| rel | Main | none | no | dev and main fast-forward to GCOMMIT, annotated noreply `v0.12.0`. STOPs, changing nothing, if dev moved |
| B | Main | none | no | Both wheels from git archive. graftling: 4 version strings, heading, no Unreleased, the 0.12.0 classification and range, no `unreleased` left, METADATA, console scripts, wheel = archive, 0.12.0 marker (657's `antigravity_plugin`, `StandaloneCalls`, `is_antigravity_name`, 659's `prompted`). graphtraj: wheel = archive, no desktop entries, the Antigravity host and Stop hook present, data files, entry points and other Requires-Dist identical to 653's wheel, the range includes 0.12.0 and excludes 0.11.0 and 0.13.0 |
| G → GR | Main, Runtime background command | none | no | The FULL suite through `scripts/run_test_shards.py`, 6 shards, `-rA`, this Worktree + the 0.12.0 wheel. GR: candidate = TARGET, wheel = v0.12.0, the test interpreter imports 0.12.0 with its marker, temp outside the Harness, clean launch; FAILED/ERROR ids known ONLY by 516's current definition. Last line `RESULT 660 G/GR: …` |
| rp | Main, `ADOPT660_PUSH_CONFIRMED=yes` | none | git credentials | Gated on rel, Windows and GR; atomic fast-forward push of dev, main and v0.12.0 |
| gh | Main, read only | none | no | GitHub main = dev = GCOMMIT; tag object = the local one |
| C5 | Main, FOREGROUND | none | no | The README's tagless `uv tool install --managed-python` in `/private/tmp/uvtool-660`: 0.12.0, commit_id GCOMMIT, uv-managed base, `subagents --help`, the marker, USER directories and conda unchanged |
| V | Main (scratch only) | none | no | Scratch venv; then the product's prediction of every file I writes (table above). Hook copy byte-identical; `.mcp.json` and `config.json` SAME; settings changes only `hooks.*`, with the Stop command; the 4 Antigravity files (`ag660.py predict`: server, hooks, host config); `V-files.txt` names each file new, changed or unchanged; MCP and Codex hook entries in `/private/tmp/vproject-660` |
| Mpre | Main | none | no | Windows, GR, V, rp, gh and C5 passed; no member Worker or swarm batch. Main then tells the USER to `/exit` and run I |
| I | **USER**, Terminal after `/exit` (no agy open) | none (one Enter) | no | STOPs if `tmp/660/backup` exists. Backup (above). ONE pip install of both wheels and its checks. Claude `configuration --write`: hook copy = V's = backup; `.mcp.json` and `config.json` byte-identical; settings = V's prediction. Antigravity `configuration --project <Harness> --write`: the 4 files = V's prediction (`ag660.py compare`). `.agents/skills` unchanged; other backups unchanged; MCP and Codex hook entries. A failure after INSTALL-STARTED prints the R command |
| `cd <Harness> && claude --continue` | **USER** | **none expected** (see above) | the running Main | |
| M | Main (resumed) | none | no | [a] tool list: only `mcp__graphtraj__subagents` and `tasks`. [b] one subagents status and one tasks task_graph, inline. [c] what the Stop hook does at these turn ends |
| Mr | Main, read only | none | no | rec593.py: both calls after I without error. **The Stop hook ran** after I (`stop-events.jsonl`, no skip) |
| N / Nr | Main | none | approved Claude login | As 653: one advisor member creates `n660` without tools; DONE-660; one notice; retire |
| **A** | Main (read only), then the **USER's own agy** | the USER's (below) | the USER's own agy login | Main: I, Mr and Nr passed; members idle; the Antigravity files equal V's; no live host; a snapshot (`A-before.json`: continuity, inboxes, Agent records, Runner session files, host.log). It then prints the USER's text |
| [A-c] | Main (Claude) | none | no | after the USER says "agy closed": one inline `subagents status` |
| **Ar** | Main, read only | none | no | `ag660.py judge`: host.log served tasks task_graph and subagents status (ok); only read calls; continuity unchanged, so the Claude Main is still the current Main; no new Agent and no content change; no Runner session file new or changed (no member started or resumed); no notice queued for the agy conversation; `route_notice` still addresses the Claude Main. rec593.py: [A-c] without error. The Stop hook ran after A |
| done | Main, read only | none | no | Every CHECK of 00, WIN, rel, B, GR, rp, gh, C5, V, Mpre, I, Mr, Nr, A and Ar passed (plus I0 when a run was set aside); production graphtraj from wheels-1cfc1a80 and graftling 0.12.0 |
| R | **USER** (Main asks first; the USER `/exit`s Main and closes agy) | none (one Enter) | no | From `tmp/660/backup/tools/steps.zsh`: the venv (653's wheels, sha256 in direct_url), the hook copy, the entries, the Antigravity files restored and those absent before removed (`ag_restored`) |
| I0 | Main | none | no | As 653: moves a rolled-back backup and its I/R records aside |

**The USER's agy session (A prints it with the real paths):**
- **Before:** check that no provider variable is set (names only). Keep the Claude Main open and idle.
- **Start it yourself:** `cd <Harness> && agy`.
- **Dialogs, as in 659's real session:**
  - workspace trust: trust;
  - `/plugin` once: graphtraj enabled (approve the plugin, its MCP server or hooks if asked);
  - before each tool call, if your approval settings ask: allow once;
  - anything else: decline or cancel, and tell Main.
- **ONE conversation:** no new conversation inside agy, and no native subagent.
- **Prompts:**
  - 0: no tool, which tools are available;
  - 1: `mcp_graphtraj_graphtraj_tasks` with `{"action":"execute","feature":"task_graph","arguments":{"view":"current"}}`, reporting only "error?" and the Task count;
  - 2: `mcp_graphtraj_graphtraj_subagents` with `{"action":"execute","feature":"status","arguments":{}}`, reporting only "error?" and the count, and creating, sending, resuming, interrupting, replying to and retiring nothing;
  - 3: end agy and tell Main "agy closed".

## Rehearsal (`rehearse.zsh release`, then `rehearse.zsh adopt`; outputs in `rehearsal/`, user paths replaced)

Everything runs through `zsh steps.zsh <step>` against scratch copies under `$TMPDIR/r660`. Real production, `<Harness>/graftling`, the Harness state and GitHub are only read.

**Setup**
- **Scratch graftling:** a clone with main = v0.11.0 checked out, dev = ebf20b4e in a second worktree, and a bare origin (main v0.11.0, dev ebf20b4e).
- **gh stand-in:** it serves Main's REAL retained Windows record of Task 653 (run 46114515028: windows-tests a2, claude-real-entry and dsh-windows-tests a1) as the dispatch run of GCOMMIT. The two test files 660 adds have no record there. Their per-file records are FIXTURES: real macOS runs of those files on the release commit (`pytest --junitxml`), added to a copy of the a2 artifact.
- **Fake production:**
  - built by the real product from 653's REAL wheels: `graphtraj setup` and the 653 product's own Claude `configuration --write`;
  - every Task's `task.yml` and definitions copied, so the Task graph is production's shape;
  - FIXTURES: another backup `tmp/653/backup`, `.agents/skills/fixture`, and a continuity record naming the Claude Main.
- **Stubs:** `claude` and `ps`.
- **The Claude Main's turn ends:** the REAL Stop hook command that I wrote, run with a Stop event, as Claude Code runs it. Its checker is the stub, so its result is an error; the records Mr and Ar read are real.

**Real**
- 00 (pre-rel and post-rel), rel, B, rp, gh.
- **P and W:** `VERDICT 660 P: PASS` on the fixture artifact (1101 tests).
- **G through `run_test_shards.py`** with `-k`: 52 passed. They include the repository-fixture test `test_runtime_distribution.py::test_wheels_have_separate_owners`, and 655's, 658's and 659's tests. `RESULT 660 G/GR: PASS … test interpreter graftling: 0.12.0`.
- **C5** from tagless `git+file://`: 0.12.0, commit 84795a34, uv-managed CPython 3.14.7.
- **V:** the table above, predicted by the product.
- **I:** one pip call; both `configuration --write`; every file equal to V's prediction; `.agents/skills` and the other backup unchanged.
- M, Mr (the Stop hook ran), N, Nr.
- **A and the stand-in agy session (`standin660.py read`):** 659's real hook shapes. SessionStart runs before the host listens, and the first prompted PreToolUse binds. Then tasks task_graph and subagents status, both served ok.
- **Ar: every CHECK PASS.**
- **done: 201 CHECK PASS, 0 not passed.**
- R from the backup's own copy: the Antigravity files and directories removed, skills kept. Then I0, and I0 again.

**Rehearsed STOPs**
- rel with dev moved (nothing changed).
- I before V/GR/Windows.
- rp (confirmed) before Windows and GR.
- rp (confirmed) before GR.
- GR with a NEW failure (`RESULT 660 G/GR: FAIL … NEW ids: 1`).
- B with an extra changed file (product guard).
- rp unconfirmed.
- Mpre with a member Worker.
- I with a backup present.
- **Ar after a woken session** (`standin660.py woken`, plus a FIXTURE member execution record). It FAILs on:
  - a control call served;
  - Main claimed by antigravity, with RECOVERY printed;
  - a Runner session file new;
  - route_notice now naming the agy conversation.

**Not rehearsed**
- The real push and dispatch, the real Windows run of GCOMMIT, and the real push of dev/main/tag.
- The GitHub install.
- The FULL GraphTraj suite (Main's G runs it).
- Real production and its real backups.
- Real `ps`, real Claude (probe, `/exit`, `claude --continue`, M, N, the real checker fork) and the real agy.
- X and suite-base, homesnap, and the `/private/tmp` scratch paths.
