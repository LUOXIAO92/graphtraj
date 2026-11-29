# Task 661 — default task_graph `current` view in a real Claude Code Main: Main's steps

Run one step at a time with `zsh scripts/verify-661/steps.zsh <STEP>`. Each step waits for its own work and ends
with its verdict and the next command. The header of `steps.zsh` lists, per step, who acts, the login, the one
dialog (or none) and the time.

Candidate: this Worktree's HEAD (GraphTraj dev `b14dd41a` + 661) with graftling `v0.12.0` (`84795a3`, the version
production runs), both as wheels in `/private/tmp/graphtraj-661/venv`, built offline. click, PyYAML and websockets
are copied read only from `<Harness>/.venv-runtime`. Production is only read. Nothing is pushed.

## The project and the state copy

`setup` creates `/private/tmp/graphtraj-661/proj` through public `graphtraj setup`. It then puts a LOCAL COPY of
this Harness's Task state in the project's empty state directory: each Task's `task.yml` and `definitions/`, and
the Worldline. It leaves out `realhost/`, traces, teams and integration records, and `task-index.json`, so the
product rebuilds the index. `setup` prints the Harness Task count read at copy time and the copy's count, and
fails unless they are equal. The copy stays only in ROOT; `clean` removes it.

The project's `.mcp.json` names the candidate's `graphtraj-mcp`, the stdio server the README documents. The
project's own `.claude/settings.local.json` pre-approves `mcp__graphtraj__tasks` and the `graphtraj` entry, and
`scripts/verify-common/claude_isolation.py settings` applies its isolation keys. Only the plain MCP server is
configured. The Claude host's completion-check Stop hook is not, so the user's turns launch no checker.

ROOT is outside the Harness because Claude Code merges the `.mcp.json`, instructions and skills of parent
directories. Step 00 proves no ancestor of the project holds `.mcp.json`, `CLAUDE.md`, `CLAUDE.local.md`,
`AGENTS.md` or `.claude`.

## What each step proves

| Step | Who | Proves |
|---|---|---|
| 00 | Main | layout, zsh, base `b14dd41a` is an ancestor of HEAD, graftling v0.12.0 present, no uncommitted change, TMPDIR outside the Harness, isolation; one `claude -p` (no MCP, no tool) names the model and login |
| install | Main | ROOT/venv imports both wheels (graftling 0.12.0); the installed GraphTraj has 661's `history` item |
| setup | Main | the state copy (counts equal), the expectation computed from the copy, `graphtraj task graph --view full` reads it, the MCP entry and pre-approval |
| trust | USER | folder trust for ROOT/proj (one dialog) |
| C | USER + Main | the real Main calls `task_graph {"view":"current","details":["660"]}` |
| Cj | Main, read only | re-judges C's retained mark (`ROOT/marks/C.mark`) with this HEAD's judge; the USER types nothing; an earlier `judge-C.txt` is kept aside |
| F | USER + Main | the same Main, in the same session, calls `task_graph {"view":"full"}` |
| G / GR / SR / suite-base | Main | the full suite under TMPDIR outside the Harness, classified against Task 516's current definition (from its `task.yml` `current_definition`), as in 655 |
| clean | Main | ROOT (venv, project, state copy) and `<Harness>/tmp/661` removed |

C is judged from Claude Code's native transcript (`~/.claude/projects/<project slug>/<session>.jsonl`, read only).
A call is an `mcp__graphtraj__tasks` tool_use with feature `task_graph` in a main-chain record of type
`assistant` (not `isSidechain`). Its result is the tool_result block with that id in a record of type `user`.

Claude Code also writes records of other types that repeat the call, without a timestamp. The real C on
14417762 showed an `api-request-blob` carrying the same tool_use id, written before the assistant record, and
`last-prompt` records. These are never calls. One FACT line counts them, by type, for information only.

C and F run in the same Claude Code session, so F's transcript also holds C's call. The judge therefore counts an
assistant call only when its record's own `timestamp` is after the step's mark. It then takes that call's
tool_result, and Main's answer up to the USER's next line.

An assistant tool_use record without a parseable timestamp is never counted silently. It is printed as a FACT
line, and the CHECK "every assistant task_graph tool_use record ... has a parseable timestamp" FAILs. `wait` ends
early only for such an assistant record, never for other record types. Exactly one call must be timed after the
mark. Then the judge:

- reports the result bytes as Claude Code recorded them, the document bytes as compact JSON, and whether Claude
  Code showed the result inline or saved it to a file (CHECK: inline);
- compares the task ids with an expectation that `x661.py` computes independently from the copy's own
  `task.yml` and definition files, without GraphTraj. The expectation is the unfinished Tasks, their necessary
  inputs and replacement chains, their summaries, and the finished top-level Tasks this work reaches (coarse);
- checks that coarse nodes carry exactly `task_id`, `title`, `status`, `outcome` and the copy's values. A
  cancelled or superseded node must show that outcome, not completed. Coarse nodes have no `delivery`,
  `evidence_refs` or `progress`, and every other listed Task is a full entry;
