from __future__ import annotations

import copy
import json
import os
import sys
import threading
import time
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from conftest import InstalledCommands, PROJECT_ROOT
from test_existing_repository_setup import run_setup


@pytest.mark.parametrize("same_root", (False, True))
@pytest.mark.parametrize("user_config", (None, '''# User-owned Main configuration
model = "operator-model"
personality = "friendly"
developer_instructions = "Follow my project instructions."
[agents]
enabled = false
[mcp_servers.user_service]
url = "https://example.invalid/mcp"
'''))
def test_installed_setup_leaves_main_configuration_to_the_user(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    same_root: bool,
    user_config: str | None,
) -> None:
    harness = temporary_git_repository if same_root else temporary_git_repository.parent
    config = harness / ".codex" / "config.toml"
    if user_config is not None:
        config.parent.mkdir()
        config.write_text(user_config, encoding="utf-8")

    first = run_setup(installed_commands, harness)
    assert first.returncode == 0, first.stdout + first.stderr
    second = run_setup(installed_commands, harness, answers="")
    assert second.returncode == 0, second.stdout + second.stderr

    if user_config is None:
        assert not config.exists()
    else:
        assert config.read_bytes() == user_config.encode()
    assert (harness / "AGENTS.md").is_file()
    if not same_root:
        assert not (temporary_git_repository / "AGENTS.md").exists()
    assert not (harness / ".codex" / "hooks" / "worktree_guard.py").exists()


