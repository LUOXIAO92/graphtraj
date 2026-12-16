"""GraphTraj's Antigravity Main host with stand-ins only (658).

No Antigravity is started and no ``agy`` command runs. The stand-in for
Antigravity is this test process: it starts the server named by the generated
``mcp_config.json`` and runs the generated ``hooks.json`` commands through a
shell, as Antigravity's documentation says it does.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import threading
import time
from uuid import uuid4

import pytest
import yaml

from graftling import AgentControl, AgentsError, Binding, Caller, bind
from graftling.antigravity import registration_command
import graphtraj
from graphtraj.configuration.project_configuration import runner_directory
from graphtraj.execution.main_continuity import (MainRoots, claim_main, current_main, pending_notices,
                                                 queue_notice, route_notice)
from graphtraj.runtimes.antigravity.host import main_host_calls
from graphtraj.runtimes.claude.host import main_calls
from graphtraj.runtimes.runtime_adapter import select_runtime_adapter
from agents_helpers import ScriptedDriver
from test_role_organization import CONFIG, ROLES


CODEX = {'runtime': 'codex', 'session': 'codex-main', 'codex_home': '/home/.codex', 'hook_session': 'hook'}
HOST  = [sys.executable, '-m', 'graphtraj.runtimes.antigravity.host']


def environment(home: Path, **extra: str) -> dict:
    """This checkout's GraphTraj, the installed graftling, no owner channel and no provider credentials."""
    source = str(Path(graphtraj.__file__).parents[1])
    kept   = {key: value for key, value in os.environ.items()
              if not key.startswith(('GRAFTLING_', 'GRAPHTRAJ_', 'ANTIGRAVITY_', 'ANTHROPIC_', 'OPENAI_'))}
    return {**kept, 'HOME': str(home), 'PYTHONPATH': source + os.pathsep + os.environ.get('PYTHONPATH', ''),
            **extra}


def configure(project: Path, home: Path, *flags: str) -> subprocess.CompletedProcess:
    """Run ``configuration --project`` as a user would."""
    return subprocess.run([*HOST, 'configuration', '--project', str(project), *flags], capture_output=True,
                          text=True, timeout=60, env=environment(home))


