"""Task 733 end-to-end verification helper, run by steps.zsh with <RT>/bin/python -I.

Every subcommand prints lines that steps.zsh turns into checks ("PASS ...",
"FAIL ...", "FACT ...") and exits non-zero when any check fails. Only isolated
marked directories under /tmp/verify-733-* and the evidence directory are written;
user home configs and Harness state are never touched.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

FAILED = [0]


def say(ok: bool, text: str) -> bool:
    """Emit one PASS/FAIL check line and track aggregate failure."""
    print(("PASS " if ok else "FAIL ") + text, flush=True)
    if not ok:
        FAILED[0] = 1
    return ok


def fact(text: str) -> None:
    """Emit one FACT diagnostic line."""
    print("FACT " + text, flush=True)


def one_line(text: object, limit: int = 240) -> str:
    """Collapse whitespace and bound a diagnostic snippet."""
    return " ".join(str(text).split())[:limit]


def run(
    argv: list[object],
    cwd: Path | str,
    *,
    timeout: int = 120,
    stdin: str | None = None,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """Run a child command and return (returncode, stdout, stderr)."""
    done = subprocess.run(
        [str(arg) for arg in argv],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        input=stdin,
    )
    return done.returncode, done.stdout, done.stderr


def isolated_env(home: Path, **extra: str) -> dict[str, str]:
    """Build a clean environment pinned to an isolated synthetic HOME."""
    gitconfig = home / "gitconfig"
    if not gitconfig.is_file():
        gitconfig.write_text(
            "[user]\n\tname = Verify 733\n\temail = verify-733@example.invalid\n",
            encoding="utf-8",
        )
    base = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith((
            "GRAFTLING_", "GRAPHTRAJ_", "ANTIGRAVITY_", "CLAUDE", "CODEX_", "DSH_", "PI_",
        ))
    }
    base.update({
        "HOME":              str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": str(gitconfig),
        "GIT_TERMINAL_PROMPT": "0",
    })
    base.update(extra)
    return base


def budgeted_body(role_name: str, summary: str) -> str:
    """Build a valid schema-v2 budgeted Task body."""
    return (
        "---\n"
        "difficulty: low\n"
        "difficulty_reason: verify-733 isolated check\n"
        "execution_budget:\n"
        "  estimated_minutes:\n"
        "    total: 15\n"
        "  estimation_note: verify-733 isolated check\n"
        "  planned_sessions:\n"
        f"    {role_name}: 1\n"
        "  correction_rounds: 0\n"
        "  on_exceed: Report remaining work to caller.\n"
        "---\n"
        f"{summary}\n"
    )


def task_def(
    task_id: str,
    task_name: str,
    *,
    parent_id: str | None = None,
    dependencies: list[str] | None = None,
    body: str = "Verify 733 task.\n",
    disposition: str = "active",
    retirement_reason: str | None = None,
) -> dict[str, Any]:
    """Build one schema-v2 Task definition."""
    deps = list(dependencies or [])
    return {
        "schema_version":       2,
        "task_id":              task_id,
        "task_name":            task_name,
        "source":               f"local:verify-733/{task_id}",
        "title":                f"Verify task {task_id}",
        "body":                 body,
        "dependencies":         deps,
        "dependency_artifacts": {dep: f"deliverable from task {dep}" for dep in deps},
        "parent_id":            parent_id,
        "disposition":          disposition,
        "replaced_by":          [],
        "retirement_reason":    retirement_reason,
    }


def _complete_via_cli(
    gt: str,
    project: Path,
    task_id: str,
    env: dict[str, str],
    *,
    cancelled_scope: dict[str, str] | None = None,
    reason: str = "Verified in isolated 733 check.",
) -> tuple[int, str, str]:
    """Invoke ``graphtraj task complete`` for ``task_id`` using its live current_definition."""
    code, out, err = run([gt, "task", "graph", "--view", "full", "--details", task_id], project, env=env)
    if code != 0:
        return code, out, err
    detail = yaml.safe_load(out)["details"][task_id]
    evidence = project / "evidence.md"
    if not evidence.exists():
        evidence.write_text("Verify 733 evidence.\n", encoding="utf-8")
    req_file = project / f".verify-complete-{task_id}.yml"
    req_file.write_text(
        yaml.safe_dump({
            "task_id":             task_id,
            "current_definition":  detail["current_definition"],
            "reason":              reason,
            "cancelled_scope":     cancelled_scope or {},
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
        }, sort_keys=False),
        encoding="utf-8",
    )
    return run([gt, "task", "complete", "--completion-file", str(req_file)], project, env=env)


# ---------------------------------------------------------------------------
# Step 1: setup + symmetric uninstall
# ---------------------------------------------------------------------------
def step_setup(setup_dir: str, evidence_dir: str, rt_python: str, gt: str) -> int:
    """Verify one-command setup (--init-git, 5 hosts, roles, AGENTS.md, --backup-repo auto, sync-dev, uninstall)."""
    base     = Path(setup_dir).resolve()
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    iso_home = base / "iso-home"
    iso_home.mkdir(parents=True, exist_ok=True)

    # Provide a fake claude binary on PATH so --host claude works deterministically without real ~/.claude.
    fake_bin = base / "fake-bin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    fake_claude = fake_bin / "claude"
    fake_claude.write_text("#!/bin/sh\necho 'claude 0.0.0-verify'\n", encoding="utf-8")
    fake_claude.chmod(0o755)

    env = isolated_env(iso_home)
    env["PATH"] = os.pathsep.join((str(fake_bin), str(Path(rt_python).parent), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"))

    # Case A: Brand-new empty directory -> single command initializes Git, dev, AGENTS.md, roles, all 5 hosts, .gitignore, doctor.
    proj_a = base / "empty-project"
    if proj_a.exists():
        shutil.rmtree(proj_a)
    proj_a.mkdir(parents=True)

    cmd_a = [
        gt, "setup",
        "--project", str(proj_a),
        "--yes",
        "--init-git",
        "--host", "claude",
        "--host", "antigravity",
        "--host", "codex",
        "--host", "dsh",
        "--host", "pi",
        "--no-sidecar",
        "--role", "researcher=codex:model-a@read",
        "--role", "builder=pi:model-b@write",
        "--backup-repo", "auto",
    ]
    code, out, err = run(cmd_a, base, env=env)
    (evidence / "setup-empty.log").write_text(out + "\n--- STDERR ---\n" + err, encoding="utf-8")
    say(code == 0, f"one-command setup on empty dir exited {code} ({one_line(out + err, 180)})")
    if code != 0:
        return 1

    # Verify Git main commit + aligned dev Integration Worktree.
    c_main, sha_main, _ = run(["git", "-C", str(proj_a), "rev-parse", "HEAD"], proj_a, env=env)
    c_br, branch, _     = run(["git", "-C", str(proj_a), "branch", "--show-current"], proj_a, env=env)
    dev_wt              = proj_a / ".graphtraj" / ".agent-worktrees" / "dev"
    c_dev, sha_dev, _   = run(["git", "-C", str(dev_wt), "rev-parse", "HEAD"], proj_a, env=env)
    say(
        c_main == 0 and c_br == 0 and branch.strip() == "main" and c_dev == 0 and sha_main.strip() == sha_dev.strip(),
        f"Git initialized on main and dev worktree aligned ({sha_main.strip()[:10]})",
    )

    # Verify AGENTS.md created and never overwritten on rerun, plus dev fast-forward alignment.
    agents_md = proj_a / "AGENTS.md"
    say(agents_md.is_file() and "GraphTraj" in agents_md.read_text(encoding="utf-8"), "starter AGENTS.md created")
    custom_text = "# Custom Project Guidance\nKeep this untouched.\n"
    agents_md.write_text(custom_text, encoding="utf-8")
    run(["git", "-C", str(proj_a), "add", "AGENTS.md"], proj_a, env=env)
    run(["git", "-C", str(proj_a), "commit", "-m", "Customize AGENTS.md"], proj_a, env=env)
    _, sha_new_main, _ = run(["git", "-C", str(proj_a), "rev-parse", "HEAD"], proj_a, env=env)

    c_re, out_re, err_re = run([gt, "setup", "--project", str(proj_a), "--yes"], base, env=env)
    _, sha_synced_dev, _ = run(["git", "-C", str(dev_wt), "rev-parse", "HEAD"], proj_a, env=env)
    say(
        c_re == 0 and agents_md.read_text(encoding="utf-8") == custom_text and sha_synced_dev.strip() == sha_new_main.strip(),
        f"rerun preserved AGENTS.md and fast-forwarded dev to HEAD ({sha_synced_dev.strip()[:10]})",
    )

    # Verify roles.yml and doctor.
    c_doc, out_doc, err_doc = run([gt, "doctor"], proj_a, env=env)
    roles_doc = yaml.safe_load((proj_a / ".graphtraj" / "roles.yml").read_text(encoding="utf-8"))
    say(
        c_doc == 0 and "researcher" in roles_doc["roles"] and "builder" in roles_doc["roles"],
        f"roles.yml populated and graphtraj doctor passed ({one_line(out_doc + err_doc, 120)})",
    )

    # Verify all 5 host artifacts + root .gitignore rules.
    expected_files = [
        proj_a / ".mcp.json",
        proj_a / ".claude" / "settings.local.json",
        proj_a / ".claude" / "skills" / "graphtraj-claude-host" / ".claude-plugin" / "plugin.json",
        proj_a / ".claude" / "skills" / "graphtraj" / "SKILL.md",
        proj_a / ".agents" / "plugins" / "graphtraj" / "mcp_config.json",
        proj_a / ".agents" / "skills" / "graphtraj" / "SKILL.md",
        proj_a / ".codex" / "config.toml",
        proj_a / ".codex" / "hooks.json",
        proj_a / ".graphtraj" / "dsh-main.patch.yml",
    ]
    missing = [str(p.relative_to(proj_a)) for p in expected_files if not p.is_file()]
    dsh_patch = yaml.safe_load((proj_a / ".graphtraj" / "dsh-main.patch.yml").read_text(encoding="utf-8"))
    dsh_fc = dsh_patch[0]["insert"][0]["config"].get("finishCheck") is True
    say(not missing and dsh_fc and "Pi launch command:" in out, f"all 5 host artifacts written (missing={missing}, dsh finishCheck={dsh_fc})")

    gitignore_lines = [line.strip() for line in (proj_a / ".gitignore").read_text(encoding="utf-8").splitlines() if line.strip()]
    expected_rules = [
        ".mcp.json",
        ".claude/settings.local.json",
        ".claude/skills/graphtraj-claude-host/",
        ".claude/skills/graphtraj/",
        ".graphtraj/claude-host/",
        ".agents/plugins/graphtraj/",
        ".agents/skills/graphtraj/",
        ".graphtraj/antigravity-host/",
        ".codex/config.toml",
        ".codex/hooks.json",
    ]
    missing_gi = [rule for rule in expected_rules if rule not in gitignore_lines]
    dup_gi = [rule for rule in expected_rules if gitignore_lines.count(rule) > 1]
    say(not missing_gi and not dup_gi, f"root .gitignore has all host rules without duplicates (missing={missing_gi}, dups={dup_gi})")

    # Verify non-fatal warning when --backup-repo auto runs without origin remote.
    say("auto-detect backup repository" in out, "empty dir without origin recorded non-fatal --backup-repo auto warning")

    # Case B: Unborn Git repo with origin remote -> --init-git --backup-repo auto detects owner/name.
    proj_b = base / "auto-remote-project"
    if proj_b.exists():
        shutil.rmtree(proj_b)
    proj_b.mkdir(parents=True)
    run(["git", "init", "-q", "-b", "main"], proj_b, env=env)
    run(["git", "remote", "add", "origin", "https://github.com/example-org/auto-detected-repo.git"], proj_b, env=env)
    c_b, out_b, err_b = run([gt, "setup", "--project", str(proj_b), "--yes", "--init-git", "--backup-repo", "auto"], base, env=env)
    cfg_b = yaml.safe_load((proj_b / ".graphtraj" / "config.yml").read_text(encoding="utf-8"))
    say(
        c_b == 0 and cfg_b.get("backup", {}).get("repository") == "example-org/auto-detected-repo",
        f"--backup-repo auto detected example-org/auto-detected-repo from origin ({cfg_b.get('backup')})",
    )

    # Symmetric graphtraj uninstall --project --yes cleans all host files while preserving .graphtraj/.
    c_un, out_un, err_un = run([gt, "uninstall", "--project", str(proj_a), "--yes"], base, env=env)
    (evidence / "uninstall.log").write_text(out_un + "\n--- STDERR ---\n" + err_un, encoding="utf-8")
    leftover_hosts = [
        rel for rel in (
            ".mcp.json",
            ".claude/settings.local.json",
            ".claude/skills/graphtraj-claude-host",
            ".claude/skills/graphtraj",
            ".agents/plugins/graphtraj",
            ".agents/skills/graphtraj",
            ".codex/config.toml",
            ".codex/hooks.json",
        )
        if (proj_a / rel).exists()
    ]
    say(
        c_un == 0 and not leftover_hosts and (proj_a / ".graphtraj" / "config.yml").is_file(),
        f"graphtraj uninstall removed all host files and preserved .graphtraj/ (leftovers={leftover_hosts})",
    )
    return FAILED[0]


# ---------------------------------------------------------------------------
# Step 2: graph rules (batch register, local Summary, Option B convergence, cross-stage fork)
# ---------------------------------------------------------------------------
def step_graph(graph_dir: str, evidence_dir: str, rt_python: str, gt: str, mcp_bin: str) -> int:
    """Verify 0.16.0 CLI & MCP batch task_register, Summary hierarchy, Option B convergence and cross-stage rules."""
    base     = Path(graph_dir).resolve()
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    iso_home = base / "iso-home"
    iso_home.mkdir(parents=True, exist_ok=True)
    env      = isolated_env(iso_home)

    # 1. Flat top-level multi-task budgeted leaves without Summary parent -> rejected.
    flat_proj = base / "flat-project"
    if flat_proj.exists():
        shutil.rmtree(flat_proj)
    flat_proj.mkdir(parents=True)
    c0, o0, e0 = run([gt, "setup", "--project", str(flat_proj), "--yes", "--init-git", "--role", "engineer=codex:model-a@write"], base, env=env)
    say(c0 == 0, f"initialized isolated flat-project ({one_line(o0 + e0, 120)})")

    flat_batch = flat_proj / "flat-batch.yml"
    flat_batch.write_text(yaml.safe_dump({
        "tasks": [
            task_def("1", "leaf-one", body=budgeted_body("engineer", "Top-level leaf 1")),
            task_def("2", "leaf-two", dependencies=["1"], body=budgeted_body("engineer", "Top-level leaf 2")),
        ],
    }, sort_keys=False), encoding="utf-8")
    c_flat, o_flat, e_flat = run([gt, "task", "register", "--task-file", str(flat_batch)], flat_proj, env=env)
    say(
        c_flat != 0 and "Summary Task" in (o_flat + e_flat),
        f"flat multi-task top-level budgeted batch rejected ({one_line(o_flat + e_flat, 140)})",
    )

    # 2. Main project driven via real installed graphtraj-mcp stdio + CLI.
    proj = base / "stage-project"
    if proj.exists():
        shutil.rmtree(proj)
    proj.mkdir(parents=True)
    c1, o1, e1 = run([gt, "setup", "--project", str(proj), "--yes", "--init-git", "--role", "engineer=codex:model-a@write"], base, env=env)
    say(c1 == 0, f"initialized isolated stage-project ({one_line(o1 + e1, 120)})")

    def mcp_call(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Exchange JSON-RPC messages over real installed graphtraj-mcp stdio."""
        proc = subprocess.Popen(
            [mcp_bin],
            cwd=proj,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        replies: list[dict[str, Any]] = []
        try:
            init_req = {
                "jsonrpc": "2.0",
                "id":      1,
                "method":  "initialize",
                "params":  {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "v733", "version": "0.16.0"}},
            }
            proc.stdin.write(json.dumps(init_req) + "\n")
            proc.stdin.flush()
            replies.append(json.loads(proc.stdout.readline()))
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}) + "\n")
            proc.stdin.flush()
            for idx, req in enumerate(requests, start=2):
                msg = {"jsonrpc": "2.0", "id": idx, "method": "tools/call", "params": {"name": "tasks", "arguments": req}}
                proc.stdin.write(json.dumps(msg) + "\n")
                proc.stdin.flush()
                replies.append(json.loads(proc.stdout.readline()))
        finally:
            proc.stdin.close()
            proc.wait(timeout=30)
        return replies

    # Atomic batch task_register via MCP: Summary 1 + entry child 2 + parallel frontier children 3 and 4 (Option B allowed while open).
    replies = mcp_call([
        {
            "action":    "execute",
            "feature":   "task_register",
            "arguments": {
                "tasks": [
                    task_def("1", "stage-one-summary"),
                    task_def("2", "stage-one-entry", parent_id="1"),
                    task_def("3", "branch-alpha", parent_id="1", dependencies=["2"]),
                    task_def("4", "branch-beta", parent_id="1", dependencies=["2"]),
                ],
            },
        },
    ])
    (evidence / "mcp-batch-register.json").write_text(json.dumps(replies, indent=1), encoding="utf-8")
    batch_res = replies[1]["result"]
    say(
        not batch_res["isError"] and [r["task_id"] for r in batch_res["structuredContent"]["tasks"]] == ["1", "2", "3", "4"],
        "MCP atomic batch task_register registered Summary 1 + entry 2 + parallel frontier children 3 and 4",
    )

    # Complete entry 2 and both parallel frontier children 3 and 4.
    c2, _, _ = _complete_via_cli(gt, proj, "2", env)
    c3, _, _ = _complete_via_cli(gt, proj, "3", env)
    c4, _, _ = _complete_via_cli(gt, proj, "4", env)
    say(c2 == 0 and c3 == 0 and c4 == 0, f"entry 2 and parallel frontier children 3 and 4 completed (exits {c2}/{c3}/{c4})")

    # Attempting to complete Summary 1 while 3 and 4 are both unconsumed active terminals MUST FAIL.
    c_fail, o_fail, e_fail = _complete_via_cli(gt, proj, "1", env)
    say(
        c_fail != 0 and "3" in (o_fail + e_fail) and "4" in (o_fail + e_fail),
        f"task_complete on Summary 1 rejected unconverged branches 3 & 4 ({one_line(o_fail + e_fail, 140)})",
    )

    # Add convergence child 5 depending on 3 and 4, complete 5, then complete Summary 1 -> MUST SUCCEED.
    conv_file = proj / "conv-5.yml"
    conv_file.write_text(yaml.safe_dump(task_def("5", "stage-one-convergence", parent_id="1", dependencies=["3", "4"]), sort_keys=False), encoding="utf-8")
    c5_reg, _, _ = run([gt, "task", "register", "--task-file", str(conv_file)], proj, env=env)
    c5_cmp, _, _ = _complete_via_cli(gt, proj, "5", env)
    c1_cmp, _, _ = _complete_via_cli(gt, proj, "1", env)
    say(
        c5_reg == 0 and c5_cmp == 0 and c1_cmp == 0,
        f"convergence child 5 registered/completed and Summary 1 completed cleanly (exits {c5_reg}/{c5_cmp}/{c1_cmp})",
    )

    # Cancelled-branch convergence case: Summary 20 depends on 5; children 21 (completed) and 22 (cancelled) -> Summary 20 completes!
    stage2 = proj / "stage-two.yml"
    stage2.write_text(yaml.safe_dump({
        "tasks": [
            task_def("20", "stage-two-summary", dependencies=["5"]),
            task_def("21", "stage-two-kept", parent_id="20", dependencies=["5"]),
            task_def("22", "stage-two-withdrawn", parent_id="20", dependencies=["5"], disposition="cancelled", retirement_reason="Alternative dropped after evaluation."),
        ],
    }, sort_keys=False), encoding="utf-8")
    cs2, _, _     = run([gt, "task", "register", "--task-file", str(stage2)], proj, env=env)
    c21, _, _     = _complete_via_cli(gt, proj, "21", env)
    c20, o20, e20 = _complete_via_cli(gt, proj, "20", env, cancelled_scope={"22": "Dropped alternative is not required."})
    say(
        cs2 == 0 and c21 == 0 and c20 == 0,
        f"Summary 20 with completed child 21 + cancelled branch 22 completed cleanly (exits {cs2}/{c21}/{c20})",
    )

    # Cross-stage sideways fork behind completed unconsumed frontier (Summary 20): branching from Task 3 -> REJECTED!
    fork_file = proj / "sideways-fork.yml"
    fork_file.write_text(yaml.safe_dump(task_def("30", "sideways-stage", dependencies=["3"]), sort_keys=False), encoding="utf-8")
    cf, of, ef = run([gt, "task", "register", "--task-file", str(fork_file)], proj, env=env)
    say(
        cf != 0 and "20" in (of + ef),
        f"cross-stage sideways fork from 3 behind completed unconsumed frontier 20 rejected ({one_line(of + ef, 150)})",
    )
    return FAILED[0]


