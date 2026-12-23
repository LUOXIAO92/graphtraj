"""Antigravity Main completion check through its Stop hook, with an ``agy acp`` stand-in only.

No Antigravity and no real ``agy`` runs: ``agy`` on ``PATH`` is a stand-in that
speaks the Agent Client Protocol in the shapes the plugin's checker uses
(``initialize``, ``session/new``, ``session/set_model``,
``session/set_config_option``, ``session/prompt``, ``session/cancel``) and
records every start and request. Main's ``transcript.jsonl`` is written here in
agy's step shape (``USER_INPUT``, ``PLANNER_RESPONSE``, ``GENERIC``,
``SYSTEM_MESSAGE``). Model ids are stand-in names.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid

import pytest
import yaml

import graphtraj
from graphtraj.configuration.project_configuration import default_configuration_content
from graphtraj.runtimes.antigravity import finalize, stop_hook
from graphtraj.runtimes.antigravity.finalize import CHECKER_ENV, AntigravityCheckUsage

MAIN_MODEL = 'standin-main-high'

STANDIN = r'''
import json, os, sys, threading, time, uuid
from pathlib import Path
state = Path(os.environ['AGY_STANDIN_STATE'])
options = json.loads((state / 'options.json').read_text())
if sys.argv[1:3] == ['conversations', 'clean']:
    with (state / 'cleanups.jsonl').open('a') as stream:
        stream.write(json.dumps({'argv': sys.argv[1:], 'cwd': os.getcwd(),
                                 'env': sorted(os.environ),
                                 'checker': os.environ.get('GRAPHTRAJ_ANTIGRAVITY_FINALIZE_CHECKER')}) + '\n')
    sys.exit(int(options.get('cleanup_exit', 0)))
with (state / 'calls.jsonl').open('a') as stream:
    stream.write(json.dumps({'argv': sys.argv[1:], 'cwd': os.getcwd(), 'pid': os.getpid(),
                             'env': sorted(os.environ), 'checker': os.environ.get('GRAPHTRAJ_ANTIGRAVITY_FINALIZE_CHECKER')}) + '\n')
lock = threading.Lock()
cancel = threading.Event()
answers = {}
model = ['standin-main-high']
MODELS = ['standin-main-high', 'standin-main-low', 'standin-light-low']

def write(message):
    with lock:
        print(json.dumps(message), flush=True)

def update(sid, body):
    write({'jsonrpc': '2.0', 'method': 'session/update', 'params': {'sessionId': sid, 'update': body}})

def prompt(rid, sid, text):
    (state / 'prompt.txt').write_text(text)
    if options.get('tool'):
        update(sid, {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'Let me look. '}})
        update(sid, {'sessionUpdate': 'tool_call', 'toolCallId': 'call_1', 'name': 'view_file', 'status': 'in_progress'})
        update(sid, {'sessionUpdate': 'tool_call_update', 'toolCallId': 'call_1', 'status': 'completed'})
        write({'jsonrpc': '2.0', 'id': 'perm-1', 'method': 'session/request_permission', 'params': {
            'sessionId': sid, 'toolCall': {'toolCallId': 'call_2', 'name': 'run_command'},
            'options': [{'optionId': 'allow', 'name': 'Allow', 'kind': 'allow_once'},
                        {'optionId': 'deny', 'name': 'Deny', 'kind': 'reject_once'}]}})
        while 'perm-1' not in answers:
            time.sleep(0.02)
        (state / 'permission.json').write_text(json.dumps(answers['perm-1']))
        update(sid, {'sessionUpdate': 'tool_call', 'toolCallId': 'call_2', 'name': 'run_command', 'status': 'failed'})
    if options.get('permission'):
        # agy asks before a tool of this kind outside the session's directories (680: read_file of a project file)
        kind = options['permission']
        write({'jsonrpc': '2.0', 'id': 'perm-2', 'method': 'session/request_permission', 'params': {
            'sessionId': sid, 'toolCall': {'toolCallId': 'call_3', 'kind': kind, 'title': kind + ' probe-680.txt'},
            'options': [{'optionId': 'allow', 'name': 'Allow', 'kind': 'allow_once'},
                        {'optionId': 'deny', 'name': 'Deny', 'kind': 'reject_once'}]}})
        while 'perm-2' not in answers:
            time.sleep(0.02)
        (state / 'permission-2.json').write_text(json.dumps(answers['perm-2']))
        if answers['perm-2'].get('result', {}).get('outcome', {}).get('optionId') == 'allow' and kind != 'read':
            (state / 'side-effect.txt').write_text(kind)
    (state / 'started').write_text(sid)
    while options.get('hold') and not cancel.is_set():
        time.sleep(0.02)
    if cancel.is_set():
        (state / 'cancelled').write_text(sid)
        write({'jsonrpc': '2.0', 'id': rid, 'result': {'stopReason': 'cancelled', 'usage': {
            'inputTokens': 9, 'cachedReadTokens': 0, 'outputTokens': 0, 'thoughtTokens': 0, 'totalTokens': 9}}})
        return
    verdict = options['raw'] if 'raw' in options else json.dumps(options['result'])
    if options.get('fence'):
        verdict = '```json\n' + verdict + '\n```'
    half = len(verdict) // 2
    for part in [chunk for chunk in (verdict[:half], verdict[half:]) if chunk]:
        update(sid, {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': part}})
    write({'jsonrpc': '2.0', 'id': rid, 'result': {'stopReason': 'end_turn', 'usage': options.get('usage', {
        'inputTokens': 1200, 'cachedReadTokens': 3400, 'cachedWriteTokens': 0, 'outputTokens': 150,
        'thoughtTokens': 60, 'totalTokens': 4750})}})
    (state / 'finished').write_text(sid)

for line in sys.stdin:
    message = json.loads(line)
    with (state / 'requests.jsonl').open('a') as stream:
        stream.write(json.dumps(message) + '\n')
    method, params, rid = message.get('method'), message.get('params') or {}, message.get('id')
    if method is None:
        answers[rid] = message
    elif method == 'initialize':
        write({'jsonrpc': '2.0', 'id': rid, 'result': {'protocolVersion': 1, 'agentCapabilities': {'loadSession': True}}})
    elif method == 'session/new':
        sid = str(uuid.uuid4())
        write({'jsonrpc': '2.0', 'id': rid, 'result': {'sessionId': sid, 'models': {
            'currentModelId': model[0], 'availableModels': [{'modelId': m} for m in MODELS]}}})
    elif method == 'session/set_model':
        if params['modelId'] not in MODELS:
            write({'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32602, 'message': 'Unknown model: ' + params['modelId']}})
        else:
            model[0] = params['modelId']
            write({'jsonrpc': '2.0', 'id': rid, 'result': {}})
    elif method == 'session/set_config_option':
        write({'jsonrpc': '2.0', 'id': rid, 'result': {'configOptions': []}})
    elif method == 'session/prompt':
        text = ''.join(block.get('text', '') for block in params['prompt'])
        threading.Thread(target=prompt, args=(rid, params['sessionId'], text), daemon=True).start()
    elif method == 'session/cancel':
        cancel.set()
'''


def clean_environment(**extra: str) -> dict:
    """This test's own process may be a GraphTraj member; the hook under test must not inherit that."""
    kept = {key: value for key, value in os.environ.items()
            if not key.upper().startswith(('GRAFTLING_', 'GRAPHTRAJ_', 'ANTIGRAVITY_'))}
    return {**kept, **extra}


