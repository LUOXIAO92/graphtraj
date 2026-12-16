# Task 728: graphtraj 0.15.2 | graftling 0.14.4 full real-host checks (items 1–6)

Under test: `<Harness>/.venv-runtime` after `scripts/adopt-728/steps.zsh` installed graphtraj 0.15.2 and graftling
0.14.4 and refreshed `.agents/plugins/graphtraj/mcp_config.json` (normalized `env.PATH`) and `hooks.json`
(`PreToolUse` `timeout: 60`), with this machine's real `dsh` (`0.3.x`), `pi` (`>= 1.9`), `srt`, `node`, `agy`, `gh`
and Antigravity Host/Hook executables. Spec:
`docs/specs/dsh-0-3-main-mcp-env-checkpoint-and-pi-custom-login-v0-15-2.md`.

Nothing here writes `~/.pi`, `~/.dsh`, `~/.graphtraj`, `~/.claude.json`, Conda or system Python, and the Harness is not
used as a project (only `<Harness>/.agents/plugins/graphtraj/mcp_config.json` is read in `item6`). The directories are
`/tmp/graphtraj-728-dsh` (items 1 and 3), `/tmp/graphtraj-728-pi` (item 2), `/tmp/graphtraj-728-ag` (items 4, 5 and 6),
and evidence in `<Harness>/tmp/728/verify`. Every directory is marked; cleanup removes only marked directories and keeps
every `tmp/*/backup`.

Loopback OpenAI-compatible mock servers handle model traffic for items 1 and 2 so no cloud quota is required. `v728.py`
runs in RT's python with `-I`. No step runs pytest.

Required from Main's environment for `preflight`, `item1` and `item2` (no private path is written in these files):

- `VERIFY728_SANDBOX_PYTHON`: a python that imports `agent_sandbox`.
- `VERIFY728_SANDBOX_PATH`: a PATH holding `srt` and `node`.

When either is unset, those steps stop and print a `==> next` line naming both. Optional:
- `VERIFY728_AGY_MODEL=<model_id>`: optional model for `item5`'s real `agy acp` session (if unset, `agy` uses its
  logged-in default; zero model literals in tracked files).
- `VERIFY728_REAL_MODEL=<provider>/<model>`, `VERIFY728_REAL_BASE_URL=<url>`, `VERIFY728_REAL_API=<api>` (plus optional
  `VERIFY728_REAL_AGENT_DIR` and `VERIFY728_REAL_API_KEY_ENV`) run `item2-real` once against a real custom endpoint.
- `VERIFY728_PI_LOCAL_BINDING=0` drops `pi.allow_local_binding` for mock Pi runs (default `1`, so sandboxed Pi may reach
  the loopback server).

