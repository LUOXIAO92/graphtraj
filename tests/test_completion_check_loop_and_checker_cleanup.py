"""Tests for pre-filter identical wakeup cap and ephemeral checker cleanup.

Covers bounding consecutive identical pre-filter wakeups to
``MAX_IDENTICAL_PREFILTER_WAKEUPS = 2`` with immediate reset on any real state
change (ignoring GraphTraj's own ``completion-check`` pushed notices) and
destroying ephemeral native Antigravity and Claude completion-checker sessions
on exit while preserving ``checks/`` evidence and Main's native session.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import uuid

import pytest
import yaml

from graphtraj.execution import main_finalize_quiet as quiet
from graphtraj.runtimes.antigravity import finalize as antigravity_finalize
from graphtraj.runtimes.claude import finalize as claude_finalize
from graphtraj.workspace.runner_project import discover_runner_directory
from test_main_finalize_quiet_delay import (
    armed, claude_binding, claude_notices, configure_quiet, due_now, ended_turn,
    isolated_environment, outcomes, owned_request, recorded_spawns,
)


def _prefilter_record(binding: Path) -> dict | None:
    """Read the persisted pre-filter wakeup counter beside ``binding``, or None."""
    path = binding.parent / quiet.PREFILTER_WAKEUPS_FILE
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


def _suppressed_outcomes(binding: Path) -> list[dict]:
    """Return every ``suppressed`` entry logged to ``quiet.jsonl``."""
    return [entry for entry in outcomes(binding) if entry.get('outcome') == 'suppressed']


# ---------------------------------------------------------------- §4.1 Codex delayed & sync pre-filter cap

def test_codex_delayed_undecided_submission_caps_at_two_and_resets_on_worldline_and_user_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unchanged undecided submission wakes twice then suppresses; new Worldline or user input resets."""
    from graphtraj.graph.delivery_worldline import append_project_worldline_event, read_worldline
    from graphtraj.runtimes.codex.codex_adapter import CodexRuntimeAdapter
    from test_main_finalize import bound_host, member_notice, native_hook, notice_turn, owned_child, rollout, submitted_result

    root, _ = bound_host(tmp_path, monkeypatch, task=True)
    state, _ = submitted_result(root)
    configure_quiet(root, 600)
    started = recorded_spawns(monkeypatch)
    delivered: list[dict] = []
    monkeypatch.setattr(
        CodexRuntimeAdapter, 'send_host_event',
        lambda self, connection, event: delivered.append(event) or {'turn': {'id': 'woken-turn'}},
    )

    rollout(root)
    notice_turn(root, 'main-turn', {'type': 'event_msg', 'payload': {
        'type': 'user_message', 'message': 'Review submitted work.',
    }})
    # Bind via native SessionStart so the rollout path is recorded on the Stop event.
    native_hook(root, 'SessionStart', source='startup')
    binding = next(root.glob('.graphtraj/**/main-sessions/finalize_*/session.yml'))

    def run_stop_and_delayed(turn_id: str) -> dict | None:
        options = json.loads((root / 'options.json').read_text())
        options['current_turn'] = turn_id
        options.pop('stale_turns', None)
        (root / 'options.json').write_text(json.dumps(options))
        before = len(started)
        assert native_hook(root, turn_id=turn_id) == {}
        if len(started) == before:
            return None
        options['stale_turns'] = {'main': [{'id': turn_id, 'status': 'completed'}]}
        (root / 'options.json').write_text(json.dumps(options))
        due_now(binding)
        return quiet.wait_and_check(binding, started[-1])

    with owned_child(root, [], alias='research@x1', task_id='148'):
        # Wakeup 1 (initial)
        first = run_stop_and_delayed('main-turn')
        assert first is not None and first['status'] == 'actionable' and first['delivered'] is True
        assert _prefilter_record(binding)['count'] == 1

        # Pushed completion-check notice + assistant reply without genuine user input does NOT reset.
        notice_turn(root, 'wake-1', member_notice('completion-check'))
        second = run_stop_and_delayed('wake-1')
        assert second is not None and second['status'] == 'actionable' and second['delivered'] is True
        assert _prefilter_record(binding)['count'] == 2
        assert len(delivered) == 2

        # Stop 3 with identical state suppresses before arming (no infinite 10m re-arm loop).
        notice_turn(root, 'wake-2', member_notice('completion-check'))
        third = run_stop_and_delayed('wake-2')
        assert third is None
        assert not armed(binding)
        assert len(delivered) == 2
        assert len(_suppressed_outcomes(binding)) == 1

        # Even if an already-armed pending check fires while suppressed, wait_and_check suppresses it.
        context = {
            'turn': 'wake-2', 'continued': False, 'model': 'actual-model',
            'transcript_path': str(root / 'rollout.jsonl'),
        }
        manual_token = quiet.arm(binding, yaml.safe_load(binding.read_text()), context, 600)
        due_now(binding)
        suppressed = quiet.wait_and_check(binding, manual_token)
        assert suppressed['outcome'] == 'suppressed'
        assert suppressed['token'] == manual_token
        assert len(delivered) == 2

        # A new genuine user input immediately resets the counter and wakes Main.
        notice_turn(root, 'user-next', {'type': 'event_msg', 'payload': {
            'type': 'user_message', 'message': 'Please check again.',
        }})
        after_user = run_stop_and_delayed('user-next')
        assert after_user is not None and after_user['delivered'] is True
        assert _prefilter_record(binding)['count'] == 1
        assert len(delivered) == 3

        # Hit cap again (count -> 2), then verify a new Worldline event immediately resets it.
        notice_turn(root, 'wake-3', member_notice('completion-check'))
        assert run_stop_and_delayed('wake-3')['delivered'] is True
        assert _prefilter_record(binding)['count'] == 2
        notice_turn(root, 'wake-4', member_notice('completion-check'))
        assert run_stop_and_delayed('wake-4') is None

        append_project_worldline_event(state, root, {
            'event': 'task-updated', 'task_id': '148', 'reason': 'New progress event.',
            'caused_by_event_ids': [read_worldline(state, root)[-1]['event_id']], 'evidence_refs': [],
        })
        notice_turn(root, 'worldline-turn', member_notice('task-updated'))
        after_worldline = run_stop_and_delayed('worldline-turn')
        assert after_worldline is not None and after_worldline['delivered'] is True
        assert _prefilter_record(binding)['count'] == 1
        assert len(delivered) == 5


