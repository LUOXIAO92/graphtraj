"""Tests for Antigravity host in-memory ConversationService archiving, checker cleanup and legacy sweep (684).

Captures ``urllib.request.OpenerDirector.open`` requests to local Antigravity
``ConversationService`` Connect endpoints (``UpdateConversation`` and
``DeleteConversation``) without requiring sandbox sockets, alongside real
stand-in ``agy`` subprocesses. Never runs real Antigravity or touches the
user's real home directory.
"""

from __future__ import annotations

from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any, Iterator
import urllib.request
from uuid import uuid4

import pytest
import yaml

from graftling.antigravity import AgentapiEnvironment
from graphtraj.configuration.project_configuration import default_configuration_content, runner_directory
from graphtraj.execution.agent_driver import AdapterDriver
from graphtraj.execution.main_continuity import claim_main
from graphtraj.execution.runner_retirement import retire_legacy_hosted_session, retire_stopped_session
from graphtraj.execution.session_cleanup import clean_native_sessions
from graphtraj.interfaces.agents import GraphTrajAgents
from graphtraj.runtimes.antigravity import host as ag_host
from graphtraj.runtimes.antigravity import stop_hook
from graphtraj.runtimes.antigravity.host import (
    active_conversation_service,
    cleanup_endpoint_kwargs,
    main_host_calls,
    notice_push,
)
from graphtraj.workspace.runner_project import discover_project
from test_main_finalize_quiet_delay import isolated_environment
from test_result_submission import result_project
from test_retire_undecided_submission_678 import _enable_project_roles, _prepare_stopped_session
from test_role_organization import CONFIG, ROLES


CSRF_TOKEN = "csrf-stand-in-684-test-only"
LS_ADDRESS = "127.0.0.1:41999"


class _FakeHttpResponse:
    """Minimal context-manager HTTP response for local ConversationService request verification."""

    def __init__(self, status: int = 200) -> None:
        self.status = status

    def __enter__(self) -> "_FakeHttpResponse":
        return self

    def __exit__(self, *_: object) -> None:
        return None


class CapturedConversationService:
    """Thread-safe recorder of urllib POST calls to local Antigravity ConversationService."""

    def __init__(self, address: str = LS_ADDRESS) -> None:
        self.address = address
        self.calls: list[dict[str, Any]] = []
        self.lock = threading.Lock()

    def record(self, request: urllib.request.Request) -> _FakeHttpResponse:
        """Record one ``urllib.request.Request`` and return a 200 response."""
        headers = {key.lower(): value for key, value in request.header_items()}
        body    = json.loads(request.data.decode("utf-8")) if request.data else {}
        with self.lock:
            self.calls.append({
                "url":          request.full_url,
                "method":       request.get_method(),
                "token":        headers.get("x-antigravity-csrf-token"),
                "protocol":     headers.get("connect-protocol-version"),
                "content_type": headers.get("content-type"),
                "body":         body,
            })
        return _FakeHttpResponse(200)

    def recorded(self, rpc_method: str | None = None) -> list[dict[str, Any]]:
        """Return recorded calls, optionally filtered by ConversationService RPC method name."""
        with self.lock:
            items = list(self.calls)
        if rpc_method is None:
            return items
        suffix = f"/product.v1.ConversationService/{rpc_method}"
        return [item for item in items if item["url"].endswith(suffix)]


@pytest.fixture
def conversation_service(monkeypatch: pytest.MonkeyPatch) -> CapturedConversationService:
    """Capture ``urllib.request.OpenerDirector.open`` calls to local ConversationService."""
    recorder = CapturedConversationService()

    def fake_open(
        self: object,
        request: urllib.request.Request,
        timeout: float | None = None,
    ) -> _FakeHttpResponse:
        return recorder.record(request)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", fake_open)
    return recorder


def _wait_until(condition, timeout: float = 10.0) -> None:
    """Poll ``condition()`` until truthy or raise AssertionError on timeout."""
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting for expected ConversationService call"
        time.sleep(0.02)


