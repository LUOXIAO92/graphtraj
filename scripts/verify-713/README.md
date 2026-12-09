# Task 713 real-host `npm test`

Inside an Agent Session, the installed `graphtraj-tool` refuses the temporary fixture projects that
`desktop/tests/projects.test.cjs` and `desktop/tests/settings.test.cjs` create. Main therefore runs the full desktop
`npm test` outside any Agent Session:

```
zsh <Worktree>/scripts/verify-713/steps.zsh preflight   # read-only, about 2 s
zsh <Worktree>/scripts/verify-713/steps.zsh T           # npm test of exactly HEAD:desktop, bounded at 900 s
zsh <Worktree>/scripts/verify-713/steps.zsh clean       # optional: removes only the marked work directory
```

- `T` exports `HEAD:desktop` with `git archive` to `${TMPDIR:-/tmp}/graphtraj-713-<short sha>`, outside the Harness,
  and marks that directory. It links the Worktree's pre-staged `desktop/node_modules`; it never installs anything.
- npm runs in a clean environment: `HOME USER PATH TERM TMPDIR LANG`, plus
  `GRAPHTRAJ_TOOL=<Harness>/.venv-runtime/bin/graphtraj-tool`, with npm's update, audit and fund checks off and
  offline mode on. There is no dialog, no login and no network.
- The full console is saved to `npm-test.log` in the work directory. The step prints the exit code, node's
  tests/pass/fail/skipped counts and the failing test names. VERDICT PASS requires npm exit 0 and fail = 0.
- `VERIFY713_KEEP_ENV=1` is for Engineer rehearsal only; Main leaves it unset.
