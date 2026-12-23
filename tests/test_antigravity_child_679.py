"""Antigravity as a Task-free child Runtime: roles, connections, doctor and ``subagents create``.

Every test runs graftling's antigravity driver against tests/agy_acp_standin.py, put on
PATH as ``agy``; no real Antigravity runs and no quota is used.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable

import pytest

from graftling import AgentsError, Binding, Caller
from graftling.sessions import find_session
from graphtraj.configuration import runtime_connections
from graphtraj.configuration.project_diagnosis import diagnose_project
from graphtraj.configuration.project_roles import ProjectRolesError, parse_inline_role
from graphtraj.interfaces.agents import GraphTrajAgents, swarm_root
from graphtraj.interfaces.gateway import handle_request
from graphtraj.interfaces.local_tool import bind
from test_role_organization import CONFIG

STANDIN = Path(__file__).with_name('agy_acp_standin.py')
MAIN    = Binding(Caller('graphtraj-gateway', None, 'codex-main', 'codex'))


def roles(extra: str = '') -> str:
    """A roles.yml whose ``explorer`` role runs antigravity; ``extra`` adds lines to that role."""
    return ('roles:\n'
            '  explorer:\n'
            '    runtime: antigravity\n'
            '    model: claude-sonnet-5-5-medium\n'
            f'{extra}'
            '  analyst:\n'
            '    runtime: codex\n'
            '    model: analyst-model\n'
            'role_tree:\n'
            '  analyst: {}\n')


def install_agy(folder: Path, state: Path) -> Path:
    """Put a launcher named ``agy`` that runs the stand-in in ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    launcher = folder / 'agy'
    launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{STANDIN}" --state "{state}" "$@"\n',
                        encoding='utf-8')
    launcher.chmod(0o755)
    return launcher


@pytest.fixture
def agy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stand-in agy alone on PATH (beside the system tools); returns its state directory."""
    state = tmp_path / 'agy-state'
    launcher = install_agy(tmp_path / 'bin', state)
    monkeypatch.setenv('PATH', str(launcher.parent) + os.pathsep + '/usr/bin:/bin')
    # A host started inside Antigravity has these; no child may receive one.
    monkeypatch.setenv('ANTIGRAVITY_LS_ADDRESS', '127.0.0.1:1')
    monkeypatch.setenv('ANTIGRAVITY_CSRF_TOKEN', 'secret-csrf')
    monkeypatch.setattr(runtime_connections, 'connections_file', lambda: tmp_path / 'connections.yml')
    return state


def project(tmp_path: Path, role_lines: str = '') -> Path:
    """A Harness Project whose roles include the antigravity ``explorer``."""
    root = tmp_path / 'project'
    (root / '.graphtraj').mkdir(parents=True, exist_ok=True)
    (root / '.graphtraj' / 'config.yml').write_text(CONFIG, encoding='utf-8')
    (root / '.graphtraj' / 'roles.yml').write_text(roles(role_lines), encoding='utf-8')
    return root


def rows(state: Path, name: str) -> list[dict]:
    """The stand-in's records in ``name`` (``calls.jsonl`` or ``requests.jsonl``)."""
    path = state / name
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def until(check: Callable[[], Any], timeout: float = 20.0) -> Any:
    """``check()``'s first truthy value within ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError('timed out')


def ended(agents: GraphTrajAgents, agent: str) -> dict:
    """The child's last result once its execution has ended."""
    return until(lambda: agents.operate('status', {'agent': agent}, MAIN).result.get('last_result')
                 if agents.operate('status', {'agent': agent}, MAIN).result['state'] != 'active' else None)