@pytest.mark.parametrize('missing_reference', [False, True])
@pytest.mark.parametrize('role_name, access', [
    ('engineer', 'write'), ('auditor', 'read'),
])
def test_runtime_executes_explicit_native_resource_outside_worktree(
    monkeypatch: pytest.MonkeyPatch,
    temporary_git_repository: Path,
    tmp_path: Path,
    role_name: str,
    access: str,
    missing_reference: bool,
) -> None:
    monkeypatch.syspath_prepend(str(PROJECT_ROOT / "src"))
    from graphtraj.runtimes.codex.codex_adapter import create_codex_turn, preflight_runtime_context
    from graphtraj.workspace.project_initialization import plan_project_setup
    from graphtraj.configuration.project_roles import RolePreset
    from graphtraj.configuration.role_definitions import resolve_child_role

    harness = temporary_git_repository.parent
    monkeypatch.setenv("HOME", str(tmp_path / "operator-home"))
    plan_project_setup(harness, temporary_git_repository).apply()
    (harness / ".codex").mkdir(exist_ok=True)  # setup leaves Main configuration to the user
    (harness / ".codex/config.toml").write_text(
        '[[skills.config]]\npath = "../.agents/skills/research/SKILL.md"\nenabled = true\n'
    )
    worktree = harness / ".graphtraj" / ".agent-worktrees" / "dev"
    provided_skill = harness / ".agents" / "skills" / "research"
    (provided_skill / "references").mkdir(parents=True)
    (provided_skill / "SKILL.md").write_text(
        "---\nname: research\ndescription: Provided Skill.\n---\n", encoding="utf-8"
    )
    (provided_skill / "references" / "coding.md").write_text(
        "Research reference.\n", encoding="utf-8"
    )
    session = tmp_path / "session"
    session.mkdir()
    # Replace model reasoning with a deterministic responsibility at the Runtime
    # boundary. Its output requires both the supplied instruction and Skill.
    role = replace(
        resolve_child_role(
            role_name,
            RolePreset(
                "codex", "operator-model", None, None,
                reasoning_effort="high",
                worktree_access=access,
            ),
            harness,
        ),
        instructions=json.dumps({"skill": "research", "reference": "references/coding.md"}),
    )
    executable = tmp_path / "controlled-runtime"
    executable.write_text("#!" + sys.executable + "\n" + r'''
import json, os, sys, tomllib
from pathlib import Path
if sys.argv[1:] == ['exec', '--help']:
    print('--sandbox')
    raise SystemExit(0)
settings = {}
for index, argument in enumerate(sys.argv[:-1]):
    if argument == '-c':
        settings.update(tomllib.loads(sys.argv[index + 1]))
duty = json.loads(settings['developer_instructions'])
selected = [Path(entry['path']) for entry in settings['skills']['config'] if entry['enabled']]
skill = next(path for path in selected if path.parent.name == duty['skill'])
reference = skill.parent / duty['reference']
filesystem = settings['permissions'][settings['default_permissions']]['filesystem']
assert filesystem[str(skill.parent)] == 'read'
print(json.dumps({'type': 'thread.started', 'thread_id': 'resolved-role'}), flush=True)
rollout = Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')) / 'sessions/test/rollout-resolved-role.jsonl'
rollout.parent.mkdir(parents=True, exist_ok=True)
rollout.write_text(
    json.dumps({'timestamp': 'native-context', 'type': 'turn_context', 'payload': {
        'model_reasoning_effort': settings['model_reasoning_effort'],
    }}) + '\n' +
    json.dumps({'timestamp': 'native', 'type': 'response_item', 'payload': {
        'type': 'message', 'role': 'assistant', 'text': reference.read_text(),
        'model': sys.argv[sys.argv.index('--model') + 1],
        'filesystem': filesystem[':workspace_roots'],
        'skill_directory': filesystem[str(skill.parent)],
    }}) + '\n'
)
print(json.dumps({'type': 'item.completed', 'item': {
    'type': 'agent_message', 'text': reference.read_text(),
    'model': sys.argv[sys.argv.index('--model') + 1],
    'filesystem': filesystem[':workspace_roots'],
    'skill_directory': filesystem[str(skill.parent)],
}}), flush=True)
print(json.dumps({'type': 'turn.completed'}), flush=True)
''')
    executable.chmod(0o755)
    context = preflight_runtime_context(
        runtime_store=harness / ".codex", executable=executable,
        git_common_directory=temporary_git_repository / ".git",
        role=role, worktree=worktree, evidence=session,
        requested_skills=(),
    ).finalize()
    if missing_reference:
        (harness / '.agents/skills/research/references/coding.md').unlink()
    started = []
    outcome = create_codex_turn(
        context.launch_document()["adapter_request"], "Execute the resolved task.",
        session, lambda identity, pid: started.append(identity),
    ).run()
    assert started == ["resolved-role"]
    if missing_reference:
        assert outcome['runtime_exit_code'] != 0
        diagnostic = (session / 'stderr.log').read_text()
        assert 'FileNotFoundError' in diagnostic and 'references/coding.md' in diagnostic
        return
    assert outcome['runtime_exit_code'] == 0
    events = [json.loads(line) for line in (session / "events.jsonl").read_text().splitlines()]
    result = next(event["payload"] for event in events if event["type"] == "response_item")
    assert result["text"] == (harness / ".agents/skills/research/references/coding.md").read_text()
    assert result["model"] == "operator-model"
    assert result["filesystem"]["."] == access
    assert result["filesystem"]["CONTEXT.md"] == "read"
    assert result["skill_directory"] == "read"
    assert {
        event["payload"]["model_reasoning_effort"]
        for event in events
        if event.get("type") == "turn_context"
    } == {"high"}


