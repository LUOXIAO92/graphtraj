# graftling 677 bundle

`graftling-677.bundle` carries one graftling commit on top of graftling `dev`
`1102e98207f0732f07235b32899ad6cedd6f0b97`:

- Head: `d5445ad791713f6997a04bad1ae3c1f8d5b0005a`
  (`refs/heads/agent/677-graftling-agentapi-agy-cli-invocation-fix`)
- SHA-256 of the bundle file:
  `a981b86c968cf44f9d3426d422f6fb2df5b913ef39c1b8d44f18812102ab1e54`

Content: `AgentapiEnvironment.send_message` runs `<exe> agentapi send-message ...`
when the executable's name stem is `agy` (any suffix or letter case) and
`<exe> send-message ...` otherwise, with every safety check unchanged; the
handshake guide puts the register command on its own lines. Docs
(`PUBLIC_API.md`, `docs/install/antigravity.md`, `CHANGELOG.md` Unreleased
`Fixed`) and `tests/test_antigravity_agy_cli_677.py` are included.

Fast-forward the graftling `dev` worktree (run in that worktree):

```sh
git bundle verify <this-worktree>/scripts/verify-677/graftling-677.bundle
git fetch <this-worktree>/scripts/verify-677/graftling-677.bundle \
  agent/677-graftling-agentapi-agy-cli-invocation-fix
git merge --ff-only d5445ad791713f6997a04bad1ae3c1f8d5b0005a
```
