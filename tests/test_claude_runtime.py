"""Claude's public Runtime contract with controlled native process evidence."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
import shutil
from pathlib import Path
import sys
import threading
import time
import uuid

import pytest
import yaml

from graphtraj.configuration.project_configuration import cli_directory
from graphtraj.configuration.project_roles import parse_inline_role
from graphtraj.configuration.role_definitions import resolve_child_role
from graphtraj.execution.runner_heartbeat import hold_ownership
from graphtraj.runtimes.claude.adapter import ClaudeContext, check_role_settings
from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError, select_runtime_adapter
from test_result_submission import result_project


@pytest.fixture
def claude_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide an explicit controlled native peer without altering real login."""
    binary = tmp_path / 'bin/claude'
    binary.parent.mkdir()
    binary.write_text(f'#!{sys.executable}\n' + Path(__file__).with_name('claude_cli_fixture.py').read_text())
    binary.chmod(0o755)
    monkeypatch.setenv('PATH', str(binary.parent) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('CLAUDE_FIXTURE_HOME', str(tmp_path))
    monkeypatch.setenv('PYTHONPATH', str(Path(__file__).resolve().parents[1] / 'src'))


def context(root: Path, **fields: object):
    """Resolve a role through the public Runtime preparation interface."""
    # base_url is the user's setting; a new inline role refuses it (439), so load it as retained.
    _, settings = parse_inline_role({'author': {
        'runtime': 'claude', 'model': 'claude-opus-5-5', 'reasoning_effort': 'high', **fields,
    }}, retained=True)
    role = resolve_child_role('author', settings, root)
    adapter = select_runtime_adapter('claude')
    prepared = adapter.preflight_runtime_context(
        harness_root=root, git_common_directory=root / 'worktrees/research/.git', role=role,
        worktree=root / 'worktrees/research', evidence=root / 'state', requested_skills=(),
        report_files=(Path('.state/teams/1/rounds/1/researcher-x1.md'),),
    ).finalize()
    return adapter, prepared


def execution(
    root: Path,
    stack: ExitStack,
    prompt: str,
    expected: str | None = None,
    prepared_context: ClaudeContext | None = None,
    **fields: object,
):
    """Bind real native process identity before releasing its startup hook."""
    if prepared_context is None:
        adapter, prepared = context(root, **fields)
    else:
        adapter = select_runtime_adapter('claude')
        prepared = prepared_context
    directory = root / '.graphtraj/runner/sessions/research@x1'
    trace = root / 'state/claude.jsonl'
    ready = threading.Event()

    def created(session: str, pid: int) -> None:
        """Assert no model work ran before binding; register the exact native PID."""
        if expected is None:
            assert not (root / (session + '.json')).exists()
        mapping = yaml.safe_load((directory / 'mapping.yml').read_text())
        mapping.update(runtime='claude', session=session, execution_id=turn.execution_id,
                       worker_pid=os.getpid(), runtime_pid=pid,
                       trace_file=str(trace))
        (directory / 'mapping.yml').write_text(yaml.safe_dump(mapping))

    def started(session: str, pid: int) -> None:
        """Signal completion of the binding sequence."""
        ready.set()

    stack.enter_context(hold_ownership(directory, os.getpid()))
    turn = adapter.managed_execution(prepared.launch_document()['adapter_request'], prompt, directory,
                                    started, prepared.evidence_document(), trace_file=trace,
                                    expected_session=expected, session_created=created)
    return turn, ready, adapter


@pytest.mark.parametrize('configured,inherited,source', [
    ('https://configured.example', 'https://environment.example', 'configuration'),
    (None, 'https://environment.example', 'native'),
    (None, 'https://secret@example.com', 'native'),
    (None, None, 'native'),
])
def test_claude_retains_endpoint_on_resume(
    tmp_path: Path,
    claude_environment: None,
    monkeypatch: pytest.MonkeyPatch,
    configured: str | None,
    inherited: str | None,
    source: str,
) -> None:
    """Retained Runtime context fixes both endpoint value and absence across resume."""
    result_project(tmp_path)
    monkeypatch.delenv('ANTHROPIC_BASE_URL', raising=False)
    if inherited:
        monkeypatch.setenv('ANTHROPIC_BASE_URL', inherited)
    _, prepared = context(tmp_path, **({'base_url': configured} if configured else {}))
    evidence = prepared.evidence_document()
    assert evidence['base_url'] == configured
    assert evidence['base_url_source'] == source
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'first', prepared_context=prepared)
        first = turn.run()
    assert json.loads((tmp_path / 'native-endpoint.json').read_text()) == configured
    monkeypatch.setenv('ANTHROPIC_BASE_URL', 'https://later.example')
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'resume', first['session_id'], prepared_context=prepared)
        assert turn.run()['outcome'] == 'completed'
    assert json.loads((tmp_path / 'native-endpoint.json').read_text()) == configured


@pytest.mark.parametrize('endpoint', [
    'https://secret@example.com', 'https://example.com?token=secret',
])
def test_claude_rejects_secret_configured_endpoint(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch, endpoint: str,
) -> None:
    """Reject credential-bearing selected URLs without reproducing secrets in diagnostics."""
    with pytest.raises(RuntimeAdapterError) as caught:
        context(tmp_path, base_url=endpoint)
    assert 'secret' not in str(caught.value)


@pytest.mark.parametrize('mode', [None, 'default', 'auto'])
def test_claude_permission_mode_configuration_and_resume(
    tmp_path: Path, claude_environment: None, mode: str | None,
) -> None:
    """Pin explicit choices; without one, select native auto review by default."""
    result_project(tmp_path)
    config = {'permission_mode': mode} if mode is not None else {}
    _, prepared = context(tmp_path, claude=config)
    assert prepared.evidence_document()['permission_mode_source'] == ('role' if mode else 'default')
    mode = mode or 'auto'
    assert prepared.evidence_document()['permission_mode'] == mode
    session = None
    for prompt in ('first', 'resume'):
        with ExitStack() as stack:
            turn, _, _ = execution(tmp_path, stack, prompt, session, prepared_context=prepared)
            result = turn.run()
            session = result['session_id']
        launch = json.loads((tmp_path / 'native-permissions.json').read_text())
        assert launch['mode'] == mode
        permissions = launch['settings']['permissions']
        assert permissions['defaultMode'] == mode
        assert launch['restricted'] and launch['permission_handler'] == 'stdio'
        assert permissions['blockReadsOutsideWorkingDirectories'] is True
        assert permissions['deny']
        sandbox = launch['settings']['sandbox']
        assert sandbox['enabled'] and sandbox['failIfUnavailable']
        assert sandbox['allowUnsandboxedCommands'] is False
        assert sandbox['autoAllowBashIfSandboxed'] is True
        assert sandbox['filesystem']['denyRead'] and sandbox['filesystem']['denyWrite']
        assert result['permissions']['requested'] == mode
        assert result['permissions']['observed'] == mode


@pytest.mark.parametrize('observed', ['default', 'unknown'])
def test_claude_reports_mode_fallback_or_unknown(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch, observed: str,
) -> None:
    """Do not label a native fallback or unavailable observation as active auto.

    graftling 578: a narrower reported mode (default for auto) completes, recorded as not matching and
    warned; an unknown mode still fails the run.
    """
    result_project(tmp_path)
    monkeypatch.setenv('CLAUDE_FIXTURE_PERMISSION_MODE', observed)
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'mode', claude={'permission_mode': 'auto'})
        if observed == 'default':
            result = turn.run()
            assert result['outcome'] == 'completed' and turn.terminal_confirmed
        else:
            with pytest.raises(RuntimeAdapterError, match='requested permission mode') as failed:
                turn.run()
            assert failed.value.terminal_confirmed
    assert turn.done.is_set() and turn.proc.poll() is not None
    assert turn.permission_evidence()['observed'] == observed
    assert turn.permission_evidence()['matches_request'] == (False if observed == 'default' else None)
    if observed == 'default':
        assert turn.permission_evidence()['narrower'] is True
        assert result['permissions']['requested'] == 'auto' and result['permissions']['observed'] == 'default'
        assert result['permissions']['matches_request'] is False and result['permissions']['narrower'] is True
        recorded = yaml.safe_load((turn.directory / 'session.yml').read_text())['permissions']
        assert (recorded['requested'], recorded['observed'], recorded['matches_request']) == ('auto', 'default', False)
        assert {'source': 'system_init', 'category': 'permission_mode_narrower'} in turn.diagnostics['warnings']
        assert turn.diagnostics['permission_mode']['narrower'] is True
    else:
        assert 'narrower' not in turn.permission_evidence()
        assert not any(w['category'] == 'permission_mode_narrower' for w in turn.diagnostics['warnings'])