def test_a_role_runs_an_agy_acp_child_with_its_settings(tmp_path: Path, agy: Path) -> None:
    """create, a second turn (session/load), the role's agy settings and text, env and the Session archive."""
    extra = tmp_path / 'extra'
    extra.mkdir()
    root   = project(tmp_path, f'    instructions: role.md\n'
                               f'    antigravity:\n      sandbox: true\n      mode: plan\n'
                               f'      add_dirs: ["{extra}"]\n')
    (root / 'role.md').write_text('Be brief.\n', encoding='utf-8')
    agents = GraphTrajAgents(root)

    created = agents.operate('create', {'runtime': 'antigravity', 'instruction': 'hello'}, MAIN).result
    agent   = created['agent']
    # ACP has no system prompt: the role text leads the new Session's first prompt.
    first = ended(agents, agent)['last_message']
    assert first.startswith('standin: Be brief.') and first.endswith('\n\nhello')

    agents.operate('send', {'agent': agent, 'message': 'again'}, MAIN)
    until(lambda: len(rows(agy, 'calls.jsonl')) == 2)
    assert until(lambda: (ended(agents, agent)['last_message'] == 'standin: again') or None)

    calls = rows(agy, 'calls.jsonl')
    assert [call['argv'] for call in calls] == [['acp', '--stdio', '--sandbox', '--add-dir', str(extra)]] * 2
    assert all(Path(call['cwd']).resolve() == root.resolve() for call in calls)
    assert not [name for call in calls for name in call['env_names'] if name.upper().startswith('ANTIGRAVITY_')]
    methods = [row['method'] for row in rows(agy, 'requests.jsonl')]
    assert methods.count('session/new') == 1 and methods.count('session/load') == 1
    modes  = [row['params']['modeId'] for row in rows(agy, 'requests.jsonl') if row['method'] == 'session/set_mode']
    models = [row['params']['modelId'] for row in rows(agy, 'requests.jsonl')
              if row['method'] == 'session/set_model']
    assert set(modes) == {'plan'} and set(models) == {'claude-sonnet-5-5-medium'}

    # The child's Session v5 archive in the project's data root, read here directly and with session_read.
    status = agents.operate('status', {'agent': agent}, MAIN).result
    store  = find_session(swarm_root(root), status['session'])
    assert store.header['native']['runtime'] == 'antigravity'
    assert store.header['extra_fields']['graphtraj'] == {'version': 1, 'projectId': str(root), 'agentId': agent,
                                                         'taskIds': []}
    usage = [event['data']['usage'] for event in store.events()
             if event['type'] == 'assistant/message' and event['data'].get('usage')]
    assert len(usage) == 2 and {'inputTokens', 'outputTokens', 'cacheReadTokens', 'totalTokens'} <= set(usage[0])
    read = agents.operate('session_read', {'agent': agent, 'start': 0}, MAIN).result
    assert [event['text'] for event in read['events']][1:] == [first, 'again', 'standin: again']

    assert agents.operate('retire', {'agent': agent}, MAIN).result['retired'] is True
    assert agents.operate('status', {'agent': agent}, MAIN).result['retired_at']
    with pytest.raises(AgentsError) as refused:
        agents.operate('send', {'agent': agent, 'message': 'late'}, MAIN)
    assert refused.value.code == 'retired'
    all_calls = rows(agy, 'calls.jsonl')
    assert len([call for call in all_calls if call['argv'][:1] == ['acp']]) == 2
    assert any(call['argv'] == ['conversations', 'clean', '--yes', status['session']] for call in all_calls)


@pytest.mark.parametrize(('tool', 'expected'), [('subagents', 'create'), ('tasks', 'task-delivery')])
def test_the_child_calls_its_graphtraj_tools_after_the_parent_allows(
    tmp_path: Path,
    agy: Path,
    tool: str,
    expected: str,
) -> None:
    """The child has subagents and tasks on its own graphtraj server; agy asks before each call."""
    agents = GraphTrajAgents(project(tmp_path))
    call   = f'MCP call graphtraj {tool} {{"action": "discover"}}'
    agent  = agents.operate('create', {'runtime': 'antigravity', 'instruction': call}, MAIN).result['agent']

    request = until(lambda: (agents.operate('requests', {'agent': agent}, MAIN).result['requests'] or [None])[0])
    assert request['params']['toolCall']['name'] == f'mcp_graphtraj_{tool}'
    agents.operate('reply', {'agent': agent, 'request': request, 'response': {'optionId': 'allow'}}, MAIN)

    discovered = json.loads(ended(agents, agent)['last_message'])
    assert 'error' not in discovered and expected in json.dumps(discovered), discovered


def test_interrupt_cancels_the_running_turn(tmp_path: Path, agy: Path) -> None:
    """interrupt sends session/cancel and the execution ends interrupted."""
    agents = GraphTrajAgents(project(tmp_path))
    agent  = agents.operate('create', {'runtime': 'antigravity', 'instruction': 'Count from 1'}, MAIN).result['agent']
    until(lambda: any(row['method'] == 'session/prompt' for row in rows(agy, 'requests.jsonl')))
    agents.operate('interrupt', {'agent': agent}, MAIN)
    assert ended(agents, agent)['outcome'] == 'interrupted'
    assert any(row['method'] == 'session/cancel' for row in rows(agy, 'requests.jsonl'))


