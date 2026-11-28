# Task 657: graftling's independent Google Antigravity host

## Change (graftling)

The commit is `5bdcd37a3f5aa65caa691ebea27af26593dc4a0a` on graftling dev `0dad0db9` (v0.11.0 + 654's test fix), branch `agent/657-graftling-antigravity-host`.
- Author and committer: `LUOXIAO92 <89069722+LUOXIAO92@users.noreply.github.com>`. 19 files, +1764/-12. The Windows workflow is not changed; the version number is not changed (release is Task 660).
- `graftling.antigravity` (new): `configuration --project <dir> [--write]` generates `<project>/.agents/plugins/graftling/` (`plugin.json`, `mcp_config.json`, `hooks.json`) and `antigravity-host.json`; `serve --config <file>` is the plugin's MCP server; `python -m graftling.antigravity.hook` is the hook command. Public names `AntigravityCalls`, `verify_hook_caller`, `antigravity_plugin`, `tool_target` (PUBLIC_API 1.3, new 1.8).
- `antigravity` is refused as a child Runtime in `create`, `models`, `AgentControl`, `config.yml` connections and presets, and every host's child `runtimes` / configuration keys.
- `child_environment` removes `ANTIGRAVITY_*`; `CODEX_SHELL_EXCLUDE` ends with `ANTIGRAVITY_*`; the Antigravity host removes them from its own environment at start.
- Docs: PUBLIC_API 1.1, 1.3, 1.8, 2, 3, 3.1; `docs/install/antigravity.md` (with the list of facts taken from Antigravity's documentation and not run); README; CHANGELOG *Unreleased*.
- Tests: `tests/test_antigravity_host_657.py` (33) with the stand-in `tests/antigravity_standin.py`. Nothing starts Antigravity or any of its commands.

The commit is in `graftling-657.bundle` (`0dad0db9..agent/657-…`, sha256 `b7d4fa223f505ff13aa77cabbfa2236296705049637f2a200d15f8a90ae68648`).

## Steps for Main

Run `zsh <Worktree>/scripts/verify-657/steps.zsh <step>`. The script finds the Worktree and the Harness from its own location. No step opens a dialog. No step runs pytest locally; the Windows runner runs the suite.

| step | what it does |
|---|---|
| `00` | Read only. Checks zsh, TMPDIR outside the Harness, gh login (prints the account only), `<Harness>/graftling` origin and dev = `0dad0db9`, the bundle (sha256, verify, head), the commit (parent, noreply identity, exactly the 19 expected files, so `windows.yml` is unchanged, and every test of `newtests-657.txt` defined), and that the local and remote agent branch are each absent, the commit, or its ancestor. Also checks `scripts/verify-632/windows-expected.txt`: present, parses, and identical to GraphTraj dev's. |
| `P` | Outward-facing, under Worldline user-decision `20261129T031926.928553+0900` (standing authority for Tasks 655-659: this Task's own agent branch, graftling's Windows workflow only, no secrets). Fetches only `refs/heads/agent/657-…` from the bundle into `<Harness>/graftling`. Pushes only that branch to `LUOXIAO92/graftling`, fast-forward only, never forced. Dispatches `windows.yml` on it by `workflow_dispatch` (the push trigger does not list this branch; the workflow is not edited). If a dispatch run of the commit already exists, it observes that run instead. It waits in this process for the run to finish, then judges it. dev, main and tags are never pushed. |
| `W [run-id]` | Observes and judges only. |
| `X <run-id>` | Re-runs the failed jobs (`gh run rerun --failed`), only for a transient runner or download fault, never for a test result. Then it waits and judges. Outward-facing under the same decision. |

**The judge.** It is 654's judge, with 654's fixed-test check replaced by this Task's new tests. VERDICT PASS needs all of these:
- the run's head is the commit;
- windows-tests passes, judged by 632's `wincheck.py` against the unchanged `windows-expected.txt` (this Task owns no line in it): every test file of the commit ran, 0 unexpected failures, passes or hangs;
- every test in `newtests-657.txt` is as required in windows-tests' JUnit (`wincheck657.py newtests`): 32 passed, and `test_the_host_refuses_a_tool_call_process_that_skips_the_hooks_own_check` skipped with a `POSIX-only: ` reason (the host reads another process's environment only on macOS and Linux);
- dsh-windows-tests and claude-real-entry succeeded, with every step;
- claude-real-entry's `results.json` has every item PASS on win32 (652's `realentry`).

Each job's evidence comes from the attempt that ran it (653's `evidence653.py`).

**Environment and output.** Every process the steps start gets an allowlist environment, and a guard stops the step if a credential-like or provider-like name gets in (including `GEMINI_`, `GOOGLE_` and `ANTIGRAVITY_` names). Evidence goes to `scripts/verify-657/evidence/`, which is git-ignored. Every step prints its VERDICT and the next command, with real IDs, last.

## Rehearsal (`zsh rehearse.zsh`; outputs in `rehearsal/`, scrubbed of this machine's paths)

- **The judge, offline, through `zsh steps.zsh W 46114515028`** on Main's retained records of 653's run 46114515028, attempt 2 (which passed). A gh stand-in (`gh-standin.zsh`) serves them. The run object (head_sha = this commit, run_attempt 2) and the artifact names carrying this commit are fixtures; jobs, logs, JUnit and real-entry results are Main's records.
  - With attempt 2's real JUnit, which has no 657 test: `VERDICT 657 W: FAIL`. windows-tests fails because `tests/test_antigravity_host_657.py` has no record, and the new tests are 0 of 33 (`W-absent.txt`, `W-absent-newtests.txt`).
  - With attempt 2's real JUnit plus a FIXTURE per-file record and JUnit file for `tests/test_antigravity_host_657.py`, built from `newtests-657.txt` (32 passed, 1 `POSIX-only: ` skip): `VERDICT 657 W: PASS`, 33 of 33 (`W-fixture.txt`, `W-fixture-newtests.txt`).
- **`00` in the Engineer's sandbox:** 16 of 18 checks PASS. The 2 that fail are sandbox limits, not findings: `gh` cannot read its config (`operation not permitted`, printed by gh), and github.com does not resolve for `git ls-remote` (printed by git's HTTPS transport). Main's real 00 covers them (`00.txt`).
- **macOS runs (`rehearsal/local/`)**, each with `env -i HOME USER TERM TMPDIR LANG PATH`, TMPDIR outside the Harness, `-p no:cacheprovider`: the full suite at base `0dad0db9` (1012 passed, 49 skipped) and at the commit (1045 passed, 49 skipped), with identical FAILED/ERROR/SKIPPED lines; the new tests (33 passed); the new tests against the base code (collection error: no `graftling.antigravity`) and the base's behaviour (Antigravity variables reach a child, no `ANTIGRAVITY_*` exclude, an `antigravity` driver accepted); GraphTraj's `tests/test_graphtraj_public_agents_api.py` with this commit installed (51 passed, `test_every_public_name_is_listed_in_the_contract` included).
