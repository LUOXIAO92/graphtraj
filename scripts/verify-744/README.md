# Task 744: graphtraj 0.16.2 | graftling 0.14.6 end-to-end verification

Under test: `<Harness>/.venv-runtime` after `scripts/adopt-744/steps.zsh` upgraded `graphtraj` to `0.16.2` and
`graftling` to `0.14.6` and refreshed workspace host/plugin files. Spec:
`docs/specs/retire-undecided-deadlock-and-runtime-session-isolation-v0-16-2.md`.

Nothing here writes user home configs (`~/.codex`, `~/.claude`, `~/.gemini`, `~/.pi`, `~/.dsh`, `~/.graphtraj`) or
Harness state. The directories are `/tmp/verify-744-retire`, `/tmp/verify-744-isolation`, and evidence in
`<Harness>/tmp/744/verify`. Every directory is marked; `cleanup` removes only marked directories and keeps every
`tmp/*/backup`. `v744.py` runs in RT's python with `-I`. No step requires network access or pytest.

## Order

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-744/steps.zsh 00`, `W`, then (user) `I`, then `V` | see `scripts/adopt-744/README.md` | none | none |
| 2 | `zsh scripts/verify-744/steps.zsh preflight`: verifies `TMPDIR` outside Harness, RT `0.16.2 \| 0.14.6`, `git`, `graphtraj --version`, `graphtraj-mcp`, read-only `agy` check; initializes marked isolated directories | Main | none | none |
| 3 | `zsh scripts/verify-744/steps.zsh retire678`: installed `0.16.2` `#678` undecided-submission `retire` refusal (`undecided-submission`), pre-existing retired-member `decide_result` recovery (`accepted` and `rejected`), and compact `worldline_append` receipt via real `graphtraj-mcp` stdio and CLI with full disk persistence | Main | none | none |
| 4 | `zsh scripts/verify-744/steps.zsh isolation`: Antigravity `0.14.6` isolated child creation (`graftling-children`), pre-`0.14.5` `antigravity-cli` standby session `resume` fallback (`session/load` + `UpdateConversation`), and `retire` cleanup (`DeleteConversation` + Session v5 archive preservation) in an isolated subprocess `HOME`; completion-check pre-filter wakeup cap (`2`), suppression, and Worldline-change reset; `graftling.cleanup_native_session` Session v5 archive preservation; `retire_stopped_session` native child cleanup; fail-closed `graphtraj sessions clean --dry-run --json` / `--apply --json` and real `graphtraj-mcp` `session_cleanup` across all 5 runtimes (`antigravity`, `codex`, `claude`, `dsh`, `pi`) protecting Main, active members, and unattributed user conversations | Main | none | none |
| 5 | `zsh scripts/verify-744/steps.zsh cleanup`, then `zsh scripts/adopt-744/steps.zsh C` after acceptance | Main | none | none |

Each step waits for all its work, prints CHECK/FACT lines and a VERDICT, and last a ready-to-paste next command.
`VERIFY744_H`, `_RT`, `_TMP`, and `_ROOT` are only for Engineer rehearsal; Main leaves them unset.
