"""Claude Code Main completion check through its real Stop hook command (655).

Each check runs ``python -m graphtraj.runtimes.claude.stop_hook`` as Claude Code
does: a subprocess reading one native Stop event. The Claude CLI it forks is a
controlled peer that records its argv and environment, prints stream-json and,
when asked, runs the project's configured Stop hooks for its own Session as
Claude Code would. Nothing here calls a model.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import uuid

import pytest
import yaml

from graphtraj.configuration.project_configuration import default_configuration_content
from graphtraj.runtimes.claude import finalize
from graphtraj.runtimes.claude.finalize import CHECKER_ENV, ClaudeCheckUsage, hook_command, settings_hooks

MODEL = 'claude-opus-5-5'

FAKE = r'''
import json, os, subprocess, sys, time, uuid
from pathlib import Path
root = Path(os.environ['FAKE_CLAUDE_ROOT'])
options = json.loads((root / 'options.json').read_text())
argv = sys.argv[1:]
with (root / 'calls.jsonl').open('a') as stream:
    stream.write(json.dumps({'argv': argv, 'checker_env': os.environ.get('GRAPHTRAJ_CLAUDE_FINALIZE_CHECKER'),
                             'cwd': os.getcwd(), 'pid': os.getpid()}) + '\n')
assert '--fork-session' in argv and '--print' in argv
if options.get('refuse'):
    print(options['refuse'], file=sys.stderr)
    sys.exit(2)
main = argv[argv.index('--resume') + 1]
model = options.get('model') or argv[argv.index('--model') + 1]
prompt = sys.stdin.read()
(root / 'prompt.txt').write_text(prompt)
child = str(uuid.uuid4())
def send(event):
    print(json.dumps({**event, 'session_id': child}), flush=True)
send({'type': 'system', 'subtype': 'init', 'model': model, 'cwd': os.getcwd()})
(root / 'started').write_text(child)
usage = lambda i, o: {'input_tokens': i, 'cache_creation_input_tokens': 10, 'cache_read_input_tokens': 1000,
                      'output_tokens': o, 'output_tokens_details': {'thinking_tokens': 2}}
tool = {'type': 'tool_use', 'id': 'toolu_1', 'name': 'Read', 'input': {}}
message = {'id': 'msg_a', 'model': model, 'role': 'assistant', 'usage': usage(5, 20)}
send({'type': 'assistant', 'message': {**message, 'content': [{'type': 'thinking', 'thinking': ''}]}})
send({'type': 'assistant', 'message': {**message, 'content': [tool]}})
send({'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'toolu_1'}]}})
while options.get('wait_for') and not (root / options['wait_for']).exists():
    time.sleep(0.05)
if options.get('exit'):
    sys.exit(options['exit'])
text = json.dumps(options.get('result', {'status': 'completed', 'conclusion': 'Main may end this turn.',
                                         'reason': 'Task 236 is done.', 'nodes': ['236']}))
if options.get('fence'):
    text = '```json\n' + text + '\n```'
send({'type': 'assistant', 'message': {'id': 'msg_b', 'model': model, 'role': 'assistant',
                                       'usage': usage(7, 30), 'content': [{'type': 'text', 'text': text}]}})
if options.get('stop_hook'):
    # Claude Code runs the project's Stop hooks at the end of this forked turn.
    transcript = root / f'{child}.jsonl'
    transcript.write_text(json.dumps({'type': 'assistant', 'sessionId': child, 'message': {
        'id': 'msg_b', 'model': model, 'content': []}}) + '\n')
    settings = json.loads((Path.cwd() / '.claude/settings.local.json').read_text())
    for entry in settings['hooks']['Stop']:
        for hook in entry['hooks']:
            done = subprocess.run(hook['command'], shell=True, capture_output=True, text=True, input=json.dumps({
                'hook_event_name': 'Stop', 'session_id': child, 'transcript_path': str(transcript),
                'cwd': os.getcwd(), 'permission_mode': 'default', 'stop_hook_active': False}))
            with (root / 'checker-hooks.jsonl').open('a') as stream:
                stream.write(json.dumps({'command': hook['command'], 'stdout': done.stdout,
                                         'code': done.returncode}) + '\n')
send({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': text, 'num_turns': 2})
(root / 'finished').write_text(child)
'''


def clean_environment(**extra: str) -> dict:
    """This test's own process may be a GraphTraj member; the hook under test must not inherit that."""
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(('GRAFTLING_', 'GRAPHTRAJ_'))}
    return {**environment, **extra}


