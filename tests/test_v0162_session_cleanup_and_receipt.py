"""Tests for v0.16.2: retirement native cleanup, fail-closed session cleaner, and compact worldline receipt."""

from __future__ import annotations

import io
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from click.testing import CliRunner

from graphtraj.configuration.project_configuration import (
    default_configuration_content,
    load_project_configuration,
    runner_directory,
)
from graphtraj.execution.main_continuity import claim_main
from graphtraj.execution.main_finalize import hold_liveness, release_liveness
from graphtraj.execution.runner_models import PUBLIC_ERROR_CODES, RunnerError
from graphtraj.execution.runner_retirement import (
    retire_legacy_hosted_session,
    retire_stopped_session,
)
from graphtraj.execution.runner_status import NativeCaller, runtime_caller
from graphtraj.execution.session_cleanup import clean_native_sessions
from graphtraj.graph.delivery_worldline import append_project_worldline_event, read_worldline
from graphtraj.interfaces import mcp, tools
from graphtraj.interfaces.cli import graphtraj
from graphtraj.workspace.runner_project import discover_project
from test_result_submission import result_project
from test_retire_undecided_submission_678 import _enable_project_roles, _prepare_stopped_session


def _mcp_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Send one JSON-RPC tools/call through the real MCP stdio server."""
    output = io.StringIO()
    mcp.serve(
        io.StringIO(
            json.dumps({
                "jsonrpc": "2.0",
                "id":      1,
                "method":  "tools/call",
                "params":  {"name": name, "arguments": arguments},
            }) + "\n"
        ),
        output,
    )
    return json.loads(output.getvalue())["result"]


def _seed_v5_archive(root: Path, archive_hex: str) -> Path:
    """Create a normalized graftling Session v5 archive under .graphtraj/swarm/sessions/."""
    archive_dir = root / ".graphtraj" / "swarm" / "sessions" / archive_hex
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_file = archive_dir / "session.jsonl"
    archive_file.write_text(
        '{"archiveVersion":1,"header":{"version":5,"id":"' + archive_hex + '"}}\n',
        encoding="utf-8",
    )
    return archive_file


def _seed_antigravity_session(
    app_data: Path, session_id: str, *, workspace: str | None = None,
) -> list[Path]:
    """Create Antigravity per-session native files under ``app_data``."""
    brain = app_data / "brain" / session_id
    brain.mkdir(parents=True, exist_ok=True)
    (brain / "notes.txt").write_text("native brain\n", encoding="utf-8")
    conv = app_data / "conversations" / f"{session_id}.pb"
    conv.parent.mkdir(parents=True, exist_ok=True)
    conv.write_bytes(b"pb-data")
    ann = app_data / "annotations" / f"{session_id}.pbtxt"
    ann.parent.mkdir(parents=True, exist_ok=True)
    ann.write_text(f'workspace: "{workspace or "/tmp/ordinary"}"\n', encoding="utf-8")
    return [brain, conv, ann]


def _seed_codex_session(
    codex_home: Path, session_id: str, *, cwd: str = "/tmp/ordinary", in_db: bool = True,
) -> Path:
    """Create a Codex rollout file and optional SQLite threads row."""
    rollout = codex_home / "sessions" / "2026" / f"rollout-2026-{session_id}.jsonl"
    rollout.parent.mkdir(parents=True, exist_ok=True)
    rollout.write_text(
        json.dumps({"type": "session_meta", "payload": {"id": session_id, "cwd": cwd}}) + "\n",
        encoding="utf-8",
    )
    if in_db:
        db_path = codex_home / "state_1.sqlite"
        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS threads (id TEXT PRIMARY KEY, cwd TEXT, archived INTEGER DEFAULT 0)"
            )
            conn.execute(
                "INSERT OR REPLACE INTO threads (id, cwd, archived) VALUES (?, ?, 0)",
                (session_id, cwd),
            )
            conn.commit()
        finally:
            conn.close()
    return rollout


def _seed_claude_session(claude_home: Path, session_id: str, *, cwd: str = "/tmp/ordinary") -> Path:
    """Create a Claude Code native project transcript JSONL."""
    path = claude_home / "projects" / "demo-proj" / f"{session_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"type": "user", "sessionId": session_id, "cwd": cwd}) + "\n", encoding="utf-8")
    return path


def _seed_dsh_session(dsh_home: Path, session_id: str, *, cwd: str = "/tmp/ordinary") -> Path:
    """Create a DSH native session JSONL."""
    path = dsh_home / "sessions" / f"{session_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"session_id": session_id, "cwd": cwd}) + "\n", encoding="utf-8")
    return path


def _seed_pi_session(pi_home: Path, session_id: str, *, cwd: str = "/tmp/ordinary") -> Path:
    """Create a Pi native session JSONL with standard Pi session header."""
    path = pi_home / "sessions" / "demo" / f"2026_{session_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"type": "session", "id": session_id, "cwd": cwd}) + "\n",
        encoding="utf-8",
    )
    return path


def _exited_pid() -> int:
    """Return a PID whose process has already exited."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def test_undecided_submission_in_public_error_codes() -> None:
    """RunnerError('undecided-submission', ...) preserves its public error code."""
    assert "undecided-submission" in PUBLIC_ERROR_CODES
    doc = RunnerError("undecided-submission", "Cannot retire alias.").as_document()
    assert doc == {"code": "undecided-submission", "message": "Cannot retire alias."}


