# Task 674: the Antigravity host gets agentapi from a managed Sidecar or a FIFO handshake

`graftling-674.bundle` carries the graftling branch
`agent/674-graftling-antigravity-sidecar-and-handshake` for integration into graftling
`dev`. The GraphTraj side is only this directory, on the GraphTraj branch of the same name.

| Item | graftling |
| --- | --- |
| Base commit (`dev`) | `8a56ba1d4f7a8f17d3fbd3f14e6f523660814736` |
| Head commit | `1102e98207f0732f07235b32899ad6cedd6f0b97` |
| Branch | `refs/heads/agent/674-graftling-antigravity-sidecar-and-handshake` (in the bundle) |
| Bundle sha256 | `12fe270d162dfa06e052ad98c3e95f8643c3949b6665da4bffaecf674c66b176` |
| Commit identity | `LUOXIAO92 <89069722+LUOXIAO92@users.noreply.github.com>` (author and committer) |

graftling commits (base..head):

```text
1102e98 Antigravity: official sidecar.json and injectSteps shapes, stdlib registration script in the plugin (674 r3)
8beae3c Antigravity handshake: content-bound lock byte, safe agentapi only, clear failures (674 r2)
c7a209d Antigravity host: get agentapi from a managed Sidecar or a 0600 FIFO handshake (674)
```

Files changed (20, +2400/-89): new `src/graftling/antigravity/handshake.py` and `register_script.py` (round 3);
`src/graftling/antigravity/{__init__,host,hook,plugin,push}.py`;
`src/graftling/{connection,_channel_posix}.py` (`record_lock_owner` takes an optional byte
range), `src/graftling/claude/plugin.py` (`write_adoption` writes atomically, round 2);
new `tests/test_antigravity_sidecar_handshake_674.py`; `tests/agentapi_standin.py`
(opt-in `digest` file), `tests/antigravity_standin.py` (`PreInvocation`, `spawn`),
`tests/test_antigravity_host_657.py` (`configuration` helper passes `--no-sidecar`,
`guided`, `StandIn.spawn`), `tests/test_antigravity_agy_659.py`; `PUBLIC_API.md` (1.1
command list, 1.3 `record_lock_owner` and the `graftling.antigravity` row, 1.8),
`CHANGELOG.md` (`## Unreleased`; version unchanged at 0.12.0),
`docs/install/antigravity.md`, `README.md`, `docs/status-and-limits.md`. No
`pyproject.toml` change.

## What changed

Round 3 (correction 2, `8beae3c..1102e98`):

- The guidance is `{"injectSteps": [{"systemMessage": {"systemMessage": <text>}}]}`, the
  shape of Antigravity's `hooks.md` (protojson).
- `sidecar.json` holds only `command`, `args`, `restart_policy: "on-failure"` and
  `description`; no `cwd` (the project is an absolute `--project`; a test runs the
  Sidecar in its `sidecar.json` folder).
- New stdlib-only `graftling.antigravity.register_script`: the caller side of the
  handshake. `register_agentapi` runs it (one source of truth); `antigravity_plugin`
  copies its text into the workspace plugin as `register_agentapi.py` (POSIX, also with
  `--no-sidecar`); `uninstall` removes it. The guided command is `/usr/bin/python3 -I
  <plugin>/register_agentapi.py --config <host configuration>` (else `python3`, else this
  Python); `python -m graftling.antigravity.host register-agentapi --project <dir>` stays.
  New public names: `registration_command`, `registration_interpreter`,
  `registration_script`, `remove_registration_script`.
- Docs: the real-host facts (run_command ancestry, high-byte record lock, the real
  `agentapi` passing the executable check, the sandbox running `/usr/bin/python3` on a
  workspace script) and the official shapes moved off the unverified lists.

Round 2 (correction, `c7a209d..8beae3c`):

- The caller locks byte `lock_byte(request)` = 2^32 + (first 8 bytes of SHA-256 of the
  canonical JSON of `host`, `conversation`, `replace`, `variables`) mod (2^62 − 2^32); the
  host recomputes it from the line it read and refuses a different `nonce` or a byte no
  live process holds. A process that learns another caller's byte cannot get a different
  payload attributed to it.
