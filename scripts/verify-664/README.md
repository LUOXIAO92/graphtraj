# Task 664: graftling documentation restructure bundle

`graftling-664.bundle` carries the graftling branch `agent/664-graftling-docs-restructure`
for integration into graftling `dev`.

| Item | Value |
| --- | --- |
| Base commit (graftling `dev`) | `84795a34af07b1ea62972cda3676b41b48bb5e48` (`graftling 0.12.0 (660)`) |
| Head commit | `758667c317d5e2446fa2e14873f45874a0602bba` |
| Branch in the bundle | `refs/heads/agent/664-graftling-docs-restructure` |
| Bundle sha256 | `28589290bc14d7c20a820a3bb8ef380cf54eead3aa090e5a5a84431ffd592ed2` |
| Commit identity | author and committer `LUOXIAO92 <89069722+LUOXIAO92@users.noreply.github.com>` |

Commits (base..head):

```text
758667c Docs: short README, topic guides, no internal history
```

Files changed: `README.md`, `docs/install/{antigravity,claude-code,codex,dsh,pi}.md`;
added `AGENTS.md`, `docs/configuration.md`, `docs/windows.md`,
`docs/status-and-limits.md`. No Python/JS code, `pyproject.toml`, `PUBLIC_API.md`,
`CHANGELOG.md` or version change.

## Integrate

Run in the graftling integration checkout, on `dev` at the base commit. `GRAPHTRAJ`
is the GraphTraj checkout that holds this directory.

```sh
git bundle verify "$GRAPHTRAJ/scripts/verify-664/graftling-664.bundle"
git fetch "$GRAPHTRAJ/scripts/verify-664/graftling-664.bundle" \
  agent/664-graftling-docs-restructure:agent/664-graftling-docs-restructure
git rev-parse agent/664-graftling-docs-restructure   # 758667c317d5e2446fa2e14873f45874a0602bba
git merge --ff-only agent/664-graftling-docs-restructure
git push origin dev agent/664-graftling-docs-restructure
```

The development checks and their results are in the Task's `validation.md` report.
