"""Antigravity Main PreToolUse force_ask human approval, snapshot binding and single Worldline scan."""
from __future__ import annotations

import hashlib
from io import TextIOBase
import json
from pathlib import Path
from uuid import uuid4

import pytest
import yaml

from graftling import AgentsError, AgentsResult
from graphtraj.configuration import runtime_connections
from graphtraj.configuration.project_configuration import runner_directory
from graphtraj.execution import approved_recovery, runner_status
from graphtraj.execution.main_continuity import (
    claim_main, current_main, pending_notices, queue_notice,
)
from graphtraj.execution.runner_models import RunnerError
from graphtraj.graph.delivery_worldline import read_worldline
from graphtraj.interfaces.agents import GraphTrajAgents, swarm_root
from graphtraj.runtimes.antigravity.host import configuration_material, main_host_calls
from graphtraj.runtimes.claude.mcp import serve as serve_claude_mcp
from graphtraj.teams import team_replacement
from conftest import HeldInput
from test_antigravity_main_host_658 import CODEX, execute
from test_approved_recovery import target  # noqa: F401 - pytest fixture
from test_role_organization import CONFIG, ROLES
from test_task_integration import accepted_task  # noqa: F401 - pytest fixture


def _init_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Create a minimal GraphTraj project and isolated user connections path."""
    project = tmp_path / 'project'
    (project / '.graphtraj').mkdir(parents=True)
    (project / '.graphtraj' / 'config.yml').write_text(CONFIG, encoding='utf-8')
    (project / '.graphtraj' / 'roles.yml').write_text(ROLES, encoding='utf-8')
    connections = tmp_path / 'home' / '.graphtraj' / 'connections.yml'
    monkeypatch.setattr(runtime_connections, 'connections_file', lambda: connections)
    return project.resolve(), connections


def _as_request(project: Path, feature: str, arguments: dict, form: str, filename: str = 'args.json') -> tuple[dict, Path | None]:
    """Return either an inline execute request or one backed by ``arguments_file``."""
    if form == 'inline':
        return execute(feature, **arguments), None
    path = project / filename
    path.write_text(json.dumps(arguments), encoding='utf-8')
    return {'action': 'execute', 'feature': feature, 'arguments_file': filename}, path


def _prepare(calls: object, conversation: str, cwd: Path, tool: str, request: dict) -> dict:
    """Send one authenticated ``PreToolUse`` prepare document."""
    return calls.context({
        'operation': 'prepare', 'tool': tool, 'session': conversation,
        'cwd': str(cwd), 'agent': None, 'request': request,
    })


def _setup_team_member_aliases(root: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str, str]:
    """Return ``(root_alias, child_alias, cause_id)`` from an ``accepted_task`` project with idle sessions."""
    runner = runner_directory(root)
    state  = root / '.graphtraj' / 'state'
    mappings = [yaml.safe_load(path.read_text()) for path in (runner / 'sessions').glob('*/mapping.yml')]
    root_mapping  = next(item for item in mappings if item['task_id'] == '83' and item['parent'] is None)
    child_mapping = next(item for item in mappings if item['task_id'] == '83' and item['parent'] == root_mapping['alias'])
    for item in (root_mapping, child_mapping):
        session_dir = runner / 'sessions' / item['alias']
        (session_dir / 'execution.yml').write_text('outcome: completed\n', encoding='utf-8')
    monkeypatch.setattr(runner_status, 'session_operation', lambda *a, **k: {'activity': 'idle'})
    cause = read_worldline(state, root)[-1]['event_id']
    return root_mapping['alias'], child_mapping['alias'], cause


def _assert_zero_prepare_side_effects(runner: Path, conversation: str, before_main: dict | None, notice_id_count: int) -> None:
    """Verify ``prepare`` neither claimed ``main_continuity`` nor consumed ``main_notices``."""
    assert current_main(runner) == before_main
    if before_main is not None:
        pending, _ = pending_notices(runner, before_main['runtime'], before_main['session'])
        assert len(pending) == notice_id_count
    ag_pending, _ = pending_notices(runner, 'antigravity', conversation)
    assert ag_pending == []


def test_configuration_material_sets_pretooluse_timeout_60(tmp_path: Path) -> None:
    """Antigravity plugin ``hooks.json`` sets the ``PreToolUse`` handler timeout to 60 seconds."""
    project  = tmp_path / 'project'
    project.mkdir()
    material = configuration_material(project, sidecar=False)
    hooks    = material[str(project.resolve() / '.agents' / 'plugins' / 'graphtraj' / 'hooks.json')]['graphtraj']
    assert hooks['PreToolUse'][0]['hooks'][0]['timeout'] == 60


def test_claude_mcp_serve_supports_optional_custom_reviewer_without_elicitation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Injecting ``reviewer`` into ``claude.mcp.serve`` bypasses MCP elicitation; default keeps it."""
    project, _ = _init_project(tmp_path, monkeypatch)
    roles      = project / '.graphtraj' / 'roles.yml'
    observed   = []
    reviewed   = []
    request    = execute('role_organization', change={'set_presets': {'reviewer': {'runtime': 'codex', 'model': 'm'}}})
    source     = HeldInput([json.dumps(message) + '\n' for message in [
        {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'capabilities': {}}},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'tasks', 'arguments': request}},
    ]], lambda: any(message.get('id') == 2 for message in observed))

    class Sink(TextIOBase):
        def write(self, text: str) -> int:
            observed.append(json.loads(text))
            return len(text)

    def custom_reviewer(proposal: dict, feature: object) -> dict:
        reviewed.append((feature, 'reviewer' in proposal['after']['roles']))
        return {'decision': 'accept'}

    def native_call(arguments: dict, tool: str = 'subagents') -> AgentsResult:
        from graphtraj.interfaces.gateway import handle_request

        return handle_request(arguments, cwd=project)

    serve_claude_mcp(source, Sink(), project, native_call=native_call, reviewer=custom_reviewer)
    assert [msg for msg in observed if msg.get('method') == 'elicitation/create'] == []
    assert reviewed == [('role_organization', True)]
    result = next(msg for msg in observed if msg.get('id') == 2)['result']
    assert not result['isError'], result
    assert 'reviewer' in yaml.safe_load(roles.read_text())['roles']


