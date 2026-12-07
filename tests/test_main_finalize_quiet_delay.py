"""The quiet delay before a Main completion check (``main_finalize.quiet_seconds``).

Claude Code and Antigravity run their real Stop hook commands with the
controlled CLI peers of their own finalize tests, and the detached waiting
process runs for real. Codex uses its in-process app-server peer, so its
waiting process is run in-process through the same entry function. Nothing
here calls a model; the peers count every checker start.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from graphtraj.configuration.project_configuration import (
    ProjectConfigurationError, default_configuration_content, load_project_configuration,
)
from graphtraj.execution import main_finalize_quiet as quiet
from graphtraj.workspace.runner_project import discover_runner_directory


def configure_quiet(root: Path, seconds: object) -> None:
    """Add ``main_finalize.quiet_seconds`` to the project's configuration."""
    path = root / '.graphtraj/config.yml'
    document = yaml.safe_load(path.read_text())
    document['main_finalize'] = {'quiet_seconds': seconds}
    path.write_text(yaml.safe_dump(document))


def outcomes(binding: Path) -> list[dict]:
    """Every recorded quiet-delay outcome of this Main."""
    path = binding.parent / quiet.QUIET_LOG
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def final_outcome(binding: Path, timeout: float = 60) -> dict:
    """Wait for the waiting process to finish the newest pending check."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        armed = [line for line in outcomes(binding) if line['outcome'] == 'armed']
        if armed:
            token = armed[-1]['token']
            done = [line for line in outcomes(binding)
                    if line['token'] == token and line['outcome'] in ('checked', 'cancelled', 'error')]
            if done:
                return done[-1]
        time.sleep(0.1)
    raise AssertionError(f'No quiet-delay outcome: {outcomes(binding)}')


# ---------------------------------------------------------------- configuration

def test_quiet_seconds_defaults_to_ten_minutes_and_accepts_zero_and_fractions(tmp_path: Path) -> None:
    """An existing configuration without the block waits 600 s; 0 checks at the Stop."""
    (tmp_path / '.graphtraj').mkdir()
    (tmp_path / '.graphtraj/config.yml').write_text(default_configuration_content(tmp_path, tmp_path))
    assert load_project_configuration(tmp_path).quiet_seconds == 600
    for seconds in (0, 2.5, 30):
        configure_quiet(tmp_path, seconds)
        assert load_project_configuration(tmp_path).quiet_seconds == seconds


@pytest.mark.parametrize('value', [-1, True, 'ten', None, [600], float('nan'), float('inf')])
def test_invalid_quiet_seconds_is_a_clear_error(tmp_path: Path, value: object) -> None:
    """Negative, boolean and non-numeric values fail when the configuration loads."""
    (tmp_path / '.graphtraj').mkdir()
    (tmp_path / '.graphtraj/config.yml').write_text(default_configuration_content(tmp_path, tmp_path))
    configure_quiet(tmp_path, value)
    with pytest.raises(ProjectConfigurationError, match='main_finalize.quiet_seconds'):
        load_project_configuration(tmp_path)


def test_main_finalize_must_be_a_mapping_of_known_keys(tmp_path: Path) -> None:
    """An unknown key or a non-mapping block is refused."""
    (tmp_path / '.graphtraj').mkdir()
    path = tmp_path / '.graphtraj/config.yml'
    for block in ('main_finalize: 600\n', 'main_finalize:\n  quiet_seconds: 5\n  quiet: 5\n'):
        path.write_text(default_configuration_content(tmp_path, tmp_path) + block)
        with pytest.raises(ProjectConfigurationError, match='main_finalize.quiet_seconds'):
            load_project_configuration(tmp_path)


# ---------------------------------------------------------------- Claude Code

@pytest.fixture
def claude(tmp_path: Path):
    """A Claude Code Main whose host idle push is live, with a 1 s quiet delay."""
    from test_claude_main_finalize_655 import Project

    project = Project(tmp_path.resolve())
    configure_quiet(project.root, 1)
    quiet.mark_idle_push(discover_runner_directory(project.root), 'claude', project.session)
    return project


def claude_binding(project) -> Path:
    """The Claude Main's binding file."""
    from graphtraj.execution.main_finalize import session_binding

    return session_binding(project.root, 'claude', project.session)


