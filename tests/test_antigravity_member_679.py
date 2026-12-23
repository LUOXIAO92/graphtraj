"""Antigravity Task members through Runner: launch, the member's own tasks tool, resume and interrupt.

The member runs graftling's ``agy acp`` execution against tests/agy_acp_standin.py,
the only ``agy`` on PATH; no real Antigravity runs and no quota is used.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import time
from typing import Any, Callable

import pytest
import yaml

from test_antigravity_child_679 import install_agy, rows
from test_managed_sessions import ManagedProject, managed_project, observe  # noqa: F401

ROLE = {'runtime': 'antigravity', 'model': 'claude-sonnet-5-5-medium', 'reports': ['probe.md']}


def document(instruction: str, role: str = 'managed-probe') -> dict:
    """Launch Task 113's member with an inline antigravity role."""
    return {'tasks': [{'task_id': '113', 'task_name': 'managed-probe', 'role': {role: dict(ROLE)},
                       'instruction': instruction}]}


def tasks_call(feature: str, **arguments: Any) -> str:
    """The stand-in prompt that makes the member call its own ``tasks`` feature."""
    return 'MCP call graphtraj tasks ' + json.dumps({'action': 'execute', 'feature': feature,
                                                     'arguments': arguments})


def without_agy(entry: str) -> bool:
    """Whether PATH entry ``entry`` surely holds no ``agy``; an entry that cannot be checked is dropped."""
    try:
        return not (Path(entry) / 'agy').exists()
    except OSError:
        return False


@pytest.fixture
def agy_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put the stand-in first on PATH and drop every other directory that may hold an ``agy``."""
    state    = tmp_path / 'agy-state'
    launcher = install_agy(tmp_path / 'agy-bin', state)
    kept     = [entry for entry in os.environ.get('PATH', '').split(os.pathsep) if entry and without_agy(entry)]
    monkeypatch.setenv('PATH', os.pathsep.join([str(launcher.parent), *kept]))
    return state


def allowed(call: Callable[..., dict], alias: str, tool: str) -> dict:
    """Wait for agy's permission request for ``tool`` and allow it, as the direct parent."""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        pending = call('requests', [alias])['requests']
        if pending:
            request, = pending
            assert request['params']['toolCall']['name'] == tool, request
            call('reply', [alias, request, {'optionId': 'allow'}])
            return request
        time.sleep(0.1)
    raise AssertionError(f'{alias} asked nothing')


def desktop_activity(root: Path, alias: str) -> list[dict]:
    """The member's events as the desktop reads them, through the same public operation."""
    from graphtraj.interfaces.local_tool import bind

    result = bind(root, desktop_observer=True)({'action': 'execute', 'feature': 'desktop_activity',
                                                'arguments': {'task_id': '113', 'alias': alias}})
    assert not result.failed, result.document
    return result.document['events']


def last_message(root: Path, alias: str) -> str:
    """The member execution's last agent message, from its terminal record."""
    from graphtraj.execution.runner_status import read_alias_mapping

    _, directory = read_alias_mapping(root / '.graphtraj/runner', alias)
    return yaml.safe_load((directory / 'execution.yml').read_text())['last_agent_message']


