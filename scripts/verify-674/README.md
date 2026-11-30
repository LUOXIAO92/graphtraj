# Task 674: the Antigravity host gets agentapi from a managed Sidecar or a FIFO handshake

`graftling-674.bundle` carries the graftling branch
`agent/674-graftling-antigravity-sidecar-and-handshake` for integration into graftling
`dev`. The GraphTraj side is only this directory, on the GraphTraj branch of the same name.

| Item | graftling |
| --- | --- |
| Base commit (`dev`) | `8a56ba1d4f7a8f17d3fbd3f14e6f523660814736` |
| Head commit | `c7a209dc3961ffd3b416012c96af97f0292a6c60` |
| Branch | `refs/heads/agent/674-graftling-antigravity-sidecar-and-handshake` (in the bundle) |
| Bundle sha256 | `55eb930f95afa193f722df6b7b2da8ff166892b7ebbd26b4171b9513f0de64e0` |
| Commit identity | `LUOXIAO92 <89069722+LUOXIAO92@users.noreply.github.com>` (author and committer) |

graftling commits (base..head):

```text
c7a209d Antigravity host: get agentapi from a managed Sidecar or a 0600 FIFO handshake (674)
```

Files changed (18, +1503/-79): new `src/graftling/antigravity/handshake.py`;
`src/graftling/antigravity/{__init__,host,hook,plugin,push}.py`;
`src/graftling/{connection,_channel_posix}.py` (`record_lock_owner` takes an optional byte
range); new `tests/test_antigravity_sidecar_handshake_674.py`; `tests/agentapi_standin.py`
(opt-in `digest` file), `tests/antigravity_standin.py` (`PreInvocation`, `spawn`),
`tests/test_antigravity_host_657.py` (`configuration` helper passes `--no-sidecar`,
`guided`, `StandIn.spawn`), `tests/test_antigravity_agy_659.py`; `PUBLIC_API.md` (1.1
command list, 1.3 `record_lock_owner` and the `graftling.antigravity` row, 1.8),
`CHANGELOG.md` (`## Unreleased`; version unchanged at 0.12.0),
`docs/install/antigravity.md`, `README.md`, `docs/status-and-limits.md`. No
`pyproject.toml` change.

## What changed

- `serve` keeps an `AgentapiEnvironment` only when it starts with some `ANTIGRAVITY_*`
  variable (as before, then stripped); with none (real `agy`, Task 672) its `NoticePush`
  starts with `agentapi=None` and claims nothing. `NoticePush.register(agentapi, *,
  replace=True)` sets one at run time from any thread and pokes, so what is pending is
  pushed at once when the served conversation is idle; `ready()` reports a usable one;
  `AgentapiEnvironment.missing()` names what is lacking, never a value.
- The handshake (POSIX): while serving, the host keeps `<channel_file>.agentapi-lock`
  (regular, empty), `.agentapi-in` and `.agentapi-out` (FIFOs), all 0600, and removes
  them when it stops. `register_agentapi()` / `register-agentapi --project <dir>` checks
  its own variables, a live host and the entries' owner/mode/kind, locks byte 0 and a
  random byte `nonce >= 2^32`, writes one JSON line and reads the reply with its nonce.
  The host takes the caller's PID from the kernel owner of the lock on byte `nonce` and
  accepts only this host instance's address, a live Antigravity parent, a caller
  descended from that parent and not from the host, and the served conversation when
  the caller names one. No socket, no regular file or log line with a value, no other
  process's environment read.
- `sidecar --project <dir>` (`run_sidecar`) registers with `replace=False` once per live
  host instance, retries a host that is not ready, ends on SIGTERM/SIGINT/SIGHUP or
  when its parent ends. `configuration` gains `--gemini-config-dir` (default
  `~/.gemini/config`, read at run time) and `--no-sidecar`; it writes
  `sidecars/graftling-<16 hex of sha256(project)>/sidecar.json` (`command`, `args`, `cwd`,
  `restart_policy: "on-failure"`) and merges `sidecars.<id>.enabled: true` into
  `config.json`. `uninstall --project <dir>` removes exactly those.