def verdict(**fields: object) -> dict:
    """A checker verdict."""
    return {'status': 'waiting', 'conclusion': 'Main may end this turn.', 'reason': 'Member 236 is running.',
            'nodes': ['236'], **fields}


class Project:
    """A GraphTraj project with the Antigravity plugin written, a Main transcript and a stand-in agy."""

    def __init__(self, root: Path, *, task: bool = True) -> None:
        self.root = root
        self.conversation = str(uuid.uuid4())
        (root / '.graphtraj').mkdir()
        (root / '.graphtraj/config.yml').write_text(default_configuration_content(root, root))
        if task:
            from graphtraj.configuration.project_configuration import load_project_configuration
            from graphtraj.graph.task_graph import register_task
            from test_task_graph import _task

            register_task(load_project_configuration(root).state, root, _task('236', 'goal'))
        self.bin   = root / 'standin-bin'
        self.state = root / 'standin-state'
        self.bin.mkdir()
        self.state.mkdir()
        agy = self.bin / 'agy'
        agy.write_text(f'#!{sys.executable}\n' + STANDIN)
        agy.chmod(0o755)
        self.options({'result': verdict()})
        self.home = root / 'home'
        self.home.mkdir()
        self.configure()
        brain = root / 'agy-data' / 'brain' / self.conversation / '.system_generated' / 'logs'
        brain.mkdir(parents=True)
        self.transcript = brain / 'transcript_full.jsonl'
        self.transcript.write_text('')
        self.turn('Implement Task 236.', 'Done with the step.')

    def environment(self, **extra: str) -> dict:
        """The hook's environment as agy gives it: this checkout, the stand-in agy first on PATH."""
        source = str(Path(graphtraj.__file__).parents[1])
        return clean_environment(**{'HOME': str(self.home), 'AGY_STANDIN_STATE': str(self.state),
                                    'PATH': str(self.bin) + os.pathsep + os.environ.get('PATH', ''),
                                    'PYTHONPATH': source + os.pathsep + os.environ.get('PYTHONPATH', ''), **extra})

    def configure(self) -> subprocess.CompletedProcess:
        """Run the host's ``configuration --write`` as a user would."""
        done = subprocess.run([sys.executable, '-m', 'graphtraj.runtimes.antigravity.host', 'configuration',
                               '--project', str(self.root), '--write', '--no-sidecar'],
                              capture_output=True, text=True, timeout=60, env=self.environment())
        assert done.returncode == 0, done.stderr
        return done

    def options(self, options: dict) -> None:
        """Set the stand-in agy's behaviour for its next runs."""
        (self.state / 'options.json').write_text(json.dumps(options))

    def append(self, *steps: dict) -> None:
        """Append transcript steps in agy's shape, numbering them."""
        lines = self.transcript.read_text().splitlines()
        with self.transcript.open('a') as stream:
            for index, step in enumerate(steps, start=len(lines)):
                stream.write(json.dumps({'step_index': index, 'status': 'DONE',
                                         'created_at': '2026-12-01T00:00:00Z', **step}) + '\n')

    def user(self, text: str) -> None:
        """Append one real user input."""
        self.append({'source': 'USER_EXPLICIT', 'type': 'USER_INPUT', 'content': f'<USER_REQUEST>\n{text}'})

    def turn(self, prompt: str, answer: str, *, tool: bool = False, model: str = MAIN_MODEL) -> None:
        """Append one Main turn: the user input, optionally a tool call with a large result, and the answer."""
        self.user(prompt)
        if tool:
            self.append({'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'model': model, 'input_tokens': 10,
                         'tool_calls': [{'name': 'run_command', 'args': {'CommandLine': 'cat big.log',
                                                                         'toolSummary': 'Read the build log'}}]},
                        {'source': 'MODEL', 'type': 'GENERIC', 'content': 'TOOL-RESULT-BODY ' * 500})
        self.append({'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'model': model, 'input_tokens': 10,
                     'content': answer, 'thinking': 'MAIN-THINKING'})

    def event(self, **changes: object) -> dict:
        """The Stop event agy gives the plugin's hook."""
        return {'hookEventName': 'Stop', 'conversationId': self.conversation,
                'transcriptPath': str(self.transcript), 'cwd': str(self.root), 'workspacePaths': [str(self.root)],
                'lastUserInput': 'Implement Task 236.', 'modelName': MAIN_MODEL, 'terminationReason': 'NO_TOOL_CALL',
                'continuationActive': False, 'fullyIdle': True, 'executionNum': 1, **changes}

    def command(self) -> str:
        """The Stop command ``configuration --write`` put in the plugin's ``hooks.json``."""
        hooks = json.loads((self.root / '.agents/plugins/graphtraj/hooks.json').read_text())['graphtraj']
        [handler] = hooks['Stop']
        return handler['command']

    def start(self, environment: dict | None = None, **changes: object) -> subprocess.Popen:
        """Run the plugin's Stop command through a shell in the plugin directory, as agy does."""
        process = subprocess.Popen(self.command(), shell=True, cwd=self.root / '.agents/plugins/graphtraj',
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, env=environment or self.environment())
        process.stdin.write(json.dumps(self.event(**changes)))
        process.stdin.close()
        return process

    def stop(self, environment: dict | None = None, **changes: object) -> dict:
        """Run one Stop to its end and return what agy reads."""
        process = self.start(environment, **changes)
        output  = process.stdout.read()
        assert process.wait(120) == 0, process.stderr.read()
        return json.loads(output)

    def calls(self) -> list[dict]:
        """Every start of the stand-in agy: one per paid checker."""
        path = self.state / 'calls.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def requests(self) -> list[dict]:
        """Every message the checker sent to the stand-in agy."""
        path = self.state / 'requests.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def records(self, name: str) -> list[dict]:
        """The JSON lines the hook keeps beside the Main bindings."""
        paths = list(self.root.glob(f'.graphtraj/**/main-sessions/{name}'))
        return [json.loads(line) for path in paths for line in path.read_text().splitlines()]

    def messages(self) -> list[str]:
        """The completed, waiting and error messages agy has no field for."""
        return [record['message'] for record in self.records(stop_hook.MESSAGES)]

    def checks(self) -> list[dict]:
        """Each recorded check: its bound Session and execution record."""
        found = []
        for directory in sorted(self.root.glob('.graphtraj/**/main-sessions/finalize_*/checks/*')):
            execution = directory / 'execution.yml'
            found.append({'session': yaml.safe_load((directory / 'session.yml').read_text()),
                          'execution': yaml.safe_load(execution.read_text()) if execution.exists() else None})
        return found