@pytest.mark.parametrize('mode', ['bypassPermissions', 'acceptEdits', None])
def test_claude_rejects_unsupported_explicit_mode(
    tmp_path: Path, claude_environment: None, mode: str | None,
) -> None:
    """Only the two supported explicit modes enter the Runtime configuration."""
    with pytest.raises(RuntimeAdapterError, match='permission_mode'):
        context(tmp_path, claude={'permission_mode': mode})


def test_claude_native_resume_and_activity(tmp_path: Path, claude_environment: None) -> None:
    """Keep native history and new execution IDs, with usage counted at result only."""
    from graphtraj.runtimes.activity import TraceReader

    result_project(tmp_path)
    with ExitStack() as stack:
        first, ready, _ = execution(tmp_path, stack, 'remember-320')
        result = first.run()
        assert ready.is_set() and result['outcome'] == 'completed'
        assert first.terminal_confirmed
        assert result['terminal_confirmed'] is True
        assert json.loads((tmp_path / 'native-selection.json').read_text()) == {
            'model': 'claude-opus-5-5', 'effort': 'high', 'environment_effort': 'high',
        }
    with ExitStack() as stack:
        resumed, _, _ = execution(tmp_path, stack, 'continue', result['session_id'])
        second = resumed.run()
        assert second['session_id'] == result['session_id']
        assert second['execution_id'] != result['execution_id']
        assert 'remember-320|continue' == second['last_agent_message']
    events = TraceReader(first.trace, 'claude', result['session_id']).page()['events']
    usages = [event['usage']['tokens'] for event in events if event['kind'] == 'usage']
    assert usages == [dict(input_uncached=11, cache_read=7, cache_write=2, output=5, input=20)] * 2


@pytest.mark.parametrize('observed', ['default', 'unknown'])
def test_claude_public_launch_diagnostics_are_bounded_and_correlated(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch, observed: str,
) -> None:
    """Compare public diagnostic fields with actual Popen inputs, excluding private data.

    graftling 578: the narrower reported mode (default for auto) completes with a warning; an unknown
    mode still fails. The diagnostics are the same, bounded and private-free, on both paths.
    """
    import subprocess
    from graphtraj.execution.runner_status import runtime_caller
    from graphtraj.execution.runner_models import RunnerError
    from graphtraj.interfaces import tools

    runner, _, _ = result_project(tmp_path)
    monkeypatch.setenv('CLAUDE_FIXTURE_DIAGNOSTICS', '1')
    monkeypatch.setenv('CLAUDE_FIXTURE_PERMISSION_MODE', observed)
    captured = []
    popen = subprocess.Popen

    def observe(argv: list[str], **kwargs: object):
        """Record the real subprocess boundary while executing the controlled native peer."""
        if '--input-format' in argv:
            captured.append(list(argv))
        return popen(argv, **kwargs)

    monkeypatch.setattr(subprocess, 'Popen', observe)
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'private-prompt-marker', claude={'permission_mode': 'auto'})
        if observed == 'default':
            assert turn.run()['outcome'] == 'completed' and turn.terminal_confirmed
        else:
            with pytest.raises(RuntimeAdapterError, match='requested permission mode') as failed:
                turn.run()
            assert failed.value.terminal_confirmed
    # Only the child's own launch is captured: a Runner member's fixed tools start no default-tools probe (576).
    assert len(captured) == 1 and '--no-session-persistence' not in captured[0]
    with runtime_caller(runner, None):
        document = tools.read_reports({'alias': 'research@x1'}, cwd=tmp_path).document
    diagnostics = document['runtime_diagnostics']
    assert diagnostics['execution_id'] == turn.execution_id
    assert diagnostics['session_id'] == turn.session
    assert diagnostics['popen_returned'] is True
    argv = captured[0]
    launch = diagnostics['launch']
    assert launch['permission_mode'] == argv[argv.index('--permission-mode') + 1] == 'auto'
    settings = json.loads(argv[argv.index('--settings') + 1])
    # 514: a Runner member's own server is graphtraj, so the model sees mcp__graphtraj__subagents/tasks.
    assert list(json.loads(argv[argv.index('--mcp-config') + 1])['mcpServers']) == ['graphtraj']
    assert launch['inline_default_mode'] == settings['permissions']['defaultMode'] == 'auto'
    assert launch['model'] == argv[argv.index('--model') + 1] == 'claude-opus-5-5'
    assert launch['effort'] == argv[argv.index('--effort') + 1] == 'high'
    assert launch['restricted'] and launch['strict_mcp'] and launch['stdio_permission_handler']
    assert launch['sandbox']['enabled'] is True
    assert launch['sandbox']['allowUnsandboxedCommands'] is False
    assert diagnostics['initialize']['autoModeAvailable'] is False
    assert diagnostics['initialize']['control_status'] == 'success'
    assert diagnostics['system_init']['permissionMode'] == observed
    assert diagnostics['initialize']['reason'] == diagnostics['system_init']['reason'] == 'unknown'
    assert ({'source': 'system_init', 'category': 'permission_mode_narrower'} in diagnostics['warnings']) is (
        observed == 'default')
    assert {'source': 'stderr', 'category': 'native_auto_unavailable'} in diagnostics['warnings']
    assert {'source': 'stderr', 'category': 'native_permission_forced_default_by_environment_scrub'} in diagnostics['warnings']
    serialized = json.dumps(diagnostics)
    for private in ('sk-diagnosticsecret', 'private@example.invalid', 'private-unknown-reason',
                    'private-prompt-marker', str(tmp_path), 'mcpServers'):
        assert private not in serialized
    assert len(serialized) < 4096
    # A non-direct project member reads the report projection without private material.
    with runtime_caller(runner, 'research@x2'):
        read = json.dumps(tools.read_reports({'alias': 'research@x1'}, cwd=tmp_path).document)
    for private in ('sk-diagnosticsecret', 'private@example.invalid', 'private-prompt-marker', 'mcpServers'):
        assert private not in read


