"""GraphTraj's Antigravity Main host pushes its queued Main notices into the idle served conversation (671).

Stand-ins only. ``AGENTAPI`` below is written as an executable ``agentapi`` that
records its arguments and the ``ANTIGRAVITY_*`` variables it received; this test
process plays Antigravity and its hooks, and a separate Python process plays a
Runner worker queueing notices. No test runs Antigravity, ``agy`` or the real
``agentapi``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from uuid import uuid4

import pytest

from graftling.antigravity import AgentapiEnvironment
from graphtraj.configuration.project_configuration import runner_directory
from graphtraj.execution.main_continuity import claim_main, current_main, pending_notices, queue_notice
from graphtraj.interfaces.agents import GraphTrajAgents
from graphtraj.runtimes.antigravity.host import main_host_calls, notice_push
from graphtraj.runtimes.claude.host import main_calls
from agents_helpers import ScriptedDriver
from test_antigravity_main_host_658 import CODEX, StandInAntigravity, environment, execute, graphtraj_project
from test_role_organization import CONFIG, ROLES


TOKEN   = 'csrf-stand-in-671-not-a-real-token'
AGENTAPI = '''
"""A STAND-IN for Antigravity's agentapi (671): records one JSON line per run; never agentapi itself.

With a ``digest`` file beside it, ``env`` holds each value's SHA-256 hex digest instead of the value.
"""
import hashlib, json, os, sys, time
from pathlib import Path

here = Path(__file__).resolve().parent
digest = (here / 'digest').exists()
record = {'argv': sys.argv[1:], 'env': {name: hashlib.sha256(value.encode()).hexdigest() if digest else value
                                        for name, value in os.environ.items()
                                        if name.upper().startswith('ANTIGRAVITY_')}}
with (here / 'calls.jsonl').open('a', encoding='utf-8') as stream:
    stream.write(json.dumps(record) + '\\n')
mode = (here / 'mode').read_text().strip() if (here / 'mode').exists() else 'ok'
if mode == 'hang':
    time.sleep(60)
sys.exit(3 if mode == 'fail' else 0)
'''
# The last step of notify_direct_parent for a root member whose parent is a Main
# (runner_control): route to the Main now in control, then the Adapter queues it.
PRODUCER = '''
import json, sys
from pathlib import Path
from graphtraj.execution.main_continuity import route_notice
from graphtraj.execution.runner_connection import connection_operation

runner, address = Path(sys.argv[1]), json.loads(sys.argv[2])
for event in json.loads(sys.argv[3]):
    connection_operation(route_notice(runner, address), event, await_accepted=True)
'''
REPORT  = {'source': 'graphtraj', 'alias': 'eng@engineer', 'event': 'report-submitted',
           'message': 'Submitted report engineer.md for its direct parent to handle; read it through '
                      'session_reports: .state/engineer.md'}
RESULT  = {'source': 'graphtraj', 'alias': 'eng@engineer', 'event': 'result-submitted',
           'message': 'Result submitted for assessment:\n{"task_id": "7"}', 'execution': 'exec-r'}
BUDGET  = {'source': 'graphtraj', 'alias': 'lead@leader', 'event': 'execution-budget-exceeded',
           'message': 'Execution budget exceeded: 60 minutes.'}
REQUEST = {'source': 'graphtraj', 'alias': 'eng@engineer', 'event': 'claude/can_use_tool',
           'message': 'Claude requires a native permission reply:\n{"request_id": "req-9"}',
           'execution': 'exec-q', 'request_id': 'req-9'}


def until(condition, seconds: float = 20) -> None:
    """Wait until ``condition()`` is true, failing after ``seconds``."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, 'timed out'
        time.sleep(0.02)


def quiet(seconds: float = 0.4) -> None:
    """Give the watcher (0.05 s here) and the push time to do something they must not do."""
    time.sleep(seconds)


