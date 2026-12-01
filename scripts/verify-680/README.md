# Task 680 scope 1: real `agy` / `agy acp` acceptance

Under test: graftling dev `866e848d` (678 + 682) and GraphTraj at this Worktree's HEAD, which contains
`d2428689` (683 + 681 + 679). Both are built as wheels from `git archive` into a venv under
`<Harness>/tmp/680/verify`. Specs:

- `docs/specs/antigravity-acp-subagent-runtime.md`
- `docs/specs/main-session-entry-and-finish-check.md` (the Antigravity Main completion check, acceptance item 2)

Some values are given at run time and are never committed:

| Variable | Meaning |
| --- | --- |
| `V680_AGY` | The real `agy`. Optional; the default is `whence -p agy`. |
| `V680_CHILD_MODEL` | The child's model id. |
| `V680_CHECK_MODEL` | The lightweight checker's model id. |
| `V680_CHECK_LEVEL` | The lightweight checker's thinking level. |

Main runs each step as a separate command, so exported variables do not carry from one step to the next. Main
therefore gives the values once, on the `values` step's own command line:

```
V680_CHILD_MODEL=.. V680_CHECK_MODEL=.. V680_CHECK_LEVEL=.. [V680_AGY=..] zsh scripts/verify-680/steps.zsh values
```

That step writes them to `<Harness>/tmp/680/run-values.env`. The file is untracked, outside Git and mode 600.
Every later step reads it when the variable is not exported; an exported variable still wins. The file is read
as `NAME=value` lines for these four names only and is never sourced. `scripts/adopt-680` reads its checker
values from the same file. No step prints a value: preflight reports only the file's presence, its mode and the
names it holds. The child model reaches the judge through its environment, and `drive680` masks it in
`child.json` as `<V680_CHILD_MODEL>`.

## Order (`zsh scripts/verify-680/steps.zsh <step>`)