def test_claude_permission_reply_and_error(tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only explicit parent approval releases a native tool request."""
    result_project(tmp_path)
    notified = threading.Event()
    monkeypatch.setattr('graphtraj.execution.runner_control.notify_direct_parent', lambda *args: notified.set())
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'permission')
        future = pool.submit(turn.run)
        assert ready.wait(5) and notified.wait(5)
        control = {'session': turn.session, 'execution_id': turn.execution_id}
        pending = turn.operate({**control, 'operation': 'requests'})['requests'][0]
        assert not future.done()
        with pytest.raises(RuntimeAdapterError):
            turn.operate({**control, 'operation': 'reply', 'request_token': 'foreign', 'response': {'behavior': 'allow'}})
        turn.operate({**control, 'operation': 'reply', 'request_token': pending['request_token'],
                      'response': {'behavior': 'deny', 'message': 'Denied by parent'}})
        assert json.loads(future.result(timeout=10)['last_agent_message'])['behavior'] == 'deny'
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'provider-error')
        with pytest.raises(RuntimeAdapterError, match='provider-error') as caught:
            turn.run()
        assert caught.value.terminal_confirmed


def test_claude_send_and_confirmed_stop(tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """A control ACK does not mark completion while the actual process still runs."""
    result_project(tmp_path)
    monkeypatch.setenv('CLAUDE_FIXTURE_STOP_DELAY', '0.3')
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'wait')
        future = pool.submit(turn.run)
        assert ready.wait(5)
        assert turn.terminate()
        assert not turn.done.is_set() and turn.proc.poll() is None
        stopped = future.result(timeout=10)
        assert stopped['outcome'] == 'interrupted'
        assert stopped['terminal_confirmed'] is True
        assert turn.terminal_confirmed and turn.proc.poll() is not None
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'wait-again')
        future = pool.submit(turn.run)
        assert ready.wait(5)
        turn.operate({'operation': 'send', 'session': turn.session, 'execution_id': turn.execution_id, 'instruction': 'finish'})
        assert 'finish' in future.result(timeout=10)['last_agent_message']


def test_claude_later_prompt_hook_is_answered_behind_a_collection_backlog(
        tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """A prompt sent into a live execution is released before its native hook times out."""
    from graftling.sessions.claude import ClaudeJsonlCollector

    result_project(tmp_path)
    hooks = tmp_path / 'hooks.log'
    monkeypatch.setenv('CLAUDE_FIXTURE_HOOK_LOG', str(hooks))
    monkeypatch.setenv('CLAUDE_FIXTURE_LATER_HOOK_TIMEOUT', '2')
    monkeypatch.setenv('CLAUDE_FIXTURE_STREAM_FRAGMENTS', '150')
    accept = ClaudeJsonlCollector.accept

    def durable(self, record: dict, position: int, *rest: object, **options: object) -> None:
        """Stand in for the durable archive rewrite each streamed fragment costs."""
        if record.get('type') == 'stream_event':
            time.sleep(0.03)
        return accept(self, record, position, *rest, **options)

    monkeypatch.setattr(ClaudeJsonlCollector, 'accept', durable)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'wait-stream')
        future = pool.submit(turn.run)
        try:
            assert ready.wait(5)
            history = tmp_path / (turn.session + '.json')
            deadline = time.monotonic() + 5
            while not (history.exists() and 'wait-stream' in history.read_text()) and time.monotonic() < deadline:
                time.sleep(0.01)
            # About 4.5 s of fragments are still being collected.
            turn.operate({'operation': 'send', 'session': turn.session, 'execution_id': turn.execution_id,
                          'instruction': 'finish'})
            outcome = future.result(timeout=20)
        finally:
            if not turn.done.is_set():
                turn.terminate()
    assert 'timed out' not in hooks.read_text()
    assert outcome['outcome'] == 'completed' and 'finish' in outcome['last_agent_message']


def test_claude_later_prompt_hook_is_answered_during_one_slow_collection(
        tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """A long Session's single archive collection does not hold a later prompt past its hook timeout."""
    from graftling.sessions.claude import ClaudeJsonlCollector

    result_project(tmp_path)
    hooks = tmp_path / 'hooks.log'
    monkeypatch.setenv('CLAUDE_FIXTURE_HOOK_LOG', str(hooks))
    # A held hook would wait the whole collection; the margin absorbs suite load (368 flake).
    monkeypatch.setenv('CLAUDE_FIXTURE_LATER_HOOK_TIMEOUT', '5')
    collect = ClaudeJsonlCollector.collect
    turn = None

    def long_session(self) -> None:
        """Stand in for re-reading and rewriting a long Session while the first turn runs.

        The Session file is found from the turn itself, not from a name the test thread
        sets after ``ready``: under load the first collection can come first (487).
        """
        history = tmp_path / f'{turn.session}.json' if turn is not None and turn.session else None
        if history is not None and history.exists() and json.loads(history.read_text()) == ['wait']:
            time.sleep(10)
        return collect(self)

    monkeypatch.setattr(ClaudeJsonlCollector, 'collect', long_session)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'wait')
        future = pool.submit(turn.run)
        try:
            assert ready.wait(5)
            history = tmp_path / (turn.session + '.json')
            deadline = time.monotonic() + 5
            while not (history.exists() and 'wait' in history.read_text()):
                assert time.monotonic() < deadline, 'the first turn wrote no Session'
                time.sleep(0.01)
            # The first turn's echo is now being collected for ten seconds.
            turn.operate({'operation': 'send', 'session': turn.session, 'execution_id': turn.execution_id,
                          'instruction': 'finish'})
            outcome = future.result(timeout=30)
        finally:
            if not turn.done.is_set():
                turn.terminate()
    assert not hooks.exists() or 'timed out' not in hooks.read_text()
    assert outcome['outcome'] == 'completed' and 'finish' in outcome['last_agent_message']


@pytest.mark.skipif(not os.environ.get('CLAUDE_TEST_TRANSCRIPT'), reason='Explicit authorized long native transcript')
def test_claude_prompt_during_original_long_history_collection(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise the owned protocol with real history costs, without a delayed collector.

    The process is the controlled CLI peer, not real Claude. Only the explicitly
    supplied transcript is copied; the original Session is never resumed or edited.
    """
    from graphtraj.interfaces import tools
    from graftling.sessions.claude_history import conversation, read_records
    from graftling.sessions.claude import ClaudeJsonlCollector
    from graftling.sessions.archive import JsonlSessionStore, SessionArchive, archive_path

    original = Path(os.environ['CLAUDE_TEST_TRANSCRIPT'])
    native_id = original.stem
    records = read_records(original, native_id)
    leaf = conversation(records)[-1]['uuid']
    result_project(tmp_path)
    shutil.copyfile(original, tmp_path / (native_id + '.jsonl'))
    monkeypatch.setenv('CLAUDE_FIXTURE_PARENT_UUID', leaf)
    monkeypatch.setenv('CLAUDE_FIXTURE_LATER_HOOK_TIMEOUT', '2')
    hooks = tmp_path / 'hooks.log'
    monkeypatch.setenv('CLAUDE_FIXTURE_HOOK_LOG', str(hooks))
    monkeypatch.setenv('CLAUDE_FIXTURE_STREAM_FRAGMENTS', '100')
    collecting = threading.Event()
    collect = ClaudeJsonlCollector.collect

    def observe(self) -> None:
        """Signal real collection without changing its cost or outcome."""
        collecting.set()
        collect(self)

    monkeypatch.setattr(ClaudeJsonlCollector, 'collect', observe)
    archive = SessionArchive(tmp_path / 'archive', save_normalized_sessions=True, backfill_history=True)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'wait-stream', expected=native_id)
        turn.configure_independent(archive=archive, agents_callback=lambda request: None)
        future = pool.submit(turn.run)
        try:
            assert ready.wait(10) and collecting.wait(10)
            turn.operate({'operation': 'send', 'session': turn.session, 'execution_id': turn.execution_id,
                          'instruction': 'finish'})
            outcome = future.result(timeout=180)
        finally:
            if not turn.done.is_set():
                turn.terminate()
        assert outcome['outcome'] == 'completed'
        assert outcome['last_agent_message'] == 'wait-stream|finish'
        assert not hooks.exists() or 'timed out' not in hooks.read_text()
        diagnostics = tools.read_reports({'alias': 'research@x1'}, cwd=tmp_path).document['runtime_diagnostics']
        hook = diagnostics['prompt_hook']
        assert hook['queue_seconds'] + hook['handler_seconds'] < 2
        assert diagnostics['collection'] == 'complete'
        retained = JsonlSessionStore(archive_path(archive.root, 'claude:' + native_id))
        # This peer deliberately never finishes api-stream. Its interrupted
        # output must remain pending instead of disappearing behind a result.
        drafts = [item['event'] for item in retained.pending()]
        assert len(drafts) == 1
        assert drafts[0]['native']['locator'] == 'stream:api-stream'
        assert ''.join(item.get('text', '') for item in drafts[0]['data']['stream']) == 'x' * 100
        with pytest.raises(ValueError, match='Unresolved observations'):
            retained.messages()
        events, after = [], -1
        while True:
            page = retained.page(after, 1000)
            events.extend(page['events'])
            if not page['has_more']:
                break
            after = page['after']
        messages = [event['data'] if event['type'] == 'user/message' else event['data']['message']
                    for event in events if event['type'] in {'user/message', 'assistant/message'}]
        assert sum(message['id'] == leaf for message in messages) == 1
        assert messages[-1]['content'] == [{'type': 'text', 'text': 'wait-stream|finish'}]
        print(json.dumps({'transcript_bytes': original.stat().st_size, 'prompt_hook': hook,
                          'collection_progress': diagnostics['collection_progress'],
                          'collection_join_seconds': diagnostics['collection_join_seconds']}))


def test_claude_interrupt_confirms_within_its_window_behind_a_collection_backlog(
        tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Queued fragments share archive rewrites, so a stop is confirmed inside the operation window."""
    from graftling.sessions.archive import JsonlSessionStore

    result_project(tmp_path)
    monkeypatch.setenv('CLAUDE_FIXTURE_STREAM_FRAGMENTS', '1500')
    checkpoint = JsonlSessionStore.checkpoint
    rewrites = []

    def durable(self, *args: object, **options: object) -> bool:
        """Stand in for one whole-archive durable rewrite of a long Session."""
        rewrites.append(1)
        time.sleep(0.03)
        return checkpoint(self, *args, **options)

    monkeypatch.setattr(JsonlSessionStore, 'checkpoint', durable)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'wait-stream')
        future = pool.submit(turn.run)
        assert ready.wait(5)
        history = tmp_path / (turn.session + '.json')
        deadline = time.monotonic() + 5
        while not (history.exists() and 'wait-stream' in history.read_text()) and time.monotonic() < deadline:
            time.sleep(0.01)
        started = time.monotonic()
        # One rewrite per fragment would hold the confirmation for 45 s.
        assert turn.operate({'operation': 'interrupt', 'session': turn.session,
                             'execution_id': turn.execution_id}) == {}
        assert time.monotonic() - started < 20
        stopped = future.result(timeout=10)
    assert stopped['outcome'] == 'interrupted' and stopped['terminal_confirmed'] is True
    assert len(rewrites) < 200


