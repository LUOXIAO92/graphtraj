"""End-to-end verification helper for graphtraj 0.16.2 | graftling 0.14.5.

Invoked by ``scripts/verify-742/steps.zsh`` with the upgraded ``.venv-runtime``
Python (``-I``). Prints ``PASS <msg>``, ``FAIL <msg>``, or ``FACT <msg>``
lines for the shell harness to summarize. Never writes user home directories
or Harness production state.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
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


def isolated_env(iso_home: Path, extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a clean environment whose HOME and git config stay inside ``iso_home``."""
    iso_home.mkdir(parents=True, exist_ok=True)
    gitconfig = iso_home / "gitconfig"
    if not gitconfig.exists():
        gitconfig.write_text(
            "[user]\n\tname = Verify Tester\n\temail = verify@example.invalid\n"
            "[init]\n\tdefaultBranch = main\n",
            encoding="utf-8",
        )
    env = {
        "HOME":                str(iso_home),
        "USER":                "verify-tester",
        "PATH":                os.pathsep.join(["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]),
        "TERM":                "xterm",
        "TMPDIR":              os.environ.get("TMPDIR", "/tmp"),
        "LANG":                "en_US.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL":   str(gitconfig),
        "GIT_TERMINAL_PROMPT": "0",
    }
    if extra_env:
        env.update(extra_env)
    return env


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
                "clientInfo":      {"name": "v742", "version": "0.16.2"},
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


def _exited_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _init_project(project: Path, env: dict[str, str]) -> tuple[Path, Path, str]:
    """Initialize a clean Git + GraphTraj project with one active Team and committed result."""
    from graphtraj.configuration.project_configuration import (
        default_configuration_content,
        load_project_configuration,
        runner_directory,
    )
    from graphtraj.graph.delivery_state import apply_delivery_state_request
    from graphtraj.graph.task_graph import register_task

    project.mkdir(parents=True, exist_ok=True)
    for args in (
        ["git", "init", "-q"],
        ["git", "commit", "--allow-empty", "-q", "-m", "Init"],
    ):
        rc, out, err = run(args, project, env=env)
        assert rc == 0, out + err

    (project / ".graphtraj").mkdir(exist_ok=True)
    (project / ".graphtraj" / "config.yml").write_text(
        default_configuration_content(project, project), encoding="utf-8",
    )
    (project / ".graphtraj" / "roles.yml").write_text(
        yaml.safe_dump({
            "roles":     {"engineer": {"runtime": "claude", "model": "verify-model"}},
            "role_tree": {"engineer": {}},
        }),
        encoding="utf-8",
    )
    cfg = load_project_configuration(project)
    cfg.integration_worktree.parent.mkdir(parents=True, exist_ok=True)
    rc, out, err = run(
        ["git", "worktree", "add", "-q", "-b", "dev", str(cfg.integration_worktree)],
        project,
        env=env,
    )
    assert rc == 0, out + err

    body = (
        "---\n"
        "difficulty: medium\n"
        "difficulty_reason: Verification task.\n"
        "execution_budget:\n"
        "  estimated_minutes:\n"
        "    total: 30\n"
        "  planned_sessions:\n"
        "    engineer: 1\n"
        "  correction_rounds: 2\n"
        "  estimation_note: Verification.\n"
        "  on_exceed: Report progress.\n"
        "---\n"
        "Deliver verification artifact.\n"
    )
    task_dir = register_task(
        cfg.state,
        cfg.harness_root,
        {
            "schema_version":       2,
            "task_id":              "101",
            "task_name":            "verify-task",
            "source":               "local:verify-101",
            "title":                "Verify Task 101",
            "body":                 body,
            "dependencies":         [],
            "dependency_artifacts": {},
            "parent_id":            None,
            "disposition":          "active",
            "replaced_by":          [],
            "retirement_reason":    None,
        },
    )
    wt = cfg.agent_worktrees / "101-verify-task"
    wt.parent.mkdir(parents=True, exist_ok=True)
    rc, out, err = run(["git", "worktree", "add", "-q", "-b", "agent/101-verify-task", str(wt)], project, env=env)
    assert rc == 0, out + err
    (wt / "deliverable.txt").write_text("verified deliverable\n", encoding="utf-8")
    run(["git", "add", "deliverable.txt"], wt, env=env)
    run(["git", "commit", "-q", "-m", "Deliverable"], wt, env=env)
    _, commit_out, _ = run(["git", "rev-parse", "HEAD"], wt, env=env)
    commit = commit_out.strip()

    from graphtraj.graph.delivery_worldline import read_worldline
    from graphtraj.graph.task_graph import update_task_state

    ev_ref = (task_dir / "task.yml").relative_to(cfg.harness_root).as_posix()
    cause = read_worldline(cfg.state, cfg.harness_root)[-1]["event_id"]
    ready_ev = update_task_state(
        cfg.state,
        cfg.harness_root,
        {
            "task_id": "101", "status": "ready", "active_team_ordinal": None,
            "worktree": None, "branch": None, "current_candidate": None,
            "caused_by_event_ids": [cause], "evidence_refs": [ev_ref],
        },
    )

    runner = runner_directory(project)
    alias  = "101-verify_task-handover0-engineer@eng"
    team_req = {
        "phase": "start", "task_id": "101",
        "worktree": wt.relative_to(cfg.harness_root).as_posix(),
        "branch": "agent/101-verify-task",
        "members": {"eng": {"role": "engineer", "session_ref": alias}},
        "caused_by_event_ids": [ready_ev["event_id"]],
        "evidence_refs": [ev_ref],
    }
    apply_delivery_state_request(cfg.state, cfg.harness_root, team_req, team_req)

    from graphtraj.execution.runner_results import assign_session_reports

    trace_file = task_dir / "teams" / "1" / "traces" / alias / "events.jsonl"
    trace_file.parent.mkdir(parents=True, exist_ok=True)
    trace_file.write_text("", encoding="utf-8")
    sess_dir = runner / "sessions" / alias
    sess_dir.mkdir(parents=True, exist_ok=True)
    mapping = {
        "alias": alias, "runtime": "claude", "session": "claude-verify-member-1",
        "task_id": "101", "team_generation": 1, "role": "engineer", "parent": None,
        "retained_batch_file": "batch.yml", "worktree_path": str(wt),
        "trace_file": str(trace_file), "worker_pid": _exited_pid(), "runtime_pid": _exited_pid(),
        "report_files": [str(path) for path in assign_session_reports("engineer", alias, 1, 1)],
    }
    (sess_dir / "mapping.yml").write_text(yaml.safe_dump(mapping), encoding="utf-8")
    (sess_dir / "session.yml").write_text(yaml.safe_dump({"alias": alias, "session": mapping["session"]}), encoding="utf-8")
    (sess_dir / "launch.yml").write_text(yaml.safe_dump({"operation": "launch", "mapping": mapping}), encoding="utf-8")
    (sess_dir / "execution.yml").write_text(yaml.safe_dump({"outcome": "completed", "terminal_confirmed": True}), encoding="utf-8")
    return runner, task_dir, commit


def check_retire678(work: Path, evidence: Path, py_bin: str, gt_bin: str, mcp_bin: str) -> None:
    """Verify #678 undecided retire refusal, retired-member decide recovery, and compact worldline_append."""
    from graphtraj.configuration.project_configuration import load_project_configuration
    from graphtraj.execution.runner_models import PUBLIC_ERROR_CODES, RunnerError
    from graphtraj.execution.runner_results import decide_session_result, submit_session_result
    from graphtraj.execution.runner_retirement import retire_session
    from graphtraj.execution.runner_status import runtime_caller
    from graphtraj.graph.delivery_state import apply_delivery_state_request
    from graphtraj.graph.delivery_worldline import read_worldline

    iso_home = work / "home"
    env      = isolated_env(iso_home)

    # Scenario A: retire refused with undecided-submission; retired member recovered via decide_result (accepted).
    proj_a = work / "proj-accept"
    runner_a, task_dir_a, commit_a = _init_project(proj_a, env)
    alias = "101-verify_task-handover0-engineer@eng"
    with runtime_caller(runner_a, alias):
        sub_a = submit_session_result(commit_a, ["deliverable.txt"], [], "Ready for review.", [], proj_a)
    say(bool(sub_a.get("event_id")), "submitted result for #678 accept scenario")

    try:
        with runtime_caller(runner_a, None):
            retire_session(alias, proj_a)
        say(False, "retire while undecided must fail with undecided-submission")
    except RunnerError as error:
        doc = error.as_document()
        say(
            error.code == "undecided-submission" and doc["code"] == "undecided-submission"
            and "undecided-submission" in PUBLIC_ERROR_CODES,
            f"retire refused with public code undecided-submission ({doc['code']})",
        )

    # Simulate pre-existing retired member (moved to trace/runner) -> direct Main recovers with decide_result accepted.
    sess_dir_a = runner_a / "sessions" / alias
    mapping_a  = yaml.safe_load((sess_dir_a / "mapping.yml").read_text(encoding="utf-8"))
    rec_a      = yaml.safe_load((sess_dir_a / "session.yml").read_text(encoding="utf-8"))
    rec_a["retirement"] = {"member": "eng", "mapping": mapping_a}
    (sess_dir_a / "session.yml").write_text(yaml.safe_dump(rec_a), encoding="utf-8")
    (sess_dir_a / "mapping.yml").unlink()
    retained_a = Path(mapping_a["trace_file"]).parent / "runner"
    sess_dir_a.rename(retained_a)
    cfg_a = load_project_configuration(proj_a)
    ret_req = {
        "phase": "retire-member", "task_id": "101", "member": "eng", "session_ref": alias,
        "caused_by_event_ids": [sub_a["event_id"]],
        "evidence_refs": [(retained_a / "session.yml").relative_to(cfg_a.harness_root).as_posix()],
    }
    apply_delivery_state_request(cfg_a.state, cfg_a.harness_root, ret_req, ret_req)

    ev_ref = (retained_a / "session.yml").relative_to(cfg_a.harness_root).as_posix()
    with runtime_caller(runner_a, None):
        dec_a = decide_session_result(sub_a["event_id"], commit_a, "accepted", "Verified accepted.", [ev_ref], proj_a)
    task_yml_a = yaml.safe_load((task_dir_a / "task.yml").read_text(encoding="utf-8"))
    say(
        dec_a.get("event") == "team-round-accepted" and task_yml_a["status"] == "awaiting-integration",
        f"retired member decide_result(accepted) recovered Task to {task_yml_a['status']}",
    )

    # Scenario B: retired member recovered via decide_result(rejected) -> Task transitions to reworking.
    proj_b = work / "proj-reject"
    runner_b, task_dir_b, commit_b = _init_project(proj_b, env)
    with runtime_caller(runner_b, alias):
        sub_b = submit_session_result(commit_b, ["deliverable.txt"], [], "Candidate B.", [], proj_b)
    sess_dir_b = runner_b / "sessions" / alias
    mapping_b  = yaml.safe_load((sess_dir_b / "mapping.yml").read_text(encoding="utf-8"))
    rec_b      = yaml.safe_load((sess_dir_b / "session.yml").read_text(encoding="utf-8"))
    rec_b["retirement"] = {"member": "eng", "mapping": mapping_b}
    (sess_dir_b / "session.yml").write_text(yaml.safe_dump(rec_b), encoding="utf-8")
    (sess_dir_b / "mapping.yml").unlink()
    retained_b = Path(mapping_b["trace_file"]).parent / "runner"
    sess_dir_b.rename(retained_b)
    cfg_b = load_project_configuration(proj_b)
    ret_req_b = {
        "phase": "retire-member", "task_id": "101", "member": "eng", "session_ref": alias,
        "caused_by_event_ids": [sub_b["event_id"]],
        "evidence_refs": [(retained_b / "session.yml").relative_to(cfg_b.harness_root).as_posix()],
    }
    apply_delivery_state_request(cfg_b.state, cfg_b.harness_root, ret_req_b, ret_req_b)
    ev_ref_b = (retained_b / "session.yml").relative_to(cfg_b.harness_root).as_posix()
    with runtime_caller(runner_b, None):
        dec_b = decide_session_result(sub_b["event_id"], commit_b, "rejected", "Needs revision.", [ev_ref_b], proj_b)
    task_yml_b = yaml.safe_load((task_dir_b / "task.yml").read_text(encoding="utf-8"))
    say(
        dec_b.get("event") == "team-round-implementation-rejected" and task_yml_b["status"] == "reworking",
        f"retired member decide_result(rejected) transitioned Task to {task_yml_b['status']}",
    )

    # Scenario C: compact worldline_append receipt via real installed graphtraj-mcp and CLI.
    (proj_a / "note.md").write_text("evidence note\n", encoding="utf-8")
    long_payload = "Long input payload " * 60
    replies = mcp_exchange(
        mcp_bin,
        proj_a,
        env,
        [
            {
                "action": "execute", "feature": "worldline_append",
                "arguments": {
                    "event": {
                        "event": "verify-decision", "caused_by_event_ids": [],
                        "evidence_refs": ["note.md"], "decision": "keep-compact", "detail": long_payload,
                    },
                },
            },
        ],
    )
    mcp_res = replies[1]["result"]
    mcp_doc = mcp_res["structuredContent"]
    say(
        not mcp_res["isError"] and set(mcp_doc) == {"event_id", "captured_at", "event"}
        and "detail" not in mcp_doc and "decision" not in mcp_doc,
        f"MCP worldline_append returned compact receipt keys {sorted(mcp_doc)}",
    )

    ev_file = proj_a / "cli-event.json"
    ev_file.write_text(json.dumps({
        "event": "verify-task-note", "task_id": "101",
        "caused_by_event_ids": [mcp_doc["event_id"]], "evidence_refs": ["note.md"],
        "summary": long_payload,
    }), encoding="utf-8")
    rc, out, err = run([gt_bin, "worldline", "append", "--event-file", str(ev_file)], proj_a, env=env)
    cli_doc = yaml.safe_load(out) if rc == 0 else {}
    say(
        rc == 0 and set(cli_doc) == {"event_id", "captured_at", "event", "task_id"}
        and cli_doc.get("task_id") == "101" and "summary" not in cli_doc,
        f"CLI worldline append returned compact receipt with task_id ({sorted(cli_doc)})",
    )

    stored = read_worldline(cfg_a.state, cfg_a.harness_root)
    say(
        stored[-2].get("detail") == long_payload and stored[-1].get("summary") == long_payload,
        "full worldline event fields persisted on disk and readable via worldline_read",
    )
    (evidence / "retire678.json").write_text(
        json.dumps({"mcp_receipt": mcp_doc, "cli_receipt": cli_doc}, indent=2), encoding="utf-8",
    )


def check_isolation(work: Path, evidence: Path, py_bin: str, gt_bin: str, mcp_bin: str) -> None:
    """Verify wakeup cap, retirement/checker native cleanup, and fail-closed sessions clean."""
    import graftling
    from graphtraj.configuration.project_configuration import (
        default_configuration_content,
        load_project_configuration,
        runner_directory,
    )
    from graphtraj.execution.main_continuity import claim_main
    from graphtraj.execution.main_finalize_quiet import (
        MAX_IDENTICAL_PREFILTER_WAKEUPS,
        prefilter_decision,
    )
    from graphtraj.execution.runner_retirement import retire_stopped_session
    from graphtraj.execution.session_cleanup import clean_native_sessions
    from graphtraj.graph.delivery_worldline import append_project_worldline_event
    from graphtraj.workspace.runner_project import discover_project

    iso_home = work / "home"
    claude_home = iso_home / ".claude"
    codex_home  = iso_home / ".codex"
    dsh_home    = iso_home / ".dsh"
    pi_home     = iso_home / ".pi" / "agent"
    ag_child    = iso_home / ".gemini" / "graftling-children"
    ag_default  = iso_home / ".gemini" / "antigravity-cli"
    env = isolated_env(iso_home, {
        "CLAUDE_CONFIG_DIR":   str(claude_home),
        "CODEX_HOME":          str(codex_home),
        "DSH_HOME":            str(dsh_home),
        "PI_CODING_AGENT_DIR": str(pi_home),
    })

    # 1. Verify graftling 0.14.5 cleanup_native_session preserves Session v5 archive.
    v5_dir = work / "v5-test" / "sessions" / ("c" * 64)
    v5_dir.mkdir(parents=True)
    v5_file = v5_dir / "session.jsonl"
    v5_file.write_text('{"archiveVersion":1,"header":{"version":5,"id":"' + "c" * 64 + '"}}\n', encoding="utf-8")
    v5_res = graftling.cleanup_native_session("pi", "sess-v5-guard", runtime_home=pi_home, session_file=v5_file)
    say(
        v5_res["status"] == "already_absent" and v5_file.is_file(),
        "graftling.cleanup_native_session preserves normalized Session v5 archive",
    )

    # 2. Verify completion-check pre-filter wakeup cap (2) + suppression + state-change reset.
    proj_w = work / "proj-wakeup"
    (proj_w / ".graphtraj").mkdir(parents=True)
    (proj_w / ".graphtraj" / "config.yml").write_text(default_configuration_content(proj_w, proj_w), encoding="utf-8")
    cfg_w = load_project_configuration(proj_w)
    binding_dir = runner_directory(proj_w) / "main-sessions" / "finalize_verify"
    binding_dir.mkdir(parents=True)
    transcript = work / "claude-main.jsonl"
    transcript.write_text(
        json.dumps({"type": "user", "sessionId": "main-s1", "uuid": "u1", "message": {"content": "hello"}}) + "\n",
        encoding="utf-8",
    )
    binding = {"runtime": "claude", "session": "main-s1", "cwd": str(proj_w), "summary_issue": "101"}
    context = {"transcript_path": str(transcript), "offset": transcript.stat().st_size}
    gated   = {
        "outcome": "completed", "decided_before_fork": True,
        "output": json.dumps({"status": "actionable", "conclusion": "Decide result.", "reason": "Undecided.", "nodes": ["101"]}),
        "pending_requests": [], "pending_submissions": [{"alias": "a1", "task_id": "101", "team_ordinal": 1, "round": 1, "submission_id": "sub1", "candidate": "c1"}],
    }
    w1 = prefilter_decision(binding_dir, binding, context, dict(gated))
    w2 = prefilter_decision(binding_dir, binding, context, dict(gated))
    w3 = prefilter_decision(binding_dir, binding, context, dict(gated))
    # New Worldline event resets the counter -> next wakeup fires again.
    append_project_worldline_event(cfg_w.state, cfg_w.harness_root, {
        "event": "verify-progress", "caused_by_event_ids": [], "evidence_refs": [],
    })
    w4 = prefilter_decision(binding_dir, binding, context, dict(gated))
    say(
        MAX_IDENTICAL_PREFILTER_WAKEUPS == 2
        and w1 is not None and w1.get("outcome") == "completed"
        and w2 is not None and w2.get("outcome") == "completed"
        and w3 is None
        and w4 is not None and w4.get("outcome") == "completed",
        "prefilter wakeup cap delivers 2 identical wakeups, suppresses 3rd, and resets on Worldline change",
    )

    # 3. Verify retire_stopped_session cleans native child session while preserving traces & Session v5 archive.
    proj_r = work / "proj-retire-clean"
    runner_r, _task_dir_r, _commit_r = _init_project(proj_r, env)
    child_native = claude_home / "projects" / "verify" / "claude-verify-member-1.jsonl"
    child_native.parent.mkdir(parents=True, exist_ok=True)
    child_native.write_text('{"type":"user","sessionId":"claude-verify-member-1"}\n', encoding="utf-8")
    keep_user = claude_home / "projects" / "verify" / "claude-user-keep-retire.jsonl"
    keep_user.write_text('{"type":"user","sessionId":"claude-user-keep-retire"}\n', encoding="utf-8")
    old_claude_env = os.environ.get("CLAUDE_CONFIG_DIR")
    os.environ["CLAUDE_CONFIG_DIR"] = str(claude_home)
    try:
        ret_doc = retire_stopped_session(discover_project(proj_r, require_clean_integration=False), "101-verify_task-handover0-engineer@eng")
    finally:
        if old_claude_env is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = old_claude_env
    say(
        ret_doc["retire_status"] == "retired" and not child_native.exists() and keep_user.is_file(),
        "retire_stopped_session cleaned retired child native session and preserved unrelated user transcript",
    )

    # 4. Verify CLI `graphtraj sessions clean` & MCP `session_cleanup` across all 5 runtimes in isolated homes.
    proj_c = work / "proj-clean"
    (proj_c / ".graphtraj").mkdir(parents=True)
    (proj_c / ".graphtraj" / "config.yml").write_text(default_configuration_content(proj_c, proj_c), encoding="utf-8")
    cfg_c    = load_project_configuration(proj_c)
    runner_c = runner_directory(proj_c)

    # Main sessions (protected)
    m_dir = runner_c / "main-sessions" / "finalize_main"
    m_dir.mkdir(parents=True)
    (m_dir / "session.yml").write_text(yaml.safe_dump({"runtime": "antigravity", "session": "ag-main-keep"}), encoding="utf-8")
    claim_main(runner_c, {"runtime": "codex", "session": "codex-main-keep"}, "codex:SessionStart")

    # Completed check record (eligible)
    chk = m_dir / "checks" / "chk1"
    chk.mkdir(parents=True)
    (chk / "session.yml").write_text(yaml.safe_dump({"runtime": "claude", "session": "claude-chk-old"}), encoding="utf-8")
    (chk / "execution.yml").write_text(yaml.safe_dump({"outcome": "completed"}), encoding="utf-8")

    # Retired member (eligible) + active unfinished Task member (protected)
    t_active = cfg_c.state / "tasks" / "200-active"
    t_active.mkdir(parents=True)
    wt_active = proj_c / ".graphtraj" / "worktrees" / "200-active"
    wt_active.mkdir(parents=True)
    (t_active / "task.yml").write_text(yaml.safe_dump({
        "task_id": "200", "task_name": "active", "status": "implementing",
        "disposition": "active", "worktree": ".graphtraj/worktrees/200-active",
    }), encoding="utf-8")
    s_active = runner_c / "sessions" / "200-active-handover0-eng@eng"
    s_active.mkdir(parents=True)
    (s_active / "mapping.yml").write_text(yaml.safe_dump({
        "alias": "200-active-handover0-eng@eng", "runtime": "claude", "session": "claude-active-keep",
        "task_id": "200", "worker_pid": _exited_pid(), "runtime_pid": _exited_pid(),
    }), encoding="utf-8")

    s_ret = runner_c / "sessions" / "199-done-handover0-eng@eng"
    s_ret.mkdir(parents=True)
    (s_ret / "session.yml").write_text(yaml.safe_dump({
        "alias": "199-done-handover0-eng@eng",
        "retirement": {"member": "eng", "mapping": {
            "alias": "199-done-handover0-eng@eng", "runtime": "antigravity",
            "session": "ag-retired-child", "task_id": "199",
        }},
    }), encoding="utf-8")

    # Seed isolated native files:
    # - Antigravity: main (protected), user (protected), checker prefix (eligible), probe prefix (eligible), retired child (eligible)
    for app_dir, sid, ws in (
        (ag_default, "ag-main-keep",       "/tmp/project"),
        (ag_default, "ag-user-personal",   "/tmp/personal"),
        (ag_default, "ag-checker-orphan",  "/tmp/graphtraj-antigravity-checker-tmp1"),
        (ag_default, "ag-probe-orphan",    "/tmp/graftling-agy-models-tmp2"),
        (ag_child,   "ag-retired-child",   "/tmp/worktree"),
    ):
        (app_dir / "brain" / sid).mkdir(parents=True, exist_ok=True)
        (app_dir / "conversations").mkdir(parents=True, exist_ok=True)
        (app_dir / "conversations" / f"{sid}.pb").write_bytes(b"pb")
        (app_dir / "annotations").mkdir(parents=True, exist_ok=True)
        (app_dir / "annotations" / f"{sid}.pbtxt").write_text(f'workspace: "{ws}"\n', encoding="utf-8")

    # - Claude: completed check (eligible), active member (protected), user (protected)
    for sid in ("claude-chk-old", "claude-active-keep", "claude-user-personal"):
        p = claude_home / "projects" / "p1" / f"{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"type": "user", "sessionId": sid}) + "\n", encoding="utf-8")

    # - Codex: main (protected), user (protected)
    for sid in ("codex-main-keep", "codex-user-personal"):
        p = codex_home / "sessions" / f"rollout-{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"type": "session_meta", "payload": {"id": sid, "cwd": "/tmp/user"}}) + "\n", encoding="utf-8")

    # - DSH & Pi: retired swarm records (eligible) + user conversations (protected)
    swarm_agents = proj_c / ".graphtraj" / "swarm" / "control" / "agents"
    swarm_agents.mkdir(parents=True, exist_ok=True)
    (swarm_agents / "agent-dsh-old.json").write_text(json.dumps({
        "agent": "agent-dsh-old", "runtime": "dsh", "session": "dsh-retired-1", "retired_at": "2026-12-23T09:00:00Z",
    }), encoding="utf-8")
    (swarm_agents / "agent-pi-old.json").write_text(json.dumps({
        "agent": "agent-pi-old", "runtime": "pi", "session": "pi-retired-1", "retired_at": "2026-12-23T09:00:00Z",
    }), encoding="utf-8")
    for sid in ("dsh-retired-1", "dsh-user-personal"):
        p = dsh_home / "sessions" / f"{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"session_id": sid}) + "\n", encoding="utf-8")
    for sid in ("pi-retired-1", "pi-user-personal"):
        p = pi_home / "sessions" / "demo" / f"2026_{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"type": "session", "id": sid, "cwd": "/tmp/user"}) + "\n", encoding="utf-8")

    # Conflicting CLI flags refused (exit 2).
    rc_bad, _, _ = run([gt_bin, "sessions", "clean", "--apply", "--dry-run"], proj_c, env=env)
    say(rc_bad == 2, "CLI graphtraj sessions clean rejects conflicting --apply --dry-run (exit 2)")

    # CLI dry-run preview (--dry-run --json) matches exact 6 eligible sessions, deletes nothing.
    rc_dry, out_dry, err_dry = run([gt_bin, "sessions", "clean", "--dry-run", "--json"], proj_c, env=env)
    dry_doc = json.loads(out_dry) if rc_dry == 0 else {}
    want_ids = {
        "ag-checker-orphan", "ag-probe-orphan", "ag-retired-child",
        "claude-chk-old", "dsh-retired-1", "pi-retired-1",
    }
    got_ids = {c["session_id"] for c in dry_doc.get("candidates", [])}
    say(
        rc_dry == 0 and dry_doc.get("mode") == "dry_run" and got_ids == want_ids
        and (ag_default / "brain" / "ag-checker-orphan").is_dir(),
        f"CLI sessions clean --dry-run --json matched {len(got_ids)}/6 attributed sessions without deleting",
    )

    # MCP session_cleanup (default apply=False) previews; apply=True cleans claude/dsh/pi only when filtered.
    mcp_replies = mcp_exchange(
        mcp_bin,
        proj_c,
        env,
        [
            {"action": "execute", "feature": "session_cleanup", "arguments": {"runtimes": ["claude", "dsh", "pi"]}},
            {"action": "execute", "feature": "session_cleanup", "arguments": {"apply": True, "runtimes": ["claude", "dsh", "pi"]}},
        ],
    )
    mcp_dry_doc   = mcp_replies[1]["result"]["structuredContent"]
    mcp_apply_doc = mcp_replies[2]["result"]["structuredContent"]
    say(
        not mcp_replies[1]["result"]["isError"] and mcp_dry_doc["mode"] == "dry_run"
        and mcp_dry_doc["summary"]["matched"] == 3,
        "MCP session_cleanup defaults to dry-run preview (3 matched for claude/dsh/pi)",
    )
    say(
        not mcp_replies[2]["result"]["isError"] and mcp_apply_doc["summary"]["cleaned"] == 3
        and not (claude_home / "projects" / "p1" / "claude-chk-old.jsonl").exists()
        and not (dsh_home / "sessions" / "dsh-retired-1.jsonl").exists()
        and not (pi_home / "sessions" / "demo" / "2026_pi-retired-1.jsonl").exists(),
        "MCP session_cleanup(apply=True) cleaned attributed claude/dsh/pi sessions",
    )

    # CLI --apply --json cleans remaining Antigravity attributed sessions (isolated homes so no host agy touched).
    ag_apply = clean_native_sessions(
        proj_c,
        apply=True,
        runtimes=["antigravity"],
        runtime_homes={"antigravity": [ag_child, ag_default]},
    )
    say(
        ag_apply["summary"]["cleaned"] == 3
        and not (ag_default / "brain" / "ag-checker-orphan").exists()
        and not (ag_default / "brain" / "ag-probe-orphan").exists()
        and not (ag_child / "brain" / "ag-retired-child").exists(),
        "fail-closed antigravity cleanup removed checker/probe/retired child sessions",
    )

    # Verify EVERY Main, active member, and unattributed user conversation is still 100% intact!
    prot_ok = all((
        (ag_default / "brain" / "ag-main-keep").is_dir(),
        (ag_default / "brain" / "ag-user-personal").is_dir(),
        (claude_home / "projects" / "p1" / "claude-active-keep.jsonl").is_file(),
        (claude_home / "projects" / "p1" / "claude-user-personal.jsonl").is_file(),
        (codex_home / "sessions" / "rollout-codex-main-keep.jsonl").is_file(),
        (codex_home / "sessions" / "rollout-codex-user-personal.jsonl").is_file(),
        (dsh_home / "sessions" / "dsh-user-personal.jsonl").is_file(),
        (pi_home / "sessions" / "demo" / "2026_pi-user-personal.jsonl").is_file(),
    ))
    say(prot_ok, "all Main, active-member, and unattributed user conversations remained untouched")

    # Repeat CLI --apply --json is idempotent (0 candidates remaining).
    rc_rep, out_rep, _ = run([gt_bin, "sessions", "clean", "--apply", "--json"], proj_c, env=env)
    rep_doc = json.loads(out_rep) if rc_rep == 0 else {}
    say(
        rc_rep == 0 and rep_doc.get("summary", {}).get("matched") == 0,
        "repeat CLI sessions clean --apply --json is idempotent (0 remaining)",
    )
    (evidence / "isolation.json").write_text(
        json.dumps({"dry_run": dry_doc, "ag_apply": ag_apply, "repeat": rep_doc}, indent=2),
        encoding="utf-8",
    )


def main() -> int:
    if len(sys.argv) < 7:
        print("FAIL usage: v742.py <retire678|isolation> <work> <evidence> <py> <gt> <mcp>")
        return 2
    step, work, evidence, py_bin, gt_bin, mcp_bin = (
        sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], sys.argv[5], sys.argv[6],
    )
    if step == "retire678":
        check_retire678(work, evidence, py_bin, gt_bin, mcp_bin)
    elif step == "isolation":
        check_isolation(work, evidence, py_bin, gt_bin, mcp_bin)
    else:
        print(f"FAIL unknown step: {step}")
        return 2
    return 0 if FAILED[0] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
