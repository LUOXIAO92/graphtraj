# Task 666: documentation prose polish and contract check

`graftling-666.bundle` carries the graftling branch `agent/666-graftling-docs-polish`
for integration into graftling `dev`. The GraphTraj side is this branch,
`agent/666-docs-prose-polish-and-verify`, for integration into GraphTraj `dev`.

| Item | graftling | GraphTraj |
| --- | --- | --- |
| Base commit (`dev`) | `758667c317d5e2446fa2e14873f45874a0602bba` | `01e5072ddb67af07babd85931e0196e877bf9969` |
| Head commit of the polished docs | `91f87a61e31320c05b40206027c94ff628348ad5` | `303ef370` (this directory is committed on top of it) |
| Branch | `refs/heads/agent/666-graftling-docs-polish` (in the bundle) | `agent/666-docs-prose-polish-and-verify` |
| Bundle sha256 | `d56404c6a7de7c690a14e98ddb209edcfa5569e502386d9e3d57325caf10e9d4` | — |
| Commit identity | `LUOXIAO92 <89069722+LUOXIAO92@users.noreply.github.com>` (author and committer) | same |

graftling commits (base..head):

```text
91f87a6 Docs: keep the tested "child that answers one word" example wording
021ab1d Docs: restore original meaning in six polished sentences
d256a88 Docs: polish user-facing prose without changing technical contracts
```

GraphTraj commits (base..head):

```text
(next)   666: graftling verification bundle and integration notes
303ef370 666: restore tested README sentence and original meaning in polished docs
cfaf57a8 666: update AGENTS.md doc structure and polish user-facing prose
```

Files changed. graftling: `README.md`, `docs/{configuration,windows,status-and-limits}.md`,
`docs/install/{antigravity,claude-code,codex,dsh,pi}.md`. GraphTraj: `AGENTS.md`,
`README.md`, `desktop/README.md`, `guides/hosts/{README,antigravity,claude-code,codex,dsh,pi}.md`,
`guides/runtimes.md`, `manuals/setup-project/guide.md`,
`manuals/task-delivery/references/command-inputs.md`, and this directory. No code,
`pyproject.toml`, `PUBLIC_API.md`, `CHANGELOG.md` or version changes.

## What was checked

- Heading text and fenced code blocks: extracted from every changed Markdown file at
  base and head and compared. They are identical in both repositories. This covers the
  code blocks in graftling `docs/install/codex.md` `## Minimal configuration`,
  `## Run it` and `## See that it worked`.
- Inline code spans, link targets and numbers were compared the same way. Every
  difference is formatting: a bare word now in backticks, or punctuation next to a
  version number. The only new link is a same-file `#children-on-other-runtimes`
  link in graftling `docs/install/dsh.md`.
- The prose changes were read for meaning. Twelve sentences whose meaning had shifted
  were restored to the original meaning: six in graftling and six in GraphTraj. Two sentences that tests compare word for
  word were restored to the original text: the plugin `longDescription` sentence in
  GraphTraj `README.md`, and "child that answers one word" in graftling's Claude Code,
  DSH and Pi notes.
- Links: every relative link and `#heading` anchor in both repositories' user
  documents resolves under GitHub heading-slug rules: 140 links in graftling and 75 in
  GraphTraj. The 75 include 17 GraphTraj → graftling links, resolved against the
  polished graftling tree.
- No internal Task numbers, acceptance checklists or stale release-state wording in
  user documents (`CHANGELOG.md` and `PUBLIC_API.md` excluded).
- graftling: full suite `1052 passed, 49 skipped`. The wheel built at base and at head
  contains the same 117 files.
- GraphTraj, against a wheel built from the graftling head: `tests/test_tool_name_592.py`,
  `tests/test_codex_parent_uses_agents.py`, `tests/test_graphtraj_public_agents_api.py`
  and `tests/test_plugin_packaging.py` give `72 passed`. `python -m compileall -q src tests`
  and `git diff --check` are clean.

Commands, environment and full results are in the Task's `validation.md` report.

## Integrate

graftling: run in the graftling integration checkout, on `dev` at the base commit.
`GRAPHTRAJ` is the GraphTraj checkout that holds this directory.

```sh
git bundle verify "$GRAPHTRAJ/scripts/verify-666/graftling-666.bundle"
git fetch "$GRAPHTRAJ/scripts/verify-666/graftling-666.bundle" \
  agent/666-graftling-docs-polish:agent/666-graftling-docs-polish
git rev-parse agent/666-graftling-docs-polish   # 91f87a61e31320c05b40206027c94ff628348ad5
git merge --ff-only agent/666-graftling-docs-polish
git push origin dev agent/666-graftling-docs-polish
```

GraphTraj: run in the GraphTraj integration checkout, on `dev` at the base commit.

```sh
git merge --ff-only agent/666-docs-prose-polish-and-verify
git push origin dev agent/666-docs-prose-polish-and-verify
```
