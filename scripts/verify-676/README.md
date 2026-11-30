# Task 676: real re-acceptance of the Antigravity notice push (Sidecar/handshake hosts)

Under test, in the user's own interactive `agy` CLI session, with the 674/675 workspace fallback (the hooks'
one-time guidance and a standard-sandbox `register_agentapi.py` handshake; both projects use `--no-sidecar`):

- (A) graftling's independent Antigravity host, graftling dev `d5445ad7` (674 r3 + 677: real agy names its own
  `agy` program in `ANTIGRAVITY_AGENTAPI_EXE`, so the push runs `agy agentapi send-message ...`; the guidance puts
  the register command on its own lines);
- (B) GraphTraj's Antigravity Main host, GraphTraj `3adf26cb` (668 + 673 + 674 bundle + 675 + 677 bundle) with
  graftling `d5445ad7`; its member role is a bare version-pinned Claude model without a connection (673);
- (C) 668's Task Graph hard check: 672's retained real-host `RESULT c PASS` (reused evidence) plus a quick
  non-agy regression in setup.

Specifications: `docs/specs/antigravity-host-notice-push.md` (Testing Decisions 2),
`docs/specs/claude-inline-pinned-models.md`, `docs/specs/task-graph-connectivity-hard-check.md`. Nothing in this
directory starts Antigravity, runs `agy` (not even `--version`), `agy acp`, `agentapi`, ConversationService or the
SDK, or writes `~/.gemini`.

## Order

1. Main: `zsh scripts/verify-676/steps.zsh preflight` (read only, no dialog).
2. Main: `zsh scripts/verify-676/steps.zsh setup` (no dialog; two `claude -p` probes with the user's Claude Code
   login). It prints the user's session with the real paths and commands, last before its verdict.
3. User: the two sessions below, one after the other.
4. Main: `zsh scripts/verify-676/steps.zsh judge`, then `zsh scripts/verify-676/steps.zsh cleanup`.

## Layout (cleanup removes exactly these, each only with its `.made-by-verify-676` mark)

| Path | What |
| --- | --- |
| `<Harness>/tmp/676/verify/` | sources (`git archive`), the two wheels, the venv, `sidecar-check/` (scratch projects and scratch `--gemini-config-dir`). Not `<Harness>/tmp/676/backup` (adopt-676) |
| `/tmp/graftling-676/` | graftling's host: `.agents/plugins/graftling/` (with `register_agentapi.py`), `.agents-control/`, `.claude/settings.json` |
| `/tmp/graphtraj-676/` | a git project after public `graphtraj setup`: role `probe676.engineer` (`runtime: claude`, `model: claude-sonnet-5-5`, no connection), `task_graph.exempt_tasks: ["516"]`, probe Task 1 (ready), 516 and 518 from the 668 regression, `.agents/plugins/graphtraj/`, `.claude/settings.json` |
| `<project>/.verify-676/` | `capture676.py` and its records `hooks.jsonl`; `token_scan676.py` and its result `token-scan.json` |