@pytest.fixture(autouse=True)
def without_antigravity_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run as if the shell had no ``ANTIGRAVITY_*`` variables (pytest may run inside Antigravity).

    The in-process push passes this process's environment to the stand-in
    agentapi, so an inherited variable would change what it records. Every
    subprocess here already uses 658's ``environment()``, which drops them.
    """
    for name in [name for name in os.environ if name.upper().startswith('ANTIGRAVITY_')]:
        monkeypatch.delenv(name)


@pytest.fixture
def agentapi(tmp_path: Path) -> Path:
    """A directory holding the stand-in ``agentapi``; its runs go to ``calls.jsonl`` there."""
    if os.name == 'nt':
        pytest.skip('the stand-in agentapi is a #! script')
    directory  = tmp_path / 'agentapi-bin'
    directory.mkdir()
    executable = directory / 'agentapi'
    executable.write_text(f'#!{sys.executable}\n' + AGENTAPI, encoding='utf-8')
    executable.chmod(0o755)
    return directory


def started(directory: Path) -> dict:
    """The ``ANTIGRAVITY_*`` variables Antigravity gives its MCP server, the stand-in as ``agentapi``."""
    return {'ANTIGRAVITY_AGENTAPI_EXE': str(directory / 'agentapi'), 'ANTIGRAVITY_CSRF_TOKEN': TOKEN,
            'ANTIGRAVITY_LS_ADDRESS': '127.0.0.1:9'}


def sent(directory: Path) -> list[dict]:
    """Every stand-in agentapi run so far."""
    path = directory / 'calls.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def from_runner_worker(runner: Path, address: dict, *events: dict) -> None:
    """Queue notices from another process, as a Runner worker's notify_direct_parent does."""
    subprocess.run([sys.executable, '-c', PRODUCER, str(runner), json.dumps(address), json.dumps(events)],
                   check=True, timeout=60, env=environment(Path.home()))


class Host:
    """One in-process Antigravity Main host over GraphTraj's backend, with its notice push.

    The scripted driver stands in for every child Runtime; hooks are called as
    the host's channel receives them.
    """

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kept: AgentapiEnvironment,
                 timeout: float = 30.0) -> None:
        """Build the project, backend, associations and push; nothing is served yet."""
        project = tmp_path / 'project'
        (project / '.graphtraj').mkdir(parents=True)
        (project / '.graphtraj' / 'config.yml').write_text(CONFIG, encoding='utf-8')
        (project / '.graphtraj' / 'roles.yml').write_text(ROLES, encoding='utf-8')
        self.driver = ScriptedDriver()
        monkeypatch.setattr('graphtraj.execution.agent_driver.AdapterDriver', lambda root, cwd: self.driver)
        self.project      = project
        self.runner       = runner_directory(project)
        self.agents       = GraphTrajAgents(project)
        self.calls        = main_host_calls(project, project, self.agents, None)
        self.stop_push    = notice_push(self.calls, self.runner, kept, interval=0.05, timeout=timeout)
        self.conversation = str(uuid4())
        self.address      = {'runtime': 'antigravity', 'session': self.conversation}

    def hook(self, operation: str) -> None:
        """Run the served conversation's SessionStart (``start``) or Stop (``stop``) hook."""
        self.calls.context({'operation': operation, 'session': self.conversation})

    def call(self, tool: str, request: dict) -> dict:
        """One hooked call: PreToolUse, tools/call, PostToolUse; return the result document."""
        native = {'tool': tool, 'session': self.conversation, 'request': request}
        self.calls.context({**native, 'operation': 'prepare', 'cwd': str(self.project), 'agent': None})
        try:
            return self.calls.call(request, tool).document
        finally:
            self.calls.context({**native, 'operation': 'end'})

    def release(self) -> None:
        """Let every scripted execution end."""
        for event in list(self.driver.releases.values()):
            event.set()

    def pending(self) -> list[dict]:
        """The served conversation's queued notices no reader has taken."""
        return pending_notices(self.runner, 'antigravity', self.conversation)[0]


