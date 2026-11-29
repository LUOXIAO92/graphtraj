# Task 655 — Claude Code Main completion check: Main's steps

Run one step at a time with `zsh scripts/verify-655/steps.zsh <STEP>`. Each step waits for its own work and ends
with its verdict and the next command. `steps.zsh`'s header lists logins, dialogs and times per step.

Candidate: this Worktree's HEAD (GraphTraj dev `a0dec232` + 655) with graftling dev `0dad0db` (unchanged by 655),
both as wheels in `/private/tmp/graphtraj-655/venv`. Production (`.venv-runtime`, the Harness `.claude`, `.codex`,
`.mcp.json`) is only read.

## Why the projects live in `/private/tmp/graphtraj-655/`

Claude Code merges the `.mcp.json`, instructions and skills of parent directories, so a project under the Harness
would see the Harness. Step 00 proves isolation: no ancestor of the project holds `.mcp.json`, `CLAUDE.md`,
`CLAUDE.local.md`, `AGENTS.md` or `.claude` (`x655.py parents`). `setup` also applies
`scripts/verify-common/claude_isolation.py settings` (its existing `/tmp/<name>-<id>` scope; no change needed).

## Sequence after Correction 2 (real run; src changed)

B failed on 289cd80b because Claude Code delivered Stop before the turn's final response was complete in the
transcript file (step Bx; validation.md, Correction 2). The fix changes `src`, so the earlier facts no longer cover
the code and Fj refuses, as designed. From this HEAD run: `install`, `F`, `A`, `D`, `B`, `P`, `S`, `N`, `M`, `E`,
`J`, `G`.
- 00, setup and the trust steps are not repeated: ROOT, both projects and their folder trust stay.
- `install` rebuilds ROOT/venv for HEAD. `F` moves the earlier probe aside (kept) and observes the facts anew. The
  gate refuses facts observed on a commit whose `src` differs from HEAD.
- At `A` the USER types `/exit` in any Claude Code session started before the install, then starts a fresh one:
  `cd /private/tmp/graphtraj-655/proj && claude`. That session stays open through `N`.
- ROOT/proj's earlier records (A's check, D's replays, B's error) stay. Every acceptance judge counts only what
  happened since its own mark; `J` lists everything.
- If B fails again, its judge prints the Bx diagnosis itself.

(Correction 1, now superseded: Fj re-judged the retained records of F on 5f52d291 without a new model request.)

## What each step proves

