# Task 717: production `.venv-runtime` upgrade to graphtraj 0.15.1 | graftling 0.14.3

`steps.zsh` upgrades `<Harness>/.venv-runtime` offline from `graphtraj 0.15.0 | graftling 0.14.2` to
`graphtraj 0.15.1` (built from this Worktree's HEAD) and `graftling 0.14.3` (built from `<Harness>/graftling` tag
`v0.14.3` = `8dc07bde`). The wheels are `graftling-0.14.3-py3-none-any.whl` and `graphtraj-0.15.1-py3-none-any.whl`.

- Backup: `<Harness>/tmp/717/backup` (the venv, diff-verified, plus `tools/` with a copy of this script). It is refused
  if it already exists. `tmp/704/backup` and `tmp/710/backup` must exist; they and every other `tmp/*/backup` are
  listed in 00 and compared in I (which refuses on any change) and V, never written.
- No Claude host refresh. W computes the material `graphtraj claude-host --write` produces from the installed 0.15.0
  and from the candidate for one scratch root and stops if they differ. V checks that every Harness host file is
  unchanged since 00.
- V proves that the production Task graph reads fully through the upgraded runtime: the full view parses, every Task
  id from 00 is present, a sample of Tasks reads in detail, and `doctor` and `runtimes` exit 0.

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-717/steps.zsh 00`, then `W` | Main | none | none |
| 2 | `zsh scripts/adopt-717/steps.zsh I` | the user, or Main under the standing exception, with no host using RT | none | none |
| 3 | `zsh scripts/adopt-717/steps.zsh V`, then `scripts/verify-717` | Main | none | none |
| R | `zsh <Harness>/tmp/717/backup/tools/steps.zsh R` | the user, with no host using RT | none | none |
| C | `zsh scripts/adopt-717/steps.zsh C` after acceptance | Main | none | none |

Every step prints CHECK lines, a VERDICT, and last a ready-to-paste next command. `ADOPT717_*` variables are only for
Engineer rehearsal; Main leaves them unset.