class Project:
    """One Harness with a Claude host configuration, a Main transcript and a fake CLI."""

    def __init__(self, root: Path, *, task: bool = True, effort: str | None = 'high') -> None:
        self.root = root
        self.session = str(uuid.uuid4())
        (root / '.graphtraj').mkdir()
        (root / '.graphtraj/config.yml').write_text(default_configuration_content(root, root))
        if task:
            self.register_task()
        self.fake = root / 'fake'
        self.fake.mkdir()
        claude = self.fake / 'claude'
        claude.write_text(f'#!{sys.executable}\n' + FAKE)
        claude.chmod(0o755)
        self.options({})
        config = root / '.graphtraj/claude-host/config.json'
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({'root': str(root), 'cwd': str(root), 'claude': str(claude),
                                      'channel_file': str(config.parent / 'live/channel.json')}))
        (root / '.claude').mkdir()
        (root / '.claude/settings.local.json').write_text(json.dumps({'hooks': settings_hooks(None)}))
        self.transcript = root / f'{self.session}.jsonl'
        self.transcript.write_text('')
        self.turn('Implement Task 236.', 'Done with the step.', effort=effort)

    def register_task(self) -> None:
        """Give the project one local Task to check."""
        from graphtraj.configuration.project_configuration import load_project_configuration
        from graphtraj.graph.task_graph import register_task
        from test_task_graph import _task

        register_task(load_project_configuration(self.root).state, self.root, _task('236', 'goal'))

    def options(self, options: dict) -> None:
        """Set the fake CLI's behaviour for its next runs."""
        (self.fake / 'options.json').write_text(json.dumps(options))

    def append(self, *records: dict) -> None:
        """Append native transcript records of the Main Session."""
        with self.transcript.open('a') as stream:
            for record in records:
                stream.write(json.dumps({'sessionId': self.session, 'isSidechain': False,
                                         'uuid': str(uuid.uuid4()), **record}) + '\n')

    def turn(self, prompt: str, answer: str, *, effort: str | None = 'high', tool: bool = False) -> None:
        """Append one Main turn: a user prompt and the model's answer."""
        self.append({'type': 'user', 'promptId': str(uuid.uuid4()), 'permissionMode': 'default',
                     'message': {'role': 'user', 'content': prompt}})
        content = [{'type': 'text', 'text': answer}]
        if tool:
            content.insert(0, {'type': 'tool_use', 'id': 'toolu_' + uuid.uuid4().hex, 'name': 'Bash', 'input': {}})
        self.append({'type': 'assistant', **({'effort': effort} if effort else {}), 'requestedModel': MODEL,
                     'message': {'id': 'msg_' + uuid.uuid4().hex, 'model': MODEL, 'role': 'assistant',
                                 'content': content}})

    def event(self, **changes: object) -> dict:
        """The native Stop event Claude Code gives its command hook."""
        return {'hook_event_name': 'Stop', 'session_id': self.session, 'transcript_path': str(self.transcript),
                'cwd': str(self.root), 'permission_mode': 'default', 'stop_hook_active': False, **changes}

    def start(self, environment: dict | None = None, **changes: object) -> subprocess.Popen:
        """Start the configured hook command as Claude Code does."""
        settings = json.loads((self.root / '.claude/settings.local.json').read_text())
        command = settings['hooks']['Stop'][-1]['hooks'][0]['command']
        process = subprocess.Popen(command, shell=True, cwd=self.root, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   env=environment or clean_environment(FAKE_CLAUDE_ROOT=str(self.fake)))
        process.stdin.write(json.dumps(self.event(**changes)))
        process.stdin.close()
        return process

    def stop(self, environment: dict | None = None, **changes: object) -> dict:
        """Run one Stop hook to its end and return its response."""
        process = self.start(environment, **changes)
        output = process.stdout.read()
        assert process.wait(120) == 0, process.stderr.read()
        return json.loads(output)

    def calls(self) -> list[dict]:
        """Every launch of the fake Claude CLI: one per paid checker."""
        path = self.fake / 'calls.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def checks(self) -> list[dict]:
        """Each recorded check: its bound Session and execution record."""
        found = []
        for directory in sorted(self.root.glob('.graphtraj/**/main-sessions/finalize_*/checks/*')):
            execution = directory / 'execution.yml'
            found.append({'session': yaml.safe_load((directory / 'session.yml').read_text()),
                          'execution': yaml.safe_load(execution.read_text()) if execution.exists() else None})
        return found

    def skips(self) -> list[dict]:
        """Every Stop the hook skipped before any paid work."""
        paths = list(self.root.glob('.graphtraj/**/main-sessions/claude-stop-skips.jsonl'))
        return [json.loads(line) for path in paths for line in path.read_text().splitlines()]


