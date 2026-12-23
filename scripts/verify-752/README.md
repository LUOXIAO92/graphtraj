# Task 752: graphtraj 0.16.4 | graftling 0.14.7 end-to-end verification

Under test: `<Harness>/.venv-runtime` after `scripts/adopt-752/steps.zsh` upgraded `graphtraj` to `0.16.4` while
retaining `graftling 0.14.7`. Spec: `docs/specs/project-local-manuals-and-one-shot-describe-v0-16-4.md`.

Nothing here writes user home configs (`~/.codex`, `~/.claude`, `~/.gemini`, `~/.pi`, `~/.dsh`, `~/.graphtraj`) or
Harness state. The directories are `/tmp/verify-752-v0164`, `/tmp/verify-752-retire`, `/tmp/verify-752-isolation`,
and evidence in `<Harness>/tmp/752/verify`. Every directory is marked; `cleanup` removes only marked directories and
keeps every `tmp/*/backup`. `v752.py` runs in RT's python with `-I`. No step requires network access or pytest.

## Order

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-752/steps.zsh 00`, `W`, then (user) `I`, then `V` | see `scripts/adopt-752/README.md` | none | none |
| 2 | `zsh scripts/verify-752/steps.zsh preflight`: verifies `TMPDIR` outside Harness, RT `0.16.4 \| 0.14.7`, `git`, `graphtraj --version`, `graphtraj-mcp`, read-only `agy` check; initializes marked isolated directories | Main | none | none |
| 3 | `zsh scripts/verify-752/steps.zsh v0164`: end-to-end `0.16.4` verification in an isolated `/tmp` project — plain `graphtraj setup --yes --init-git` (no `--host`, scrubbed host env) creates 7 `.agents/manuals/` files + `.graphtraj-managed`, single `.agents/skills/graphtraj/SKILL.md`, starter `AGENTS.md` pointers, and `.gitignore`; live `graphtraj-mcp` stdio `tasks` `describe` returns workspace-first `manual_ref` for Main, installed fallback for `GRAPHTRAJ_CLI_CONNECTION` child worktree, and one-shot `input_schema` + `examples` (`schema: true` schema-only; method-only omits schema/examples); `graphtraj-mcp` startup auto-refreshes stale managed manual & `SKILL.md` while preserving user edits, creating nothing in unmanaged dirs and skipping refresh for children; `graphtraj uninstall --yes` symmetrically cleans unmodified managed files while preserving user edits with reminder; and single-pass `O(R)` `cleanup` scan across retired sessions | Main | none | none |
| 4 | `zsh scripts/verify-752/steps.zsh retire678`: undecided-submission `retire` refusal (`undecided-submission`), pre-existing retired-member `decide_result` recovery (`accepted` and `rejected`), and compact `worldline_append` receipt via real `graphtraj-mcp` stdio and CLI with full disk persistence | Main | none | none |
| 5 | `zsh scripts/verify-752/steps.zsh isolation`: Antigravity default-store auth, dual-boundary archiving, `list_models`, `notice_push` member archiving, `finalize.check` archiving & cleanup, `retire` / `sessions clean` cleanup & empty legacy sweep, standby resume fallback, pre-filter wakeup cap (`2`), and 5-Runtime fail-closed `sessions clean` | Main | none | none |
| 6 | `zsh scripts/verify-752/steps.zsh cleanup`, then `zsh scripts/adopt-752/steps.zsh C` after acceptance | Main | none | none |

Each step waits for all its work, prints CHECK/FACT lines and a VERDICT, and last a ready-to-paste next command.
`VERIFY752_H`, `_RT`, `_TMP`, and `_ROOT` are only for Engineer rehearsal; Main leaves them unset.