@pytest.mark.parametrize('archive_fails', [False, True])
def test_claude_reports_physical_stop_before_archive_finishes(
    tmp_path: Path,
    claude_environment: None,
    monkeypatch: pytest.MonkeyPatch,
    archive_fails: bool,
) -> None:
    """Native stop is confirmed independently; the occupied Worker retains archive work."""
    from graftling.sessions.claude import ClaudeJsonlCollector
    from graphtraj.interfaces import tools
    from graphtraj.execution.runner_connection import worker_connection
    from graphtraj.execution.runner_models import RunnerError
    from graphtraj.execution.runner_status import require_stopped_subtree

    result_project(tmp_path)
    blocked, release = threading.Event(), threading.Event()
    accept = ClaudeJsonlCollector.accept

    def delayed(self, record: dict, position: int, *args: object, **kwargs: object) -> None:
        """Hold one archive operation while the actual native process is stopped."""
        if record.get('isReplay') is True:
            blocked.set()
            assert release.wait(60)
            if archive_fails:
                raise OSError('Controlled archive failure after native exit')
        accept(self, record, position, *args, **kwargs)

    monkeypatch.setattr(ClaudeJsonlCollector, 'accept', delayed)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'wait-public')
        address = stack.enter_context(worker_connection(turn.directory, turn.operate))
        mapping_file = turn.directory / 'mapping.yml'
        mapping = yaml.safe_load(mapping_file.read_text())
        mapping['control_directory'] = address
        mapping_file.write_text(yaml.safe_dump(mapping))
        future = pool.submit(turn.run)
        try:
            assert ready.wait(5) and blocked.wait(5)
            started = time.monotonic()
            assert turn.operate({'operation': 'interrupt', 'session': turn.session,
                                 'execution_id': turn.execution_id}) == {}
            assert time.monotonic() - started < 10
            assert turn.proc.poll() is not None
            assert not future.done()
            status = turn.operate({'operation': 'status', 'session': turn.session,
                                   'execution_id': turn.execution_id})
            assert status == {'activity': 'running', 'waiting_for': 'archive',
                              'native_terminal_confirmed': True}
            with pytest.raises(RunnerError) as refusal:
                require_stopped_subtree(turn.directory.parent.parent, 'research@x1')
            assert refusal.value.code == 'replacement-not-stopped'
            diagnostics = tools.read_reports({'alias': 'research@x1'}, cwd=tmp_path).document['runtime_diagnostics']
            evidence = diagnostics['termination']
            assert diagnostics['collection'] == 'pending'
            assert diagnostics['collection_progress']['batch_complete'] is False
            hook = diagnostics['prompt_hook']
            assert hook['received_at'] <= hook['replied_at']
            assert hook['queue_seconds'] >= 0 and hook['handler_seconds'] >= 0
            assert evidence['execution_id'] == turn.execution_id
            assert evidence['process_group_closed'] and evidence['pipes_closed']
            assert evidence['stdout_eof'] and evidence['stderr_eof']
            assert type(evidence['runtime_exit_code']) is int
        finally:
            release.set()
            if not future.done():
                turn.terminate()
        if archive_fails:
            with pytest.raises(RuntimeAdapterError) as caught:
                future.result(timeout=10)
            assert caught.value.code == 'RUNTIME_ARCHIVE_FAILED'
            assert caught.value.terminal_confirmed is True
        else:
            terminal = future.result(timeout=10)
            assert terminal['outcome'] == 'interrupted' and terminal['terminal_confirmed'] is True
        final = tools.read_reports({'alias': 'research@x1'}, cwd=tmp_path).document['runtime_diagnostics']
        assert final['termination'] == evidence
        assert final['collection'] == ('failed' if archive_fails else 'complete')
        assert final['collection_progress']['batch_complete'] is True
        assert final['collection_progress']['elapsed_seconds'] > 0
        assert final['collection_join_seconds'] >= 0


def test_collection_progress_is_public_while_native_turn_remains_open(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Public reports advance without another prompt or native termination."""
    from graphtraj.interfaces import tools
    from graftling.sessions.claude import ClaudeJsonlCollector as StreamCollector

    result_project(tmp_path)
    blocked, release = threading.Event(), threading.Event()
    accept = StreamCollector.accept

    def hold(self, record: dict, position: int, *args: object, **kwargs: object) -> None:
        """Hold one received echo so both public progress states are observable."""
        if record.get('isReplay') is True:
            blocked.set()
            assert release.wait(30)
        accept(self, record, position, *args, **kwargs)

    monkeypatch.setattr(StreamCollector, 'accept', hold)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'wait-public')
        future = pool.submit(turn.run)
        try:
            assert ready.wait(5) and blocked.wait(5)
            before = tools.read_reports({'alias': 'research@x1'}, cwd=tmp_path).document['runtime_diagnostics']
            assert before['collection_progress']['batch_complete'] is False
            release.set()
            deadline = time.monotonic() + 5
            while True:
                after = tools.read_reports({'alias': 'research@x1'}, cwd=tmp_path).document['runtime_diagnostics']
                if (after['collection_progress']['batch_complete']
                        and after['collection_progress']['batches'] > before['collection_progress']['batches']):
                    break
                assert time.monotonic() < deadline
                time.sleep(0.01)
            assert after['prompt_hook'] == before['prompt_hook']
            assert after['collection_progress']['elapsed_seconds'] > 0
            assert 'termination' not in after and not future.done()
        finally:
            release.set()
            turn.terminate()
        assert future.result(timeout=10)['terminal_confirmed'] is True


def test_claude_mid_turn_input_shares_its_turn_result(tmp_path: Path, claude_environment: None) -> None:
    """Echoed input joined to a running turn completes with that turn's one result."""
    result_project(tmp_path)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'merge')
        future = pool.submit(turn.run)
        assert ready.wait(5)
        turn.operate({'operation': 'send', 'session': turn.session, 'execution_id': turn.execution_id,
                      'instruction': 'finish'})
        completed = future.result(timeout=10)
        assert completed['outcome'] == 'completed'
        assert completed['last_agent_message'] == 'merge|finish'