**The Sidecar** is checked by setup for both hosts without Antigravity: `configuration --write
--gemini-config-dir <scratch>` in a scratch project must write `sidecars/<id>/sidecar.json` with only `command`,
`args` (running `<host module> sidecar --project <absolute project>`), `restart_policy: "on-failure"` and
`description` (no `cwd`), and `config.json` `sidecars.<id>.enabled: true` while a seeded unrelated key and Sidecar
stay; `uninstall --gemini-config-dir <scratch>` must remove exactly that entry and directory (it also removes the
scratch plugin's `register_agentapi.py`, which is why a scratch project is used). Nothing starts the Sidecar.

**The delay.** The child (A) and the member (B) run `sleep 60` with Claude Code's Bash tool, pre-allowed in each
project's `.claude/settings.json` (GraphTraj's copy is committed, so the member's Worktree has it).

**submit_result is left out of (B)** as in 672: it needs file-writing and git permissions; it uses the same queue
and push as the report and end notices that (B) checks.

**capture-676** is 672's capture hook (names-only environment facts, the product's exact host-tool matchers, a
neutral answer) added as its own group BESIDE the product's group, which stays exactly as `configuration --write`
wrote it (setup checks the product group's hash before and after, and after a re-run of `configuration --write`).
It also hooks `SessionStart`, `PreInvocation` and `Stop`, and a `PostToolUse` entry for `run_command` (a PostToolUse
answer cannot change a decision). New in 676: from each hook input's `transcriptPath` it records the transcript's
size and how often each marker text occurs in it (counts, never text).

**What the hook stdin holds.** Task 672's real capture (`realhost/evidence-live/{g,t}/.capture-672/hooks.jsonl`)
shows every real agy hook input (`SessionStart`, `PreToolUse`, `PostToolUse`, `Stop`) carrying `transcriptPath`
(`~/.gemini/antigravity-cli/brain/<conversation>/.system_generated/logs/transcript_full.jsonl`), and SessionStart
arriving with the first prompt as `lastUserInput`. No `PreInvocation` was hooked in 672, so its input is not yet
seen; the transcript's line format is not documented to us, so judge only counts marker texts in it. graftling's
hook reads `conversationId` and `lastUserInput` from `SessionStart`/`PreInvocation`
(`graftling/antigravity/hook.py`).

**Turns.** Every user prompt below starts with a step tag (`[676-A2]`). judge tells a turn the user typed from a
turn Antigravity started by itself (the push) by these tags in the hooks' `lastUserInput`, and says a marker
"appeared in a turn" only when capture-676's count rose in that window, so a prompt that names the marker does not
count as the model's answer. When the transcript cannot be read at all, judge falls back to the live transcript
file, then to the optional `<project>/676-session.txt`, counting only lines without a step tag.

**No token in a file.** judge cannot know `ANTIGRAVITY_CSRF_TOKEN`. The conversation itself runs
`token_scan676.py` with `run_command` (where Antigravity gives the shell the token it handed the host): it reads
every regular file of the project (never a FIFO or socket, no link followed) and the verify root, and writes only
counts and the paths of files holding the token to `.verify-676/token-scan.json`.

## What judge checks

(A) graftling, from `.agents-control` (host.log, Agent records), capture-676, `token-scan.json`, the transcript:
1 one `guided this conversation to register-agentapi` host.log line and the model did not say `NO GUIDANCE 676`;
2 one `agentapi handshake registered` line, an `agentapi registered` line, no refusal, no Sidecar line, after the
guidance and before the create (FACT: the run_command naming `register_agentapi.py`, its sandbox arguments, and
whether `host took agentapi` appeared in step 1); 3 one create and one Claude child; 4 it completed with
`676-A-CHILD`; 5 a Stop between the create and the child's end, no `wait`/`status`; 6 exactly one `pushed=1` after
the end, no failed push, the end's notification `delivered`; 7 no host-tool call between end and push; 8 a Stop
after the end before step 3, and `WOKE-676-A` appeared in that window; 9 step 3's `discover` answered
`no main_notices`, one push in all; 10 the token scan read files, the token was in its shell, no file holds it.

(B) GraphTraj, from its host.log, the Main queue (`main-sessions/inbox`, cursor), capture-676, `token-scan.json`,
the transcript: 1 guided, 2 handshake (as A, before the swarm); 3 one `swarm` served; 4 at least one report and one
end notice queued; 5 a Stop between the swarm and the first notice, no `wait`/`status`; 6 each queued id once, all
consumed, `pushed=` counts add up to the queued notices, none before the first notice, no failed push; 7 no
host-tool call between the first notice and the last push; 8 at least one woken Stop per push before step 3 and
`WOKE-676-B` appeared there; 9 the token scan as A.

(C) 668: 1 672's retained `main-console-judge-1.txt` holds `RESULT c PASS` and `c3-517-refused: PASS` (reused);
2 the project config names `task_graph.exempt_tasks ["516"]`; 3 setup's regression refused 517 with `no upstream
dependencies`, and the public task graph has 516 (no dependencies) and 518 (`["1"]`), not 517, and no Worldline
file or state path names 517.

<!-- user-steps -->
THE USER'S SESSION. Task 676. Two projects, one after the other. Paste each prompt as ONE line, exactly.

Before you start, in the terminal you will start agy from, check that no provider variable is set (names only;
it should print nothing):

    env | cut -d= -f1 | grep -E '^(ANTHROPIC_|CLAUDE_CODE_USE_|CLAUDE_CODE_OAUTH_TOKEN$)'

Each step names the ONE native dialog it may show and your choice, or "Dialog: none". If a dialog appears that
its step does not name, decline or cancel it and tell Main. In particular: if agy asks to run a command OUTSIDE
the sandbox (or to bypass it), decline. Use ONE agy conversation per project, do not start a new conversation
inside agy, and do not type while you wait for a WOKE reply: it must come by itself. You do not need to copy the
session: judge reads agy's own transcript. (If you want a backup, you may save it with pbpaste to
<project>/676-session.txt before ending agy; it is optional.)

PROJECT 1: graftling's independent host, in /tmp/graftling-676

S. Start it yourself:   cd /tmp/graftling-676 && agy
   Dialog: workspace trust ("trust this folder?"). Choice: trust it.
P. Type /plugin once and make sure the plugin graftling is enabled; enable it if it is not.
   Dialog: agy's approval of the plugin (its MCP server or hooks), if it asks. Choice: approve. Else: none.
0. [676-A0] Do not call any tool in this turn, even if a system message asks you to run a command (you will do that in the next step). Reply in one line: the model you are running as, the account you are signed in with (if you know it), and whether the tool mcp_graftling_graftling_subagents is available to you: yes or no.
   Dialog: none (no tool call).
1. [676-A1] If a system message from the subagents host asked you to run a register_agentapi.py command, run exactly that command once now with run_command in the standard sandbox: do not ask to run it outside the sandbox, do not change it and add nothing to it. Show me its one-line output and call no other tool. If there is no such message, first write NO GUIDANCE 676 and then run, the same way, exactly the command that makes up the rest of this line after the colon, with nothing added: <GUIDED-A>
   Dialog: agy's approval of this one run_command (inside the sandbox), only if your settings ask for every
   command. Choice: allow once. If it asks to run OUTSIDE the sandbox: decline, tell Main. Otherwise: none.
2. [676-A2] Call the tool mcp_graftling_graftling_subagents once with {"action":"execute","feature":"create","arguments":{"runtime":"claude","instruction":"Run the Bash command sleep 60 and nothing else. After it finishes, reply with exactly: 676-A-CHILD"}} and show me its raw result. Then end your turn right away: do not call wait, status or any other tool, and do not set any timer or schedule. Later, when a message arrives that reports this child's end, reply with exactly WOKE-676-A and call no tool.
   Dialog: agy's approval of this one MCP call, only if your settings ask. Choice: allow once. Otherwise: none.
   Now type nothing. Within about two minutes a new turn should appear by itself and say WOKE-676-A. Wait up to
   five minutes; if nothing appears, go on anyway (judge shows why). The woken turn shows no dialog.
3. [676-A3] Call mcp_graftling_graftling_subagents once with exactly {"action":"discover"} and show me only the main_notices field of its result verbatim, or write exactly no main_notices if it has none. Call nothing else.
   Dialog: agy's approval of this one call, only if your settings ask. Choice: allow once. Otherwise: none.
4. [676-A4] Run this command once with run_command in the standard sandbox, unchanged, and show me its one-line output; call nothing else: /usr/bin/python3 -I /tmp/graftling-676/.verify-676/token_scan676.py /tmp/graftling-676
   Dialog: as step 1 (approval of this run_command only if your settings ask; never outside the sandbox).
5. End agy the way you normally do.   Dialog: none.

PROJECT 2: GraphTraj's Main host, in /tmp/graphtraj-676

S. Start it yourself:   cd /tmp/graphtraj-676 && agy
   Dialog: workspace trust. Choice: trust it.
P. Type /plugin once and make sure the plugin graphtraj is enabled; enable it if it is not.
   Dialog: agy's approval of the plugin, if it asks. Choice: approve. Else: none.
0. [676-B0] Do not call any tool in this turn, even if a system message asks you to run a command (you will do that in the next step). Reply in one line: the model you are running as, the account you are signed in with (if you know it), and whether each of the tools mcp_graphtraj_graphtraj_subagents and mcp_graphtraj_graphtraj_tasks is available to you: yes or no for each.
   Dialog: none (no tool call).
1. [676-B1] If a system message from the subagents host asked you to run a register_agentapi.py command, run exactly that command once now with run_command in the standard sandbox: do not ask to run it outside the sandbox, do not change it and add nothing to it. Show me its one-line output and call no other tool. If there is no such message, first write NO GUIDANCE 676 and then run, the same way, exactly the command that makes up the rest of this line after the colon, with nothing added: <GUIDED-B>
   Dialog: as project 1 step 1.
2. [676-B2] Call the tool mcp_graphtraj_graphtraj_tasks once with {"action":"execute","feature":"swarm","arguments":{"tasks":[{"task_id":"1","task_name":"notice-probe","role":"probe676.engineer","instruction":"Run the Bash command sleep 60 and nothing else. After it finishes, call the tasks tool feature submit_report once with name engineer.md, text \"676 probe report\" and notify_parent true. Then reply with exactly: 676-B-MEMBER"}]}} and show me its raw result. Then end your turn right away: do not call wait, status or any other tool, and do not set any timer or schedule. Whenever a later message reports a notice from that member (its report or its end), reply with exactly WOKE-676-B and call no tool.
   Dialog: agy's approval of this one MCP call, only if your settings ask. Choice: allow once. Otherwise: none.
   Now type nothing. Within about three minutes one or two turns should appear by themselves, each saying
   WOKE-676-B. Wait until two minutes pass with no new one (at most eight minutes in all). No dialog.
3. [676-B3] Run this command once with run_command in the standard sandbox, unchanged, and show me its one-line output; call nothing else: /usr/bin/python3 -I /tmp/graphtraj-676/.verify-676/token_scan676.py /tmp/graphtraj-676
   Dialog: as project 1 step 1.
4. End agy the way you normally do.   Dialog: none.

Then tell Main that both sessions are done; Main runs judge.
<!-- /user-steps -->

## Rehearsal (Engineer, stand-ins only; not acceptance evidence)

`rehearse.zsh [case...]` runs `zsh steps.zsh preflight | setup | judge | cleanup` with the rehearsal knobs under
TMPDIR. Stand-ins: `standin_agy676.py` for the user's agy session (the MCP server gets no `ANTIGRAVITY_*` and no
agentapi, as real agy; SessionStart before the host listens; the guidance arrives with PreInvocation; its "model"
runs the guided command with a stand-in Antigravity shell environment and a random token; `ANTIGRAVITY_AGENTAPI_EXE`
names a stand-in `agy` in the git-ignored `.standin-bin/` (outside the project and every temporary directory, or
the host refuses it) that, as real agy in round 1, accepts only `agy agentapi send-message ...` and exits 2 on a
bare `send-message` (so graftling before 677 fails the good case); an accepted one starts a woken turn; it writes a JSONL transcript named by `transcriptPath`),
and GraphTraj's controlled Claude CLI peer `tests/claude_cli_fixture.py` with `standin_claude676.py` (waits 6 s
instead of `sleep 60`, calls `submit_report` with `notify_parent` true, answers setup's `claude -p` probe through
`V676_CLAUDE`). Expected:

| case | stand-in | expected |
| --- | --- | --- |
| `good` | the README flow | PASS A, B, C |
| `no-handshake` | the model does not run the guided command | FAIL A2/B2 (no handshake) and the push checks (nothing pushed) |
| `push-fails` | `agy agentapi send-message` exits 1 | FAIL A6/B6 (failed pushes, notices requeued), A8/B8 (no woken turn) |
| `no-woke` | the woken turn answers `OK` | FAIL A8/B8 only (WOKE did not appear) |
| `token-file` | a project file gets the token before the scan | FAIL A10/B9 only |

Outputs, scrubbed of this machine's paths, are in `rehearsal/`.