def claude_notices(project) -> list[dict]:
    """The notices queued for the Claude Main's host push."""
    from graphtraj.runtimes.claude.host import claim_main_notices

    return claim_main_notices(discover_runner_directory(project.root), project.session)


def test_claude_stop_returns_at_once_and_completed_never_wakes(claude) -> None:
    """The Stop starts no checker; after the quiet delay one check runs and only records completed."""
    started = time.monotonic()
    assert claude.stop() == {}
    assert time.monotonic() - started < 30
    assert claude.calls() == []
    outcome = final_outcome(claude_binding(claude))
    assert outcome['outcome'] == 'checked' and outcome['status'] == 'completed'
    assert outcome['delivered'] is False and 'Completion Check · completed' in outcome['message']
    assert len(claude.calls()) == 1
    assert [check['execution']['outcome'] for check in claude.checks()] == ['completed']
    assert claude_notices(claude) == []
    # The recorded result covers a following explanation-only Stop: no new pending check.
    assert claude.stop() == {}
    time.sleep(1.5)
    assert len(claude.calls()) == 1
    assert [line['outcome'] for line in outcomes(claude_binding(claude))].count('armed') == 1


def test_claude_actionable_wakes_the_idle_main_through_its_notice_queue(claude) -> None:
    """Only actionable is delivered, as one layered completion-check notice."""
    claude.options({'result': {'status': 'actionable', 'conclusion': 'Main must continue.',
                               'reason': 'Task 236 has authorized unfinished work.', 'nodes': ['236']}})
    assert claude.stop() == {}
    outcome = final_outcome(claude_binding(claude))
    assert outcome['status'] == 'actionable' and outcome['delivered'] is True
    [notice] = claude_notices(claude)
    assert notice['event']['alias'] == quiet.NOTICE_ALIAS
    assert notice['event']['message'].startswith('Completion Check · actionable')
    assert 'Task 236 has authorized unfinished work.' in notice['text']


@pytest.mark.parametrize('status', ['waiting', 'error'])
def test_claude_waiting_and_error_never_wake(claude, status: str) -> None:
    """Waiting and a checker error are recorded only."""
    if status == 'error':
        claude.options({'exit': 3})
    else:
        claude.options({'result': {'status': 'waiting', 'conclusion': 'Main may end this turn.',
                                   'reason': 'A member still runs.', 'nodes': ['236']}})
    assert claude.stop() == {}
    outcome = final_outcome(claude_binding(claude))
    assert outcome['status'] == status and outcome['delivered'] is False
    assert claude_notices(claude) == []


def test_claude_new_input_and_pause_cancel_without_a_checker(claude) -> None:
    """New input during the quiet delay drops the pending check; so does a user pause."""
    configure_quiet(claude.root, 3)
    assert claude.stop() == {}
    claude.turn('One more question.', 'An answer.', tool=True)
    outcome = final_outcome(claude_binding(claude))
    assert outcome['outcome'] == 'cancelled' and 'new Main turn' in outcome['reason']

    assert claude.stop() == {}
    from graphtraj.execution.main_finalize import bind_session

    binding = yaml.safe_load(claude_binding(claude).read_text())
    bind_session(binding['connection'], claude.root, paused=True)
    outcome = final_outcome(claude_binding(claude))
    assert outcome['outcome'] == 'cancelled' and 'paused' in outcome['reason']
    assert claude.calls() == []