@pytest.fixture
def hosted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Build a :class:`Host` with a given kept environment; its push stops at the end."""
    built: list[Host] = []

    def build(kept: AgentapiEnvironment, timeout: float = 30.0) -> Host:
        built.append(Host(tmp_path, monkeypatch, kept, timeout))
        return built[-1]

    yield build
    for host in built:
        host.stop_push()
        host.release()


def kept(directory: Path) -> AgentapiEnvironment:
    """The kept start environment with the stand-in agentapi."""
    return AgentapiEnvironment({'PATH': os.environ.get('PATH', ''), 'HOME': '/not-kept', **started(directory)})


def headers(content: str) -> list[str]:
    """The ``alias · event`` of each notice text in one pushed message."""
    return [line.split('[Graftling notice from ', 1)[1].split(']')[0].split(' · execution ')[0]
            for line in content.splitlines() if line.startswith('[Graftling notice from ')]


def test_every_root_notice_kind_reaches_the_idle_conversation_in_one_push_once(
    hosted, agentapi: Path,
) -> None:
    """A member's end, a report, a result, a budget notice and a request, all arriving in one turn."""
    host = hosted(kept(agentapi))
    host.hook('start')
    agent = host.call('subagents', execute('create', runtime='claude', instruction='work'))['agent']
    assert current_main(host.runner)['session'] == host.conversation

    # Queued during the turn, by another process and by this host's own end receiver.
    from_runner_worker(host.runner, host.address, REPORT, RESULT, BUDGET, REQUEST)
    host.release()
    until(lambda: len(host.pending()) == 5)
    quiet()
    assert sent(agentapi) == []

    # The turn's Stop: one message to the served conversation, with the kept variables only there.
    host.hook('stop')
    until(lambda: sent(agentapi))
    [push] = sent(agentapi)
    assert push['argv'][:2] == ['send-message', host.conversation] and len(push['argv']) == 3
    assert push['env'] == started(agentapi)
    assert headers(push['argv'][2]) == [
        'eng@engineer · report-submitted', 'eng@engineer · result-submitted', 'lead@leader · execution-budget-exceeded',
        'eng@engineer · claude/can_use_tool', f'{agent} · completed']
    assert 'session_reports: .state/engineer.md' in push['argv'][2]

    # Settled once: no second message, and the next turn's result carries none of them.
    quiet()
    assert len(sent(agentapi)) == 1 and host.pending() == []
    host.hook('start')
    assert 'main_notices' not in host.call('subagents', execute('status'))
    assert 'main_notices' not in host.call('tasks', {'action': 'discover'})


def test_a_notice_another_process_writes_wakes_the_idle_conversation(hosted, agentapi: Path) -> None:
    """Out-of-process writes are noticed while idle; the turn a push starts holds later ones until its Stop."""
    host = hosted(kept(agentapi))
    host.hook('start')
    host.call('subagents', execute('create', runtime='claude', instruction='work'))
    host.hook('stop')
    quiet()
    assert sent(agentapi) == []

    from_runner_worker(host.runner, host.address, REPORT)
    until(lambda: sent(agentapi))
    assert headers(sent(agentapi)[0]['argv'][2]) == ['eng@engineer · report-submitted']

    # The pushed message started a turn: a result arriving now waits for its Stop.
    from_runner_worker(host.runner, host.address, RESULT)
    quiet()
    assert len(sent(agentapi)) == 1
    host.hook('stop')
    until(lambda: len(sent(agentapi)) == 2)
    assert headers(sent(agentapi)[1]['argv'][2]) == ['eng@engineer · result-submitted']
    assert {push['argv'][1] for push in sent(agentapi)} == {host.conversation}


def test_nothing_is_sent_unbound_during_a_call_or_wait_or_after_the_host_stops(hosted, agentapi: Path) -> None:
    """Unbound, a running wait and a stopped push send nothing; results carry the notices instead, once.

    In Antigravity a call always runs inside a turn, so during the wait the open
    turn already keeps the push from claiming; graftling's ``idle()`` also checks
    the conversation's prepared and running calls (670's own tests).
    """
    host = hosted(kept(agentapi))

    # Unbound: queued, never sent; the first result carries it.
    queue_notice(host.runner, host.address, BUDGET)
    quiet()
    assert sent(agentapi) == []
    host.hook('start')
    created = host.call('subagents', execute('create', runtime='claude', instruction='work'))
    assert [notice['event']['event'] for notice in created['main_notices']] == ['execution-budget-exceeded']

    # A wait that is running takes the end itself and its result carries what arrived meanwhile.
    waited: list[dict] = []
    waiting = threading.Thread(target=lambda: waited.append(
        host.call('subagents', execute('wait', agent=created['agent'], timeout_seconds=20))))
    waiting.start()
    from_runner_worker(host.runner, host.address, REPORT)
    host.release()
    waiting.join(30)
    [document] = waited
    assert document['result']['state'] == 'standby'
    assert [notice['event']['event'] for notice in document['main_notices']] == ['report-submitted']
    host.hook('stop')
    quiet()
    assert sent(agentapi) == [] and host.pending() == []

    # After the host stops its push, neither a new notice nor a Stop sends anything.
    host.stop_push()
    from_runner_worker(host.runner, host.address, RESULT)
    host.hook('start')
    host.hook('stop')
    quiet()
    assert sent(agentapi) == []
    host.hook('start')
    later = host.call('subagents', execute('status'))
    assert [notice['event']['event'] for notice in later['main_notices']] == ['result-submitted']