def _seed_ag_session(app_data: Path, session_id: str, *, workspace: str | None = None) -> list[Path]:
    """Create minimal Antigravity native files under ``app_data`` for ``session_id``."""
    brain = app_data / "brain" / session_id
    brain.mkdir(parents=True, exist_ok=True)
    (brain / "notes.txt").write_text("brain data\n", encoding="utf-8")
    conv = app_data / "conversations" / f"{session_id}.pb"
    conv.parent.mkdir(parents=True, exist_ok=True)
    conv.write_bytes(b"pb")
    ann = app_data / "annotations" / f"{session_id}.pbtxt"
    ann.parent.mkdir(parents=True, exist_ok=True)
    ann.write_text(f'workspace: "{workspace or "/tmp/ordinary"}"\n', encoding="utf-8")
    return [brain, conv, ann]


def _make_project(tmp_path: Path) -> Path:
    """Create a minimal GraphTraj project directory with config.yml and roles.yml."""
    project = (tmp_path / "proj").resolve()
    (project / ".graphtraj").mkdir(parents=True)
    (project / ".graphtraj" / "config.yml").write_text(CONFIG, encoding="utf-8")
    (project / ".graphtraj" / "roles.yml").write_text(ROLES, encoding="utf-8")
    return project


def test_adapter_driver_conversation_service_is_lazy_on_non_antigravity_paths(tmp_path: Path) -> None:
    """Accessing driver.conversation_service before antigravity use returns None without importing graftling.antigravity."""
    project = _make_project(tmp_path)
    code = (
        "import sys; from pathlib import Path; "
        "from graphtraj.interfaces.agents import GraphTrajAgents; "
        f"agents = GraphTrajAgents(Path({str(project)!r})); "
        "assert agents.driver.conversation_service is None; "
        "assert not any(m == 'graftling.antigravity' or m.startswith('graftling.antigravity.') for m in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30)

    # Once antigravity is initialized and wired, driver.conversation_service forwards to it.
    agents = GraphTrajAgents(project)
    assert isinstance(agents.driver, AdapterDriver)
    assert agents.driver.conversation_service is None
    callback = lambda: ("127.0.0.1:1234", CSRF_TOKEN)
    agents.driver.antigravity.conversation_service = callback
    assert agents.driver.conversation_service is callback
    assert agents.driver.conversation_service() == ("127.0.0.1:1234", CSRF_TOKEN)


def test_host_serve_wires_in_memory_conversation_service_late_registration_and_clears_on_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """serve() strips ANTIGRAVITY_* from env, wires live lookup for start & late register, and clears on exit."""
    project = _make_project(tmp_path)
    config  = project / ag_host.CONFIG
    channel = config.parent / "live" / "channel.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        json.dumps({"root": str(project), "cwd": str(project), "channel_file": str(channel)}),
        encoding="utf-8",
    )

    for name in [key for key in os.environ if key.upper().startswith("ANTIGRAVITY_")]:
        monkeypatch.delenv(name)
    monkeypatch.chdir(project)

    observed: dict[str, Any] = {}
    captured_agents: list[GraphTrajAgents] = []
    real_agents_cls = GraphTrajAgents

    def spy_agents(root: Path, cwd: Path | None = None) -> GraphTrajAgents:
        instance = real_agents_cls(root, cwd)
        captured_agents.append(instance)
        return instance

    @contextmanager
    def fake_worker_connection(directory: Path, handler, authenticate=None) -> Iterator[str]:
        yield str(directory / "sock")

    monkeypatch.setattr("graphtraj.interfaces.agents.GraphTrajAgents", spy_agents)
    monkeypatch.setattr(ag_host, "host_parent", lambda: os.getpid())
    monkeypatch.setattr(ag_host, "worker_connection", fake_worker_connection)
    monkeypatch.setattr(ag_host, "start_handshake", lambda *args, **kwargs: None)
    monkeypatch.setattr(ag_host, "isolate_stdio", lambda log: (io.StringIO(), io.StringIO()))

    # Scenario 1: serve() starts with ANTIGRAVITY_* in env -> stripped from os.environ, kept only in memory.
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "127.0.0.1:41001")
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", CSRF_TOKEN)

    def inspect_during_serve_1(mcp_in, mcp_out, cwd, native_call=None, reviewer=None) -> None:
        observed["env_leaked"]      = [k for k in os.environ if k.upper().startswith("ANTIGRAVITY_")]
        observed["active_by_root"]  = active_conversation_service(project)
        observed["active_default"]  = active_conversation_service()
        observed["driver_endpoint"] = captured_agents[-1].driver.conversation_service()
        observed["channel_text"]    = channel.read_text(encoding="utf-8") if channel.exists() else ""

    monkeypatch.setattr(ag_host, "serve_mcp", inspect_during_serve_1)
    ag_host.serve(config)

    assert observed["env_leaked"] == []
    assert observed["active_by_root"] == ("127.0.0.1:41001", CSRF_TOKEN)
    assert observed["active_default"] == ("127.0.0.1:41001", CSRF_TOKEN)
    assert observed["driver_endpoint"] == ("127.0.0.1:41001", CSRF_TOKEN)
    assert CSRF_TOKEN not in observed["channel_text"]
    log_path = config.parent / "host.log"
    if log_path.exists():
        assert CSRF_TOKEN not in log_path.read_text(encoding="utf-8")
    # Cleared immediately after serve() exits.
    assert active_conversation_service(project) is None
    assert captured_agents[-1].driver.conversation_service is None

    # Scenario 2: serve() starts without ANTIGRAVITY_* (real agy), then Sidecar/handshake registers later.
    captured_calls: list[Any] = []
    real_main_host_calls = ag_host.main_host_calls

    def spy_main_host_calls(root: Path, cwd: Path, backend: object, archive: object):
        calls = real_main_host_calls(root, cwd, backend, archive)
        captured_calls.append(calls)
        return calls

    monkeypatch.setattr(ag_host, "main_host_calls", spy_main_host_calls)

    def inspect_during_serve_2(mcp_in, mcp_out, cwd, native_call=None, reviewer=None) -> None:
        observed["before_register"] = (
            active_conversation_service(project),
            captured_agents[-1].driver.conversation_service(),
        )
        late = AgentapiEnvironment({
            "ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:42002",
            "ANTIGRAVITY_CSRF_TOKEN": CSRF_TOKEN,
            "PATH":                   os.environ.get("PATH", ""),
        })
        assert captured_calls[-1].push.register(late) is True
        observed["after_register"] = (
            active_conversation_service(project),
            captured_agents[-1].driver.conversation_service(),
        )

    monkeypatch.setattr(ag_host, "serve_mcp", inspect_during_serve_2)
    ag_host.serve(config)

    assert observed["before_register"] == (None, None)
    assert observed["after_register"] == (
        ("127.0.0.1:42002", CSRF_TOKEN),
        ("127.0.0.1:42002", CSRF_TOKEN),
    )
    assert active_conversation_service(project) is None
    assert captured_agents[-1].driver.conversation_service is None