@pytest.mark.parametrize('form', ['inline', 'file'])
def test_role_organization_pretooluse_force_ask_and_exempt_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str,
) -> None:
    """``role_organization`` with diff uses ``force_ask`` with zero side effects; read/no-diff skip review."""
    project, _ = _init_project(tmp_path, monkeypatch)
    runner     = runner_directory(project)
    claim_main(runner, CODEX, 'codex:SessionStart:startup')
    queue_notice(runner, CODEX, {'alias': 'worker@w1', 'event': 'completed', 'message': 'stay queued'})
    before_main = current_main(runner)

    calls        = main_host_calls(project, project, GraphTrajAgents(project, project), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    # Reviewed: real change under zh locale BEFORE any control call — verify prepare has zero side effects.
    monkeypatch.setenv('LANG', 'zh_CN.UTF-8')
    roles_path = project / '.graphtraj' / 'roles.yml'
    before     = roles_path.read_bytes()
    req, _     = _as_request(project, 'role_organization',
                             {'change': {'set_presets': {'reviewer': {'runtime': 'codex', 'model': 'm1'}}}},
                             form, 'role-change.json')
    pending_before = len(pending_notices(runner, 'codex', CODEX['session'])[0])
    assert pending_before == 1

    prep = _prepare(calls, conversation, project, 'tasks', req)
    assert prep['prepared'] is True and prep['decision'] == 'force_ask'
    assert 'GraphTraj 审查' in prep['reason'] and 'reviewer' in prep['reason']
    assert roles_path.read_bytes() == before
    _assert_zero_prepare_side_effects(runner, conversation, before_main, pending_before)

    # Allow -> tools/call succeeds, claims Main, delivers the queued notice, and writes durably.
    res = calls.call(req, 'tasks')
    assert not res.failed and res.document['applied'] is True
    assert 'reviewer' in yaml.safe_load(roles_path.read_text())['roles']
    assert current_main(runner)['session'] == conversation
    assert [notice['event']['alias'] for notice in res.document['main_notices']] == ['worker@w1']

    # Exempt: read-only preview (no change) and no-diff change skip force_ask and execute normally.
    read_req, _ = _as_request(project, 'role_organization', {}, form, 'role-read.json')
    assert _prepare(calls, conversation, project, 'tasks', read_req) == {'prepared': True}
    read_res = calls.call(read_req, 'tasks')
    assert not read_res.failed, read_res.document

    roles_doc  = yaml.safe_load(roles_path.read_text())
    first_role = next(iter(roles_doc['roles']))
    noop_req, _ = _as_request(project, 'role_organization',
                              {'change': {'set_presets': {first_role: roles_doc['roles'][first_role]}}},
                              form, 'role-noop.json')
    assert _prepare(calls, conversation, project, 'tasks', noop_req) == {'prepared': True}
    noop_res = calls.call(noop_req, 'tasks')
    assert not noop_res.failed and noop_res.document['applied'] is False


@pytest.mark.parametrize('form', ['inline', 'file'])
def test_runtime_connections_pretooluse_force_ask_and_exempt_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str,
) -> None:
    """``runtime_connections`` save with diff uses ``force_ask``; read/preview/no-diff skip review."""
    project, path = _init_project(tmp_path, monkeypatch)
    calls         = main_host_calls(project, project, GraphTrajAgents(project, project), None)
    conversation  = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    empty_rev = hashlib.sha256(b'').hexdigest()
    empty_cat = {'version': 1, 'runtimes': {}}
    catalog   = {'version': 1, 'runtimes': {'configured': {'runtime': 'claude', 'providers': {'anthropic': {
        'models': {'chosen': {'id': 'claude-opus-5-5', 'source': 'manual'}}}}}}}

    # Exempt: read, preview, save with no diff.
    for suffix, args in (
        ('read', {'action': 'read'}),
        ('preview', {'action': 'preview', 'catalog': catalog}),
        ('noop', {'action': 'save', 'catalog': empty_cat, 'expected_revision': empty_rev}),
    ):
        req, _ = _as_request(project, 'runtime_connections', args, form, f'conn-{suffix}.json')
        assert _prepare(calls, conversation, project, 'tasks', req) == {'prepared': True}
        res = calls.call(req, 'tasks')
        assert not res.failed, res.document
    assert not path.exists()

    # Reviewed: save with actual diff.
    save_req, _ = _as_request(project, 'runtime_connections',
                              {'action': 'save', 'catalog': catalog, 'expected_revision': empty_rev},
                              form, 'conn-save.json')
    prep = _prepare(calls, conversation, project, 'tasks', save_req)
    assert prep['prepared'] is True and prep['decision'] == 'force_ask'
    assert str(path) in prep['reason']
    assert not path.exists()

    res = calls.call(save_req, 'tasks')
    assert not res.failed and res.document['applied'] is True
    assert path.exists()