def test_codex_failed_delivery_and_cancelled_check_do_not_increment_counter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failed host delivery or cancelled check never consumes a wakeup attempt."""
    from graphtraj.runtimes.codex.codex_adapter import CodexRuntimeAdapter
    from test_main_finalize import bound_host, owned_child, stop

    root, binding = bound_host(tmp_path, monkeypatch, task=True)
    configure_quiet(root, 600)
    started = recorded_spawns(monkeypatch)
    fail_send = [True]
    delivered: list[dict] = []

    def send(self, connection: dict, event: dict) -> dict:
        if fail_send[0]:
            raise RuntimeError('transient transport error')
        delivered.append(event)
        return {'turn': {'id': 'woken-turn'}}

    monkeypatch.setattr(CodexRuntimeAdapter, 'send_host_event', send)

    with owned_child(root, [{'request_id': 'perm-1', 'method': 'claude/can_use_tool'}]):
        # Delivery fails -> count must remain absent/0.
        assert stop(binding) == {}
        ended_turn(root)
        due_now(binding)
        failed = quiet.wait_and_check(binding, started[-1])
        assert failed['outcome'] == 'checked' and failed['delivered'] is False and 'error' in failed
        assert _prefilter_record(binding) is None

        # Subsequent valid deliveries still get both allowed wakeups (1 and 2).
        fail_send[0] = False
        for expected_count in (1, 2):
            options = json.loads((root / 'options.json').read_text())
            options.pop('stale_turns', None)
            (root / 'options.json').write_text(json.dumps(options))
            assert stop(binding) == {}
            ended_turn(root)
            due_now(binding)
            ok = quiet.wait_and_check(binding, started[-1])
            assert ok['delivered'] is True
            assert _prefilter_record(binding)['count'] == expected_count

        assert len(delivered) == 2
        # Third attempt is suppressed.
        options = json.loads((root / 'options.json').read_text())
        options.pop('stale_turns', None)
        (root / 'options.json').write_text(json.dumps(options))
        before = len(started)
        assert stop(binding) == {}
        assert len(started) == before
        assert len(_suppressed_outcomes(binding)) == 1


def test_codex_sync_prefilter_caps_at_two_and_resets_on_new_request_and_new_submission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Synchronous Stop (quiet_seconds=0) caps identical wakeups at 2 even with continuation feedback recorded."""
    from graphtraj.graph.delivery_worldline import append_project_worldline_event
    from test_main_finalize import bound_host, native_hook, notice_turn, owned_child, rollout, submitted_result, wire

    root, _ = bound_host(tmp_path, monkeypatch, task=True)
    rollout(root)
    notice_turn(root, 'sync-init', {'type': 'event_msg', 'payload': {
        'type': 'user_message', 'message': 'Start sync task.',
    }})
    native_hook(root, 'SessionStart', source='startup')
    binding = next(root.glob('.graphtraj/**/main-sessions/finalize_*/session.yml'))
    requests = [{'request_id': 'req-1', 'method': 'claude/can_use_tool'}]

    def sync_stop(turn_id: str) -> dict:
        options = json.loads((root / 'options.json').read_text())
        options['current_turn'] = turn_id
        options.pop('stale_turns', None)
        (root / 'options.json').write_text(json.dumps(options))
        return native_hook(root, turn_id=turn_id)

    with owned_child(root, requests):
        first = sync_stop('sync-init')
        assert first['decision'] == 'block'
        assert _prefilter_record(binding)['count'] == 1

        # Codex recording synchronous Stop continuation feedback in the rollout must NOT reset the cap.
        notice_turn(root, 'sync-fb-1', {'type': 'event_msg', 'payload': {
            'type': 'user_message', 'message': first['reason'],
        }})
        second = sync_stop('sync-fb-1')
        assert second['decision'] == 'block'
        assert _prefilter_record(binding)['count'] == 2

        notice_turn(root, 'sync-fb-2', {'type': 'response_item', 'payload': {
            'type': 'message', 'role': 'user',
            'content': [{'type': 'input_text', 'text': 'Stop hook feedback:\n' + second['reason']}],
        }})
        # Third identical Stop is suppressed (allows stop, no checker fork).
        assert sync_stop('sync-fb-2') == {}
        assert 'thread/fork' not in wire(root)
        assert len(_suppressed_outcomes(binding)) == 1

        # Genuine new user input immediately resets the counter.
        notice_turn(root, 'sync-user', {'type': 'event_msg', 'payload': {
            'type': 'user_message', 'message': 'Handle this permission now.',
        }})
        assert sync_stop('sync-user')['decision'] == 'block'
        assert _prefilter_record(binding)['count'] == 1
        assert sync_stop('sync-user')['decision'] == 'block'
        assert _prefilter_record(binding)['count'] == 2
        assert sync_stop('sync-user') == {}

        # New direct-child request also resets the counter immediately.
        requests.append({'request_id': 'req-2', 'method': 'claude/can_use_tool'})
        assert sync_stop('sync-user')['decision'] == 'block'
        assert _prefilter_record(binding)['count'] == 1

    # Removing the child session clears all pre-filter conditions and resets prefilter-wakeups.json.
    shutil.rmtree(root / '.graphtraj/runner/sessions/engineer@x1')
    assert 'Completion Check · waiting' in sync_stop('sync-user')['systemMessage']
    assert _prefilter_record(binding) is None

    # New submission resets after reaching cap on an earlier submission.
    state, first_sub = submitted_result(root)
    with owned_child(root, [], alias='research@x1', task_id='148'):
        assert sync_stop('sync-user')['decision'] == 'block'
        assert sync_stop('sync-user')['decision'] == 'block'
        assert sync_stop('sync-user') == {}

        # A newer candidate submission in the same Round changes both submission_id & Worldline watermark.
        append_project_worldline_event(state, root, {
            'event': 'result-submitted', 'task_id': '148', 'alias': 'research@x1', 'session': 'native-child',
            'role': 'researcher', 'team_ordinal': 1, 'round': 1, 'candidate': 'b' * 40,
            'result_refs': ['result.md'], 'completion': 'Revised', 'unresolved': [],
            'caused_by_event_ids': [first_sub['event_id']], 'evidence_refs': [],
        })
        assert sync_stop('sync-user')['decision'] == 'block'
        assert _prefilter_record(binding)['count'] == 1