- `hooks.json` gains `PreInvocation`. `SessionStart` (after `start`) and
  `PreInvocation` send the new `guide` operation; the host answers a text (naming
  `register-agentapi --project <dir>`) at most once per conversation, only for the
  served (or, with none bound, a prompted) conversation and only while the push is not
  ready; the hook prints `{"injectSteps": [{"systemMessage": <text>}]}`, else `{}`.
- Public additions (for GraphTraj's Task 675): `AgentapiHandshake`, `register_agentapi`,
  `run_sidecar`, `handshake_paths`, `sidecar_id`, `sidecar_material`, `remove_sidecar`,
  `default_gemini_config_dir` in `graftling.antigravity`; `NoticePush.register/ready`,
  `AgentapiEnvironment.missing`, `AntigravityCalls.register_command/guided` and the
  `guide` operation; `record_lock_owner(descriptor, start=0, length=0)`.

## What was checked

In the graftling clone, venv `.scratch/674/venv` (graftling editable), interpreter by
absolute path, pytest temp dirs under `$TMPDIR` (outside the Harness). No real `agy`,
`agentapi` or other Antigravity binary anywhere; `HOME` and `--gemini-config-dir` point
into temp dirs, so the real `~/.gemini` is never touched.

- New tests `tests/test_antigravity_sidecar_handshake_674.py`: `16 passed`; five
  repeated runs `16 passed` each. They cover: the real `serve` under the stand-in
  Antigravity with zero `ANTIGRAVITY_*` and no `agentapi` on `PATH`; the Sidecar started
  from the written `sidecar.json` registers, `SessionStart`/`PreInvocation` give `{}`,
  an idle served conversation gets one `send-message` with the Sidecar's three values,
  the FIFOs are 0600 and gone after exit, the Sidecar ends with its parent; with
  `--no-sidecar` the one-time `injectSteps` guidance, no repeat, two notices that waited
  (no push tried) merged into one send right after `register-agentapi` (run as a child
  of the stand-in, with `ANTIGRAVITY_SOURCE_METADATA` of a tool call), a later end
  pushed too; managed children with no `ANTIGRAVITY_*`; refusals without values
  (missing variables, no live host, a caller outside Antigravity, another conversation,
  a caller under the host, a FIFO widened to 0644); register drains at once and
  `replace=False` keeps a usable one; the guide's once/served-only/not-when-ready rules;
  the Sidecar's SIGTERM exit and missing-variable message; `configuration`/`uninstall`
  idempotent add/remove keeping other keys and Sidecars, two projects with distinct ids,
  `--no-sidecar` writing nothing, the `HOME` default, an invalid `sidecars` refused
  before any write; the published names. Every regular file under each test's temp dir
  (project, Antigravity config, home, logs) is scanned for the CSRF token.
- Against the base source (git archive of `8a56ba1`, its own venv): the module fails at
  collection, `ImportError: cannot import name 'AgentapiHandshake' from
  'graftling.antigravity' (<base export>/src/graftling/antigravity/__init__.py)`.
- Full suite at the head: `1086 passed, 49 skipped`.
- `python -m compileall -q src tests` and `git diff --cached --check` clean.
- Wheel file list (from `git archive` of base and head, both `graftling-0.12.0`): 112 ->
  113 entries, only `graftling/antigravity/handshake.py` added.

Commands, environment and full results are in the Task's `validation.md` report.

## Integrate

Run in the graftling integration checkout, on `dev` at the base commit. `GRAPHTRAJ` is the
GraphTraj checkout that holds this directory.

```sh
git bundle verify "$GRAPHTRAJ/scripts/verify-674/graftling-674.bundle"
git fetch "$GRAPHTRAJ/scripts/verify-674/graftling-674.bundle" \
  agent/674-graftling-antigravity-sidecar-and-handshake:agent/674-graftling-antigravity-sidecar-and-handshake
git rev-parse agent/674-graftling-antigravity-sidecar-and-handshake   # c7a209dc3961ffd3b416012c96af97f0292a6c60
git merge --ff-only agent/674-graftling-antigravity-sidecar-and-handshake
git push origin dev agent/674-graftling-antigravity-sidecar-and-handshake
```

No release tag and no `main` push: the release belongs to Task 676.