# ---------------------------------------------------------------------------
# Step 3: backup (controlled local gh stand-in, 3 scales, >25 folding, #N links, cascade, dual-repo)
# ---------------------------------------------------------------------------
_FAKE_GH_SCRIPT = r'''#!/usr/bin/env python3
import json, os, sys
from urllib.parse import urlsplit, parse_qs

path  = os.environ["VERIFY733_GH_STATE"]
state = json.load(open(path))
args  = sys.argv[1:]
method, target = args[args.index("--method") + 1], args[args.index("--method") + 2]
payload = json.load(sys.stdin) if "--input" in args else None
state["requests"].append({"method": method, "target": target, "payload": payload})

def finish(document, code=0):
    json.dump(state, open(path, "w"), indent=1)
    if code:
        sys.stderr.write(document)
    else:
        sys.stdout.write(json.dumps(document))
    sys.exit(code)

def where(issue):
    return issue["repository"]

def ref(issue):
    return "%s#%d" % (where(issue), issue["number"])

def find(repository, number):
    return next(issue for issue in state["issues"] if (where(issue), issue["number"]) == (repository, number))

url    = urlsplit(target)
parts  = url.path.split("/")
issues = state["issues"]
repo   = "/".join(parts[1:3])
here   = [issue for issue in issues if where(issue) == repo]

if len(parts) == 6:
    parents = state.setdefault("parents", {})
    if method in ("DELETE", "POST"):
        child  = next(issue for issue in issues if issue["id"] == payload["sub_issue_id"])
        parent = find(repo, int(parts[4]))
    if method == "DELETE":
        del parents[ref(child)]
        finish(parent)
    if method == "POST":
        if payload.get("replace_parent"):
            parents.pop(ref(child), None)
        parents[ref(child)] = ref(parent)
        finish(parent)
    key = ref(find(repo, int(parts[4])))
    if key not in parents:
        finish("gh: Not Found (HTTP 404)", 1)
    p_repo, p_num = parents[key].split("#")
    finish(find(p_repo, int(p_num)))

if method == "POST":
    number = max([issue["number"] for issue in here] + [0]) + 1
    serial = len(issues) + 1
    issue  = {
        "repository": repo,
        "number":     number,
        "id":         10000 + serial,
        "node_id":    "I_733_%d" % serial,
        "html_url":   "https://github.com/%s/issues/%d" % (repo, number),
        "title":      payload["title"],
        "body":       payload["body"],
        "state":      "open",
    }
    issues.append(issue)
    finish(issue)

if len(parts) == 4:
    query = parse_qs(url.query)
    assert query["state"] == ["all"] and query["since"]
    finish(sorted(here, key=lambda issue: -issue["number"]))

issue = find(repo, int(parts[4]))
if method == "PATCH":
    issue.update(payload)
finish(issue)
'''