def test_claude_takeover_and_host_exit_cancel_without_a_checker(claude) -> None:
    """Another Main taking control, or the Main's host process ending, drops the pending check."""
    from graphtraj.execution.main_continuity import claim_main

    configure_quiet(claude.root, 3)
    assert claude.stop() == {}
    claim_main(discover_runner_directory(claude.root), {'runtime': 'codex', 'session': 'later-main'},
               'codex:SessionStart:resume')
    outcome = final_outcome(claude_binding(claude))
    assert outcome['outcome'] == 'cancelled' and 'Another Main' in outcome['reason']

    claim_main(discover_runner_directory(claude.root), {'runtime': 'claude', 'session': claude.session},
               'claude:test')
    # A short-lived host process runs the hook and ends right after it returns.
    from test_claude_main_finalize_655 import clean_environment

    settings = json.loads((claude.root / '.claude/settings.local.json').read_text())
    command = settings['hooks']['Stop'][-1]['hooks'][0]['command']
    host = subprocess.run([sys.executable, '-c', (
        'import subprocess, sys; done = subprocess.run(sys.argv[1], shell=True, input=sys.argv[2], '
        'capture_output=True, text=True); print(done.stdout)'), command, json.dumps(claude.event())],
        cwd=claude.root, capture_output=True, text=True, timeout=120,
        env=clean_environment(FAKE_CLAUDE_ROOT=str(claude.fake)))
    assert json.loads(host.stdout) == {}
    outcome = final_outcome(claude_binding(claude))
    assert outcome['outcome'] == 'cancelled' and 'host process ended' in outcome['reason']
    assert claude.calls() == []


def test_claude_without_a_live_push_checks_at_the_stop(tmp_path: Path) -> None:
    """No idle wakeup channel: the Stop checks at once, so actionable still continues Main."""
    from test_claude_main_finalize_655 import Project

    project = Project(tmp_path.resolve())
    configure_quiet(project.root, 600)
    project.options({'result': {'status': 'actionable', 'conclusion': 'Main must continue.',
                                'reason': 'Task 236 has authorized unfinished work.', 'nodes': ['236']}})
    response = project.stop()
    assert response['decision'] == 'block' and 'Completion Check · actionable' in response['reason']
    assert len(project.calls()) == 1
    assert outcomes(claude_binding(project)) == []


def test_claude_quiet_zero_checks_at_the_stop(claude) -> None:
    """quiet_seconds 0 keeps the synchronous check even with a live push."""
    configure_quiet(claude.root, 0)
    response = claude.stop()
    assert 'Completion Check · completed' in response['systemMessage']
    assert len(claude.calls()) == 1
    assert outcomes(claude_binding(claude)) == []


# ---------------------------------------------------------------- Antigravity

@pytest.fixture
def antigravity(tmp_path: Path):
    """An Antigravity Main whose host push holds agentapi, with a 1 s quiet delay."""
    from test_antigravity_main_stop_check_681 import Project

    project = Project(tmp_path.resolve())
    configure_quiet(project.root, 1)
    quiet.mark_idle_push(discover_runner_directory(project.root), 'antigravity', project.conversation)
    return project


def antigravity_binding(project) -> Path:
    """The Antigravity Main's binding file."""
    from graphtraj.execution.main_finalize import session_binding

    return session_binding(project.root, 'antigravity', project.conversation)


def test_antigravity_stop_returns_at_once_and_actionable_wakes_through_the_push(antigravity) -> None:
    """The Stop starts no agy; after the delay one checker runs and actionable is queued for the push."""
    from graphtraj.runtimes.claude.host import claim_main_notices
    from test_antigravity_main_stop_check_681 import verdict

    antigravity.options({'result': verdict(status='actionable', nodes=['236'])})
    assert antigravity.stop() == {}
    assert antigravity.calls() == []
    outcome = final_outcome(antigravity_binding(antigravity))
    assert outcome['status'] == 'actionable' and outcome['delivered'] is True
    assert len(antigravity.calls()) == 1
    [notice] = claim_main_notices(discover_runner_directory(antigravity.root), antigravity.conversation,
                                  'antigravity')
    assert notice['event']['message'].startswith('Completion Check · actionable')


def test_antigravity_completed_is_recorded_and_new_input_cancels(antigravity) -> None:
    """Completed never wakes; a new user input during the delay starts no checker."""
    from graphtraj.runtimes.claude.host import claim_main_notices
    from test_antigravity_main_stop_check_681 import verdict

    antigravity.options({'result': verdict(status='completed', nodes=[])})
    assert antigravity.stop() == {}
    outcome = final_outcome(antigravity_binding(antigravity))
    assert outcome['status'] == 'completed' and outcome['delivered'] is False
    assert claim_main_notices(discover_runner_directory(antigravity.root), antigravity.conversation,
                              'antigravity') == []

    configure_quiet(antigravity.root, 3)
    antigravity.turn('Please also do this.', 'Working on it.', tool=True)
    assert antigravity.stop() == {}
    antigravity.user('Wait, one more thing.')
    outcome = final_outcome(antigravity_binding(antigravity))
    assert outcome['outcome'] == 'cancelled' and 'new Main turn' in outcome['reason']
    assert len(antigravity.calls()) == 1


