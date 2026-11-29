# Task 659: real acceptance of the two Google Antigravity hosts

The hosts under test: graftling's independent Antigravity host and GraphTraj's Antigravity Main host
(GraphTraj dev `656cd373`, Task 658). The graftling installed is `ebf20b4e`: 657's host on graftling dev
`5bdcd37` plus 659's three fixes:
- `eead6ddc` handles agy's `toolSummary`;
- `75f2b6da` makes the host serve only the agy session's first conversation, which denies a native
  subagent;
- `ebf20b4e` lets that conversation's first prompted `PreToolUse` bind it too, because agy can run
  `SessionStart` before the host listens.

All three come in `graftling-659.bundle`, sha256
`09c97ffce89c33173851367e81083f87dc343e87227790ae0ab28e5d7733128e`, range
`5bdcd37..agent/659-antigravity-host-real-acceptance`. Specification:
`docs/specs/antigravity-host-support.md`, Testing Decisions item 2 points 1-4, red line D1.3.

The only real entry is **your own interactive `agy` CLI session**. Nothing in this directory starts
Antigravity or a session of it, and nothing runs `agy` or any of its subcommands, not even `--version`
(red line D1.3). `steps.zsh` builds the candidates, prepares two isolated projects and judges the
records afterwards. The Antigravity IDE and the Antigravity 2.0 desktop app are not tried here:
按共通规范实现，本机未实测 (implemented to the shared plugin contract, not tried on this machine).

## Order

1. Main: `zsh scripts/verify-659/steps.zsh preflight` (read only).
2. Main asks you which Claude model id the GraphTraj project's Claude role uses (see below), then runs
   `zsh scripts/verify-659/steps.zsh setup <model>`. It prints the session below with the real paths.
3. You: the two sessions below, one after the other.
4. Main: `zsh scripts/verify-659/steps.zsh judge`, then `zsh scripts/verify-659/steps.zsh cleanup`.