def test_retire_stopped_session_cleans_native_session_and_preserves_traces_and_v5(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """retire_stopped_session invokes graftling.cleanup_native_session best-effort without harming archives."""
    runner, team_file, _commit = result_project(tmp_path)
    _enable_project_roles(tmp_path)
    claude_home = tmp_path / "claude-home"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    # Switch research@x1 to claude with a real native transcript and a Session v5 archive.
    alias = "research@x1"
    mapping = _prepare_stopped_session(tmp_path, runner, team_file, alias, parent=None)
    mapping["runtime"] = "claude"
    mapping["session"] = "claude-child-sess-1"
    (runner / "sessions" / alias / "mapping.yml").write_text(yaml.safe_dump(mapping), encoding="utf-8")
    native_file = _seed_claude_session(claude_home, "claude-child-sess-1")
    user_file = _seed_claude_session(claude_home, "claude-user-unrelated")
    v5_archive = _seed_v5_archive(tmp_path, "a" * 64)

    project = discover_project(tmp_path, require_clean_integration=False)
    result = retire_stopped_session(project, alias)

    assert result["retire_status"] == "retired"
    assert not native_file.exists()
    assert user_file.is_file()
    assert v5_archive.is_file()
    assert (Path(mapping["trace_file"]).parent / "runner" / "session.yml").is_file()


def test_retire_stopped_session_never_cleans_main_referenced_or_fails_on_cleanup_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retirement skips Main-referenced sessions and never fails if cleanup_native_session raises."""
    import graftling

    runner, team_file, _commit = result_project(tmp_path)
    _enable_project_roles(tmp_path)
    claude_home = tmp_path / "claude-home"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    alias = "research@x1"
    mapping = _prepare_stopped_session(tmp_path, runner, team_file, alias, parent=None)
    mapping["runtime"] = "claude"
    mapping["session"] = "shared-main-id"
    (runner / "sessions" / alias / "mapping.yml").write_text(yaml.safe_dump(mapping), encoding="utf-8")

    # Record the same session ID as a Main association -> must NOT be touched.
    main_assoc = runner / "main-sessions" / "finalize_main" / "session.yml"
    main_assoc.parent.mkdir(parents=True, exist_ok=True)
    main_assoc.write_text(yaml.safe_dump({"runtime": "claude", "session": "shared-main-id"}), encoding="utf-8")
    main_native = _seed_claude_session(claude_home, "shared-main-id")

    project = discover_project(tmp_path, require_clean_integration=False)
    result = retire_stopped_session(project, alias)
    assert result["retire_status"] == "retired"
    assert main_native.is_file()

    # Legacy hosted checker record cleans native session; legacy main record does NOT; cleanup error never fails retire.
    checker_alias = "checker_" + "a" * 32 + "@m1"
    checker_dir = runner / "sessions" / checker_alias
    checker_dir.mkdir(parents=True, exist_ok=True)
    checker_map = {
        "alias": checker_alias, "purpose": "checker", "parent": None, "runtime": "claude",
        "hosted": True, "role": "checker", "task_id": None, "team_generation": None,
        "worktree_path": str(tmp_path), "session": "legacy-checker-sess",
        "worker_pid": _exited_pid(), "runtime_pid": _exited_pid(),
    }
    (checker_dir / "session.yml").write_text(yaml.safe_dump({"alias": checker_alias, "purpose": "checker"}))
    (checker_dir / "mapping.yml").write_text(yaml.safe_dump(checker_map))
    checker_native = _seed_claude_session(claude_home, "legacy-checker-sess")

    legacy_res = retire_legacy_hosted_session(project, checker_alias, checker_map)
    assert legacy_res["retire_status"] == "retired"
    assert not checker_native.exists()

    main_alias = "main_" + "b" * 32 + "@m1"
    main_dir = runner / "sessions" / main_alias
    main_dir.mkdir(parents=True, exist_ok=True)
    main_map = {
        "alias": main_alias, "purpose": "main", "parent": None, "runtime": "claude",
        "hosted": True, "role": "main", "task_id": None, "team_generation": None,
        "worktree_path": str(tmp_path), "session": "legacy-main-sess",
        "worker_pid": _exited_pid(), "runtime_pid": _exited_pid(),
    }
    (main_dir / "session.yml").write_text(yaml.safe_dump({"alias": main_alias, "purpose": "main"}))
    (main_dir / "mapping.yml").write_text(yaml.safe_dump(main_map))
    legacy_main_native = _seed_claude_session(claude_home, "legacy-main-sess")

    legacy_main_res = retire_legacy_hosted_session(project, main_alias, main_map)
    assert legacy_main_res["retire_status"] == "retired"
    assert legacy_main_native.is_file()

    # Even if cleanup_native_session raises unexpectedly, retirement still succeeds.
    monkeypatch.setattr(graftling, "cleanup_native_session", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    checker2 = "checker_" + "c" * 32 + "@m1"
    c2_dir = runner / "sessions" / checker2
    c2_dir.mkdir(parents=True, exist_ok=True)
    c2_map = {**checker_map, "alias": checker2, "session": "boom-sess"}
    (c2_dir / "session.yml").write_text(yaml.safe_dump({"alias": checker2, "purpose": "checker"}))
    (c2_dir / "mapping.yml").write_text(yaml.safe_dump(c2_map))
    assert retire_legacy_hosted_session(project, checker2, c2_map)["retire_status"] == "retired"


def test_worldline_append_returns_compact_receipt_while_persisting_full_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MCP worldline_append and CLI worldline append return compact receipts without echoing large input."""
    project = tmp_path / "proj"
    (project / ".graphtraj").mkdir(parents=True)
    (project / ".graphtraj" / "config.yml").write_text(
        default_configuration_content(project, project), encoding="utf-8",
    )
    evidence = project / "evidence.md"
    evidence.write_text("ok\n", encoding="utf-8")
    monkeypatch.chdir(project)
    monkeypatch.setattr(mcp.CodexMainRecovery, "from_request", staticmethod(lambda _meta: None))

    # 1. Event without task_id via MCP.
    big_reason = "Detailed explanation " * 80
    res1 = _mcp_call("tasks", {
        "action": "execute",
        "feature": "worldline_append",
        "arguments": {
            "event": {
                "event":               "user-decision",
                "caused_by_event_ids": [],
                "evidence_refs":       ["evidence.md"],
                "decision":            "proceed",
                "reason":              big_reason,
            },
        },
    })
    assert not res1["isError"], res1
    doc1 = res1["structuredContent"]
    assert set(doc1) == {"event_id", "captured_at", "event"}
    assert doc1["event"] == "user-decision"
    assert "reason" not in doc1 and "decision" not in doc1 and "evidence_refs" not in doc1

    # 2. Event WITH task_id via CLI.
    event_file = project / "event.json"
    event_file.write_text(
        json.dumps({
            "event":               "task-note",
            "task_id":             "742",
            "caused_by_event_ids": [doc1["event_id"]],
            "evidence_refs":       ["evidence.md"],
            "summary":             "Long text that must persist on disk but not echo in receipt.",
        }),
        encoding="utf-8",
    )
    cli_res = CliRunner().invoke(graphtraj.main, ["worldline", "append", "--event-file", str(event_file)])
    assert cli_res.exit_code == 0, cli_res.output
    doc2 = yaml.safe_load(cli_res.stdout)
    assert set(doc2) == {"event_id", "captured_at", "event", "task_id"}
    assert doc2["task_id"] == "742"
    assert "summary" not in doc2

    # 3. Full events remain persisted on disk and readable via worldline_read.
    cfg = load_project_configuration(project)
    stored = read_worldline(cfg.state, cfg.harness_root)
    assert len(stored) == 2
    assert stored[0]["reason"] == big_reason
    assert stored[0]["decision"] == "proceed"
    assert stored[1]["task_id"] == "742"
    assert stored[1]["summary"] == "Long text that must persist on disk but not echo in receipt."


def test_session_cleanup_fail_closed_across_all_five_runtimes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fail-closed attribution cleans only provable checkers/probes & retired/cleaned children."""
    project = tmp_path / "proj"
    (project / ".graphtraj").mkdir(parents=True)
    (project / ".graphtraj" / "config.yml").write_text(
        default_configuration_content(project, project), encoding="utf-8",
    )
    cfg    = load_project_configuration(project)
    runner = runner_directory(project)
    state  = cfg.state
    monkeypatch.chdir(project)
    monkeypatch.setattr(mcp.CodexMainRecovery, "from_request", staticmethod(lambda _meta: None))
    for env_var in ("ANTIGRAVITY_CONVERSATION_ID", "CODEX_THREAD_ID", "CLAUDE_SESSION_ID"):
        monkeypatch.delenv(env_var, raising=False)

    # Isolated runtime homes (never touch real user home).
    ag_child_home   = tmp_path / "homes" / "ag-children"
    ag_default_home = tmp_path / "homes" / "ag-default"
    codex_home      = tmp_path / "homes" / "codex"
    claude_home     = tmp_path / "homes" / "claude"
    dsh_home        = tmp_path / "homes" / "dsh"
    pi_home         = tmp_path / "homes" / "pi"
    runtime_homes = {
        "antigravity": [ag_child_home, ag_default_home],
        "codex":       codex_home,
        "claude":      claude_home,
        "dsh":         dsh_home,
        "pi":          pi_home,
    }

    # --- Task states ---
    # Task 10: integrated + worktree cleaned up (absent)
    t10 = state / "tasks" / "10-done-cleaned"
    t10.mkdir(parents=True)
    (t10 / "task.yml").write_text(yaml.safe_dump({
        "task_id": "10", "task_name": "done-cleaned", "status": "integrated",
        "disposition": "active", "worktree": ".graphtraj/worktrees/10-done-cleaned",
    }), encoding="utf-8")

    # Task 11: cancelled + worktree cleaned up (absent)
    t11 = state / "tasks" / "11-cancel-cleaned"
    t11.mkdir(parents=True)
    (t11 / "task.yml").write_text(yaml.safe_dump({
        "task_id": "11", "task_name": "cancel-cleaned", "status": "implementing",
        "disposition": "cancelled", "worktree": ".graphtraj/worktrees/11-cancel-cleaned",
    }), encoding="utf-8")

    # Task 12: integrated BUT worktree STILL EXISTS -> standby member must stay protected!
    t12 = state / "tasks" / "12-done-still-has-wt"
    t12.mkdir(parents=True)
    wt12 = project / ".graphtraj/worktrees/12-done-still-has-wt"
    wt12.mkdir(parents=True)
    (t12 / "task.yml").write_text(yaml.safe_dump({
        "task_id": "12", "task_name": "done-still-has-wt", "status": "integrated",
        "disposition": "active", "worktree": ".graphtraj/worktrees/12-done-still-has-wt",
    }), encoding="utf-8")

    # Task 13: unfinished (implementing) + worktree exists -> active/standby member protected!
    t13 = state / "tasks" / "13-active-work"
    t13.mkdir(parents=True)
    wt13 = project / ".graphtraj/worktrees/13-active-work"
    wt13.mkdir(parents=True)
    (t13 / "task.yml").write_text(yaml.safe_dump({
        "task_id": "13", "task_name": "active-work", "status": "implementing",
        "disposition": "active", "worktree": ".graphtraj/worktrees/13-active-work",
    }), encoding="utf-8")

    # --- Protected Main & Caller & Live Check sessions ---
    main_dir = runner / "main-sessions" / "finalize_ag"
    main_dir.mkdir(parents=True)
    (main_dir / "session.yml").write_text(
        yaml.safe_dump({"runtime": "antigravity", "session": "ag-main-1"}), encoding="utf-8",
    )
    claim_main(runner, {"runtime": "codex", "session": "codex-main-claimed"}, "codex:SessionStart")
    ag_main_paths = _seed_antigravity_session(ag_default_home, "ag-main-1")
    codex_main_path = _seed_codex_session(codex_home, "codex-main-claimed")
    ag_caller_paths = _seed_antigravity_session(ag_default_home, "ag-caller-now")

    # Completed check record (eligible) vs live locked check record (protected).
    done_chk = main_dir / "checks" / "donechk"
    done_chk.mkdir(parents=True)
    (done_chk / "session.yml").write_text(
        yaml.safe_dump({"runtime": "claude", "session": "claude-chk-done"}), encoding="utf-8",
    )
    (done_chk / "execution.yml").write_text(yaml.safe_dump({"outcome": "completed"}), encoding="utf-8")
    claude_chk_file = _seed_claude_session(claude_home, "claude-chk-done")

    live_chk = main_dir / "checks" / "livechk"
    live_chk.mkdir(parents=True)
    (live_chk / "session.yml").write_text(
        yaml.safe_dump({"runtime": "claude", "session": "claude-chk-live"}), encoding="utf-8",
    )
    claude_live_file = _seed_claude_session(claude_home, "claude-chk-live")

    # Even if a check record wrongly named Main's ID, Main protection wins!
    bad_chk = main_dir / "checks" / "badchk"
    bad_chk.mkdir(parents=True)
    (bad_chk / "session.yml").write_text(
        yaml.safe_dump({"runtime": "antigravity", "session": "ag-main-1"}), encoding="utf-8",
    )
    (bad_chk / "execution.yml").write_text(yaml.safe_dump({"outcome": "completed"}), encoding="utf-8")

    # --- Ephemeral workspace prefix sessions (eligible without needing a check record) ---
    ag_checker_paths = _seed_antigravity_session(
        ag_default_home, "ag-ephemeral-checker", workspace="/tmp/graphtraj-antigravity-checker-abc123",
    )
    ag_probe_paths = _seed_antigravity_session(
        ag_default_home, "ag-ephemeral-probe", workspace="/tmp/graftling-agy-models-xyz789",
    )

    # --- Retired / cleaned-Task child sessions (eligible) ---
    # 1. Retired relocated trace member (antigravity in graftling-children)
    trace_runner = t10 / "teams" / "1" / "traces" / "10-done-handover0-eng@eng" / "runner"
    trace_runner.mkdir(parents=True)
    (trace_runner / "session.yml").write_text(yaml.safe_dump({
        "alias": "10-done-handover0-eng@eng",
        "retirement": {"member": "eng", "mapping": {
            "alias": "10-done-handover0-eng@eng", "runtime": "antigravity",
            "session": "ag-retired-child", "task_id": "10",
        }},
    }), encoding="utf-8")
    ag_retired_paths = _seed_antigravity_session(ag_child_home, "ag-retired-child")

    # 2. Standby member of integrated + worktree-cleaned Task 10 (codex, rollout only so no real codex binary needed)
    s10 = runner / "sessions" / "10-done-handover0-lead@lead"
    s10.mkdir(parents=True)
    (s10 / "mapping.yml").write_text(yaml.safe_dump({
        "alias": "10-done-handover0-lead@lead", "runtime": "codex", "session": "codex-cleaned-t10",
        "task_id": "10", "worker_pid": _exited_pid(), "runtime_pid": _exited_pid(),
    }), encoding="utf-8")
    codex_t10_path = _seed_codex_session(codex_home, "codex-cleaned-t10", in_db=False)

    # 3. Standby member of cancelled + worktree-cleaned Task 11 (dsh)
    s11 = runner / "sessions" / "11-cancel-handover0-eng@eng"
    s11.mkdir(parents=True)
    (s11 / "mapping.yml").write_text(yaml.safe_dump({
        "alias": "11-cancel-handover0-eng@eng", "runtime": "dsh", "session": "dsh-cleaned-t11",
        "task_id": "11", "worker_pid": _exited_pid(), "runtime_pid": _exited_pid(),
    }), encoding="utf-8")
    dsh_t11_path = _seed_dsh_session(dsh_home, "dsh-cleaned-t11")

    # 4. Retired swarm agent record (pi)
    swarm_agents = project / ".graphtraj" / "swarm" / "control" / "agents"
    swarm_agents.mkdir(parents=True)
    (swarm_agents / "agent-pi-retired.json").write_text(json.dumps({
        "agent": "agent-pi-retired", "runtime": "pi", "session": "pi-retired-swarm",
        "retired_at": "2026-12-23T09:00:00Z", "host": "claude",
    }), encoding="utf-8")
    pi_retired_path = _seed_pi_session(pi_home, "pi-retired-swarm")

    # 5. Active swarm agent record (pi) -> PROTECTED
    (swarm_agents / "agent-pi-active.json").write_text(json.dumps({
        "agent": "agent-pi-active", "runtime": "pi", "session": "pi-active-swarm",
        "retired_at": None, "host": "claude",
    }), encoding="utf-8")
    pi_active_path = _seed_pi_session(pi_home, "pi-active-swarm")

    # 6. Standby member of Task 12 (worktree still exists) -> PROTECTED
    s12 = runner / "sessions" / "12-done-handover0-eng@eng"
    s12.mkdir(parents=True)
    (s12 / "mapping.yml").write_text(yaml.safe_dump({
        "alias": "12-done-handover0-eng@eng", "runtime": "claude", "session": "claude-t12-wt-exists",
        "task_id": "12", "worker_pid": _exited_pid(), "runtime_pid": _exited_pid(),
    }), encoding="utf-8")
    claude_t12_path = _seed_claude_session(claude_home, "claude-t12-wt-exists")

    # 7. Standby member of unfinished Task 13 -> PROTECTED
    s13 = runner / "sessions" / "13-active-handover0-eng@eng"
    s13.mkdir(parents=True)
    (s13 / "mapping.yml").write_text(yaml.safe_dump({
        "alias": "13-active-handover0-eng@eng", "runtime": "dsh", "session": "dsh-t13-active",
        "task_id": "13", "worker_pid": _exited_pid(), "runtime_pid": _exited_pid(),
    }), encoding="utf-8")
    dsh_t13_path = _seed_dsh_session(dsh_home, "dsh-t13-active")

    # 8. Worldline member event for cleaned Task 10 (claude) -> eligible
    append_project_worldline_event(state, project, {
        "event": "result-submitted", "task_id": "10", "runtime": "claude",
        "alias": "10-done-handover0-rev@rev", "session": "claude-wl-t10",
        "caused_by_event_ids": [], "evidence_refs": [],
    })
    claude_wl_path = _seed_claude_session(claude_home, "claude-wl-t10")

    # --- Unattributed user conversations across ALL 5 runtimes -> PROTECTED ---
    ag_user_paths    = _seed_antigravity_session(ag_default_home, "ag-user-conv")
    codex_user_path  = _seed_codex_session(codex_home, "codex-user-conv")
    claude_user_path = _seed_claude_session(claude_home, "claude-user-conv")
    dsh_user_path    = _seed_dsh_session(dsh_home, "dsh-user-conv")
    pi_user_path     = _seed_pi_session(pi_home, "pi-user-conv")

    # Also seed a Session v5 archive that must stay untouched.
    v5_archive = _seed_v5_archive(project, "b" * 64)

    # Hold liveness lock on live_chk during the scan.
    hold_liveness(live_chk)
    try:
        # 1. Dry-run preview (default apply=False): matches exact 7 eligible sessions, deletes NOTHING.
        preview = clean_native_sessions(
            project,
            apply=False,
            runtime_homes=runtime_homes,
            caller_sessions=[("antigravity", "ag-caller-now")],
        )
        assert preview["mode"] == "dry_run"
        cand_map = {(c["runtime"], c["session_id"]): c for c in preview["candidates"]}
        assert set(cand_map) == {
            ("antigravity", "ag-ephemeral-checker"),
            ("antigravity", "ag-ephemeral-probe"),
            ("antigravity", "ag-retired-child"),
            ("codex",       "codex-cleaned-t10"),
            ("claude",      "claude-chk-done"),
            ("claude",      "claude-wl-t10"),
            ("dsh",         "dsh-cleaned-t11"),
            ("pi",          "pi-retired-swarm"),
        }
        assert cand_map[("antigravity", "ag-ephemeral-checker")]["category"] == "ephemeral_checker_or_probe"
        assert cand_map[("antigravity", "ag-ephemeral-probe")]["category"] == "ephemeral_checker_or_probe"
        assert cand_map[("claude", "claude-chk-done")]["category"] == "ephemeral_checker_or_probe"
        assert cand_map[("antigravity", "ag-retired-child")]["category"] == "retired_or_cleaned_child"
        assert all(c["action"] == "would_clean" for c in preview["candidates"])
        assert preview["summary"]["matched"] == 8
        assert preview["summary"]["cleaned"] == 0

        prot_map = {(p["runtime"], p["session_id"]): p["reason"] for p in preview["skipped_protected"]}
        assert prot_map[("antigravity", "ag-main-1")] == "main_session"
        assert prot_map[("codex", "codex-main-claimed")] == "main_session"
        assert prot_map[("antigravity", "ag-caller-now")] == "caller_session"
        if os.name != "nt":
            assert prot_map[("claude", "claude-chk-live")] == "live_check"
        assert prot_map[("claude", "claude-t12-wt-exists")] == "active_or_standby_member"
        assert prot_map[("dsh", "dsh-t13-active")] == "active_or_standby_member"
        assert prot_map[("pi", "pi-active-swarm")] == "active_or_standby_member"
        for rt, sid in (
            ("antigravity", "ag-user-conv"),
            ("codex",       "codex-user-conv"),
            ("claude",      "claude-user-conv"),
            ("dsh",         "dsh-user-conv"),
            ("pi",          "pi-user-conv"),
        ):
            assert prot_map[(rt, sid)] == "unattributed_user_session"

        # Every file still exists after dry-run.
        assert all(p.exists() for p in (*ag_checker_paths, *ag_probe_paths, *ag_retired_paths))
        assert codex_t10_path.is_file() and claude_chk_file.is_file() and claude_wl_path.is_file()
        assert dsh_t11_path.is_file() and pi_retired_path.is_file()

        # 2. Apply cleanup: deletes ONLY the 8 eligible sessions; protects EVERY Main, caller, active, live, user session!
        applied = clean_native_sessions(
            project,
            apply=True,
            runtime_homes=runtime_homes,
            caller_sessions=[("antigravity", "ag-caller-now")],
        )
        assert applied["mode"] == "apply"
        assert applied["summary"]["matched"] == 8
        assert applied["summary"]["cleaned"] == 8
        assert applied["summary"]["errors"] == 0

        for path in (*ag_checker_paths, *ag_probe_paths, *ag_retired_paths):
            assert not path.exists()
        assert not codex_t10_path.exists()
        assert not claude_chk_file.exists()
        assert not claude_wl_path.exists()
        assert not dsh_t11_path.exists()
        assert not pi_retired_path.exists()

        # Every protected session & archive & trace is 100% intact!
        for path in (*ag_main_paths, *ag_caller_paths, *ag_user_paths):
            assert path.exists()
        assert codex_main_path.is_file() and codex_user_path.is_file()
        assert claude_live_file.is_file() and claude_t12_path.is_file() and claude_user_path.is_file()
        assert dsh_t13_path.is_file() and dsh_user_path.is_file()
        assert pi_active_path.is_file() and pi_user_path.is_file()
        assert v5_archive.is_file()
        assert (trace_runner / "session.yml").is_file()
        assert (done_chk / "session.yml").is_file()

        # 3. Repeat apply is idempotent: 0 candidates remaining.
        again = clean_native_sessions(
            project,
            apply=True,
            runtime_homes=runtime_homes,
            caller_sessions=[("antigravity", "ag-caller-now")],
        )
        assert again["summary"]["matched"] == 0
        assert again["summary"]["cleaned"] == 0
        assert again["summary"]["already_absent_attributed"] >= 6
    finally:
        release_liveness(live_chk)


def test_sessions_clean_cli_and_mcp_surfaces_and_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI `graphtraj sessions clean` and MCP `session_cleanup` enforce dry-run default, flags, and authority."""
    project = tmp_path / "proj"
    (project / ".graphtraj").mkdir(parents=True)
    (project / ".graphtraj" / "config.yml").write_text(
        default_configuration_content(project, project), encoding="utf-8",
    )
    runner = runner_directory(project)
    claude_home = tmp_path / "iso-claude"
    dsh_home    = tmp_path / "iso-dsh"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))
    monkeypatch.setenv("DSH_HOME", str(dsh_home))
    monkeypatch.chdir(project)
    monkeypatch.setattr(mcp.CodexMainRecovery, "from_request", staticmethod(lambda _meta: None))
    for env_var in ("ANTIGRAVITY_CONVERSATION_ID", "CODEX_THREAD_ID", "CLAUDE_SESSION_ID"):
        monkeypatch.delenv(env_var, raising=False)

    # Seed one retired claude session + one retired dsh session + one user claude session.
    s_claude = runner / "sessions" / "1-demo-handover0-eng@eng"
    s_claude.mkdir(parents=True)
    (s_claude / "session.yml").write_text(yaml.safe_dump({
        "alias": "1-demo-handover0-eng@eng",
        "retirement": {"member": "eng", "mapping": {
            "alias": "1-demo-handover0-eng@eng", "runtime": "claude",
            "session": "claude-ret-1", "task_id": "1",
        }},
    }), encoding="utf-8")
    claude_ret_file  = _seed_claude_session(claude_home, "claude-ret-1")
    claude_user_file = _seed_claude_session(claude_home, "claude-user-keep")

    s_dsh = runner / "sessions" / "1-demo-handover0-rev@rev"
    s_dsh.mkdir(parents=True)
    (s_dsh / "session.yml").write_text(yaml.safe_dump({
        "alias": "1-demo-handover0-rev@rev",
        "retirement": {"member": "rev", "mapping": {
            "alias": "1-demo-handover0-rev@rev", "runtime": "dsh",
            "session": "dsh-ret-1", "task_id": "1",
        }},
    }), encoding="utf-8")
    dsh_ret_file = _seed_dsh_session(dsh_home, "dsh-ret-1")

    cli = CliRunner()

    # Conflicting --apply + --dry-run is rejected.
    conflict = cli.invoke(graphtraj.main, ["sessions", "clean", "--apply", "--dry-run"])
    assert conflict.exit_code == 2
    assert "Cannot combine --apply and --dry-run" in conflict.output

    # Default CLI preview (--runtime claude --json) leaves both files on disk.
    dry = cli.invoke(graphtraj.main, ["sessions", "clean", "--runtime", "claude", "--json"])
    assert dry.exit_code == 0, dry.output
    dry_doc = json.loads(dry.stdout)
    assert dry_doc["mode"] == "dry_run"
    assert dry_doc["runtimes"] == ["claude"]
    assert [c["session_id"] for c in dry_doc["candidates"]] == ["claude-ret-1"]
    assert claude_ret_file.is_file() and dsh_ret_file.is_file()

    # MCP default (apply omitted -> False) previews without deleting.
    mcp_dry = _mcp_call("tasks", {
        "action": "execute", "feature": "session_cleanup",
        "arguments": {"runtimes": ["claude"]},
    })
    assert not mcp_dry["isError"], mcp_dry
    assert mcp_dry["structuredContent"]["mode"] == "dry_run"
    assert claude_ret_file.is_file()

    # MCP apply=True cleans claude-ret-1 only, keeps claude-user-keep and dsh-ret-1.
    mcp_apply = _mcp_call("tasks", {
        "action": "execute", "feature": "session_cleanup",
        "arguments": {"apply": True, "runtimes": ["claude"]},
    })
    assert not mcp_apply["isError"], mcp_apply
    assert mcp_apply["structuredContent"]["summary"]["cleaned"] == 1
    assert not claude_ret_file.exists()
    assert claude_user_file.is_file()
    assert dsh_ret_file.is_file()

    # CLI --apply --runtime dsh --json cleans dsh-ret-1.
    cli_apply = cli.invoke(graphtraj.main, ["sessions", "clean", "--apply", "--runtime", "dsh", "--json"])
    assert cli_apply.exit_code == 0, cli_apply.output
    assert json.loads(cli_apply.stdout)["summary"]["cleaned"] == 1
    assert not dsh_ret_file.exists()

    # Managed child agent caller is refused with authority-denied; NativeCaller Main is permitted.
    with runtime_caller(runner, "1-demo-handover0-eng@eng"):
        with pytest.raises(RunnerError) as exc_info:
            tools.TOOLS["session_cleanup"].handler({"apply": False}, cwd=project)
    assert exc_info.value.code == "authority-denied"

    with runtime_caller(runner, NativeCaller("claude-user-keep", {"runtime": "claude", "session": "claude-user-keep"})):
        ok = tools.TOOLS["session_cleanup"].handler({"apply": False, "runtimes": ["claude"]}, cwd=project)
    assert not ok.failed
    assert any(
        item["session_id"] == "claude-user-keep" and item["reason"] == "caller_session"
        for item in ok.document["skipped_protected"]
    )