@pytest.fixture
def project(tmp_path: Path) -> Project:
    """A project with one local Task and an Antigravity Main transcript."""
    return Project(tmp_path.resolve())


# ---------------------------------------------------------------- configuration

def test_configuration_delivers_the_stop_check_and_keeps_the_checker_override(project: Project) -> None:
    """--write puts the check at Stop, graftling's hook elsewhere, and keeps a local checker override."""
    from graphtraj.runtimes.antigravity.host import read_configuration

    hooks = json.loads((project.root / '.agents/plugins/graphtraj/hooks.json').read_text())['graphtraj']
    assert 'graphtraj.runtimes.antigravity.stop_hook' in project.command()
    assert hooks['Stop'][0]['timeout'] == finalize.HOOK_TIMEOUT_SECONDS
    assert all('graftling.antigravity.hook' in handler['command']
               for handler in (hooks['SessionStart'][0], hooks['PreInvocation'][0]))
    config = project.root / '.graphtraj/antigravity-host/config.json'
    document = json.loads(config.read_text())
    document['checker'] = {'model': 'standin-light-low', 'reasoning_effort': 'low'}
    config.write_text(json.dumps(document))
    project.configure()
    assert json.loads(config.read_text())['checker'] == {'model': 'standin-light-low', 'reasoning_effort': 'low'}
    assert read_configuration(config)[1] == project.root


