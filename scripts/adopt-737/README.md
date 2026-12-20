# Task 737: production `.venv-runtime` upgrade to graphtraj 0.16.1 | graftling 0.14.4

`steps.zsh` upgrades `<Harness>/.venv-runtime` offline from `graphtraj 0.16.0 | graftling 0.14.4` to
`graphtraj 0.16.1` (built from this Worktree's HEAD) while keeping `graftling 0.14.4` intact, then refreshes the
changed workspace host/plugin files (Antigravity plugin configuration with `--no-sidecar`, plus any existing managed
workspace entry `SKILL.md` updated in `0.16.1`). The built wheel is `graphtraj-0.16.1-py3-none-any.whl`.

- Backup: `<Harness>/tmp/737/backup` (the venv, diff-verified, the pre-refresh host/plugin files with a diff-verified
  manifest, and `tools/` holding a copy of this script). It is refused if it already exists.
  `tmp/704/backup`, `tmp/710/backup`, `tmp/717/backup`, `tmp/728/backup` and `tmp/733/backup` must exist; they and
  every other `tmp/*/backup` are listed in `00` and compared in `I` (which refuses on any change) and `V`, never
  written.
- Host/plugin check and refresh: `W` verifies `0.16.1` public symbols and MCP schemas (`task_extend_budget`,
  `task_graph` `export_file`, `ProjectConfiguration.require_budget_approval`, `export_revision_document`,
  `REVIEWED_OPERATIONS`, `REVIEW_TEXT['en'/'zh']['task_extend_budget']`), verifies packaged `share/graphtraj` manuals
  and entry Skill match the Worktree, compares Claude host `adoption_material` between `0.16.0` and `0.16.1` (proving
  every Claude hook/MCP/config file is byte-identical and only `.claude/skills/graphtraj/SKILL.md` +
  `.graphtraj-managed` changed to match the updated entry Skill), and verifies Antigravity `configuration_material`.
  `I` backs up every file refreshed by `antigravity.host configuration --project <Harness> --no-sidecar` plus any
  existing regular workspace entry Skill file (`.agents/skills/graphtraj/SKILL.md` and/or managed
  `.claude/skills/graphtraj/`), installs `graphtraj-0.16.1-py3-none-any.whl`, runs `configuration --write
  --no-sidecar`, and updates existing workspace entry Skill copies so they match the installed `0.16.1` entry Skill
  without breaking symlinks or touching non-entry Claude/Codex host files.
- `V` verifies the backup, `graphtraj 0.16.1 | graftling 0.14.4`, wheel-matching `share/graphtraj` files, Antigravity
  `mcp_config.json` and `hooks.json`, updated workspace entry Skill (when present), unchanged Claude/Codex host files,
  full production Task graph reads (YAML and `--json`), `doctor`, `runtimes` (`--json`), and unchanged older backups.

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-737/steps.zsh 00`, then `W` | Main | none | none |
| 2 | `zsh scripts/adopt-737/steps.zsh I` | the user, or Main under the standing exception, with no host using RT | none | none |
| 3 | `zsh scripts/adopt-737/steps.zsh V`, then `scripts/verify-737` | Main | none | none |
| R | `zsh <Harness>/tmp/737/backup/tools/steps.zsh R` | the user, with no host using RT | none | none |
| C | `zsh scripts/adopt-737/steps.zsh C` after acceptance | Main | none | none |

Every step prints CHECK lines, a VERDICT, and last a ready-to-paste next command. `ADOPT737_*` variables are only for
Engineer rehearsal; Main leaves them unset.