@pytest.mark.parametrize('failure', ['missing', 'non-zero', 'timeout'])
def test_a_failed_push_requeues_for_the_next_main_notices_once(
    hosted, agentapi: Path, capsys: pytest.CaptureFixture, failure: str,
) -> None:
    """No agentapi, exit 3 or a timeout: the notices go back once, are not retried alone, and come next."""
    if failure == 'missing':
        environment = AgentapiEnvironment({'PATH': str(agentapi / 'empty'), 'ANTIGRAVITY_CSRF_TOKEN': TOKEN,
                                           'ANTIGRAVITY_AGENTAPI_EXE': str(agentapi / 'absent')})
    else:
        (agentapi / 'mode').write_text('fail' if failure == 'non-zero' else 'hang', encoding='utf-8')
        environment = kept(agentapi)
    # Only the timeout case needs a short limit; the others keep the default, so a slow start is no failure.
    host = hosted(environment, **({'timeout': 0.5} if failure == 'timeout' else {}))
    host.hook('start')
    host.call('subagents', execute('create', runtime='claude', instruction='work'))
    host.hook('stop')

    from_runner_worker(host.runner, host.address, REPORT, RESULT)
    log: list[str] = []
    until(lambda: log.append(capsys.readouterr().err) or 'subagents-notice push failed' in ''.join(log))
    tries = len(sent(agentapi))
    assert tries == (0 if failure == 'missing' else 1)
    quiet()
    assert len(sent(agentapi)) == tries
    log.append(capsys.readouterr().err)
    assert '2 kept for wait, status or main_notices' in ''.join(log) and TOKEN not in ''.join(log)

    # The next result takes them, in order, once.
    host.hook('start')
    document = host.call('subagents', execute('status'))
    assert [notice['event']['event'] for notice in document['main_notices']] == [
        'report-submitted', 'result-submitted']
    assert 'main_notices' not in host.call('tasks', {'action': 'discover'})
    host.hook('stop')
    quiet()
    assert len(sent(agentapi)) == tries


def test_notices_follow_main_continuation_into_the_push(hosted, agentapi: Path) -> None:
    """Codex Main -> Antigravity Main -> Claude Code Main: only the Main in control is pushed to."""
    host = hosted(kept(agentapi))
    claim_main(host.runner, CODEX, 'codex:SessionStart:startup')
    queue_notice(host.runner, CODEX, {'alias': 'leader@l1', 'event': 'completed', 'message': 'pending'})

    # Reading takes no control; the Codex Main's notice is not this conversation's to push.
    host.hook('start')
    assert 'main_notices' not in host.call('subagents', execute('status'))
    host.hook('stop')
    quiet()
    assert sent(agentapi) == [] and current_main(host.runner)['session'] == 'codex-main'

    # The first control call continues Main and its result takes the handed-over notice.
    host.hook('start')
    created = host.call('subagents', execute('create', runtime='claude', instruction='work'))
    assert [notice['event']['message'] for notice in created['main_notices']] == ['pending']
    host.hook('stop')

    # A notice addressed to the earlier Codex Main, from another process, is pushed here.
    from_runner_worker(host.runner, CODEX, {**REPORT, 'alias': 'leader@l1'})
    until(lambda: sent(agentapi))
    [push] = sent(agentapi)
    assert push['argv'][1] == host.conversation and headers(push['argv'][2]) == ['leader@l1 · report-submitted']

    # Claude Code continues Main; later notices go to its queue, not to this conversation.
    host.hook('stop')
    claude = main_calls(host.project, host.agents, None)('claude-main', host.project)
    assert not claude('subagents', execute('send', agent=created['agent'], message='next')).failed
    from_runner_worker(host.runner, CODEX, RESULT)
    quiet()
    assert len(sent(agentapi)) == 1
    assert [notice['event']['event'] for notice in pending_notices(host.runner, 'claude', 'claude-main')[0]] == [
        'result-submitted']


