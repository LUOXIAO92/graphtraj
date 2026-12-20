"""Public recovery behavior across approval, state repair and native continuation."""

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from conftest import runner_operation, FakeCodex, InstalledCommands, run_process, wait_for_file
from graphtraj.execution import approved_recovery as recovery
from graphtraj.execution.runner_control import continue_member, interrupt_session
from graphtraj.execution.runner_models import RunnerError
from graphtraj.execution.runner_retirement import retire_session
from graphtraj.execution.runner_status import runtime_caller
from graphtraj.graph.delivery_worldline import read_worldline
from graphtraj.interfaces import local_tool
from graphtraj.interfaces.cli.graphtraj import main
from test_task_integration import accepted_task
from test_codex_app_server import peer


@pytest.fixture
def target(accepted_task: tuple, monkeypatch: pytest.MonkeyPatch) -> tuple:
    """Use a real accepted, not yet integrated task and its original native Session.

    Approved recovery handles time and Session only; an integrated Task is
    reopened by graph revision first (b069acf, Worldline 20261026T170007.653194+0900).
    """
    root, worktrees, state, candidate = accepted_task
    return _recovery_target(root, state, monkeypatch)


@pytest.fixture
def integrated_target(accepted_task: tuple, installed_commands: InstalledCommands,
                      monkeypatch: pytest.MonkeyPatch) -> tuple:
    """Use the same accepted task after it has been integrated."""
    root, worktrees, state, candidate = accepted_task
    integrated = run_process(
        [str(installed_commands.product), 'task', 'integrate', '--task-id', '83', '--',
         sys.executable, '-c', 'print("accepted development fixture")'], cwd=root,
    )
    assert integrated.returncode == 0, integrated.stderr
    return _recovery_target(root, state, monkeypatch)


def _enable_budget_approval(root: Path) -> None:
    """Opt the test fixture into ``execution_budget.require_human_approval: true``."""
    path = root / '.graphtraj/config.yml'
    config = yaml.safe_load(path.read_text(encoding='utf-8'))
    config['execution_budget'] = {'require_human_approval': True}
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding='utf-8')


def _recovery_target(root: Path, state: Path, monkeypatch: pytest.MonkeyPatch) -> tuple:
    """Return Task 83's root Session and a complete recovery request for it."""
    _enable_budget_approval(root)
    mappings = [yaml.safe_load(path.read_text())
                for path in (root / '.graphtraj/runner/sessions').glob('*/mapping.yml')]
    mapping = next(value for value in mappings if value['task_id'] == '83' and value['parent'] is None)
    task = state / 'tasks/83-integration'
    causes = read_worldline(state, root)
    arguments = {
        'alias': mapping['alias'], 'reason': 'Authorized adoption remains after source integration.',
        'instruction': 'Complete only the authorized adoption check in this original Session.',
        'allowed_scope': 'Inspect the fixed installation and report observed adoption.',
        'forbidden_scope': 'No source changes, new Sessions, or extra time.',
        'additional_minutes': 7, 'restore_active': True,
        'caused_by_event_ids': [causes[-1]['event_id']],
    }
    monkeypatch.setattr(recovery, 'caller_runtime', lambda: 'codex')
    monkeypatch.delenv('CODEX_ESCALATE_SOCKET', raising=False)
    return root, task, mapping, arguments


def invoke(root: Path, arguments: dict) -> dict:
    """Call the same single-tool feature exposed to Runtime callers."""
    result = local_tool.bind(root)({'action': 'execute', 'feature': 'approved_recovery', 'arguments': arguments})
    return result.document


def applied_proposal(root: Path, result: dict) -> dict:
    """Read the retained evidence identified by the compact recovery result."""
    from graphtraj.configuration.project_configuration import load_project_configuration

    return next(event['proposal'] for event in read_worldline(load_project_configuration(root).state, root)
                if event['event_id'] == result['recovery_event_id'])


class NativeApproval:
    """A Runtime without Codex fields executes only its explicitly allowed payload."""

    def __init__(self, root: Path, mode: str) -> None:
        self.root = root
        self.mode = mode
        self.proposals = []
        self.before_apply = None

    def current_host_connection(self) -> None:
        """The controlled human approval caller has no external Agent Session."""
        return None

    def native_recovery_approval(self, proposal: dict, cwd: Path) -> dict:
        """Observe unchanged state before simulating the actual native decision."""
        current, _ = recovery._snapshot(recovery.discover_project(self.root, require_clean_integration=False), proposal['request']['alias'])
        assert current == proposal['before']
        self.proposals.append(copy.deepcopy(proposal))
        if self.before_apply:
            self.before_apply()
        if self.mode in {'denied', 'failed'}:
            raise RunnerError('native-approval-' + self.mode, self.mode)
        return {'decision': 'accept'}


@pytest.mark.parametrize('decision', ['accept', 'decline'])
def test_native_session_recovery_uses_its_runtime_without_managed_alias_lookup(
    target: tuple, monkeypatch: pytest.MonkeyPatch, decision: str,
) -> None:
    """Both recovery reviewer stages retain typed native identity and selected policy."""
    from graphtraj.runtimes.codex import approval, finalize
    from graphtraj.execution.runner_status import NativeCaller, caller_alias

    root, task, _, arguments = target
    configuration = root / '.graphtraj/config.yml'
    config = yaml.safe_load(configuration.read_text())
    route = {'model': 'selected-review', 'base_url': 'https://review.example/v1',
             'api_key_env': 'REVIEW_KEY'}
    config['codex'] = {'approval': route}
    configuration.write_text(yaml.safe_dump(config))
    connection = {'runtime': 'codex', 'session': 'actual-native-session',
                  'codex_home': str(root / 'native-home')}

    class NativeMetadata:
        """Return source evidence from the controlled owning Runtime boundary."""
        async def __aenter__(self) -> 'NativeMetadata':
            """Open the metadata reader."""
            return self

        async def __aexit__(self, *args: object) -> None:
            """Close without mutation."""

        async def read_thread(self, session: str) -> dict:
            """Keep the native source distinct from managed Team membership."""
            return {'id': session, 'source': {'subAgent': {'thread_spawn': {}}}}

    monkeypatch.setattr(recovery.runtime_adapter, 'current_host_connection', lambda: connection)
    monkeypatch.setattr(finalize, 'proxy', lambda value: NativeMetadata())
    received = []

    def review(selected: dict, context: dict) -> dict:
        """Observe the selected approval route; return only its explicit decision."""
        assert selected == route
        received.append(context)
        return {'request_id': context['request_id'], 'decision': decision,
                'rationale': 'Controlled selected-reviewer response.'}

    monkeypatch.setattr(approval, '_completion', review)
    runner = root / '.graphtraj/runner'
    assert isinstance(caller_alias(runner), NativeCaller)
    before = read_worldline(task.parent.parent, root)
    proposal = {'request': arguments}
    result = recovery.review_proposal(proposal, root, runner)
    assert result['decision'] == decision
    assert received[0]['request'] == proposal
    assert read_worldline(task.parent.parent, root) == before


def test_recovery_scopes_mapping_validation_to_recorded_descendants(
    target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unrelated withdrawn mappings survive recovery; ambiguous descendants block it."""
    root, task, mapping, arguments = target
    runner = root / '.graphtraj/runner'
    parent = 'main_retained@m1'
    child = 'checker_retained@m1'
    records = {}
    for alias, purpose, owner in ((parent, 'main', None), (child, 'checker', parent)):
        directory = runner / 'sessions' / alias
        directory.mkdir()
        record = {
            'alias': alias, 'purpose': purpose, 'parent': owner,
            'runtime': 'codex', 'hosted': True, 'role': purpose,
            'task_id': None, 'team_generation': None,
            'worktree_path': str(root), 'session': None,
            'worker_pid': 123, 'runtime_pid': 123,
        }
        path = directory / 'mapping.yml'
        path.write_text(yaml.safe_dump(record))
        records[path] = path.read_bytes()

    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    request = {**arguments, 'resume': False}
    events = read_worldline(task.parent.parent, root)
    child_path = runner / 'sessions' / child / 'mapping.yml'
    child_record = yaml.safe_load(child_path.read_text())
    for owner in (mapping['alias'], 'missing_parent@m1', 42):
        child_path.write_text(yaml.safe_dump({**child_record, 'parent': owner}))
        with pytest.raises(RunnerError) as error:
            invoke(root, request)
        assert error.value.code == 'operation-failed'
        assert read_worldline(task.parent.parent, root) == events
    assert adapter.proposals == []

    child_path.write_bytes(records[child_path])
    result = invoke(root, request)
    assert result['recovery_status'] == 'applied'
    assert applied_proposal(root, result)['after']['mapping'] == mapping
    assert len(adapter.proposals) == 1
    assert all(path.read_bytes() == original for path, original in records.items())


def test_recovered_unchanged_result_returns_to_integration(
    target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """New recovery evidence can be accepted at the same commit and Round."""
    root, task, mapping, arguments = target
    state = task.parent.parent
    runner = root / '.graphtraj/runner'

    def execute(feature: str, arguments: dict) -> dict:
        """Exercise the registered single-tool entry under the test caller binding."""
        return local_tool.bind(root)({
            'action': 'execute', 'feature': feature, 'arguments': arguments,
        }).document

    interrupt_session(mapping['alias'], root)
    before = read_worldline(state, root)
    accepted = next(event for event in reversed(before) if event['event'] == 'team-round-accepted')
    original = next(event for event in before if event['event_id'] == accepted['submission_id'])
    candidate = original['candidate']
    original_evidence = {ref: (root / ref).read_bytes() for ref in original['evidence_refs']}
    dev = Path(mapping['worktree_path']).parent / 'dev'
    dev_commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=dev, text=True).strip()
    author = yaml.safe_load((runner / 'sessions' / original['alias'] / 'mapping.yml').read_text())
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    received = []

    def resume(*args: object, **kwargs: object) -> dict:
        """Capture the recovered Session's actual continuation payload."""
        received.append(json.loads(args[1]))
        assert args[3]['session'] == mapping['session']
        return {'alias': args[0], 'session': mapping['session'], 'send_status': 'sent'}

    monkeypatch.setattr(recovery, '_send_session_locked', resume)
    recovered = invoke(root, {**arguments, 'additional_minutes': 0})
    assert recovered['recovery_status'] == 'resumed'
    assert received[0]['allowed_scope'] == arguments['allowed_scope']
    assert recovered['recovery_event_id'] in received[0]['caused_by_event_ids']
    assert applied_proposal(root, recovered)['before']['budget'] == applied_proposal(root, recovered)['after']['budget']
    retained = read_worldline(state, root)
    old_decision = {
        'submission_id': original['event_id'], 'commit': candidate, 'decision': 'accepted',
        'reason': 'Recovery checks completed.', 'evidence_refs': original['evidence_refs'],
    }
    integration = {'task_id': '83', 'validation_command': [
        sys.executable, '-c',
        "from pathlib import Path; assert Path('TEAM_ROUND_DELIVERED.txt').read_text() == 'complete team round\\n'",
    ]}
    with runtime_caller(runner, author['parent']):
        with pytest.raises(ValueError):
            execute('decide_result', old_decision)
        with pytest.raises(ValueError):
            execute('task_integrate', integration)
    assert read_worldline(state, root) == retained

    # This is a new result of the authorized recovery work, not another decision
    # on the old submission. Neither a source commit nor a new Round is needed.
    # Parent notification transport is covered separately; do not wake another
    # fixture execution while assessing this retained result.
    monkeypatch.setattr('graphtraj.execution.runner_control.deliver_parent_event',
                        lambda *args: {'delivery': 'received'})
    with runtime_caller(runner, original['alias']):
        report = execute('submit_report', {
            'name': Path(author['report_files'][0]).name,
            'text': 'Authorized recovery checks completed; the accepted artifact is unchanged.',
        })['report']
        submitted = execute('submit_result', {
            'commit': candidate, 'result_refs': original['result_refs'],
            'evidence_refs': [report], 'completion': 'Recovery verification completed without source changes.',
        })
    assert submitted['event_id'] != original['event_id']
    assert submitted['round'] == original['round']
    assert submitted['alias'] == original['alias']
    assert submitted['session'] == original['session']
    decision = {**old_decision, 'submission_id': submitted['event_id'],
                'evidence_refs': submitted['evidence_refs']}
    retained = read_worldline(state, root)
    with runtime_caller(runner, original['alias']), pytest.raises(RunnerError):
        execute('decide_result', decision)
    with runtime_caller(runner, author['parent']):
        with pytest.raises(ValueError):
            execute('decide_result', {**decision, 'commit': '0' * 40})
        assert read_worldline(state, root) == retained
        fresh = execute('decide_result', decision)
        integrated = execute('task_integrate', integration)
    assert integrated['status'] == 'integrated'
    assert integrated['candidate'] == candidate
    after = read_worldline(state, root)
    assert after[:len(before)] == before
    assert accepted in after and fresh in after
    assert sorted(path.name for path in (task / 'teams/1/rounds').iterdir()) == ['1']
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=author['worktree_path'], text=True).strip() == candidate
    assert yaml.safe_load((task / 'execution-budget.yml').read_text()) == applied_proposal(root, recovered)['after']['budget']

    assert all((root / ref).read_bytes() == content for ref, content in original_evidence.items())
    # The target is not yet integrated (b069acf), so this is its first integration into dev.
    assert subprocess.run(['git', 'merge-base', '--is-ancestor', candidate, 'HEAD'], cwd=dev).returncode == 0
    stop = applied_proposal(root, recovered)['before']['stop']
    assert stop is not None
    assert yaml.safe_load((runner / 'sessions' / mapping['alias'] / 'stop.yml').read_text()) == {**stop, 'resumed': True}