def test_a_member_submits_its_report_and_result_through_its_own_tasks_tool(
    agy_state: Path,
    managed_project: ManagedProject,
) -> None:
    """launch, submit_report after the parent allows, then a resumed turn submits the result."""
    from graphtraj.execution.runner_status import read_alias_mapping

    root, cause, call, _ = managed_project
    member = call('launch', document(tasks_call('submit_report', name='probe.md', text='Probe report.\n')),
                  timeout=30)['tasks'][0]
    alias  = member['alias']
    allowed(call, alias, 'mcp_graphtraj_tasks')
    first = observe(call, alias, 'idle', 'completed', timeout=30)
    # agy's answer is the tool's text: GraphTraj's MCP entry answers in YAML.
    reported = yaml.safe_load(last_message(root, alias))
    assert reported['alias'] == alias and Path(reported['report']).read_text() == 'Probe report.\n'

    # The stand-in agy (the only agy started) ran the member's MCP server, whose calls the hosted CLI served.
    call_log = rows(agy_state, 'calls.jsonl')
    assert all(row['argv'][:2] == ['acp', '--stdio'] for row in call_log)
    assert not [name for row in call_log for name in row['env_names'] if name.upper().startswith('ANTIGRAVITY_')]

    mapping, _ = read_alias_mapping(root / '.graphtraj/runner', alias)
    worktree = Path(mapping['worktree_path'])
    commit   = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=worktree, capture_output=True, text=True,
                              check=True).stdout.strip()
    tracked  = subprocess.run(['git', 'ls-files'], cwd=worktree, capture_output=True, text=True,
                              check=True).stdout.split()[0]
    call('send', [alias, tasks_call('submit_result', commit=commit, result_refs=[tracked],
                                    completion='Probe complete.', unresolved=[]), [cause]], timeout=30)
    allowed(call, alias, 'mcp_graphtraj_tasks')
    second = observe(call, alias, 'idle', 'completed', timeout=30)
    assert second['session'] == first['session'] == member['session']
    assert second['execution_id'] != first['execution_id']
    submitted = yaml.safe_load(last_message(root, alias))
    assert 'error' not in submitted and submitted.get('candidate') == commit, submitted
    # The second execution resumed the same agy Session.
    methods = [row['method'] for row in rows(agy_state, 'requests.jsonl')]
    assert methods.count('session/new') == 1 and methods.count('session/load') == 1

    # The desktop's Activity and Usage read the member's archived turns.
    activity = desktop_activity(root, alias)
    assert [event['name'] for event in activity if event['kind'] == 'tool' and event['phase'] == 'call'] == [
        'mcp_graphtraj_tasks', 'mcp_graphtraj_tasks']
    usage = [event['usage'] for event in activity if event['kind'] == 'usage']
    assert len(usage) == 2 and all(fact['runtime'] == 'antigravity' and fact['agent'] == alias for fact in usage)
    assert all(fact['tokens']['input'] == fact['tokens']['input_uncached'] + fact['tokens']['cache_read']
               + fact['tokens']['cache_write'] for fact in usage)


def test_a_reports_only_resume_submits_the_report_in_agys_asking_mode(
    agy_state: Path,
    managed_project: ManagedProject,
) -> None:
    """A reports-only send resumes the member in agy's ``default`` mode, which asks before each edit and command."""
    root, _, call, _ = managed_project
    alias = call('launch', document('hello'), timeout=30)['tasks'][0]['alias']
    observe(call, alias, 'idle', 'completed', timeout=30)

    message = tasks_call('submit_report', name='probe.md', text='Reports-only report.\n')
    call('subagents', ['send', {'agent': alias, 'message': message, 'reports_only': True}, 'main-a'], timeout=30)
    allowed(call, alias, 'mcp_graphtraj_tasks')
    observe(call, alias, 'idle', 'completed', timeout=30)
    reported = yaml.safe_load(last_message(root, alias))
    assert Path(reported['report']).read_text() == 'Reports-only report.\n'
    modes = [row['params']['modeId'] for row in rows(agy_state, 'requests.jsonl')
             if row['method'] == 'session/set_mode']
    assert modes == ['default']


def test_interrupt_cancels_the_members_turn_and_its_session_continues(
    agy_state: Path,
    managed_project: ManagedProject,
) -> None:
    """Runner's interrupt sends session/cancel; a later send resumes the same Session."""
    _, cause, call, _ = managed_project
    alias = call('launch', document('Count from 1'), timeout=30)['tasks'][0]['alias']
    running = observe(call, alias, 'running', timeout=30)
    # The ordinary interrupt, after which the same direct parent may continue the member.
    interrupted = call('subagents', ['interrupt', {'agent': alias}, 'main-a'])['result']
    assert interrupted['interrupt_status'] == 'interrupted'
    ended = observe(call, alias, 'idle', 'interrupted', timeout=30)
    assert ended['execution_id'] == running['execution_id']
    assert any(row['method'] == 'session/cancel' for row in rows(agy_state, 'requests.jsonl'))

    call('send', [alias, 'continue', [cause]], timeout=30)
    continued = observe(call, alias, 'idle', 'completed', timeout=30)
    assert continued['session'] == running['session']

    # Retiring the idle member keeps its Session and refuses further input.
    assert call('subagents', ['retire', {'agent': alias}, 'main-a'])['result']['retire_status'] == 'retired'
    refused = call('send', [alias, 'late', [cause]], returncode=1)
    assert refused['error']['code'], refused
    all_calls = rows(agy_state, 'calls.jsonl')
    assert len([entry for entry in all_calls if entry['argv'][:1] == ['acp']]) == 2
    assert any(entry['argv'] == ['conversations', 'clean', '--yes', continued['session']] for entry in all_calls)