def graphtraj_project(tmp_path: Path) -> tuple[Path, Path]:
    """A GraphTraj project with roles, its plugin written, and a home for the user catalog."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    (project / '.graphtraj').mkdir(parents=True)
    home.mkdir()
    (project / '.graphtraj' / 'config.yml').write_text(CONFIG, encoding='utf-8')
    (project / '.graphtraj' / 'roles.yml').write_text(ROLES, encoding='utf-8')
    written = configure(project, home, '--write', '--no-sidecar')
    assert written.returncode == 0, written.stderr
    return project.resolve(), home


class StandInAntigravity:
    """Start the plugin's MCP server and run its hooks, as Antigravity would; never Antigravity itself."""

    def __init__(
        self,
        project: Path,
        home: Path,
        capabilities: dict,
        answer=None,
        cwd: Path | None = None,
        **extra: str,
    ) -> None:
        """Start the server from ``mcp_config.json`` and complete ``initialize`` with ``capabilities``.

        ``answer(params)`` returns the client's reply to an ``elicitation/create``.
        ``cwd`` replaces the configured start directory and ``extra`` adds
        variables to the server's environment.
        """
        self.project  = project
        self.plugin   = project / '.agents' / 'plugins' / 'graphtraj'
        self.hooks    = json.loads((self.plugin / 'hooks.json').read_text())['graphtraj']
        self.home     = home
        self.answer   = answer
        self.messages: list[dict] = []
        self.lock     = threading.Lock()
        self.next_id  = 0
        server = json.loads((self.plugin / 'mcp_config.json').read_text())['mcpServers']['graphtraj']
        self.process = subprocess.Popen([server['command'], *server['args']], cwd=cwd or server['cwd'],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True, env=environment(home, **extra))
        threading.Thread(target=self._read, daemon=True).start()
        self.initialized = self.reply(self.send('initialize', {'capabilities': capabilities}))

    def _read(self) -> None:
        """Collect the server's messages; answer its elicitation requests."""
        for line in self.process.stdout:
            message = json.loads(line)
            if message.get('method') == 'elicitation/create':
                self._write({'jsonrpc': '2.0', 'id': message['id'], 'result': self.answer(message['params'])})
            with self.lock:
                self.messages.append(message)

    def _write(self, message: dict) -> None:
        """Send one MCP frame."""
        with self.lock:
            self.process.stdin.write(json.dumps(message) + '\n')
            self.process.stdin.flush()

    def send(self, method: str, params: dict) -> int:
        """Send one request and return its id."""
        with self.lock:
            self.next_id += 1
            identity = self.next_id
        self._write({'jsonrpc': '2.0', 'id': identity, 'method': method, 'params': params})
        return identity

    def reply(self, identity: int, seconds: float = 60) -> dict:
        """Return the server's reply to one request."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            with self.lock:
                found = [item for item in self.messages if item.get('id') == identity and 'method' not in item]
            if found:
                return found[0]
            time.sleep(0.01)
        pytest.fail(f'no reply to request {identity}; host.log:\n{self.log()}')

    def hook(self, event: str, document: dict, **extra: str) -> dict:
        """Run the plugin's hook command for ``event`` through a shell in the plugin directory."""
        handlers = self.hooks[event]
        command  = handlers[0]['hooks'][0]['command'] if 'matcher' in handlers[0] else handlers[0]['command']
        finished = subprocess.run(command, shell=True, cwd=self.plugin, input=json.dumps(document),
                                  capture_output=True, text=True, timeout=60,
                                  env=environment(self.home, **extra))
        assert finished.returncode == 0, finished.stderr
        return json.loads(finished.stdout)

    def call(self, conversation: str, tool: str, arguments: dict, *, through: str = 'eager',
             hook: dict | None = None, **extra: str) -> tuple[dict, dict]:
        """Call one tool as a conversation does: PreToolUse, tools/call, PostToolUse.

        ``through`` is the model's form of the call: the eager tool name or
        ``call_mcp_tool``. ``hook`` adds fields to the hook input. Returns the
        PreToolUse decision and the MCP result.
        """
        if through == 'eager':
            tool_call = {'name': f'mcp_graphtraj_graphtraj_{tool}', 'args': arguments}
        else:
            tool_call = {'name': 'call_mcp_tool', 'args': {'ServerName': 'graphtraj_graphtraj', 'ToolName': tool,
                                                          'Arguments': json.dumps(arguments)}}
        event    = {'conversationId': conversation, 'workspacePaths': [str(self.project)], 'toolCall': tool_call,
                    'stepIdx': 1, **(hook or {})}
        decision = self.hook('PreToolUse', event, **extra)
        result   = self.reply(self.send('tools/call', {'name': tool, 'arguments': arguments}))['result']
        assert self.hook('PostToolUse', event, **extra) == {}
        return decision, result

    def log(self) -> str:
        """Return the host's own log beside its configuration."""
        path = self.project / '.graphtraj' / 'antigravity-host' / 'host.log'
        return path.read_text() if path.exists() else ''

    def end(self) -> int:
        """End the server as Antigravity may (SIGTERM) and return its exit status."""
        self.process.send_signal(signal.SIGTERM)
        try:
            return self.process.wait(timeout=60)
        finally:
            self.process.stdin.close()


def guidance(document: dict) -> str:
    """The text of a hook's one-time handshake guidance, in Antigravity's nested ``injectSteps`` shape."""
    [step] = document['injectSteps']
    return step['systemMessage']['systemMessage']


def guided_command(project: Path) -> str:
    """The shell command the guidance names: the plugin's register_agentapi.py with this project's host configuration."""
    return shlex.join(registration_command(project / '.agents' / 'plugins' / 'graphtraj',
                                           project / '.graphtraj' / 'antigravity-host' / 'config.json'))


def execute(feature: str, **arguments: object) -> dict:
    """One progressive ``execute`` request."""
    return {'action': 'execute', 'feature': feature, 'arguments': arguments}