SERVER = '''
import json, os, subprocess, sys, threading, time
from pathlib import Path

where = Path(sys.argv.pop(1))
DUMP  = "import json, os, sys; open(sys.argv[1], 'w').write(json.dumps(sorted(os.environ)))"


class Driver:
    """A child that records the environment a Runtime would inherit, and ends when the test releases it."""

    def prepare(self, runtime, caller, **options):
        return {'runtime': runtime}

    def require_available(self, connection):
        pass

    def start(self, run):
        run.events.session('native-' + run.agent[-6:])
        subprocess.run([sys.executable, '-c', DUMP, str(where / 'child.env.json')], env=dict(os.environ), check=True)

        def finish():
            while not (where / 'release').exists():
                time.sleep(0.05)
            run.events.finished('completed', last_message='done')

        threading.Thread(target=finish, daemon=True).start()

    def interrupt(self, run):
        threading.Timer(0.2, run.events.finished, args=('interrupted',), kwargs={'last_message': 'stopped'}).start()
        return True

    def requests(self, run):
        return []

    def reply(self, run, request, response):
        return {}


import graphtraj.execution.agent_driver as agent_driver
agent_driver.AdapterDriver = lambda root, cwd: Driver()
from graphtraj.runtimes.antigravity import host
sys.argv = ['host', *sys.argv[1:]]
host.main()
'''


def test_the_served_host_pushes_with_its_start_environment_and_its_children_get_none(
    tmp_path: Path, agentapi: Path,
) -> None:
    """The real serve: agentapi gets the ANTIGRAVITY_* values; children, results and host.log get none."""
    project, home = graphtraj_project(tmp_path)
    script = tmp_path / 'serve.py'
    script.write_text(SERVER, encoding='utf-8')
    config = project / '.agents' / 'plugins' / 'graphtraj' / 'mcp_config.json'
    servers = json.loads(config.read_text())
    entry = servers['mcpServers']['graphtraj']
    entry['args'] = ['-P', str(script), str(tmp_path), *entry['args'][entry['args'].index('serve'):]]
    config.write_text(json.dumps(servers), encoding='utf-8')
    host = StandInAntigravity(project, home, {}, **started(agentapi))
    conversation = str(uuid4())
    stop = {'conversationId': conversation, 'workspacePaths': [str(project)]}
    try:
        assert host.hook('SessionStart', stop) == {}
        _, created = host.call(conversation, 'subagents', execute('create', runtime='claude', instruction='work'))
        assert not created['isError'], created
        assert host.hook('Stop', stop) == {}
        (tmp_path / 'release').touch()

        until(lambda: sent(agentapi))
        [push] = sent(agentapi)
        assert push['argv'][:2] == ['send-message', conversation]
        assert push['env'] == started(agentapi)
        assert headers(push['argv'][2]) == [f"{created['structuredContent']['agent']} · completed"]
        inherited = json.loads((tmp_path / 'child.env.json').read_text(encoding='utf-8'))
        assert [name for name in inherited if name.upper().startswith('ANTIGRAVITY_')] == []

        # The pushed turn ends; a report from a Runner worker process wakes the conversation again.
        assert host.hook('Stop', stop) == {}
        from_runner_worker(runner_directory(project), {'runtime': 'antigravity', 'session': conversation}, REPORT)
        until(lambda: len(sent(agentapi)) == 2)
        assert headers(sent(agentapi)[1]['argv'][2]) == ['eng@engineer · report-submitted']
        _, status = host.call(conversation, 'subagents', execute('status'))
        assert 'main_notices' not in status['structuredContent'] and TOKEN not in json.dumps(status)
    finally:
        returncode = host.end()
    log = host.log()
    assert returncode == 0, log
    assert log.count('subagents-notice pushed=1') == 2 and TOKEN not in log and 'Traceback' not in log