def test_notice_push_watch_archives_runner_members_and_excludes_all_main_sessions(
    tmp_path: Path,
    conversation_service: CapturedConversationService,
) -> None:
    """watch() archives direct & nested Antigravity Runner members on discovery & turn end, never Main."""
    project = _make_project(tmp_path)
    runner  = runner_directory(project)
    agents  = GraphTrajAgents(project)
    calls   = main_host_calls(project, project, agents, None)

    served_main_id     = str(uuid4())
    recorded_main_id   = str(uuid4())
    continuity_main_id = str(uuid4())
    purpose_main_id    = str(uuid4())
    leader_member_id   = str(uuid4())
    nested_eng_id      = str(uuid4())
    codex_member_id    = str(uuid4())

    # Seed Main records across main-sessions/*/session.yml and continuity.jsonl.
    main_binding = runner / "main-sessions" / "finalize_main_a" / "session.yml"
    main_binding.parent.mkdir(parents=True, exist_ok=True)
    main_binding.write_text(
        yaml.safe_dump({"runtime": "antigravity", "session": recorded_main_id}),
        encoding="utf-8",
    )
    claim_main(runner, {"runtime": "antigravity", "session": continuity_main_id}, "antigravity:test")

    def write_member(alias: str, session_doc: dict, mapping_doc: dict | None = None) -> Path:
        folder = runner / "sessions" / alias
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "session.yml").write_text(yaml.safe_dump(session_doc), encoding="utf-8")
        if mapping_doc is not None:
            (folder / "mapping.yml").write_text(yaml.safe_dump(mapping_doc), encoding="utf-8")
        return folder

    write_member("bad-served@m", {"runtime": "antigravity", "session": served_main_id})
    write_member("bad-main-yml@m", {"runtime": "antigravity", "session": recorded_main_id})
    write_member("bad-continuity@m", {"runtime": "antigravity", "session": continuity_main_id})
    write_member(
        "legacy-main@m",
        {"runtime": "antigravity", "session": purpose_main_id},
        {"runtime": "antigravity", "session": purpose_main_id, "purpose": "main"},
    )
    write_member("codex-worker@e", {"runtime": "codex", "session": codex_member_id})

    # Seed direct Main tasks->swarm member (leader) and nested Team Leader->Engineer member.
    leader_dir = write_member(
        "747-task-handover0-leader@l1",
        {"runtime": "antigravity", "session": leader_member_id},
        {"runtime": "antigravity", "session": leader_member_id, "parent": None},
    )
    eng_dir = write_member(
        "747-task-handover0-engineer@e1",
        {"runtime": "antigravity", "session": nested_eng_id},
        {"runtime": "antigravity", "session": nested_eng_id, "parent": "747-task-handover0-leader@l1"},
    )

    calls.served = served_main_id
    kept = AgentapiEnvironment({
        "ANTIGRAVITY_LS_ADDRESS": conversation_service.address,
        "ANTIGRAVITY_CSRF_TOKEN": CSRF_TOKEN,
        "PATH":                   os.environ.get("PATH", ""),
    })
    stop = notice_push(calls, runner, kept, interval=0.05)
    try:
        # 1. Initial discovery archives both leader and nested engineer once each (and NO excluded sessions).
        _wait_until(lambda: len(conversation_service.recorded("UpdateConversation")) == 2)
        time.sleep(0.2)
        first_batch = conversation_service.recorded("UpdateConversation")
        assert len(first_batch) == 2
        assert {item["body"]["conversationId"] for item in first_batch} == {leader_member_id, nested_eng_id}
        for item in first_batch:
            assert item["url"] == f"http://{LS_ADDRESS}/product.v1.ConversationService/UpdateConversation"
            assert item["method"] == "POST"
            assert item["token"] == CSRF_TOKEN
            assert item["protocol"] == "1"
            assert item["content_type"] == "application/json"
            assert item["body"]["annotations"] == {"archived": True}

        # 2. Turn 1 ends (execution.yml written) -> archives once more for that member.
        (leader_dir / "execution.yml").write_text(
            yaml.safe_dump({"execution_id": "exec-1", "outcome": "completed"}),
            encoding="utf-8",
        )
        _wait_until(lambda: len(conversation_service.recorded("UpdateConversation")) == 3)
        time.sleep(0.2)
        assert len(conversation_service.recorded("UpdateConversation")) == 3
        assert conversation_service.recorded("UpdateConversation")[-1]["body"]["conversationId"] == leader_member_id

        # 3. Turn 2 ends (execution.yml updated) -> archives once more.
        (leader_dir / "execution.yml").write_text(
            yaml.safe_dump({"execution_id": "exec-2", "outcome": "completed"}),
            encoding="utf-8",
        )
        _wait_until(lambda: len(conversation_service.recorded("UpdateConversation")) == 4)
        assert conversation_service.recorded("UpdateConversation")[-1]["body"]["conversationId"] == leader_member_id

        # 4. Also works when calls.served is None (no served Main conversation yet).
        # Remove the served-only dummy record first so clearing calls.served does not reclassify it.
        (runner / "sessions" / "bad-served@m" / "session.yml").unlink()
        calls.served = None
        (eng_dir / "execution.yml").write_text(
            yaml.safe_dump({"execution_id": "exec-eng-1", "outcome": "completed"}),
            encoding="utf-8",
        )
        _wait_until(lambda: len(conversation_service.recorded("UpdateConversation")) == 5)
        assert conversation_service.recorded("UpdateConversation")[-1]["body"]["conversationId"] == nested_eng_id

        # None of the excluded Main or non-antigravity sessions were EVER archived.
        all_archived = {item["body"]["conversationId"] for item in conversation_service.recorded("UpdateConversation")}
        assert all_archived == {leader_member_id, nested_eng_id}
    finally:
        stop()