- A registered `agentapi` (named or found on `PATH`) is refused unless it is a regular
  file, it and its directory owned by the user or root and not group/other-writable, and
  outside the project, the data root and the temporary directories
  (`executable_problem`, `temporary_directories`); checked again at every send.
- Every failure in `register_agentapi` is an `AgentsError` (a refused record lock says
  so, with the `errno` name); the CLI prints one line and exits 1, never a traceback;
  the Sidecar logs it once and retries. Opened entries are checked with `fstat`. The
  answering thread logs if it stops on an error; framing resyncs (leading newline, an
  oversize line dropped up to its newline). `write_adoption` and `remove_sidecar` replace
  files atomically. The Sidecar writes a `watching` line first.
- Replace semantics: `register-agentapi` keeps `replace=True` (refresh, spec D1.1); the
  Sidecar keeps `replace=False` (Task scope: register when the host has none), so stale
  values while a host lives are refreshed only by `register-agentapi`, recorded as a limit.
- Docs: no internal Task numbers in `README.md`/`docs/`; the conversation check stated as
  honest-caller only; the entries follow `channel_file`/`GRAFTLING_DATA_ROOT`; a
  "Limits of the handshake" section and a status-and-limits entry.

Round 1:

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

- New tests `tests/test_antigravity_sidecar_handshake_674.py`: `30 passed`, five repeated
  runs `30 passed` each. Round 1's coverage (both wake paths with the real `serve` started
  with zero `ANTIGRAVITY_*` and no `agentapi` on `PATH`, refusals, configuration/uninstall,
  token scan of every regular file) plus round 2's: a forged payload naming a legitimate
  caller's locked byte, and one naming its own unheld byte, both refused; two concurrent
  `register-agentapi` both succeed; an `agentapi` in the project, on a project `PATH`
  entry, group-writable, or in a sandbox-writable temp dir refused (no path or token in
  the message); an unreadable reply FIFO gives one `operation-failed` line and no
  traceback while the Sidecar keeps running and registers once it is fixed; each entry
  widened to 0644 refused; a request FIFO swapped for a regular file at open time stays
  empty; a refused record lock (EPERM) has its own message; a Sidecar started before any
  host registers with it and again with a second host instance; SIGTERM after the
  Sidecar's `watching` line.
- Against round 1 (`c7a209d`, its own export and venv): 8 of these fail, among them the
  forged payload (`{'registered': True}`), the workspace `agentapi` (`took agentapi`), the
  system failure (a `Traceback`), the swapped FIFO and the EPERM message. Against the base
  (`8a56ba1`) the module fails at collection (`ImportError: cannot import name
  'AgentapiHandshake'`).
- Round 3: the module has 33 tests, `33 passed` in three repeated runs; the plugin script
  run with `-I -S` (graftling not importable) registers into the real `serve` started
  with zero `ANTIGRAVITY_*` and the waiting notice is pushed; the guided path runs it
  under `/usr/bin/python3 -I`; the script fails with one line (no traceback, no value)
  without variables, without a live host or with an unreadable configuration;
  `configuration --write` creates it (byte-identical to the module), `--no-sidecar`
  writes it, `uninstall` removes it; a pin test checks the script imports only the
  standard library and the library uses its functions.
- Full suite at the head: `1103 passed, 49 skipped`.
- `python -m compileall -q src tests` and `git diff --cached --check` clean.
- Wheel: round 1 added only `graftling/antigravity/handshake.py` (112 -> 113 entries);
  round 2 adds no module.

Commands, environment and full results are in the Task's round 1-3
`validation.md` reports.

## Integrate

Run in the graftling integration checkout, on `dev` at the base commit. `GRAPHTRAJ` is the
GraphTraj checkout that holds this directory.

```sh
git bundle verify "$GRAPHTRAJ/scripts/verify-674/graftling-674.bundle"
git fetch "$GRAPHTRAJ/scripts/verify-674/graftling-674.bundle" \
  agent/674-graftling-antigravity-sidecar-and-handshake:agent/674-graftling-antigravity-sidecar-and-handshake
git rev-parse agent/674-graftling-antigravity-sidecar-and-handshake   # 1102e98207f0732f07235b32899ad6cedd6f0b97
git merge --ff-only agent/674-graftling-antigravity-sidecar-and-handshake
git push origin dev agent/674-graftling-antigravity-sidecar-and-handshake
```

No release tag and no `main` push: the release belongs to Task 676.
