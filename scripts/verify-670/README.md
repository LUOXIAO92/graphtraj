# Task 670: Antigravity host pushes notices into its idle served conversation

`graftling-670.bundle` carries the graftling branch
`agent/670-graftling-antigravity-notice-push` for integration into graftling `dev`. The
GraphTraj side is only this directory, on the GraphTraj branch of the same name.

| Item | graftling |
| --- | --- |
| Base commit (`dev`) | `91f87a61e31320c05b40206027c94ff628348ad5` |
| Head commit | `8a56ba1d4f7a8f17d3fbd3f14e6f523660814736` |
| Branch | `refs/heads/agent/670-graftling-antigravity-notice-push` (in the bundle) |
| Bundle sha256 | `1083bac392b2c5ce6fc299978b2848c82fea1c25a872630b97d6ba42aa08edc9` |
| Commit identity | `LUOXIAO92 <89069722+LUOXIAO92@users.noreply.github.com>` (author and committer) |

graftling commits (base..head):

```text
8a56ba1 Antigravity notice push: any failure after the claim requeues and the push lives on (670 r2)
eef40a7 Antigravity host: push notices into the idle served conversation with agentapi send-message (670)
```

Files changed: `src/graftling/antigravity/{__init__,host}.py`, new
`src/graftling/antigravity/push.py`, new `tests/agentapi_standin.py` and
`tests/test_antigravity_notice_push_670.py`, `PUBLIC_API.md` (sections 1.2, 1.3, 1.8),
`CHANGELOG.md` (`## Unreleased`; version unchanged at 0.12.0),
`docs/install/antigravity.md`, `README.md`, `docs/status-and-limits.md`. No
`pyproject.toml` change.

## What changed

- `serve` keeps every `ANTIGRAVITY_*` variable and `PATH` it started with in an
  `AgentapiEnvironment` (its `repr` names them without values), then strips
  `ANTIGRAVITY_*` from `os.environ` as before.
- `NoticePush` runs `agentapi send-message <served conversationId> <content>` once per
  attempt, only while `AntigravityCalls.idle()`: a conversation is served, its turn ended
  (`Stop`), and none of its calls is prepared or running. All pending notices' `text`
  values go in one message. Exit code 0 settles them `delivered`; a missing `agentapi`, a
  30 s timeout or a non-zero exit requeues them in order and writes one `host.log` line
  without values. Any other exception after the claim (a NUL in the text, a raising
  `settle`) takes the same path, a raising `requeue` is logged, and the push thread keeps
  serving. A queued notice and the served `Stop` trigger attempts; nothing is retried by
  itself; the push is closed before `stop_owned` at shutdown, so no new attempt starts
  (one already sending finishes). On Windows a `.bat`/`.cmd` `agentapi` counts as not
  found.
- Public additions for Task 671 (GraphTraj's host): `graftling.antigravity.AgentapiEnvironment`,
  `graftling.antigravity.NoticePush(calls, agentapi, claim, settle, requeue, *, title=None,
  timeout=30.0)`, and on `AntigravityCalls`: `turn_open`, `turn_changes`, `idle()`, `push`
  (PUBLIC_API 1.8). GraphTraj supplies `claim` (`claim_main_notices(runner, session,
  'antigravity')`), `requeue` (`requeue_notices(runner, 'antigravity', session, ids)`),
  a `settle`, and pokes the push when it queues a notice for the served conversation.

## What was checked

All in the graftling clone, with a dedicated venv (graftling editable; no real `agy` or
`agentapi` anywhere):

- New tests `tests/test_antigravity_notice_push_670.py`: `18 passed`, five repeated runs
  all `18 passed`. They cover the idle push of a `completed`, `failed` or `interrupted` end
  (the core's end outcomes; `timed_out` is only a `wait` flag) to the exact served id,
  with its `notice_text`, settlement and no repeated `main_notices`; a native request
  (`request_notices`) pushed while idle, settled and not repeated; notice text with a NUL
  requeued, carried once by the next `main_notices`, and a later push working; a raising
  `settle` (requeued) or `requeue` (logged), each followed by a working push; two notices merged into one send after `Stop`; `wait` taking
  the end with no send; no send while unbound, for a refused native-subagent
  conversation, or after close; `agentapi` missing / exit 3 / timeout, each requeued and
  then carried once by the next result's `main_notices`; the real `serve` process under
  the stand-in Antigravity, where the stand-in `agentapi` receives exactly the start
  `ANTIGRAVITY_*` values, a managed child's inherited environment has no `ANTIGRAVITY_*`
  name, `host.log` holds no token text, and a child interrupted at shutdown is not pushed;
  `repr` hiding values; the two names in `__all__` and the `PUBLIC_API.md` table.
- Against the base source (exported from `91f87a6`, in its own venv), the new test module
  fails at import (`ImportError: cannot import name 'AgentapiEnvironment'`). Against the
  first commit `eef40a7`, the NUL and raising-`settle`/`requeue` tests fail (the push
  thread died, so the failure line never came).
- Full suite at the head: `1070 passed, 49 skipped`. Windows-compat modules
  (`tests/test_dsh_windows_649.py`, `tests/test_pi_windows_648.py`) pass when the
  interpreter is called by its absolute path.
- `python -m compileall -q src tests` and `git diff --check` are clean.
- Wheel file list: built from `git archive` of base and head; head adds only
  `graftling/antigravity/push.py` (111 → 112 entries).

Commands, environment and full results are in the Task's `validation.md` report.

## Integrate

Run in the graftling integration checkout, on `dev` at the base commit. `GRAPHTRAJ` is the
GraphTraj checkout that holds this directory.

```sh
git bundle verify "$GRAPHTRAJ/scripts/verify-670/graftling-670.bundle"
git fetch "$GRAPHTRAJ/scripts/verify-670/graftling-670.bundle" \
  agent/670-graftling-antigravity-notice-push:agent/670-graftling-antigravity-notice-push
git rev-parse agent/670-graftling-antigravity-notice-push   # 8a56ba1d4f7a8f17d3fbd3f14e6f523660814736
git merge --ff-only agent/670-graftling-antigravity-notice-push
git push origin dev agent/670-graftling-antigravity-notice-push
```

No release tag and no `main` push: the release belongs to Task 672.
