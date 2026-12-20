# Task 733: graphtraj 0.16.0 | graftling 0.14.4 end-to-end verification

Under test: `<Harness>/.venv-runtime` after `scripts/adopt-733/steps.zsh` upgraded `graphtraj` to `0.16.0` (keeping
`graftling 0.14.4`) and refreshed `.agents/plugins/graphtraj/`. Spec:
`docs/specs/one-command-project-setup-multiscale-github-dag-and-causal-convergence-v0-16-0.md`.

Nothing here writes user home configs (`~/.codex`, `~/.claude`, `~/.gemini`, `~/.pi`, `~/.dsh`, `~/.graphtraj`) or
Harness state. The directories are `/tmp/verify-733-setup`, `/tmp/verify-733-graph`, `/tmp/verify-733-backup`, and
evidence in `<Harness>/tmp/733/verify`. Every directory is marked; `cleanup` removes only marked directories and keeps
every `tmp/*/backup`. `v733.py` runs in RT's python with `-I`. No step requires network access or pytest.

## Order

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-733/steps.zsh 00`, `W`, then (user) `I`, then `V` | see `scripts/adopt-733/README.md` | none | none |
| 2 | `zsh scripts/verify-733/steps.zsh preflight`: verifies `TMPDIR` outside Harness, RT `0.16.0 \| 0.14.4`, `git`, `graphtraj --version`, `graphtraj-mcp`; initializes marked isolated directories | Main | none | none |
| 3 | `zsh scripts/verify-733/steps.zsh setup`: one-command `graphtraj setup --yes --init-git --host ... --role ... --backup-repo auto` on isolated empty/unborn directories (initial `main` commit, aligned `dev` worktree, starter `AGENTS.md` + non-overwrite idempotence + `dev` fast-forward, `roles.yml` passing `doctor`, `--backup-repo auto` from `origin`, all 5 host artifacts + root `.gitignore`, symmetric `graphtraj uninstall`) | Main | none | none |
| 4 | `zsh scripts/verify-733/steps.zsh graph`: installed `0.16.0` CLI & real `graphtraj-mcp` stdio atomic batch `task_register`, rejection of flat multi-task top-level budgeted leaves without Summary parent, Option B parallel frontier children inside a Summary, rejection of `task_complete` on unconverged branches, acceptance after convergence & with cancelled branch, and rejection of cross-stage sideways forking behind a completed unconsumed frontier | Main | none | none |
| 5 | `zsh scripts/verify-733/steps.zsh backup`: installed `0.16.0` `graphtraj task backup` (zero-arg default-repo batch sync + single-task `--task-id` cascade) against a controlled local `gh` stand-in: Macro `[GraphTraj] Project Task Graph Overview` (>25 top-level units `Earlier History` folding), Meso Local Summary DAG + Sub-issues + Children Table, Micro collapsed 1-hop neighborhood subgraph, clickable `#N` links, and dual-repo isolation | Main | none | none |
| 6 | `zsh scripts/verify-733/steps.zsh cleanup`, then `zsh scripts/adopt-733/steps.zsh C` after acceptance | Main | none | none |

Each step waits for all its work, prints CHECK/FACT lines and a VERDICT, and last a ready-to-paste next command.
`VERIFY733_H`, `_RT`, `_TMP`, and `_ROOT` are only for Engineer rehearsal; Main leaves them unset.