def test_claude_input_absorbed_mid_turn_settles_without_its_own_result(
    tmp_path: Path, claude_environment: None,
) -> None:
    """Input the CLI absorbs into a running turn, without echo or queued count, still settles."""
    result_project(tmp_path)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'absorb')
        future = pool.submit(turn.run)
        assert ready.wait(5)
        turn.operate({'operation': 'send', 'session': turn.session, 'execution_id': turn.execution_id,
                      'instruction': 'joined'})
        try:
            completed = future.result(timeout=10)
        finally:
            if not future.done():
                turn.terminate()
        assert completed['outcome'] == 'completed'
        assert completed['last_agent_message'] == 'absorb|joined'


def test_claude_input_echoed_after_a_result_waits_for_the_next(
    tmp_path: Path, claude_environment: None,
) -> None:
    """Input echoed after a turn's result is not covered by it, even when idle follows."""
    result_project(tmp_path)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'merge-late')
        future = pool.submit(turn.run)
        assert ready.wait(5)
        control = {'operation': 'send', 'session': turn.session, 'execution_id': turn.execution_id}
        turn.operate({**control, 'instruction': 'joined'})
        deadline = time.monotonic() + 5
        # The native Trace contains messages, not transport completion records.
        while turn.results < 1:
            if time.monotonic() >= deadline:
                turn.terminate()
                pytest.fail('the joined turn produced no result')
            time.sleep(0.02)
        assert not future.done()
        # Its echo follows that result; the earlier turn's idle then arrives.
        turn.operate({**control, 'instruction': 'late'})
        try:
            completed = future.result(timeout=10)
        finally:
            if not future.done():
                turn.terminate()
        assert completed['outcome'] == 'completed'
        assert completed['last_agent_message'] == 'merge-late|joined|late'


def test_claude_startup_failure_and_registration_refusal(tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reap failed pre-registration processes without creating a false Session."""
    result_project(tmp_path)
    monkeypatch.setenv('CLAUDE_FIXTURE_FAIL', '1')
    with ExitStack() as stack:
        turn, ready, _ = execution(tmp_path, stack, 'unused')
        with pytest.raises(RuntimeAdapterError) as caught:
            turn.run()
        assert caught.value.terminal_confirmed and not ready.is_set()
        assert turn.session is None and turn.proc.poll() == 17
    monkeypatch.delenv('CLAUDE_FIXTURE_FAIL')
    with ExitStack() as stack:
        turn, ready, _ = execution(tmp_path, stack, 'unused')

        def refuse(session: str, pid: int) -> None:
            """Represent Runner's failed membership registration."""
            raise RuntimeAdapterError('MEMBER_REGISTRATION_FAILED', 'registration refused')

        turn.created = refuse
        with pytest.raises(RuntimeAdapterError, match='registration refused') as caught:
            turn.run()
        assert caught.value.terminal_confirmed and not ready.is_set()
        assert not (tmp_path / (turn.session + '.json')).exists()


def test_claude_mcp_uses_owned_runner_channel(tmp_path: Path, claude_environment: None) -> None:
    """Exercise the actual stdio MCP bridge from a native child process."""
    result_project(tmp_path)
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'mcp')
        result = turn.run()
    response = json.loads(result['last_agent_message'])['result']
    assert not response['isError'], response
    assert 'research@x1' in json.dumps(response)


def test_claude_configuration_is_exact_and_approval_fails_closed(tmp_path: Path, claude_environment: None) -> None:
    """Keep high effort and the explicit model, refusing unsupported configurations."""
    result_project(tmp_path)
    adapter, prepared = context(tmp_path, developer_prompt='Bound role content')
    request = prepared.launch_document()['adapter_request']
    assert request['model'] == 'claude-opus-5-5' and request['reasoning_effort'] == 'high'
    assert 'Bound role content' in request['instructions']
    with pytest.raises(RuntimeAdapterError, match='approval is unavailable'):
        adapter.native_replacement_approval()
    with pytest.raises(RuntimeAdapterError, match='effort'):
        context(tmp_path, reasoning_effort='ultra')
    with pytest.raises(RuntimeAdapterError, match='version-pinned'):
        context(tmp_path, model='opus')


@pytest.mark.parametrize('model', ['claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5', 'claude-sonnet-4-20250514'])
def test_a_version_pinned_claude_model_starts_without_a_connection(model: str) -> None:
    """Any official version-pinned model ID is accepted as written."""
    _, settings = parse_inline_role({'author': {'runtime': 'claude', 'model': model, 'reasoning_effort': 'high'}})
    check_role_settings(settings)
    assert settings.model == model and settings.reasoning_effort == 'high'


@pytest.mark.parametrize('model', ['opus', 'sonnet', 'haiku', 'default', 'claude-opus', 'my-model-5-5'])
def test_a_floating_or_unofficial_claude_model_needs_a_connection(model: str) -> None:
    """Without a connection an unpinned or unofficial model cannot start."""
    _, settings = parse_inline_role({'author': {'runtime': 'claude', 'model': model, 'reasoning_effort': 'high'}})
    with pytest.raises(RuntimeAdapterError, match='version-pinned') as caught:
        check_role_settings(settings)
    assert caught.value.code == 'ROLE_CONFIG_INVALID'


@pytest.mark.parametrize('access', ['read', 'write'])
def test_read_resources_are_native_readable_and_not_writable(
    tmp_path: Path, claude_environment: None, access: str,
) -> None:
    """Let native file tools read configured resources while every write stays denied."""
    result_project(tmp_path)
    resources = [tmp_path / 'authorized/bin', tmp_path / 'authorized/lib']
    for path in resources:
        path.mkdir(parents=True)
    resource_file = tmp_path / 'authorized/AGENTS.md'
    resource_file.write_text('Read this original file without granting its parent.\n')
    resources.append(resource_file)
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'Inspect native permission configuration',
                               claude={'read_paths': list(map(str, resources))},
                               worktree_access=access)
        turn.run()
    launch = json.loads((tmp_path / 'native-permissions.json').read_text())
    settings = launch['settings']
    filesystem = settings['sandbox']['filesystem']
    assert launch['resource_update_before_prompt']
    for path in resources:
        assert str(path.resolve()) in settings['permissions']['additionalDirectories']
        assert (str(path.resolve()) in launch['add_dirs']) == path.is_dir()
        assert launch['restricted']
        assert f'Read(/{path.resolve()}/**)' in settings['permissions']['allow']
        assert f'Edit(/{path.resolve()}/**)' in settings['permissions']['deny']
        assert str(path.resolve()) in filesystem['allowRead']
        assert str(path.resolve()) in filesystem['denyWrite']
        assert str(path.resolve()) not in filesystem['allowWrite']
    assert str(resource_file.parent.resolve()) not in settings['permissions']['additionalDirectories']
    assert str(resource_file.parent.resolve()) not in filesystem['allowWrite']
    common = str(tmp_path / 'worktrees/research/.git')
    assert (common in filesystem['denyWrite']) == (access == 'read')
    assert (common in filesystem['allowWrite']) == (access == 'write')
    # Project development records stay readable for diagnosis but unwritable;
    # the CLI control channel stays unreadable.
    for path in (tmp_path / 'state', tmp_path / '.graphtraj/runner'):
        assert f'Read(/{path.resolve()}/**)' in settings['permissions']['allow']
        assert f'Edit(/{path.resolve()}/**)' in settings['permissions']['deny']
        assert str(path.resolve()) in filesystem['allowRead']
        assert str(path.resolve()) in filesystem['denyWrite']
    channel = cli_directory(tmp_path.resolve())
    assert f'Read(/{channel}/**)' in settings['permissions']['deny']
    assert str(channel) in filesystem['denyRead']