def test_configuration_previews_writes_and_keeps_user_keys(tmp_path: Path) -> None:
    """Preview writes nothing; --write writes the plugin and the host configuration; a re-run keeps user keys."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    project.mkdir()
    home.mkdir()
    preview = configure(project, home, '--no-sidecar')
    assert preview.returncode == 0, preview.stderr
    material = json.loads(preview.stdout)
    assert list(project.iterdir()) == []

    root    = project.resolve()
    plugin  = root / '.agents' / 'plugins' / 'graphtraj'
    config  = root / '.graphtraj' / 'antigravity-host' / 'config.json'
    script  = [plugin / 'register_agentapi.py'] if os.name != 'nt' else []
    assert sorted(material) == sorted(str(path) for path in (
        plugin / 'plugin.json', plugin / 'mcp_config.json', plugin / 'hooks.json', config, *script))
    assert material[str(config)] == {'root': str(root), 'cwd': str(root),
                                     'channel_file': str(config.parent / 'live' / 'channel.json')}
    assert material[str(plugin / 'plugin.json')]['name'] == 'graphtraj'
    server = material[str(plugin / 'mcp_config.json')]['mcpServers']['graphtraj']
    assert server['args'] == ['-P', '-m', 'graphtraj.runtimes.antigravity.host', 'serve', '--config', str(config)]
    assert server['cwd'] == str(root)
    assert server['tools'] == {'subagents': {'eager': True}, 'tasks': {'eager': True}}
    hooks = material[str(plugin / 'hooks.json')]['graphtraj']
    assert sorted(hooks) == ['PostToolUse', 'PreInvocation', 'PreToolUse', 'SessionStart', 'Stop']
    command = hooks['PreToolUse'][0]['hooks'][0]['command']
    assert hooks['PreToolUse'][0]['hooks'][0]['timeout'] == 60
    assert (f'-P -m graftling.antigravity.hook --config {config} --plugin graphtraj --server graphtraj '
            '--tool subagents --tool tasks PreToolUse') in command
    assert 'mcp_graphtraj_graphtraj_tasks' in hooks['PreToolUse'][0]['matcher'].split('|')

    written = configure(project, home, '--write', '--no-sidecar')
    assert written.returncode == 0, written.stderr
    assert sorted(json.loads(written.stdout)) == sorted(material)
    for path, document in material.items():
        assert (Path(path).read_text() if isinstance(document, str) else json.loads(Path(path).read_text())) == document

    # The user's own servers, hook groups, nested keys and moved channel stay.
    mcp = json.loads((plugin / 'mcp_config.json').read_text())
    mcp['mcpServers']['other'] = {'command': 'other'}
    mcp['mcpServers']['graphtraj']['env'] = {'KEPT': '1'}
    (plugin / 'mcp_config.json').write_text(json.dumps(mcp))
    hooks_file = json.loads((plugin / 'hooks.json').read_text())
    hooks_file['mine'] = {'Stop': [{'type': 'command', 'command': 'true'}]}
    (plugin / 'hooks.json').write_text(json.dumps(hooks_file))
    moved = str(tmp_path / 'elsewhere' / 'channel.json')
    (config).write_text(json.dumps({**material[str(config)], 'channel_file': moved}))
    again = configure(project, home, '--write', '--no-sidecar')
    assert again.returncode == 0, again.stderr
    mcp = json.loads((plugin / 'mcp_config.json').read_text())
    assert mcp['mcpServers']['other'] == {'command': 'other'}
    assert mcp['mcpServers']['graphtraj'] == {**server, 'env': {**server.get('env', {}), 'KEPT': '1'}}
    assert json.loads((plugin / 'hooks.json').read_text())['mine'] == hooks_file['mine']
    assert json.loads(config.read_text())['channel_file'] == moved


@pytest.mark.parametrize('broken', ['mcp_config.json', 'config.json'])
def test_configuration_refuses_a_file_that_is_not_json(tmp_path: Path, broken: str) -> None:
    """An existing file that does not parse stops --write naming it; nothing is written."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    home.mkdir()
    target = (project / '.agents' / 'plugins' / 'graphtraj' / broken if broken == 'mcp_config.json'
              else project / '.graphtraj' / 'antigravity-host' / broken)
    target.parent.mkdir(parents=True)
    target.write_text('{not json')
    before = sorted(path for path in project.rglob('*'))
    refused = configure(project, home, '--write')
    assert refused.returncode != 0
    assert str(target.resolve()) in refused.stderr and 'Traceback' not in refused.stderr
    assert sorted(path for path in project.rglob('*')) == before
    assert target.read_text() == '{not json'


