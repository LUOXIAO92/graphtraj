# Task 737: graphtraj 0.16.1 | graftling 0.14.4 end-to-end verification

Under test: `<Harness>/.venv-runtime` after `scripts/adopt-737/steps.zsh` upgraded `graphtraj` to `0.16.1` (keeping
`graftling 0.14.4`) and refreshed workspace host/plugin files. Spec:
`docs/specs/unattended-budget-extension-json-revision-export-and-partial-revise-v0-16-1.md`.

Nothing here writes user home configs (`~/.codex`, `~/.claude`, `~/.gemini`, `~/.pi`, `~/.dsh`, `~/.graphtraj`) or
Harness state. The directories are `/tmp/verify-737-budget`, `/tmp/verify-737-revision`, and evidence in
`<Harness>/tmp/737/verify`. Every directory is marked; `cleanup` removes only marked directories and keeps every
`tmp/*/backup`. `v737.py` runs in RT's python with `-I`. No step requires network access or pytest.

## Order

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-737/steps.zsh 00`, `W`, then (user) `I`, then `V` | see `scripts/adopt-737/README.md` | none | none |
| 2 | `zsh scripts/verify-737/steps.zsh preflight`: verifies `TMPDIR` outside Harness, RT `0.16.1 \| 0.14.4`, `git`, `graphtraj --version`, `graphtraj-mcp`; initializes marked isolated directories | Main | none | none |
| 3 | `zsh scripts/verify-737/steps.zsh budget`: installed `0.16.1` CLI & real `graphtraj-mcp` stdio unattended incremental `task_extend_budget` across pre-dispatch, live running (concurrent `notifications`/`stopping_checks` preserved, zero popup), and live stopped (`--resume` clearing budget stop), placeholder-reason rejection, bound child-agent `authority-denied` rejection, starter `AGENTS.md` guidance, and `graphtraj task backup --json` rendering `+N min approved` against a controlled local `gh` stand-in | Main | none | none |
| 4 | `zsh scripts/verify-737/steps.zsh revision`: installed `0.16.1` `graphtraj task graph --details ... --export-revision` (and MCP `export_file`) -> Python `.replace()` edit -> zero-retype `task_revise(arguments_file=...)`, path-safety rejections (`.graphtraj` / escape), partial-field `task_revise` (metadata & `execution_budget_patch` without resupplying `body`, plus stale check), `.json` input files, `--*-file` help strings, and `--json` output across `task {graph,members,revise,complete,update,backup,extend-budget}`, `runtimes`, `roles organize`, and `worldline read` | Main | none | none |
| 5 | `zsh scripts/verify-737/steps.zsh cleanup`, then `zsh scripts/adopt-737/steps.zsh C` after acceptance | Main | none | none |

Each step waits for all its work, prints CHECK/FACT lines and a VERDICT, and last a ready-to-paste next command.
`VERIFY737_H`, `_RT`, `_TMP`, and `_ROOT` are only for Engineer rehearsal; Main leaves them unset.
