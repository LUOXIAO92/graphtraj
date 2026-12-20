"""End-to-end verification helper for graphtraj 0.16.1 | graftling 0.14.4.

Invoked by ``scripts/verify-737/steps.zsh`` with the upgraded ``.venv-runtime``
Python (``-I``). Prints ``PASS <msg>``, ``FAIL <msg>``, or ``FACT <msg>``
lines for the shell harness to summarize. Never writes user home directories
or Harness production state.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml


FAILED = [0]


def say(ok: bool, message: str) -> None:
    """Emit one PASS/FAIL check line and track failure count."""
    print(f"{'PASS' if ok else 'FAIL'} {message}", flush=True)
    if not ok:
        FAILED[0] += 1


def fact(message: str) -> None:
    """Emit one informational FACT line."""
    print(f"FACT {message}", flush=True)


def one_line(text: str, limit: int = 180) -> str:
    """Collapse whitespace for compact check summaries."""
    collapsed = " ".join(text.split())
    return collapsed[:limit] + ("..." if len(collapsed) > limit else "")


def isolated_env(iso_home: Path, extra_bin: Path | None = None) -> dict[str, str]:
    """Return a clean environment whose HOME and git config stay inside ``iso_home``."""
    iso_home.mkdir(parents=True, exist_ok=True)
    gitconfig = iso_home / "gitconfig"
    if not gitconfig.exists():
        gitconfig.write_text(
            "[user]\n\tname = Verify Tester\n\temail = verify@example.invalid\n"
            "[init]\n\tdefaultBranch = main\n",
            encoding="utf-8",
        )
    parts = [str(extra_bin)] if extra_bin is not None else []
    parts.extend(["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"])
    return {
        "HOME":                str(iso_home),
        "USER":                "verify-tester",
        "PATH":                os.pathsep.join(parts),
        "TERM":                "xterm",
        "TMPDIR":              os.environ.get("TMPDIR", "/tmp"),
        "LANG":                "en_US.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL":   str(gitconfig),
        "GIT_TERMINAL_PROMPT": "0",
    }


def run(
    argv: list[str],
    cwd: Path,
    *,
    env: dict[str, str],
    timeout: int = 120,
) -> tuple[int, str, str]:
    """Run one subprocess synchronously and return ``(returncode, stdout, stderr)``."""
    completed = subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return completed.returncode, completed.stdout, completed.stderr


def mcp_exchange(
    mcp_bin: str,
    cwd: Path,
    env: dict[str, str],
    requests: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Run real installed ``graphtraj-mcp`` over stdio JSON-RPC and return replies."""
    proc = subprocess.Popen(
        [mcp_bin],
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    replies: list[dict[str, Any]] = []
    assert proc.stdin is not None and proc.stdout is not None
    try:
        init_req = {
            "jsonrpc": "2.0",
            "id":      1,
            "method":  "initialize",
            "params":  {
                "protocolVersion": "2025-06-18",
                "capabilities":    {},
                "clientInfo":      {"name": "v737", "version": "0.16.1"},
            },
        }
        proc.stdin.write(json.dumps(init_req) + "\n")
        proc.stdin.flush()
        replies.append(json.loads(proc.stdout.readline()))
        proc.stdin.write(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
            + "\n"
        )
        proc.stdin.flush()
        for idx, req in enumerate(requests, start=2):
            msg = {
                "jsonrpc": "2.0",
                "id":      idx,
                "method":  "tools/call",
                "params":  {"name": "tasks", "arguments": req},
            }
            proc.stdin.write(json.dumps(msg) + "\n")
            proc.stdin.flush()
            replies.append(json.loads(proc.stdout.readline()))
    finally:
        proc.stdin.close()
        proc.wait(timeout=30)
    return replies


def budgeted_body(role: str, prose: str, total: int = 60) -> str:
    """Build a valid execution_budget front-matter Markdown body."""
    return (
        "---\n"
        "difficulty: medium\n"
        "difficulty_reason: End-to-end verification fixture.\n"
        "execution_budget:\n"
        "  estimated_minutes:\n"
        f"    total: {total}\n"
        "  planned_sessions:\n"
        f"    {role}: 1\n"
        "  correction_rounds: 2\n"
        "  estimation_note: Verification budget.\n"
        "  on_exceed: Report observed progress and remaining work.\n"
        "---\n"
        f"{prose}\n"
    )


def task_def(
    task_id: str,
    task_name: str,
    *,
    parent_id: str | None = None,
    dependencies: list[str] | None = None,
    dependency_artifacts: dict[str, str] | None = None,
    body: str = "Deliver this verification task.\n",
    title: str | None = None,
) -> dict[str, Any]:
    """Build one schema-v2 Task definition."""
    deps = list(dependencies or [])
    artifacts = (
        dict(dependency_artifacts)
        if dependency_artifacts is not None
        else {dep: f"Delivered artifact from task {dep}" for dep in deps}
    )
    return {
        "schema_version":       2,
        "task_id":              task_id,
        "task_name":            task_name,
        "source":               f"local:verify-737/{task_id}",
        "title":                title or f"Verify Task {task_id}",
        "body":                 body,
        "dependencies":         deps,
        "dependency_artifacts": artifacts,
        "parent_id":            parent_id,
        "disposition":          "active",
        "replaced_by":          [],
        "retirement_reason":    None,
    }


_FAKE_GH_SCRIPT = """\
import json, os, sys
from urllib.parse import parse_qs, urlsplit

path  = os.environ["FAKE_GH_STATE"]
state = json.load(open(path, encoding="utf-8"))
args  = sys.argv[1:]
method, target = args[args.index("--method") + 1], args[args.index("--method") + 2]
payload = json.load(sys.stdin) if "--input" in args else None

def finish(document, code=0):
    json.dump(state, open(path, "w", encoding="utf-8"), indent=1)
    if code:
        sys.stderr.write(document)
    else:
        sys.stdout.write(json.dumps(document))
    sys.exit(code)

url    = urlsplit(target)
parts  = url.path.split("/")
issues = state["issues"]
repo   = "/".join(parts[1:3])
here   = [issue for issue in issues if issue["repository"] == repo]

if len(parts) == 6:
    if method == "GET":
        finish("gh: Not Found (HTTP 404)", 1)
    finish({"ok": True})

if method == "POST":
    number = max([issue["number"] for issue in here] + [0]) + 1
    serial = len(issues) + 1
    issue  = {
        "repository": repo,
        "number":     number,
        "id":         10000 + serial,
        "node_id":    f"I_737_{serial}",
        "html_url":   f"https://github.com/{repo}/issues/{number}",
        "title":      payload["title"],
        "body":       payload["body"],
        "state":      "open",
    }
    issues.append(issue)
    finish(issue)

if len(parts) == 4:
    query = parse_qs(url.query)
    assert query["state"] == ["all"] and query["since"]
    finish(sorted(here, key=lambda item: -item["number"]))

found = next(item for item in here if item["number"] == int(parts[4]))
if method == "PATCH":
    found.update(payload)
finish(found)
"""


# ---------------------------------------------------------------------------
# Step 1: budget (unattended task_extend_budget + backup approved_minutes)
# ---------------------------------------------------------------------------
def step_budget(
    budget_dir: str,
    evidence_dir: str,
    rt_python: str,
    gt: str,
    mcp_bin: str,
) -> int:
    """Verify 0.16.1 unattended task_extend_budget, guardrails, and GitHub backup rendering."""
    base     = Path(budget_dir).resolve()
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    iso_home = base / "iso-home"
    bin_dir  = base / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    gh_state = base / "fake-gh-state.json"
    gh_state.write_text(json.dumps({"issues": []}), encoding="utf-8")
    fake_gh  = bin_dir / "gh"
    fake_gh.write_text(f"#!{rt_python}\n{_FAKE_GH_SCRIPT}", encoding="utf-8")
    fake_gh.chmod(0o755)
    env = isolated_env(iso_home, extra_bin=bin_dir)
    env["FAKE_GH_STATE"] = str(gh_state)

    proj = base / "budget-project"
    if proj.exists():
        shutil.rmtree(proj)
    proj.mkdir(parents=True)

    c0, o0, e0 = run(
        [
            gt, "setup", "--project", str(proj), "--yes", "--init-git",
            "--role", "engineer=codex:model-a@write",
            "--backup-repo", "owner/verify-repo",
        ],
        base,
        env=env,
    )
    say(c0 == 0, f"initialized isolated budget-project ({one_line(o0 + e0, 120)})")

    agents_md = (proj / "AGENTS.md").read_text(encoding="utf-8")
    say(
        "task_extend_budget" in agents_md and "polling timer" in agents_md.lower(),
        "starter AGENTS.md includes no-polling-timer and inspect-before-extending guidance",
    )

    from graphtraj.configuration.project_configuration import (
        load_project_configuration,
        runner_directory,
    )
    from graphtraj.execution.runner_models import RunnerError
    from graphtraj.execution.runner_status import runtime_caller
    from graphtraj.interfaces import gateway
    from graphtraj.runtimes.codex.managed_session import native_operation_features

    cfg = load_project_configuration(proj)
    say(
        cfg.require_budget_approval is False,
        "default config.yml sets require_budget_approval=False (unattended)",
    )

    pre_prose = (
        "## Objective\n\n"
        "Preserve every byte of this prose—including Unicode (日本語 / 中文) and `code` blocks.\n"
    )
    reg_replies = mcp_exchange(mcp_bin, proj, env, [
        {
            "action":    "execute",
            "feature":   "task_register",
            "arguments": {
                "tasks": [
                    task_def("1", "budget-stage"),
                    task_def("2", "live-worker-task", parent_id="1", body=budgeted_body("engineer", "Run live benchmark.", 60)),
                    task_def("3", "pre-dispatch-task", parent_id="1", dependencies=["2"], body=budgeted_body("engineer", pre_prose.rstrip("\n"), 60)),
                ],
            },
        },
    ])
    (evidence / "mcp-register.json").write_text(json.dumps(reg_replies, indent=1), encoding="utf-8")
    say(
        not reg_replies[1]["result"]["isError"],
        "MCP task_register created Summary 1 and budgeted Tasks 2 (live) & 3 (pre-dispatch)",
    )

    # (a) Pre-dispatch extension via CLI --json preserving Markdown prose byte-for-byte.
    c_pre, o_pre, e_pre = run(
        [
            gt, "task", "extend-budget",
            "--task-id", "3",
            "--additional-minutes", "15",
            "--reason", "Reviewed test matrix; adding 15 minutes for extra boundary validation.",
            "--json",
        ],
        proj,
        env=env,
    )
    pre_doc = json.loads(o_pre) if c_pre == 0 and o_pre.strip() else {}
    (evidence / "cli-pre-dispatch.json").write_text(o_pre or e_pre, encoding="utf-8")
    say(
        c_pre == 0
        and pre_doc.get("mode") == "pre_dispatch"
        and pre_doc.get("initial_minutes") == 60
        and pre_doc.get("added_minutes") == 15
        and pre_doc.get("total_budget_minutes") == 75
        and pre_doc.get("extension_count") == 1,
        f"CLI pre-dispatch task extend-budget --json succeeded ({one_line(json.dumps(pre_doc), 140)})",
    )

    c_g3, o_g3, _ = run([gt, "task", "graph", "--details", "3", "--json"], proj, env=env)
    g3_body = json.loads(o_g3)["details"]["3"]["body"] if c_g3 == 0 else ""
    say(
        pre_prose in g3_body and "total: 75" in g3_body,
        "pre-dispatch extension updated front matter to 75 min and preserved Markdown prose byte-for-byte",
    )

    # (b) Placeholder-reason rejection on both CLI and real MCP stdio.
    c_bad_cli, o_bad_cli, e_bad_cli = run(
        [gt, "task", "extend-budget", "--task-id", "3", "--additional-minutes", "10", "--reason", "timeout"],
        proj,
        env=env,
    )
    bad_mcp = mcp_exchange(mcp_bin, proj, env, [
        {
            "action":    "execute",
            "feature":   "task_extend_budget",
            "arguments": {"task_id": "3", "additional_minutes": 10, "reason": "加时"},
        },
    ])[1]["result"]
    say(
        c_bad_cli != 0 and bad_mcp["isError"],
        f"placeholder reasons rejected on CLI ('timeout') and MCP ('加时') ({one_line(e_bad_cli, 120)})",
    )

    # (c) Live running Task hot-extension via real graphtraj-mcp stdio (no popup; concurrent notifications preserved).
    task2_dir   = proj / ".graphtraj" / "state" / "tasks" / "2-live-worker-task"
    budget_file = task2_dir / "execution-budget.yml"
    live_seed = {
        "task_id": "2",
        "budget": {
            "difficulty": "medium",
            "difficulty_reason": "Live test.",
            "execution_budget": {
                "estimated_minutes": {"total": 60},
                "planned_sessions":  {"engineer": 1},
                "correction_rounds": 2,
                "estimation_note":   "Live test.",
                "on_exceed":         "Inspect progress.",
            },
        },
        "started_at":        time.time() - 3300,
        "approved_minutes":  0,
        "allowance_minutes": 12.0,
        "stopped":           False,
        "notifications":     [{"kind": "planned_end", "at": 1700000000}],
        "stopping_checks":   [{"check": 1, "stopped": False}],
        "sessions":          {"engineer": ["2-live_worker_task-handover0-engineer@engineer"]},
    }
    budget_file.write_text(yaml.safe_dump(live_seed, sort_keys=False), encoding="utf-8")

    live_replies = mcp_exchange(mcp_bin, proj, env, [
        {
            "action":    "execute",
            "feature":   "task_extend_budget",
            "arguments": {
                "task_id":            "2",
                "additional_minutes": 30,
                "reason":             "Observed GPU benchmark at epoch 8/12 in session_read; 30 min needed to finish metrics.",
            },
        },
    ])
    (evidence / "mcp-live-extend.json").write_text(json.dumps(live_replies, indent=1), encoding="utf-8")
    live_res = live_replies[1]["result"]
    live_doc = live_res.get("structuredContent", {})
    on_disk  = yaml.safe_load(budget_file.read_text(encoding="utf-8"))
    say(
        not live_res["isError"]
        and live_doc.get("mode") == "live"
        and live_doc.get("previous_approved_minutes") == 0
        and live_doc.get("added_minutes") == 30
        and live_doc.get("total_budget_minutes") == 90
        and live_doc.get("extension_count") == 1
        and live_doc.get("stopped_cleared") is False
        and on_disk["notifications"] == live_seed["notifications"]
        and on_disk["stopping_checks"] == live_seed["stopping_checks"]
        and on_disk["sessions"] == live_seed["sessions"],
        "MCP live task_extend_budget applied +30 min unattended and preserved concurrent notifications/stopping_checks/sessions",
    )

    # (d) Live stopped Task extension with --resume clearing budget stop.
    on_disk["stopped"] = True
    budget_file.write_text(yaml.safe_dump(on_disk, sort_keys=False), encoding="utf-8")
    c_stp, o_stp, e_stp = run(
        [
            gt, "task", "extend-budget",
            "--task-id", "2",
            "--additional-minutes", "20",
            "--reason", "Confirmed phase 1 checkpoint saved; clearing budget stop for final validation.",
            "--resume",
            "--json",
        ],
        proj,
        env=env,
    )
    stp_doc   = json.loads(o_stp) if c_stp == 0 and o_stp.strip() else {}
    after_stp = yaml.safe_load(budget_file.read_text(encoding="utf-8"))
    say(
        c_stp == 0
        and stp_doc.get("stopped_cleared") is True
        and stp_doc.get("previous_approved_minutes") == 30
        and stp_doc.get("added_minutes") == 20
        and stp_doc.get("total_budget_minutes") == 110
        and stp_doc.get("extension_count") == 2
        and after_stp["stopped"] is False
        and after_stp["approved_minutes"] == 50,
        f"CLI live stopped task extend-budget --resume --json cleared stop and reached 110 min ({one_line(json.dumps(stp_doc), 140)})",
    )

    # (e) Bound child-agent authority-denied rejection (both gateway boundary and runtime_caller).
    child_denied_exc = False
    try:
        with runtime_caller(runner_directory(proj), "2-live_worker_task-handover0-engineer@engineer"):
            gateway.handle_request(
                {
                    "action":    "execute",
                    "feature":   "task_extend_budget",
                    "arguments": {
                        "task_id":            "2",
                        "additional_minutes": 10,
                        "reason":             "Child attempting self-extension without Main authority.",
                    },
                },
                cwd=proj,
            )
    except RunnerError as error:
        child_denied_exc = error.code == "authority-denied"
    say(
        child_denied_exc and "task_extend_budget" not in native_operation_features(),
        "bound child-agent task_extend_budget rejected with authority-denied and excluded from native_operation_features()",
    )

    # (f) GitHub Issue backup rendering +50 min approved via CLI --json.
    c_bk, o_bk, e_bk = run(
        [gt, "task", "backup", "--task-id", "2", "--no-overview", "--json"],
        proj,
        env=env,
    )
    bk_doc = json.loads(o_bk) if c_bk == 0 and o_bk.strip() else {}
    (evidence / "cli-backup-budget.json").write_text(o_bk or e_bk, encoding="utf-8")
    issues = json.loads(gh_state.read_text(encoding="utf-8"))["issues"]
    issue_body = issues[0]["body"] if issues else ""
    (evidence / "issue-2-body.md").write_text(issue_body, encoding="utf-8")
    say(
        c_bk == 0
        and bk_doc.get("outcome") == "created"
        and "`110 min` (`60 min` + `50 min` approved)" in issue_body
        and "Approved extension" in issue_body,
        "graphtraj task backup --json rendered '`110 min` (`60 min` + `50 min` approved)' and 'Approved extension' in Issue body",
    )
    return FAILED[0]


# ---------------------------------------------------------------------------
# Step 2: revision (export JSON -> python .replace() -> task_revise, partial patch, CLI --json)
# ---------------------------------------------------------------------------
def step_revision(
    revision_dir: str,
    evidence_dir: str,
    rt_python: str,
    gt: str,
    mcp_bin: str,
) -> int:
    """Verify 0.16.1 JSON revision export, zero-retype revise, partial revise, and CLI --json."""
    base     = Path(revision_dir).resolve()
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    iso_home = base / "iso-home"
    env      = isolated_env(iso_home)

    proj = base / "revision-project"
    if proj.exists():
        shutil.rmtree(proj)
    proj.mkdir(parents=True)

    c0, o0, e0 = run(
        [gt, "setup", "--project", str(proj), "--yes", "--init-git", "--role", "engineer=codex:model-a@write"],
        base,
        env=env,
    )
    say(c0 == 0, f"initialized isolated revision-project ({one_line(o0 + e0, 120)})")

    orig_body_2 = budgeted_body(
        "engineer",
        "## Scope\n\nImplement alpha pipeline.\nKeep untouched line verbatim.\n",
        total=60,
    )
    orig_body_3 = budgeted_body(
        "engineer",
        "## Scope\n\nVerify beta pipeline.\nKeep untouched beta line verbatim.\n",
        total=45,
    )
    batch_file = proj / "tmp" / "initial-tasks.json"
    batch_file.parent.mkdir(parents=True, exist_ok=True)
    batch_file.write_text(
        json.dumps(
            {
                "tasks": [
                    task_def("1", "rev-stage"),
                    task_def("2", "alpha-work", parent_id="1", body=orig_body_2),
                    task_def("3", "beta-work", parent_id="1", dependencies=["2"], body=orig_body_3),
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    c_reg, o_reg, e_reg = run([gt, "task", "register", "--task-file", str(batch_file)], proj, env=env)
    say(c_reg == 0, f"CLI task register accepted .json batch file ({one_line(o_reg + e_reg, 120)})")

    # (a) CLI --export-revision + --json -> Python .replace() -> MCP task_revise(arguments_file=...).
    export_rel = "tmp/rev-2.json"
    c_exp, o_exp, e_exp = run(
        [gt, "task", "graph", "--details", "2", "--export-revision", export_rel, "--json"],
        proj,
        env=env,
    )
    exp_doc = json.loads(o_exp) if c_exp == 0 and o_exp.strip() else {}
    exported_path = proj / export_rel
    exported_json = json.loads(exported_path.read_text(encoding="utf-8")) if exported_path.is_file() else {}
    (evidence / "exported-rev-2.json").write_text(
        exported_path.read_text(encoding="utf-8") if exported_path.is_file() else "",
        encoding="utf-8",
    )
    task2_item = (exported_json.get("tasks") or [{}])[0]
    forbidden_runtime_keys = {
        "status", "active", "worktree", "branch", "active_team_ordinal",
        "current_candidate", "children", "progress", "delivery", "ready", "outcome",
    }
    say(
        c_exp == 0
        and exp_doc.get("exported_file") == str(exported_path.resolve())
        and exported_path.is_file()
        and not (forbidden_runtime_keys & set(task2_item))
        and task2_item.get("task_id") == "2",
        "CLI task graph --export-revision --json wrote clean task_revise-compatible JSON without runtime fields",
    )

    # Local Python .replace() edit (0 lines of manual body retyping) + MCP arguments_file submit.
    raw_exported = exported_path.read_text(encoding="utf-8")
    exported_path.write_text(
        raw_exported.replace("Implement alpha pipeline.", "Implement alpha pipeline with caching."),
        encoding="utf-8",
    )
    rev_replies = mcp_exchange(mcp_bin, proj, env, [
        {
            "action":         "execute",
            "feature":        "task_revise",
            "arguments_file": export_rel,
        },
    ])
    (evidence / "mcp-revise-from-export.json").write_text(json.dumps(rev_replies, indent=1), encoding="utf-8")
    rev_res = rev_replies[1]["result"]
    c_g2, o_g2, _ = run([gt, "task", "graph", "--details", "2", "--json"], proj, env=env)
    g2_det = json.loads(o_g2)["details"]["2"] if c_g2 == 0 else {}
    say(
        not rev_res["isError"]
        and "Implement alpha pipeline with caching." in g2_det.get("body", "")
        and "Keep untouched line verbatim." in g2_det.get("body", ""),
        "zero-retype export -> Python .replace() -> MCP task_revise(arguments_file) succeeded",
    )

    # (b) MCP task_graph export_file + path-safety rejections (.graphtraj and ../escape).
    mcp_exp_replies = mcp_exchange(mcp_bin, proj, env, [
        {
            "action":    "execute",
            "feature":   "task_graph",
            "arguments": {"details": ["3"], "export_file": "tmp/mcp-rev-3.json"},
        },
        {
            "action":    "execute",
            "feature":   "task_graph",
            "arguments": {"details": ["3"], "export_file": ".graphtraj/leak.json"},
        },
        {
            "action":    "execute",
            "feature":   "task_graph",
            "arguments": {"details": ["3"], "export_file": "../escape.json"},
        },
    ])
    say(
        not mcp_exp_replies[1]["result"]["isError"]
        and (proj / "tmp/mcp-rev-3.json").is_file()
        and mcp_exp_replies[2]["result"]["isError"]
        and mcp_exp_replies[3]["result"]["isError"],
        "MCP task_graph export_file wrote tmp/mcp-rev-3.json and rejected .graphtraj and ../escape paths",
    )

    # (c) Partial-field task_revise (only task_id + current_definition + changed fields; no body resupplied) via CLI --json.
    c_g3, o_g3, _ = run([gt, "task", "graph", "--details", "3", "--json"], proj, env=env)
    g3_det = json.loads(o_g3)["details"]["3"]
    ev_note = proj / "tmp" / "partial-evidence.md"
    ev_note.write_text("Approved title and budget increment.\n", encoding="utf-8")
    partial_path = proj / "tmp" / "partial-rev-3.json"
    partial_path.write_text(
        json.dumps(
            {
                "product_preserving":  True,
                "caused_by_event_ids": [],
                "evidence_refs":       ["tmp/partial-evidence.md"],
                "reopen_task_ids":     [],
                "tasks": [
                    {
                        "task_id":            "3",
                        "current_definition": g3_det["current_definition"],
                        "title":              "Verify Task 3 (Partial Patched)",
                        "execution_budget_patch": {
                            "additional_minutes": 15,
                            "revision_reason":    "Added 15 minutes via partial execution_budget_patch.",
                        },
                    },
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    c_part, o_part, e_part = run(
        [gt, "task", "revise", "--revision-file", str(partial_path), "--json"],
        proj,
        env=env,
    )
    part_doc = json.loads(o_part) if c_part == 0 and o_part.strip() else {}
    c_g3b, o_g3b, _ = run([gt, "task", "graph", "--details", "3", "--json"], proj, env=env)
    g3_after = json.loads(o_g3b)["details"]["3"] if c_g3b == 0 else {}
    say(
        c_part == 0
        and part_doc.get("event") == "task-graph-revised"
        and g3_after.get("title") == "Verify Task 3 (Partial Patched)"
        and "total: 60" in g3_after.get("body", "")
        and "Keep untouched beta line verbatim." in g3_after.get("body", ""),
        "partial-field task_revise (--revision-file .json --json) updated title & execution_budget_patch preserving body prose",
    )

    # Stale current_definition on partial patch must be rejected.
    c_stale, _, e_stale = run(
        [gt, "task", "revise", "--revision-file", str(partial_path), "--json"],
        proj,
        env=env,
    )
    say(
        c_stale != 0 and "current_definition changed" in e_stale,
        f"stale partial task_revise rejected ({one_line(e_stale, 120)})",
    )

    # (d) Unified --json output across task {graph,members,update,complete}, runtimes, roles organize, worldline read + --*-file help.
    state_file = proj / "tmp" / "update-2.json"
    state_file.write_text(
        json.dumps(
            {
                "task_id":             "2",
                "status":              "ready",
                "active_team_ordinal": None,
                "worktree":            None,
                "branch":              None,
                "current_candidate":   None,
                "caused_by_event_ids": [],
                "evidence_refs":       ["tmp/partial-evidence.md"],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    c_upd, o_upd, _ = run([gt, "task", "update", "--state-file", str(state_file), "--json"], proj, env=env)
    upd_ok = c_upd == 0 and json.loads(o_upd).get("to_status") == "ready"

    # Complete Task 2, Task 3, then Summary 1 using .json completion files + --json output.
    comp_ok = True
    for tid in ("2", "3", "1"):
        c_d, o_d, _ = run([gt, "task", "graph", "--view", "full", "--details", tid, "--json"], proj, env=env)
        cur_def = json.loads(o_d)["details"][tid]["current_definition"]
        cf = proj / "tmp" / f"complete-{tid}.json"
        cf.write_text(
            json.dumps(
                {
                    "task_id":             tid,
                    "current_definition":  cur_def,
                    "reason":              f"Completed verification task {tid}.",
                    "caused_by_event_ids": [],
                    "evidence_refs":       ["tmp/partial-evidence.md"],
                    "cancelled_scope":     {},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        c_cmp, o_cmp, _ = run([gt, "task", "complete", "--completion-file", str(cf), "--json"], proj, env=env)
        comp_ok = comp_ok and c_cmp == 0 and json.loads(o_cmp).get("task_id") == tid

    c_mem, o_mem, _ = run([gt, "task", "members", "--json"], proj, env=env)
    c_rt, o_rt, _   = run([gt, "runtimes", "--json"], proj, env=env)
    c_rol, o_rol, _ = run([gt, "roles", "organize", "--json"], proj, env=env)
    c_wl, o_wl, _   = run([gt, "worldline", "read", "--json"], proj, env=env)

    mem_ok = c_mem == 0 and isinstance(json.loads(o_mem), dict)
    rt_ok  = c_rt == 0 and "runtimes" in json.loads(o_rt)
    rol_ok = c_rol == 0 and "roles" in json.loads(o_rol)
    wl_ok  = c_wl == 0 and isinstance(json.loads(o_wl).get("events"), list)
    say(
        upd_ok and comp_ok and mem_ok and rt_ok and rol_ok and wl_ok,
        f"CLI --json valid across update={upd_ok} complete={comp_ok} members={mem_ok} runtimes={rt_ok} roles={rol_ok} worldline={wl_ok}",
    )

    help_checks = []
    for subcmd in (
        ["task", "register", "--help"],
        ["task", "revise", "--help"],
        ["task", "complete", "--help"],
        ["task", "update", "--help"],
        ["roles", "organize", "--help"],
        ["worldline", "append", "--help"],
    ):
        ch, oh, _ = run([gt, *subcmd], proj, env=env)
        help_checks.append(ch == 0 and ".json" in oh and ".yml" in oh)
    say(
        all(help_checks),
        f"CLI --*-file --help clarifies both .json and .yml/.yaml support ({sum(help_checks)}/{len(help_checks)})",
    )
    return FAILED[0]


def main() -> int:
    """Dispatch the requested verify-737 step."""
    if len(sys.argv) < 2:
        print("FAIL usage: v737.py <budget|revision> ...", flush=True)
        return 2
    step = sys.argv[1]
    if step == "budget":
        return 1 if step_budget(*sys.argv[2:7]) else 0
    if step == "revision":
        return 1 if step_revision(*sys.argv[2:7]) else 0
    print(f"FAIL unknown step: {step}", flush=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