def step_backup(backup_dir: str, evidence_dir: str, rt_python: str, gt: str) -> int:
    """Verify 0.16.0 three-scale GitHub backup, >25 folding, #N links, batch & cascade, dual-repo isolation."""
    base     = Path(backup_dir).resolve()
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    iso_home = base / "iso-home"
    iso_home.mkdir(parents=True, exist_ok=True)

    gh_bin = base / "bin" / "gh"
    gh_bin.parent.mkdir(parents=True, exist_ok=True)
    gh_bin.write_text(f"#!{rt_python}\n" + _FAKE_GH_SCRIPT.split("\n", 1)[1], encoding="utf-8")
    gh_bin.chmod(0o755)
    gh_state = evidence / "gh-state.json"
    gh_state.write_text(json.dumps({"issues": [], "parents": {}, "requests": []}, indent=1), encoding="utf-8")

    env = isolated_env(iso_home, VERIFY733_GH_STATE=str(gh_state))
    env["PATH"] = os.pathsep.join((str(gh_bin.parent), str(Path(rt_python).parent), "/usr/bin", "/bin"))

    proj = base / "backup-project"
    if proj.exists():
        shutil.rmtree(proj)
    proj.mkdir(parents=True)
    c0, o0, e0 = run(
        [gt, "setup", "--project", str(proj), "--yes", "--init-git", "--backup-repo", "example-org/main-repo"],
        base,
        env=env,
    )
    say(c0 == 0, f"initialized backup-project with backup.repository=example-org/main-repo ({one_line(o0 + e0, 120)})")

    # Register 26 completed top-level history tasks (1..26) so total top-level units > 25 triggers Macro history folding.
    for idx in range(1, 27):
        tid = str(idx)
        deps = [] if idx == 1 else [str(idx - 1)]
        tfile = proj / f".t-{tid}.yml"
        tfile.write_text(yaml.safe_dump(task_def(tid, f"history-stage-{tid}", dependencies=deps), sort_keys=False), encoding="utf-8")
        cr, _, er = run([gt, "task", "register", "--task-file", str(tfile)], proj, env=env)
        cc, _, ec = _complete_via_cli(gt, proj, tid, env)
        if cr != 0 or cc != 0:
            say(False, f"setup history task {tid} failed ({cr}/{cc}: {one_line(er + ec, 160)})")
            return 1
    say(True, "registered and completed 26 chained top-level history tasks (1..26)")

    # Register active top-level Summary 100 + children 101, 102 (102 depends on 101) + dual-repo child 103.
    stage_file = proj / ".stage-100.yml"
    stage_file.write_text(yaml.safe_dump({
        "tasks": [
            task_def("100", "active-summary-stage", dependencies=["26"]),
            task_def("101", "active-leaf-a", parent_id="100", dependencies=["26"]),
            task_def("102", "active-leaf-b", parent_id="100", dependencies=["101"]),
            task_def("103", "external-repo-child", parent_id="100", dependencies=["101"]),
        ],
    }, sort_keys=False), encoding="utf-8")
    cs, os_, es_ = run([gt, "task", "register", "--task-file", str(stage_file)], proj, env=env)
    say(cs == 0, f"batch-registered active Summary 100 with children 101, 102, 103 ({one_line(os_ + es_, 120)})")

    # Back up Task 103 explicitly to secondary repository example-org/other-repo first (dual-repo isolation).
    c_other, o_other, e_other = run([gt, "task", "backup", "--task-id", "103", "--repository", "example-org/other-repo"], proj, env=env)
    doc_other = yaml.safe_load(o_other)
    say(
        c_other == 0 and doc_other["outcome"] == "created" and "overview" not in doc_other,
        f"secondary-repo single backup created Task 103 in example-org/other-repo without creating overview there",
    )

    # Zero-arg default-repo batch sync (`graphtraj task backup` with NO --task-id and NO --repository!).
    c_all, o_all, e_all = run([gt, "task", "backup"], proj, env=env)
    (evidence / "batch-backup.yml").write_text(o_all, encoding="utf-8")
    doc_all = yaml.safe_load(o_all)
    main_ids = [item["task_id"] for item in doc_all["results"]]
    say(
        c_all == 0 and doc_all["outcome"] == "completed" and doc_all["repository"] == "example-org/main-repo"
        and "103" not in main_ids and len(main_ids) == 29 and doc_all["overview"]["outcome"] == "created",
        f"zero-arg batch backup synced 29 main-repo tasks + overview and isolated dual-repo Task 103 (summary={doc_all['summary']})",
    )

    remote = json.loads(gh_state.read_text(encoding="utf-8"))
    by_repo_issues = {
        repo: [iss for iss in remote["issues"] if iss["repository"] == repo]
        for repo in ("example-org/main-repo", "example-org/other-repo")
    }
    overview_issue = next(
        iss for iss in by_repo_issues["example-org/main-repo"]
        if iss["title"] == "[GraphTraj] Project Task Graph Overview"
    )
    summary_issue = next(iss for iss in by_repo_issues["example-org/main-repo"] if iss["title"] == "Verify task 100")
    leaf_b_issue  = next(iss for iss in by_repo_issues["example-org/main-repo"] if iss["title"] == "Verify task 102")
    leaf_a_issue  = next(iss for iss in by_repo_issues["example-org/main-repo"] if iss["title"] == "Verify task 101")
    other_issue   = by_repo_issues["example-org/other-repo"][0]

    # Verify Macro Overview Issue (>25 folding, clickable #N links, always open).
    ov_body = overview_issue["body"]
    say(
        overview_issue["state"] == "open"
        and "## Macro Task Graph" in ov_body
        and "Earlier History" in ov_body
        and f"#{summary_issue['number']}" in ov_body
        and "## Stage & Top-Level Index" in ov_body,
        f"Macro Overview Issue #{overview_issue['number']} renders open graph with >25 Earlier History folding & clickable #N links",
    )

    # Verify Meso Local Summary DAG + Sub-issues + Children Table + cross-repo owner/name#N link.
    sm_body = summary_issue["body"]
    parents = remote["parents"]
    sub_linked = (
        parents.get(f"example-org/main-repo#{leaf_a_issue['number']}") == f"example-org/main-repo#{summary_issue['number']}"
        and parents.get(f"example-org/main-repo#{leaf_b_issue['number']}") == f"example-org/main-repo#{summary_issue['number']}"
        and parents.get(f"example-org/other-repo#{other_issue['number']}") == f"example-org/main-repo#{summary_issue['number']}"
    )
    say(
        "## Local Summary DAG" in sm_body
        and f"#{leaf_a_issue['number']}" in sm_body
        and f"#{leaf_b_issue['number']}" in sm_body
        and f"example-org/other-repo#{other_issue['number']}" in sm_body
        and sub_linked,
        f"Meso Summary Issue #{summary_issue['number']} renders Local Summary DAG, Children Table, cross-repo #N & Sub-issues",
    )

    # Verify Micro collapsed 1-hop neighborhood DAG & clickable #N metadata rows on leaf 102.
    lb_body = leaf_b_issue["body"]
    say(
        "<details>" in lb_body
        and "<summary>Local Dependency Subgraph (1-hop)</summary>" in lb_body
        and "style T102 stroke-width:3px" in lb_body
        and f"`100` (#{summary_issue['number']})" in lb_body
        and f"`101` (#{leaf_a_issue['number']}" in lb_body,
        f"Micro Leaf Issue #{leaf_b_issue['number']} renders collapsed 1-hop subgraph & clickable #N Parent/Dependencies",
    )

    # Update leaf 101 to ready and run single-task backup without --repository -> verifies cascade refresh + overview update.
    (proj / "ready-ev.md").write_text("Ready for execution.\n", encoding="utf-8")
    st_file = proj / ".state-101.yml"
    st_file.write_text(yaml.safe_dump({
        "task_id":             "101",
        "status":              "ready",
        "active_team_ordinal": None,
        "worktree":            None,
        "branch":              None,
        "current_candidate":   None,
        "caused_by_event_ids": [],
        "evidence_refs":       ["ready-ev.md"],
    }, sort_keys=False), encoding="utf-8")
    c_upd, _, _ = run([gt, "task", "update", "--state-file", str(st_file)], proj, env=env)
    c_one, o_one, e_one = run([gt, "task", "backup", "--task-id", "101"], proj, env=env)
    (evidence / "single-cascade-backup.yml").write_text(o_one, encoding="utf-8")
    doc_one = yaml.safe_load(o_one)
    cascaded_ids = [entry["task_id"] for entry in doc_one.get("cascaded", [])]
    say(
        c_upd == 0 and c_one == 0 and doc_one["outcome"] == "updated"
        and "100" in cascaded_ids and doc_one.get("overview", {}).get("outcome") in ("updated", "unchanged"),
        f"single-task backup updated Task 101, cascaded to Summary 100 ({cascaded_ids}), and checked overview ({doc_one.get('overview', {}).get('outcome')})",
    )
    return FAILED[0]


def main(argv: list[str]) -> int:
    """Dispatch verify-733 subcommands."""
    if not argv:
        print("usage: v733.py setup|graph|backup ...", file=sys.stderr)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "setup":
        return step_setup(*rest)
    if cmd == "graph":
        return step_graph(*rest)
    if cmd == "backup":
        return step_backup(*rest)
    print(f"unknown subcommand: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