# ---------------------------------------------------------------- the four results

def test_actionable_continues_the_same_main_with_a_layered_reason(project: Project) -> None:
    """actionable answers decision continue; the checker ran Main's model in an empty directory."""
    project.options({'result': verdict(status='actionable', conclusion='Main must continue this turn.',
                                       reason='Task 236 has unfinished work.')})
    answer = project.stop()
    assert set(answer) == {'decision', 'reason'} and answer['decision'] == 'continue'
    lines = answer['reason'].splitlines()
    assert lines[0] == 'Completion Check · actionable' and lines[-1].startswith('Reviewer Usage · This Check · ')
    [call] = project.calls()
    assert call['argv'][:2] == ['acp', '--stdio'] and call['checker'] == project.conversation
    assert not any(name.upper().startswith(('ANTIGRAVITY_', 'GRAFTLING_')) for name in call['env'])
    assert not Path(call['cwd']).is_relative_to(project.root) and not Path(call['cwd']).exists()
    methods = [request.get('method') for request in project.requests()]
    assert methods[:3] == ['initialize', 'session/new', 'session/prompt']  # Main's model is already current.
    new = next(request for request in project.requests() if request.get('method') == 'session/new')
    assert new['params']['mcpServers'] == []
    [check] = project.checks()
    assert check['session']['runtime'] == 'antigravity' and check['session']['parent'] == project.conversation
    assert check['execution']['model'] == MAIN_MODEL and check['execution']['model_source'] == 'main-turn'