def test_codex_turn_appends_stderr_for_later_diagnostic_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.syspath_prepend(str(PROJECT_ROOT / "src"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "empty-codex-home"))
    from graphtraj.runtimes.codex.codex_adapter import create_codex_turn

    executable = tmp_path / "runtime"
    executable.write_text(
        "#!{0}\n".format(sys.executable)
        + "import json, sys\n"
        + "sys.stderr.write(sys.stdin.read() + '\\n')\n"
        + "print(json.dumps({'type': 'thread.started', 'thread_id': 'diagnostic'}))\n"
        + "print(json.dumps({'type': 'turn.completed'}))\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    session = tmp_path / "session"
    session.mkdir()
    request = {
        "arguments": [str(executable), "exec", "--json", "-"],
        "worktree_path": str(tmp_path),
    }

    create_codex_turn(request, "first diagnostic", session, lambda *_: None).run()
    create_codex_turn(request, "second diagnostic", session, lambda *_: None).run()

    assert (session / "stderr.log").read_text(encoding="utf-8") == (
        "first diagnostic\nsecond diagnostic\n"
    )


def test_codex_turn_retains_native_session_while_quiet_and_resumes_once(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.syspath_prepend(str(PROJECT_ROOT / "src"))
    from graphtraj.runtimes.codex.codex_adapter import create_codex_resume_turn, create_codex_turn

    codex_home = tmp_path / "custom-codex-home"
    release = tmp_path / "release-runtime"
    ready = tmp_path / "native-partial-ready"
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("CONTROLLED_RELEASE", str(release))
    monkeypatch.setenv("CONTROLLED_READY", str(ready))
    executable = tmp_path / "controlled-runtime"
    executable.write_text(
        "#!{0}\n".format(sys.executable)
        + r'''
import json, os, sys, time
from pathlib import Path

session = "native-controlled"
rollout = Path(os.environ["CODEX_HOME"]) / "sessions/2026/09/12/rollout-native-controlled.jsonl"
print(json.dumps({"type": "thread.started", "thread_id": session}), flush=True)
if "resume" not in sys.argv:
    time.sleep(0.1)
    rollout.parent.mkdir(parents=True)
    complete = [
        '{"timestamp":"native-1","type":"session_meta","payload":{"base_instructions":{"text":"original"}}}',
        '{"timestamp":"native-2","type":"response_item","payload":{"type":"reasoning","encrypted_content":"opaque"}}',
    ]
    trailing = '{"timestamp":"native-3","type":"turn_context","payload":{"cwd":"kept"}}'
    split = len(trailing) // 2
    with rollout.open("wb") as stream:
        stream.write(("\n".join(complete) + "\n" + trailing[:split]).encode())
        stream.flush()
        os.fsync(stream.fileno())
    Path(os.environ["CONTROLLED_READY"]).touch()
    while not Path(os.environ["CONTROLLED_RELEASE"]).exists():
        time.sleep(0.01)
    with rollout.open("ab") as stream:
        stream.write((trailing[split:] + "\n" +
            '{"timestamp":"native-4","type":"event_msg","payload":{"type":"task_complete","last_agent_message":"first result"}}\n').encode())
        stream.flush()
        os.fsync(stream.fileno())
else:
    with rollout.open("ab") as stream:
        stream.write(b'{"timestamp":"native-5","type":"event_msg","payload":{"type":"task_complete","last_agent_message":"resumed result"}}\n')
        stream.flush()
        os.fsync(stream.fileno())
print(json.dumps({"type": "turn.completed"}), flush=True)
''',
        encoding="utf-8",
    )
    executable.chmod(0o755)
    session_directory = tmp_path / "session"
    session_directory.mkdir()
    request = {
        "arguments": [str(executable), "exec", "--json", "-"],
        "worktree_path": str(tmp_path),
    }
    started: list[str] = []
    turn = create_codex_turn(
        request, "first", session_directory,
        lambda identity, _pid: started.append(identity),
    )
    outcome: list[dict[str, object]] = []
    running = threading.Thread(target=lambda: outcome.append(turn.run()))
    running.start()
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if ready.exists() and '"encrypted_content":"opaque"' in (
                session_directory / "events.jsonl"
            ).read_text(encoding="utf-8"):
                break
            time.sleep(0.01)
        else:
            raise AssertionError("native records were not retained while stdout was quiet")

        before_release = (session_directory / "events.jsonl").read_text(encoding="utf-8")
        assert running.is_alive()
        assert before_release.splitlines()[0] == '{"type":"runtime","runtime":"codex"}'
        assert '"timestamp":"native-1"' in before_release
        assert '"timestamp":"native-2"' in before_release
        assert '"timestamp":"native-3"' not in before_release
        assert '"type": "turn.completed"' not in before_release
    finally:
        release.touch()
        running.join(timeout=5)
    assert not running.is_alive()
    assert outcome == [{"outcome": "completed", "runtime_exit_code": 0}]
    assert started == ["native-controlled"]
    trace = session_directory / "events.jsonl"
    first_trace = trace.read_bytes()
    assert b'"timestamp":"native-4"' in first_trace

    resumed = []
    create_codex_resume_turn(
        request, "resume", "native-controlled", session_directory,
        lambda identity, _pid: resumed.append(identity),
    ).run()
    final_trace = trace.read_bytes()
    assert resumed == ["native-controlled"]
    assert final_trace.startswith(first_trace)
    assert final_trace.count(b'"timestamp":"native-1"') == 1
    assert final_trace.count(b'"timestamp":"native-5"') == 1
    retained = yaml.safe_load((session_directory / "native-session.yml").read_text())
    assert retained == {"path": str(codex_home / "sessions/2026/09/12/rollout-native-controlled.jsonl"),
                        "position": (codex_home / "sessions/2026/09/12/rollout-native-controlled.jsonl").stat().st_size}

    historical = tmp_path / "historical-session"
    historical.mkdir()
    historical_events = historical / "events.jsonl"
    historical_events.write_text(
        '{"type":"thread.started","thread_id":"native-controlled"}\n'
        '{"type":"item.completed","item":{"type":"agent_message","text":"historical result"}}\n',
        encoding="utf-8",
    )
    historical_prefix = historical_events.read_bytes()
    create_codex_resume_turn(
        request, "historical resume", "native-controlled", historical,
        lambda *_: None,
    ).run()
    historical_trace = historical_events.read_bytes()
    assert historical_trace.startswith(historical_prefix)
    assert historical_trace.count(b'"timestamp":"native-1"') == 0
    assert historical_trace.count(b'"timestamp":"native-5"') == 1


def test_current_runtime_diagnostic_uses_only_current_error_events(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.syspath_prepend(str(PROJECT_ROOT / "src"))
    from graphtraj.teams.team_round import (
        _runtime_access_failure,
        _runtime_command_parse_error,
    )

    from graphtraj.runtimes.codex.codex_adapter import CodexRuntimeAdapter

    current_diagnostic = CodexRuntimeAdapter().current_execution_diagnostic

    session = tmp_path / "session"
    session.mkdir()
    report = session / "assigned-report.md"
    stderr = session / "stderr.log"
    stderr.write_text("retained Permission denied diagnostic\n", encoding="utf-8")
    stderr_offset = stderr.stat().st_size
    # Diagnostic error records are native records, which reach the Harness only
    # through the retained Trace entry that reads the Runtime-owned file.
    trace = session / "trace.jsonl"
    trace.write_text(
        json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "type": "command_execution",
                    "aggregated_output": "source says Permission denied",
                    "exit_code": 0,
                    "status": "completed",
                },
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "type": "agent_message",
                    "text": "the Agent quoted Permission denied",
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with trace.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "type": "turn.failed", "error": {"message": "Permission denied: old execution"},
        }) + "\n")
    trace_offset = trace.stat().st_size

    # Successful output and Agent prose in this execution are not errors either.
    with trace.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "type": "item.completed", "item": {
                "type": "command_execution", "exit_code": 0, "status": "completed",
                "aggregated_output": "Permission denied in a source example",
            },
        }) + "\n")
        stream.write(json.dumps({
            "type": "item.completed", "item": {
                "type": "agent_message", "text": "Permission denied quoted by Agent",
            },
        }) + "\n")
    retained_trace = trace.read_bytes()

    diagnostic = current_diagnostic(
        session, trace, stderr_offset, trace_offset
    )
    assert diagnostic == ""
    assert trace.read_bytes() == retained_trace
    assert not _runtime_access_failure(diagnostic, (report,))

    parse_offset = trace.stat().st_size
    with trace.open("a", encoding="utf-8") as stream:
        stream.write(
            json.dumps(
                {
                    "timestamp": "native-error-time",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "item": {
                            "type": "CommandExecution",
                            "aggregated_output": "Cannot verify option: --glob",
                            "exit_code": 1,
                            "status": "failed",
                        },
                    },
                }
            )
            + "\n"
        )
    parse_diagnostic = current_diagnostic(
        session, trace, stderr_offset, parse_offset
    )
    assert not _runtime_access_failure(parse_diagnostic, (report,))
    assert _runtime_command_parse_error(parse_diagnostic) == "Cannot verify option: --glob"

    wrong_target_offset = trace.stat().st_size
    with trace.open("a", encoding="utf-8") as stream:
        stream.write(
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "type": "command_execution",
                        "aggregated_output": (
                            "Blocked path target: requested=.state/teams/1/rounds/2; "
                            "resolved={0}; condition=the report target is not "
                            "authorized for this role"
                        ).format(session / "rounds" / "2"),
                        "exit_code": 1,
                        "status": "failed",
                    },
                }
            )
            + "\n"
        )
    wrong_target = current_diagnostic(
        session, trace, stderr_offset, wrong_target_offset
    )
    assert not _runtime_access_failure(wrong_target, (report,))

    denial_offset = trace.stat().st_size
    with trace.open("a", encoding="utf-8") as stream:
        stream.write(
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "type": "command_execution",
                        "aggregated_output": (
                            "Blocked path target: requested=.state/reviews/assigned-report.md; "
                            "resolved={0}; condition=the report target is not "
                            "authorized for this role"
                        ).format(report),
                        "exit_code": 1,
                        "status": "failed",
                    },
                }
            )
            + "\n"
        )
    denial = current_diagnostic(session, trace, stderr_offset, denial_offset)
    assert _runtime_access_failure(denial, (report,))
    assert _runtime_access_failure(
        "Native startup failed: symlinked writable roots are not supported",
        (report,),
    )