def associated(calls: object, conversation: str, cwd: Path):
    """Call as one conversation whose hooks associate each exact call before it runs."""
    calls.context({'operation': 'start', 'session': conversation})

    def call(tool: str, request: dict):
        """Prepare, serve and end one call, as PreToolUse, tools/call and PostToolUse do."""
        calls.context({'operation': 'prepare', 'tool': tool, 'session': conversation, 'cwd': str(cwd),
                       'agent': None, 'request': request})
        try:
            return calls.call(request, tool)
        finally:
            calls.context({'operation': 'end', 'tool': tool, 'session': conversation, 'request': request})

    return call


def release(driver: ScriptedDriver) -> None:
    """Let every scripted execution end."""
    for event in list(driver.releases.values()):
        event.set()


def test_antigravity_main_continues_the_project_main_across_runtimes(tmp_path: Path) -> None:
    """Codex Main -> Antigravity Main -> Claude Code Main: the same members, notices and control rule."""
    runner  = runner_directory(tmp_path)
    driver  = ScriptedDriver()
    control = AgentControl(tmp_path / '.graphtraj/swarm', {'claude': driver}, roots=MainRoots(runner))
    codex   = bind(control, Caller('graphtraj-gateway', None, 'codex-main', 'codex'))
    claim_main(runner, CODEX, 'codex:SessionStart:startup')
    agent = codex({'action': 'create', 'runtime': 'claude', 'instruction': 'first'}).document['agent']
    release(driver)
    codex({'action': 'wait', 'agent': agent, 'timeout_seconds': 5})
    # A notice the Codex Main has not received yet.
    queue_notice(runner, CODEX, {'alias': 'leader@l1', 'event': 'completed', 'message': 'pending'})

    conversation = str(uuid4())
    call = associated(main_host_calls(tmp_path, tmp_path, control, None), conversation, tmp_path)

    # Reads show the project's members and Task features and take no control.
    status = call('subagents', execute('status'))
    assert [item['agent'] for item in status.document['result']['agents']] == [agent]
    assert 'task_graph' in {item['feature'] for item in call('tasks', {'action': 'discover'}).document['features']}
    assert current_main(runner)['session'] == 'codex-main'

    # The first control call continues Main and receives the earlier Main's pending notice.
    sent = call('subagents', execute('send', agent=agent, message='go'))
    assert not sent.failed, sent.document
    record = current_main(runner)
    assert (record['runtime'], record['session'], record['entry']) == (
        'antigravity', conversation, 'antigravity:first-control')
    assert record['previous'] == {'runtime': 'codex', 'session': 'codex-main'}
    assert record['connection'] == {'runtime': 'antigravity', 'session': conversation, 'runner': str(runner)}
    [notice] = sent.document['main_notices']
    assert notice['event']['alias'] == 'leader@l1' and 'pending' in notice['text']
    release(driver)
    assert call('subagents', execute('wait', agent=agent, timeout_seconds=5)).document['result']['state'] == 'standby'

    # The earlier Codex Main still reads, but its control is refused naming this conversation.
    refused = codex({'action': 'send', 'agent': agent, 'message': 'second'})
    assert refused.document['error']['code'] == 'main-continued'
    assert f'antigravity Session {conversation}' in refused.document['error']['message']
    assert [item['agent'] for item in codex({'action': 'status'}).document['result']['agents']] == [agent]

    # A notice addressed to the earlier Main reaches this Antigravity Main's queue, once.
    routed = route_notice(runner, CODEX)
    assert routed == {'runtime': 'antigravity', 'session': conversation, 'runner': str(runner)}
    assert select_runtime_adapter('antigravity').send_host_event(
        routed, {'alias': 'root@l1', 'event': 'failed', 'message': 'ended'})['accepted']
    shown = call('subagents', execute('status'))
    assert [item['event']['alias'] for item in shown.document['main_notices']] == ['root@l1']
    assert 'main_notices' not in call('subagents', execute('status')).document
    assert pending_notices(runner, 'antigravity', conversation)[0] == []

    # Claude Code continues Main in turn; this Antigravity conversation then only reads.
    claude  = main_calls(tmp_path, control, None)('claude-main', tmp_path)
    resumed = claude('subagents', execute('resume', agent=agent, message='next'))
    assert not resumed.failed, resumed.document
    assert (current_main(runner)['runtime'], current_main(runner)['previous']) == (
        'claude', {'runtime': 'antigravity', 'session': conversation})
    again = call('subagents', execute('send', agent=agent, message='mine'))
    assert again.document['error']['code'] == 'main-continued'
    assert 'Antigravity' in again.document['error']['message']
    assert [item['agent'] for item in call('subagents', execute('status')).document['result']['agents']] == [agent]
    release(driver)
    assert len(driver.started) == 3


