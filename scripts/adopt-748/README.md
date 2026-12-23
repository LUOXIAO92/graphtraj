# Task 748: production `.venv-runtime` dual upgrade to graphtraj 0.16.3 | graftling 0.14.7

`steps.zsh` upgrades `<Harness>/.venv-runtime` offline from `graphtraj 0.16.2 | graftling 0.14.6` to
`graphtraj 0.16.3` (built from this Worktree's HEAD) and `graftling 0.14.7` (built from `<Harness>/graftling` at
`v0.14.7`, commit `cd834459c012f9e193cee4f393692a1f2b51acf2`), then refreshes the workspace Antigravity plugin
configuration (`--no-sidecar`) and any existing managed workspace entry `SKILL.md`. The built wheels are
`graftling-0.14.7-py3-none-any.whl` and `graphtraj-0.16.3-py3-none-any.whl`.

- Backup: `<Harness>/tmp/748/backup` (the venv, diff-verified, the pre-refresh host/plugin files with a diff-verified
  manifest, and `tools/` holding a copy of this script). Refused if it already exists.
  `tmp/704/backup`, `tmp/710/backup`, `tmp/717/backup`, `tmp/728/backup`, `tmp/733/backup`, `tmp/737/backup`,
  `tmp/742/backup` and `tmp/744/backup` must exist; they and every other `tmp/*/backup` are listed in `00` and
  compared in `I` (which refuses on any change) and `V`, never written.
- Host/plugin check and refresh: `W` validates both wheels together in a scratch venv (`0.16.3 | 0.14.7`,
  wheel metadata requiring `graftling>=0.14.7,<0.15` and rejecting `0.14.6` and `0.15.0`,
  `graftling.antigravity.archive_conversation`, `graftling.antigravity.delete_conversation`,
  `graftling.cleanup_native_session(..., conversation_endpoint=...)`,
  `graphtraj.runtimes.antigravity.host.active_conversation_service`, plus retained `0.16.2` symbols
  `session_cleanup`, `clean_native_sessions`, `undecided-submission`, `MAX_IDENTICAL_PREFILTER_WAKEUPS == 2`,
  `read_retired_alias_mapping`), verifies packaged `share/graphtraj` manuals and entry Skill match the Worktree,
  compares Claude host `adoption_material` (proving every hook/MCP/config file is byte-identical), and verifies
  Antigravity `configuration_material`. `I` backs up and refreshes Antigravity host/plugin files
  (`--write --no-sidecar`) and any managed workspace entry Skill copies, and runs `graphtraj --version`, `pip check`,
  `doctor`, `runtimes` (`--json`), and `sessions clean --dry-run --json`.
- `V` verifies the backup, `graphtraj 0.16.3 | graftling 0.14.7`, wheel-matching `share/graphtraj` files, Antigravity
  `mcp_config.json` and `hooks.json`, unchanged Claude/Codex host files, full production Task graph reads (YAML and
  `--json`), `doctor`, `runtimes` (`--json`), `sessions clean --dry-run --json`, and unchanged older backups.

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-748/steps.zsh 00`, then `W` | Main | none | none |
| 2 | `zsh scripts/adopt-748/steps.zsh I` | the user, or Main under the standing exception, with no host using RT | none | none |
| 3 | `zsh scripts/adopt-748/steps.zsh V`, then `scripts/verify-748` | Main | none | none |
| R | `zsh <Harness>/tmp/748/backup/tools/steps.zsh R` | the user, with no host using RT | none | none |
| C | `zsh scripts/adopt-748/steps.zsh C` after acceptance | Main | none | none |

Every step prints CHECK lines, a VERDICT, and last a ready-to-paste next command. `ADOPT748_*` variables are only for
Engineer rehearsal; Main leaves them unset.