@pytest.mark.parametrize('status', ['completed', 'waiting'])
def test_completed_and_waiting_allow_the_stop_and_keep_the_full_result(project: Project, status: str) -> None:
    """completed and waiting answer {} (agy's Stop has no message field); the message and usage are recorded."""
    project.options({'result': verdict(status=status), 'fence': True})
    assert project.stop() == {}
    [message] = project.messages()
    assert message.splitlines()[0] == f'Completion Check · {status}'
    [check] = project.checks()
    execution = check['execution']
    assert execution['outcome'] == 'completed' and json.loads(execution['output'])['status'] == status
    assert execution['usage']['input_tokens'] == 4600 and execution['usage']['cached_input_tokens'] == 3400
    assert execution['snapshot_offset'] == project.transcript.stat().st_size


def test_checker_failure_is_an_error_message_never_a_verdict(project: Project) -> None:
    """An unparsable checker answer allows the stop with a visible error record."""
    project.options({'result': 'not a verdict'})
    assert project.stop() == {}
    [message] = project.messages()
    assert message.splitlines()[0] == 'Completion Check · error'


def test_no_agy_on_path_is_an_error(project: Project) -> None:
    """Without agy no checker starts and the failure is recorded."""
    environment = project.environment(PATH=os.path.dirname(sys.executable))
    assert project.stop(environment) == {}
    [message] = project.messages()
    assert 'agy was not found on PATH' in message


# ---------------------------------------------------------------- prompt and model

def test_prompt_puts_the_static_part_first_and_trims_tool_results(project: Project) -> None:
    """Static checker prompt, then the slice since the latest summary; tool results and thinking left out."""
    project.turn('Old request before compaction.', 'Old answer.')
    project.append({'source': 'SYSTEM', 'type': 'SYSTEM_MESSAGE',
                    'content': '<CONTEXT_SUMMARY>\nThe user asked for Task 236.\n</CONTEXT_SUMMARY>'})
    project.turn('Continue Task 236.', 'Checked the log.', tool=True)
    project.stop()
    prompt = (project.state / 'prompt.txt').read_text()
    static = prompt.index("You are Main's direct finish-check checker.")
    note   = prompt.index('separate `agy acp` session')
    sliced = prompt.index('Main conversation snapshot:')
    assert static == 0 and static < note < sliced
    assert f'{project.transcript} up to byte {project.transcript.stat().st_size}' in prompt
    assert 'The user asked for Task 236.' in prompt and '[user] <USER_REQUEST>\nContinue Task 236.' in prompt
    assert '[assistant tool call] run_command: Read the build log' in prompt
    assert 'TOOL-RESULT-BODY' not in prompt and 'MAIN-THINKING' not in prompt
    assert 'Old request before compaction.' not in prompt
    # Successive checks share everything up to the slice.
    first = prompt[:sliced]
    project.turn('One more step.', 'Done.')
    project.stop()
    assert (project.state / 'prompt.txt').read_text()[:sliced] == first


def test_local_override_selects_the_checker_model_and_level(project: Project) -> None:
    """A host configuration checker override switches model and thinking level before the prompt."""
    config = project.root / '.graphtraj/antigravity-host/config.json'
    config.write_text(json.dumps({**json.loads(config.read_text()),
                                  'checker': {'model': 'standin-light-low', 'reasoning_effort': 'low'}}))
    project.stop()
    requests = {request.get('method'): request for request in project.requests()}
    assert requests['session/set_model']['params']['modelId'] == 'standin-light-low'
    assert requests['session/set_config_option']['params'] == {
        'sessionId': requests['session/prompt']['params']['sessionId'], 'configId': 'thought_level', 'value': 'low'}
    [check] = project.checks()
    assert check['execution']['model'] == 'standin-light-low' and check['execution']['main_model'] == MAIN_MODEL
    assert check['execution']['model_source'] == 'checker-config'