def test_stand_in_antigravity_serves_graphtraj_main(tmp_path: Path) -> None:
    """The generated plugin end to end: hook association, reads, refusals, first control, old Main, stop."""
    project, home = graphtraj_project(tmp_path)
    runner = runner_directory(project)
    host   = StandInAntigravity(project, home, {})
    try:
        assert host.initialized['result']['serverInfo'] == {'name': 'graphtraj', 'version': '1'}
        tools = host.reply(host.send('tools/list', {}))['result']['tools']
        assert [tool['name'] for tool in tools] == ['subagents', 'tasks']

        # Before any hook reached the host, a call is refused naming workspace trust.
        early = host.reply(host.send('tools/call', {'name': 'subagents', 'arguments': execute('status')}))
        assert early['result']['structuredContent']['error']['code'] == 'authority-denied'
        assert 'trustedWorkspaces' in early['result']['structuredContent']['error']['message']

        conversation = str(uuid4())
        # Started without agentapi: the first SessionStart guides the served conversation to register, once.
        assert guided_command(project) in guidance(host.hook('SessionStart', {'conversationId': conversation}))

        # Reads, in both forms of the call, take no control.
        decision, status = host.call(conversation, 'subagents', execute('status'))
        assert decision == {'decision': 'allow'} and not status['isError'], status
        assert status['structuredContent']['result']['agents'] == []
        decision, tasks = host.call(conversation, 'tasks', {'action': 'discover'}, through='call_mcp_tool')
        assert decision == {'decision': 'allow'} and not tasks['isError'], tasks
        assert 'task_graph' in {item['feature'] for item in tasks['structuredContent']['features']}
        assert current_main(runner) is None

        # An Antigravity subagent is denied at PreToolUse; its call is not served and takes nothing.
        control = execute('interrupt', agent='leader@l1')
        decision, result = host.call(str(uuid4()), 'subagents', control, hook={'rootConversationId': conversation})
        assert decision['decision'] == 'deny' and 'subagent' in decision['reason']
        assert result['structuredContent']['error']['code'] == 'authority-denied'
        # A model's tool call cannot run the hook to forge an association either.
        decision, result = host.call(conversation, 'subagents', control,
                                     ANTIGRAVITY_SOURCE_METADATA=json.dumps({'tool': 'run_command'}))
        assert decision['decision'] == 'deny' and 'tool call' in decision['reason']
        assert result['structuredContent']['error']['code'] == 'authority-denied'
        assert current_main(runner) is None

        # The conversation's first control call continues Main.
        decision, result = host.call(conversation, 'subagents', control)
        assert decision == {'decision': 'allow'}
        record = current_main(runner)
        assert (record['runtime'], record['session'], record['entry']) == (
            'antigravity', conversation, 'antigravity:first-control')

        # Another Main continues; this conversation's control is refused, its reads still served.
        claim_main(runner, CODEX, 'codex:SessionStart:resume')
        _, refused = host.call(conversation, 'subagents', control)
        assert refused['structuredContent']['error']['code'] == 'main-continued'
        assert 'Antigravity' in refused['structuredContent']['error']['message']
        _, status = host.call(conversation, 'subagents', execute('status'))
        assert not status['isError'], status
        assert current_main(runner)['session'] == 'codex-main'

        # One host serves the project: a second start is refused naming the first.
        second = StandInAntigravity(project, home, {})
        try:
            busy = second.reply(second.send('tools/call', {'name': 'tasks', 'arguments': {'action': 'discover'}}))
            error = busy['result']['structuredContent']['error']
            assert error['code'] == 'host-busy' and 'another GraphTraj Antigravity host' in error['message']
        finally:
            second.process.stdin.close()
            second.process.wait(timeout=60)
    finally:
        returncode = host.end()
    log = host.log()
    assert returncode == 0, log
    assert 'subagents host stopped: Antigravity ended the session (signal).' in log
    assert 'Traceback' not in log
    assert not (project / '.graphtraj' / 'antigravity-host' / 'live' / 'channel.json').exists()