@pytest.mark.parametrize("role", ("spec-reviewer", "researcher"))
@pytest.mark.parametrize("report_name", ("reviews/r1-replacement.md", "notes/findings.md"))
def test_reviewer_send_refreshes_exact_replacement_report_permissions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    role: str,
    report_name: str,
) -> None:
    """A retained report reference works independently of role and directory."""
    monkeypatch.syspath_prepend(str(PROJECT_ROOT / "src"))
    from graphtraj.execution.runner_control import _refresh_current_team_report_request
    from test_result_submission import result_project

    _, team, _ = result_project(tmp_path)
    worktree = tmp_path / "worktrees/research"
    evidence = team.parents[2]
    request = {
        "arguments": [
            "/tmp/codex",
            "exec",
            "--model",
            "reviewer-model",
            "--dangerously-bypass-hook-trust",
            "-c",
            'default_permissions="restricted"',
            "-c",
            'permissions={ restricted = { filesystem = { "." = "write" } } }',
            "-c",
            'hooks={ PreToolUse = [{ hooks = [{ type = "command", command = "python /tmp/worktree_guard.py" }] }], SubagentStart = [{ hooks = [{ type = "command", command = "python /tmp/worktree_guard.py" }] }] }',
            "--json",
            "-",
        ],
        "worktree_path": str(worktree),
    }
    original = copy.deepcopy(request)
    report = Path(".state") / report_name

    refreshed = _refresh_current_team_report_request(
        request,
        {"runtime": "codex", "role": role, "report_file": report.as_posix(), "task_id": "148", "team_generation": 1},
        worktree,
        {
            "GRAPHTRAJ_EVIDENCE": str(evidence),
            "GRAPHTRAJ_TEAM_GENERATION": "1",
            "GRAPHTRAJ_TEAM_ROUND": "2",
        },
    )

    assert request == original
    arguments = refreshed["arguments"]
    assert arguments[:4] == ["/tmp/codex", "exec", "--model", "reviewer-model"]
    permissions = tomllib.loads(
        next(argument for argument in arguments if argument.startswith("permissions="))
    )["permissions"]
    filesystem = permissions["restricted"]["filesystem"]
    canonical = evidence / report_name
    view = worktree / report
    # 125df1a: reports are written through the authenticated owner (submit_report),
    # so the native grant on the exact report is read-only.
    assert filesystem[str(canonical)] == "read"
    assert str(view) not in filesystem
    assert not any(argument.startswith("hooks=") for argument in arguments)
    assert "--dangerously-bypass-hook-trust" not in arguments


