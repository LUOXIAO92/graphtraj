# Task 728: production `.venv-runtime` upgrade to graphtraj 0.15.2 | graftling 0.14.4

`steps.zsh` upgrades `<Harness>/.venv-runtime` offline from `graphtraj 0.15.1 | graftling 0.14.3` to
`graphtraj 0.15.2` (built from this Worktree's HEAD) and `graftling 0.14.4` (built from `<Harness>/graftling` tag
`v0.14.4` = `c99be66f`), then refreshes the workspace Antigravity plugin configuration (`--no-sidecar`). The wheels
are `graftling-0.14.4-py3-none-any.whl` and `graphtraj-0.15.2-py3-none-any.whl`.

- Backup: `<Harness>/tmp/728/backup` (the venv, diff-verified, the pre-refresh Antigravity host/plugin files with a
  diff-verified manifest, and `tools/` holding a copy of this script). It is refused if it already exists.
  `tmp/704/backup`, `tmp/710/backup` and `tmp/717/backup` must exist; they and every other `tmp/*/backup` are listed in
  `00` and compared in `I` (which refuses on any change) and `V`, never written.
- Antigravity workspace plugin refresh only. `W` proves the Claude host material is identical to RT's (no Claude host
  refresh) and verifies the candidate Antigravity `configuration_material` sets both normalized `env.PATH` in
  `mcp_config.json` and `PreToolUse` `timeout: 60` in `hooks.json`. `I` backs up every file
  `antigravity.host configuration --project <Harness> --no-sidecar` writes, then runs it with `--write --no-sidecar`.
  `V` checks the refreshed `.agents/plugins/graphtraj/mcp_config.json` and `hooks.json`, and proves every other Harness
  host file is unchanged since `00`.
- `V` proves that the production Task graph reads fully through the upgraded runtime: the full view parses, every Task
  id from `00` is present, a sample of Tasks reads in detail, and `doctor` and `runtimes` exit 0.

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-728/steps.zsh 00`, then `W` | Main | none | none |
| 2 | `zsh scripts/adopt-728/steps.zsh I` | the user, or Main under the standing exception, with no host using RT | none | none |
| 3 | `zsh scripts/adopt-728/steps.zsh V`, then `scripts/verify-728` | Main | none | none |
| R | `zsh <Harness>/tmp/728/backup/tools/steps.zsh R` | the user, with no host using RT | none | none |
| C | `zsh scripts/adopt-728/steps.zsh C` after acceptance | Main | none | none |

Every step prints CHECK lines, a VERDICT, and last a ready-to-paste next command. `ADOPT728_*` variables are only for
Engineer rehearsal; Main leaves them unset.