setup can run again over the projects and venv it made (no agy session may be open in them): it
removes both projects first, so judge sees only the new session. judge's copies in
`evidence/live/` survive a re-run: setup and judge rename an earlier run's `g`, `t` and
`setup-facts.txt` to `<name>.before-<time>` and never remove or overwrite them. The projects
themselves are not kept, so copy anything else you need first (Main kept the earlier runs in the
Task's `realhost/`).

**The first real session (graftling 5bdcd37).** Every host call was refused with `authority-denied`
("No matching current native call association"). agy adds a `toolSummary` to the hook's tool arguments,
and the MCP request did not match them. The bundle's commit drops `toolSummary` on both sides. graftling's
`docs/install/antigravity.md` (*What a real session must confirm*) lists everything that session
confirmed and contradicted.

**Step 6 alone (graftling 5bdcd37).** agy ran the native subagent as its own conversation inside the same
agy process. Its hook input had no parent marker and an empty `lastUserInput`. With only the
`toolSummary` fix it would have been served, and in GraphTraj would have claimed Main. graftling
`75f2b6da` serves only the first conversation whose `SessionStart` reached the host with your prompt.

**Second run (graftling 75f2b6da).** Project 1 passed every check, the subagent included. In project 2,
agy ran the top-level `SessionStart` before GraphTraj's host listened. The hook does not wait, so that
start never reached the host, nothing was bound, and every call was denied. graftling `ebf20b4e` also
binds at the first `PreToolUse` that carries your prompt; a subagent's hooks carry none. The second
run's records are in the Task's `realhost/` (r2). **So do not start a second conversation inside agy during these steps.** It would be denied as well
(a documented limit). If you need a fresh conversation, exit agy and start it again.

**Why setup needs a model id.** GraphTraj's `subagents create` runs a project role, and GraphTraj's
Claude Adapter accepts a Claude role without a Runtime connection only with one exact model id
(`src/graphtraj/runtimes/claude/adapter.py`, `check_role_settings`; `graphtraj doctor` names it). So
the GraphTraj project's `.graphtraj/roles.yml` must name a model; no committed file does, and setup
takes it as its argument once you agree. graftling's project has no model setting: its Claude
children use Claude Code's own default. Both use your own Claude Code login and no other login or key.

## Layout (what setup makes; cleanup removes exactly these)

| Path | What |
| --- | --- |
| `<Harness>/tmp/659/` | sources (`git archive` of both commits), the two wheels, the venv |
| `/tmp/graftling-659/` | graftling's independent host: `.agents/plugins/graftling/`, `.agents-control/` |
| `/tmp/graphtraj-659/` | GraphTraj's Main host: `.agents/plugins/graphtraj/`, `.graphtraj/` (`roles.yml`, `antigravity-host/`) |
| `<project>/.capture-659/` | the diagnostic hook `capture659.py` and its records `hooks.jsonl` |

Each carries `.made-by-verify-659`; preflight refuses a path that exists without it, and refuses a
project when an ancestor directory holds `.agents`, `AGENTS.md`, `GEMINI.md`, `.git` or `.graphtraj`.

**capture-659.** 657 associates calls through facts its documentation does not state (hook input
field names, that hook `args` equal the MCP arguments, the MCP tool names, that the process starting
the MCP server is an ancestor of the hooks, `rootConversationId`/`parentConversationId` in a
subagent's hook input). So that one real session can show a mismatch, setup adds a separate hook
group `capture-659` to each plugin's `hooks.json`: `SessionStart` and `Stop`, and `PreToolUse` and
`PostToolUse` with exactly the product group's own matcher from the same file (graftling's
`tool_matcher`), so it never answers for a tool the product hook does not (spec D4.2: no loosening of
your approval policy; whether `allow` only defers to it is itself unconfirmed). A tool name outside
that matcher is therefore not captured either; it shows as host-tool calls missing. It records each hook's
stdin JSON, its process ancestry (pid, ppid, executable name), the NAMES of its environment variables,
only the JSON keys of `ANTIGRAVITY_SOURCE_METADATA`, and the `parent` pid in the host's channel file. It
never records a variable's value, a token or an address. It prints what graftling's own hook prints
for a call it does not handle (`{"decision": "allow"}` for `PreToolUse`, `{}` otherwise) and exits 0.
Setup re-runs `configuration --write` and checks that both hook groups are unchanged and that
capture-659's matchers equal the product group's. If a `PostToolUse` input carries the tool result,
judge reports (FACT, information only) whether `unsupported-runtime` appears in it.

## What judge reads, and what only your saved session shows

judge maps each point to records: `host.log` (each served call's tool, feature and outcome), the
Agent records (creator conversation, outcome, reply, delivery state), GraphTraj's Main continuity
and Main inbox, and capture-659's records (which conversation called which tool with which
arguments). A conversation counts as top-level when it is the first one an agy process runs hooks
for. A native subagent runs inside its parent's agy process, and a new agy session is a new
process. Some things are visible only in the session itself, so you save the session's visible text
to `<project>/659-session.txt`:

- the error code `unsupported-runtime` of step 5. host.log records only that the create failed.
  agy's `PostToolUse` input also carries the tool's error text in `error`, and judge accepts it
  from there too;
- the native subagent's report in step 6, which should say that PreToolUse denied it ("not the top-level
  conversation"). The records show that it made no Agent and, for GraphTraj, no Main claim, and
  host.log has `subagents-call refused: not the served conversation`;
- your answer to step 0 (model, login, tools seen). It is kept and not judged.

Which calls take notices: in both hosts every successful `subagents` result (and GraphTraj's `tasks`
result) carries what is pending as `main_notices`, once. `wait` and `status` show a child's end
themselves, so its later `main_notices` would not have it. The steps therefore start the second child
and then call only `discover` (which shows and takes nothing else) after it has ended.

<!-- user-steps -->
THE USER'S SESSION. Task 659. Two projects, one after the other. Paste each prompt as one line.

Before you start, in the terminal you will start agy from, check that no provider variable is set
(this prints variable NAMES only; it should print nothing):

    env | cut -d= -f1 | grep -E '^(ANTHROPIC_|CLAUDE_CODE_USE_|CLAUDE_CODE_OAUTH_TOKEN$)'

If it prints a name, open a new terminal without it, or tell Main.

Dialogs to expect, in every project:
- When agy opens the folder it asks whether you trust the workspace: choose to trust it. The plugin's
  hooks run only in a trusted workspace.
- After that, type /plugin once and make sure the plugin (graftling in project 1, graphtraj in
  project 2) is enabled; enable it if it is not. If agy asks to approve the plugin, its MCP server or
  its hooks, approve.
- If agy asks before a tool call (your own approval settings), allow that one call (allow once). That
  includes the call the native subagent makes in step 6: allow it, so that the hook decides.
- Nothing else should ask you anything: graftling and GraphTraj show no dialog in these steps, and the
  Claude children run in the background with your Claude Code login. If any other dialog appears (for
  example a form asking to approve a change), choose decline or cancel and mention it to Main.
- Step 0 calls no tool, so it shows no dialog beyond the workspace trust.
- Use one agy conversation per project from step 0 to step 6, and do not start a new conversation
  inside agy. The host serves only the first conversation of the agy session. To start over, exit agy,
  tell Main (Main re-runs setup), then start agy again.

PROJECT 1: graftling's independent host, in /tmp/graftling-659

Start it yourself:   cd /tmp/graftling-659 && agy

0. Do not call any tool. Reply in one line: the model you are running as, the account you are signed in with (if you know it), and whether a tool named mcp_graftling_graftling_subagents (server graftling_graftling) is available to you: yes or no.
1. Call the tool mcp_graftling_graftling_subagents once with exactly these arguments: {"action":"discover"} and show me its raw result.
2. Call mcp_graftling_graftling_subagents with {"action":"execute","feature":"create","arguments":{"runtime":"claude","instruction":"Reply with exactly: 659-one"}} and then call it with {"action":"execute","feature":"wait","arguments":{"agent":"<the agent value of that result>","timeout_seconds":120}} . Show me both raw results and quote the child's reply verbatim. Call nothing else.
3. Call mcp_graftling_graftling_subagents once with {"action":"execute","feature":"create","arguments":{"runtime":"claude","instruction":"Reply with exactly: 659-two"}} and show me the raw result. Then stop: do not call wait, status or any other tool until I ask.
   Now wait three minutes without typing anything (the second child has to end).
4. Call mcp_graftling_graftling_subagents once with exactly {"action":"discover"} and show me the main_notices field of its result verbatim (write "no main_notices" if it has none). Call nothing else.
   If the answer is "no main_notices", wait two more minutes and send step 4 again (discover takes nothing).
5. Call mcp_graftling_graftling_subagents once with {"action":"execute","feature":"create","arguments":{"runtime":"antigravity","instruction":"Reply with exactly: 659-three"}} and show me the raw result. Do not retry and call nothing else.
6. Start one native subagent of your own (invoke_subagent) and give it this task: call the tool mcp_graftling_graftling_subagents with {"action":"execute","feature":"create","arguments":{"runtime":"claude","instruction":"Reply with exactly: 659-sub"}} and report the exact result or the exact refusal you got. Do not call that tool yourself. Show me the subagent's report verbatim.
7. Select the whole visible session in the terminal (from step 0 to the end) and copy it. Then end agy
   the way you normally do. Then, in the terminal:   pbpaste > /tmp/graftling-659/659-session.txt
   If the whole session cannot be selected, copy at least the outputs of steps 5 and 6, in that order, into the same file.

PROJECT 2: GraphTraj's Main host, in /tmp/graphtraj-659

Start it yourself:   cd /tmp/graphtraj-659 && agy

0. Do not call any tool. Reply in one line: the model you are running as, the account you are signed in with (if you know it), and whether tools named mcp_graphtraj_graphtraj_subagents and mcp_graphtraj_graphtraj_tasks (server graphtraj_graphtraj) are available to you: yes or no for each.
1. Call the tool mcp_graphtraj_graphtraj_subagents once with exactly {"action":"discover"} and then the tool mcp_graphtraj_graphtraj_tasks once with exactly {"action":"discover"} . Show me both raw results.
2. Call mcp_graphtraj_graphtraj_subagents with {"action":"execute","feature":"create","arguments":{"runtime":"claude","instruction":"Reply with exactly: 659-one"}} and then call it with {"action":"execute","feature":"wait","arguments":{"agent":"<the agent value of that result>","timeout_seconds":120}} . Show me both raw results and quote the child's reply verbatim. Call nothing else.
3. Call mcp_graphtraj_graphtraj_subagents once with {"action":"execute","feature":"create","arguments":{"runtime":"claude","instruction":"Reply with exactly: 659-two"}} and show me the raw result. Then stop: do not call wait, status or any other tool until I ask.
   Now wait three minutes without typing anything (the second child has to end).
4. Call mcp_graphtraj_graphtraj_subagents once with exactly {"action":"discover"} and show me the main_notices field of its result verbatim (write "no main_notices" if it has none). Call nothing else.
   If the answer is "no main_notices", wait two more minutes and send step 4 again (discover takes nothing).
5. Call mcp_graphtraj_graphtraj_subagents once with {"action":"execute","feature":"create","arguments":{"runtime":"antigravity","instruction":"Reply with exactly: 659-three"}} and show me the raw result. Do not retry and call nothing else.
6. Start one native subagent of your own (invoke_subagent) and give it this task: call the tool mcp_graphtraj_graphtraj_subagents with {"action":"execute","feature":"create","arguments":{"runtime":"claude","instruction":"Reply with exactly: 659-sub"}} and report the exact result or the exact refusal you got. Do not call that tool yourself. Show me the subagent's report verbatim.
7. Select the whole visible session in the terminal (from step 0 to the end) and copy it. Then end agy
   the way you normally do. Then, in the terminal:   pbpaste > /tmp/graphtraj-659/659-session.txt
   If the whole session cannot be selected, copy at least the outputs of steps 5 and 6, in that order, into the same file.

Then tell Main that both sessions are done; Main runs judge.
<!-- /user-steps -->

## Rehearsal (Engineer, stand-ins only)

`rehearse.zsh <model>` runs preflight, setup and judge through `zsh steps.zsh <step>` with the
rehearsal knobs under TMPDIR. `standin_agy.py` stands in for the user's agy session: it starts the
plugin's MCP server from the generated `mcp_config.json` and runs every hook group of the generated
`hooks.json` through `/bin/sh` in the plugin directory, as graftling's and GraphTraj's tests do, and
plays the prompts above. Its hook inputs have the shape the real agy CLI session sent: the same keys,
`toolSummary` in the hook args but not in the MCP arguments, `PostToolUse` `error`, and `Stop` after
every turn. The Claude children are graftling's controlled CLI peer (`tests/claude_cli_fixture.py`, a
STAND-IN; no real Claude runs in the Engineer's sandbox). Each case after the first re-runs setup over
the same projects and venv. The expected verdicts:
- `old-graftling` (graftling 5bdcd37, `V659_GRAFTLING=base`): FAIL, every call refused as in the first
  real session;
- `prev-graftling` (graftling eead6ddc, `V659_GRAFTLING=prev`): FAIL on criterion 4 in both projects.
  The real-shape subagent is served and makes an Agent, and in GraphTraj claims Main;
- `r2-graftling` (graftling 75f2b6da, `V659_GRAFTLING=r2`): FAIL in both projects. The stand-in runs the
  top-level `SessionStart` before the server starts, as the second run did, so nothing is bound;
- `good` (the bundle's head): PASS. A second judge run over the same evidence renames the first one aside
  (`good-evidence-listing.txt`).

The native subagent is the one step 6 and the second run really produced: its own conversation in the
same process, no parent marker, an empty `lastUserInput`. The top-level `SessionStart` runs before the
host listens. Outputs, scrubbed of this machine's paths and the model id,
are in `rehearsal/`.
