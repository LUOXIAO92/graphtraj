# Task 748: graphtraj 0.16.3 | graftling 0.14.7 end-to-end verification

Under test: `<Harness>/.venv-runtime` after `scripts/adopt-748/steps.zsh` upgraded `graphtraj` to `0.16.3` and
`graftling` to `0.14.7` and refreshed workspace host/plugin files. Spec:
`docs/specs/fix-684-antigravity-wsl-auth-and-host-archiving-v0-16-3.md`.

Nothing here writes user home configs (`~/.codex`, `~/.claude`, `~/.gemini`, `~/.pi`, `~/.dsh`, `~/.graphtraj`) or
Harness state. The directories are `/tmp/verify-748-retire`, `/tmp/verify-748-isolation`, and evidence in
`<Harness>/tmp/748/verify`. Every directory is marked; `cleanup` removes only marked directories and keeps every
`tmp/*/backup`. `v748.py` runs in RT's python with `-I`. No step requires network access or pytest.

## Order

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-748/steps.zsh 00`, `W`, then (user) `I`, then `V` | see `scripts/adopt-748/README.md` | none | none |
| 2 | `zsh scripts/verify-748/steps.zsh preflight`: verifies `TMPDIR` outside Harness, RT `0.16.3 \| 0.14.7`, `git`, `graphtraj --version`, `graphtraj-mcp`, read-only `agy` check; initializes marked isolated directories | Main | none | none |
| 3 | `zsh scripts/verify-748/steps.zsh retire678`: installed `0.16.3` `#678` undecided-submission `retire` refusal (`undecided-submission`), pre-existing retired-member `decide_result` recovery (`accepted` and `rejected`), and compact `worldline_append` receipt via real `graphtraj-mcp` stdio and CLI with full disk persistence | Main | none | none |
| 4 | `zsh scripts/verify-748/steps.zsh isolation`: Linux/WSL2-faithful Antigravity default-store-only auth simulation (auth exists only in `~/.gemini/antigravity-cli/`; any custom `--app-data-dir` fails `session/new` with `Authentication required`) verifying `create` + `resume` dual-boundary `UpdateConversation(archived=True)`, `list_models` without auth failure + immediate ephemeral cleanup, `notice_push` auto-archiving out-of-process Runner `swarm` members while excluding Main, `finalize.check` immediate archiving + exit cleanup (`DeleteConversation`, `agy conversations clean --yes`, `brain/<child>` removal) preserving `checks/` and Main, `retire` / `sessions clean --apply` `DeleteConversation` + empty legacy `graftling-children` sweep, and `0.14.5`/`0.14.6` `graftling-children` standby resume fallback; plus completion-check pre-filter wakeup cap (`2`) & Worldline-change reset, `cleanup_native_session` Session v5 archive preservation, and fail-closed `graphtraj sessions clean` / MCP `session_cleanup` across all 5 runtimes (`antigravity`, `codex`, `claude`, `dsh`, `pi`) | Main | none | none |
| 5 | `zsh scripts/verify-748/steps.zsh cleanup`, then `zsh scripts/adopt-748/steps.zsh C` after acceptance | Main | none | none |

Each step waits for all its work, prints CHECK/FACT lines and a VERDICT, and last a ready-to-paste next command.
`VERIFY748_H`, `_RT`, `_TMP`, and `_ROOT` are only for Engineer rehearsal; Main leaves them unset.