def test_antigravity_without_agentapi_checks_at_the_stop(tmp_path: Path) -> None:
    """Without a registered agentapi the Stop checks at once and continues an actionable Main."""
    from test_antigravity_main_stop_check_681 import Project, verdict

    project = Project(tmp_path.resolve())
    project.options({'result': verdict(status='actionable', nodes=['236'])})
    response = project.stop()
    assert response['decision'] == 'continue' and 'Completion Check · actionable' in response['reason']
    assert len(project.calls()) == 1
    assert outcomes(antigravity_binding(project)) == []


def test_antigravity_host_marks_its_push_only_while_agentapi_is_held(tmp_path: Path) -> None:
    """The host's notice watcher marks the served conversation only after agentapi is registered."""
    from graftling.antigravity import AgentapiEnvironment
    from graphtraj.runtimes.antigravity import host

    class Calls:
        """Serves one conversation, never idle, so nothing is pushed."""

        served = 'conversation-1'
        push = None
        lock = None

        def idle(self) -> bool:
            return False

    runner = tmp_path / 'runner'
    calls = Calls()
    stop = host.notice_push(calls, runner, None, interval=0.05)
    try:
        time.sleep(0.3)
        mark = quiet.push_mark(runner, 'antigravity', 'conversation-1')
        assert not mark.exists()
        agentapi = tmp_path / 'agentapi'
        agentapi.write_text('#!/bin/sh\nexit 0\n')
        agentapi.chmod(0o755)
        environment = {'ANTIGRAVITY_AGENTAPI_EXE': str(agentapi), 'ANTIGRAVITY_LS_ADDRESS': 'stand-in',
                       'ANTIGRAVITY_CSRF_TOKEN': 'stand-in', 'PATH': ''}
        calls.push.register(AgentapiEnvironment(environment))
        deadline = time.monotonic() + 5
        while not mark.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert mark.exists()
    finally:
        stop()


# ---------------------------------------------------------------- Codex

@pytest.fixture
def codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A Codex Main with a 600 s quiet delay; waiting processes are recorded, not started."""
    from test_main_finalize import bound_host

    root, binding = bound_host(tmp_path, monkeypatch, task=True)
    configure_quiet(root, 600)
    started: list[str] = []
    monkeypatch.setattr(quiet, 'spawn', lambda binding_file, token, cwd: started.append(token))
    delivered: list[dict] = []
    from graphtraj.runtimes.codex.codex_adapter import CodexRuntimeAdapter

    monkeypatch.setattr(CodexRuntimeAdapter, 'send_host_event',
                        lambda self, connection, event: delivered.append({'connection': connection, **event})
                        or {'turn': {'id': 'woken-turn'}})
    return root, binding, started, delivered


def due_now(binding: Path) -> None:
    """End the pending check's quiet delay at once."""
    path = binding.parent / quiet.QUIET_FILE
    state = yaml.safe_load(path.read_text())
    path.write_text(yaml.safe_dump({**state, 'due_at': time.time()}))


def ended_turn(root: Path) -> None:
    """Make the Codex peer report Main's Stop turn as ended and still the latest."""
    options = json.loads((root / 'options.json').read_text())
    options['stale_turns'] = {'main': [{'id': 'main-turn', 'status': 'completed'}]}
    (root / 'options.json').write_text(json.dumps(options))


def test_codex_stop_returns_without_a_fork_and_actionable_continues_its_thread(codex) -> None:
    """The Stop forks nothing; after the delay the check forks Main once and delivers actionable."""
    from test_main_finalize import stop, wire

    root, binding, started, delivered = codex
    (root / 'options.json').write_text(json.dumps({'output': json.dumps({
        'status': 'actionable', 'conclusion': 'Main must continue this turn.',
        'reason': '237 has authorized unfinished work.', 'nodes': ['237']})}))
    assert stop(binding) == {}
    assert 'thread/fork' not in wire(root)
    [token] = started
    ended_turn(root)
    due_now(binding)
    outcome = quiet.wait_and_check(binding, token)
    assert outcome['status'] == 'actionable' and outcome['delivered'] is True
    assert wire(root).count('thread/fork') == 1
    [event] = delivered
    assert event['alias'] == quiet.NOTICE_ALIAS and event['connection']['session'] == 'main'
    assert event['message'].startswith('Completion Check · actionable')


