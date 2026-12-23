# Task 742: graphtraj 0.16.2 | graftling 0.14.5 end-to-end verification

Under test: `<Harness>/.venv-runtime` after `scripts/adopt-742/steps.zsh` upgraded `graphtraj` to `0.16.2` and
`graftling` to `0.14.5` and refreshed workspace host/plugin files. Spec:
`docs/specs/retire-undecided-deadlock-and-runtime-session-isolation-v0-16-2.md`.

Nothing here writes user home configs (`~/.codex`, `~/.claude`, `~/.gemini`, `~/.pi`, `~/.dsh`, `~/.graphtraj`) or
Harness state. The directories are `/tmp/verify-742-retire`, `/tmp/verify-742-isolation`, and evidence in
`<Harness>/tmp/742/verify`. Every directory is marked; `cleanup` removes only marked directories and keeps every
`tmp/*/backup`. `v742.py` runs in RT's python with `-I`. No step requires network access or pytest.

## Order

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-742/steps.zsh 00`, `W`, then (user) `I`, then `V` | see `scripts/adopt-742/README.md` | none | none |
| 2 | `zsh scripts/verify-742/steps.zsh preflight`: verifies `TMPDIR` outside Harness, RT `0.16.2 \| 0.14.5`, `git`, `graphtraj --version`, `graphtraj-mcp`, read-only `agy` check; initializes marked isolated directories | Main | none | none |
| 3 | `zsh scripts/verify-742/steps.zsh retire678`: installed `0.16.2` `#678` undecided-submission `retire` refusal (`undecided-submission`), pre-existing retired-member `decide_result` recovery (`accepted` and `rejected`), and compact `worldline_append` receipt via real `graphtraj-mcp` stdio and CLI with full disk persistence | Main | none | none |
| 4 | `zsh scripts/verify-742/steps.zsh isolation`: completion-check pre-filter wakeup cap (`2`), suppression, and Worldline-change reset; `graftling.cleanup_native_session` Session v5 archive preservation; `retire_stopped_session` native child cleanup; fail-closed `graphtraj sessions clean --dry-run --json` / `--apply --json` and real `graphtraj-mcp` `session_cleanup` across all 5 runtimes (`antigravity`, `codex`, `claude`, `dsh`, `pi`) protecting Main, active members, and unattributed user conversations | Main | none | none |
| 5 | `zsh scripts/verify-742/steps.zsh cleanup`, then `zsh scripts/adopt-742/steps.zsh C` after acceptance | Main | none | none |

Each step waits for all its work, prints CHECK/FACT lines and a VERDICT, and last a ready-to-paste next command.
`VERIFY742_H`, `_RT`, `_TMP`, and `_ROOT` are only for Engineer rehearsal; Main leaves them unset.