def test_notice_push_watch_fails_closed_when_main_records_are_unreadable(
    tmp_path: Path,
    conversation_service: CapturedConversationService,
) -> None:
    """Corrupt continuity.jsonl or unreadable main-sessions/*/session.yml aborts member archiving (fail-closed)."""
    project   = _make_project(tmp_path)
    runner    = runner_directory(project)
    agents    = GraphTrajAgents(project)
    calls     = main_host_calls(project, project, agents, None)
    member_id = str(uuid4())

    member_dir = runner / "sessions" / "747-member@e1"
    member_dir.mkdir(parents=True)
    (member_dir / "session.yml").write_text(
        yaml.safe_dump({"runtime": "antigravity", "session": member_id}),
        encoding="utf-8",
    )

    continuity = runner / "main-sessions" / "continuity.jsonl"
    continuity.parent.mkdir(parents=True, exist_ok=True)
    continuity.write_text("{corrupt-json\n", encoding="utf-8")

    kept = AgentapiEnvironment({
        "ANTIGRAVITY_LS_ADDRESS": conversation_service.address,
        "ANTIGRAVITY_CSRF_TOKEN": CSRF_TOKEN,
        "PATH":                   os.environ.get("PATH", ""),
    })
    stop = notice_push(calls, runner, kept, interval=0.05)
    try:
        time.sleep(0.25)
        assert conversation_service.recorded("UpdateConversation") == []

        # Corrupt main-sessions/*/session.yml also fails closed even after continuity.jsonl is repaired.
        # Write the corrupt session.yml before repairing continuity.jsonl so no watcher tick sees a valid window.
        bad_main = runner / "main-sessions" / "finalize_broken" / "session.yml"
        bad_main.parent.mkdir(parents=True, exist_ok=True)
        bad_main.write_text("session: [unclosed\n", encoding="utf-8")
        continuity.write_text("", encoding="utf-8")
        time.sleep(0.25)
        assert conversation_service.recorded("UpdateConversation") == []

        # Once Main records are readable again, member archiving proceeds.
        bad_main.write_text(yaml.safe_dump({"runtime": "antigravity", "session": str(uuid4())}), encoding="utf-8")
        _wait_until(lambda: len(conversation_service.recorded("UpdateConversation")) == 1)
        assert conversation_service.recorded("UpdateConversation")[0]["body"]["conversationId"] == member_id
    finally:
        stop()