@pytest.mark.parametrize('case', ['graftling-child', 'graphtraj-child', 'member-run', 'elsewhere', 'bad-config'])
def test_refused_start_answers_both_tools_with_the_reason(tmp_path: Path, case: str) -> None:
    """A managed child, a wrong directory or a bad configuration binds nothing and every call names why."""
    project, home = graphtraj_project(tmp_path)
    config = project / '.graphtraj' / 'antigravity-host' / 'config.json'
    if case == 'bad-config':
        config.write_text(json.dumps({**json.loads(config.read_text()), 'extra': 1}))
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    extra = {'graftling-child': {'GRAFTLING_CONNECTION': 'bound'},
             'graphtraj-child': {'GRAPHTRAJ_CLI_CONNECTION': 'bound'},
             'member-run': {'GRAFTLING_MEMBER_RUN': '58c9791461b54a149d5f290b05e9f675'}}.get(case, {})
    host = StandInAntigravity(project, home, {}, cwd=elsewhere if case == 'elsewhere' else None, **extra)
    try:
        conversation = str(uuid4())
        errors = [host.call(conversation, tool, request)[1]['structuredContent']['error']
                  for tool, request in (('subagents', execute('status')), ('tasks', {'action': 'discover'}))]
    finally:
        host.process.stdin.close()
        host.process.wait(timeout=60)
    assert errors[0] == errors[1]
    expected = {'graftling-child': ('authority-denied', 'bound child'),
                'graphtraj-child': ('authority-denied', 'bound child'),
                'member-run': ('authority-denied', 'bound child'),
                'elsewhere': ('host-unavailable', f'Antigravity started this host in {elsewhere.resolve()}'),
                'bad-config': ('host-unavailable', 'Expected root, cwd and channel_file')}[case]
    assert (errors[0]['code'], expected[1] in errors[0]['message']) == (expected[0], True), errors[0]
    assert errors[0]['message'] in host.log()
    assert current_main(runner_directory(project)) is None
    assert not (config.parent / 'live' / 'channel.json').exists()


def reviewed_change(kind: str, project: Path, home: Path) -> tuple[dict, callable, callable]:
    """Return one reviewed tasks request, whether it was applied, and what its dialog must show."""
    if kind == 'role_organization':
        roles  = project / '.graphtraj' / 'roles.yml'
        before = roles.read_bytes()
        change = {'set_presets': {'reviewer': {'runtime': 'codex', 'model': 'review-model'}}}
        return (execute('role_organization', change=change),
                lambda: 'reviewer' in yaml.safe_load(roles.read_text())['roles'],
                lambda params: roles.read_bytes() == before and 'reviewer' in params['message'])
    catalog = {'version': 1, 'runtimes': {'configured': {'runtime': 'claude', 'providers': {'anthropic': {
        'models': {'chosen': {'id': 'claude-opus-5-5', 'source': 'manual'}}}}}}}
    path = home / '.graphtraj' / 'connections.yml'
    import hashlib

    request = execute('runtime_connections', action='save', catalog=catalog,
                      expected_revision=hashlib.sha256(b'').hexdigest())
    return request, path.exists, lambda params: not path.exists() and str(path) in params['message']