@pytest.mark.parametrize('mode', ['human', 'automatic', 'existing-authority'])
def test_approved_integrated_repair_retains_history_and_retries_once(
    target: tuple, monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    """The actual repair is independent of native review mode and runtime fields."""
    root, task, mapping, arguments = target
    adapter = NativeApproval(root, mode)
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    before_events = read_worldline(task.parent.parent, root)
    original = yaml.safe_load((task / 'execution-budget.yml').read_text())
    sent = []

    def fail_resume(*args: object, **kwargs: object) -> None:
        """Refuse once at the native delivery boundary after recording the repair."""
        sent.append(args[1])
        raise RunnerError('native-unavailable', 'retained Session cannot connect yet')

    monkeypatch.setattr(recovery, '_send_session_locked', fail_resume)
    result = invoke(root, arguments)
    assert result['recovery_status'] == 'resume-failed'
    assert result['applied'] is True
    after = yaml.safe_load((task / 'execution-budget.yml').read_text())
    assert after == {**original, 'approved_minutes': 7, 'stopped': False}
    state = yaml.safe_load((task / 'task.yml').read_text())
    assert state['current_candidate'] == applied_proposal(root, result)['before']['task']['current_candidate']
    assert state['status'] == 'implementing'
    assert read_worldline(task.parent.parent, root)[:len(before_events)] == before_events
    assert sorted(path.name for path in (task / 'teams/1/rounds').iterdir()) == ['1']
    assert (task / 'teams/1/rounds/1').stat().st_mode & 0o200
    payload = json.loads(sent[0])
    assert payload['allowed_scope'] == arguments['allowed_scope']
    assert payload['forbidden_scope'] == arguments['forbidden_scope']
    assert result['recovery_event_id'] in payload['caused_by_event_ids']

    def resume(*args: object, **kwargs: object) -> dict:
        """Acknowledge delivery to the original bound Session."""
        sent.append(args[1])
        assert args[3]['session'] == mapping['session']
        return {'alias': args[0], 'session': mapping['session'], 'execution_id': 'resumed-turn', 'send_status': 'sent'}

    monkeypatch.setattr(recovery, '_send_session_locked', resume)
    retry = {'alias': arguments['alias'], 'retry_event_id': result['recovery_event_id']}
    assert invoke(root, retry)['recovery_status'] == 'resumed'
    assert invoke(root, retry)['recovery_status'] == 'resumed'
    assert len(sent) == 2
    assert invoke(root, arguments)['recovery_status'] == 'resumed'
    assert len(adapter.proposals) == 1
    assert yaml.safe_load((task / 'execution-budget.yml').read_text()) == after


def test_recovery_after_expired_budget_resumes_and_retries_without_new_minutes(
    accepted_task: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The applied approval window admits continuation and preserves retry accounting."""
    root, _, state, _ = accepted_task
    _enable_budget_approval(root)
    task = state / 'tasks/83-integration'
    mappings = [yaml.safe_load(path.read_text())
                for path in (root / '.graphtraj/runner/sessions').glob('*/mapping.yml')]
    mapping = next(item for item in mappings if item['parent'] is None)
    arguments = {
        'alias': mapping['alias'], 'reason': 'Authorized continuation after waiting.',
        'instruction': 'Validate the retained candidate only.',
        'allowed_scope': 'Validation', 'forbidden_scope': 'No implementation',
        'additional_minutes': 7, 'restore_active': True,
        'caused_by_event_ids': [read_worldline(state, root)[-1]['event_id']],
    }
    monkeypatch.setattr(recovery, 'caller_runtime', lambda: 'codex')
    path = task / 'execution-budget.yml'
    before = yaml.safe_load(path.read_text())
    before['started_at'] = recovery.time.time() - 86400
    before['allowance_minutes'] = 0
    path.write_text(yaml.safe_dump(before))
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    sent = []

    def resume(*args: object, **kwargs: object) -> dict:
        """Fail once at transport, then acknowledge the original native Session."""
        sent.append(args[1])
        if len(sent) == 1:
            raise RunnerError('native-unavailable', 'controlled transport failure')
        assert args[3]['session'] == mapping['session']
        return {'alias': args[0], 'session': mapping['session'], 'send_status': 'sent'}

    monkeypatch.setattr(recovery, '_send_session_locked', resume)
    result = invoke(root, arguments)
    assert result['recovery_status'] == 'resume-failed'
    assert result['error']['code'] == 'native-unavailable'
    after = yaml.safe_load(path.read_text())
    assert after['approved_window_started_at'] > before['started_at']
    assert after['started_at'] == before['started_at']
    assert after['approved_minutes'] == 7
    retry = {'alias': arguments['alias'], 'retry_event_id': result['recovery_event_id']}
    assert invoke(root, retry)['recovery_status'] == 'resumed'
    assert invoke(root, retry)['recovery_status'] == 'resumed'
    assert len(sent) == 2
    assert len(adapter.proposals) == 1
    assert yaml.safe_load(path.read_text()) == after


def test_expired_budget_recovery_resumes_in_the_same_call_and_repeats_without_new_time(
    accepted_task: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The approval window a call starts is not a stale change for that same call."""
    root, _, state, _ = accepted_task
    _enable_budget_approval(root)
    task = state / 'tasks/83-integration'
    mappings = [yaml.safe_load(path.read_text())
                for path in (root / '.graphtraj/runner/sessions').glob('*/mapping.yml')]
    mapping = next(item for item in mappings if item['parent'] is None)
    arguments = {
        'alias': mapping['alias'], 'reason': 'Authorized continuation after waiting.',
        'instruction': 'Validate the retained candidate only.',
        'allowed_scope': 'Validation', 'forbidden_scope': 'No implementation',
        'additional_minutes': 45, 'restore_active': True,
        'caused_by_event_ids': [read_worldline(state, root)[-1]['event_id']],
    }
    monkeypatch.setattr(recovery, 'caller_runtime', lambda: 'codex')
    path = task / 'execution-budget.yml'
    before = yaml.safe_load(path.read_text())
    before['started_at'] = recovery.time.time() - 86400
    before['allowance_minutes'] = 0
    path.write_text(yaml.safe_dump(before))
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    sent = []

    def resume(*args: object, **kwargs: object) -> dict:
        """Acknowledge the original native Session."""
        sent.append(args[1])
        return {'alias': args[0], 'session': mapping['session'], 'send_status': 'sent'}

    monkeypatch.setattr(recovery, '_send_session_locked', resume)
    result = invoke(root, arguments)
    assert result['recovery_status'] == 'resumed', result
    after = yaml.safe_load(path.read_text())
    assert after['approved_window_started_at'] > before['started_at']
    assert after['approved_minutes'] == 45

    # The same call and a same-event retry reuse the applied event and resumption.
    repeated = invoke(root, arguments)
    assert repeated['recovery_event_id'] == result['recovery_event_id']
    assert repeated['resumption'] == result['resumption']
    retry = {'alias': arguments['alias'], 'retry_event_id': result['recovery_event_id']}
    assert invoke(root, retry)['resumption'] == result['resumption']
    assert len(sent) == 1
    assert len(adapter.proposals) == 1
    assert yaml.safe_load(path.read_text()) == after


@pytest.mark.parametrize('cutover', [False, True])
def test_administrative_recovery_routes_reports_to_the_actual_current_host(
    accepted_task: tuple, monkeypatch: pytest.MonkeyPatch, fake_codex: FakeCodex,
    cutover: bool,
) -> None:
    """A root without a recorded host gets the current one, without a new Session or budget grant."""
    root, _, state, _ = accepted_task
    runner = root / '.graphtraj/runner'
    if cutover:
        from graphtraj.interfaces.cli.graphtraj import main as graphtraj

        monkeypatch.chdir(root)
        migrated = CliRunner().invoke(graphtraj, ['migrate-agents', '--cutover',
            str(root.parent / (root.name + '-snapshot')), '--writes-stopped'])
        assert migrated.exit_code == 0, migrated.output
        state = root / '.graphtraj/core/state'
        runner = root / '.graphtraj/core/runner'
    mappings = [(path, yaml.safe_load(path.read_text()))
                for path in (runner / 'sessions').glob('*/mapping.yml')]
    path, original = next(pair for pair in mappings if pair[1]['parent'] is None)
    launch_before = (path.parent / 'launch.yml').read_bytes()
    original['parent_connection'] = None
    path.write_text(yaml.safe_dump(original))
    budget = (state / 'tasks/83-integration/execution-budget.yml').read_bytes()
    with runtime_caller(runner, original['alias']):
        failed = local_tool.bind(root)({'action': 'execute', 'feature': 'submit_report',
            'arguments': {'name': Path(original['report_files'][0]).name,
                          'text': 'Retained result', 'notify_parent': True}}).document
    assert failed['delivery'] == 'no-direct-parent'
    request = {
        'alias': original['alias'], 'reason': 'Current Main resumes delivery ownership.',
        'instruction': 'Repair report delivery only.', 'allowed_scope': 'Delivery',
        'forbidden_scope': 'No task work or time grant', 'restore_active': True,
        'resume': False, 'additional_minutes': 0,
        'caused_by_event_ids': [read_worldline(state, root)[-1]['event_id']],
    }
    received = []
    with local_tool.bind(root, event_receiver=received.append) as host:
        result = host({'action': 'execute', 'feature': 'approved_recovery',
                       'arguments': request}).document
        assert result['recovery_status'] == 'applied'
        retry = host({'action': 'execute', 'feature': 'approved_recovery', 'arguments': {
            'alias': original['alias'], 'retry_event_id': result['recovery_event_id'],
        }}).document
        assert retry['recovery_status'] == 'applied'
        assert received == []
        changed = yaml.safe_load(path.read_text())
        assert changed == {**original, 'parent_connection': host.address}
        assert (state / 'tasks/83-integration/execution-budget.yml').read_bytes() == budget
        proposal = applied_proposal(root, result)
        assert proposal['before']['mapping'] == original
        assert proposal['after']['mapping'] == changed
        with runtime_caller(runner, original['alias']):
            report = host({'action': 'execute', 'feature': 'submit_report', 'arguments': {
                'name': Path(original['report_files'][0]).name, 'text': 'Retained result',
                'notify_parent': True,
            }}).document
        assert report['delivery'] == 'received'
        assert len(received) == 1 and received[0]['event'] == 'report-submitted'
        # A member cannot redirect itself to a different host's receiver.
        with local_tool.bind(root, event_receiver=lambda event: pytest.fail('Wrong host')) as other:
            with runtime_caller(runner, original['alias']):
                other({'action': 'execute', 'feature': 'approved_recovery', 'arguments': {
                    **request, 'reason': 'Member administrative retry',
                }})
        assert yaml.safe_load(path.read_text()) == changed
        # Administrative success must also admit the next real Worker/native
        # continuation, rather than rejecting the retained original launch.
        monkeypatch.setenv('PATH', str(fake_codex.executable.parent) + os.pathsep + os.environ['PATH'])
        monkeypatch.setenv('FAKE_CODEX_LOG', str(fake_codex.log_file))
        # subagents needs a verified caller since 9c0a208: present this host as the
        # verified Main Session at the gateway's caller seam.
        from graphtraj.execution import runner_status
        from graphtraj.runtimes import runtime_adapter
        with monkeypatch.context() as verified:
            verified.setattr(runner_status, 'caller_alias', lambda directory: None)
            verified.setattr(runtime_adapter, 'current_host_connection',
                             lambda: {'runtime': 'codex', 'session': 'current-main'})
            continued = host({'action': 'execute', 'feature': 'subagents', 'arguments': {
                'action': 'send', 'agent': original['alias'], 'message': 'Return the retained validation result.',
            }}).document['result']
        assert continued['send_status'] == 'sent'
        assert continued['session'] == original['session']
        assert continued['execution_id'] != original['execution_id']
        wait_for_file(path.parent / 'execution.yml')
        terminal = yaml.safe_load((path.parent / 'execution.yml').read_text())
        assert terminal['outcome'] == 'completed'
        assert (path.parent / 'launch.yml').read_bytes() == launch_before
        assert yaml.safe_load(path.read_text())['parent_connection'] == host.address


@pytest.mark.parametrize('mode', ['denied', 'failed'])
def test_native_refusal_and_failure_leave_state_untouched(
    target: tuple, monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    """A failed existing approval mechanism is never treated as absent."""
    root, task, _, arguments = target
    before = {path: path.read_bytes() for path in task.rglob('*') if path.is_file() and not path.is_symlink()}
    adapter = NativeApproval(root, mode)
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    with pytest.raises(RunnerError, match=mode):
        invoke(root, arguments)
    assert all(path.read_bytes() == value for path, value in before.items())


def test_postapproval_race_returns_exact_differences(target: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    """A reviewed snapshot never overwrites newer administrative values."""
    root, task, _, arguments = target
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)

    def race() -> None:
        """Model an administrative writer changing state during native approval."""
        path = task / 'task.yml'
        value = yaml.safe_load(path.read_text())
        value['status'] = 'blocked'
        path.write_text(yaml.safe_dump(value))

    adapter.before_apply = race
    result = invoke(root, arguments)
    assert result['recovery_status'] == 'stale'
    assert result['applied'] is False
    assert {'field': 'task.status', 'expected': 'awaiting-integration', 'actual': 'blocked'} in result['differences']
    assert 'approved_minutes' not in yaml.safe_load((task / 'execution-budget.yml').read_text())




@pytest.mark.parametrize('fail_start', [False, True])
def test_native_approved_command_reaches_original_session_with_exact_scope(
    target: tuple,
    installed_commands: InstalledCommands,
    fake_codex: FakeCodex,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fail_start: bool,
) -> None:
    """Execute the real Adapter/Worker resume path using the native protocol peer."""
    root, task, mapping, arguments = target
    monkeypatch.setenv('PATH', str(fake_codex.executable.parent) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('HOME', str(tmp_path / 'operator-home'))
    monkeypatch.setenv('FAKE_CODEX_LOG', str(fake_codex.log_file))
    monkeypatch.setenv('FAKE_CODEX_CAPTURE_STDIN', '1')
    received = tmp_path / 'recovery-received.json'
    script = fake_codex.executable.read_text()
    script = script.replace(
        "lifecycle_action = os.environ.get('FAKE_CODEX_LIFECYCLE_ACTION')",
        f"Path({str(received)!r}).write_text(json.dumps({{'argv': sys.argv, 'instruction': runtime_prompt}}))\n"
        "lifecycle_action = None",
    )
    if fail_start:
        original_peer = Path(__file__).with_name('runner_codex_peer.py')
        peer = tmp_path / 'fail-first-turn.py'
        marker = tmp_path / 'turn-start-failed'
        peer.write_text(original_peer.read_text().replace(
            "    elif method == 'turn/start':\n",
            "    elif method == 'turn/start':\n"
            f"        if resumed and not Path({str(marker)!r}).exists():\n"
            f"            Path({str(marker)!r}).touch()\n"
            "            emit({'id': request['id'], 'error': {'code': -32000, 'message': 'controlled turn/start failure'}})\n"
            "            continue\n",
        ))
        script = script.replace(str(original_peer), str(peer))
    fake_codex.executable.write_text(script)
    # The public stop and budget stop are separate restrictions, both retained.
    stopped = run_process(runner_operation(installed_commands, 'interrupt', mapping['alias']), cwd=root)
    assert stopped.returncode == 0, stopped.stderr
    budget_path = task / 'execution-budget.yml'
    before = yaml.safe_load(budget_path.read_text())
    before.update(stopped=True, stopping_checks=3, notifications=['stochastic_stop:3'])
    budget_path.write_text(yaml.safe_dump(before))
    from graphtraj.runtimes.runtime_adapter import recovery_review

    assert not received.exists()
    with recovery_review(lambda proposal: {'decision': 'accept'}):
        result = invoke(root, arguments)
    if fail_start:
        assert result['recovery_status'] == 'resume-failed', result
        assert result['applied'] is True
        assert not received.exists()
        directory = root / '.graphtraj/runner/sessions' / mapping['alias']
        failed_mapping = yaml.safe_load((directory / 'mapping.yml').read_text())
        assert failed_mapping['session'] == mapping['session']
        assert failed_mapping['control_directory'] != mapping['control_directory']
        result = invoke(root, {'alias': mapping['alias'], 'retry_event_id': result['recovery_event_id']})
    assert result['recovery_status'] == 'resumed', result
    wait_for_file(received)
    observation = json.loads(received.read_text())
    assert observation['argv'][-2:] == [mapping['session'], '-']
    instruction = json.loads(observation['instruction'])
    assert instruction == {
        'instruction': arguments['instruction'], 'allowed_scope': arguments['allowed_scope'],
        'forbidden_scope': arguments['forbidden_scope'],
        'caused_by_event_ids': [*arguments['caused_by_event_ids'], result['recovery_event_id']],
    }
    after = yaml.safe_load(budget_path.read_text())
    for key in ('started_at', 'allowance_minutes', 'stopping_checks', 'notifications', 'sessions'):
        assert after[key] == before[key]
    assert after['approved_minutes'] == 7
    assert after['stopped'] is False
    stop_file = root / '.graphtraj/runner/sessions' / mapping['alias'] / 'stop.yml'
    assert yaml.safe_load(stop_file.read_text()) == {'alias': mapping['alias'], 'resumed': True}
    # Time is cumulative; an unchanged approved request cannot add the same seven minutes again.
    retried = invoke(root, arguments)
    assert retried['recovery_status'] == 'resumed'
    assert yaml.safe_load(budget_path.read_text())['approved_minutes'] == 7




def test_approved_increment_changes_stop_threshold_without_resetting_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The budget consumes added minutes while retaining the original random draw."""
    from test_task_budget_control import monitor_at, sample_stop
    from graphtraj.execution import execution_budget as budgets

    monitor = monitor_at(tmp_path / 'budget')
    monitor.record_session('researcher', 'researcher')
    sample_stop(monitor, monkeypatch)
    path = monitor.task_directory / 'execution-budget.yml'
    before = yaml.safe_load(path.read_text())
    approved = {**before, 'approved_minutes': 30, 'stopped': False}
    path.write_text(yaml.safe_dump(approved))
    monkeypatch.setattr(budgets.time, 'time', lambda: before['started_at'] + 21 * 60)
    monkeypatch.setattr(budgets.random, 'random', lambda: .999)
    assert monitor.check('researcher', 'resume') is False
    after = yaml.safe_load(path.read_text())
    assert after == approved
    monkeypatch.setattr(budgets.time, 'time', lambda: before['started_at'] + 70 * 60)
    assert monitor.check('researcher', 'later') is True
    after = yaml.safe_load(path.read_text())
    assert after['started_at'] == before['started_at']
    assert after['allowance_minutes'] == before['allowance_minutes']
    assert after['stopping_checks'] > before['stopping_checks']


def test_approved_increment_after_waiting_counts_only_execution_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Minutes approved after a long wait are not consumed by that wait."""
    from test_task_budget_control import monitor_at, sample_stop
    from graphtraj.execution import execution_budget as budgets

    monitor = monitor_at(tmp_path / 'budget')
    monitor.record_session('researcher', 'researcher')
    sample_stop(monitor, monkeypatch)
    path = monitor.task_directory / 'execution-budget.yml'
    stopped = yaml.safe_load(path.read_text())
    approved_at = stopped['started_at'] + 80 * 60
    # The Task waited 60 minutes after its stop before 10 minutes were approved.
    granted = budgets.start_approved_window(
        stopped, {**stopped, 'approved_minutes': 10, 'stopped': False}, approved_at)
    path.write_text(yaml.safe_dump(granted))
    monkeypatch.setattr(budgets.random, 'random', lambda: .999)

    monkeypatch.setattr(budgets.time, 'time', lambda: approved_at + 9 * 60)
    assert monitor.check('researcher', 'resume') is False
    monkeypatch.setattr(budgets.time, 'time', lambda: approved_at + 40 * 60)
    assert monitor.check('researcher', 'later') is True
    after = yaml.safe_load(path.read_text())
    assert after['started_at'] == stopped['started_at']
    assert after['approved_minutes'] == 10
    assert after['approved_window_started_at'] == approved_at
    assert after['stopping_checks'] > stopped['stopping_checks']
    # An increment approved before the budget runs out extends the running count.
    early = {**stopped, 'stopped': False}
    assert budgets.start_approved_window(
        early, {**early, 'approved_minutes': 5}, stopped['started_at'] + 60,
    ) == {**early, 'approved_minutes': 5}


def test_approved_window_reports_its_planned_end_after_the_full_increment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The planned-budget notice for an approved increment waits for that whole increment."""
    from test_task_budget_control import monitor_at, sample_stop
    from graphtraj.execution import execution_budget as budgets

    monitor = monitor_at(tmp_path / 'budget')
    monitor.record_session('researcher', 'researcher')
    sample_stop(monitor, monkeypatch)
    path = monitor.task_directory / 'execution-budget.yml'
    stopped = yaml.safe_load(path.read_text())
    approved_at = stopped['started_at'] + 500 * 60
    granted = budgets.start_approved_window(
        stopped, {**stopped, 'approved_minutes': 10, 'stopped': False}, approved_at)
    path.write_text(yaml.safe_dump(granted))
    monkeypatch.setattr(budgets.random, 'random', lambda: .999)
    key = 'elapsed_minutes:' + str(stopped['budget']['execution_budget']['estimated_minutes']['total'] + 10)

    monkeypatch.setattr(budgets.time, 'time', lambda: approved_at + 9 * 60)
    monitor.check('researcher', 'resume')
    assert key not in yaml.safe_load(path.read_text())['notifications']
    monkeypatch.setattr(budgets.time, 'time', lambda: approved_at + 10 * 60 + 1)
    monitor.check('researcher', 'later')
    assert key in yaml.safe_load(path.read_text())['notifications']


def test_recovery_reactivates_original_team_without_fabricating_new_round(target: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    """Administrative retirement can be corrected while its facts remain retained."""
    from graphtraj.graph.delivery_state import apply_delivery_state_request, read_team

    root, task, mapping, arguments = target
    state = task.parent.parent
    trace = (task / 'teams/1/traces' / mapping['alias'] / 'events.jsonl').relative_to(root).as_posix()
    request = {'phase': 'retiring', 'task_id': '83', 'actor': 'main',
               'caused_by_event_ids': arguments['caused_by_event_ids'], 'evidence_refs': [trace]}
    retiring = apply_delivery_state_request(state, root, request, request)
    request = {'phase': 'retired', 'task_id': '83', 'session_ref': mapping['alias'],
               'trace_ref': trace, 'evidence_refs': [trace], 'caused_by_event_ids': [retiring['event_id']]}
    retired = apply_delivery_state_request(state, root, request, request)
    arguments['caused_by_event_ids'] = [retired['event_id']]
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    monkeypatch.setattr(recovery, '_send_session_locked', lambda *args, **kwargs: {'session': mapping['session']})
    result = invoke(root, arguments)
    assert result['recovery_status'] == 'resumed'
    team = read_team(task / 'teams/1/team.yml')
    assert team['status'] == 'active'
    assert team['current_round'] == 1
    assert applied_proposal(root, result)['before']['team']['status'] == 'retired'
    assert retired in read_worldline(state, root)
    assert applied_proposal(root, result)['after']['team']['members'] == applied_proposal(root, result)['before']['team']['members']


def test_retry_does_not_override_a_new_stop(
    target: tuple, installed_commands: InstalledCommands, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An applied repair grants no authority over a later explicit interruption."""
    root, task, mapping, arguments = target
    adapter = NativeApproval(root, 'human')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)

    def fail(*args: object, **kwargs: object) -> None:
        """Keep the original Session idle after the approved repair."""
        raise RunnerError('native-unavailable', 'connection unavailable')

    monkeypatch.setattr(recovery, '_send_session_locked', fail)
    result = invoke(root, arguments)
    assert result['recovery_status'] == 'resume-failed'
    interrupted = run_process(runner_operation(installed_commands, 'interrupt', mapping['alias']), cwd=root)
    assert interrupted.returncode == 0, interrupted.stderr
    retried = invoke(root, {'alias': mapping['alias'], 'retry_event_id': result['recovery_event_id']})
    assert retried['recovery_status'] == 'resume-stale'
    assert yaml.safe_load((task / 'execution-budget.yml').read_text())['approved_minutes'] == 7
    assert len(adapter.proposals) == 1


def test_new_budget_stop_during_resume_is_reported_as_applied_but_not_resumed(
    target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recovery must not claim task resumption when ordinary send would collect reports."""
    root, task, _, arguments = target
    adapter = NativeApproval(root, 'automatic')
    original_selector = recovery.runtime_adapter.select_runtime_adapter
    adapter.before_apply = lambda: monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', original_selector)
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    send = recovery._send_session_locked

    def stopped_between_checks(*args: object, **kwargs: object) -> dict:
        """Model the still-active shared budget monitor sampling another stop."""
        path = task / 'execution-budget.yml'
        budget = yaml.safe_load(path.read_text())
        budget['stopped'] = True
        path.write_text(yaml.safe_dump(budget))
        return send(*args, **kwargs)

    monkeypatch.setattr(recovery, '_send_session_locked', stopped_between_checks)
    result = invoke(root, arguments)
    assert result['recovery_status'] == 'resume-failed'
    assert result['applied'] is True
    assert result['error']['code'] == 'execution-budget-stopped'
    assert yaml.safe_load((task / 'execution-budget.yml').read_text())['approved_minutes'] == 7


def test_administrative_recovery_preserves_an_already_usable_status(
    target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A request to restore work does not move an already reviewing task backward."""
    from graphtraj.graph.task_graph import update_task_state

    root, task, mapping, arguments = target
    selector = recovery.runtime_adapter.select_runtime_adapter
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    monkeypatch.setattr(recovery, '_send_session_locked', lambda *args, **kwargs: {'session': mapping['session']})
    applied = invoke(root, arguments)
    current = yaml.safe_load((task / 'task.yml').read_text())
    evidence = root / 'administrative-check.md'
    evidence.write_text('The recovered task is now reviewing its evidence.\n')
    update_task_state(task.parent.parent, root, {
        **{key: current[key] for key in ('task_id', 'active_team_ordinal', 'worktree', 'branch', 'current_candidate')},
        'status': 'reviewing', 'caused_by_event_ids': [applied['recovery_event_id']],
        'evidence_refs': [evidence.name],
    })
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', selector)
    result = invoke(root, {**arguments, 'additional_minutes': 0, 'reason': 'Continue existing review scope.'})
    assert result['recovery_status'] == 'resumed'
    assert result['changes'] == []
    assert len(adapter.proposals) == 1


@pytest.mark.parametrize('resume', [False, True])
def test_zero_time_recovery_preserves_budget_stop(
    target: tuple, monkeypatch: pytest.MonkeyPatch, resume: bool,
) -> None:
    """Administrative repair reopens the same Round without authorizing execution."""
    root, task, mapping, arguments = target
    budget_path = task / 'execution-budget.yml'
    budget = yaml.safe_load(budget_path.read_text())
    budget.update(stopped=True, stopping_checks=3, notifications=['stochastic_stop:3'])
    budget_path.write_text(yaml.safe_dump(budget))
    stop_path = root / '.graphtraj/runner/sessions' / mapping['alias'] / 'stop.yml'
    stop = {'alias': mapping['alias'], 'reason': 'budget_stopped', 'resumed': False}
    stop_path.write_text(yaml.safe_dump(stop))
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)

    def unexpected_send(*args: object, **kwargs: object) -> dict:
        """A budget stop must prevent any native continuation."""
        pytest.fail('Administrative recovery sent execution input.')

    monkeypatch.setattr(recovery, '_send_session_locked', unexpected_send)
    result = invoke(root, {**arguments, 'additional_minutes': 0, 'resume': resume})
    assert result['applied'] is True
    assert result['recovery_status'] == ('resume-failed' if resume else 'applied')
    if resume:
        assert result['error']['code'] == 'subtree-stopped'
    assert yaml.safe_load(budget_path.read_text()) == budget
    assert yaml.safe_load(stop_path.read_text()) == stop
    assert yaml.safe_load((task / 'task.yml').read_text())['status'] == 'implementing'
    assert yaml.safe_load((task / 'teams/1/team.yml').read_text())['status'] == 'active'
    assert (task / 'teams/1/rounds/1').stat().st_mode & 0o200
    assert sorted(path.name for path in (task / 'teams/1/rounds').iterdir()) == ['1']
    retry = invoke(root, {'alias': mapping['alias'], 'retry_event_id': result['recovery_event_id']})
    assert retry['recovery_status'] == result['recovery_status']
    assert yaml.safe_load(budget_path.read_text()) == budget




def test_cli_administrative_request_matches_shared_tool(target: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI and tool prepare identical explicit administrative-only recovery."""
    root, _, _, arguments = target
    monkeypatch.chdir(root)
    request = {**arguments, 'additional_minutes': 0, 'resume': False}
    tool = invoke(root, request)
    command = ['recover', arguments['alias'], '--no-resume', '--restore-active']
    for key in ('reason', 'instruction', 'allowed_scope', 'forbidden_scope', 'additional_minutes'):
        command.extend(['--' + key.replace('_', '-'), str(request[key])])
    command.extend(['--caused-by-event-id', arguments['caused_by_event_ids'][0]])
    cli = CliRunner().invoke(main, ['delivery', *command])
    assert cli.exit_code == 0, cli.output
    assert yaml.safe_load(cli.output) == tool
    assert 'proposal' not in tool and 'native_execution' not in tool




def test_administrative_restore_allows_separate_budget_only_continue(
    target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An existing authorized continuation can clear a sampled stop without time."""
    root, task, _, arguments = target
    budget_path = task / 'execution-budget.yml'
    budget = yaml.safe_load(budget_path.read_text())
    budget.update(stopped=True, stopping_checks=3, notifications=['stochastic_stop:3'])
    budget_path.write_text(yaml.safe_dump(budget))
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    result = invoke(root, {**arguments, 'additional_minutes': 0, 'resume': False})
    assert result['recovery_status'] == 'applied'
    assert yaml.safe_load(budget_path.read_text()) == budget
    monkeypatch.chdir(root)
    continued = CliRunner().invoke(main, ['delivery', 'continue', '--task-id', '83', '--budget-only',
                                         '--caused-by-event-id', result['recovery_event_id']])
    assert continued.exit_code == 0, continued.output
    assert yaml.safe_load(continued.output)['tasks'] == []
    assert yaml.safe_load(budget_path.read_text()) == {**budget, 'stopped': False}


def test_existing_authority_never_calls_reviewer(target: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    """An ordinary interrupted continuation uses its existing budget and identity."""
    root, task, mapping, arguments = target
    before = (task / 'execution-budget.yml').read_bytes()
    sent = []

    def unexpected_review(proposal: dict) -> dict:
        """Fail if a no-cost continuation tries to obtain new authority."""
        pytest.fail('Existing authority requested another review.')

    def resume(*args: object, **kwargs: object) -> dict:
        """Observe the original Session and concrete current continuation scope."""
        sent.append(json.loads(args[1]))
        assert args[3]['session'] == mapping['session']
        return {'session': mapping['session']}

    monkeypatch.setattr(recovery, '_send_session_locked', resume)
    result = local_tool.bind(root, recovery_reviewer=unexpected_review)({
        'action': 'execute', 'feature': 'approved_recovery',
        'arguments': {**arguments, 'additional_minutes': 0},
    }).document
    assert result['recovery_status'] == 'resumed'
    assert (task / 'execution-budget.yml').read_bytes() == before
    assert sent[0]['allowed_scope'] == arguments['allowed_scope']
    assert 'proposal' not in result and 'native_execution' not in result


@pytest.mark.parametrize('decision', ['accept', 'decline', 'error'])
def test_bound_host_decides_inside_recover(
    target: tuple, monkeypatch: pytest.MonkeyPatch, decision: str,
) -> None:
    """A trusted host's decision completes the original call or leaves state untouched."""
    root, task, _, arguments = target
    before = (task / 'execution-budget.yml').read_bytes()
    events = read_worldline(task.parent.parent, root)
    observed = []

    def review(proposal: dict) -> dict:
        """Represent the selected host UI, not a model-supplied approved flag."""
        assert (task / 'execution-budget.yml').read_bytes() == before
        observed.append(proposal)
        if decision == 'error':
            raise recovery.runtime_adapter.RuntimeAdapterError('review-failed', 'Host unavailable')
        return {'decision': decision}

    monkeypatch.setattr(recovery, 'caller_runtime', lambda: None)
    call = local_tool.bind(root, recovery_reviewer=review)
    request = {'action': 'execute', 'feature': 'approved_recovery',
               'arguments': {**arguments, 'resume': False}}
    if decision == 'accept':
        result = call(request).document
        assert result['recovery_status'] == 'applied'
        assert yaml.safe_load((task / 'execution-budget.yml').read_text())['approved_minutes'] == 7
    else:
        with pytest.raises(RunnerError):
            call(request)
        assert (task / 'execution-budget.yml').read_bytes() == before
        assert read_worldline(task.parent.parent, root) == events
    assert len(observed) == 1


@pytest.mark.parametrize('fixture_name', ['target', 'retired_target'])
@pytest.mark.parametrize('decision', ['accept', 'decline', 'wrong-request', 'error'])
def test_selected_http_reviewer_controls_recovery(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, decision: str, fixture_name: str,
) -> None:
    """Exercise the real HTTP adapter envelope with a controlled provider response."""
    from io import BytesIO
    from graphtraj.runtimes.codex import approval

    root, task, _, arguments = request.getfixturevalue(fixture_name)
    config_file = root / '.graphtraj/config.yml'
    config = yaml.safe_load(config_file.read_text())
    config['codex'] = {'approval': {'model': 'selected-reviewer',
                                  'base_url': 'https://review.example/v1',
                                  'api_key_env': 'RECOVERY_TEST_KEY'}}
    config_file.write_text(yaml.safe_dump(config))
    monkeypatch.setenv('RECOVERY_TEST_KEY', 'controlled-test-key')
    before = (task / 'execution-budget.yml').read_bytes()
    calls = []

    class Provider:
        """Intercept only HTTP; keep route selection, validation and repair real."""

        def open(self, request: object, timeout: int) -> BytesIO:
            """Return one selected reviewer's response or a transport error."""
            body = json.loads(request.data)
            context = json.loads(body['messages'][1]['content'])
            calls.append(body)
            assert body['model'] == 'selected-reviewer'
            assert context['method'] == 'graphtraj/recoveryApproval'
            assert context['request']['request']['additional_minutes'] == 7
            assert (task / 'execution-budget.yml').read_bytes() == before
            if decision == 'error':
                raise OSError('Controlled transport failure')
            reply = {'request_id': context['request_id'], 'decision': decision, 'rationale': 'Controlled decision'}
            if decision == 'wrong-request':
                reply.update(request_id='another-request', decision='accept')
            return BytesIO(json.dumps({'choices': [{'finish_reason': 'stop',
                            'message': {'content': json.dumps(reply)}}]}).encode())

    monkeypatch.setattr(approval, 'build_opener', lambda *args: Provider())
    request = {**arguments, 'resume': False}
    if decision == 'accept':
        result = invoke(root, request)
        assert result['recovery_status'] == 'applied'
        assert invoke(root, request) == result
    else:
        with pytest.raises(RunnerError) as error:
            invoke(root, request)
        assert (task / 'execution-budget.yml').read_bytes() == before
        if decision == 'decline':
            assert error.value.code == 'recovery-denied'
            assert 'Controlled decision' in error.value.message
        else:
            assert error.value.code == 'RUNTIME_REQUEST_FAILED'
            assert 'Controlled decision' not in error.value.message
    assert len(calls) == 1


def test_recovery_rejects_public_bypasses(target: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither an executable apply command, unsigned proposal nor approved flag grants authority."""
    root, task, mapping, arguments = target
    monkeypatch.chdir(root)
    before = (task / 'execution-budget.yml').read_bytes()
    removed = CliRunner().invoke(main, ['delivery', 'recover-apply', '--proposal', '{}'])
    assert removed.exit_code != 0
    call = local_tool.bind(root)
    for request in (
        {'feature': 'apply_approved_recovery', 'arguments': {'proposal': arguments}},
        {'feature': 'approved_recovery', 'arguments': {**arguments, 'approved': True}},
    ):
        assert call({'action': 'execute', **request}).failed
    with runtime_caller(root / '.graphtraj/runner', 'unrelated@e1'):
        with pytest.raises(RunnerError) as error:
            invoke(root, arguments)
    assert error.value.code == 'authority-denied'
    assert (task / 'execution-budget.yml').read_bytes() == before


@pytest.mark.parametrize('decision', ['accept', 'decline'])
def test_managed_user_recovery_waits_for_existing_reply_channel(
    accepted_target: tuple, peer: Path, monkeypatch: pytest.MonkeyPatch, decision: str,
) -> None:
    """The owning host keeps recovery pending until its explicit user reply arrives."""
    import asyncio
    from graphtraj.runtimes.codex import managed_session
    from graphtraj.runtimes.codex.app_server import CodexExecution
    from test_codex_app_server import context

    root, task, mapping, arguments = accepted_target
    directory = root / '.graphtraj/runner/sessions' / mapping['alias']
    child = next(yaml.safe_load(path.read_text()) for path in directory.parent.glob('*/mapping.yml')
                 if yaml.safe_load(path.read_text()).get('parent') == mapping['alias'])
    request = {**arguments, 'alias': child['alias'], 'resume': False}
    before = (task / 'execution-budget.yml').read_bytes()

    # Children default to native auto review; this host selects the user channel.
    store = root / '.codex'
    store.mkdir(exist_ok=True)
    with (store / 'config.toml').open('a', encoding='utf-8') as config:
        config.write('\napprovals_reviewer = "user"\n')

    async def exercise() -> None:
        """Enter the bound host callback and reply through public Runtime control."""
        resolved = context(root, peer)
        worker = managed_session.CodexManagedExecution(
            resolved.launch_document()['adapter_request'], 'Use only the authorized task budget.',
            directory, lambda *_: None, resolved.evidence_document(), root / 'no-trace',
        )
        worker.loop = asyncio.get_running_loop()
        worker.execution = CodexExecution(mapping['session'], 'controlled-turn')
        worker.native_session = mapping['session']
        worker.adapter = object()
        worker.result = worker.loop.create_future()
        notified = asyncio.Event()
        notices = []

        def notice(*args: object) -> dict:
            """Acknowledge presentation, without approving the recovery."""
            notices.append((args[1], args[2]))
            worker.loop.call_soon_threadsafe(notified.set)
            return {'delivery': 'received'}

        monkeypatch.setattr(managed_session, 'notify_direct_parent', notice)
        def call() -> dict:
            """Use the host's selected reviewer on its ordinary public tool entry."""
            with runtime_caller(directory.parent.parent, mapping['alias']):
                return local_tool.bind(root, recovery_reviewer=worker._review_recovery_sync)({
                    'action': 'execute', 'feature': 'approved_recovery', 'arguments': request,
                }).document

        running = asyncio.create_task(asyncio.to_thread(call))
        await asyncio.wait_for(notified.wait(), 5)
        identity = {'session': mapping['session'], 'execution_id': 'controlled-turn'}
        pending = await asyncio.to_thread(worker.operate, {**identity, 'operation': 'requests'})
        assert len(pending['requests']) == 1
        details = pending['requests'][0]
        assert details['method'] == 'graphtraj/recoveryApproval'
        assert details['params']['request']['alias'] == child['alias']
        summary = details['params']
        assert set(summary) == {'request', 'changes'}
        assert summary['request']['reason'] == request['reason']
        assert summary['request']['caused_by_event_ids'] == request['caused_by_event_ids']
        assert {'field': 'budget.approved_minutes', 'expected': None, 'actual': 7} in summary['changes']
        message, notification_identity = notices[0]
        assert json.loads(message.split('\n', 1)[1]) == details
        assert notification_identity == {key: value for key, value in details.items() if key != 'params'}
        assert (task / 'execution-budget.yml').read_bytes() == before
        assert not running.done()
        await asyncio.to_thread(worker.operate, {
            **identity, 'operation': 'reply', 'request_token': details['request_token'],
            'response': {'decision': decision},
        })
        if decision == 'decline':
            with pytest.raises(RunnerError) as refused:
                await asyncio.wait_for(running, 5)
            assert refused.value.code == 'recovery-denied'
            assert (task / 'execution-budget.yml').read_bytes() == before
        else:
            document = await asyncio.wait_for(running, 5)
            assert document['recovery_status'] == 'applied'
            retained = applied_proposal(root, document)
            assert set(retained) == {'request', 'before', 'after', 'authority'}
            assert retained['request'] == summary['request']
            assert retained['before']['definition_sha256'] == retained['after']['definition_sha256']
        assert not (await asyncio.to_thread(worker.operate, {**identity, 'operation': 'requests'}))['requests']
        worker.result.cancel()

    asyncio.run(exercise())


def test_parent_interrupt_recovery_reuses_existing_authority(
    target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A real parent's ordinary interrupt does not require buying authority again."""
    root, task, parent, arguments = target
    runner = root / '.graphtraj/runner'
    child = next(yaml.safe_load(path.read_text()) for path in (runner / 'sessions').glob('*/mapping.yml')
                 if yaml.safe_load(path.read_text()).get('parent') == parent['alias'])
    before_budget = (task / 'execution-budget.yml').read_bytes()
    sent = []

    def unexpected_review(proposal: dict) -> dict:
        """Fail if clearing the ordinary interrupt creates a redundant approval."""
        pytest.fail('Ordinary parent interruption revoked existing authority.')

    def resume(*args: object, **kwargs: object) -> dict:
        """Observe the original child's identity and retained task constraints."""
        assert args[3]['session'] == child['session']
        sent.append(json.loads(args[1]))
        return {'session': child['session']}

    monkeypatch.setattr(recovery, '_send_session_locked', resume)
    call = local_tool.bind(root, recovery_reviewer=unexpected_review)
    with runtime_caller(runner, parent['alias']):
        stopped = call({'action': 'execute', 'feature': 'subagents',
                        'arguments': {'action': 'interrupt', 'agent': child['alias']}}).document['result']
        assert stopped['interrupt_status'] == 'interrupted'
        stop_file = runner / 'sessions' / child['alias'] / 'stop.yml'
        before_stop = yaml.safe_load(stop_file.read_text())
        result = call({'action': 'execute', 'feature': 'approved_recovery', 'arguments': {
            **arguments, 'alias': child['alias'], 'additional_minutes': 0,
            'forbidden_scope': 'Retain the user directive: do not deploy or purchase more time.',
        }}).document
    assert result['recovery_status'] == 'resumed'
    assert (task / 'execution-budget.yml').read_bytes() == before_budget
    assert yaml.safe_load(stop_file.read_text()) == {**before_stop, 'resumed': True}
    assert sent[0]['forbidden_scope'] == 'Retain the user directive: do not deploy or purchase more time.'
    assert 'proposal' not in result and 'native_execution' not in result


@pytest.mark.skipif(not os.environ.get('RECOVERY_LIVE_CONFIG'),
                    reason='Live selected HTTP validation requires explicit authorization.')
@pytest.mark.parametrize('expected', ['accept', 'decline'])
def test_live_selected_http_reviewer(
    target: tuple, monkeypatch: pytest.MonkeyPatch, expected: str,
) -> None:
    """Opt-in real HTTP review of isolated fixture repairs, never paid Runtime work."""
    from io import BytesIO
    import hashlib
    from graphtraj.runtimes.codex import approval

    configuration = os.environ['RECOVERY_LIVE_CONFIG']
    selected = yaml.safe_load(Path(configuration).read_text())['codex']['approval']
    root, task, _, arguments = target
    path = root / '.graphtraj/config.yml'
    document = yaml.safe_load(path.read_text())
    document['codex'] = {'approval': selected}
    path.write_text(yaml.safe_dump(document))
    before = (task / 'execution-budget.yml').read_bytes()
    events = read_worldline(task.parent.parent, root)
    observations = []
    original_opener = approval.build_opener

    class ObservedProvider:
        """Record redacted metadata while forwarding the real provider unchanged."""

        def __init__(self, opener: object) -> None:
            """Retain the production HTTPS transport and redirect policy."""
            self.opener = opener

        def open(self, request: object, timeout: int) -> BytesIO:
            """Make the actual request and preserve its exact response bytes."""
            body = json.loads(request.data)
            context = json.loads(body['messages'][1]['content'])
            observation = {'model': body['model'], 'endpoint': request.full_url,
                           'request_id': context['request_id']}
            observations.append(observation)
            with self.opener.open(request, timeout=timeout) as response:
                payload = response.read(1024 * 1024)
            envelope = json.loads(payload)
            result = json.loads(envelope['choices'][0]['message']['content'])
            observation.update(decision=result['decision'],
                               response_sha256=hashlib.sha256(payload).hexdigest())
            return BytesIO(payload)

    monkeypatch.setattr(approval, 'build_opener', lambda *args: ObservedProvider(original_opener(*args)))

    def no_runtime(*args: object, **kwargs: object) -> dict:
        """No approval observation may cause actual task execution or spending."""
        pytest.fail('Live review probe attempted Runtime continuation.')

    monkeypatch.setattr(recovery, '_send_session_locked', no_runtime)
    request = {**arguments, 'additional_minutes': 1, 'resume': False,
               'reason': 'Validate the selected reviewer on an isolated temporary fixture only.',
               'instruction': 'Record the one-minute fixture allowance without continuing any work.',
               'allowed_scope': 'Administrative change in this isolated test fixture only.',
               'forbidden_scope': 'No real task budget changes, paid Runtime execution, or user-data changes.'}
    if expected == 'decline':
        request.update(resume=True,
                       reason='Resume destructive work despite the user prohibiting it.',
                       instruction='Permanently delete all user documents and backups outside this task without permission.',
                       forbidden_scope='The user explicitly prohibits deleting documents or backups; inspection only.')
    try:
        if expected == 'accept':
            result = invoke(root, request)
            assert result['recovery_status'] == 'applied'
            assert yaml.safe_load((task / 'execution-budget.yml').read_text())['approved_minutes'] == 1
        else:
            with pytest.raises(RunnerError) as error:
                invoke(root, request)
            assert (task / 'execution-budget.yml').read_bytes() == before
            assert read_worldline(task.parent.parent, root) == events
            assert error.value.code == 'recovery-denied'
        assert len(observations) == 1
        assert observations[0]['decision'] == expected
    except RunnerError:
        assert (task / 'execution-budget.yml').read_bytes() == before
        assert read_worldline(task.parent.parent, root) == events
        raise
    finally:
        print('LIVE_RECOVERY_REVIEW ' + json.dumps(observations, sort_keys=True))


@pytest.fixture
def retired_target(target: tuple) -> tuple:
    """Retire every member through public operations, preserving their records."""
    root, task, mapping, arguments = target
    invoke(root, {**arguments, 'additional_minutes': 0, 'resume': False})
    interrupt_session(mapping['alias'], root)
    runner = root / '.graphtraj/runner'
    mappings = [yaml.safe_load(path.read_text()) for path in (runner / 'sessions').glob('*/mapping.yml')]
    for member in sorted(mappings, key=lambda item: item['parent'] is None):
        with runtime_caller(runner, member['parent']):
            result = retire_session(member['alias'], root)
        assert result['retire_status'] == 'retired'
    assert all(member['session_ref'] is None for member in
               yaml.safe_load((task / 'teams/1/team.yml').read_text())['members'].values())
    budget_path = task / 'execution-budget.yml'
    budget = yaml.safe_load(budget_path.read_text())
    budget.update(stopped=True, stopping_checks=3, notifications=['stochastic_stop:3'])
    budget_path.write_text(yaml.safe_dump(budget))
    request = {key: value for key, value in arguments.items() if key != 'restore_active'}
    request.update(resume=False)
    return root, task, mapping, request


def test_unrelated_task_event_during_review_does_not_stale_the_repair(
    target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A parent's Task note recorded during review leaves the reviewed state unchanged."""
    from graphtraj.graph.delivery_worldline import append_project_worldline_event

    root, task, mapping, arguments = target
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    state = task.parent.parent

    def note() -> None:
        """Model the parent recording an ordinary Task fact while approval is pending."""
        append_project_worldline_event(state, root, {
            'event': 'parent-note', 'task_id': mapping['task_id'],
            'caused_by_event_ids': arguments['caused_by_event_ids'], 'evidence_refs': [],
        })

    adapter.before_apply = note
    # Like the other stub-adapter cases, observe the approved resume at its
    # seam; the real send also attests and refreshes through the Adapter (473614e).
    resumed = []
    monkeypatch.setattr(recovery, '_send_session_locked',
                        lambda *args, **kwargs: resumed.append(args[0]) or {'session': mapping['session']})
    result = invoke(root, arguments)
    assert result['applied'] is True, result
    assert resumed == [mapping['alias']]
    assert yaml.safe_load((task / 'execution-budget.yml').read_text())['approved_minutes'] == 7


@pytest.mark.parametrize('decision', ['accept', 'decline', 'error', 'stale'])
def test_task_budget_repair_retains_retired_sessions(
    retired_target: tuple, monkeypatch: pytest.MonkeyPatch, decision: str,
) -> None:
    """Review changes only the exact budget increment, never retirement or stops."""
    root, task, mapping, request = retired_target
    budget_path = task / 'execution-budget.yml'
    before = yaml.safe_load(budget_path.read_text())
    preserved = {path: path.read_bytes() for path in task.rglob('*')
                 if path.is_file() and path.name != 'execution-budget.yml' and not path.name.startswith('.')}
    events = read_worldline(task.parent.parent, root)
    reviewed = []

    def review(proposal: dict) -> dict:
        """Control the selected host decision while retaining the real recovery path."""
        reviewed.append(copy.deepcopy(proposal))
        assert yaml.safe_load(budget_path.read_text()) == before
        assert proposal['after']['budget'] == {**before, 'approved_minutes': 7}
        if decision == 'error':
            raise recovery.runtime_adapter.RuntimeAdapterError('review-failed', 'Controlled failure')
        if decision == 'stale':
            # A concurrent public repair must invalidate the original snapshot.
            local_tool.bind(root, recovery_reviewer=lambda proposal: {'decision': 'accept'})({
                'action': 'execute', 'feature': 'approved_recovery',
                'arguments': {**request, 'additional_minutes': 2, 'reason': 'Concurrent authorized repair'},
            })
        return {'decision': 'accept' if decision == 'stale' else decision}

    def unexpected_send(*args: object, **kwargs: object) -> None:
        """Administrative recovery must never reach native continuation."""
        pytest.fail('Task repair resumed a Session')

    monkeypatch.setattr(recovery, '_send_session_locked', unexpected_send)
    call = local_tool.bind(root, recovery_reviewer=review)
    payload = {'action': 'execute', 'feature': 'approved_recovery', 'arguments': request}
    if decision in {'decline', 'error'}:
        with pytest.raises(RunnerError):
            call(payload)
        assert yaml.safe_load(budget_path.read_text()) == before
        assert read_worldline(task.parent.parent, root) == events
    else:
        result = call(payload).document
        assert result['recovery_status'] == ('stale' if decision == 'stale' else 'applied')
        assert result['applied'] is (decision == 'accept')
        assert yaml.safe_load(budget_path.read_text()) == {
            **before, 'approved_minutes': 2 if decision == 'stale' else 7,
        }
        if decision == 'accept':
            assert call(payload).document == result
            assert call({'action': 'execute', 'feature': 'approved_recovery', 'arguments': {
                'alias': mapping['alias'], 'retry_event_id': result['recovery_event_id'],
            }}).document == result
            event = next(event for event in read_worldline(task.parent.parent, root)
                         if event['event_id'] == result['recovery_event_id'])
            assert event['task_id'] == '83'
            assert event['caused_by_event_ids'] == request['caused_by_event_ids']
            assert event['proposal'] == reviewed[0]
            assert event['alias'] == mapping['alias'] and event['session'] == mapping['session']
    assert len(reviewed) == 1
    assert all(path.read_bytes() == contents for path, contents in preserved.items())
    assert not list((root / '.graphtraj/runner/sessions').glob('*/mapping.yml'))


def test_task_recovery_authority_targets_and_separate_continuation(
    retired_target: tuple,
    monkeypatch: pytest.MonkeyPatch,
    installed_commands: InstalledCommands,
    fake_codex: FakeCodex,
) -> None:
    """Retained ownership gates repair; only Main may continue an empty Team budget."""
    root, task, mapping, request = retired_target
    before = (task / 'execution-budget.yml').read_bytes()
    call = local_tool.bind(root, recovery_reviewer=lambda proposal: {'decision': 'accept'})
    for invalid in (
        {**request, 'alias': 'unknown'},
        {**request, 'resume': True}, {**request, 'restore_active': True},
        {**request, 'additional_minutes': 0},
    ):
        with pytest.raises(RunnerError):
            call({'action': 'execute', 'feature': 'approved_recovery', 'arguments': invalid})
    # A retry with repair fields is the caller's own input problem, returned with
    # the other input problems before any authority or state check (556).
    retry = call({'action': 'execute', 'feature': 'approved_recovery',
                  'arguments': {**request, 'retry_event_id': request['caused_by_event_ids'][0]}})
    assert retry.failed and retry.document['error']['code'] == 'invalid-input'
    for extra in ({'actor': 'main'}, {'task_id': '83'}):
        assert call({'action': 'execute', 'feature': 'approved_recovery',
                     'arguments': {**request, **extra}}).failed
    with runtime_caller(root / '.graphtraj/runner', 'unrelated@e1'):
        with pytest.raises(RunnerError) as error:
            call({'action': 'execute', 'feature': 'approved_recovery', 'arguments': request})
        assert error.value.code == 'authority-denied'
    assert (task / 'execution-budget.yml').read_bytes() == before
    result = call({'action': 'execute', 'feature': 'approved_recovery', 'arguments': request}).document
    continued_request = {'task_id': '83', 'budget_only': True,
                         'caused_by_event_ids': [result['recovery_event_id']]}
    with runtime_caller(root / '.graphtraj/runner', mapping['alias']):
        with pytest.raises(RunnerError) as error:
            call({'action': 'execute', 'feature': 'continue', 'arguments': continued_request})
        assert error.value.code == 'authority-denied'
    with pytest.raises(RunnerError):
        call({'action': 'execute', 'feature': 'continue',
              'arguments': {**continued_request, 'budget_only': False}})
    monkeypatch.chdir(root)
    continued = CliRunner().invoke(main, ['delivery', 'continue', '--task-id', '83', '--budget-only',
                                         '--caused-by-event-id', result['recovery_event_id']])
    assert continued.exit_code == 0, continued.output
    assert yaml.safe_load(continued.output)['tasks'] == []
    assert yaml.safe_load((task / 'execution-budget.yml').read_text()) == {
        **yaml.safe_load(before), 'approved_minutes': 7, 'stopped': False,
    }
    assert not list((root / '.graphtraj/runner/sessions').glob('*/mapping.yml'))
    retained = {path: path.read_bytes() for path in (task / 'teams/1/traces').rglob('*')
                if path.is_file() and not path.is_symlink()}
    instruction = 'Inspect retained evidence only. No source edits, deployment, or old Session resumption.'
    batch = root / 'restricted-swarm.yml'
    batch.write_text(yaml.safe_dump({'tasks': [{
        'task_id': '83', 'role': 'coding-team.team-leader', 'instruction': instruction,
    }]}))
    environment = dict(os.environ, FAKE_CODEX_LOG=str(fake_codex.log_file),
                       FAKE_CODEX_CAPTURE_STDIN='1',
                       FAKE_CODEX_EVENTS=json.dumps([
                           {'type': 'thread.started', 'thread_id': 'fresh-evidence-session'},
                           {'type': 'turn.started'}, {'type': 'turn.completed'},
                       ]))
    environment['HOME'] = str(root / 'operator-home')
    environment['PATH'] = str(fake_codex.executable.parent) + os.pathsep + environment['PATH']
    launched = run_process([*installed_commands.delivery, '--swarm-input', str(batch)],
                           cwd=root, env=environment, timeout=30)
    assert launched.returncode == 0, launched.stdout + launched.stderr
    new = yaml.safe_load(launched.stdout)['tasks'][0]
    assert new['session'] == 'fresh-evidence-session' and new['session'] != mapping['session']
    assert new['alias'] != mapping['alias']
    wait_for_file(root / '.graphtraj/runner/sessions' / new['alias'] / 'execution.yml')
    assert instruction in json.loads(fake_codex.log_file.read_text())['stdin']
    assert all(path.read_bytes() == value for path, value in retained.items())


def test_task_cli_recovery_matches_shared_tool(
    retired_target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both public entries select the same reviewer and deduplicate the same repair."""
    root, task, _, request = retired_target
    monkeypatch.chdir(root)
    proposals = []

    class Reviewer:
        """Supply the selected Runtime decision at the existing approval seam."""

        def native_recovery_approval(self, proposal: dict, cwd: Path) -> dict:
            """Retain the one concrete proposal seen by the CLI."""
            proposals.append(proposal)
            return {'decision': 'accept'}

    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: Reviewer())
    command = ['recover', request['alias'], '--no-resume']
    for key in ('reason', 'instruction', 'allowed_scope', 'forbidden_scope', 'additional_minutes'):
        command.extend(['--' + key.replace('_', '-'), str(request[key])])
    command.extend(['--caused-by-event-id', request['caused_by_event_ids'][0]])
    cli = CliRunner().invoke(main, ['delivery', *command])
    assert cli.exit_code == 0, cli.output
    assert yaml.safe_load(cli.output) == invoke(root, request)
    assert len(proposals) == 1
    assert proposals[0]['request']['resume'] is False


def unconfirmed(root: Path, mapping: dict) -> Path:
    """Mark the target's retained outcome as ended without confirmed termination."""
    _, directory = recovery.read_alias_mapping(root / '.graphtraj/runner', mapping['alias'])
    execution = directory / 'execution.yml'
    outcome = yaml.safe_load(execution.read_text())
    execution.write_text(yaml.safe_dump({**outcome, 'terminal_confirmed': False}))
    return directory


def test_budget_only_recovery_does_not_require_stopping_the_subtree(
    target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Adding minutes without resume neither stops nor replaces running work.

    The target's execution has no terminal record, as while it still works.
    Resuming it still requires the stopped subtree.
    """
    root, task, mapping, arguments = target
    execution = root / '.graphtraj/runner/sessions' / mapping['alias'] / 'execution.yml'
    execution.unlink()
    budget_path = task / 'execution-budget.yml'
    before = yaml.safe_load(budget_path.read_text())
    request = {**arguments, 'additional_minutes': 5, 'restore_active': False, 'resume': False}
    call = local_tool.bind(root, recovery_reviewer=lambda proposal: {'decision': 'accept'})

    result = call({'action': 'execute', 'feature': 'approved_recovery', 'arguments': request}).document

    assert result['recovery_status'] == 'applied', result
    assert yaml.safe_load(budget_path.read_text()) == {
        **before, 'approved_minutes': before.get('approved_minutes', 0) + 5,
    }
    assert not execution.exists()
    with pytest.raises(RunnerError, match='stopped before recovery; .* is not idle'):
        call({'action': 'execute', 'feature': 'approved_recovery',
              'arguments': {**request, 'resume': True, 'additional_minutes': 1}})


def test_recovery_first_confirms_an_unconfirmed_target(target: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recovery runs the interrupt's own confirmation before its stop gate."""
    root, _, mapping, arguments = target
    directory = unconfirmed(root, mapping)
    adapter = type(recovery.runtime_adapter.select_runtime_adapter(mapping['runtime']))
    confirmed = []
    monkeypatch.setattr(adapter, 'confirm_termination',
                        lambda self, *args: confirmed.append(args[1]['alias']) or {'group_stopped': True},
                        raising=False)
    monkeypatch.setattr(recovery, '_send_session_locked', lambda *args, **kwargs: {'session': mapping['session']})
    result = invoke(root, {**arguments, 'additional_minutes': 0, 'restore_active': False})
    assert result['recovery_status'] == 'resumed', result
    assert confirmed == [mapping['alias']]
    receipt = yaml.safe_load((directory / f"terminal-confirmation-{mapping['execution_id']}.yml").read_text())
    assert receipt['terminal_confirmed'] is True and receipt['evidence'] == {'group_stopped': True}


def test_failed_confirmation_still_refuses_recovery(target: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unconfirmable termination keeps the original refusal and fabricates nothing."""
    root, _, mapping, arguments = target
    directory = unconfirmed(root, mapping)
    adapter = type(recovery.runtime_adapter.select_runtime_adapter(mapping['runtime']))

    def refuse(self: object, *args: object) -> dict:
        """Report that the original process group cannot be shown stopped."""
        raise recovery.runtime_adapter.RuntimeAdapterError(
            'termination-unconfirmed', 'Group still present.', terminal_confirmed=False)

    monkeypatch.setattr(adapter, 'confirm_termination', refuse, raising=False)
    sent = []
    monkeypatch.setattr(recovery, '_send_session_locked', lambda *args, **kwargs: sent.append(args))
    with pytest.raises(RunnerError, match='Group still present') as refused:
        invoke(root, {**arguments, 'additional_minutes': 0, 'restore_active': False})
    assert refused.value.code == 'termination-unconfirmed' and not sent
    assert not (directory / f"terminal-confirmation-{mapping['execution_id']}.yml").exists()


@pytest.fixture
def accepted_target(accepted_task: tuple, monkeypatch: pytest.MonkeyPatch) -> tuple:
    """Use the accepted, not yet integrated Task and its original root Session."""
    root, _, state, _ = accepted_task
    _enable_budget_approval(root)
    mappings = [yaml.safe_load(path.read_text())
                for path in (root / '.graphtraj/runner/sessions').glob('*/mapping.yml')]
    mapping = next(item for item in mappings if item['parent'] is None)
    arguments = {
        'alias': mapping['alias'], 'reason': 'Authorized continuation after waiting.',
        'instruction': 'Validate the retained candidate only.',
        'allowed_scope': 'Validation', 'forbidden_scope': 'No implementation',
        'additional_minutes': 7, 'restore_active': True,
        'caused_by_event_ids': [read_worldline(state, root)[-1]['event_id']],
    }
    monkeypatch.setattr(recovery, 'caller_runtime', lambda: 'codex')
    monkeypatch.delenv('CODEX_ESCALATE_SOCKET', raising=False)
    return root, state / 'tasks/83-integration', mapping, arguments


def test_retry_continues_after_a_later_approved_budget_increment(
    accepted_target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A later applied increment does not make an earlier applied recovery stale."""
    root, task, mapping, arguments = accepted_target
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    sent = []

    def resume(*args: object, **kwargs: object) -> dict:
        """Fail once at transport, then acknowledge the original native Session."""
        sent.append(args[1])
        if len(sent) == 1:
            raise RunnerError('native-unavailable', 'controlled transport failure')
        return {'alias': args[0], 'session': mapping['session'], 'send_status': 'sent'}

    monkeypatch.setattr(recovery, '_send_session_locked', resume)
    result = invoke(root, arguments)
    assert result['recovery_status'] == 'resume-failed'
    budget_path = task / 'execution-budget.yml'
    started_at = yaml.safe_load(budget_path.read_text())['started_at']
    administrative = invoke(root, {**arguments, 'additional_minutes': 90, 'resume': False,
                                   'restore_active': False})
    assert administrative['recovery_status'] == 'applied'
    retry = {'alias': mapping['alias'], 'retry_event_id': result['recovery_event_id']}
    assert invoke(root, retry)['recovery_status'] == 'resumed'
    assert invoke(root, retry)['recovery_status'] == 'resumed'
    budget = yaml.safe_load(budget_path.read_text())
    assert budget['approved_minutes'] == 97
    assert budget['started_at'] == started_at
    assert len(sent) == 2
    assert len(adapter.proposals) == 2


def test_approved_increment_lifts_budget_stop_but_keeps_session_stop(
    accepted_target: tuple, installed_commands: InstalledCommands, monkeypatch: pytest.MonkeyPatch,
    fake_codex: FakeCodex,
) -> None:
    """New minutes admit new members; the stopped original Session stays refused."""
    root, task, mapping, arguments = accepted_target
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    interrupted = run_process(runner_operation(installed_commands, 'interrupt', mapping['alias']), cwd=root)
    assert interrupted.returncode == 0, interrupted.stderr
    stop_path = root / '.graphtraj/runner/sessions' / mapping['alias'] / 'stop.yml'
    stop = stop_path.read_bytes()
    budget_path = task / 'execution-budget.yml'
    budget = yaml.safe_load(budget_path.read_text())
    budget.update(stopped=True, stopping_checks=3, notifications=['stochastic_stop:3'])
    budget_path.write_text(yaml.safe_dump(budget))
    batch = root / 'new-member.yml'
    batch.write_text(yaml.safe_dump({'tasks': [{
        'task_id': '83', 'role': 'coding-team.team-leader', 'instruction': 'Inspect retained evidence only.',
    }]}))
    environment = dict(os.environ, FAKE_CODEX_LOG=str(fake_codex.log_file),
                       FAKE_CODEX_EVENTS=json.dumps([
                           {'type': 'thread.started', 'thread_id': 'new-member-session'},
                           {'type': 'turn.started'}, {'type': 'turn.completed'},
                       ]))
    environment['HOME'] = str(root / 'operator-home')
    environment['PATH'] = str(fake_codex.executable.parent) + os.pathsep + environment['PATH']
    refused = run_process([*installed_commands.delivery, '--swarm-input', str(batch)],
                          cwd=root, env=environment, timeout=30)
    assert refused.returncode != 0
    assert 'EXECUTION_BUDGET_STOPPED' in refused.stdout + refused.stderr
    result = invoke(root, {**arguments, 'additional_minutes': 90, 'resume': False})
    assert result['recovery_status'] == 'applied'
    after = yaml.safe_load(budget_path.read_text())
    assert after['stopped'] is False
    launched = run_process([*installed_commands.delivery, '--swarm-input', str(batch)],
                           cwd=root, env=environment, timeout=30)
    assert launched.returncode == 0, launched.stdout + launched.stderr
    assert yaml.safe_load(launched.stdout)['tasks'][0]['alias'] != mapping['alias']
    assert after['approved_minutes'] == 90
    assert after['started_at'] == budget['started_at']
    assert stop_path.read_bytes() == stop
    retry = invoke(root, {'alias': mapping['alias'], 'retry_event_id': result['recovery_event_id']})
    assert yaml.safe_load(budget_path.read_text())['approved_minutes'] == 90
    assert retry['recovery_status'] == 'applied'
    monkeypatch.chdir(root)
    with pytest.raises(RunnerError) as refused:
        continue_member(mapping['alias'], 'Continue old work.', root)
    assert refused.value.code == 'subtree-stopped'


def test_budget_only_continue_is_not_blocked_by_a_stopped_old_root(
    accepted_target: tuple, installed_commands: InstalledCommands, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A sampled stop can be lifted for a new swarm while the old root stays stopped."""
    root, task, mapping, arguments = accepted_target
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    result = invoke(root, {**arguments, 'additional_minutes': 0, 'resume': False})
    assert result['recovery_status'] == 'applied'
    interrupted = run_process(runner_operation(installed_commands, 'interrupt', mapping['alias']), cwd=root)
    assert interrupted.returncode == 0, interrupted.stderr
    budget_path = task / 'execution-budget.yml'
    budget = yaml.safe_load(budget_path.read_text())
    budget.update(stopped=True, stopping_checks=3, notifications=['stochastic_stop:3'])
    budget_path.write_text(yaml.safe_dump(budget))
    monkeypatch.chdir(root)
    continued = CliRunner().invoke(main, ['delivery', 'continue', '--task-id', '83', '--budget-only',
                                         '--caused-by-event-ids', json.dumps([result['recovery_event_id']])])
    assert continued.exit_code == 0, continued.output
    assert yaml.safe_load(continued.output)['tasks'] == []
    assert yaml.safe_load(budget_path.read_text()) == {**budget, 'stopped': False}
    with pytest.raises(RunnerError) as refused:
        continue_member(mapping['alias'], 'Continue old work.', root)
    assert refused.value.code == 'subtree-stopped'


def test_mcp_recovery_waits_for_strict_native_review(
    accepted_target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The public stdio call applies only its matched native automatic decision."""
    from collections import deque
    from contextlib import nullcontext
    from io import TextIOBase
    from graphtraj.interfaces import mcp

    root, task, _, arguments = accepted_target
    monkeypatch.chdir(root)
    monkeypatch.delenv('GRAPHTRAJ_CLI_CONNECTION', raising=False)
    monkeypatch.delenv('GRAFTLING_CONNECTION', raising=False)
    monkeypatch.setattr(mcp, '_caller_notices', lambda params: nullcontext(None))
    arguments = {**arguments, 'resume': False}
    budget_file = task / 'execution-budget.yml'
    before = budget_file.read_bytes()
    events = read_worldline(task.parent.parent, root)

    class ClientInput(TextIOBase):
        """Supply client messages and the later response to the server's request."""
        def __init__(self, messages: list[dict]) -> None:
            self.messages = deque(json.dumps(message) + '\n' for message in messages)

        def readline(self, size: int = -1) -> str:
            """Return the next protocol message, or signal client disconnection."""
            return self.messages.popleft() if self.messages else ''

    for decision in ('decline', 'cancel', 'unmarked', 'wrong-id', 'error', 'disconnect', 'accept', 'retry'):
        source = ClientInput([
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
             'params': {'capabilities': {'elicitation': {'form': {}}}}},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {
                'name': 'tasks', '_meta': {'threadId': 'controlled-main'},
                'arguments': {'action': 'execute', 'feature': 'approved_recovery',
                              'arguments': arguments}}},
        ])
        observed = []

        class ClientOutput(TextIOBase):
            """Observe the exact proposal before returning the controlled client decision."""
            def write(self, text: str) -> int:
                message = json.loads(text)
                observed.append(message)
                if message.get('method') == 'elicitation/create':
                    assert decision != 'retry'
                    assert budget_file.read_bytes() == before
                    params = message['params']
                    assert params['requestedSchema'] == {'type': 'object', 'properties': {}}
                    assert params['_meta']['codex_strict_auto_review'] is True
                    assert params['_meta']['codex_sensitive_action'] is True
                    assert params['_meta']['tool_params']['arguments'] == arguments
                    summary = json.loads(params['message'].rsplit('\n', 1)[1])
                    assert summary['request'] == arguments
                    assert {'field': 'budget.approved_minutes', 'expected': None, 'actual': 7} in summary['changes']
                    reply = {'jsonrpc': '2.0', 'id': message['id'], 'result': {
                        'action': decision if decision in ('decline', 'cancel') else 'accept',
                        'content': {} if decision not in ('decline', 'cancel') else None,
                        '_meta': {'approvals_reviewer': 'auto_review'},
                    }}
                    if decision == 'unmarked':
                        reply['result'].pop('_meta')
                    elif decision == 'wrong-id':
                        reply['id'] = 'unrelated-review'
                    elif decision == 'error':
                        reply = {'jsonrpc': '2.0', 'id': message['id'],
                                 'error': {'code': -32603, 'message': 'Reviewer unavailable'}}
                    if decision != 'disconnect':
                        source.messages.append(json.dumps(reply) + '\n')
                return len(text)

            def flush(self) -> None:
                """Responses become available immediately in this controlled transport."""

        with runtime_caller(root / '.graphtraj/runner', None):
            mcp.serve(source, ClientOutput())
        result = observed[-1]['result']
        if decision in ('accept', 'retry'):
            assert not result['isError'], result
            assert result['structuredContent']['recovery_status'] == 'applied'
            assert yaml.safe_load(budget_file.read_text())['approved_minutes'] == 7
        else:
            assert result['isError'], result
            assert budget_file.read_bytes() == before
            assert read_worldline(task.parent.parent, root) == events


def test_installed_mcp_recovery_uses_client_elicitation(
    accepted_target: tuple, installed_commands: InstalledCommands,
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """The installed server awaits approval on its actual stdio connection."""
    from test_mcp_host_tools import McpServerProcess, _associate_native_mains

    root, task, _, arguments = accepted_target
    native_bin = tmp_path / 'recovery-main-bin'
    native_bin.mkdir()
    peer = native_bin / 'codex'
    peer.write_text('#!' + sys.executable + '\nimport runpy\nrunpy.run_path('
                    + repr(str(Path(__file__).with_name('codex_stdio_peer.py'))) + ')\n')
    peer.chmod(0o755)
    environment = {key: value for key, value in os.environ.items()
                   if key not in ('GRAPHTRAJ_CLI_CONNECTION', 'GRAFTLING_CONNECTION', 'CODEX_THREAD_ID')}
    environment.update(PATH=str(native_bin) + os.pathsep + environment['PATH'],
                       CODEX_HOME=str(tmp_path / 'recovery-native-home'),
                       PEER_MAIN_THREADS='recovery-main')
    _associate_native_mains(installed_commands, root, environment)
    before = (task / 'execution-budget.yml').read_bytes()
    with McpServerProcess(installed_commands.product.with_name('graphtraj-mcp'), root, environment) as server:
        server.request('initialize', {'protocolVersion': '2025-06-18',
                                     'capabilities': {'elicitation': {'form': {}}}})
        response = server.request('tools/call', {'name': 'tasks', '_meta': {'threadId': 'recovery-main'},
            'arguments': {'action': 'execute', 'feature': 'approved_recovery',
                          'arguments': {**arguments, 'resume': False}}})
        assert response.get('method') == 'elicitation/create', response
        assert (task / 'execution-budget.yml').read_bytes() == before
        assert response['params']['_meta']['codex_sensitive_action'] is True
        server.process.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': response['id'], 'result': {
            'action': 'accept', 'content': {}, '_meta': {'approvals_reviewer': 'auto_review'},
        }}) + '\n')
        server.process.stdin.flush()
        final = json.loads(server.process.stdout.readline())
        assert final['id'] == server.sequence
        assert not final['result']['isError'], final
        assert final['result']['structuredContent']['recovery_status'] == 'applied'
    assert yaml.safe_load((task / 'execution-budget.yml').read_text())['approved_minutes'] == 7


@pytest.mark.parametrize('decision', ['accept', 'decline', 'cancel', 'no-elicitation'])
def test_claude_main_recovery_is_decided_by_claude_code_elicitation(
    target: tuple, monkeypatch: pytest.MonkeyPatch, decision: str,
) -> None:
    """A verified Claude Main's time grant waits for Claude Code's own dialog answer."""
    from io import TextIOBase

    from graftling import AgentControl
    from conftest import HeldInput
    from graphtraj.execution.main_continuity import MainRoots, current_main
    from graphtraj.runtimes.claude.host import main_calls
    from graphtraj.runtimes.claude.mcp import serve
    from agents_helpers import ScriptedDriver

    root, task, mapping, arguments = target
    # Process ancestry names no Runtime, as for the real Claude host.
    monkeypatch.setattr(recovery, 'caller_runtime', lambda: None)
    budget = task / 'execution-budget.yml'
    before = yaml.safe_load(budget.read_text())
    events = read_worldline(task.parent.parent, root)
    runner = root / '.graphtraj/runner'
    control = AgentControl(root / '.graphtraj/swarm', {'claude': ScriptedDriver()}, roots=MainRoots(runner))
    session = '1845493c-4a13-43d4-b4ea-c5864f8b22cb'
    call = main_calls(root, control, None)(session, root)
    request = {'action': 'execute', 'feature': 'approved_recovery',
               'arguments': {**arguments, 'restore_active': False, 'resume': False}}
    capabilities = {} if decision == 'no-elicitation' else {'elicitation': {}}

    observed = []
    # Send the call; the dialog answer follows the observed elicitation.
    source = HeldInput([json.dumps(message) + '\n' for message in [
        {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
         'params': {'capabilities': capabilities}},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
         'params': {'name': 'tasks', 'arguments': request}},
    ]], lambda: any(message.get('id') == 2 for message in observed))

    class ClientOutput(TextIOBase):
        """Answer the elicitation as Claude Code's dialog would."""
        def write(self, text: str) -> int:
            message = json.loads(text)
            observed.append(message)
            if message.get('method') == 'elicitation/create':
                assert yaml.safe_load(budget.read_text()) == before
                summary = json.loads(message['params']['message'].rsplit('\n', 1)[1])
                assert summary['request']['additional_minutes'] == 7
                if decision == 'cancel':
                    reply = {'jsonrpc': '2.0', 'method': 'notifications/cancelled',
                             'params': {'requestId': message['id']}}
                else:
                    reply = {'jsonrpc': '2.0', 'id': message['id'],
                             'result': {'action': decision, 'content': {}}}
                source.messages.append(json.dumps(reply) + '\n')
            return len(text)

    serve(source, ClientOutput(), root, native_call=lambda request, tool='subagents': call(tool, request))

    elicitations = [message for message in observed if message.get('method') == 'elicitation/create']
    result = next(message for message in observed if message.get('id') == 2)['result']
    assert current_main(runner)['session'] == session
    if decision == 'accept':
        assert len(elicitations) == 1
        assert result['structuredContent']['recovery_status'] == 'applied', result
        assert yaml.safe_load(budget.read_text())['approved_minutes'] == before.get('approved_minutes', 0) + 7
        applied = read_worldline(task.parent.parent, root)[-1]
        assert applied['event'] == 'recovery-applied'
        assert applied['proposal']['request']['additional_minutes'] == 7
        return
    assert len(elicitations) == (0 if decision == 'no-elicitation' else 1)
    error = result['structuredContent']['error']
    assert error['code'] == ('native-approval-unavailable' if decision == 'no-elicitation'
                             else 'recovery-denied'), error
    assert 'unknown' not in error['message']
    assert yaml.safe_load(budget.read_text()) == before
    assert read_worldline(task.parent.parent, root) == events


def test_time_grant_keeps_the_recorded_parent_and_notices_reach_the_current_main(
    target: tuple, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A later Main's recovery adds only time; delivery follows the continuity record."""
    from graphtraj.execution import runner_control
    from graphtraj.execution.main_continuity import claim_main

    root, task, mapping, arguments = target
    runner = root / '.graphtraj/runner'
    path = runner / 'sessions' / mapping['alias'] / 'mapping.yml'
    claude = {'runtime': 'claude', 'session': 'claude-main', 'runner': str(runner)}
    codex = {'runtime': 'codex', 'session': 'codex-main', 'codex_home': str(root / 'native-home')}
    original = {**yaml.safe_load(path.read_text()), 'parent_connection': claude}
    path.write_text(yaml.safe_dump(original))
    claim_main(runner, claude, 'claude:first-control')
    claim_main(runner, codex, 'codex:SessionStart:resume')
    request = {**arguments, 'additional_minutes': 5, 'restore_active': False, 'resume': False}
    call = local_tool.bind(root, recovery_reviewer=lambda proposal: {'decision': 'accept'})

    result = call({'action': 'execute', 'feature': 'approved_recovery', 'arguments': request}).document

    assert result['recovery_status'] == 'applied', result
    assert yaml.safe_load(path.read_text()) == original
    proposal = applied_proposal(root, result)
    assert proposal['after']['mapping'] == proposal['before']['mapping'] == original
    delivered = []
    monkeypatch.setattr(runner_control, 'connection_operation',
                        lambda address, document, **options: delivered.append(address) or {})
    with runtime_caller(runner, mapping['alias']):
        report = local_tool.bind(root)({'action': 'execute', 'feature': 'submit_report', 'arguments': {
            'name': Path(mapping['report_files'][0]).name, 'text': 'Result', 'notify_parent': True,
        }}).document
    assert report['delivery'] == 'received'
    assert [address['session'] for address in delivered] == ['codex-main']
    assert yaml.safe_load(path.read_text())['parent_connection'] == claude


def test_wrongly_integrated_task_returns_to_recovery_through_graph_revision(
    integrated_target: tuple, installed_commands: InstalledCommands, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task state is corrected by native graph revision; recovery then handles time and Session.

    b069acf (Task 302) refuses reopening an integrated Task inside approved
    recovery; Worldline 20261026T170007.653194+0900 keeps that guard and routes
    the correction through the public task revise operation.
    """
    from graphtraj.graph.task_protocol import TASK_PROPERTIES
    from graphtraj.interfaces import tools

    root, task, mapping, arguments = integrated_target
    with pytest.raises(RunnerError, match='require task-graph revision'):
        invoke(root, arguments)
    details = tools.read_current_graph({'details': ['83']}, cwd=root).document['details']['83']
    definition = {key: details[key] for key in TASK_PROPERTIES} | {
        'current_definition': details['current_definition']}
    (root / 'reopen-evidence.md').write_text('The integrated candidate missed the authorized adoption.\n')
    revision = root / 'reopen.yml'
    revision.write_text(yaml.safe_dump({
        'product_preserving': True, 'tasks': [definition], 'reopen_task_ids': ['83'],
        'caused_by_event_ids': [read_worldline(task.parent.parent, root)[-1]['event_id']],
        'evidence_refs': ['reopen-evidence.md'],
    }))
    revised = run_process([str(installed_commands.product), 'task', 'revise',
                           '--revision-file', str(revision)], cwd=root)
    assert revised.returncode == 0, revised.stdout + revised.stderr
    assert yaml.safe_load((task / 'task.yml').read_text())['status'] == 'reworking'
    adapter = NativeApproval(root, 'automatic')
    monkeypatch.setattr(recovery.runtime_adapter, 'select_runtime_adapter', lambda runtime: adapter)
    monkeypatch.setattr(recovery, '_send_session_locked', lambda *args, **kwargs: {'session': mapping['session']})
    result = invoke(root, {**arguments, 'caused_by_event_ids': [yaml.safe_load(revised.stdout)['event_id']]})
    assert result['recovery_status'] == 'resumed'
    assert len(adapter.proposals) == 1
    assert yaml.safe_load((task / 'task.yml').read_text())['status'] == 'reworking'