def test_finalize_checker_archives_immediately_while_running_and_deletes_via_cleanup_native_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    conversation_service: CapturedConversationService,
) -> None:
    """Checker archives right after session/new (before prompt ends), strips ANTIGRAVITY_*, and deletes on exit."""
    from test_antigravity_main_stop_check_681 import Project, verdict

    project = Project(tmp_path.resolve())
    isolated_environment(monkeypatch, project.bin)
    monkeypatch.setenv("HOME", str(project.home))
    monkeypatch.setenv("AGY_STANDIN_STATE", str(project.state))
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", conversation_service.address)
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", CSRF_TOKEN)

    # 1. Held-then-cancelled check proves UpdateConversation fires IMMEDIATELY while checker is running,
    #    and DeleteConversation + agy clean + brain/<child> removal run on exit.
    project.options({"result": verdict(status="completed", nodes=[]), "hold": True})
    outcome: dict[str, Any] = {}

    def run_hook() -> None:
        outcome["reply"] = stop_hook.answer(json.dumps(project.event()), project.root)

    worker = threading.Thread(target=run_hook, daemon=True)
    worker.start()
    try:
        _wait_until(lambda: (project.state / "started").exists(), timeout=20.0)
        child_id = (project.state / "started").read_text(encoding="utf-8").strip()
        assert child_id != project.conversation

        # Immediately archived while checker is still running!
        _wait_until(lambda: len(conversation_service.recorded("UpdateConversation")) == 1, timeout=10.0)
        [archived] = conversation_service.recorded("UpdateConversation")
        assert archived["url"] == f"http://{LS_ADDRESS}/product.v1.ConversationService/UpdateConversation"
        assert archived["token"] == CSRF_TOKEN
        assert archived["body"] == {"conversationId": child_id, "annotations": {"archived": True}}
        assert conversation_service.recorded("DeleteConversation") == []

        # Seed a brain/<child_id> artifact in project.home/.gemini/antigravity-cli to verify full cleanup removes it.
        default_store = project.home / ".gemini" / "antigravity-cli"
        child_brain   = default_store / "brain" / child_id
        child_brain.mkdir(parents=True)
        (child_brain / "artifact.md").write_text("ephemeral\n", encoding="utf-8")

        # Interrupt via new user input so the held checker cancels and exits cleanly.
        project.user("Interrupting user prompt.")
        worker.join(timeout=30.0)
        assert not worker.is_alive()
    finally:
        if worker.is_alive():
            project.user("Cleanup interrupt.")
            worker.join(timeout=10.0)

    assert outcome["reply"] == {}
    deletes = conversation_service.recorded("DeleteConversation")
    assert len(deletes) == 1
    assert deletes[0]["url"] == f"http://{LS_ADDRESS}/product.v1.ConversationService/DeleteConversation"
    assert deletes[0]["token"] == CSRF_TOKEN
    assert deletes[0]["body"] == {"conversationId": child_id}
    assert not child_brain.exists()

    # 2. Normal completion also archives immediately, deletes on exit, and preserves Main & checks/ evidence.
    project.turn("Second turn.", "Done.")
    project.options({"result": verdict(status="completed", nodes=[])})
    reply_2 = stop_hook.answer(json.dumps(project.event()), project.root)
    assert "Completion Check · completed" in reply_2["message"]
    child_2 = (project.state / "started").read_text(encoding="utf-8").strip()
    assert child_2 != project.conversation and child_2 != child_id
    assert [item["body"]["conversationId"] for item in conversation_service.recorded("UpdateConversation")] == [
        child_id, child_2,
    ]
    assert [item["body"]["conversationId"] for item in conversation_service.recorded("DeleteConversation")] == [
        child_id, child_2,
    ]

    # Spawned agy acp received zero ANTIGRAVITY_* variables and CSRF token never leaked to disk.
    calls = project.calls()
    assert len(calls) == 2
    for acp_call in calls:
        assert not any(name.upper().startswith("ANTIGRAVITY_") for name in acp_call["env"])
    cleanups = [
        json.loads(line)
        for line in (project.state / "cleanups.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [item["argv"] for item in cleanups] == [
        ["conversations", "clean", "--yes", child_id],
        ["conversations", "clean", "--yes", child_2],
    ]
    for item in cleanups:
        assert not any(name.upper().startswith("ANTIGRAVITY_") for name in item["env"])
    assert project.transcript.is_file()
    for log_file in project.root.rglob("*.log"):
        assert CSRF_TOKEN not in log_file.read_text(encoding="utf-8", errors="replace")


def test_retirement_and_session_cleanup_forward_active_conversation_service(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    conversation_service: CapturedConversationService,
) -> None:
    """retire_stopped_session, retire_legacy_hosted_session, and clean_native_sessions forward live endpoint."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))

    runner, team_file, _commit = result_project(tmp_path)
    _enable_project_roles(tmp_path)
    project = discover_project(tmp_path, require_clean_integration=False)

    # Register an active in-memory ConversationService for this project root.
    endpoint = (conversation_service.address, CSRF_TOKEN)
    resolved = project.harness_root.resolve()
    with ag_host._CONVERSATION_SERVICES_LOCK:
        ag_host._CONVERSATION_SERVICES[resolved] = lambda: endpoint

    try:
        # 1. retire_stopped_session forwards endpoint -> DeleteConversation & removes native files.
        alias   = "research@x1"
        mapping = _prepare_stopped_session(tmp_path, runner, team_file, alias, parent=None)
        mapping["runtime"] = "antigravity"
        mapping["session"] = "ag-retire-member-1"
        (runner / "sessions" / alias / "mapping.yml").write_text(yaml.safe_dump(mapping), encoding="utf-8")
        default_store = fake_home / ".gemini" / "antigravity-cli"
        member_paths  = _seed_ag_session(default_store, "ag-retire-member-1")

        retire_result = retire_stopped_session(project, alias)
        assert retire_result["retire_status"] == "retired"
        assert all(not path.exists() for path in member_paths)
        deletes = conversation_service.recorded("DeleteConversation")
        assert any(
            item["body"] == {"conversationId": "ag-retire-member-1"} and item["token"] == CSRF_TOKEN
            for item in deletes
        )

        # 2. retire_legacy_hosted_session (purpose=checker) forwards endpoint too.
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        checker_alias = "checker_" + "d" * 32 + "@m1"
        checker_dir   = runner / "sessions" / checker_alias
        checker_dir.mkdir(parents=True, exist_ok=True)
        checker_map   = {
            "alias": checker_alias, "purpose": "checker", "parent": None, "runtime": "antigravity",
            "hosted": True, "role": "checker", "task_id": None, "team_generation": None,
            "worktree_path": str(tmp_path), "session": "ag-legacy-checker-1",
            "worker_pid": proc.pid, "runtime_pid": proc.pid,
        }
        (checker_dir / "session.yml").write_text(yaml.safe_dump({"alias": checker_alias, "purpose": "checker"}))
        (checker_dir / "mapping.yml").write_text(yaml.safe_dump(checker_map))
        checker_paths = _seed_ag_session(default_store, "ag-legacy-checker-1")

        legacy_res = retire_legacy_hosted_session(project, checker_alias, checker_map)
        assert legacy_res["retire_status"] == "retired"
        assert all(not path.exists() for path in checker_paths)
        assert any(
            item["body"] == {"conversationId": "ag-legacy-checker-1"}
            for item in conversation_service.recorded("DeleteConversation")
        )

        # 3. clean_native_sessions(apply=True) forwards endpoint to cleanup_native_session.
        ephemeral_paths = _seed_ag_session(
            default_store,
            "ag-clean-ephemeral-1",
            workspace="/tmp/graphtraj-antigravity-checker-sweep1",
        )
        for var in ("ANTIGRAVITY_CONVERSATION_ID", "CODEX_THREAD_ID", "CLAUDE_SESSION_ID"):
            monkeypatch.delenv(var, raising=False)

        applied = clean_native_sessions(tmp_path, apply=True, runtimes=["antigravity"])
        assert applied["summary"]["cleaned"] == 1
        assert all(not path.exists() for path in ephemeral_paths)
        assert any(
            item["body"] == {"conversationId": "ag-clean-ephemeral-1"} and item["token"] == CSRF_TOKEN
            for item in conversation_service.recorded("DeleteConversation")
        )
    finally:
        with ag_host._CONVERSATION_SERVICES_LOCK:
            ag_host._CONVERSATION_SERVICES.pop(resolved, None)


def test_cleanup_endpoint_kwargs_supports_0146_and_0147_signatures() -> None:
    """cleanup_endpoint_kwargs selects conversation_endpoint (0.14.7+) or _conversation_endpoint (0.14.6)."""
    ep = ("127.0.0.1:9999", CSRF_TOKEN)

    def fn_0147(rt: str, sid: str, *, conversation_endpoint=None, _conversation_endpoint=None) -> None:
        return None

    def fn_0146(rt: str, sid: str, *, _conversation_endpoint=None) -> None:
        return None

    def fn_plain(rt: str, sid: str) -> None:
        return None

    assert cleanup_endpoint_kwargs(fn_0147, ep) == {"conversation_endpoint": ep}
    assert cleanup_endpoint_kwargs(fn_0146, ep) == {"_conversation_endpoint": ep}
    assert cleanup_endpoint_kwargs(fn_plain, ep) == {}
    assert cleanup_endpoint_kwargs(fn_0147, None) == {}


def test_session_cleanup_sweeps_only_empty_legacy_graftling_children_on_apply(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty legacy graftling-children is removed on apply=True, never on dry-run or when sessions remain."""
    project = (tmp_path / "proj").resolve()
    (project / ".graphtraj").mkdir(parents=True)
    (project / ".graphtraj" / "config.yml").write_text(
        default_configuration_content(project, project), encoding="utf-8",
    )
    for var in ("ANTIGRAVITY_CONVERSATION_ID", "CODEX_THREAD_ID", "CLAUDE_SESSION_ID"):
        monkeypatch.delenv(var, raising=False)

    gemini_dir      = tmp_path / "gemini"
    legacy_children = gemini_dir / "graftling-children"
    default_store   = gemini_dir / "antigravity-cli"
    default_store.mkdir(parents=True)

    # 1. Empty directory tree (empty subdirs + empty brain/<id> + non-session logs) -> kept on dry-run, removed on apply.
    for sub in ("conversations", "annotations", "implicit", "brain/empty-slot", "logs"):
        (legacy_children / sub).mkdir(parents=True, exist_ok=True)
    (legacy_children / "logs" / "startup.log").write_text("auth error\n", encoding="utf-8")

    # Dry-run must NEVER delete legacy_children.
    dry = clean_native_sessions(
        project, apply=False, runtimes=["antigravity"], runtime_homes={"antigravity": default_store},
    )
    assert dry["mode"] == "dry_run"
    assert legacy_children.is_dir()

    # Non-antigravity apply must NEVER delete legacy_children.
    codex_only = clean_native_sessions(
        project, apply=True, runtimes=["codex"], runtime_homes={"codex": tmp_path / "codex"},
    )
    assert codex_only["mode"] == "apply"
    assert legacy_children.is_dir()

    # Antigravity apply sweeps sibling empty graftling-children directory!
    applied = clean_native_sessions(
        project, apply=True, runtimes=["antigravity"], runtime_homes={"antigravity": default_store},
    )
    assert applied["mode"] == "apply"
    assert not legacy_children.exists()
    assert default_store.is_dir()

    # 2. If graftling-children holds ONLY an eligible session, apply cleans it and removes the now-empty dir.
    _seed_ag_session(
        legacy_children,
        "ag-legacy-probe-1",
        workspace="/tmp/graftling-agy-models-deadbeef",
    )
    applied_2 = clean_native_sessions(
        project,
        apply=True,
        runtimes=["antigravity"],
        runtime_homes={"antigravity": [legacy_children, default_store]},
    )
    assert applied_2["summary"]["cleaned"] == 1
    assert not legacy_children.exists()

    # 3. Non-empty stores (conversations/*.pb, annotations/*.pbtxt, implicit/*.pb, or non-empty brain/*) stay intact.
    for kind, rel_path in (
        ("conversation", "conversations/user-keep.pb"),
        ("annotation",   "annotations/user-keep.pbtxt"),
        ("implicit",     "implicit/user-keep.pb"),
        ("brain_file",   "brain/user-keep/note.md"),
        ("brain_root",   "brain/stray.txt"),
    ):
        case_root = tmp_path / f"case-{kind}"
        case_dir  = case_root / "graftling-children"
        target    = case_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("keep\n", encoding="utf-8")

        res = clean_native_sessions(
            project, apply=True, runtimes=["antigravity"], runtime_homes={"antigravity": case_dir},
        )
        assert res["mode"] == "apply"
        assert case_dir.is_dir() and target.is_file(), f"{kind} must not be deleted"

    # 4. Symlinked graftling-children is NEVER removed or traversed.
    if os.name != "nt":
        real_target = tmp_path / "symlink-target"
        real_target.mkdir()
        sym_parent = tmp_path / "sym-gemini"
        sym_parent.mkdir()
        sym_children = sym_parent / "graftling-children"
        sym_children.symlink_to(real_target)
        clean_native_sessions(
            project, apply=True, runtimes=["antigravity"], runtime_homes={"antigravity": sym_children},
        )
        assert sym_children.is_symlink() and real_target.is_dir()
