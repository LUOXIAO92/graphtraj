# Task 733: production `.venv-runtime` upgrade to graphtraj 0.16.0 | graftling 0.14.4

`steps.zsh` upgrades `<Harness>/.venv-runtime` offline from `graphtraj 0.15.2 | graftling 0.14.4` to
`graphtraj 0.16.0` (built from this Worktree's HEAD) while keeping `graftling 0.14.4` intact, then refreshes the
workspace Antigravity plugin configuration (`--no-sidecar`). The built wheel is `graphtraj-0.16.0-py3-none-any.whl`.

- Backup: `<Harness>/tmp/733/backup` (the venv, diff-verified, the pre-refresh Antigravity host/plugin files with a
  diff-verified manifest, and `tools/` holding a copy of this script). It is refused if it already exists.
  `tmp/704/backup`, `tmp/710/backup`, `tmp/717/backup` and `tmp/728/backup` must exist; they and every other
  `tmp/*/backup` are listed in `00` and compared in `I` (which refuses on any change) and `V`, never written.
- Antigravity workspace plugin refresh only. `W` proves the Claude host material is identical to RT's (no Claude host
  refresh), verifies `0.16.0` public symbols and MCP schemas (`project_setup`, `task_register`, `task_backup`), verifies
  packaged `share/graphtraj` manuals and entry Skill match the Worktree, and verifies Antigravity
  `configuration_material`. `I` backs up every file `antigravity.host configuration --project <Harness> --no-sidecar`
  writes, installs `graphtraj-0.16.0-py3-none-any.whl`, then runs `configuration --write --no-sidecar`. `V` checks the
  refreshed `.agents/plugins/graphtraj/mcp_config.json` and `hooks.json`, and proves every other Harness host file is
  unchanged since `00`.
- `V` proves that the production Task graph reads fully through the upgraded runtime: the full view parses, every Task
  id from `00` is present, a sample of Tasks reads in detail, and `doctor` and `runtimes` exit 0.

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-733/steps.zsh 00`, then `W` | Main | none | none |
| 2 | `zsh scripts/adopt-733/steps.zsh I` | the user, or Main under the standing exception, with no host using RT | none | none |
| 3 | `zsh scripts/adopt-733/steps.zsh V`, then `scripts/verify-733` | Main | none | none |
| R | `zsh <Harness>/tmp/733/backup/tools/steps.zsh R` | the user, with no host using RT | none | none |
| C | `zsh scripts/adopt-733/steps.zsh C` after acceptance | Main | none | none |

Every step prints CHECK lines, a VERDICT, and last a ready-to-paste next command. `ADOPT733_*` variables are only for
Engineer rehearsal; Main leaves them unset.