@pytest.mark.parametrize('status', ['completed', 'waiting'])
def test_codex_completed_and_waiting_never_wake(codex, status: str) -> None:
    """A release verdict is recorded and never delivered."""
    from test_main_finalize import stop

    root, binding, started, delivered = codex
    (root / 'options.json').write_text(json.dumps({'output': json.dumps({
        'status': status, 'conclusion': 'Main may end this turn.', 'reason': 'Recorded only.', 'nodes': []})}))
    assert stop(binding) == {}
    ended_turn(root)
    due_now(binding)
    outcome = quiet.wait_and_check(binding, started[-1])
    assert outcome['status'] == status and outcome['delivered'] is False
    assert delivered == []


def test_codex_owned_request_is_delayed_too(codex) -> None:
    """A direct child's pending request is actionable without a model, but only after the delay."""
    from test_main_finalize import owned_child, stop, wire

    root, binding, started, delivered = codex
    with owned_child(root, [{'request_id': 'permission-1', 'method': 'claude/can_use_tool'}]):
        assert stop(binding) == {}
        assert delivered == []
        ended_turn(root)
        due_now(binding)
        outcome = quiet.wait_and_check(binding, started[-1])
    assert outcome['status'] == 'actionable' and outcome['delivered'] is True
    assert 'permission-1' in delivered[0]['message']
    assert 'thread/fork' not in wire(root)


def test_codex_later_stop_new_turn_and_session_end_drop_the_pending_check(codex) -> None:
    """A later Stop replaces it, a new turn or SessionEnd cancels it, all with no fork."""
    from test_main_finalize import native_hook, rollout, stop, wire

    root, binding, started, delivered = codex
    assert stop(binding) == {}
    assert stop(binding) == {}
    assert quiet.wait_and_check(binding, started[0])['outcome'] == 'replaced'
    # A new Main turn: the peer reports a later in-progress turn.
    options = json.loads((root / 'options.json').read_text())
    (root / 'options.json').write_text(json.dumps({**options, 'stale_turns': {
        'main': [{'id': 'later-turn', 'status': 'inProgress'}]}}))
    due_now(binding)
    outcome = quiet.wait_and_check(binding, started[1])
    assert outcome['outcome'] == 'cancelled'
    assert 'thread/fork' not in wire(root)
    assert delivered == []

    rollout(root)
    native_hook(root, 'SessionStart', source='startup')
    native_binding = next(root.glob('.graphtraj/**/main-sessions/finalize_*/session.yml'))
    quiet.arm(native_binding, yaml.safe_load(native_binding.read_text()), {'turn': 't', 'continued': False}, 600)
    native_hook(root, 'SessionEnd')
    assert not (native_binding.parent / quiet.QUIET_FILE).exists()
    assert outcomes(native_binding)[-1]['reason'] == 'The Main Session ended.'


def test_codex_pause_arms_nothing(codex) -> None:
    """A user pause returns at once without a pending check."""
    from graphtraj.execution.main_finalize import bind_session
    from test_main_finalize import stop

    root, binding, started, delivered = codex
    saved = yaml.safe_load(binding.read_text())
    bind_session(saved['connection'], root, paused=True)
    assert stop(binding) == {}
    assert started == []
    assert not (binding.parent / quiet.QUIET_FILE).exists()


def test_codex_empty_graph_reports_at_the_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A project without local Tasks is reported at the Stop, without a pending check or checker."""
    from test_main_finalize import bound_host, stop, wire

    root, binding = bound_host(tmp_path, monkeypatch, task=False)
    configure_quiet(root, 600)
    started: list[str] = []
    monkeypatch.setattr(quiet, 'spawn', lambda binding_file, token, cwd: started.append(token))
    result = stop(binding)
    assert 'Completion Check · completed' in result['systemMessage']
    assert started == [] and 'thread/fork' not in wire(root)