@pytest.fixture
def project(tmp_path: Path) -> Project:
    """A project with one local Task and a Claude Main transcript."""
    return Project(tmp_path.resolve())


def result(**fields: object) -> dict:
    """A checker verdict."""
    return {'status': 'waiting', 'conclusion': 'Main may end this turn.', 'reason': 'Member 236 is running.',
            'nodes': ['236'], **fields}


# ---------------------------------------------------------------- configuration

def test_hook_command_is_one_word_per_platform() -> None:
    """The interpreter path stays one word for POSIX shells and Claude Code's Windows Bash."""
    assert hook_command('/opt/my venv/bin/python', windows=False) == \
        "'/opt/my venv/bin/python' -m graphtraj.runtimes.claude.stop_hook"
    assert hook_command(r'C:\Program Files\venv\Scripts\python.exe', windows=True) == \
        '"C:/Program Files/venv/Scripts/python.exe" -m graphtraj.runtimes.claude.stop_hook'


def test_settings_hooks_keep_user_entries_and_replace_ours() -> None:
    """Other events and Stop entries stay; exactly one current copy of ours remains."""
    mine = {'hooks': [{'type': 'command', 'command': 'echo mine'}]}
    old = {'hooks': [{'type': 'command', 'command': '/old/python -m graphtraj.runtimes.claude.stop_hook'}]}
    hooks = settings_hooks({'Stop': [mine, old], 'SubagentStop': [mine]})
    assert hooks['SubagentStop'] == [mine]
    assert hooks['Stop'][0] == mine and len(hooks['Stop']) == 2
    ours = hooks['Stop'][1]['hooks'][0]
    assert ours == {'type': 'command', 'command': hook_command(), 'timeout': 600,
                    'statusMessage': 'GraphTraj: checking task completion'}
    assert settings_hooks(hooks) == hooks
    assert 'SubagentStop' not in settings_hooks(None)