# ---------------------------------------------------------------- §4.1 Claude Code & Antigravity pre-filter cap

def test_claude_delayed_prefilter_ignores_completion_check_notices_and_resets_on_user_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Claude delayed pre-filter caps at 2 across pushed completion-check notices; real user input resets."""
    from graphtraj.runtimes.claude import stop_hook
    from test_claude_main_finalize_655 import MODEL, Project

    project = Project(tmp_path.resolve())
    configure_quiet(project.root, 600)
    quiet.mark_idle_push(discover_runner_directory(project.root), 'claude', project.session)
    isolated_environment(monkeypatch, project.fake)
    owned_request(monkeypatch)
    started = recorded_spawns(monkeypatch)
    binding = claude_binding(project)

    def push_completion_notice(token: str) -> None:
        project.append(
            {'type': 'user', 'promptId': str(uuid.uuid4()), 'permissionMode': 'default',
             'message': {'role': 'user', 'content': (
                 f'[Graftling notice from completion-check · completion-check · execution {token}]\n\n'
                 'Completion Check · actionable\nConclusion · Main must continue this turn.'
             )}},
            {'type': 'assistant', 'effort': 'high', 'requestedModel': MODEL,
             'message': {'id': 'msg_' + uuid.uuid4().hex, 'model': MODEL, 'role': 'assistant',
                         'content': [{'type': 'text', 'text': 'Still blocked.'}]}},
        )

    # Wakeup 1
    assert stop_hook.native_event(project.event()) == {}
    due_now(binding)
    first = quiet.wait_and_check(binding, started[-1])
    assert first['status'] == 'actionable' and first['delivered'] is True
    assert len(claude_notices(project)) == 1
    assert _prefilter_record(binding)['count'] == 1

    # Wakeup 2 after pushed completion-check notice (must NOT reset counter).
    push_completion_notice(started[-1])
    assert stop_hook.native_event(project.event()) == {}
    due_now(binding)
    second = quiet.wait_and_check(binding, started[-1])
    assert second['status'] == 'actionable' and second['delivered'] is True
    assert len(claude_notices(project)) == 1
    assert _prefilter_record(binding)['count'] == 2

    # Stop 3 after second pushed completion-check notice -> suppressed without arming.
    push_completion_notice(started[-1])
    before = len(started)
    assert stop_hook.native_event(project.event()) == {}
    assert len(started) == before
    assert not armed(binding)
    assert len(_suppressed_outcomes(binding)) == 1
    assert project.calls() == []

    # Genuine new user prompt resets immediately and wakes Main again.
    project.turn('Please check the child request now.', 'Looking into it.')
    assert stop_hook.native_event(project.event()) == {}
    assert len(started) == before + 1
    due_now(binding)
    resumed = quiet.wait_and_check(binding, started[-1])
    assert resumed['status'] == 'actionable' and resumed['delivered'] is True
    assert _prefilter_record(binding)['count'] == 1
    assert len(claude_notices(project)) == 1
    assert project.calls() == []


def test_claude_sync_prefilter_ignores_stop_hook_feedback_and_resets_on_user_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Claude synchronous Stop (quiet_seconds=0) caps at 2 across Stop hook feedback and resets on real input."""
    from graphtraj.runtimes.claude import stop_hook
    from test_claude_main_finalize_655 import MODEL, Project

    project = Project(tmp_path.resolve())
    configure_quiet(project.root, 0)
    isolated_environment(monkeypatch, project.fake)
    owned_request(monkeypatch)
    binding = claude_binding(project)

    def append_stop_feedback(reason: str) -> None:
        project.append(
            {'type': 'user', 'promptId': str(uuid.uuid4()), 'permissionMode': 'default',
             'message': {'role': 'user', 'content': f'Stop hook feedback:\n{reason}'}},
            {'type': 'assistant', 'effort': 'high', 'requestedModel': MODEL,
             'message': {'id': 'msg_' + uuid.uuid4().hex, 'model': MODEL, 'role': 'assistant',
                         'content': [{'type': 'text', 'text': 'Still blocked.'}]}},
        )

    first = stop_hook.native_event(project.event())
    assert first['decision'] == 'block'
    assert _prefilter_record(binding)['count'] == 1

    append_stop_feedback(first['reason'])
    second = stop_hook.native_event(project.event())
    assert second['decision'] == 'block'
    assert _prefilter_record(binding)['count'] == 2

    append_stop_feedback(second['reason'])
    assert stop_hook.native_event(project.event()) == {}
    assert len(_suppressed_outcomes(binding)) == 1
    assert project.calls() == []

    # Genuine new user prompt immediately resets the counter and continues Main.
    project.turn('Check the child request now.', 'Handling it.')
    resumed = stop_hook.native_event(project.event())
    assert resumed['decision'] == 'block'
    assert _prefilter_record(binding)['count'] == 1
    assert project.calls() == []