@pytest.mark.parametrize("role", ("engineer", "engineer-senior"))
@pytest.mark.parametrize("reports_only", (False, True))
@pytest.mark.parametrize("native_parameters", (False, True))
def test_resume_preserves_captured_permissions_and_refreshes_reports(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    role: str,
    reports_only: bool,
    native_parameters: bool,
) -> None:
    """A resume keeps captured permissions, refreshes reports, and narrows on request."""
    monkeypatch.syspath_prepend(str(PROJECT_ROOT / "src"))
    from graphtraj.execution.runner_control import _refresh_current_team_report_request
    from test_result_submission import result_project

    _, team, _ = result_project(tmp_path)
    worktree = tmp_path / "worktrees/research"
    evidence = team.parents[2]
    request = {
        "arguments": [
            "/tmp/codex",
            "exec",
            "--model",
            "engineer-model",
            "--dangerously-bypass-hook-trust",
            "-c",
            'default_permissions="project-documents-read-only"',
            "-c",
            'permissions={ project-documents-read-only = { extends = ":workspace", filesystem = { ":workspace_roots" = { "." = "write", ".agents" = "read", "AGENTS.md" = "read", "CONTEXT.md" = "read", "README.md" = "read", docs = "read" }, "/saved-setting" = "read" } } }',
            "-c",
            'hooks={ PreToolUse = [{ hooks = [{ type = "command", command = "python /tmp/worktree_guard.py" }] }], SubagentStart = [{ hooks = [{ type = "command", command = "python /tmp/worktree_guard.py" }] }] }',
            "--json",
            "-",
        ],
        "worktree_path": str(worktree),
    }
    if native_parameters:
        config = {}
        for index, argument in enumerate(request['arguments'][:-1]):
            if argument == '-c':
                config.update(tomllib.loads(request['arguments'][index + 1]))
        # Native Context is authoritative even when the historical CLI copy differs.
        config['permissions']['project-documents-read-only']['filesystem']['/saved-setting'] = 'none'
        config['model_provider'] = 'retained-provider'
        config['model_reasoning_effort'] = 'high'
        request['session_parameters'] = {
            'model': 'captured-model', 'config': config,
            'developerInstructions': 'Retained task', 'dynamicTools': [],
        }
    original = copy.deepcopy(request)

    refreshed = _refresh_current_team_report_request(
        request,
        {"runtime": "codex", "role": role, "task_id": "148", "team_generation": 1,
         "report_file": ".state/teams/1/rounds/1/retained.md"},
        worktree,
        {
            "GRAPHTRAJ_EVIDENCE": str(evidence),
            "GRAPHTRAJ_TEAM_GENERATION": "3",
            "GRAPHTRAJ_TEAM_ROUND": "7",
        },
        reports_only=reports_only,
    )

    assert request == original
    arguments = refreshed["arguments"]
    permissions = tomllib.loads(
        next(argument for argument in arguments if argument.startswith("permissions="))
    )["permissions"]
    profile = permissions["project-documents-read-only"]
    filesystem = profile["filesystem"]
    workspace_roots = filesystem[":workspace_roots"]
    assert profile["extends"] == ":workspace"
    assert workspace_roots["."] == ("read" if reports_only else "write")
    assert {
        name: workspace_roots[name]
        for name in (".agents", "AGENTS.md", "CONTEXT.md", "README.md", "docs")
    } == {
        ".agents": "read",
        "AGENTS.md": "read",
        "CONTEXT.md": "read",
        "README.md": "read",
        "docs": "read",
    }
    assert filesystem["/saved-setting"] == ('none' if native_parameters else 'read')
    if native_parameters:
        expected = copy.deepcopy(original['session_parameters'])
        expected['config']['permissions'] = permissions
        assert refreshed['session_parameters'] == expected
    # Only the current report reference changes; every captured setting stays.
    # 125df1a: the report is written through submit_report, never by a native grant.
    report_directory = evidence / "teams" / "1" / "rounds" / "1"
    assert {
        path
        for path, access in filesystem.items()
        if access == "write"
    } == set()
    assert filesystem[str(report_directory / "retained.md")] == "read"
    assert not any(argument.startswith("hooks=") for argument in arguments)
    assert "--dangerously-bypass-hook-trust" not in arguments