| # | Step | Who | Native dialog | What proves it |
| --- | --- | --- | --- | --- |
| 0 | `values` | Main, once | none | Writes the run-time values file and prints only the names. |
| 1 | `preflight` | Main | none | Checks zsh, TMPDIR outside the Harness, the commits, that the real agy exists (not run), the run-time values (the values file: present, mode 600, its names), and that the targets are absent and isolated. |
| 2 | `setup` | Main | none | Builds the venv. Sets up `/tmp/graphtraj-680` (probe Task 1 `ready`) and `/tmp/graphtraj-680-empty` (no Task): `graphtraj setup`, role `agy680` (runtime antigravity, the child model), Antigravity `configuration --write --no-sidecar` (Stop hook in `hooks.json`), the local checker override, a second `--write` keeping it, then doctor. A `claude -p` probe checks the reply word, the model and `apiKeySource none`. |
| 3 | `headless` | Main | none expected | Captures `agy --help`. If it offers `-p/--print/--prompt`, runs one one-line model/login prompt in the empty project. FACT: does the headless entry fire the Stop hook. CHECK: zero paid checker launches there. |
| 4 | `child` | Main | none (the driver answers the child's permission request as its parent) | `drive680.py child` and `negative`, then `judge680.py child`. |
| 4b | `trust` | **USER** | one: Claude Code's folder trust dialog; choose **Yes** | `cd /tmp/graphtraj-680 && claude`, trust, `/exit`. Claude Code loads the project's GraphTraj plugin, whose hook binds the Main, only in a trusted folder, `claude -p` included (graftling `docs/install/claude-code.md`); `setup` recreates the folder. `cross` prints whether trust is recorded and the refusal code as FACTs. |
| 5 | `cross` | Main | none | `claude -p`, with only the graphtraj `subagents` tool allowed, creates an antigravity child through the public MCP tool (a verified Claude Code Main). |
| 6 | `user1` | **USER** | one: agy asks to write `probe-680.txt`; choose **Allow** | Stop: actionable, then continue, then completed or waiting. |
| 7 | `replay` | Main (agy exited) | none | Replays user1's last Main Stop into the installed hook four ways: same boundary, as a member, as a subagent, and into the empty project. Each must cause zero paid checker launches. |
| 8 | `user2` | **USER** | one: agy asks to call the `tasks` MCP tool; choose **Allow** | First, where the folder's plugin is not enabled yet, `/plugin` (enable `graphtraj`; approve if agy asks) and `/mcp`, before the first prompt: workspace trust turns on only `hooks.json`, not the plugin's MCP tools. Then `bind_main_finalize paused=true`, then a second turn. There must be no checker. |
| 9 | `judge` | Main | none | `drive680.py paused`, then `judge680.py all`. Prints `RESULT all PASS` or `FAIL`. |
| 10 | `cleanup` | Main | none | Removes ROOT and the two projects, each only if it carries this script's mark. The evidence stays. |

Every step ends with its VERDICT and then the next command to paste. `user1` and `user2` print the user's exact
prompts, with the real paths filled in. The user starts agy as
`cd /tmp/graphtraj-680 && PATH=<ROOT>/bin:$PATH agy`, so that every agy, including each completion checker the
Stop hook starts, runs through the recording proxy.

## How each criterion is observed

- **The proxy.** `agyproxy680.py` records every agy start in `evidence/live/agy/starts.jsonl`: argv, cwd, the
  variable names (no values) and whether it is a checker. For `agy acp` it also copies both JSON-RPC directions
  to `acp-<pid>.jsonl`. It changes no byte.
- **Child (a).** Each of the following is a check:
  - `models` lists the child model;
  - `create` completes;
  - `send` gives a second turn: a new agy process with `session/load`;
  - `set_model` uses the child model;
  - the child calls `subagents status` on its own graphtraj server after `requests`/`reply` and gets no
    authority error. The same call through a bare `graphtraj-mcp` is refused with `authority-unavailable`;
    that refusal is the falsifier of the kernel-PID check;
  - `interrupt` sends `session/cancel` and ends the turn `interrupted`;
  - `resume` continues the same native Session;
  - the Session v5 archive has header version 5 and native runtime `antigravity`, with split usage:
    `inputTokens` / `cacheReadTokens` / `outputTokens` / `reasoningTokens`, from agy's `inputTokens`,
    `cachedReadTokens`, `outputTokens` and `thoughtTokens`;
  - no agy acp start of the child has any `ANTIGRAVITY_*` name, although the driver runs with canary
    `ANTIGRAVITY_*` values;
  - cross-host dispatch: the `cross` step.

  The child steps go through GraphTraj's Agent operations (`GraphTrajAgents.operate`), which the `subagents`
  MCP tool runs once its caller is verified. A bare script is not a verified caller, so the verified public MCP
  path is shown by `cross`.
- **Stop (b).** Checks:
  - an `actionable` verdict, and model steps in the same conversation after its snapshot, before any user input:
    `decision: continue` is honoured;
  - a `completed` or `waiting` verdict, with no model step after it without user input: Main is not woken;
  - every paid check has `model_source: checker-config` with the override's model and level. In the checker's
    own ACP log, `set_model` or `currentModelId` shows the override model and `thought_level` was accepted;
  - paid checker launches through the proxy equal the checker Sessions on record;
  - zero launches for same boundary, member, subagent, empty graph (the message says no local Task) and the
    user pause (the binding's `user_pause.paused` is true).
- **681's open items, recorded as judge FACT lines, not guesses:**
  - the Stop hook timeout configured, and paid check durations;
  - N3: host.log push lines next to the actionable Stop;
  - N4: the checker's available model ids end with a thinking level;
  - any preamble before the JSON verdict;
  - `--add-dir`: the checker's tool calls;
  - checker native usage;
  - whether an allowed stop has any field: messages are recorded in
    `main-sessions/antigravity-stop-messages.jsonl`;
  - whether headless `agy -p` fires the hook.

## Rehearsal

`zsh scripts/verify-680/rehearse.zsh` runs every step with the knobs `V680_STANDIN=1` (ACP stand-in
`tests/agy_acp_standin.py` behind the same proxy, plus `standin_checker680.py` for checkers) and `V680_CLAUDE`
(`standin_claude680.py`). Real agy is never used: steps drop every PATH directory that holds an `agy`, and each
agy-starting step STOPs unless agy resolves to the proxy. The two user sessions are simulated: agy-shaped
transcripts and Stop events go to the installed hook command, and the pause is recorded with the product's
`bind_session`.

The values are given only on the `values` command line. Every other step runs without them and reads the
values file. `preflight-before-values` shows the FAIL when no values exist. `values-grep.txt` shows that no value
string appears in any rehearsal output or in the judge and driver evidence text.

Expected rehearsal results:

- `cross` FAILs, because a stand-in claude cannot call MCP tools;
- model-answer checks print `SKIP-STANDIN`;
- every other step PASSes.

The outputs, with paths scrubbed, are in `rehearsal/`.