def test_antigravity_user_conversation_mentioning_ephemeral_prefix_stays_protected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """User conversations mentioning ephemeral prefixes in .pb, brain/, or non-workspace pbtxt lines stay untouched."""
    project = tmp_path / "proj"
    (project / ".graphtraj").mkdir(parents=True)
    (project / ".graphtraj" / "config.yml").write_text(
        default_configuration_content(project, project), encoding="utf-8",
    )
    monkeypatch.chdir(project)
    for env_var in ("ANTIGRAVITY_CONVERSATION_ID", "CODEX_THREAD_ID", "CLAUDE_SESSION_ID"):
        monkeypatch.delenv(env_var, raising=False)

    ag_default = tmp_path / "ag-default"

    # 1. Unattributed user conversation whose .pb, brain notes, and pbtxt title mention BOTH prefixes.
    user_pb_paths = _seed_antigravity_session(ag_default, "ag-user-mentions-prefix", workspace="/tmp/real-user-repo")
    (ag_default / "conversations" / "ag-user-mentions-prefix.pb").write_bytes(
        b"user discussed /tmp/graphtraj-antigravity-checker-abc and /tmp/graftling-agy-models-xyz"
    )
    (ag_default / "brain" / "ag-user-mentions-prefix" / "notes.md").write_text(
        "Investigating /tmp/graphtraj-antigravity-checker-abc and /tmp/graftling-agy-models-xyz\n",
        encoding="utf-8",
    )
    (ag_default / "annotations" / "ag-user-mentions-prefix.pbtxt").write_text(
        'title: "Check /tmp/graphtraj-antigravity-checker-abc"\n'
        'summary: "/tmp/graftling-agy-models-xyz"\n'
        'workspace: "/tmp/real-user-repo"\n',
        encoding="utf-8",
    )

    # 2. Genuine ephemeral checker with file:// URI in workspace_uri field -> MUST be cleaned.
    checker_uri_paths = _seed_antigravity_session(ag_default, "ag-real-checker-uri")
    (ag_default / "annotations" / "ag-real-checker-uri.pbtxt").write_text(
        'workspace_uri: "file:///tmp/graphtraj-antigravity-checker-real99/"\n',
        encoding="utf-8",
    )

    result = clean_native_sessions(
        project,
        apply=True,
        runtimes=["antigravity"],
        runtime_homes={"antigravity": ag_default},
    )
    assert [c["session_id"] for c in result["candidates"]] == ["ag-real-checker-uri"]
    assert result["summary"]["cleaned"] == 1
    assert all(not p.exists() for p in checker_uri_paths)
    assert all(p.exists() for p in user_pb_paths)
    assert any(
        item["session_id"] == "ag-user-mentions-prefix" and item["reason"] == "unattributed_user_session"
        for item in result["skipped_protected"]
    )