def test_native_refusal_of_exact_resources_prevents_model_work(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A native settings refusal cannot release the prompt with incomplete access."""
    result_project(tmp_path)
    resource = tmp_path / 'authorized-file.md'
    resource.write_text('Explicitly authorized original file\n')
    monkeypatch.setenv('CLAUDE_FIXTURE_REJECT_RESOURCES', '1')
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'Must not run',
                               claude={'read_paths': [str(resource)]})
        with pytest.raises(RuntimeAdapterError, match='refused exact resource settings'):
            turn.run()
    assert not (tmp_path / (turn.native_id + '.json')).exists()
    assert turn.diagnostics['read_resources']['control_status'] == 'error'
    assert turn.terminal_confirmed


def test_claude_resource_grants_and_read_only_recovery(tmp_path: Path, claude_environment: None) -> None:
    """Keep project records readable on recovery while control channels stay protected."""
    result_project(tmp_path)
    resource = tmp_path / 'external-method'
    resource.mkdir()
    adapter, prepared = context(tmp_path, claude={'read_paths': [str(resource)]})
    request = prepared.launch_document()['adapter_request']
    assert request['resources'] == [str(resource)]
    recovered = adapter.refresh_report_paths(
        request, worktree=tmp_path / 'worktrees/research', evidence=tmp_path / 'state',
        report_files=(Path('.state/teams/1/rounds/1/researcher-x1.md'),), role='author', reports_only=True,
    )
    assert recovered['worktree_access'] == 'read' and request['worktree_access'] == 'write'
    assert recovered['resources'] == request['resources']
    for path in (tmp_path / 'state', tmp_path / '.graphtraj/runner'):
        _, records = context(tmp_path, claude={'read_paths': [str(path)]})
        assert records.launch_document()['adapter_request']['resources'] == [str(path)]
    with pytest.raises(RuntimeAdapterError, match='control'):
        context(tmp_path, claude={'read_paths': [str(cli_directory(tmp_path))]})


@pytest.mark.parametrize('access', ['read', 'write'])
def test_project_history_files_keep_native_home_private(
    tmp_path: Path, claude_environment: None, access: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Grant associated original histories without admitting their home or neighbors."""
    result_project(tmp_path)
    home = tmp_path / 'native-home'
    home.mkdir()
    history = home / 'other-agent.jsonl'
    history.write_text('{"development": "retained project record"}\n')
    unrelated = home / 'unrelated.jsonl'
    unrelated.write_text('Not associated with this project.\n')
    association = tmp_path / '.graphtraj/runner/sessions/other/session.yml'
    association.parent.mkdir(parents=True)
    association.write_text(yaml.safe_dump({'session': 'other', 'rollout_path': str(history)}))
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(home))
    fields = {'worktree_access': access}
    for path in (home, unrelated):
        with pytest.raises(RuntimeAdapterError, match='credentials'):
            context(tmp_path, **fields, claude={'read_paths': [str(path)]})
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'history configuration', **fields,
                               claude={'read_paths': [str(history)]})
        turn.run()
    launch = json.loads((tmp_path / 'native-permissions.json').read_text())
    settings = launch['settings']
    permissions = settings['permissions']
    filesystem = settings['sandbox']['filesystem']
    assert launch['restricted'] and permissions['blockReadsOutsideWorkingDirectories']
    assert str(history) in permissions['additionalDirectories']
    assert str(home) not in permissions['additionalDirectories']
    assert str(unrelated) not in permissions['additionalDirectories']
    assert str(history) in filesystem['allowRead']
    assert str(home) in filesystem['denyRead']
    assert str(home) in filesystem['denyWrite']
    assert f'Edit(/{history})' in permissions['deny']
    assert not settings['sandbox']['allowUnsandboxedCommands']


def seed_associated_histories(root: Path, homes: Path, start: int, count: int) -> list[Path]:
    """Associate real JSONL files, half Claude-like and half Codex-like (Task 465)."""
    files = []
    for index in range(start, start + count):
        if index % 2:
            native = homes / f'codex/sessions/2026/11/14/rollout-{index:05d}.jsonl'
        else:
            native = homes / f'claude/projects/-project/{index:05d}.jsonl'
        native.parent.mkdir(parents=True, exist_ok=True)
        native.write_text('{"type": "session_meta"}\n')
        record = root / f'.graphtraj/runner/sessions/associated-{index:05d}/session.yml'
        record.parent.mkdir(parents=True)
        record.write_text(yaml.safe_dump({'session': f'native-{index:05d}', 'rollout_path': str(native)}))
        files.append(native.resolve())
    return files


def grant_counts(settings: dict) -> dict[str, int]:
    """Count every native permission rule and sandbox path a member receives."""
    permissions = settings['permissions']
    filesystem = settings['sandbox']['filesystem']
    return {**{key: len(permissions[key]) for key in ('allow', 'deny', 'additionalDirectories')},
            **{key: len(filesystem[key]) for key in ('allowRead', 'denyRead', 'allowWrite', 'denyWrite')}}


@pytest.mark.parametrize('access', ['read', 'write'])
def test_member_history_grants_do_not_grow_with_associated_sessions(
    tmp_path: Path, claude_environment: None, access: str,
) -> None:
    """3 or 1000 associated Sessions yield the same member settings; none is granted.

    Members read associated Sessions through session_read instead. Claude Code
    2.1.325 expanded per-file grants into thousands of Seatbelt paths (E2BIG).
    """
    from graphtraj.configuration.project_configuration import cli_directory

    result_project(tmp_path)
    homes = tmp_path / 'native-homes'
    associated = seed_associated_histories(tmp_path, homes, 0, 3)
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'unused', worktree_access=access)
        address = str(tmp_path / 'connection.sock')
        small, _ = turn.native_settings(address)
        associated += seed_associated_histories(tmp_path, homes, 3, 997)
        from graphtraj.runtimes.codex.access import project_history_files

        assert set(associated) <= project_history_files(tmp_path)
        large, _ = turn.native_settings(address)
    assert grant_counts(large) == grant_counts(small)
    assert large == small
    text = json.dumps(large)
    assert not any(str(path) in text for path in associated)
    assert str(homes) not in text
    assert getattr(turn, 'resource_settings', None) is None
    filesystem = large['sandbox']['filesystem']
    root = tmp_path.resolve()
    for protected in (str(Path.home() / '.codex'), str(root / '.codex'),
                      str(cli_directory(root)), str(Path(turn.request['runtime_home']).resolve())):
        assert protected in filesystem['denyRead']
        assert f'Read(/{protected})' in large['permissions']['deny']


def test_claude_stop_without_native_settlement_confirms_only_exit(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An exited runtime whose group closed is terminated, still interrupted, never idle."""
    result_project(tmp_path)
    monkeypatch.setenv('CLAUDE_FIXTURE_NO_SETTLE', '1')
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'wait-unconfirmed')
        future = pool.submit(turn.run)
        assert ready.wait(5)
        turn.terminate()
        outcome = future.result(timeout=30)
        assert outcome['outcome'] == 'interrupted' and outcome['terminal_confirmed'] is True
        assert turn.proc.poll() is not None
        evidence = yaml.safe_load(
            (turn.directory / f'claude-termination-{turn.execution_id}.yml').read_text())
        assert evidence['native_idle'] is False and evidence['process_group_closed'] is True


def test_claude_stop_with_a_live_unsettled_runtime_stays_unconfirmed(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without an observed exit and closed group, missing settlement still blocks confirmation."""
    result_project(tmp_path)
    monkeypatch.setenv('CLAUDE_FIXTURE_NO_SETTLE', '1')
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'wait-unconfirmed')
        close = turn._close

        def unobserved_close() -> None:
            """Reap the peer but leave its exit unobserved, as if the group remained."""
            close()
            turn.terminal_confirmed = False

        monkeypatch.setattr(turn, '_close', unobserved_close)
        future = pool.submit(turn.run)
        assert ready.wait(5)
        turn.terminate()
        with pytest.raises(RuntimeAdapterError) as caught:
            future.result(timeout=30)
        assert not caught.value.terminal_confirmed and turn.outcome is None