def test_antigravity_delayed_and_sync_prefilter_cap_and_reset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Antigravity pre-filter ignores pushed completion-check notices (SYSTEM or USER_INPUT) and resets on real input."""
    from graphtraj.execution.main_finalize import session_binding
    from graphtraj.runtimes.antigravity import stop_hook
    from graphtraj.runtimes.claude.host import claim_main_notices
    from test_antigravity_main_stop_check_681 import MAIN_MODEL, Project

    project = Project(tmp_path.resolve())
    configure_quiet(project.root, 600)
    quiet.mark_idle_push(discover_runner_directory(project.root), 'antigravity', project.conversation)
    isolated_environment(monkeypatch, project.bin)
    owned_request(monkeypatch)
    started = recorded_spawns(monkeypatch)
    binding = session_binding(project.root, 'antigravity', project.conversation)

    # Wakeup 1
    assert stop_hook.answer(json.dumps(project.event()), project.root) == {}
    due_now(binding)
    assert quiet.wait_and_check(binding, started[-1])['delivered'] is True
    assert len(claim_main_notices(discover_runner_directory(project.root), project.conversation, 'antigravity')) == 1

    # Pushed completion-check notice as SYSTEM_MESSAGE + model reply must not reset.
    project.append(
        {'source': 'SYSTEM', 'type': 'SYSTEM_MESSAGE',
         'content': '<SYSTEM_MESSAGE>\n[Graftling notice from completion-check · completion-check]\n'
                    'Completion Check · actionable\n</SYSTEM_MESSAGE>'},
        {'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'model': MAIN_MODEL, 'content': 'Still stuck.'},
    )
    assert stop_hook.answer(json.dumps(project.event()), project.root) == {}
    due_now(binding)
    assert quiet.wait_and_check(binding, started[-1])['delivered'] is True
    assert _prefilter_record(binding)['count'] == 2

    # Pushed completion-check notice even if wrapped as USER_INPUT must not reset.
    project.append(
        {'source': 'USER_EXPLICIT', 'type': 'USER_INPUT',
         'content': '<USER_REQUEST>\n[Graftling notice from completion-check · completion-check · execution tok]\n'
                    'Completion Check · actionable'},
        {'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'model': MAIN_MODEL, 'content': 'Still stuck.'},
    )
    before = len(started)
    assert stop_hook.answer(json.dumps(project.event()), project.root) == {}
    assert len(started) == before
    assert not armed(binding)
    assert len(_suppressed_outcomes(binding)) == 1
    assert project.calls() == []

    # Genuine new user input resets counter; also verify synchronous Stop (quiet_seconds=0) caps at 2
    # even when Antigravity records continuation feedback as USER_INPUT steps between turns.
    configure_quiet(project.root, 0)
    project.turn('Handle the pending request now.', 'Handling it.')
    first_sync = stop_hook.answer(json.dumps(project.event()), project.root)
    assert first_sync['decision'] == 'continue'
    assert _prefilter_record(binding)['count'] == 1

    project.append(
        {'source': 'USER_EXPLICIT', 'type': 'USER_INPUT',
         'content': f"<USER_REQUEST>\n{first_sync['reason']}"},
        {'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'model': MAIN_MODEL, 'content': 'Still stuck.'},
    )
    second_sync = stop_hook.answer(json.dumps(project.event()), project.root)
    assert second_sync['decision'] == 'continue'
    assert _prefilter_record(binding)['count'] == 2

    project.append(
        {'source': 'USER_EXPLICIT', 'type': 'USER_INPUT',
         'content': f"<USER_REQUEST>\nStop hook feedback:\n{second_sync['reason']}"},
        {'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'model': MAIN_MODEL, 'content': 'Still stuck.'},
    )
    third_sync = stop_hook.answer(json.dumps(project.event()), project.root)
    assert third_sync == {}
    assert project.calls() == []

    # Genuine new user input after synchronous suppression resets immediately.
    project.turn('Retry with a new instruction.', 'Retrying.')
    fourth_sync = stop_hook.answer(json.dumps(project.event()), project.root)
    assert fourth_sync['decision'] == 'continue'
    assert _prefilter_record(binding)['count'] == 1
    assert project.calls() == []


# ---------------------------------------------------------------- §4.2 Antigravity ephemeral checker cleanup

def _agy_cleanups(project) -> list[dict]:
    """Read every ``agy conversations clean`` call recorded by the Antigravity stand-in."""
    path = project.state / 'cleanups.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def test_antigravity_checker_cleans_native_session_on_normal_error_cancelled_and_timeout_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Antigravity checker cleans its ephemeral conversation on every exit path and preserves checks/ evidence."""
    from test_antigravity_main_stop_check_681 import Project, verdict

    project = Project(tmp_path.resolve())

    # 1. Normal completion: cleanup runs with --yes <child>, clean env, preserves checks/ and Main.
    project.options({'result': verdict(status='completed', nodes=[])})
    assert project.stop() == {}
    [check] = project.checks()
    child_1 = check['session']['session']
    assert child_1 != project.conversation
    assert check['execution']['outcome'] == 'completed'
    [cleanup_1] = _agy_cleanups(project)
    assert cleanup_1['argv'] == ['conversations', 'clean', '--yes', child_1]
    assert cleanup_1['checker'] is None
    assert not any(name.upper().startswith(('ANTIGRAVITY_', 'GRAPHTRAJ_')) for name in cleanup_1['env'])
    assert 'GRAFTLING_CONNECTION' not in cleanup_1['env']
    assert project.transcript.is_file()

    # 2. Error exit (invalid verdict / model error) + non-zero cleanup exit (best-effort never masks verdict).
    project.turn('Second turn.', 'Done.')
    project.options({'result': 'not-json', 'cleanup_exit': 1})
    assert project.stop() == {}
    cleanups = _agy_cleanups(project)
    assert len(cleanups) == 2
    child_2 = cleanups[-1]['argv'][-1]
    assert child_2 != project.conversation and child_2 != child_1
    assert any(c['session']['session'] == child_2 and c['execution']['outcome'] == 'completed' for c in project.checks())
    assert project.messages()[-1].splitlines()[0] == 'Completion Check · error'

    # 3. Cancelled exit (new user input while checker runs).
    project.turn('Third turn.', 'Done.')
    project.options({'result': verdict(), 'hold': True})
    (project.state / 'started').unlink(missing_ok=True)
    process = project.start()
    deadline = time.monotonic() + 30
    while not (project.state / 'started').exists():
        assert time.monotonic() < deadline
        time.sleep(0.05)
    child_3 = (project.state / 'started').read_text().strip()
    project.user('Interrupting user prompt.')
    assert json.loads(process.stdout.read()) == {}
    assert process.wait(60) == 0
    cleanups = _agy_cleanups(project)
    assert len(cleanups) == 3 and cleanups[-1]['argv'] == ['conversations', 'clean', '--yes', child_3]
    assert any(c['session']['session'] == child_3 and c['execution']['outcome'] == 'cancelled' for c in project.checks())

    # 4. Timeout exit (CHECK_WAIT_SECONDS exceeded).
    project.turn('Fourth turn.', 'Done.')
    project.options({'result': verdict(), 'hold': True})
    (project.state / 'started').unlink(missing_ok=True)
    isolated_environment(monkeypatch, project.bin)
    monkeypatch.setenv('AGY_STANDIN_STATE', str(project.state))
    monkeypatch.setattr(antigravity_finalize, 'CHECK_WAIT_SECONDS', 0.3)
    from graphtraj.runtimes.antigravity import stop_hook

    reply = stop_hook.answer(json.dumps(project.event()), project.root)
    assert 'Completion Check · error' in reply['message']
    assert 'within 0.3 s' in reply['message']
    child_4 = (project.state / 'started').read_text().strip()
    cleanups = _agy_cleanups(project)
    assert len(cleanups) == 4 and cleanups[-1]['argv'] == ['conversations', 'clean', '--yes', child_4]
    assert project.transcript.is_file()


