# Task 752: production `.venv-runtime` upgrade to graphtraj 0.16.4 | graftling 0.14.7

`steps.zsh` upgrades `<Harness>/.venv-runtime` offline from `graphtraj 0.16.3 | graftling 0.14.7` to
`graphtraj 0.16.4` (built from this Worktree's HEAD) while keeping `graftling 0.14.7` intact, and syncs any
existing regular workspace entry `SKILL.md` / opted-in managed `.agents/manuals/`. The built wheel is
`graphtraj-0.16.4-py3-none-any.whl`.

- Backup: `<Harness>/tmp/752/backup` (the venv, diff-verified, any pre-refresh workspace entry Skill / managed
  manuals with a diff-verified manifest, and `tools/` holding a copy of this script). Refused if it already exists.
  All 9 older backups (`tmp/704/backup`, `tmp/710/backup`, `tmp/717/backup`, `tmp/728/backup`, `tmp/733/backup`,
  `tmp/737/backup`, `tmp/742/backup`, `tmp/744/backup`, and `tmp/748/backup`) must exist; they and every other
  `tmp/*/backup` are listed in `00` and compared in `I` (which refuses on any change) and `V`, never written.
- Wheel & host checks: `W` validates `graphtraj-0.16.4-py3-none-any.whl` in a scratch venv seeded from RT's
  packages (`0.16.4 | 0.14.7`, wheel metadata requiring `graftling>=0.14.7,<0.15` and rejecting `0.14.6` and `0.15.0`,
  `pip check`, packaged entry Skill and all 7 manuals matching the Worktree, `refresh_managed_project_materials`,
  `sync_agents_manuals`, `DEFAULT_SETUP_GITIGNORE_RULES`, one-shot `describe` returning `input_schema` + `examples` +
  `manual_ref`, and `one_retained_scan`), compares Claude `adoption_material` (non-skill hook/MCP/config files
  byte-identical; entry Skill matches Worktree `SKILL.md`), and verifies Antigravity `configuration_material` is
  byte-identical.
- `I` backs up RT, installs `graphtraj-0.16.4-py3-none-any.whl --force-reinstall --no-deps --no-index`, backs up and
  syncs existing regular workspace entry Skill copies / opted-in managed manuals if present, and runs
  `graphtraj --version`, `pip check`, `doctor`, `runtimes` (`--json`), and `sessions clean --dry-run --json`.
- `V` verifies the backup, `graphtraj 0.16.4 | graftling 0.14.7`, wheel-matching `share/graphtraj` files, non-refreshed
  host configs unchanged since `00`, full production Task graph reads (`--view full` + `--json` + sample details),
  CLI checks, and all 9 older backups unchanged since `00`.

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-752/steps.zsh 00`, then `W` | Main | none | none |
| 2 | `zsh scripts/adopt-752/steps.zsh I` | the user, or Main under the standing exception, with no host using RT | none | none |
| 3 | `zsh scripts/adopt-752/steps.zsh V`, then `scripts/verify-752` | Main | none | none |
| R | `zsh <Harness>/tmp/752/backup/tools/steps.zsh R` | the user, with no host using RT | none | none |
| C | `zsh scripts/adopt-752/steps.zsh C` after acceptance | Main | none | none |

Every step prints CHECK lines, a VERDICT, and last a ready-to-paste next command. `ADOPT752_*` variables are only for
Engineer rehearsal; Main leaves them unset.