def test_default_home_is_not_injected_into_native_environment(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Observe the actual native launch environment without querying credentials."""
    import subprocess

    result_project(tmp_path)
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    captured = []
    popen = subprocess.Popen

    def observe(argv: list[str], **kwargs: object):
        """Capture only nonsecret home-selection fields on the process boundary."""
        if '--input-format' in argv:
            environment = kwargs['env']
            captured.append({key: environment.get(key) for key in ('HOME', 'CLAUDE_CONFIG_DIR')})
        return popen(argv, **kwargs)

    monkeypatch.setattr(subprocess, 'Popen', observe)
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'home-environment')
        assert turn.request['explicit_runtime_home'] is False
        assert turn.run()['outcome'] == 'completed'
    assert captured == [{'HOME': os.environ.get('HOME'), 'CLAUDE_CONFIG_DIR': None}]


def test_transport_failure_names_only_its_kind(tmp_path: Path, claude_environment: None) -> None:
    """A non-JSON native line is classified without copying the line."""
    result_project(tmp_path)
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'garbage')
        with pytest.raises(RuntimeAdapterError) as caught:
            turn.run()
    assert caught.value.code == 'RUNTIME_TRANSPORT_FAILED'
    assert '(transport_error; exception=JSONDecodeError)' in caught.value.message
    assert 'secret-token' not in caught.value.message and 'not json' not in caught.value.message


def test_permission_notice_is_retried_while_the_request_is_pending(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A parent still closing its settled turn receives the notice on retry.

    The undelivered attempts neither end the execution nor answer the request;
    only the parent's explicit reply releases it.
    """
    from graphtraj.execution import runner_control

    result_project(tmp_path)
    receipts = iter([{'delivery': 'not-delivered'}, {'delivery': 'not-delivered'}])
    attempts = []
    received = threading.Event()

    def notify(*args: object) -> dict:
        """Refuse twice, as a closing parent execution does, then receive."""
        attempts.append(args)
        receipt = next(receipts, {'delivery': 'received'})
        if receipt['delivery'] == 'received':
            received.set()
        return receipt

    monkeypatch.setattr(runner_control, 'notify_direct_parent', notify)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
        turn, ready, _ = execution(tmp_path, stack, 'permission')
        future = pool.submit(turn.run)
        assert ready.wait(5) and received.wait(10)
        assert len(attempts) == 3 and not future.done()
        control = {'session': turn.session, 'execution_id': turn.execution_id}
        pending = turn.operate({**control, 'operation': 'requests'})['requests'][0]
        turn.operate({**control, 'operation': 'reply', 'request_token': pending['request_token'],
                      'response': {'behavior': 'deny', 'message': 'Denied by parent'}})
        assert json.loads(future.result(timeout=10)['last_agent_message'])['behavior'] == 'deny'
    assert len(attempts) == 3


@pytest.mark.parametrize(('mode', 'scrub'), [
    ('auto', None), ('default', None), (None, None),
    ('auto', '1'), ('auto', ' TRUE '), ('auto', 'yes'), ('auto', 'On'),
    ('auto', '0'), ('auto', 'false'), ('auto', 'NO'), ('auto', ' off '), (None, '1'),
    ('auto', ''), ('auto', 'unrecognized'), ('default', '0'), ('default', '1'),
])
def test_scrub_choice_reaches_native_launch_without_mutating_host(
    tmp_path: Path,
    claude_environment: None,
    monkeypatch: pytest.MonkeyPatch,
    mode: str | None,
    scrub: str | None,
) -> None:
    """Follow the installed CLI's boolean semantics and reject explicit auto conflicts."""
    key = 'CLAUDE_CODE_SUBPROCESS_ENV_SCRUB'
    if scrub is None:
        monkeypatch.delenv(key, raising=False)
    else:
        monkeypatch.setenv(key, scrub)
    result_project(tmp_path)
    config = {} if mode is None else {'permission_mode': mode}
    # The default auto selection follows the same SCRUB rule as an explicit one.
    effective = mode or 'auto'
    conflict = effective == 'auto' and scrub is not None and scrub.strip().lower() in {'1', 'true', 'yes', 'on'}
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'mode', claude=config)
        if conflict:
            with pytest.raises(RuntimeAdapterError, match='conflicts with explicit') as failed:
                turn.run()
            assert failed.value.terminal_confirmed and turn.done.is_set()
            assert turn.proc is None
        else:
            result = turn.run()
            launch = json.loads((tmp_path / 'native-permissions.json').read_text())
            assert launch['scrub'] == (scrub if scrub is not None else '0' if effective == 'auto' else '1')
            assert result['permissions']['requested'] == effective
            assert result['permissions']['source'] == ('role' if mode else 'default')
            assert launch['settings']['sandbox']['failIfUnavailable']
            assert not launch['settings']['sandbox']['allowUnsandboxedCommands']
    assert os.environ.get(key) == scrub