# ---------------------------------------------------------------- §4.2 Claude ephemeral checker cleanup

CLAUDE_FORK_WRITER = r'''
import json, os, sys, time, uuid
from pathlib import Path

root = Path(os.environ['FAKE_CLAUDE_ROOT'])
options = json.loads((root / 'options.json').read_text())
argv = sys.argv[1:]
main = argv[argv.index('--resume') + 1]
model = argv[argv.index('--model') + 1]
_ = sys.stdin.read()
child = str(uuid.uuid4())

# Simulate real Claude Code writing the forked <child>.jsonl and companion dir beside Main's transcript.
project_dir = Path(os.environ['FAKE_CLAUDE_PROJECT_DIR'])
fork_file = project_dir / f'{child}.jsonl'
fork_file.write_text(json.dumps({'type': 'system', 'sessionId': child}) + '\n', encoding='utf-8')
side_dir = project_dir / child
side_dir.mkdir(exist_ok=True)
(side_dir / 'tool-results.json').write_text('{}', encoding='utf-8')
(root / 'last_child').write_text(child, encoding='utf-8')

def send(event):
    print(json.dumps({**event, 'session_id': child}), flush=True)

send({'type': 'system', 'subtype': 'init', 'model': model, 'cwd': os.getcwd()})
(root / 'started').write_text(child, encoding='utf-8')
usage = {'input_tokens': 10, 'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 100,
         'output_tokens': 25, 'output_tokens_details': {'thinking_tokens': 5}}
send({'type': 'assistant', 'message': {'id': 'msg_1', 'model': model, 'role': 'assistant',
                                       'usage': usage, 'content': [{'type': 'text', 'text': 'checking'}]}})
while options.get('wait_for') and not (root / options['wait_for']).exists():
    time.sleep(0.05)
if options.get('exit'):
    sys.exit(int(options['exit']))
text = json.dumps(options.get('result', {
    'status': 'completed', 'conclusion': 'Main may end this turn.',
    'reason': 'All done.', 'nodes': ['236'],
}))
send({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': text, 'num_turns': 1})
'''