def test_retire_protects_continuity_claimed_main_and_unreadable_continuity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_cleanup_retired_native_session never cleans a Main claimed in continuity.jsonl (and fails closed if unreadable)."""
    runner, team_file, _commit = result_project(tmp_path)
    _enable_project_roles(tmp_path)
    claude_home = tmp_path / "claude-home"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    # Main claimed ONLY in main-sessions/continuity.jsonl (no finalize_*/session.yml).
    claim_main(runner, {"runtime": "claude", "session": "continuity-main-only"}, "claude:SessionStart")
    main_native = _seed_claude_session(claude_home, "continuity-main-only")

    alias = "research@x1"
    mapping = _prepare_stopped_session(tmp_path, runner, team_file, alias, parent=None)
    mapping["runtime"] = "claude"
    mapping["session"] = "continuity-main-only"
    (runner / "sessions" / alias / "mapping.yml").write_text(yaml.safe_dump(mapping), encoding="utf-8")

    project = discover_project(tmp_path, require_clean_integration=False)
    assert retire_stopped_session(project, alias)["retire_status"] == "retired"
    assert main_native.is_file()

    # Corrupt/unreadable continuity.jsonl fails closed and keeps native session intact.
    (runner / "main-sessions" / "continuity.jsonl").write_text("{not-valid-json\n", encoding="utf-8")
    checker_alias = "checker_" + "d" * 32 + "@m1"
    c_dir = runner / "sessions" / checker_alias
    c_dir.mkdir(parents=True, exist_ok=True)
    c_map = {
        "alias": checker_alias, "purpose": "checker", "parent": None, "runtime": "claude",
        "hosted": True, "role": "checker", "task_id": None, "team_generation": None,
        "worktree_path": str(tmp_path), "session": "guard-on-corrupt-continuity",
        "worker_pid": _exited_pid(), "runtime_pid": _exited_pid(),
    }
    (c_dir / "session.yml").write_text(yaml.safe_dump({"alias": checker_alias, "purpose": "checker"}))
    (c_dir / "mapping.yml").write_text(yaml.safe_dump(c_map))
    guarded_native = _seed_claude_session(claude_home, "guard-on-corrupt-continuity")

    assert retire_legacy_hosted_session(project, checker_alias, c_map)["retire_status"] == "retired"
    assert guarded_native.is_file()


def test_session_cleanup_fail_closed_on_symlinked_mapping_yml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A symlinked or unreadable mapping.yml never falls through to session.yml's retirement block."""
    project = tmp_path / "proj"
    (project / ".graphtraj").mkdir(parents=True)
    (project / ".graphtraj" / "config.yml").write_text(
        default_configuration_content(project, project), encoding="utf-8",
    )
    runner = runner_directory(project)
    claude_home = tmp_path / "claude-home"
    monkeypatch.chdir(project)
    for env_var in ("ANTIGRAVITY_CONVERSATION_ID", "CODEX_THREAD_ID", "CLAUDE_SESSION_ID"):
        monkeypatch.delenv(env_var, raising=False)

    entry = runner / "sessions" / "1-demo-handover0-eng@eng"
    entry.mkdir(parents=True)
    # Symlinked mapping.yml + retirement block in session.yml -> must NOT fall through as retired.
    (entry / "mapping.yml").symlink_to(tmp_path / "dangling-target.yml")
    (entry / "session.yml").write_text(yaml.safe_dump({
        "alias": "1-demo-handover0-eng@eng",
        "retirement": {"member": "eng", "mapping": {
            "alias": "1-demo-handover0-eng@eng", "runtime": "claude",
            "session": "claude-symlink-mapping", "task_id": "1",
        }},
    }), encoding="utf-8")
    native_file = _seed_claude_session(claude_home, "claude-symlink-mapping")

    result = clean_native_sessions(
        project,
        apply=True,
        runtimes=["claude"],
        runtime_homes={"claude": claude_home},
    )
    assert result["candidates"] == []
    assert native_file.is_file()