| Step | Who | Proves (from real records; counted as actual checker launches) |
|---|---|---|
| 00 | Main | layout, zsh, base, isolation; one `claude -p` names the model and login |
| install | Main | the wheels in ROOT/venv; the installed GraphTraj has `runtimes/claude/stop_hook.py` |
| setup | Main | the product's `host configuration --write` puts exactly one completion-check Stop hook (timeout 600, statusMessage) into `.claude/settings.local.json`; probe Tasks 1 (blocked), 2 (ready), 3 (ready) through the public task CLI |
| F | Main | facts the design relies on, judged before any acceptance step: F1 the product's own fork works from inside the live Main's Stop hook with a distinct Session: the probe hook runs under ROOT/venv and builds the argv with the candidate's `event_context` + `checker_argv` from that real Stop event and transcript, with the product's environment plus only the probe marker; the argv is printed with paths reduced to their names; F2 input sent during the hook appears in the Main transcript (`queue-operation` enqueue or `user`); F3 the hook's `timeout`/`statusMessage` fields are accepted (the hook outlasts the 60 s default); F4 `claude --help` of the same CLI lists every flag the product can pass (`--print --verbose --output-format --resume --fork-session --model --effort --permission-mode`; the probe turn may record no effort, so `--effort` is checked here) and, judged by behaviour (Correction 1), the fork exited 0 and its stream init `permissionMode` equals the Main's and the Stop event's; the help's `--permission-mode` choices are printed as INFO only (2.1.330 lists `manual`, not `default`, yet accepted `default`). STOP on any FAIL: the limit is then reported, nothing is cancelled on a guess |
| Bx | Main | read only (Correction 2): the Main transcript's record shapes around its last Stop (type/subtype, isMeta, isSidechain, promptId, uuid/parentUuid, timestamp, model, content-part types, `_prompt`; no text beyond a 40-character prefix of user records), the Stop events, the turn start `current_turn` takes now, and whether the response is later than the Stop. B prints it on FAIL |
| Fj | Main | re-judges the retained records of the real F run on 5f52d291 (`ROOT/probe-out`) with the same corrected judge, prints the Main and fork Sessions, copies the records into the Task's `realhost/probe`, writes the gate file only on PASS. Refuses missing records, a REHEARSAL mark, or a change since 5f52d291 to the code that produced them (`probe_hook`, `probe_main`) or to `src`. No model request, no dialog |
| (gate) | — | the user decided these facts are confirmed only in the real run. A, D, B, P, S, N, M and E refuse to run unless F or Fj passed (`probe-facts.pass`; its first line, printed by each gated step, says on which commit the facts were observed): F1 is needed by A, D, B, P, S, N; F2 by S; F3 and F4 by all eight |
| trust, trust-empty | USER | one folder-trust dialog each |
| A | USER + Main | one waiting/completed check: one checker launch, shown, the Main is not woken; the checker's model equals the Main turn's model in both the checker's stream and its native transcript; the checker's effort from its native records equals the Main turn's effort (FAIL when both are known and differ, `unknown` when either is missing); the checker fork's own Stop is skipped before any paid work |
| D | Main | the same end boundary delivered twice at once through the installed hook command starts no checker |
| B | USER + Main | actionable: the stop is blocked and the same Main continues (`stop_hook_active`) |
| P | USER + Main | `bind_main_finalize paused=true` from the Claude Main: no checker launch while paused (pause and an explanation), one after resume |
| S | USER + Main | input arriving during a running check cancels it silently (its native record is kept as the cancellation evidence); the next Stop checks |
| N | USER + Main | a native (Task tool) subagent starts no check; the Main Stop starts one |
| M | Main | a real Runner-launched Claude GraphTraj member (Task 3) starts no checker launch |
| E | USER + Main | an empty task graph starts no checker; the brief completed message is shown without a usage line |
| J | Main | all checks with their models, the Main turn's and the checker's native effort, and the totals |
| G / GR / SR / suite-base | Main | full GraphTraj suite with no new failure against Task 516's current definition |
| clean | Main | removes ROOT and the suite records under `<Harness>/tmp/655` |

## Permission mode of the checker

The checker is `claude -p --resume <Main> --fork-session` in the Main's project with the Main turn's model, effort
and permission mode (from the Stop event, else the turn's record). It loads the same settings files, so Main's own
rules apply; nothing is added (no `--allowedTools`, `--settings`, `--mcp-config`, `--permission-prompts`,
`--permission-prompt-tool` or bypass flag).

What the real run showed (Claude Code 2.1.330, step F on 5f52d291): its help lists `--permission-mode <mode>`
"(choices: "acceptEdits", "auto", "bypassPermissions", "manual", "dontAsk", "plan")" — not `default` — yet the fork
given `--permission-mode default` (the Stop event's value) exited 0, and its stream init reported
`permissionMode: default`, the same as the Main's. So the fork runs in Main's own mode with Main's settings and is
never wider than Main. F4 now judges this by behaviour; the help list is information only.

Who answers a prompt in the fork: the help says `--permission-prompts <target>` "Who answers permission prompts with
--print: "host" (the SDK host or --permission-prompt-tool) or "none" (nobody: anything that would prompt is denied
automatically; the permission mode still decides everything else) (choices: "host", "none", default: "host")".
The fork is a plain `-p` with neither an SDK host nor `--permission-prompt-tool`, so under the default "host" there
is nobody to answer. What Claude Code then does with a tool that would prompt (deny at once, as "none" documents,
or something else) is UNVERIFIED: no real run has made the checker hit a prompt. It cannot approve anything itself,
so it is still never wider than Main; the product does not pass the flag (not added by this Task).

## Turning the check off

Remove the Stop entry naming `graphtraj.runtimes.claude.stop_hook` from `.claude/settings.local.json` (or set
Claude Code's `"disableAllHooks": true`); `/hooks` shows it. A re-run of `configuration --write` adds it again and
keeps every other hook entry.

## Rehearsal

`zsh scripts/verify-655/rehearse.zsh <step>...` runs the same entry with a stand-in `claude`
(`standin_claude.py`); its outputs are in `rehearsal/` and are not evidence. The interactive steps are rehearsed
with a stand-in USER that types into a stand-in Main, which runs the real configured hook of the candidate venv.