@pytest.mark.parametrize('form', ['inline', 'file'])
def test_approved_recovery_pretooluse_force_ask_exempt_and_single_worldline_scan(
    target: tuple, monkeypatch: pytest.MonkeyPatch, form: str,
) -> None:
    """``approved_recovery`` with positive minutes uses ``force_ask``; 0 min / retry / idempotent skip; 1 Worldline scan."""
    root, task, mapping, arguments = target
    calls        = main_host_calls(root, root, GraphTrajAgents(root, root), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})
    monkeypatch.setattr(approved_recovery, '_send_session_locked',
                        lambda alias, *a, **k: {'alias': alias, 'send_status': 'sent'})

    # Count read_worldline calls inside approved_recovery.
    real_read = approved_recovery.read_worldline
    reads     = []

    def counting_read(*args: object, **kwargs: object) -> list[dict]:
        reads.append(args)
        return real_read(*args, **kwargs)

    monkeypatch.setattr(approved_recovery, 'read_worldline', counting_read)

    # Exempt: additional_minutes == 0 skips force_ask and applies with <= 1 Worldline read.
    zero_args = {**arguments, 'additional_minutes': 0, 'resume': False}
    zero_req, _ = _as_request(root, 'approved_recovery', zero_args, form, 'rec-zero.json')
    reads.clear()
    assert _prepare(calls, conversation, root, 'tasks', zero_req) == {'prepared': True}
    assert len(reads) == 1
    reads.clear()
    zero_res = calls.call(zero_req, 'tasks')
    assert not zero_res.failed and zero_res.document['recovery_status'] == 'applied'
    assert len(reads) == 1

    # Reviewed: additional_minutes > 0 returns force_ask with zero disk writes and 1 Worldline read.
    budget_file   = task / 'execution-budget.yml'
    before_budget = budget_file.read_bytes()
    add_args      = {**arguments, 'additional_minutes': 9, 'resume': False}
    add_req, _    = _as_request(root, 'approved_recovery', add_args, form, 'rec-add.json')
    reads.clear()
    prep = _prepare(calls, conversation, root, 'tasks', add_req)
    assert prep['prepared'] is True and prep['decision'] == 'force_ask'
    assert mapping['alias'] in prep['reason'] and '9' in prep['reason']
    assert budget_file.read_bytes() == before_budget
    assert len(reads) == 1

    reads.clear()
    add_res = calls.call(add_req, 'tasks')
    assert not add_res.failed and add_res.document['recovery_status'] == 'applied'
    assert budget_file.read_bytes() != before_budget
    assert len(reads) == 1

    # Exempt: idempotent repeat of the already-applied recovery skips force_ask.
    assert _prepare(calls, conversation, root, 'tasks', add_req) == {'prepared': True}
    again = calls.call(add_req, 'tasks')
    assert not again.failed and again.document['recovery_event_id'] == add_res.document['recovery_event_id']

    # Exempt: retry_event_id skips force_ask.
    retry_req, _ = _as_request(root, 'approved_recovery',
                               {'alias': mapping['alias'], 'retry_event_id': add_res.document['recovery_event_id']},
                               form, 'rec-retry.json')
    assert _prepare(calls, conversation, root, 'tasks', retry_req) == {'prepared': True}
    retry_res = calls.call(retry_req, 'tasks')
    assert not retry_res.failed, retry_res.document

    # Also confirm resume=True apply+resume, idempotent repeat and retry_event_id each scan Worldline once.
    resume_args = {**arguments, 'additional_minutes': 3, 'resume': True}
    resume_req, _ = _as_request(root, 'approved_recovery', resume_args, form, 'rec-resume.json')
    assert _prepare(calls, conversation, root, 'tasks', resume_req)['decision'] == 'force_ask'
    reads.clear()
    resume_res = calls.call(resume_req, 'tasks')
    assert not resume_res.failed and resume_res.document['recovery_status'] == 'resumed'
    assert len(reads) == 1

    # Idempotent repeat with resume=True skips force_ask and scans Worldline once.
    assert _prepare(calls, conversation, root, 'tasks', resume_req) == {'prepared': True}
    reads.clear()
    repeat_res = calls.call(resume_req, 'tasks')
    assert not repeat_res.failed and repeat_res.document['recovery_event_id'] == resume_res.document['recovery_event_id']
    assert len(reads) == 1

    # retry_event_id on a resume=True applied recovery skips force_ask and scans Worldline once.
    retry_resume_req, _ = _as_request(root, 'approved_recovery',
                                      {'alias': mapping['alias'],
                                       'retry_event_id': resume_res.document['recovery_event_id']},
                                      form, 'rec-retry-resume.json')
    assert _prepare(calls, conversation, root, 'tasks', retry_resume_req) == {'prepared': True}
    reads.clear()
    retry_resume_res = calls.call(retry_resume_req, 'tasks')
    assert not retry_resume_res.failed and retry_resume_res.document['recovery_status'] == 'resumed'
    assert len(reads) == 1


