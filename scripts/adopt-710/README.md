# Task 710: production `.venv-runtime` upgrade to graphtraj 0.15.0 | graftling 0.14.2

`steps.zsh` upgrades `<Harness>/.venv-runtime` offline from `graphtraj 0.14.1 | graftling 0.14.1` to
`graphtraj 0.15.0` (built from this Worktree's HEAD) and `graftling 0.14.2` (built from `<Harness>/graftling` tag
`v0.14.2` = `b8991433`). The two packages have different versions: `graftling-0.14.2-py3-none-any.whl` and
`graphtraj-0.15.0-py3-none-any.whl`.

- Backup: `<Harness>/tmp/710/backup` (the venv, diff-verified, plus `tools/` with a copy of this script). It is refused
  if it already exists. Other `tmp/*/backup` directories, including `tmp/704/backup`, are listed in 00 and V and
  compared, never written.
- No Claude host refresh. The material `graphtraj claude-host --write` produces is byte-identical between the
  installed 0.14.1 and this HEAD with graftling 0.14.2. W proves this from both packages before anything is installed
  and stops if they differ. V checks that every Harness host file is unchanged since 00.
- V proves that the production Task graph reads fully through the upgraded runtime: the full view parses, every Task
  id from 00 is present, the details of a sample of historical Tasks stored without `dependency_artifacts` read, and
  `doctor` and `runtimes` exit 0. The first read rebuilds the light index at its new schema, as designed.

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-710/steps.zsh 00`, then `W` | Main | none | none |
| 2 | `zsh scripts/adopt-710/steps.zsh I` | the user, or Main under the standing exception, with no host using RT | none | none |
| 3 | `zsh scripts/adopt-710/steps.zsh V`, then `scripts/verify-710` | Main | none | none |
| R | `zsh <Harness>/tmp/710/backup/tools/steps.zsh R` | the user, with no host using RT | none | none |
| C | `zsh scripts/adopt-710/steps.zsh C` after acceptance | Main | none | none |

Every step prints CHECK lines, a VERDICT, and last a ready-to-paste next command. `ADOPT710_*` variables are only for
Engineer rehearsal; Main leaves them unset.