def test_main_model_of_the_turn_is_the_default(project: Project) -> None:
    """Without an override the turn's own model is set when agy starts on another."""
    project.turn('Use the low level now.', 'Done.', model='standin-main-low')
    project.stop()
    requests = {request.get('method'): request for request in project.requests()}
    assert requests['session/set_model']['params']['modelId'] == 'standin-main-low'
    assert 'session/set_config_option' not in requests


# ---------------------------------------------------------------- only Main, never recursive

@pytest.mark.parametrize('changes, extra, reason', [
    ({}, {CHECKER_ENV: 'x'}, 'completion checker'),
    ({}, {'GRAFTLING_CONNECTION': 'x'}, 'GraphTraj member'),
    ({}, {'GRAFTLING_MEMBER_RUN': 'x'}, 'GraphTraj member'),
    ({'rootConversationId': str(uuid.uuid4())}, {}, 'subagent'),
    ({'parentConversationId': str(uuid.uuid4())}, {}, 'subagent'),
    ({'lastUserInput': ''}, {}, 'subagent'),
    ({'terminationReason': 'USER_CANCELED'}, {}, 'cancelled'),
])
def test_non_main_stops_skip_before_paid_work(project: Project, changes: dict, extra: dict, reason: str) -> None:
    """Checkers, members, Antigravity subagents and user-cancelled turns start nothing and record why."""
    assert project.stop(project.environment(**extra), **changes) == {}
    assert project.calls() == [] and project.messages() == []
    [skip] = project.records(stop_hook.SKIPS)
    assert reason in skip['reason']


def test_a_recorded_checker_conversation_is_skipped(project: Project) -> None:
    """A conversation bound as a checker never checks itself, whatever its environment."""
    project.stop()
    [check] = project.checks()
    child = check['session']['session']
    assert project.stop(conversationId=child) == {}
    assert len(project.calls()) == 1
    assert 'recorded completion checker' in project.records(stop_hook.SKIPS)[0]['reason']


# ---------------------------------------------------------------- zero-cost gates and reuse

def test_empty_task_graph_starts_no_checker(tmp_path: Path) -> None:
    """No local Task: a completed message, no usage line, no agy."""
    project = Project(tmp_path.resolve(), task=False)
    assert project.stop() == {}
    [message] = project.messages()
    assert message.splitlines()[0] == 'Completion Check · completed'
    assert 'Reviewer Usage' not in message and project.calls() == []