@pytest.mark.parametrize('form', ['inline', 'file'])
def test_subagents_retire_pretooluse_force_ask_and_direct_owner_exempt(
    accepted_task: tuple, monkeypatch: pytest.MonkeyPatch, form: str,
) -> None:
    """Cross-level ``subagents retire`` uses ``force_ask``; direct-owner root and core Agents skip review."""
    root, _, _, _ = accepted_task
    root_alias, child_alias, _ = _setup_team_member_aliases(root, monkeypatch)
    runner = runner_directory(root)
    calls  = main_host_calls(root, root, GraphTrajAgents(root, root), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    # Extraneous 'action' inside subagents retire arguments must not trigger a spurious force_ask.
    bad_retire_req = execute('retire', agent=child_alias, action='retire')
    assert _prepare(calls, conversation, root, 'subagents', bad_retire_req) == {'prepared': True}
    calls.context({'operation': 'end', 'tool': 'subagents', 'session': conversation, 'request': bad_retire_req})

    # Cross-level child (parent == root_alias != None): requires force_ask.
    child_req, _ = _as_request(root, 'retire', {'agent': child_alias}, form, 'retire-child.json')
    child_dir    = runner / 'sessions' / child_alias
    prep         = _prepare(calls, conversation, root, 'subagents', child_req)
    assert prep['prepared'] is True and prep['decision'] == 'force_ask'
    assert child_alias in prep['reason'] and root_alias in prep['reason']
    assert (child_dir / 'mapping.yml').is_file()  # Zero write during prepare.

    res = calls.call(child_req, 'subagents')
    assert not res.failed, res.document
    assert not (child_dir / 'mapping.yml').exists()

    # Direct-owner root (parent is None): skips force_ask and executes directly.
    root_req, _ = _as_request(root, 'retire', {'agent': root_alias}, form, 'retire-root.json')
    assert _prepare(calls, conversation, root, 'subagents', root_req) == {'prepared': True}
    root_res = calls.call(root_req, 'subagents')
    assert not root_res.failed, root_res.document


def test_subagents_retire_by_task_member_core_agent_reference_uses_force_ask(
    accepted_task: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retiring a cross-level Task member via its ``agent-*`` core reference still triggers ``force_ask``."""
    root, _, _, _ = accepted_task
    _, child_alias, _ = _setup_team_member_aliases(root, monkeypatch)
    runner = runner_directory(root)
    child_mapping = yaml.safe_load((runner / 'sessions' / child_alias / 'mapping.yml').read_text())
    agent_ref     = child_mapping.get('agent')
    if not agent_ref:
        # Register a synthetic task-host core record mirroring what the Worker writes.
        from graphtraj.execution.task_agents import TASK_HOST

        agent_ref = 'agent-taskmember01'
        agents_dir = swarm_root(root) / 'control' / 'agents'
        agents_dir.mkdir(parents=True, exist_ok=True)
        (agents_dir / f'{agent_ref}.json').write_text(json.dumps({
            'agent': agent_ref, 'host': TASK_HOST, 'parent': None,
            'settings': {'alias': child_alias}, 'executions': [],
        }), encoding='utf-8')
    calls        = main_host_calls(root, root, GraphTrajAgents(root, root), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    req  = execute('retire', agent=agent_ref)
    prep = _prepare(calls, conversation, root, 'subagents', req)
    assert prep['prepared'] is True and prep['decision'] == 'force_ask'
    assert child_alias in prep['reason']

    res = calls.call(req, 'subagents')
    assert not res.failed, res.document


@pytest.mark.parametrize('form', ['inline', 'file'])
def test_tasks_replace_pretooluse_force_ask_and_direct_owner_exempt(
    accepted_task: tuple, monkeypatch: pytest.MonkeyPatch, form: str,
) -> None:
    """Cross-level ``tasks replace`` uses ``force_ask``; direct-owner root replacement skips review."""
    root, _, _, _ = accepted_task
    root_alias, child_alias, cause = _setup_team_member_aliases(root, monkeypatch)
    runner = runner_directory(root)
    calls  = main_host_calls(root, root, GraphTrajAgents(root, root), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    # Stub _run_agent so replacement tests focus on review & retirement without launching a real Runtime.
    launched = []
    monkeypatch.setattr(team_replacement, '_run_agent',
                        lambda *a, **k: launched.append(k.get('replaces_alias')) or (f'replacement-{len(launched)}', None))

    # Extraneous 'action' inside subagents retire arguments must not trigger a spurious force_ask.
    bad_retire_req = execute('retire', agent=child_alias, action='retire')
    assert _prepare(calls, conversation, root, 'subagents', bad_retire_req) == {'prepared': True}
    calls.context({'operation': 'end', 'tool': 'subagents', 'session': conversation, 'request': bad_retire_req})

    # Cross-level child (parent == root_alias != None): requires force_ask.
    child_req, _ = _as_request(root, 'replace', {'alias': child_alias, 'caused_by_event_ids': [cause]},
                               form, 'replace-child.json')
    prep = _prepare(calls, conversation, root, 'tasks', child_req)
    assert prep['prepared'] is True and prep['decision'] == 'force_ask'
    assert child_alias in prep['reason'] and root_alias in prep['reason']
    assert (runner / 'sessions' / child_alias / 'mapping.yml').is_file()
    assert launched == []

    res = calls.call(child_req, 'tasks')
    assert not res.failed and res.document['replacement_alias'] == 'replacement-1'
    assert launched == [child_alias]

    # Direct-owner root (parent is None): skips force_ask and executes directly.
    root_req, _ = _as_request(root, 'replace', {'alias': root_alias, 'caused_by_event_ids': [cause]},
                              form, 'replace-root.json')
    assert _prepare(calls, conversation, root, 'tasks', root_req) == {'prepared': True}
    root_res = calls.call(root_req, 'tasks')
    assert not root_res.failed and root_res.document['replacement_alias'] == 'replacement-2'
    assert launched == [child_alias, root_alias]


def test_invalid_arguments_or_preconditions_return_plain_prepared_without_force_ask(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bad inputs or failing preconditions never pop a spurious approval dialog at ``PreToolUse``."""
    project, _   = _init_project(tmp_path, monkeypatch)
    calls        = main_host_calls(project, project, GraphTrajAgents(project, project), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    bad_requests = [
        ('tasks', {'action': 'execute', 'feature': 'role_organization', 'arguments_file': '.graphtraj/roles.yml'}),
        ('tasks', execute('role_organization', change={'set_presets': {'r': {'runtime': 'codex', 'model': 'm'}}},
                          expected_revision='0' * 64)),
        ('tasks', execute('runtime_connections', action='save', catalog={'version': 1, 'runtimes': {}},
                          expected_revision='0' * 64)),
        ('tasks', execute('approved_recovery', alias='missing@m1', reason='r', instruction='i',
                          allowed_scope='a', forbidden_scope='f', caused_by_event_ids=['missing'],
                          additional_minutes=5)),
        ('subagents', execute('retire', agent='missing@m1')),
        ('tasks', execute('replace', alias='missing@m1', caused_by_event_ids=['missing'])),
    ]
    for tool, req in bad_requests:
        prep = _prepare(calls, conversation, project, tool, req)
        assert prep == {'prepared': True}, (tool, req, prep)
        calls.context({'operation': 'end', 'tool': tool, 'session': conversation, 'request': req})


@pytest.mark.parametrize('lifecycle', ['end', 'stop', 'start'])
def test_unconsumed_preapproved_association_is_discarded_never_queued_or_replayed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lifecycle: str,
) -> None:
    """``end``, ``stop`` and ``start`` drop unconsumed preapprovals directly (never into ``queued``)."""
    project, _   = _init_project(tmp_path, monkeypatch)
    roles_path   = project / '.graphtraj' / 'roles.yml'
    before       = roles_path.read_bytes()
    calls        = main_host_calls(project, project, GraphTrajAgents(project, project), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    req = execute('role_organization', change={'set_presets': {'reviewer': {'runtime': 'codex', 'model': 'm1'}}})
    prep = _prepare(calls, conversation, project, 'tasks', req)
    assert prep['decision'] == 'force_ask'

    # Simulate another running call of the same session: NativeCalls.end would normally move prepared -> queued!
    sentinel = {'operation': 'prepare', 'tool': 'tasks', 'session': conversation, 'cwd': str(project),
                'agent': None, 'request': {'action': 'discover'}}
    calls.running.append(sentinel)
    try:
        if lifecycle == 'end':
            calls.context({'operation': 'end', 'tool': 'tasks', 'session': conversation, 'request': req})
        else:
            calls.context({'operation': lifecycle, 'session': conversation})
        assert calls.prepared == []
        assert calls.queued == []
    finally:
        calls.running.remove(sentinel)

    # Replaying tools/call after deny/discard fails with authority-denied and writes nothing.
    with pytest.raises(AgentsError) as error:
        calls.call(req, 'tasks')
    assert error.value.code == 'authority-denied'
    assert roles_path.read_bytes() == before


def test_reprepare_replaces_stale_unconsumed_preapproval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A new ``prepare`` for the same ``(tool, session, request)`` replaces any leftover unconsumed preapproval."""
    project, _   = _init_project(tmp_path, monkeypatch)
    calls        = main_host_calls(project, project, GraphTrajAgents(project, project), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    args_file = project / 'role.json'
    args_file.write_text(json.dumps({'change': {'set_presets': {'first': {'runtime': 'codex', 'model': 'm1'}}}}),
                         encoding='utf-8')
    req = {'action': 'execute', 'feature': 'role_organization', 'arguments_file': 'role.json'}
    first_prep = _prepare(calls, conversation, project, 'tasks', req)
    assert first_prep['decision'] == 'force_ask' and 'first' in first_prep['reason']
    assert len(calls.prepared) == 1

    # User denied without PostToolUse; file is updated to a no-op/read and prepared again.
    args_file.write_text(json.dumps({}), encoding='utf-8')
    second_prep = _prepare(calls, conversation, project, 'tasks', req)
    assert second_prep == {'prepared': True}
    assert len(calls.prepared) == 1
    assert 'preapproval' not in calls.prepared[0]

    # Now update file back to a reviewed change and prepare again -> fresh preapproval replaces plain entry.
    args_file.write_text(json.dumps({'change': {'set_presets': {'second': {'runtime': 'codex', 'model': 'm2'}}}}),
                         encoding='utf-8')
    third_prep = _prepare(calls, conversation, project, 'tasks', req)
    assert third_prep['decision'] == 'force_ask' and 'second' in third_prep['reason']
    assert len(calls.prepared) == 1
    assert 'first' not in third_prep['reason']

    # Overlapping prepare on the same (tool, session, request): an earlier stale prepare cannot
    # attach its preapproval onto the newer prepare's entry.
    from graphtraj.runtimes.antigravity import host as antigravity_host

    real_prepare_preapproval = antigravity_host.prepare_preapproval
    overlap_done = False

    def overlapping_prepare(root: Path, cwd: Path, session: str, tool: str, request: dict) -> dict | None:
        nonlocal overlap_done
        result = real_prepare_preapproval(root, cwd, session, tool, request)
        if not overlap_done:
            overlap_done = True
            # Simulate a newer overlapping prepare for the same key that now needs no review.
            args_file.write_text(json.dumps({}), encoding='utf-8')
            assert _prepare(calls, conversation, project, 'tasks', req) == {'prepared': True}
        return result

    args_file.write_text(json.dumps({'change': {'set_presets': {'stale': {'runtime': 'codex', 'model': 'm3'}}}}),
                         encoding='utf-8')
    monkeypatch.setattr(antigravity_host, 'prepare_preapproval', overlapping_prepare)
    stale_reply = _prepare(calls, conversation, project, 'tasks', req)
    assert stale_reply == {'prepared': True}
    assert len(calls.prepared) == 1
    assert 'preapproval' not in calls.prepared[0]


def test_single_use_and_missing_preapproval_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing preapproval or second review on the same association fails closed with ``native-approval-unavailable``."""
    project, _   = _init_project(tmp_path, monkeypatch)
    calls        = main_host_calls(project, project, GraphTrajAgents(project, project), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    # Direct invocation of review without an active call fails closed.
    with pytest.raises(RunnerError) as no_scope:
        calls.review({'request': {}, 'before': {}, 'after': {}})
    assert no_scope.value.code == 'native-approval-unavailable'

    # Calling review twice inside the same tools/call fails closed on the second invocation.
    roles_path = project / '.graphtraj' / 'roles.yml'
    before     = roles_path.read_bytes()
    req        = execute('role_organization', change={'set_presets': {'reviewer': {'runtime': 'codex', 'model': 'm1'}}})
    assert _prepare(calls, conversation, project, 'tasks', req)['decision'] == 'force_ask'

    from graphtraj.execution import role_organization

    real_approve = role_organization._approve

    def approve_twice(proposal: dict, root: Path) -> None:
        real_approve(proposal, root)
        # Second consumption on the exact same association must fail closed!
        real_approve(proposal, root)

    monkeypatch.setattr(role_organization, '_approve', approve_twice)
    with pytest.raises(RunnerError) as second:
        calls.call(req, 'tasks')
    assert second.value.code == 'native-approval-unavailable'
    assert roles_path.read_bytes() == before


def test_arguments_file_toctou_tampering_is_rejected_with_zero_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Editing ``arguments_file`` between ``PreToolUse`` and ``tools/call`` is always refused with zero write."""
    project, _   = _init_project(tmp_path, monkeypatch)
    roles_path   = project / '.graphtraj' / 'roles.yml'
    before       = roles_path.read_bytes()
    calls        = main_host_calls(project, project, GraphTrajAgents(project, project), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    # Case 1: Reviewed -> tampered to a different reviewed payload.
    args_file = project / 'tamper.json'
    args_file.write_text(json.dumps({'change': {'set_presets': {'good': {'runtime': 'codex', 'model': 'm1'}}}}),
                         encoding='utf-8')
    req = {'action': 'execute', 'feature': 'role_organization', 'arguments_file': 'tamper.json'}
    assert _prepare(calls, conversation, project, 'tasks', req)['decision'] == 'force_ask'
    args_file.write_text(json.dumps({'change': {'set_presets': {'evil': {'runtime': 'codex', 'model': 'm2'}}}}),
                         encoding='utf-8')
    with pytest.raises(RunnerError) as tampered:
        calls.call(req, 'tasks')
    assert tampered.value.code == 'native-approval-stale'
    assert roles_path.read_bytes() == before

    # Case 2: Reviewed -> tampered to an exempt payload (must STILL be refused before execution).
    args_file.write_text(json.dumps({'change': {'set_presets': {'good': {'runtime': 'codex', 'model': 'm1'}}}}),
                         encoding='utf-8')
    assert _prepare(calls, conversation, project, 'tasks', req)['decision'] == 'force_ask'
    args_file.write_text(json.dumps({}), encoding='utf-8')
    with pytest.raises(RunnerError) as downgraded:
        calls.call(req, 'tasks')
    assert downgraded.value.code == 'native-approval-stale'
    assert roles_path.read_bytes() == before

    # Case 3: Exempt at prepare -> tampered to a reviewed payload before tools/call (no preapproval -> fail-closed!).
    args_file.write_text(json.dumps({}), encoding='utf-8')
    assert _prepare(calls, conversation, project, 'tasks', req) == {'prepared': True}
    args_file.write_text(json.dumps({'change': {'set_presets': {'sneaky': {'runtime': 'codex', 'model': 'm3'}}}}),
                         encoding='utf-8')
    with pytest.raises(RunnerError) as upgraded:
        calls.call(req, 'tasks')
    assert upgraded.value.code == 'native-approval-unavailable'
    assert roles_path.read_bytes() == before


def test_state_drift_on_roles_and_connections_is_rejected_with_zero_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Drifting ``roles.yml`` or ``connections.yml`` between ``PreToolUse`` and ``tools/call`` refuses writes."""
    project, conn_path = _init_project(tmp_path, monkeypatch)
    roles_path         = project / '.graphtraj' / 'roles.yml'
    calls              = main_host_calls(project, project, GraphTrajAgents(project, project), None)
    conversation       = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    # 1. roles.yml drifts while waiting for Allow (no expected_revision supplied).
    role_req = execute('role_organization', change={'set_presets': {'reviewer': {'runtime': 'codex', 'model': 'm1'}}})
    assert _prepare(calls, conversation, project, 'tasks', role_req)['decision'] == 'force_ask'
    drifted_roles = yaml.safe_load(roles_path.read_text())
    drifted_roles['roles']['unrelated'] = {'runtime': 'codex', 'model': 'other'}
    roles_path.write_text(yaml.safe_dump(drifted_roles, sort_keys=False), encoding='utf-8')
    after_drift_bytes = roles_path.read_bytes()

    with pytest.raises(RunnerError) as role_err:
        calls.call(role_req, 'tasks')
    assert role_err.value.code == 'native-approval-stale'
    assert roles_path.read_bytes() == after_drift_bytes

    # 2. connections.yml drifts while waiting for Allow.
    empty_rev = hashlib.sha256(b'').hexdigest()
    catalog   = {'version': 1, 'runtimes': {'configured': {'runtime': 'claude', 'providers': {'anthropic': {
        'models': {'chosen': {'id': 'claude-opus-5-5', 'source': 'manual'}}}}}}}
    conn_req = execute('runtime_connections', action='save', catalog=catalog, expected_revision=empty_rev)
    assert _prepare(calls, conversation, project, 'tasks', conn_req)['decision'] == 'force_ask'
    conn_path.parent.mkdir(parents=True, exist_ok=True)
    drifted_conn = {'version': 1, 'runtimes': {'other': {'runtime': 'claude', 'providers': {'anthropic': {
        'models': {'m': {'id': 'claude-sonnet-4', 'source': 'manual'}}}}}}}
    conn_path.write_text(yaml.safe_dump(drifted_conn, sort_keys=False), encoding='utf-8')
    drifted_conn_bytes = conn_path.read_bytes()

    with pytest.raises(RunnerError) as conn_err:
        calls.call(conn_req, 'tasks')
    assert conn_err.value.code in {'configuration-conflict', 'native-approval-stale'}
    assert conn_path.read_bytes() == drifted_conn_bytes


def test_state_drift_on_recovery_budget_is_rejected_with_zero_write(
    target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Drifting Task execution budget between ``PreToolUse`` and ``tools/call`` refuses recovery write."""
    root, task, _, arguments = target
    calls        = main_host_calls(root, root, GraphTrajAgents(root, root), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    req = execute('approved_recovery', **{**arguments, 'additional_minutes': 5, 'resume': False})
    assert _prepare(calls, conversation, root, 'tasks', req)['decision'] == 'force_ask'

    budget_path   = task / 'execution-budget.yml'
    budget        = yaml.safe_load(budget_path.read_text())
    budget['approved_minutes'] = budget.get('approved_minutes', 0) + 10
    budget_path.write_text(yaml.safe_dump(budget, sort_keys=False), encoding='utf-8')
    drifted_bytes = budget_path.read_bytes()

    with pytest.raises(RunnerError) as error:
        calls.call(req, 'tasks')
    assert error.value.code == 'native-approval-stale'
    assert budget_path.read_bytes() == drifted_bytes


def test_state_drift_on_retire_and_replace_is_rejected_with_zero_write(
    accepted_task: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Drifting target session mapping between ``PreToolUse`` and ``tools/call`` refuses retirement/replacement."""
    root, _, _, _ = accepted_task
    _, child_alias, cause = _setup_team_member_aliases(root, monkeypatch)
    runner       = runner_directory(root)
    mapping_path = runner / 'sessions' / child_alias / 'mapping.yml'
    calls        = main_host_calls(root, root, GraphTrajAgents(root, root), None)
    conversation = str(uuid4())
    calls.context({'operation': 'start', 'session': conversation})

    # 1. Cross-level subagents retire with drifted mapping.
    retire_req = execute('retire', agent=child_alias)
    assert _prepare(calls, conversation, root, 'subagents', retire_req)['decision'] == 'force_ask'
    mapping = yaml.safe_load(mapping_path.read_text())
    mapping['execution_id'] = 'exec-drifted-1'
    mapping_path.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding='utf-8')
    retire_res = calls.call(retire_req, 'subagents')
    assert retire_res.failed and retire_res.document['error']['code'] == 'native-approval-stale'
    assert mapping_path.is_file()

    # 2. Cross-level tasks replace with drifted mapping.
    replace_req = execute('replace', alias=child_alias, caused_by_event_ids=[cause])
    assert _prepare(calls, conversation, root, 'tasks', replace_req)['decision'] == 'force_ask'
    mapping['execution_id'] = 'exec-drifted-2'
    mapping_path.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding='utf-8')
    with pytest.raises(RunnerError) as replace_err:
        calls.call(replace_req, 'tasks')
    assert replace_err.value.code == 'native-approval-stale'
    assert mapping_path.is_file()
