# Task 717: graphtraj 0.15.1 | graftling 0.14.3 real-host checks (#655 and the derived-Worktree CLI root)

Under test: `<Harness>/.venv-runtime` after `scripts/adopt-717/steps.zsh` installed graphtraj 0.15.1 and graftling
0.14.3, with this machine's real `pi` 1.9.0 and `srt`. Spec: `docs/specs/pi-1-9-sandbox-and-worktree-cli-root-v0-15-1.md`.

Nothing here writes `~/.pi`, `~/.graphtraj`, `~/.claude.json`, Conda or system Python, and the Harness is not used as a
project. The directories are `/tmp/graphtraj-717-repo` (a single repository that commits `.graphtraj/config.yml` and
`roles.yml` before `graphtraj setup`), `/tmp/graphtraj-717-pi` and `/tmp/graphtraj-717-home` (each an isolated Pi agent
directory, data root and working directory), the Pi package copied under the Home at `<Harness>/tmp/717/home-pi`, and
evidence in `<Harness>/tmp/717/verify`. Every one is marked; cleanup removes only marked directories and keeps every
`tmp/*/backup`.

The isolated Pi agent directory has a `models.json` with three loopback providers and an `auth.json` holding stored
logins for `mock717` (selected) and `decoy717`. `nologin717` has no login. The helper serves a loopback
OpenAI-compatible endpoint, so no cloud quota is used. The Pi children are created through RT's graftling
`AgentControl` with the public `graftling.pi.host.pi_child_driver`, which is the real `PiExecution` with real `pi` and
the real `srt` locked profile. There is no `api_key_env` and no `base_url`, so the native stored login is the route
under test. `v717.py` runs in RT's python with `-I`. No step runs pytest.

Required from Main's environment for preflight and items 1-3. No path is written in these files:

- `VERIFY717_SANDBOX_PYTHON`: a python that imports `agent_sandbox`.
- `VERIFY717_SANDBOX_PATH`: a PATH holding `srt` and `node`.

When either is unset, the step stops and prints a `==> next` line naming both. Optional:
`VERIFY717_REAL_MODEL=<provider>/<model>` with `VERIFY717_REAL_AGENT_DIR` (default: the native Pi agent directory) runs
`item1-real` once with a real model and the native stored login. That login is read outside the sandbox and never
written, and only key names are printed. `VERIFY717_PI_LOCAL_BINDING=0` drops `pi.allow_local_binding` for the mock runs
(default `1`, so the child may reach the loopback provider).

## Order

| # | Command | Who | Dialog | Network |
| --- | --- | --- | --- | --- |
| 1 | `zsh scripts/adopt-717/steps.zsh 00`, `W`, then (user) `I`, then `V` | see `scripts/adopt-717/README.md` | none | none |
| 2 | `VERIFY717_SANDBOX_PYTHON=… VERIFY717_SANDBOX_PATH=… zsh scripts/verify-717/steps.zsh preflight`: versions, `pi` 1.9.0, `srt`, `node`, `agent_sandbox`; creates the marked directories, the repository with Task 1 ready, and the Home copy of the Pi package | Main | none | none |
| 3 | `… item1`: the first prompt, then `send` and `resume`, each completed by a real `pi` child under `srt`. During each run `<native>/agent/auth.json` is a 0600 regular file holding only `mock717`; after each run it and `auth.json.lock` are gone. `pi-policy.json` grants neither the source `auth.json` nor its directory, and that directory stays in `denyRead`/`denyWrite`. The mock saw only the selected login. The source directory is byte-for-byte unchanged, and no record mentions `EPERM` or `auth.json.lock` | Main | none | loopback |
| 4 | `… item2`: the Home copy of Pi starts under `srt` with no `MODULE_NOT_FOUND`. `allowRead` and `denyWrite` hold its package, and `allowRead` names neither the Home, an ancestor of it, nor `~/.local`, `~/.local/share`, `~/.local/lib`, `~/.local/bin`, `~/.config` or `~/.cache` | Main | none | loopback |
| 5 | `… item3`: `graphtraj delivery --swarm-input` for the Pi role on `nologin717/model-717` gives `ROLE_CONFIG_UNSUPPORTED` with "Pi lists no available model 'nologin717/model-717' in the host environment (check stored Pi login or provider API key environment variable)." | Main | none | none |
| 6 | `… item4`: from `dev`, a Task Worktree and `<task-worktree>/src`, with no `GRAPHTRAJ_CLI_CONNECTION`, `graphtraj task graph`, `worldline read`, `doctor` and `runtimes` exit 0 and give the same answer as in `<repo>` (Task 1 read) | Main | none | none |
| 7 | optional `VERIFY717_REAL_MODEL=… … item1-real` | Main | none | the real provider |
| 8 | `… cleanup` (stops leftover processes named by a `graphtraj-717` path, `chmod -R u+w` then removes the marked directories), then `zsh scripts/adopt-717/steps.zsh C` after acceptance | Main | none | none |

Each step waits for all its work, prints CHECK/FACT lines and a VERDICT, and last a ready-to-paste next command that
carries the current `VERIFY717_*` values. `VERIFY717_H`, `_RT`, `_TMP`, `_ROOT` and `_HOMEPI` are only for Engineer
rehearsal; Main leaves them unset.