def _claude_cleanup_project(tmp_path: Path):
    """Build a Claude finalize test project whose fake CLI writes forked <child>.jsonl beside Main's transcript."""
    from test_claude_main_finalize_655 import Project

    root = tmp_path.resolve()
    project = Project(root)
    claude_dir = root / '.claude-home' / 'projects' / 'proj-test'
    claude_dir.mkdir(parents=True)
    # Relocate Main's transcript into the simulated ~/.claude/projects/<proj>/ directory.
    new_transcript = claude_dir / f'{project.session}.jsonl'
    new_transcript.write_text(project.transcript.read_text(encoding='utf-8'), encoding='utf-8')
    project.transcript.unlink()
    project.transcript = new_transcript
    claude_bin = project.fake / 'claude'
    claude_bin.write_text(f'#!{sys.executable}\n' + CLAUDE_FORK_WRITER, encoding='utf-8')
    claude_bin.chmod(0o755)
    return project, claude_dir


def test_claude_checker_cleans_forked_session_on_normal_error_cancelled_sigterm_and_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Claude checker removes only its forked <child>.jsonl across all exit paths; Main and checks/ stay intact."""
    from test_claude_main_finalize_655 import clean_environment

    project, claude_dir = _claude_cleanup_project(tmp_path)
    main_content = project.transcript.read_text(encoding='utf-8')
    env = clean_environment(
        FAKE_CLAUDE_ROOT=str(project.fake),
        FAKE_CLAUDE_PROJECT_DIR=str(claude_dir),
        CLAUDE_CONFIG_DIR=str(claude_dir.parents[1]),
    )

    # 1. Normal completion
    response = project.stop(env)
    assert 'Completion Check · completed' in response['systemMessage']
    child_1 = (project.fake / 'last_child').read_text(encoding='utf-8').strip()
    assert child_1 != project.session
    assert not (claude_dir / f'{child_1}.jsonl').exists()
    assert not (claude_dir / child_1).exists()
    assert project.transcript.is_file() and project.transcript.read_text(encoding='utf-8') == main_content
    assert any(c['session']['session'] == child_1 and c['execution']['outcome'] == 'completed' for c in project.checks())

    # 2. Error exit (non-zero after init)
    project.turn('Error turn.', 'Done.')
    project.options({'exit': 4})
    error_response = project.stop(env)
    assert error_response['continue'] is False
    child_2 = (project.fake / 'last_child').read_text(encoding='utf-8').strip()
    assert not (claude_dir / f'{child_2}.jsonl').exists()
    assert not (claude_dir / child_2).exists()
    assert project.transcript.is_file()
    assert any(c['session']['session'] == child_2 and c['execution']['outcome'] == 'error' for c in project.checks())

    # 3. Cancelled exit (queued input during check)
    project.turn('Cancel turn.', 'Done.')
    project.options({'wait_for': 'never'})
    (project.fake / 'started').unlink(missing_ok=True)
    process = project.start(env)
    deadline = time.monotonic() + 30
    while not (project.fake / 'started').exists():
        assert time.monotonic() < deadline
        time.sleep(0.05)
    child_3 = (project.fake / 'started').read_text(encoding='utf-8').strip()
    assert (claude_dir / f'{child_3}.jsonl').is_file()
    project.append({'type': 'queue-operation', 'operation': 'enqueue', 'timestamp': 'now'})
    assert json.loads(process.stdout.read()) == {}
    assert process.wait(60) == 0
    assert not (claude_dir / f'{child_3}.jsonl').exists()
    assert not (claude_dir / child_3).exists()
    assert project.transcript.is_file()
    assert any(c['session']['session'] == child_3 and c['execution']['outcome'] == 'cancelled' for c in project.checks())

    # 4. SIGTERM / KeyboardInterrupt exit
    if os.name != 'nt':
        project.turn('Sigterm turn.', 'Done.')
        project.options({'wait_for': 'never'})
        (project.fake / 'started').unlink(missing_ok=True)
        hook_proc = subprocess.Popen(
            [sys.executable, '-m', 'graphtraj.runtimes.claude.stop_hook'],
            cwd=project.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=env,
        )
        hook_proc.stdin.write(json.dumps(project.event()))
        hook_proc.stdin.close()
        deadline = time.monotonic() + 30
        while not (project.fake / 'started').exists():
            assert time.monotonic() < deadline
            time.sleep(0.05)
        child_4 = (project.fake / 'started').read_text(encoding='utf-8').strip()
        time.sleep(0.2)
        hook_proc.send_signal(signal.SIGTERM)
        assert json.loads(hook_proc.stdout.read()) == {}
        assert hook_proc.wait(60) == 0
        assert not (claude_dir / f'{child_4}.jsonl').exists()
        assert not (claude_dir / child_4).exists()
        assert project.transcript.is_file()

    # 5. Timeout exit (CHECK_WAIT_SECONDS exceeded)
    project.turn('Timeout turn.', 'Done.')
    project.options({'wait_for': 'never'})
    (project.fake / 'started').unlink(missing_ok=True)
    isolated_environment(monkeypatch, project.fake)
    monkeypatch.setenv('FAKE_CLAUDE_ROOT', str(project.fake))
    monkeypatch.setenv('FAKE_CLAUDE_PROJECT_DIR', str(claude_dir))
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(claude_dir.parents[1]))
    monkeypatch.setattr(claude_finalize, 'CHECK_WAIT_SECONDS', 0.3)
    from graphtraj.runtimes.claude import stop_hook

    timeout_reply = stop_hook.native_event(project.event())
    assert timeout_reply['continue'] is False
    assert 'within 0.3 s' in timeout_reply['stopReason']
    child_5 = (project.fake / 'last_child').read_text(encoding='utf-8').strip()
    assert not (claude_dir / f'{child_5}.jsonl').exists()
    assert not (claude_dir / child_5).exists()
    assert project.transcript.is_file()


def test_cleanup_helpers_never_delete_main_session_or_path_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cleanup helpers refuse Main's own session id, empty values and path traversal strings."""
    main_id = str(uuid.uuid4())
    main_file = tmp_path / f'{main_id}.jsonl'
    main_file.write_text('main-transcript\n', encoding='utf-8')
    other = tmp_path / 'sibling.jsonl'
    other.write_text('keep\n', encoding='utf-8')

    binding = {'session': main_id}
    context = {'transcript_path': str(main_file)}
    for bad in (None, '', main_id, '../sibling', 'a/b', '..'):
        claude_finalize._cleanup_forked_session(bad, binding, context)

    assert main_file.read_text(encoding='utf-8') == 'main-transcript\n'
    assert other.read_text(encoding='utf-8') == 'keep\n'

    # Antigravity cleanup also refuses Main's session id and empty strings without invoking agy.
    called: list = []
    monkeypatch.setattr(subprocess, 'run', lambda *args, **kwargs: called.append(args))
    antigravity_finalize._cleanup_checker_session('/bin/false', main_id, main_id)
    antigravity_finalize._cleanup_checker_session('/bin/false', '', main_id)
    antigravity_finalize._cleanup_checker_session('/bin/false', None, main_id)
    assert called == []