## Order

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-728/steps.zsh 00`, `W`, then (user) `I`, then `V` | see `scripts/adopt-728/README.md` | none | none |
| 2 | `VERIFY728_SANDBOX_PYTHON=… VERIFY728_SANDBOX_PATH=… zsh scripts/verify-728/steps.zsh preflight`: RT `0.15.2 \| 0.14.4`, `dsh` `0.3.x`, `pi` `>= 1.9`, `srt`, `node`, `agy`, `gh`, `agent_sandbox`; initializes marked isolated workspaces | Main | none | none |
| 3 | `… item1` (`#659` Bug 1): real DSH `0.3.x` Main (`main_entry patch` + `@deepseek-ai/dsh-subprocess` `scrubbedParentEnv()` + `@deepseek-ai/dsh-mcp-client`) starts `graphtraj.interfaces.mcp`, reads host-exported `api_key_env`, dispatches a real Pi Worker against loopback with `Authorization` verified, and confirms undeclared secrets and stale `DSH_*` keys do not leak into the Worker subprocess | Main | none | loopback |
| 4 | `… item2` (`#659` Bug 2, Scheme A + C): real `pi` + `srt` against loopback: (a) `base_url` + `api` without `api_key_env` keeps real `provider`, projects single-provider `0600` `auth.json` without `apiKey: 'local'`, authenticates first turn, deletes `auth.json` and `.lock` on exit, keeps host `auth.json` in `denyRead`/`denyWrite` and unchanged; (b) `api_key_env` overrides stored login; (c) unknown/extension provider without `base_url` returns actionable secret-free `ROLE_CONFIG_UNSUPPORTED` naming `<provider>/<model>`, stored login/`api_key_env` and `base_url` + `api` | Main | none | loopback |
| 5 | `… item3` (`#660`): real DSH `0.3.x` packages (`@deepseek-ai/dsh-session-checkpoint-policy`, `@deepseek-ai/dsh-session*`) + installed `tool.mjs` & `collection.mjs`: `entry()` subprocess failures report event, exit code/signal and `stderr` tail, `AbortSignal` raises `AbortError` without error logs; under real `session-checkpoint-policy`, simulated `session/collect` failure logs diagnostics and does not block `mcp__graphtraj__tasks`; incremental suffix drain & Worker barrier verified | Main | none | none |
| 6 | `… item4` (Antigravity `PreToolUse` `force_ask`): real installed `graphtraj.runtimes.antigravity.host serve` + `graftling.antigravity.hook` (`SessionStart`, `PreToolUse`, `PostToolUse`, `Stop`) + MCP stdio client: `hooks.json` `PreToolUse` `timeout: 60`; reviewed calls (inline & `arguments_file`) emit `force_ask` with reason while non-reviewed emit `allow`; approved `tools/call` executes once without MCP `elicitation/create`; denied/`PostToolUse`/`Stop` leave no replay token; `arguments_file` tampering and state drift both fail closed | Main | none | none |
| 7 | `… item5` (Antigravity subagent `mode: "auto"` own MCP auto-allow): (a) real `agy acp` session via installed `AntigravityChildExecution` (`mode: "auto"`, no `review`) calls its own injected `graphtraj` MCP server (`tasks` / `subagents`) with zero `pending` permissions and zero `parent_notice` escalation; (b) deterministic ACP JSON-RPC subprocess against installed `AntigravityManagedExecution` proves own `graphtraj` (`subagents` & `tasks`, both `call_mcp_tool` and `mcp_graphtraj_*`) auto-allow locally while external MCP, unknown tool, `BypassSandbox: True`, and non-`auto` mode stay pending and notify parent | Main | none | real `agy acp` + local ACP |
| 8 | `… item6` (Antigravity Main `PATH`/`gh` & `task_integrate` controlled `dev` push): target `<Harness>/.agents/plugins/graphtraj/mcp_config.json` contains normalized `env.PATH`; under stripped `PATH=/usr/bin:/bin`, `antigravity.host serve` normalizes `PATH` at startup and `github_backup.gh_api` resolves and invokes real `gh`; isolated project + bare `origin` proves real CLI `graphtraj task integrate --push-remote origin` fast-forwards `refs/heads/dev` (`push.outcome == "pushed"`), rejects `--push-worktree` without `--push-remote` and unknown remotes, and preserves local `task-integrated` on non-fast-forward remote failure (`push.outcome == "failed"`) | Main | none | none |
| 9 | optional `VERIFY728_REAL_MODEL=… VERIFY728_REAL_BASE_URL=… VERIFY728_REAL_API=… … item2-real` | Main | none | real endpoint |
| 10 | `… cleanup`, then `zsh scripts/adopt-728/steps.zsh C` after acceptance | Main | none | none |

Each step waits for all its work, prints CHECK/FACT lines and a VERDICT, and last a ready-to-paste next command that
carries the current `VERIFY728_*` values. `VERIFY728_H`, `_RT`, `_TMP`, `_ROOT`, and `_SKIP_LIVE_AGY` are only for
Engineer rehearsal; Main leaves them unset.
