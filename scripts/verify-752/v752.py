"""End-to-end verification helper for graphtraj 0.16.4 | graftling 0.14.7.

Invoked by ``scripts/verify-752/steps.zsh`` with the upgraded ``.venv-runtime``
Python (``-I``). Prints ``PASS <msg>``, ``FAIL <msg>``, or ``FACT <msg>``
lines for the shell harness to summarize. Never writes user home directories
or Harness production state.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Any
from uuid import uuid4

import yaml


FAILED = [0]

# Self-contained stub `agy` strictly simulating Linux/WSL2 default-store-only
# authentication: an auth file exists ONLY inside `~/.gemini/antigravity-cli/`
# (unless explicitly seeded in `graftling-children` for the legacy standby
# resume check), and any `session/new` or `session/load` whose app-data dir
# lacks `auth.json` fails immediately with `Authentication required`.
_FAKE_AGY_SCRIPT = """import json, os, sys, uuid
from pathlib import Path

args = sys.argv[1:]
state = Path(args.pop(args.index("--state") + 1))
args.remove("--state")
state.mkdir(parents=True, exist_ok=True)
with (state / "calls.jsonl").open("a", encoding="utf-8") as stream:
    stream.write(json.dumps({"argv": args, "env_names": sorted(os.environ)}) + "\\n")

if args[:2] == ["conversations", "clean"]:
    removed = 0
    for sid in [part for part in args[2:] if not part.startswith("-")]:
        conv = Path.home() / ".gemini" / "antigravity-cli" / "conversations" / f"{sid}.pb"
        if conv.is_file():
            conv.unlink()
            removed += 1
    print(f"Deleted {removed} conversation(s).", flush=True)
    raise SystemExit(0)

if not args or args[0] != "acp":
    raise SystemExit(2)

app_dir = "antigravity-cli"
it = iter(args)
for part in it:
    if part in ("--app-data-dir", "--app_data_dir"):
        val = next(it, None)
        if val:
            app_dir = val
    elif part.startswith(("--app-data-dir=", "--app_data_dir=")):
        app_dir = part.split("=", 1)[1]

app_data = Path.home() / ".gemini" / app_dir
models = {
    "availableModels": [{"modelId": "verify-model", "name": "Verify Model"}],
    "currentModelId":  "verify-model",
}

def reply(doc: dict) -> None:
    sys.stdout.write(json.dumps(doc) + "\\n")
    sys.stdout.flush()