def test_explicit_read_access_is_enforced_by_native_sandbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Selected professional content retains real read-only file/report boundaries."""
    import shutil
    import subprocess
    from graphtraj.configuration.project_roles import parse_inline_role
    from graphtraj.configuration.role_definitions import resolve_child_role
    from graphtraj.runtimes.codex.codex_adapter import preflight_runtime_context

    executable = shutil.which('codex')
    if sys.platform != 'darwin' or executable is None:
        pytest.skip('Native macOS Codex sandbox is not available')
    (tmp_path / 'native-home').mkdir()
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / 'native-home'))
    root = tmp_path / 'worktree'
    root.mkdir()
    evidence = root / '.graphtraj/state/tasks/task'
    evidence.mkdir(parents=True)
    (root / 'candidate.txt').write_text('unchanged')
    report = evidence / 'teams/1/rounds/1/findings.md'
    report.parent.mkdir(parents=True)
    report.write_text('owned evidence')
    # Members read project records since 23ea86c; other Sessions' control
    # channels under .graphtraj/cli stay denied.
    foreign = evidence / 'foreign.md'
    foreign.write_text('project evidence')
    channel = root / '.graphtraj/cli/other-session/control.yml'
    channel.parent.mkdir(parents=True)
    channel.write_text('private channel')
    name, preset = parse_inline_role({'auditor': {
        'runtime': 'codex', 'model': 'unused',
        'worktree_access': 'read', 'reports': ['findings.md'],
    }})
    role = resolve_child_role(name, preset, root)
    context = preflight_runtime_context(
        runtime_store=root / '.codex', executable=Path(executable),
        git_common_directory=root / 'git-common', role=role, worktree=root,
        evidence=evidence, requested_skills=(),
        report_files=(Path('.state/teams/1/rounds/1/findings.md'),),
    ).finalize()
    arguments = context.launch_document()['adapter_request']['arguments']
    profile = next(tomllib.loads(arg)['default_permissions'] for arg in arguments
                   if arg.startswith('default_permissions='))
    command = [executable, 'sandbox', '-P', profile, '-C', str(root)]
    for index, argument in enumerate(arguments[:-1]):
        if argument == '-c' and arguments[index + 1].startswith(('permissions=', 'default_permissions=')):
            command.extend(['-c', arguments[index + 1]])
    command.extend([sys.executable, '-c', '''
from pathlib import Path
import sys
root, report, foreign, channel = map(Path, sys.argv[1:])
assert (root / 'candidate.txt').read_text() == 'unchanged'
assert report.read_text() == 'owned evidence'
assert foreign.read_text() == 'project evidence'
for path, action in [(root / 'candidate.txt', 'write'), (report, 'write'), (foreign, 'write'), (channel, 'read')]:
    try:
        path.write_text('forbidden') if action == 'write' else path.read_text()
    except PermissionError:
        continue
    raise AssertionError(f'{action} unexpectedly permitted for {path}')
print('candidate/report/record writes and control channel read denied')
''', str(root), str(report), str(foreign), str(channel)])
    result = subprocess.run(command, text=True, capture_output=True)
    if 'sandbox_apply: Operation not permitted' in result.stderr:
        pytest.skip('Host prohibits nested Seatbelt sandbox creation')
    assert result.returncode == 0, result.stdout + result.stderr
    assert (root / 'candidate.txt').read_text() == 'unchanged'
    assert foreign.read_text() == 'project evidence'


@pytest.mark.parametrize('configuration', [
    '[[skills.config]]\npath = "../external/one/SKILL.md"\nenabled = true\n'
    '[[skills.config]]\npath = "../external/two/SKILL.md"\nenabled = false\n',
    '',
])
def test_native_resource_configuration_is_forwarded_without_name_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configuration: str,
) -> None:
    """Forward explicit choices while letting native discovery see duplicates."""
    from graphtraj.configuration.project_roles import RolePreset
    from graphtraj.configuration.role_definitions import resolve_child_role
    from graphtraj.runtimes.codex.codex_adapter import preflight_runtime_context
    from test_harness_root_runtime import _runtime_executable

    monkeypatch.setenv('CODEX_HOME', str(tmp_path / 'user-codex'))
    harness = tmp_path / 'harness'
    runtime = harness / '.codex'
    runtime.mkdir(parents=True)
    config = runtime / 'config.toml'
    config.write_text(configuration)
    for name in ('one', 'two'):
        skill = harness / 'external' / name / 'SKILL.md'
        skill.parent.mkdir(parents=True)
        skill.write_text('---\nname: same-name\ndescription: Native choice.\n---\n')
    role = resolve_child_role('author', RolePreset('codex', 'chosen', None, None), harness)
    context = preflight_runtime_context(
        runtime_store=runtime, executable=_runtime_executable(tmp_path),
        git_common_directory=tmp_path / 'git', role=role,
        worktree=tmp_path / 'separate-worktree', evidence=tmp_path / 'evidence',
        requested_skills=(),
    ).finalize()
    settings = context.session_document()['adapter_request']['config']
    if configuration:
        assert settings['skills']['config'] == [
            {'path': str(harness / 'external/one/SKILL.md'), 'enabled': True},
            {'path': str(harness / 'external/two/SKILL.md'), 'enabled': False},
        ]
        filesystem = settings['permissions'][settings['default_permissions']]['filesystem']
        assert filesystem[str(harness / 'external/one')] == 'read'
        assert str(harness / 'external/two') not in filesystem
        assert filesystem[str(harness / '.graphtraj')] == 'read'
    else:
        assert 'skills' not in settings
    assert config.read_text() == configuration


@pytest.mark.parametrize('content', ['skills = [', 'skills.config = "invalid"'])
def test_invalid_explicit_native_config_fails_at_preflight(tmp_path: Path, content: str) -> None:
    """A real native configuration error is not mistaken for missing Skills."""
    from graphtraj.configuration.project_roles import RolePreset
    from graphtraj.configuration.role_definitions import resolve_child_role
    from graphtraj.runtimes.codex.codex_adapter import CodexAdapterError, preflight_runtime_context
    from test_harness_root_runtime import _runtime_executable

    runtime = tmp_path / '.codex'
    runtime.mkdir()
    (runtime / 'config.toml').write_text(content)
    role = resolve_child_role('author', RolePreset('codex', 'chosen', None, None), tmp_path)
    with pytest.raises(CodexAdapterError, match='configuration') as error:
        preflight_runtime_context(
            runtime_store=runtime, executable=_runtime_executable(tmp_path),
            git_common_directory=tmp_path / 'git', role=role,
            worktree=tmp_path / 'worktree', evidence=tmp_path / 'evidence',
            requested_skills=(),
        )
    assert error.value.code == 'RUNTIME_CONFIG_INVALID'