def test_configuration_write_ships_the_hook(tmp_path: Path) -> None:
    """The product's configuration --write adds the Stop hook beside the host's env."""
    root = tmp_path.resolve()
    (root / '.claude').mkdir()
    (root / '.claude/settings.local.json').write_text(json.dumps(
        {'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'echo mine'}]}]}}))
    done = subprocess.run([sys.executable, '-m', 'graphtraj.runtimes.claude.host', 'configuration', '--write',
                           '--project', str(root), '--claude', str(root / 'claude')],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    settings = json.loads((root / '.claude/settings.local.json').read_text())
    assert [entry['hooks'][0]['command'] for entry in settings['hooks']['Stop']] == ['echo mine', hook_command()]
    assert settings['env']['GRAFTLING_CLAUDE_HOST_PYTHON'] == sys.executable
    # Disabling: removing our entry leaves no completion check for Claude Code to run.
    settings['hooks']['Stop'] = settings['hooks']['Stop'][:1]
    assert not any(finalize.is_hook_entry(entry) for entry in settings['hooks']['Stop'])


# ---------------------------------------------------------------- the four results

@pytest.mark.parametrize('verdict,shape', [
    (result(status='completed', reason='Task 236 is integrated.', nodes=[]), {'systemMessage'}),
    (result(), {'systemMessage'}),
    (result(status='actionable', conclusion='Main must continue.', reason='236 has authorized work.'),
     {'decision', 'reason'}),
    (result(status='error', conclusion='Cannot assess.', reason='Task 236 is unreadable.'),
     {'continue', 'stopReason'}),
])
def test_each_status_has_its_native_response(project: Project, verdict: dict, shape: set) -> None:
    """completed/waiting only show; actionable blocks the same Main's stop; error is visible and stops."""
    project.options({'result': verdict})
    response = project.stop()
    assert set(response) == shape
    text = response.get('systemMessage') or response.get('reason') or response.get('stopReason')
    lines = text.splitlines()
    assert lines[0] == f"Completion Check · {verdict['status']}"
    assert lines[1] == f"Conclusion · {verdict['conclusion']}"
    assert lines[2] == f"Reason · {verdict['reason']}"
    # Two responses, one repeated per content block, and one tool call.
    assert lines[-1] == ('Reviewer Usage · This Check · Input 2,032 total · Requests 2 (largest input 1,017) · '
                         'Cached 2,000 (98.4%) · Output 50 (Reasoning 4) · Tools 1')
    if verdict['status'] == 'actionable':
        assert response['decision'] == 'block'
    if verdict['status'] == 'error':
        assert response['continue'] is False
    assert len(project.calls()) == 1


def test_checker_is_a_native_fork_with_the_turns_settings(project: Project) -> None:
    """The fork resumes Main with the turn's actual model, effort and permission mode."""
    project.stop()
    [call] = project.calls()
    argv = call['argv']
    assert argv[argv.index('--resume') + 1] == project.session
    assert '--fork-session' in argv
    assert argv[argv.index('--model') + 1] == MODEL
    assert argv[argv.index('--effort') + 1] == 'high'
    assert argv[argv.index('--permission-mode') + 1] == 'default'
    assert call['checker_env'] == project.session and Path(call['cwd']) == project.root
    # Nothing widens Main's approval: no bypass, allowed-tools or settings override.
    assert not {'--dangerously-skip-permissions', '--allowedTools', '--settings', '--mcp-config'} & set(argv)
    [check] = project.checks()
    execution = check['execution']
    assert execution['outcome'] == 'completed'
    assert execution['session'] == check['session']['session'] != project.session
    assert check['session']['parent'] == project.session
    assert execution['model'] == MODEL and execution['checker_models'] == [MODEL]
    assert execution['effort'] == 'high' and execution['provider'] == 'anthropic'
    assert execution['response_usage'][0] == {'id': 'msg_a', 'input_tokens': 5, 'cache_creation_input_tokens': 10,
                                              'cache_read_input_tokens': 1000, 'output_tokens': 20}
    assert 'task-index.json' in (project.fake / 'prompt.txt').read_text()


def test_unknown_effort_is_not_defaulted(tmp_path: Path) -> None:
    """A turn whose records carry no effort forks without one and records it as unknown."""
    project = Project(tmp_path.resolve(), effort=None)
    project.stop()
    assert '--effort' not in project.calls()[0]['argv']
    assert project.checks()[0]['execution']['effort'] is None


def test_checker_on_another_model_is_an_error(project: Project) -> None:
    """A checker that did not run on Main's model gives no verdict."""
    project.options({'model': 'claude-sonnet-5-5'})
    response = project.stop()
    assert response['continue'] is False
    assert "not Main's model claude-opus-5-5" in response['stopReason']


def test_fenced_result_and_failures(project: Project) -> None:
    """A fenced JSON verdict is read; a failed checker is a visible error."""
    project.options({'result': result(), 'fence': True})
    assert 'Completion Check · waiting' in project.stop()['systemMessage']
    project.turn('Next step.', 'ok')
    project.options({'exit': 3})
    response = project.stop()
    assert 'Completion Check · error' in response['stopReason']
    assert 'without a result (exit 3)' in response['stopReason']
    project.turn('Again.', 'ok')
    project.options({'refuse': 'error: unknown option --fork-session'})
    response = project.stop()
    assert 'before creating its native fork (exit 2; stderr: error: unknown option --fork-session)' \
        in response['stopReason']
    assert len(project.checks()) == 2  # The refused launch bound no checker.


# ---------------------------------------------------------------- Main only

def test_checker_own_stop_is_skipped_before_paid_work(project: Project) -> None:
    """The fork runs the project's Stop hook for itself; it skips, so one check stays one launch."""
    project.options({'result': result(), 'stop_hook': True})
    assert 'Completion Check · waiting' in project.stop()['systemMessage']
    [hooked] = [json.loads(line) for line in (project.fake / 'checker-hooks.jsonl').read_text().splitlines()]
    assert hooked['code'] == 0
    assert json.loads(hooked['stdout']) == {
        'systemMessage': 'Completion check skipped: this Claude Code is a completion checker fork.'}
    assert len(project.calls()) == 1 and len(project.checks()) == 1
    [skip] = project.skips()
    assert skip['session'] == project.checks()[0]['session']['session']

    # Without the environment marker its recorded Session still never recurses.
    child = project.checks()[0]['session']['session']
    response = project.stop(session_id=child)
    assert response == {'systemMessage': f'Completion check skipped: Session {child} is a recorded completion checker.'}
    assert len(project.calls()) == 1


def test_members_children_and_subagents_never_check(project: Project) -> None:
    """A GraphTraj member, a subagents-tool child and a native subagent end without any checker."""
    member = str(uuid.uuid4())
    from graphtraj.workspace.runner_project import discover_runner_directory

    record = discover_runner_directory(project.root) / 'sessions/research@x1/session.yml'
    record.parent.mkdir(parents=True)
    record.write_text(yaml.safe_dump({'session': member}))
    assert 'recorded GraphTraj member' in project.stop(session_id=member)['systemMessage']
    child = clean_environment(FAKE_CLAUDE_ROOT=str(project.fake), GRAFTLING_MEMBER_RUN='x')
    assert 'subagents tool started' in project.stop(child)['systemMessage']
    assert 'native subagent' in project.stop(agent_id='a1')['systemMessage']
    assert project.stop(hook_event_name='SubagentStop') == {}
    assert project.calls() == [] and project.checks() == []
    assert len(project.skips()) == 3


def test_sidechain_transcript_is_not_main(project: Project) -> None:
    """A subagent transcript cannot be bound as Main."""
    project.append({'type': 'user', 'isSidechain': True, 'message': {'role': 'user', 'content': 'x'}})
    response = project.stop()
    assert response['continue'] is False and 'sidechain' in response['stopReason']
    assert project.calls() == []


# ---------------------------------------------------------------- cost and repeat controls

def test_empty_task_graph_starts_no_checker(tmp_path: Path) -> None:
    """No local Task: a brief completed message, no usage line, no checker."""
    project = Project(tmp_path.resolve(), task=False)
    response = project.stop()
    lines = response['systemMessage'].splitlines()
    assert lines[0] == 'Completion Check · completed'
    assert not any(line.startswith('Reviewer Usage') for line in lines)
    assert project.calls() == []


def test_same_boundary_and_notice_turns_reuse_the_result(project: Project) -> None:
    """A repeated Stop or a notice-only turn starts no checker; new user input does."""
    project.options({'result': result()})
    assert 'waiting' in project.stop()['systemMessage']
    assert project.stop() == {}
    # Claude Code's own records after the verdict are not a new boundary.
    project.append({'type': 'system', 'content': 'Stop hook feedback'})
    assert project.stop(stop_hook_active=True) == {}
    project.append({'type': 'user', 'promptId': 'p', 'message': {'role': 'user', 'content':
                    '[Graftling notice from research@x1 · report-submitted]\nReport ready.'}},
                   {'type': 'assistant', 'effort': 'high', 'requestedModel': MODEL, 'message': {'id': 'msg_n', 'model': MODEL,
                                                                     'content': [{'type': 'text', 'text': 'Noted.'}]}})
    assert project.stop() == {}
    assert len(project.calls()) == 1
    project.turn('Please continue with 236.', 'Working.', tool=True)
    assert 'waiting' in project.stop()['systemMessage']
    assert len(project.calls()) == 2
    # Each Main Stop is kept with its native fields only, beside the binding.
    events = [json.loads(line) for path in project.root.glob('.graphtraj/**/finalize_*/stop-events.jsonl')
              for line in path.read_text().splitlines()]
    assert len(events) == 5 and {event['session_id'] for event in events} == {project.session}
    assert set(events[0]) == {'hook_event_name', 'session_id', 'transcript_path', 'cwd', 'permission_mode',
                              'stop_hook_active', 'received_at', 'pid'}


def test_concurrent_stops_on_one_boundary_start_one_checker(project: Project) -> None:
    """Two deliveries of one Stop share one checker launch."""
    project.options({'result': result(), 'wait_for': 'release'})
    first = project.start()
    while not (project.fake / 'started').exists():
        time.sleep(0.05)
    second = project.start()
    time.sleep(1)
    (project.fake / 'release').touch()
    outputs = [json.loads(process.stdout.read()) for process in (first, second)]
    assert [process.wait(60) for process in (first, second)] == [0, 0]
    assert sorted(map(bool, outputs)) == [False, True]
    assert len(project.calls()) == 1


def test_user_pause_starts_no_paid_check(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """The Claude Main records its pause through the host; paused Stops start no checker."""
    from graphtraj.execution import main_finalize
    from graphtraj.execution.runner_connection import parent_connection
    from graphtraj.workspace.runner_project import discover_runner_directory

    project.stop()  # The first verified Stop associates this Session.
    runner = discover_runner_directory(project.root)
    connection = {'runtime': 'claude', 'session': project.session, 'runner': str(runner)}
    monkeypatch.setattr(main_finalize, 'current_host_connection', lambda: None)
    with parent_connection(connection):
        bound = main_finalize.bind_main_finalize('issue-236', project.root, paused=True)
    assert bound['user_pause'] == {'paused': True, 'revision': 1}
    assert bound['hook']['hooks']['Stop'][0]['hooks'][0]['command'] == hook_command()
    project.turn('Pause the implementation; explain first.', 'Here is the explanation.')
    assert project.stop() == {}
    project.turn('Why?', 'Because.')
    assert project.stop() == {}
    assert len(project.calls()) == 1
    with parent_connection(connection):
        assert main_finalize.bind_main_finalize('issue-236', project.root, paused=False)['user_pause']['paused'] is False
    assert 'Completion Check' in project.stop()['systemMessage']
    assert len(project.calls()) == 2
    # Other hosts keep their refusal; Codex is unchanged.
    with parent_connection({'runtime': 'pi', 'session': 's'}):
        with pytest.raises(Exception, match='unavailable'):
            main_finalize.bind_main_finalize('x', project.root, paused=True)


def test_new_input_during_the_check_cancels_it_silently(project: Project) -> None:
    """Queued input makes the snapshot stale: the checker stops, nothing is shown, the next Stop checks."""
    project.options({'result': result(), 'wait_for': 'never'})
    process = project.start()
    while not (project.fake / 'started').exists():
        time.sleep(0.05)
    project.append({'type': 'queue-operation', 'operation': 'enqueue', 'timestamp': 'now'})
    assert json.loads(process.stdout.read()) == {}
    assert process.wait(60) == 0
    [check] = project.checks()
    assert check['execution']['outcome'] == 'cancelled'
    assert check['execution']['cancellation']['record'] == 'queue-operation'
    assert not (project.fake / 'finished').exists()
    project.options({'result': result()})
    project.turn('The queued message.', 'Answered.')
    assert 'waiting' in project.stop()['systemMessage']


@pytest.mark.skipif(os.name == 'nt', reason='SIGTERM to a shell-started hook is POSIX')
def test_host_ending_the_hook_cancels_silently(project: Project) -> None:
    """Claude Code ending the hook stops the checker and shows nothing."""
    project.options({'result': result(), 'wait_for': 'never'})
    environment = clean_environment(FAKE_CLAUDE_ROOT=str(project.fake))
    command = [sys.executable, '-m', 'graphtraj.runtimes.claude.stop_hook']
    process = subprocess.Popen(command, cwd=project.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, env=environment)
    process.stdin.write(json.dumps(project.event()))
    process.stdin.close()
    while not (project.fake / 'started').exists():
        time.sleep(0.05)
    time.sleep(0.3)
    process.send_signal(signal.SIGTERM)
    assert json.loads(process.stdout.read()) == {}
    assert process.wait(60) == 0
    [check] = project.checks()
    assert check['execution']['outcome'] == 'cancelled'
    pid = project.calls()[0]['pid']
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.mark.skipif(os.name == 'nt', reason='stale recovery is POSIX, as for Codex')
def test_unrecorded_checker_is_stopped_by_the_next_stop(project: Project) -> None:
    """A checker whose hook vanished is stopped and recorded by the next Stop."""
    import hashlib

    project.options({'result': result()})
    project.stop()
    binding = next(project.root.glob('.graphtraj/**/main-sessions/finalize_*'))
    child = str(uuid.uuid4())
    directory = binding / 'checks' / hashlib.sha256(child.encode()).hexdigest()
    directory.mkdir()
    (directory / 'session.yml').write_text(yaml.safe_dump({'runtime': 'claude', 'session': child}))
    orphan = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)
    (directory / 'process.yml').write_text(yaml.safe_dump(
        {'pid': orphan.pid, 'executable': str(Path(sys.executable).resolve())}))
    project.turn('Next.', 'ok')
    project.stop()
    assert orphan.wait(10) is not None
    execution = yaml.safe_load((directory / 'execution.yml').read_text())
    assert execution['outcome'] == 'cancelled' and execution['cancellation']['terminated_pid'] == orphan.pid


# ---------------------------------------------------------------- the response arrives after the Stop (correction 2)

def late_turn(project: Project, prompt: str) -> str:
    """Append the real run's record shape before the response (Bx): the prompt, two attachments, api-request
    records and data-flow records. Return the response line Claude Code writes later."""
    project.append({'type': 'user', 'promptId': 'p-late', 'permissionMode': 'auto',
                    'message': {'role': 'user', 'content': prompt}},
                   {'type': 'attachment', 'attachment': {'type': 'deferred_tools_delta'}},
                   {'type': 'attachment', 'attachment': {'type': 'mcp_instructions_delta'}},
                   {'type': 'api-request-blob', 'hash': 'h'}, {'type': 'api-request', 'id': 'r'},
                   {'type': 'data-flow-records'})
    return json.dumps({'sessionId': project.session, 'isSidechain': False, 'uuid': str(uuid.uuid4()),
                       'type': 'assistant', 'effort': 'high', 'requestedModel': MODEL,
                       'message': {'id': 'msg_late', 'model': MODEL, 'role': 'assistant',
                                   'content': [{'type': 'text', 'text': 'starting'}]}}) + '\n'


def test_a_response_written_after_the_stop_is_awaited(project: Project) -> None:
    """The real B shape: Stop names its response before the file holds it; a partly written line completes later."""
    project.options({'result': result()})
    line = late_turn(project, 'Now our goal is Task 2. Reply with exactly one line: starting.')
    process = project.start(last_assistant_message='starting', effort='xhigh', permission_mode='auto')
    time.sleep(0.6)
    with project.transcript.open('a') as stream:
        stream.write(line[:40])  # partly written: not a record yet
        stream.flush()
        time.sleep(0.6)
        stream.write(line[40:])
    project.append({'type': 'system', 'subtype': 'stop_hook_summary'})
    response = json.loads(process.stdout.read())
    assert process.wait(60) == 0, process.stderr.read()
    assert 'Completion Check · waiting' in response['systemMessage']
    [call] = project.calls()
    argv = call['argv']
    # The event's own effort and mode are preferred to the transcript's.
    assert argv[argv.index('--effort') + 1] == 'xhigh' and argv[argv.index('--permission-mode') + 1] == 'auto'
    [check] = project.checks()
    # The snapshot holds the final response, so the fork sees it.
    content = project.transcript.read_bytes()
    assert content.index(b'msg_late') < check['execution']['snapshot_offset'] <= len(content)


def test_the_awaited_response_never_coming_is_a_visible_error(project: Project) -> None:
    """The wait is bounded; its expiry is an error naming the wait, and no checker starts."""
    late_turn(project, 'Reply starting.')
    started = time.monotonic()
    response = project.stop(last_assistant_message='starting')
    assert 4.5 < time.monotonic() - started < 30
    assert response['continue'] is False
    assert 'no native model response after waiting 5 s for the response the Stop names' in response['stopReason']
    assert project.calls() == []


def test_no_named_response_and_none_in_the_file_errs_at_once(project: Project) -> None:
    """A Stop that names no response does not wait."""
    late_turn(project, 'Reply starting.')
    started = time.monotonic()
    response = project.stop()
    assert time.monotonic() - started < 4.5
    assert response['stopReason'].count('no native model response; its actual model is unknown') == 1
    assert project.calls() == []


def test_turn_waits_for_the_final_response_after_tool_work(tmp_path: Path) -> None:
    """With earlier responses already written, the snapshot still waits for the final one the Stop names."""
    session = str(uuid.uuid4())
    path = tmp_path / 't.jsonl'
    record = lambda **fields: json.dumps({'sessionId': session, **fields}) + '\n'
    path.write_text(record(type='user', uuid='u1', message={'content': 'go'})
                    + record(type='assistant', message={'id': 'm1', 'model': MODEL, 'content': [{'type': 'tool_use'}]})
                    + record(type='user', message={'content': [{'type': 'tool_result'}]}))

    def late() -> None:
        time.sleep(0.5)
        with path.open('a') as stream:
            stream.write(record(type='assistant', effort='max',
                                message={'id': 'm2', 'model': MODEL, 'content': [{'type': 'text', 'text': 'done'}]}))

    threading.Thread(target=late).start()
    turn = finalize.current_turn(path, session, last_message='done', wait=5)
    assert turn['effort'] == 'max' and turn['offset'] == path.stat().st_size


# ---------------------------------------------------------------- native records

def test_turn_reads_the_last_real_response(tmp_path: Path) -> None:
    """Synthetic error responses are not the turn's model; a turn without a response is an error."""
    session = str(uuid.uuid4())
    path = tmp_path / 't.jsonl'
    records = [
        {'type': 'user', 'sessionId': session, 'uuid': 'u1', 'promptId': 'p1', 'permissionMode': 'auto',
         'message': {'content': 'go'}},
        {'type': 'assistant', 'sessionId': session, 'effort': 'max', 'message': {'model': MODEL, 'content': []}},
        {'type': 'assistant', 'sessionId': session, 'message': {'model': '<synthetic>', 'content': []}},
        {'type': 'user', 'sessionId': session, 'message': {'content': [{'type': 'tool_result'}]}},
    ]
    path.write_text(''.join(json.dumps(record) + '\n' for record in records) + '{"partial')
    turn = finalize.current_turn(path, session)
    assert (turn['model'], turn['effort'], turn['permission_mode'], turn['prompt']) == (MODEL, 'max', 'auto', 'u1')
    assert turn['offset'] == path.stat().st_size - len('{"partial')
    path.write_text(json.dumps(records[0]) + '\n')
    with pytest.raises(ValueError, match='no native model response'):
        finalize.current_turn(path, session)
    with pytest.raises(ValueError, match='does not belong'):
        finalize.current_turn(path, str(uuid.uuid4()))


def test_usage_counts_each_response_once_and_keeps_unknowns() -> None:
    """Repeated content events count once; missing fields stay unknown, never zero."""
    usage = ClaudeCheckUsage()
    assert usage.finish().summary().startswith('Input unknown total')
    usage.observe({'type': 'system', 'subtype': 'init'})
    usage.observe({'type': 'assistant', 'message': {'id': 'm', 'model': MODEL, 'usage': {
        'input_tokens': 3, 'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 7, 'output_tokens': 1}}})
    usage.observe({'type': 'assistant', 'message': {'id': 'm', 'model': MODEL, 'usage': {
        'input_tokens': 3, 'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 7, 'output_tokens': 9}}})
    finished = usage.finish()
    assert (finished.input_tokens, finished.cached_input_tokens, finished.output_tokens,
            finished.reasoning_tokens, finished.model_requests) == (10, 7, 9, None, 1)