for line in sys.stdin:
    if not line.strip():
        continue
    msg = json.loads(line)
    req_id, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if method == "initialize":
        reply({"jsonrpc": "2.0", "id": req_id, "result": {
            "protocolVersion": 1, "agentCapabilities": {"loadSession": True},
        }})
    elif method == "session/new":
        if not (app_data / "auth.json").is_file():
            reply({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": "Authentication required"}})
            continue
        sid = f"ag-verify-{uuid.uuid4().hex[:8]}"
        (app_data / "brain" / sid).mkdir(parents=True, exist_ok=True)
        (app_data / "brain" / sid / "session.json").write_text(json.dumps({"id": sid}), encoding="utf-8")
        (app_data / "conversations").mkdir(parents=True, exist_ok=True)
        (app_data / "conversations" / f"{sid}.pb").write_bytes(b"pb")
        with (state / "sessions.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"session_id": sid, "app_dir": app_dir, "argv": args}) + "\\n")
        reply({"jsonrpc": "2.0", "id": req_id, "result": {"sessionId": sid, "models": models}})
    elif method == "session/load":
        if not (app_data / "auth.json").is_file():
            reply({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": "Authentication required"}})
            continue
        sid = params.get("sessionId", "")
        has_native = ((app_data / "conversations" / f"{sid}.pb").is_file()
                      or (app_data / "brain" / sid).is_dir())
        if not has_native:
            reply({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": "Session not found"}})
        else:
            reply({"jsonrpc": "2.0", "id": req_id, "result": {"models": models}})
    elif method == "session/prompt":
        sid = params.get("sessionId", "")
        text = "".join(p.get("text", "") for p in params.get("prompt") or [] if isinstance(p, dict))
        if "Main conversation snapshot:" in text:
            verdict_text = json.dumps({
                "status": "completed", "conclusion": "All tasks complete.",
                "reason": "Verified.", "nodes": [],
            })
            reply({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": sid,
                "update":    {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": verdict_text}},
            }})
            reply({"jsonrpc": "2.0", "id": req_id, "result": {
                "stopReason": "end_turn",
                "usage":      {"inputTokens": 10, "cachedReadTokens": 5, "outputTokens": 8, "thoughtTokens": 2},
            }})
        else:
            reply({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": sid,
                "update":    {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": f"echo: {text}"}},
            }})
            reply({"jsonrpc": "2.0", "id": req_id, "result": {"stopReason": "end_turn"}})
    elif method in ("session/set_model", "session/set_config_option", "session/set_mode"):
        reply({"jsonrpc": "2.0", "id": req_id, "result": {}})
    elif req_id is not None:
        reply({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"unsupported {method}"}})
"""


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
                "clientInfo":      {"name": "v752", "version": "0.16.4"},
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
    """Return a process identifier whose child process has already exited."""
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


def _retire_member_before_decision(
    project: Path,
    runner: Path,
    alias: str,
    cause_event_id: str,
) -> str:
    """Simulate a pre-existing #678 retired member and return its retained evidence path."""
    from graphtraj.configuration.project_configuration import load_project_configuration
    from graphtraj.graph.delivery_state import apply_delivery_state_request

    sess_dir = runner / "sessions" / alias
    mapping  = yaml.safe_load((sess_dir / "mapping.yml").read_text(encoding="utf-8"))
    record   = yaml.safe_load((sess_dir / "session.yml").read_text(encoding="utf-8"))
    record["retirement"] = {"member": "eng", "mapping": mapping}
    (sess_dir / "session.yml").write_text(yaml.safe_dump(record), encoding="utf-8")
    (sess_dir / "mapping.yml").unlink()
    retained = Path(mapping["trace_file"]).parent / "runner"
    sess_dir.rename(retained)

    cfg     = load_project_configuration(project)
    ev_ref  = (retained / "session.yml").relative_to(cfg.harness_root).as_posix()
    ret_req = {
        "phase":               "retire-member",
        "task_id":             "101",
        "member":              "eng",
        "session_ref":         alias,
        "caused_by_event_ids": [cause_event_id],
        "evidence_refs":       [ev_ref],
    }
    apply_delivery_state_request(cfg.state, cfg.harness_root, ret_req, ret_req)
    return ev_ref


def check_retire678(
    work: Path,
    evidence: Path,
    py_bin: str,
    gt_bin: str,
    mcp_bin: str,
) -> None:
    """Verify #678 undecided retire refusal, retired-member decide recovery, and compact worldline_append."""
    from graphtraj.configuration.project_configuration import load_project_configuration
    from graphtraj.execution.runner_models import PUBLIC_ERROR_CODES, RunnerError
    from graphtraj.execution.runner_results import decide_session_result, submit_session_result
    from graphtraj.execution.runner_retirement import retire_session
    from graphtraj.execution.runner_status import runtime_caller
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

    ev_ref = _retire_member_before_decision(proj_a, runner_a, alias, sub_a["event_id"])
    cfg_a  = load_project_configuration(proj_a)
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
    ev_ref_b = _retire_member_before_decision(proj_b, runner_b, alias, sub_b["event_id"])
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


def _wait_for(predicate, timeout: float = 10.0) -> bool:
    """Poll ``predicate()`` until truthy or ``timeout`` expires."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.03)
    return bool(predicate())


def _probe_custom_dir_auth_rejection(fake_agy: Path) -> bool:
    """Prove the stub agy rejects any non-default --app-data-dir lacking auth.json."""
    proc = subprocess.Popen(
        [str(fake_agy), "acp", "--stdio", "--app-data-dir", "graftling-children"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": 1}}) + "\n")
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "session/new", "params": {"cwd": "/tmp", "mcpServers": []}}) + "\n")
        proc.stdin.flush()
        proc.stdin.close()
        _ = json.loads(proc.stdout.readline())
        second = json.loads(proc.stdout.readline())
        return (second.get("error") or {}).get("message") == "Authentication required"
    finally:
        proc.wait(timeout=15)


def _run_ag_684_probe(probe_root: Path) -> dict[str, Any]:
    """Run the isolated Linux/WSL2-faithful Antigravity 0.14.7 + 0.16.3 verification probe.

    Must execute inside a subprocess whose ``HOME`` is ``probe_root / "home"`` so
    ``Path.home()`` resolves exclusively inside ``probe_root`` and real ``~/.gemini``
    is never read or modified.
    """
    import graftling
    from graftling import AgentControl, Caller, bind
    from graftling.antigravity import AgentapiEnvironment, AntigravityDriver
    from graphtraj.configuration.project_configuration import (
        default_configuration_content,
        load_project_configuration,
        runner_directory,
    )
    from graphtraj.execution.main_continuity import claim_main
    from graphtraj.execution.runner_retirement import retire_stopped_session
    from graphtraj.execution.session_cleanup import clean_native_sessions
    from graphtraj.graph.task_graph import register_task
    from graphtraj.interfaces.agents import GraphTrajAgents
    from graphtraj.runtimes.antigravity import host as ag_host
    from graphtraj.runtimes.antigravity import stop_hook
    from graphtraj.runtimes.antigravity.host import main_host_calls, notice_push
    from graphtraj.workspace.runner_project import discover_project

    iso_home      = (probe_root / "home").resolve()
    project_dir   = (probe_root / "project").resolve()
    agents_root   = (probe_root / "agents").resolve()
    agy_state     = (probe_root / "agy-state").resolve()
    fake_bin      = (probe_root / "bin").resolve()
    default_store = iso_home / ".gemini" / "antigravity-cli"
    child_store   = iso_home / ".gemini" / "graftling-children"

    assert Path.home().resolve() == iso_home, f"HOME isolation mismatch: {Path.home()} != {iso_home}"
    for folder in (project_dir, agents_root, agy_state, fake_bin, default_store):
        folder.mkdir(parents=True, exist_ok=True)
    (agents_root / "config.yml").write_text("save_normalized_sessions: true\n", encoding="utf-8")

    # Linux/WSL2 auth model: auth.json exists ONLY in default ~/.gemini/antigravity-cli/.
    (default_store / "auth.json").write_text(json.dumps({"authenticated": True}), encoding="utf-8")

    # Install a self-contained stub `agy` ACP stdio executable under probe_root.
    fake_py = fake_bin / "fake_agy.py"
    fake_py.write_text(_FAKE_AGY_SCRIPT, encoding="utf-8")
    fake_agy = fake_bin / "agy"
    fake_agy.write_text(
        f'#!/bin/sh\nexec "{sys.executable}" -I "{fake_py}" --state "{agy_state}" "$@"\n',
        encoding="utf-8",
    )
    fake_agy.chmod(0o755)

    # Prepend fake_bin to PATH so finalize.check() and cleanup_native_session() invoke fake_agy.
    os.environ["PATH"] = str(fake_bin) + os.pathsep + os.environ.get("PATH", "")

    # Confirm the stub truly enforces Linux/WSL2 auth rejection on custom --app-data-dir.
    auth_gate_enforced = _probe_custom_dir_auth_rejection(fake_agy)

    # Start a local loopback ConversationService stub (closed in finally:).
    http_calls: list[dict[str, Any]] = []
    http_lock  = threading.Lock()
    csrf_token = "verify-748-csrf-token"

    class _ConversationStub(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw    = self.rfile.read(length) if length else b"{}"
            body   = json.loads(raw.decode("utf-8"))
            with http_lock:
                http_calls.append({
                    "seq":   len(http_calls),
                    "path":  self.path,
                    "token": self.headers.get("x-antigravity-csrf-token"),
                    "body":  body,
                })
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, format: str, *args: object) -> None:
            return None

    server   = ThreadingHTTPServer(("127.0.0.1", 0), _ConversationStub)
    port     = server.server_address[1]
    endpoint = (f"127.0.0.1:{port}", csrf_token)
    thread   = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def recorded_http(method: str, session_id: str | None = None) -> list[dict[str, Any]]:
        suffix = f"/product.v1.ConversationService/{method}"
        with http_lock:
            items = [item for item in http_calls if item["path"].endswith(suffix)]
        if session_id is not None:
            items = [item for item in items if item["body"].get("conversationId") == session_id]
        return items

    def read_calls() -> list[dict[str, Any]]:
        path = agy_state / "calls.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def read_created_sessions() -> list[dict[str, Any]]:
        path = agy_state / "sessions.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    control: AgentControl | None = None
    try:
        # Ensure zero ANTIGRAVITY_* env vars during (a)-(c) to prove purely in-memory wiring.
        for key in list(os.environ):
            if key.upper().startswith("ANTIGRAVITY_"):
                os.environ.pop(key, None)

        # (a) AntigravityExecution create + resume in default antigravity-cli with dual-boundary archiving.
        driver = AntigravityDriver({"executable": str(fake_agy), "worktree_path": str(project_dir)})
        driver.conversation_service = lambda: endpoint
        control = AgentControl(agents_root, {"antigravity": driver})
        call    = bind(control, Caller("host", None, "main-session", "antigravity"))

        calls_before_a = len(read_calls())
        created = call({"action": "create", "runtime": "antigravity", "instruction": "first default-store turn"}).document
        agent   = created["agent"]
        done_1  = call({"action": "wait", "agent": agent, "timeout_seconds": 15}).document
        sid     = done_1["result"]["session"]

        updates_after_create = recorded_http("UpdateConversation", sid)
        create_ok = (
            done_1["result"]["last_result"]["last_message"] == "echo: first default-store turn"
            and (default_store / "brain" / sid).is_dir()
            and (default_store / "conversations" / f"{sid}.pb").is_file()
            and not child_store.exists()
            and len(updates_after_create) == 2
            and all(
                item["token"] == csrf_token
                and item["body"] == {"conversationId": sid, "annotations": {"archived": True}}
                for item in updates_after_create
            )
        )

        call({"action": "resume", "agent": agent, "message": "second default-store turn"})
        done_2 = call({"action": "wait", "agent": agent, "timeout_seconds": 15}).document
        updates_after_resume = recorded_http("UpdateConversation", sid)
        a_calls = read_calls()[calls_before_a:]
        resume_ok = (
            done_2["result"]["last_result"]["last_message"] == "echo: second default-store turn"
            and len(a_calls) >= 2
            and a_calls[0]["argv"] == ["acp", "--stdio"]
            and a_calls[1]["argv"] == ["acp", "--stdio"]
            and len(updates_after_resume) == 4
        )

        # (b) list_models via discover_models without Authentication required + immediate ephemeral cleanup.
        sessions_before_b = len(read_created_sessions())
        calls_before_b    = len(read_calls())
        models_doc        = graftling.discover_models({"runtime": "antigravity", "executable": str(fake_agy)})
        b_sessions        = read_created_sessions()[sessions_before_b:]
        b_calls           = read_calls()[calls_before_b:]
        probe_sid         = b_sessions[0]["session_id"] if b_sessions else None
        list_models_ok    = (
            models_doc.get("status") == "available"
            and any(item.get("id") == "verify-model" for item in models_doc.get("models") or [])
            and bool(probe_sid)
            and b_calls[0]["argv"] == ["acp", "--stdio"]
            and any(c["argv"] == ["conversations", "clean", "--yes", probe_sid] for c in b_calls)
            and not (default_store / "brain" / str(probe_sid)).exists()
            and not (default_store / "conversations" / f"{probe_sid}.pb").exists()
        )

        # (c) notice_push auto-archives out-of-process Runner swarm members (appear + turn end) excluding Main.
        proj_notice = (probe_root / "proj-notice").resolve()
        (proj_notice / ".graphtraj").mkdir(parents=True)
        (proj_notice / ".graphtraj" / "config.yml").write_text(
            default_configuration_content(proj_notice, proj_notice), encoding="utf-8",
        )
        (proj_notice / ".graphtraj" / "roles.yml").write_text(
            yaml.safe_dump({
                "roles":     {"engineer": {"runtime": "antigravity", "model": "verify-model"}},
                "role_tree": {"engineer": {}},
            }),
            encoding="utf-8",
        )
        notice_runner      = runner_directory(proj_notice)
        notice_agents      = GraphTrajAgents(proj_notice)
        notice_calls       = main_host_calls(proj_notice, proj_notice, notice_agents, None)
        served_main_id     = str(uuid4())
        recorded_main_id   = str(uuid4())
        continuity_main_id = str(uuid4())
        purpose_main_id    = str(uuid4())
        leader_member_id   = str(uuid4())
        nested_eng_id      = str(uuid4())

        main_rec = notice_runner / "main-sessions" / "finalize_main_c" / "session.yml"
        main_rec.parent.mkdir(parents=True, exist_ok=True)
        main_rec.write_text(yaml.safe_dump({"runtime": "antigravity", "session": recorded_main_id}), encoding="utf-8")
        claim_main(notice_runner, {"runtime": "antigravity", "session": continuity_main_id}, "antigravity:verify")

        def write_member(alias: str, session_doc: dict, mapping_doc: dict | None = None) -> Path:
            folder = notice_runner / "sessions" / alias
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "session.yml").write_text(yaml.safe_dump(session_doc), encoding="utf-8")
            if mapping_doc is not None:
                (folder / "mapping.yml").write_text(yaml.safe_dump(mapping_doc), encoding="utf-8")
            return folder

        write_member("excl-served@m", {"runtime": "antigravity", "session": served_main_id})
        write_member("excl-main-yml@m", {"runtime": "antigravity", "session": recorded_main_id})
        write_member("excl-continuity@m", {"runtime": "antigravity", "session": continuity_main_id})
        write_member(
            "excl-purpose@m",
            {"runtime": "antigravity", "session": purpose_main_id},
            {"runtime": "antigravity", "session": purpose_main_id, "purpose": "main"},
        )
        leader_dir = write_member(
            "748-verify-handover0-leader@l1",
            {"runtime": "antigravity", "session": leader_member_id},
            {"runtime": "antigravity", "session": leader_member_id, "parent": None},
        )
        write_member(
            "748-verify-handover0-engineer@e1",
            {"runtime": "antigravity", "session": nested_eng_id},
            {"runtime": "antigravity", "session": nested_eng_id, "parent": "748-verify-handover0-leader@l1"},
        )

        notice_calls.served = served_main_id
        kept_agentapi = AgentapiEnvironment({
            "ANTIGRAVITY_LS_ADDRESS": endpoint[0],
            "ANTIGRAVITY_CSRF_TOKEN": endpoint[1],
            "PATH":                   os.environ.get("PATH", ""),
        })
        stop_watch = notice_push(notice_calls, notice_runner, kept_agentapi, interval=0.05)
        try:
            appear_ok = _wait_for(
                lambda: (
                    len(recorded_http("UpdateConversation", leader_member_id)) == 1
                    and len(recorded_http("UpdateConversation", nested_eng_id)) == 1
                ),
                timeout=10.0,
            )
            (leader_dir / "execution.yml").write_text(
                yaml.safe_dump({"execution_id": "exec-turn-1", "outcome": "completed"}), encoding="utf-8",
            )
            turn_ok = _wait_for(
                lambda: len(recorded_http("UpdateConversation", leader_member_id)) == 2,
                timeout=10.0,
            )
        finally:
            stop_watch()

        excluded_main_ids = {served_main_id, recorded_main_id, continuity_main_id, purpose_main_id}
        main_excluded_ok  = all(len(recorded_http("UpdateConversation", mid)) == 0 for mid in excluded_main_ids)
        notice_push_ok    = appear_ok and turn_ok and main_excluded_ok

        # (d) finalize.check in default antigravity-cli: immediate archive + exit DeleteConversation/clean/brain removal.
        proj_check = (probe_root / "proj-check").resolve()
        (proj_check / ".graphtraj").mkdir(parents=True)
        (proj_check / ".graphtraj" / "config.yml").write_text(
            default_configuration_content(proj_check, proj_check), encoding="utf-8",
        )
        (proj_check / ".graphtraj" / "roles.yml").write_text(
            yaml.safe_dump({
                "roles":     {"engineer": {"runtime": "antigravity", "model": "verify-model"}},
                "role_tree": {"engineer": {}},
            }),
            encoding="utf-8",
        )
        cfg_chk = load_project_configuration(proj_check)
        register_task(
            cfg_chk.state,
            cfg_chk.harness_root,
            {
                "schema_version": 2, "task_id": "101", "task_name": "check-task",
                "source": "local:check-101", "title": "Check Task", "body": "Verify finalize.check.\n",
                "dependencies": [], "dependency_artifacts": {}, "parent_id": None,
                "disposition": "active", "replaced_by": [], "retirement_reason": None,
            },
        )
        main_conv_id    = str(uuid4())
        main_transcript = default_store / "brain" / main_conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        main_transcript.parent.mkdir(parents=True, exist_ok=True)
        main_transcript.write_text(
            "\n".join([
                json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "Check completion."}),
                json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "model": "verify-model", "content": "All done."}),
            ]) + "\n",
            encoding="utf-8",
        )
        stop_event = {
            "hookEventName":     "Stop",
            "conversationId":    main_conv_id,
            "rootConversationId": main_conv_id,
            "transcriptPath":    str(main_transcript),
            "modelName":         "verify-model",
            "terminationReason": "NO_TOOL_CALL",
            "cwd":               str(proj_check),
        }
        sessions_before_d = len(read_created_sessions())
        calls_before_d    = len(read_calls())
        os.environ["ANTIGRAVITY_LS_ADDRESS"] = endpoint[0]
        os.environ["ANTIGRAVITY_CSRF_TOKEN"] = endpoint[1]
        try:
            stop_reply = stop_hook.answer(json.dumps(stop_event), proj_check)
        finally:
            os.environ.pop("ANTIGRAVITY_LS_ADDRESS", None)
            os.environ.pop("ANTIGRAVITY_CSRF_TOKEN", None)

        d_sessions   = read_created_sessions()[sessions_before_d:]
        d_calls      = read_calls()[calls_before_d:]
        checker_sid  = d_sessions[0]["session_id"] if d_sessions else None
        chk_updates  = recorded_http("UpdateConversation", checker_sid) if checker_sid else []
        chk_deletes  = recorded_http("DeleteConversation", checker_sid) if checker_sid else []
        checks_root  = runner_directory(proj_check) / "main-sessions"
        check_execs  = list(checks_root.glob("*/checks/*/execution.yml"))
        finalize_ok  = (
            "Completion Check · completed" in str(stop_reply.get("message") or "")
            and bool(checker_sid)
            and checker_sid != main_conv_id
            and "--app-data-dir" not in d_calls[0]["argv"]
            and len(chk_updates) == 1
            and len(chk_deletes) == 1
            and chk_updates[0]["seq"] < chk_deletes[0]["seq"]
            and any(c["argv"] == ["conversations", "clean", "--yes", checker_sid] for c in d_calls)
            and not (default_store / "brain" / str(checker_sid)).exists()
            and not (default_store / "conversations" / f"{checker_sid}.pb").exists()
            and len(check_execs) == 1
            and main_transcript.is_file()
        )

        # (e) retire + sessions clean --apply trigger DeleteConversation via live endpoint + sweep empty graftling-children.
        retired_a  = call({"action": "retire", "agent": agent}).document
        read_a     = call({"action": "session_read", "agent": agent, "content": "text", "start": 0}).document
        read_a_txt = [item.get("text", "") for item in read_a.get("result", {}).get("events", [])]
        retire_a_ok = (
            retired_a.get("result", {}).get("retired") is True
            and len(recorded_http("DeleteConversation", sid)) == 1
            and not (default_store / "brain" / sid).exists()
            and not (default_store / "conversations" / f"{sid}.pb").exists()
            and any("second default-store turn" in text for text in read_a_txt)
        )

        proj_e   = (probe_root / "proj-retire-sweep").resolve()
        env_e    = isolated_env(iso_home)
        runner_e, _task_dir_e, _commit_e = _init_project(proj_e, env_e)
        alias_e  = "101-verify_task-handover0-engineer@eng"
        map_path = runner_e / "sessions" / alias_e / "mapping.yml"
        map_doc  = yaml.safe_load(map_path.read_text(encoding="utf-8"))
        map_doc["runtime"] = "antigravity"
        map_doc["session"] = "ag-retire-member-748"
        map_path.write_text(yaml.safe_dump(map_doc), encoding="utf-8")
        for sub_sid, ws in (
            ("ag-retire-member-748", "/tmp/worktree"),
            ("ag-ephemeral-clean-748", "/tmp/graphtraj-antigravity-checker-748"),
        ):
            (default_store / "brain" / sub_sid).mkdir(parents=True, exist_ok=True)
            (default_store / "conversations" / f"{sub_sid}.pb").write_bytes(b"pb")
            (default_store / "annotations").mkdir(parents=True, exist_ok=True)
            (default_store / "annotations" / f"{sub_sid}.pbtxt").write_text(f'workspace: "{ws}"\n', encoding="utf-8")

        # Create an empty legacy graftling-children directory tree to verify apply sweeps it.
        for sub in ("conversations", "annotations", "implicit", "brain/empty-slot", "logs"):
            (child_store / sub).mkdir(parents=True, exist_ok=True)
        (child_store / "logs" / "auth-err.log").write_text("legacy auth log\n", encoding="utf-8")

        resolved_e = proj_e.resolve()
        with ag_host._CONVERSATION_SERVICES_LOCK:
            ag_host._CONVERSATION_SERVICES[resolved_e] = lambda: endpoint
        try:
            ret_e   = retire_stopped_session(discover_project(proj_e, require_clean_integration=False), alias_e)
            clean_e = clean_native_sessions(proj_e, apply=True, runtimes=["antigravity"])
        finally:
            with ag_host._CONVERSATION_SERVICES_LOCK:
                ag_host._CONVERSATION_SERVICES.pop(resolved_e, None)

        retire_and_sweep_ok = (
            retire_a_ok
            and ret_e["retire_status"] == "retired"
            and clean_e["summary"]["cleaned"] == 1
            and len(recorded_http("DeleteConversation", "ag-retire-member-748")) == 1
            and len(recorded_http("DeleteConversation", "ag-ephemeral-clean-748")) == 1
            and not (default_store / "brain" / "ag-retire-member-748").exists()
            and not (default_store / "brain" / "ag-ephemeral-clean-748").exists()
            and not child_store.exists()
        )

        # (f) 0.14.5/0.14.6 graftling-children standby resume fallback (auth seeded ONLY for this legacy check).
        created_f = call({"action": "create", "runtime": "antigravity", "instruction": "legacy standby seed"}).document
        agent_f   = created_f["agent"]
        done_f1   = call({"action": "wait", "agent": agent_f, "timeout_seconds": 15}).document
        legacy_sid = done_f1["result"]["session"]

        (child_store / "brain").mkdir(parents=True, exist_ok=True)
        (child_store / "conversations").mkdir(parents=True, exist_ok=True)
        shutil.move(str(default_store / "brain" / legacy_sid), str(child_store / "brain" / legacy_sid))
        shutil.move(
            str(default_store / "conversations" / f"{legacy_sid}.pb"),
            str(child_store / "conversations" / f"{legacy_sid}.pb"),
        )
        (child_store / "auth.json").write_text(json.dumps({"authenticated": True}), encoding="utf-8")

        calls_before_f = len(read_calls())
        call({"action": "resume", "agent": agent_f, "message": "resumed from legacy graftling-children"})
        done_f2  = call({"action": "wait", "agent": agent_f, "timeout_seconds": 15}).document
        f_calls  = read_calls()[calls_before_f:]
        ret_f    = call({"action": "retire", "agent": agent_f}).document
        read_f   = call({"action": "session_read", "agent": agent_f, "content": "text", "start": 0}).document
        read_f_txt = [item.get("text", "") for item in read_f.get("result", {}).get("events", [])]
        legacy_resume_ok = (
            len(f_calls) >= 1
            and f_calls[0]["argv"] == ["acp", "--stdio", "--app-data-dir", "graftling-children"]
            and done_f2["result"]["last_result"]["last_message"] == "echo: resumed from legacy graftling-children"
            and ret_f.get("result", {}).get("retired") is True
            and not (child_store / "brain" / legacy_sid).exists()
            and not (child_store / "conversations" / f"{legacy_sid}.pb").exists()
            and any("resumed from legacy graftling-children" in text for text in read_f_txt)
        )

        # Verify ZERO ANTIGRAVITY_* env vars ever leaked to ANY spawned agy process.
        all_calls = read_calls()
        env_clean = all(
            not [name for name in entry["env_names"] if name.upper().startswith("ANTIGRAVITY_")]
            for entry in all_calls
        )

        return {
            "auth_gate_enforced":   auth_gate_enforced,
            "create_ok":            create_ok,
            "resume_ok":            resume_ok,
            "list_models_ok":       list_models_ok,
            "notice_push_ok":       notice_push_ok,
            "finalize_ok":          finalize_ok,
            "retire_and_sweep_ok":  retire_and_sweep_ok,
            "legacy_resume_ok":     legacy_resume_ok,
            "env_clean":            env_clean,
            "total_agy_calls":      len(all_calls),
            "total_http_calls":     len(http_calls),
        }
    finally:
        if control is not None:
            for owned in control.interrupt_owned():
                deadline = time.monotonic() + 10
                while control.owns_running(owned) and time.monotonic() < deadline:
                    time.sleep(0.05)
        server.shutdown()
        server.server_close()


def check_isolation(
    work: Path,
    evidence: Path,
    py_bin: str,
    gt_bin: str,
    mcp_bin: str,
) -> None:
    """Verify #684 Linux/WSL2 Antigravity flows, wakeup cap, retirement cleanup, and 5-Runtime sessions clean."""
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

    # 1. Verify graftling 0.14.7 cleanup_native_session preserves Session v5 archive.
    v5_dir = work / "v5-test" / "sessions" / ("c" * 64)
    v5_dir.mkdir(parents=True)
    v5_file = v5_dir / "session.jsonl"
    v5_file.write_text('{"archiveVersion":1,"header":{"version":5,"id":"' + "c" * 64 + '"}}\n', encoding="utf-8")
    v5_res = graftling.cleanup_native_session("pi", "sess-v5-guard", runtime_home=pi_home, session_file=v5_file)
    say(
        v5_res["status"] == "already_absent" and v5_file.is_file(),
        "graftling.cleanup_native_session preserves normalized Session v5 archive",
    )

    # 1b. Run the Linux/WSL2-faithful Antigravity 0.14.7 + 0.16.3 end-to-end probe in isolated subprocess HOME.
    ag_probe_root = work / "ag-684-probe"
    ag_probe_env  = isolated_env(ag_probe_root / "home")
    rc_ag, out_ag, err_ag = run(
        [py_bin, "-I", str(Path(__file__).resolve()), "ag_684_probe", str(ag_probe_root)],
        work,
        env=ag_probe_env,
        timeout=180,
    )
    ag_probe_doc = json.loads(out_ag) if rc_ag == 0 and out_ag.strip() else {}
    err_note = f" (err: {err_ag.strip()[:200]})" if rc_ag != 0 else ""
    say(
        rc_ag == 0 and ag_probe_doc.get("auth_gate_enforced") is True and ag_probe_doc.get("env_clean") is True,
        "Linux/WSL2 auth gate rejects custom --app-data-dir and zero ANTIGRAVITY_* env vars leaked" + err_note,
    )
    say(
        ag_probe_doc.get("create_ok") is True and ag_probe_doc.get("resume_ok") is True,
        "Antigravity create + resume run in default antigravity-cli with dual-boundary UpdateConversation(archived=True)",
    )
    say(
        ag_probe_doc.get("list_models_ok") is True,
        "Antigravity list_models succeeds without Authentication required and cleans ephemeral session immediately",
    )
    say(
        ag_probe_doc.get("notice_push_ok") is True,
        "notice_push auto-archives out-of-process Runner swarm members (appear + turn end) while excluding Main",
    )
    say(
        ag_probe_doc.get("finalize_ok") is True,
        "finalize.check archives immediately and deletes on exit (DeleteConversation + clean + brain) preserving checks/ and Main",
    )
    say(
        ag_probe_doc.get("retire_and_sweep_ok") is True,
        "retire and sessions clean --apply trigger DeleteConversation via live endpoint and sweep empty legacy graftling-children",
    )
    say(
        ag_probe_doc.get("legacy_resume_ok") is True,
        "0.14.5/0.14.6 graftling-children standby session resumes via session/load fallback and retires cleanly",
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

    # Seed isolated native files across all 5 runtimes.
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

    for sid in ("claude-chk-old", "claude-active-keep", "claude-user-personal"):
        p = claude_home / "projects" / "p1" / f"{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"type": "user", "sessionId": sid}) + "\n", encoding="utf-8")

    for sid in ("codex-main-keep", "codex-user-personal"):
        p = codex_home / "sessions" / f"rollout-{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"type": "session_meta", "payload": {"id": sid, "cwd": "/tmp/user"}}) + "\n", encoding="utf-8")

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

    # Antigravity apply cleans remaining attributed sessions and removes now-empty legacy graftling-children.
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
        and not ag_child.exists(),
        "fail-closed antigravity cleanup removed checker/probe/retired child sessions and swept empty graftling-children",
    )

    # Verify EVERY Main, active member, and unattributed user conversation is still 100% intact.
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
        json.dumps(
            {"ag_684_probe": ag_probe_doc, "dry_run": dry_doc, "ag_apply": ag_apply, "repeat": rep_doc},
            indent=2,
        ),
        encoding="utf-8",
    )


def check_v0164(work: Path, evidence: Path, py_bin: str, gt_bin: str, mcp_bin: str) -> None:
    """End-to-end verification of graphtraj 0.16.4 deliverables in an isolated /tmp project."""
    import hashlib
    from types import SimpleNamespace
    from graphtraj.configuration import project_configuration
    from graphtraj.execution import runner_cleanup, runner_status
    from graphtraj.interfaces import gateway
    from graphtraj.workspace import runner_project
    from graphtraj.workspace.host_setup import AGENTS_ENTRY_SKILL, AGENTS_MANUALS_DIR, ENTRY_MARKER, MANUALS_MARKER

    iso_home = work / "home"
    env = isolated_env(iso_home)
    # Scrub all host markers to simulate a plain terminal with no active host.
    for key in list(env):
        if key == "CLAUDECODE" or key.startswith(
            ("ANTIGRAVITY_", "CLAUDE_CODE_", "CODEX_", "DSH_", "PI_", "GRAPHTRAJ_", "GRAFTLING_")
        ):
            env.pop(key, None)

    project = work / "plain-setup-project"
    project.mkdir(parents=True, exist_ok=True)

    # (a) Plain `graphtraj setup --yes --init-git` with NO --host flag and scrubbed env.
    rc_setup, out_setup, err_setup = run([gt_bin, "setup", "--yes", "--init-git"], project, env=env)
    say(rc_setup == 0, f"plain graphtraj setup --yes --init-git (no --host) exited {rc_setup}")
    if rc_setup != 0:
        fact(f"setup stderr: {err_setup[:400]}")

    manuals_dir = project / AGENTS_MANUALS_DIR
    expected_manuals = {
        "concept-clarification/guide.md",
        "research/guide.md",
        "setup-project/guide.md",
        "task-breakdown/guide.md",
        "task-delivery/guide.md",
        "task-delivery/references/command-inputs.md",
        "task-delivery/references/recovery.md",
    }
    actual_manuals = {
        path.relative_to(manuals_dir).as_posix()
        for path in manuals_dir.rglob("*.md")
        if path.is_file()
    } if manuals_dir.is_dir() else set()
    marker_file = manuals_dir / MANUALS_MARKER
    say(
        actual_manuals == expected_manuals and marker_file.is_file(),
        f"plain setup materialized all 7 .agents/manuals files + .graphtraj-managed ({len(actual_manuals)}/7)",
    )

    skills_dir = project / ".agents" / "skills"
    skill_dirs = sorted(p.name for p in skills_dir.iterdir()) if skills_dir.is_dir() else []
    entry_skill = project / AGENTS_ENTRY_SKILL / "SKILL.md"
    entry_marker = project / AGENTS_ENTRY_SKILL / ENTRY_MARKER
    say(
        skill_dirs == ["graphtraj"] and entry_skill.is_file() and entry_marker.is_file(),
        f"plain setup created single entry Skill only ({skill_dirs})",
    )

    agents_md = project / "AGENTS.md"
    agents_text = agents_md.read_text(encoding="utf-8") if agents_md.is_file() else ""
    say(
        ".agents/manuals/task-breakdown/guide.md" in agents_text
        and ".agents/manuals/task-delivery/guide.md" in agents_text,
        "starter AGENTS.md points to .agents/manuals/task-breakdown/guide.md and task-delivery/guide.md",
    )

    gitignore = project / ".gitignore"
    gi_lines = {line.strip() for line in gitignore.read_text(encoding="utf-8").splitlines()} if gitignore.is_file() else set()
    say(
        ".agents/manuals/" in gi_lines and ".agents/skills/graphtraj/" in gi_lines,
        ".gitignore contains .agents/manuals/ and .agents/skills/graphtraj/",
    )

    # (b) Live graphtraj-mcp stdio JSON-RPC tasks describe: workspace-first + one-shot schema/examples.
    describe_replies = mcp_exchange(
        mcp_bin,
        project,
        env,
        [
            {"action": "describe", "feature": "task_register"},
            {"action": "describe", "feature": "task_extend_budget"},
            {"action": "describe", "feature": "task_graph"},
            {"action": "describe", "feature": "task_register", "schema": True},
            {"action": "describe", "feature": "task-breakdown"},
        ],
    )
    doc_reg    = describe_replies[1]["result"]["structuredContent"]
    doc_ext    = describe_replies[2]["result"]["structuredContent"]
    doc_graph  = describe_replies[3]["result"]["structuredContent"]
    doc_schema = describe_replies[4]["result"]["structuredContent"]
    doc_method = describe_replies[5]["result"]["structuredContent"]

    expected_ws_manuals = str(manuals_dir.resolve())
    exec_ok = all(
        not describe_replies[i]["result"]["isError"]
        and isinstance(doc.get("input_schema"), dict)
        and isinstance(doc.get("examples"), list)
        and str(doc.get("manual_ref", "")).startswith(expected_ws_manuals)
        for i, doc in ((1, doc_reg), (2, doc_ext), (3, doc_graph))
    )
    say(
        exec_ok,
        "live MCP tasks describe returns workspace-first manual_ref + input_schema + examples in one call (task_register, task_extend_budget, task_graph)",
    )
    say(
        not describe_replies[4]["result"]["isError"] and set(doc_schema) == {"input_schema"},
        "live MCP tasks describe with schema: true returns input_schema only",
    )
    say(
        not describe_replies[5]["result"]["isError"]
        and str(doc_method.get("manual_ref", "")).startswith(expected_ws_manuals)
        and "input_schema" not in doc_method
        and "examples" not in doc_method,
        "live MCP tasks describe for method-only task-breakdown returns workspace manual_ref without schema/examples",
    )

    # Simulated GRAPHTRAJ_CLI_CONNECTION child in an isolated worktree without .agents/manuals/.
    child_wt = project / ".graphtraj" / ".agent-worktrees" / "dev"
    delivered_manuals = str((gateway.delivered_manuals_root() / "manuals").resolve())
    old_conn = os.environ.get("GRAPHTRAJ_CLI_CONNECTION")
    os.environ["GRAPHTRAJ_CLI_CONNECTION"] = str(work / "simulated-child.sock")
    try:
        child_desc = gateway.handle_request({"action": "describe", "feature": "task_register"}, cwd=child_wt)
    finally:
        if old_conn is None:
            os.environ.pop("GRAPHTRAJ_CLI_CONNECTION", None)
        else:
            os.environ["GRAPHTRAJ_CLI_CONNECTION"] = old_conn
    child_ref = str(child_desc.document.get("manual_ref", ""))
    say(
        not child_desc.failed and child_ref.startswith(delivered_manuals),
        "simulated GRAPHTRAJ_CLI_CONNECTION child in isolated worktree falls back to installed share/graphtraj/manuals/...",
    )

    # (c) Startup auto-refresh on graphtraj-mcp: stale managed manual & SKILL.md refresh; user edit preserved;
    #     unmanaged dir untouched; child GRAPHTRAJ_CLI_CONNECTION skips refresh.
    tb_manual = manuals_dir / "task-breakdown" / "guide.md"
    res_manual = manuals_dir / "research" / "guide.md"
    fresh_tb = tb_manual.read_bytes()
    fresh_skill = entry_skill.read_bytes()

    stale_tb_text = "# Stale managed task-breakdown manual (0.16.3)\n"
    user_res_text = "# User custom research manual\n"
    stale_skill_text = "# Stale managed entry SKILL.md\n"
    tb_manual.write_text(stale_tb_text, encoding="utf-8")
    res_manual.write_text(user_res_text, encoding="utf-8")
    manifest = json.loads(marker_file.read_text(encoding="utf-8"))
    manifest["files"]["task-breakdown/guide.md"] = hashlib.sha256(stale_tb_text.encode("utf-8")).hexdigest()
    marker_file.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    entry_skill.write_text(stale_skill_text, encoding="utf-8")
    entry_marker.write_text(hashlib.sha256(stale_skill_text.encode("utf-8")).hexdigest() + "\n", encoding="utf-8")

    # First verify child startup (with GRAPHTRAJ_CLI_CONNECTION) does NOT refresh.
    child_env = {**env, "GRAPHTRAJ_CLI_CONNECTION": str(work / "child-conn.sock")}
    mcp_exchange(mcp_bin, project, child_env, [])
    say(
        tb_manual.read_text(encoding="utf-8") == stale_tb_text
        and entry_skill.read_text(encoding="utf-8") == stale_skill_text,
        "graphtraj-mcp startup with GRAPHTRAJ_CLI_CONNECTION does not refresh project-root materials",
    )

    # Now start Main graphtraj-mcp (initialize only) -> refreshes stale managed copies, preserves user edit.
    mcp_exchange(mcp_bin, project, env, [])
    say(
        tb_manual.read_bytes() == fresh_tb
        and entry_skill.read_bytes() == fresh_skill
        and res_manual.read_text(encoding="utf-8") == user_res_text,
        "Main graphtraj-mcp startup auto-refreshed stale task-breakdown/guide.md & SKILL.md and preserved user-edited research/guide.md",
    )

    # Unmanaged directory without .graphtraj-managed never gets .agents/ files on startup.
    unmanaged = work / "unmanaged-dir"
    unmanaged.mkdir(parents=True, exist_ok=True)
    mcp_exchange(mcp_bin, unmanaged, env, [])
    say(
        not (unmanaged / ".agents").exists() and not (unmanaged / ".claude").exists(),
        "Main graphtraj-mcp startup in unmanaged directory creates no .agents/ or .claude/ files",
    )

    # (d) Symmetric graphtraj uninstall --yes cleans unmodified managed files and keeps user-edited file with reminder.
    rc_un, out_un, err_un = run([gt_bin, "uninstall", "--project", str(project), "--yes"], project, env=env)
    say(
        rc_un == 0
        and not tb_manual.exists()
        and not entry_skill.exists()
        and res_manual.is_file()
        and res_manual.read_text(encoding="utf-8") == user_res_text
        and "research/guide.md" in (out_un + err_un),
        "graphtraj uninstall --yes removed unmodified manuals & SKILL.md while keeping user-edited research/guide.md with reminder",
    )

    # (e) Fast O(R) single-pass cleanup scan across 30 retired sessions + 3 worktree members.
    scan_root = work / "scan-perf"
    scan_runner = scan_root / "runner"
    scan_state = scan_root / "state"
    scan_wt = scan_root / "wt"
    scan_wt.mkdir(parents=True, exist_ok=True)

    def _mk_map(alias: str, task_id: str, parent: str | None = None) -> dict[str, Any]:
        return {
            "alias":               alias,
            "runtime":             "codex",
            "session":             f"s-{alias}",
            "task_id":             task_id,
            "team_generation":     1,
            "role":                "engineer",
            "parent":              parent,
            "retained_batch_file": str(scan_wt / "batch.yml"),
            "worktree_path":       str(scan_wt),
            "trace_file":          str(scan_wt / f"{alias}.jsonl"),
            "worker_pid":          _exited_pid(),
            "runtime_pid":         _exited_pid(),
        }

    for idx in range(30):
        tid = str(200 + idx)
        alias = f"{tid}-hist-handover0-engineer@eng_{idx}"
        rdir = scan_state / "tasks" / f"{tid}-hist" / "teams" / "1" / "traces" / alias / "runner"
        rdir.mkdir(parents=True)
        (rdir / "session.yml").write_text(
            yaml.safe_dump({"retirement": {"mapping": _mk_map(alias, tid)}}), encoding="utf-8",
        )
        (rdir / "execution.yml").write_text(yaml.safe_dump({"outcome": "completed"}), encoding="utf-8")

    lead = "90-perf-handover0-leader@lead"
    for alias, parent in ((lead, None), ("90-perf-handover0-engineer@e1", lead), ("90-perf-handover0-engineer@e2", lead)):
        sdir = scan_runner / "sessions" / alias
        sdir.mkdir(parents=True)
        (sdir / "mapping.yml").write_text(yaml.safe_dump(_mk_map(alias, "90", parent)), encoding="utf-8")
        (sdir / "execution.yml").write_text(yaml.safe_dump({"outcome": "completed"}), encoding="utf-8")

    glob_count = [0]
    real_glob = Path.glob

    def _counting_glob(self: Path, pattern: str, *args: Any, **kwargs: Any) -> Any:
        if pattern == "*/teams/*/traces/*/runner":
            glob_count[0] += 1
        return real_glob(self, pattern, *args, **kwargs)

    orig_load = project_configuration.load_project_configuration
    orig_disc = runner_project.discover_project_root
    Path.glob = _counting_glob  # type: ignore[method-assign]
    project_configuration.load_project_configuration = lambda root: SimpleNamespace(state=scan_state)  # type: ignore[assignment]
    runner_project.discover_project_root = lambda cwd: scan_root  # type: ignore[assignment]
    try:
        t0 = time.monotonic()
        target = runner_cleanup.CleanupTarget(
            project=SimpleNamespace(runner_directory=scan_runner, state_directory=scan_state, harness_root=scan_root),
            task_id="90",
            task_name="perf",
            task_directory=scan_state / "tasks" / "90-perf",
            worktree=scan_wt,
            branch="agent/90-perf",
            status="integrated",
            candidate="deadbeef",
        )
        found_maps, errs, busy = runner_cleanup._task_mappings(target)
        elapsed = time.monotonic() - t0
    finally:
        Path.glob = real_glob  # type: ignore[method-assign]
        project_configuration.load_project_configuration = orig_load  # type: ignore[assignment]
        runner_project.discover_project_root = orig_disc  # type: ignore[assignment]

    say(
        len(found_maps) == 3 and not errs and not busy and glob_count[0] == 1 and elapsed < 2.0,
        f"O(R) cleanup scan across 30 retired sessions + 3 members performed {glob_count[0]} glob in {elapsed:.3f}s",
    )

    (evidence / "v0164.json").write_text(
        json.dumps(
            {
                "manuals":       sorted(actual_manuals),
                "skills":        skill_dirs,
                "main_manual":   doc_reg.get("manual_ref"),
                "child_manual":  child_ref,
                "cleanup_globs": glob_count[0],
                "cleanup_sec":   round(elapsed, 4),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def main() -> int:
    """Dispatch one verification step and return its process exit status."""
    if len(sys.argv) == 3 and sys.argv[1] == "ag_684_probe":
        print(json.dumps(_run_ag_684_probe(Path(sys.argv[2]))))
        return 0
    if len(sys.argv) < 7:
        print("FAIL usage: v752.py <v0164|retire678|isolation> <work> <evidence> <py> <gt> <mcp>")
        return 2
    step, work, evidence, py_bin, gt_bin, mcp_bin = (
        sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], sys.argv[5], sys.argv[6],
    )
    if step == "v0164":
        check_v0164(work, evidence, py_bin, gt_bin, mcp_bin)
    elif step == "retire678":
        check_retire678(work, evidence, py_bin, gt_bin, mcp_bin)
    elif step == "isolation":
        check_isolation(work, evidence, py_bin, gt_bin, mcp_bin)
    else:
        print(f"FAIL unknown step: {step}")
        return 2
    return 0 if FAILED[0] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