- checks the single `history` item: the count and the per-outcome counts of the other finished top-level Tasks,
  and the hint naming `view full`;
- checks that the details of 660 are present.

F reads the file Claude Code saves an over-limit result to (the transcript names it), or the inline result. It
checks that the full view holds every Task of the copy, that each entry is full, and that there is no `history`
item.

Evidence goes to the Task's `realhost/`: `00-claude-p.txt`, `setup.txt`, `judge-C.txt`, `C-document.json` (the
returned current view), `judge-F.txt`, `F-task-ids.txt` and the G record. The home directory is shown as `~`.

## Sequence after correction 2

Main's real C on 14417762 FAILED in the judge, not in the product: it took the untimed `api-request-blob` copy
of the call for a call. The USER's screen showed 4 Tasks, shown inline. src is unchanged, so 00, install, setup,
trust and C are not repeated:

1. `zsh scripts/verify-661/steps.zsh Cj`: Main, read only. It judges the C call already in the open session
   against the retained mark. The USER types nothing.
2. `zsh scripts/verify-661/steps.zsh F`: the USER types F's line in the SAME open Claude Code session.
3. `TMPDIR=/tmp zsh scripts/verify-661/steps.zsh G`, then `clean`.

## The user's lines

`trust`: `cd /private/tmp/graphtraj-661/proj && claude`, choose "Yes, proceed" in the folder-trust dialog, then
`/exit`.

`C`: in `cd /private/tmp/graphtraj-661/proj && claude`, type exactly:

    Call the graphtraj tasks tool once with action "execute", feature "task_graph" and arguments {"view":"current","details":["660"]} passed inline (no arguments file). Use no other tool except loading that tool. Then answer in one short line: how many tasks it listed and whether the result was shown inline.

`F`: in the same session, type exactly:

    Call the graphtraj tasks tool once with action "execute", feature "task_graph" and arguments {"view":"full"} passed inline (no arguments file). Use no other tool except loading that tool, and do not open any file the result is saved to. Then answer in one short line: done.

Expected dialogs in C and F: none. If a dialog appears, press Esc and tell Main its title.

## Rehearsal (Engineer, not evidence)

`zsh scripts/verify-661/rehearse.zsh 00 install setup trust C-base C Cj C-14417762 F F-untimed G SR clean`, run from
an empty scratch directory (`REHEARSE_SCRATCH`, default `$TMPDIR/661r`; correction 2 used `$TMPDIR/661r2`) with
`REHEARSE_BASE_MCP` naming the `graphtraj-mcp` of a venv that holds base `b14dd41a`. Each step runs through
the same entry Main uses. `V661_*` variables point ROOT, records and Claude Code's home at the scratch directory,
so every step prints REHEARSAL. The outputs are in `rehearsal/<step>.txt`.

- The stand-in `claude` (`standin_claude.py`) answers 00's `claude -p`. For C and F it plays the USER: it starts
  the project's own `.mcp.json` server (the real candidate `graphtraj-mcp`), calls `task_graph` over MCP stdio and
  writes native-like transcript records with millisecond timestamps. Like the USER's one open session, every
  turn (C-base, C, F, F-untimed) appends to ONE session transcript. Each turn also writes, without a
  timestamp, an `api-request-blob` carrying the same tool_use (before the assistant record) and a `last-prompt`
  record, as the real session did. A result over 100,000 characters is saved to a `tool-results/` file with a
  notice.
- In that shared file, C, F and F-untimed each count only the one assistant call timed after their own mark.
  The other-type records are counted in a FACT line: 4 for C, 6 for F.
- `Cj` re-judges C's retained mark and PASSes. It keeps the earlier `judge-C.txt` aside and points to F in the
  same session.
- `C-14417762` runs correction 1's judge, the one Main's real C ran, on C's mark in this layout. It takes the
  untimed `api-request-blob` copies for calls and FAILs, as the real C did. Correction 1's
  `C-previous-judge.txt` (977df7c2's judge counting 4 calls) is no longer kept; its defect stays fixed.
- `F-untimed`: the stand-in writes F's ASSISTANT tool_use record without a timestamp. The judge names that
  record in a FACT line and FAILs. Its judge directory stays empty, so this case also shows that the evidence
  copy is guarded: there is no `cp` usage error.
- `C-base` points `.mcp.json` at the base server. The judge FAILS it: 162,544 bytes, 137 Tasks, saved to a file,
  no `history`. The candidate passes with 7,960 bytes, 4 Tasks, inline.
- G ran real tests that use the repository fixtures through the same entry: `-k 'test_current_view or
  test_hot_read_uses_the_index'`, 3 passed. Shards with nothing selected are classified as a rehearsal filter.

A stand-in cannot prove the following, and C and F prove it in the real run:

- Claude Code's real display limit, and whether it shows the ~8 KB result inline;
- the real shapes of its transcript and tool-result records, including how an over-limit MCP result is saved and
  named, and whether `toolUseResult` holds it;
- the model choosing the call and its arguments, and that no dialog appears;
- the real login and model.

suite-base was not rehearsed, because the filtered G had no NEW id. Its code is 655's, with 661's names.