def test_claude_prompt_hook_reply_after_host_sleep_is_a_retryable_failure(
        tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """A hook reply past Claude's limit reports the lost instruction instead of completion.

    Host sleep pauses the monotonic clock while wall time keeps running, as in
    the observed 892 s gap; only the execution's wall clock jumps here.
    """
    from types import SimpleNamespace

    import graftling.claude.execution as claude_execution

    result_project(tmp_path)
    with ExitStack() as stack:
        turn, ready, _ = execution(tmp_path, stack, 'remember-363')
        monkeypatch.setattr(claude_execution, 'time', SimpleNamespace(
            monotonic=time.monotonic, sleep=time.sleep,
            time=lambda: time.time() + (40 if turn.session is not None else 0)))
        with pytest.raises(RuntimeAdapterError) as failure:
            turn.run()
    assert ready.is_set()
    assert failure.value.code == 'RUNTIME_PROVIDER_FAILED'
    assert 'did not receive the instruction' in str(failure.value)
    assert 'resume it to send the instruction again' in str(failure.value)

    monkeypatch.setattr(claude_execution, 'time', time)
    with ExitStack() as stack:
        resumed, _, _ = execution(tmp_path, stack, 'again', turn.session)
        assert resumed.run()['outcome'] == 'completed'


class BrokenCollector:
    """A consumer's collector whose final close fails."""

    def accept(self, event: dict, position: int, defer: bool = False) -> None:
        """Take no record; only closing fails here."""

    def flush(self) -> None:
        """Nothing is held back."""

    def close(self) -> None:
        """Fail while closing up."""
        raise ValueError('archive broke')


def test_claude_start_failure_stays_ahead_of_an_archive_failure(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The parent reads why Claude did not start; the diagnostics record the archive failure."""
    result_project(tmp_path)
    monkeypatch.setenv('CLAUDE_FIXTURE_FAIL', '1')
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'unused')
        turn.collector = BrokenCollector()
        with pytest.raises(RuntimeAdapterError) as caught:
            turn.run()
    assert caught.value.code == 'RUNTIME_TRANSPORT_FAILED'
    assert 'archive broke' not in caught.value.message
    assert turn.diagnostics['collection'] == 'failed'


def test_claude_start_failure_stays_ahead_of_an_unconfirmed_stop(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The start reason stays the message, and the stop stays unconfirmed."""
    result_project(tmp_path)
    monkeypatch.setenv('CLAUDE_FIXTURE_FAIL', '1')

    def refuse(pid: int, signal_number: int) -> None:
        """Refuse the signal, so the owned process group cannot be confirmed gone."""
        raise PermissionError('refused')

    monkeypatch.setattr(os, 'killpg', refuse)
    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'unused')
        with pytest.raises(RuntimeAdapterError) as caught:
            turn.run()
    assert caught.value.code == 'RUNTIME_TRANSPORT_FAILED'
    assert caught.value.terminal_confirmed is False


def force_bind_order(monkeypatch: pytest.MonkeyPatch, order: str, reply: str) -> None:
    """Fix which comes first: the collection thread's bind or the peer's reply.

    ``reply_first`` holds the bind until the assistant's text block is in the
    transcript being bound (the input echo holds a plain string, so it cannot match).
    ``bind_first`` holds the answer to Claude's startup hook until the bind has
    finished, so the peer cannot write its reply any earlier. Neither order
    relies on a sleep being long enough.
    """
    from graftling.claude.execution import ClaudeExecution
    from graftling.sessions.claude import ClaudeJsonlCollector

    bind, answer = ClaudeJsonlCollector.bind, ClaudeExecution._reply
    bound        = threading.Event()

    def held_bind(self, path: Path, *arguments: object) -> None:
        """Bind on the collection thread once the chosen order allows it."""
        deadline = time.monotonic() + 20
        written  = '"text": ' + json.dumps(reply)
        while order == 'reply_first' and written not in (path.read_text() if path.exists() else ''):
            assert time.monotonic() < deadline, 'The peer never wrote its reply.'
            bound.wait(0.01)
        bind(self, path, *arguments)
        bound.set()

    def held_reply(self, request_id: str, response: dict) -> None:
        """Answer the startup hook only after the bind in ``bind_first``."""
        if order == 'bind_first' and request_id == 'startup':
            assert bound.wait(20), 'The bind never finished.'
        answer(self, request_id, response)

    monkeypatch.setattr(ClaudeJsonlCollector, 'bind', held_bind)
    monkeypatch.setattr(ClaudeExecution, '_reply', held_reply)


def archived_turn(root: Path, archive: object, prompt: str, expected: str | None = None) -> dict:
    """Run one turn of the controlled peer, archiving when ``archive`` is supplied."""
    with ExitStack() as stack:
        turn, _, _ = execution(root, stack, prompt, expected)
        if archive is not None:
            turn.configure_independent(archive=archive, agents_callback=lambda request: None)
        return turn.run()


def native_ids(transcript: Path) -> list[str]:
    """Return the transcript's message UUIDs in native file order."""
    rows = [json.loads(line) for line in transcript.read_text().splitlines()]
    return [row['uuid'] for row in rows if row.get('type') in {'user', 'assistant'}]


def surface_ids(store: object) -> list[str]:
    """Return the archived messages' native UUIDs in archive order, repeats included."""
    return [event['native']['record']['uuid'] for event in store.page()['events']
            if event['type'] in {'user/message', 'assistant/message'}]


def retained_archive(root: Path) -> object:
    """Create the policy under test: saving on and history backfill off."""
    from graftling.sessions.archive import SessionArchive

    return SessionArchive(root / 'archive', save_normalized_sessions=True, backfill_history=False)


def retained_store(archive: object, session: str) -> object:
    """Reopen the archive, so assertions read what is durable."""
    from graftling.sessions.archive import JsonlSessionStore, archive_path

    return JsonlSessionStore(archive_path(archive.root, 'claude:' + session))


@pytest.mark.parametrize('order', ['reply_first', 'bind_first'])
def test_claude_resume_with_an_archive_keeps_every_message_once(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch, order: str,
) -> None:
    """Whichever comes first, the reply is archived and the earlier archive stands."""
    result_project(tmp_path)
    archive = retained_archive(tmp_path)
    first   = archived_turn(tmp_path, archive, 'first')
    session = first['session_id']
    earlier = retained_store(archive, session).page()['events']
    assert len(earlier) >= 2

    with monkeypatch.context() as held:
        force_bind_order(held, order, 'first|again')
        second = archived_turn(tmp_path, archive, 'again', session)
    assert second['outcome'] == 'completed'
    assert second['last_agent_message'] == 'first|again'

    store  = retained_store(archive, session)
    native = native_ids(tmp_path / (session + '.jsonl'))
    assert len(native) == 4
    assert [message['id'] for message in store.messages()] == native
    assert store.pending() == []
    assert [message['content'][0]['text'] for message in store.messages()] == [
        'first', 'first', 'again', 'first|again']
    assert surface_ids(store) == native

    # The earlier Session's events are untouched, not rewritten or repeated.
    assert store.page()['events'][:len(earlier)] == earlier


@pytest.mark.parametrize('order', ['reply_first', 'bind_first'])
def test_claude_resume_without_an_archive_collects_only_the_new_messages(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch, order: str,
) -> None:
    """History before the hook stays excluded; the gap it leaves stays explicit."""
    result_project(tmp_path)
    first      = archived_turn(tmp_path, None, 'first')
    session    = first['session_id']
    transcript = tmp_path / (session + '.jsonl')
    history    = native_ids(transcript)
    assert len(history) == 2

    archive = retained_archive(tmp_path)
    with monkeypatch.context() as held:
        force_bind_order(held, order, 'first|again')
        second = archived_turn(tmp_path, archive, 'again', session)
    assert second['outcome'] == 'completed'

    store = retained_store(archive, session)
    assert surface_ids(store) == native_ids(transcript)[2:]
    collected = {event['native']['record'].get('uuid') for event in store.page()['events']}
    assert not set(history) & collected
    assert [item['event']['native']['locator'] for item in store.pending()] == ['history-gap']
    with pytest.raises(ValueError, match='Unresolved observations'):
        store.messages()


@pytest.mark.parametrize('order', ['reply_first', 'bind_first'])
def test_claude_first_start_archives_the_same_in_either_order(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch, order: str,
) -> None:
    """A first start has no history, so the order of bind and reply changes nothing."""
    result_project(tmp_path)
    archive = retained_archive(tmp_path)
    with monkeypatch.context() as held:
        force_bind_order(held, order, 'first')
        first = archived_turn(tmp_path, archive, 'first')
    assert first['outcome'] == 'completed'

    session = first['session_id']
    store   = retained_store(archive, session)
    native  = native_ids(tmp_path / (session + '.jsonl'))
    assert len(native) == 2
    assert store.pending() == []
    assert [message['id'] for message in store.messages()] == native
    assert surface_ids(store) == native


@pytest.mark.parametrize('order', ['reply_first', 'bind_first'])
def test_claude_resume_of_a_missing_transcript_keeps_the_cut_unknown(
    tmp_path: Path, claude_environment: None, monkeypatch: pytest.MonkeyPatch, order: str,
) -> None:
    """Nothing could be measured at the hook, so only live messages are claimed."""
    session    = str(uuid.uuid4())
    transcript = tmp_path / (session + '.jsonl')
    result_project(tmp_path)
    assert not transcript.exists()

    archive = retained_archive(tmp_path)
    with monkeypatch.context() as held:
        force_bind_order(held, order, 'again')
        outcome = archived_turn(tmp_path, archive, 'again', session)
    assert outcome['outcome'] == 'completed'

    store = retained_store(archive, session)
    assert surface_ids(store) == native_ids(transcript)
    assert [item['event']['native']['locator'] for item in store.pending()] == ['history-gap']


class PlainCollector:
    """A consumer's collector that knows only the two-argument ``bind``."""

    def __init__(self) -> None:
        """Keep what the execution hands over."""
        self.bound = []

    def bind(self, path: Path, current_inputs: set[str] | None = None) -> None:
        """Record the bind exactly as the execution calls it."""
        self.bound.append((path, current_inputs))

    def accept(self, event: dict, position: int, defer: bool = False) -> None:
        """Take no record."""

    def accept_batch(self, records: list[tuple[dict, int]]) -> None:
        """Take no record."""

    def flush(self) -> None:
        """Nothing is held back."""

    def close(self) -> None:
        """Nothing to finish."""


def test_claude_supplied_collector_keeps_its_two_argument_bind(
    tmp_path: Path, claude_environment: None,
) -> None:
    """A supplied collector is bound as before and is not asked for a history cut."""
    result_project(tmp_path)
    first = archived_turn(tmp_path, None, 'first')

    with ExitStack() as stack:
        turn, _, _ = execution(tmp_path, stack, 'again', first['session_id'])
        turn.collector = PlainCollector()
        assert turn.run()['outcome'] == 'completed'

    (path, inputs), = turn.collector.bound
    assert path == tmp_path / (first['session_id'] + '.jsonl')
    assert len(inputs) == 1