@pytest.mark.parametrize(('lines', 'expected'), [
    ('    base_url: https://example.invalid/v1\n', 'base_url'),
    ('    allow_runtime_swarm: true\n', 'allow_runtime_swarm'),
    ('    worktree_access: read\n', 'worktree_access: read'),
    ('    antigravity:\n      sandbox: "yes"\n', 'sandbox must be true or false'),
    ('    antigravity:\n      model: other\n', 'antigravity.model'),
])
def test_settings_agy_cannot_apply_are_refused_at_create_and_by_doctor(
    tmp_path: Path,
    agy: Path,
    lines: str,
    expected: str,
) -> None:
    """No Agent is created and no agy starts; doctor reports the same refusal."""
    root = project(tmp_path, lines)
    (root / 'role.md').write_text('Be brief.', encoding='utf-8')
    with pytest.raises(AgentsError) as refused:
        GraphTrajAgents(root).operate('create', {'runtime': 'antigravity', 'instruction': 'x'}, MAIN)
    assert refused.value.code == 'invalid-config' and expected in refused.value.message
    assert not rows(agy, 'calls.jsonl')
    assert any(item.startswith('explorer: ') and expected in item
               for item in diagnose_project(root).role_diagnostics)


def test_doctor_reports_a_missing_agy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without agy on PATH doctor names it; a valid project with agy reports nothing."""
    root = project(tmp_path)
    monkeypatch.setenv('PATH', '/usr/bin:/bin')
    assert [item for item in diagnose_project(root).role_diagnostics if 'agy was not found' in item]
    install_agy(tmp_path / 'bin', tmp_path / 'agy-state')
    monkeypatch.setenv('PATH', str(tmp_path / 'bin') + os.pathsep + '/usr/bin:/bin')
    assert diagnose_project(root).role_diagnostics == ()


def test_inline_roles_take_antigravity_but_not_its_executable() -> None:
    """A model-written inline role may choose agy settings but never the executable."""
    _, preset = parse_inline_role({'helper': {'runtime': 'antigravity', 'model': 'm',
                                              'antigravity': {'sandbox': True}}})
    assert (preset.runtime, preset.antigravity) == ('antigravity', {'sandbox': True})
    with pytest.raises(ProjectRolesError):
        parse_inline_role({'helper': {'runtime': 'antigravity', 'model': 'm',
                                      'antigravity': {'executable': '/bin/sh'}}})


def execute(feature: str, **arguments: Any) -> dict:
    """One ``tasks`` feature request as the MCP hosts send it."""
    return {'action': 'execute', 'feature': feature, 'arguments': arguments}


def test_connections_save_discover_and_run_an_antigravity_model(tmp_path: Path, agy: Path) -> None:
    """An antigravity entry is saved, its models come from agy, and a role naming it runs that model."""
    root    = project(tmp_path)
    catalog = {'version': 1, 'runtimes': {'agy': {'runtime': 'antigravity', 'providers': {'google': {
        'models': {'neon': {'id': 'gemini-4-neon-low', 'source': 'native', 'supported_efforts': ['low']}}}}}}}
    refused = json.loads(json.dumps(catalog))
    refused['runtimes']['agy']['providers']['google']['api_key_env'] = 'GEMINI_KEY'
    with pytest.raises(ValueError, match='its own login'):
        handle_request(execute('runtime_connections', action='preview', catalog=refused), cwd=root)

    revision = handle_request(execute('runtime_connections', action='read'), cwd=root).document['revision']
    # Saved through the public operation with an accepting reviewer, as the desktop does.
    saved = bind(root, recovery_reviewer=lambda proposal: {'decision': 'accept'})(
        execute('runtime_connections', action='save', catalog=catalog, expected_revision=revision)).document
    assert saved['applied'] is True

    found = handle_request(execute('runtime_connections', action='discover', runtime='agy', provider='google'),
                           cwd=root).document['discovery']
    assert found['status'] == 'available'
    assert 'gemini-4-neon-low' in [model['id'] for model in found['models']]

    (root / '.graphtraj' / 'roles.yml').write_text(
        roles().replace('    runtime: antigravity\n    model: claude-sonnet-5-5-medium\n',
                        '    connection: agy/google/neon\n'), encoding='utf-8')
    agents = GraphTrajAgents(root)
    listed = agents.operate('models', {'runtime': 'antigravity'}, MAIN).result
    assert [(model['id'], model['configuration']) for model in listed['models']] == [('gemini-4-neon-low',
                                                                                      'explorer')]
    agent = agents.operate('create', {'runtime': 'antigravity', 'instruction': 'hi'}, MAIN).result['agent']
    assert ended(agents, agent)['last_message'].endswith('\n\nhi')
    assert [row['params']['modelId'] for row in rows(agy, 'requests.jsonl')
            if row['method'] == 'session/set_model'] == ['gemini-4-neon-low']