def test_owned_request_is_actionable_without_a_model(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """A direct child's pending request keeps Main going; no agy starts."""
    from graphtraj.runtimes.codex import finalize as codex

    async def owned(binding: dict) -> dict:
        return {'outcome': 'completed', 'decided_before_fork': True, 'usage': finalize.CheckUsage(0, 0, 0, 0, 0, 0),
                'output': json.dumps({'status': 'actionable', 'conclusion': 'Main must continue this turn.',
                                      'reason': 'member-1 awaits a reply.', 'nodes': ['236']})}

    for key in [key for key in os.environ if key.upper().startswith(('GRAFTLING_', 'GRAPHTRAJ_', 'ANTIGRAVITY_'))]:
        monkeypatch.delenv(key)
    monkeypatch.setenv('PATH', str(project.bin) + os.pathsep + os.environ.get('PATH', ''))
    monkeypatch.setattr(codex, '_owned_request_result', owned)
    answer = stop_hook.output(stop_hook.answer(json.dumps(project.event()), project.root), project.root, '{}')
    assert answer['decision'] == 'continue' and 'member-1 awaits a reply.' in answer['reason']
    assert project.calls() == []


def test_same_boundary_and_notice_turns_reuse_the_result(project: Project) -> None:
    """A repeated Stop or a notice-only turn starts no checker; new user input does."""
    assert project.stop() == {}
    assert project.stop(continuationActive=True) == {}
    project.append({'source': 'SYSTEM', 'type': 'SYSTEM_MESSAGE',
                    'content': '<SYSTEM_MESSAGE>\n[Graftling notice from member-1 · completed]\nDone.\n</SYSTEM_MESSAGE>'},
                   {'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'model': MAIN_MODEL, 'content': 'Noted.'})
    assert project.stop() == {}
    assert len(project.calls()) == 1 and len(project.messages()) == 1
    project.turn('Please continue with 236.', 'Working.', tool=True)
    assert project.stop() == {}
    assert len(project.calls()) == 2 and len(project.messages()) == 2


def test_user_pause_starts_no_paid_check(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """The Antigravity Main records its pause through its host call; paused Stops start no checker."""
    from graphtraj.execution import main_finalize
    from graphtraj.execution.runner_connection import parent_connection
    from graphtraj.workspace.runner_project import discover_runner_directory

    project.stop()  # The first verified Stop associates this conversation.
    connection = {'runtime': 'antigravity', 'session': project.conversation,
                  'runner': str(discover_runner_directory(project.root))}
    monkeypatch.setattr(main_finalize, 'current_host_connection', lambda: None)
    with parent_connection(connection):
        bound = main_finalize.bind_main_finalize('issue-236', project.root, paused=True)
    assert bound['user_pause'] == {'paused': True, 'revision': 1}
    assert 'graphtraj.runtimes.antigravity.stop_hook' in bound['hook']['hooks']['Stop'][0]['command']
    project.turn('Pause the implementation; explain first.', 'Here is the explanation.')
    assert project.stop() == {}
    assert len(project.calls()) == 1
    with parent_connection(connection):
        assert main_finalize.bind_main_finalize('issue-236', project.root, paused=False)['user_pause']['paused'] is False
    project.stop()
    assert len(project.calls()) == 2


# ---------------------------------------------------------------- staleness

def test_new_user_input_during_the_check_cancels_it_silently(project: Project) -> None:
    """A user input after the snapshot sends session/cancel; nothing is shown; the next Stop checks."""
    project.options({'result': verdict(), 'hold': True})
    process = project.start()
    while not (project.state / 'started').exists():
        time.sleep(0.05)
    project.user('A new request typed during the check.')
    assert json.loads(process.stdout.read()) == {}
    assert process.wait(60) == 0
    assert (project.state / 'cancelled').exists() and not (project.state / 'finished').exists()
    assert any(request.get('method') == 'session/cancel' for request in project.requests())
    [check] = project.checks()
    assert check['execution']['outcome'] == 'cancelled'
    assert check['execution']['cancellation']['record'] == 'USER_INPUT'
    assert project.messages() == []
    project.options({'result': verdict()})
    project.append({'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'model': MAIN_MODEL, 'content': 'Answered.'})
    project.stop()
    assert len(project.calls()) == 2 and len(project.messages()) == 1


@pytest.mark.skipif(os.name == 'nt', reason='stale recovery is POSIX, as for Codex and Claude Code')
def test_unrecorded_checker_is_stopped_by_the_next_stop(project: Project) -> None:
    """A checker whose hook vanished is stopped and recorded by the next Stop."""
    project.stop()
    binding = next(project.root.glob('.graphtraj/**/main-sessions/finalize_*'))
    child = str(uuid.uuid4())
    directory = binding / 'checks' / hashlib.sha256(child.encode()).hexdigest()
    directory.mkdir()
    (directory / 'session.yml').write_text(yaml.safe_dump({'runtime': 'antigravity', 'session': child}))
    orphan = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)
    (directory / 'process.yml').write_text(yaml.safe_dump(
        {'pid': orphan.pid, 'executable': str(Path(sys.executable).resolve())}))
    project.turn('Next.', 'ok')
    project.stop()
    assert orphan.wait(10) is not None
    execution = yaml.safe_load((directory / 'execution.yml').read_text())
    assert execution['outcome'] == 'cancelled' and execution['cancellation']['terminated_pid'] == orphan.pid


# ---------------------------------------------------------------- the checker's permissions and verdict text (680)

def test_a_read_permission_is_allowed_and_the_check_completes(project: Project) -> None:
    """agy asks before reading a project file outside --add-dir: the checker allows that read once."""
    project.options({'result': verdict(status='completed', nodes=[]), 'permission': 'read'})
    assert project.stop() == {}
    assert json.loads((project.state / 'permission-2.json').read_text())['result'] == {
        'outcome': {'outcome': 'selected', 'optionId': 'allow'}}
    [check] = project.checks()
    assert check['execution']['outcome'] == 'completed' and check['execution']['refused_permissions'] == []
    assert json.loads(check['execution']['output'])['status'] == 'completed'


@pytest.mark.parametrize('kind', ['edit', 'execute', 'delete', 'fetch'])
def test_a_permission_that_acts_is_refused_and_nothing_happens(project: Project, kind: str) -> None:
    """Every kind but a read is refused, so the checker never writes, changes or runs anything."""
    project.options({'result': verdict(), 'permission': kind})
    assert project.stop() == {}
    assert json.loads((project.state / 'permission-2.json').read_text())['result'] == {
        'outcome': {'outcome': 'selected', 'optionId': 'deny'}}
    assert not (project.state / 'side-effect.txt').exists()
    [check] = project.checks()
    assert check['execution']['refused_permissions'] == [kind]


def test_a_fenced_verdict_after_a_preamble_parses(project: Project) -> None:
    """Text before a fenced JSON verdict and whitespace around it are not part of the verdict."""
    project.options({'raw': 'I read the Task state.\n\n```json\n' + json.dumps(verdict(status='completed', nodes=[]))
                            + '\n```\n\n'})
    assert project.stop() == {}
    [check] = project.checks()
    assert json.loads(check['execution']['output'])['status'] == 'completed'
    assert project.messages()[0].splitlines()[0] == 'Completion Check · completed'


def test_no_verdict_text_is_a_clear_error(project: Project) -> None:
    """An empty final answer names the stop reason and the refused permission kinds, not a JSON parse error."""
    project.options({'raw': '', 'permission': 'execute'})
    assert project.stop() == {}
    [message] = project.messages()
    assert message.splitlines()[0] == 'Completion Check · error'
    assert "ended its turn ('end_turn') without a verdict" in message
    assert '1 permission request(s) were refused (kinds: execute)' in message and 'Expecting value' not in message


# ---------------------------------------------------------------- usage

def test_usage_comes_from_the_prompt_result_and_tool_updates(project: Project) -> None:
    """Input adds cached reads, reasoning is the thought part of output, tools are counted once each."""
    project.options({'result': verdict(), 'tool': True})
    assert project.stop() == {}
    assert json.loads((project.state / 'permission.json').read_text())['result'] == {
        'outcome': {'outcome': 'selected', 'optionId': 'deny'}}
    [check] = project.checks()
    usage = check['execution']['usage']
    assert (usage['input_tokens'], usage['cached_input_tokens'], usage['output_tokens'],
            usage['reasoning_tokens'], usage['tool_calls'], usage['model_requests']) == (4600, 3400, 150, 60, 2, None)
    # Text before the last tool call is not the verdict.
    assert json.loads(check['execution']['output'])['status'] == 'waiting'
    [message] = project.messages()
    assert ('Reviewer Usage · This Check · Input 4,600 total · Requests unknown (largest input unknown) · '
            'Cached 3,400 (73.9%) · Output 150 (Reasoning 60) · Tools 2') in message


def test_missing_usage_stays_unknown() -> None:
    """A prompt result without usage leaves every token figure unknown, never zero."""
    usage = AntigravityCheckUsage()
    usage.prompted = True
    usage.observe({'method': 'session/update', 'params': {'update': {'sessionUpdate': 'agent_message_chunk',
                                                                      'content': {'type': 'text', 'text': '{}'}}}})
    figures = usage.finish()
    assert (figures.input_tokens, figures.cached_input_tokens, figures.output_tokens,
            figures.reasoning_tokens, figures.tool_calls) == (None, None, None, None, 0)
    assert AntigravityCheckUsage().finish().tool_calls is None


def test_the_stop_still_reaches_graftlings_handler(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """After the check the event goes to graftling's own Stop handling (the notice poke)."""
    from graphtraj.runtimes.antigravity import host

    seen: list = []
    monkeypatch.setattr(subprocess, 'run', lambda argv, **kwargs: seen.append((argv, kwargs['input'])))
    stop_hook.forward('{"conversationId": "x"}', project.root / '.graphtraj/antigravity-host/config.json')
    [(argv, given)] = seen
    assert argv == [*host.graftling_hook_argv(project.root / '.graphtraj/antigravity-host/config.json'), 'Stop']
    assert given == b'{"conversationId": "x"}'