@pytest.mark.parametrize('kind', ['role_organization', 'runtime_connections'])
@pytest.mark.parametrize('decision', ['allow', 'deny', 'no-elicitation'])
def test_reviewed_change_uses_pretooluse_force_ask_without_elicitation(
    tmp_path: Path, kind: str, decision: str,
) -> None:
    """Antigravity Main approves reviewed changes via PreToolUse force_ask, never MCP elicitation."""
    project, home = graphtraj_project(tmp_path)
    request, applied, shown = reviewed_change(kind, project, home)
    elicitations = []

    def answer(params: dict) -> dict:
        """Fail-safe observer confirming MCP elicitation/create is never requested."""
        elicitations.append(params)
        return {'action': 'cancel', 'content': {}}

    def channel_rpc(address: str, document: dict) -> dict:
        """Send one authenticated hook channel RPC from a child process (matching Antigravity's hook tree)."""
        code = ('import json, sys; from graftling import connection_operation; '
                'print(json.dumps(connection_operation(sys.argv[1], json.loads(sys.stdin.read()), authenticate=True)))')
        finished = subprocess.run([sys.executable, '-c', code, address], input=json.dumps(document),
                                  capture_output=True, text=True, timeout=60, env=environment(home))
        assert finished.returncode == 0, finished.stderr
        return json.loads(finished.stdout)

    capabilities = {'elicitation': {}} if decision != 'no-elicitation' else {}
    host = StandInAntigravity(project, home, capabilities, answer)
    try:
        conversation = str(uuid4())
        host.hook('SessionStart', {'conversationId': conversation})
        channel = json.loads((project / '.graphtraj' / 'antigravity-host' / 'live' / 'channel.json').read_text())
        prepare = channel_rpc(channel['address'], {
            'operation': 'prepare', 'tool': 'tasks', 'session': conversation,
            'cwd': str(project), 'agent': None, 'request': request, 'prompted': True,
        })
        assert prepare['prepared'] is True
        assert prepare['decision'] == 'force_ask'
        assert shown({'message': prepare['reason']})
        assert not applied()

        if decision == 'deny':
            # User clicked Deny: PostToolUse/Stop discards the preapproval and never runs tools/call.
            assert channel_rpc(channel['address'], {
                'operation': 'end', 'tool': 'tasks', 'session': conversation, 'request': request,
            }) == {'ended': True}
            replayed = host.reply(host.send('tools/call', {'name': 'tasks', 'arguments': request}))['result']
            assert replayed['isError'] is True
            assert replayed['structuredContent']['error']['code'] == 'authority-denied'
            assert not applied()
        else:
            result = host.reply(host.send('tools/call', {'name': 'tasks', 'arguments': request}))['result']
            assert not result['isError'], result
            assert applied() is True
    finally:
        host.end()
    assert elicitations == []


def test_antigravity_child_runtime_name_is_exact(tmp_path: Path) -> None:
    """Only ``antigravity`` names the child Runtime; another letter case names no driver, and no Agent is made.

    The child Runtime itself is covered by test_antigravity_child_679.py.
    """
    from graphtraj.interfaces.agents import GraphTrajAgents

    project = tmp_path / 'project'
    (project / '.graphtraj').mkdir(parents=True)
    (project / '.graphtraj' / 'config.yml').write_text(CONFIG, encoding='utf-8')
    (project / '.graphtraj' / 'roles.yml').write_text(ROLES, encoding='utf-8')

    main   = Binding(Caller('graphtraj-gateway', None, 'codex-main', 'codex'))
    agents = GraphTrajAgents(project)
    for name in ('Antigravity', 'ANTIGRAVITY'):
        with pytest.raises(AgentsError) as models:
            agents.operate('models', {'runtime': name}, main)
        assert models.value.code == 'unsupported-runtime'
        with pytest.raises(AgentsError) as created:
            agents.operate('create', {'runtime': name, 'instruction': 'work'}, main)
        assert created.value.code == 'unsupported-runtime'
    assert not list(project.rglob('control/agents/*.json'))
