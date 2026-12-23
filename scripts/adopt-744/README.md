# Task 744: production `.venv-runtime` dual upgrade to graphtraj 0.16.2 | graftling 0.14.6

`steps.zsh` upgrades `<Harness>/.venv-runtime` offline from `graphtraj 0.16.1 | graftling 0.14.4` to
`graphtraj 0.16.2` (built from this Worktree's HEAD) and `graftling 0.14.6` (built from `<Harness>/graftling` at
`v0.14.6`, commit `56b8245afe8a0090183c5a2da8c60b3e7744a73c`), then refreshes the workspace Antigravity plugin
configuration (`--no-sidecar`) and any existing managed workspace entry `SKILL.md`. The built wheels are
`graftling-0.14.6-py3-none-any.whl` and `graphtraj-0.16.2-py3-none-any.whl`.

- Backup: `<Harness>/tmp/744/backup` (the venv, diff-verified, the pre-refresh host/plugin files with a diff-verified
  manifest, and `tools/` holding a copy of this script). Refused if it already exists.
  `tmp/704/backup`, `tmp/710/backup`, `tmp/717/backup`, `tmp/728/backup`, `tmp/733/backup`, `tmp/737/backup` and
  `tmp/742/backup` must exist; they and every other `tmp/*/backup` are listed in `00` and compared in `I` (which
  refuses on any change) and `V`, never written.
- Host/plugin check and refresh: `W` validates both wheels together in a scratch venv (`0.16.2 | 0.14.6`,
  wheel metadata requiring `graftling>=0.14.6,<0.15` and rejecting `0.14.5`, `graftling.cleanup_native_session`,
  `session_cleanup`, `clean_native_sessions`, `undecided-submission`, `MAX_IDENTICAL_PREFILTER_WAKEUPS == 2`,
  `read_retired_alias_mapping`), verifies packaged `share/graphtraj` manuals and entry Skill match the Worktree,
  compares Claude host `adoption_material` (proving every hook/MCP/config file is byte-identical), and verifies
  Antigravity `configuration_material`. `I` backs up and refreshes Antigravity host/plugin files
  (`--write --no-sidecar`) and any managed workspace entry Skill copies, and runs `graphtraj --version`, `pip check`,
  `doctor`, `runtimes` (`--json`), and `sessions clean --dry-run --json`.
- `V` verifies the backup, `graphtraj 0.16.2 | graftling 0.14.6`, wheel-matching `share/graphtraj` files, Antigravity
  `mcp_config.json` and `hooks.json`, unchanged Claude/Codex host files, full production Task graph reads (YAML and
  `--json`), `doctor`, `runtimes` (`--json`), `sessions clean --dry-run --json`, and unchanged older backups.

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-744/steps.zsh 00`, then `W` | Main | none | none |
| 2 | `zsh scripts/adopt-744/steps.zsh I` | the user, or Main under the standing exception, with no host using RT | none | none |
| 3 | `zsh scripts/adopt-744/steps.zsh V`, then `scripts/verify-744` | Main | none | none |
| R | `zsh <Harness>/tmp/744/backup/tools/steps.zsh R` | the user, with no host using RT | none | none |
| C | `zsh scripts/adopt-744/steps.zsh C` after acceptance | Main | none | none |

Every step prints CHECK lines, a VERDICT, and last a ready-to-paste next command. `ADOPT744_*` variables are only for
Engineer rehearsal; Main leaves them unset.
