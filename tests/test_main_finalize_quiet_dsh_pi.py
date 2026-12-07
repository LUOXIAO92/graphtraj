"""The DSH and Pi quiet delay before a Main completion check.

The native entry decides at a turn end whether to check now or to start the
extension's quiet timer; the shipped DSH plugin and Pi extension run in Node
with recording stand-in hosts and a scripted stand-in native entry, so no
model or real host runs.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml

from graphtraj.execution import main_finalize
from graphtraj.execution.main_finalize import bind_main_finalize, session_binding
from graphtraj.execution.runner_models import RunnerError
from test_external_session_entry import dsh_session, native, pi_session, project  # noqa: F401
from test_main_finalize import register_goal_task
from test_main_finalize_quiet_delay import configure_quiet, owned_request

ROOT = Path(__file__).resolve().parents[1]
VERDICT = {'conclusion': 'Main must continue this turn.', 'reason': 'Task 236 has work left.', 'nodes': ['236']}


# ---------------------------------------------------------------- native entry decisions

def start_main(root: Path, monkeypatch: pytest.MonkeyPatch, runtime: str) -> Path:
    """Associate a Pi or DSH Main with one local Task; return its binding file."""
    if runtime == 'pi':
        assert native('pi', pi_session(root, monkeypatch, 'main', [])) == {'source': 'main'}
    else:
        dsh_session(monkeypatch, 'main')
        header = {'version': 4, 'id': 'main', 'isSeeded': False}
        assert native('dsh', {'event': 'agent/created', 'source': 'startup', 'header': header}) == {'source': 'main'}
    register_goal_task(root)
    return session_binding(root, runtime, 'main')


@pytest.mark.parametrize('runtime', ['pi', 'dsh'])
def test_turn_end_defers_and_the_timer_end_gets_the_check(
    project: Path, monkeypatch: pytest.MonkeyPatch, runtime: str,  # noqa: F811
) -> None:
    """The default delay defers the turn end; the timer end and quiet 0 get the checker prompt."""
    start_main(project, monkeypatch, runtime)
    assert native(runtime, {'event': 'check_context'}) == {'quiet_seconds': 600}
    assert set(native(runtime, {'event': 'check_context', 'delayed': True})) == {'prompt'}
    configure_quiet(project, 0)
    assert set(native(runtime, {'event': 'check_context'})) == {'prompt'}


@pytest.mark.parametrize('runtime', ['pi', 'dsh'])
def test_pause_skips_both_at_the_turn_end_and_at_the_timer_end(
    project: Path, monkeypatch: pytest.MonkeyPatch, runtime: str,  # noqa: F811
) -> None:
    """A Pi or DSH Main pauses through bind_main_finalize; neither decision then checks."""
    binding = start_main(project, monkeypatch, runtime)
    if runtime == 'pi':
        connection = yaml.safe_load(binding.read_text())['connection']
        monkeypatch.setattr(main_finalize, 'current_host_connection', lambda: dict(connection))
    # DSH: the Main's own tool connection, verified against its agent/created association.
    assert bind_main_finalize('236', project, paused=True)['user_pause']['paused'] is True
    assert set(native(runtime, {'event': 'check_context'})) == {'skip'}
    assert set(native(runtime, {'event': 'check_context', 'delayed': True})) == {'skip'}
    assert bind_main_finalize('236', project, paused=False)['user_pause']['paused'] is False
    assert native(runtime, {'event': 'check_context'}) == {'quiet_seconds': 600}


@pytest.mark.parametrize('session, source', [('child', 'child'), ('never-started', 'main')])
def test_dsh_child_or_unassociated_session_cannot_bind(
    project: Path, monkeypatch: pytest.MonkeyPatch, session: str, source: str,  # noqa: F811
) -> None:
    """Only the DSH Main its plugin associated may bind; a native child or unknown Session is refused."""
    start_main(project, monkeypatch, 'dsh')
    dsh_session(monkeypatch, session, source)
    with pytest.raises(RunnerError):
        bind_main_finalize('236', project, paused=True)
    assert not session_binding(project, 'dsh', session).exists()
    dsh_session(monkeypatch, 'main')
    assert native('dsh', {'event': 'check_context'}) == {'quiet_seconds': 600}


def test_takeover_skips_the_delayed_check(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """A delayed Pi check is dropped once another Main Session continues the project."""
    start_main(project, monkeypatch, 'pi')
    assert native('pi', pi_session(project, monkeypatch, 'other', [])) == {'source': 'main'}
    pi_session(project, monkeypatch, 'main', [])
    assert set(native('pi', {'event': 'check_context', 'delayed': True})) == {'skip'}


@pytest.mark.parametrize('runtime', ['pi', 'dsh'])
def test_owned_request_waits_for_the_timer_too(
    project: Path, monkeypatch: pytest.MonkeyPatch, runtime: str,  # noqa: F811
) -> None:
    """A child awaiting Main is reported without a checker, but only once the delay ran out."""
    start_main(project, monkeypatch, runtime)
    owned_request(monkeypatch)
    assert native(runtime, {'event': 'check_context'}) == {'quiet_seconds': 600}
    result = native(runtime, {'event': 'check_context', 'delayed': True})['result']
    assert result['status'] == 'actionable' and result['nodes'] == ['236']


# ---------------------------------------------------------------- Node stand-in hosts

STUBS = {
    # Any schema call chain (z.object(...).default(...)) yields another schema.
    'schemastery': ('const schema = () => new Proxy(function () {}, { get: () => schema(), apply: () => schema() });'
                    'export default schema();'),
    'dsh-mcp-client': 'export default {};',
    'dsh-typert-protocol': 'export class TypertRemoteService {} export class Remote {}',
    'dsh-llm': 'export const createUserMessage = message => message;',
    'dsh-session': 'export const buildForkSeed = () => []; export const SessionLogOffset = n => n;',
    'dsh-agent': "export const foldConsumedWork = () => ({ end: { data: { reason: { kind: 'completed' } } } });",
    'dsh-subagent': ('export const applyChildComposition = () => {}; export const childSessionMeta = () => ({});'
                     'export const resolveChildAgentOptions = () => ({}); export const resolveChildDepth = () => 1;'
                     "export const finalAssistantOutput = () => [{ type: 'text', text: '{}' }];"),
}

ENTRY = '''import json, os, sys
if '--collect' in sys.argv:
    print('ready', flush=True)
    sys.stdin.read()
    sys.exit(0)
event = json.load(sys.stdin)
with open(os.environ['ENTRY_LOG'], 'a') as stream:
    stream.write(json.dumps(event) + '\\n')
replies = json.load(open(os.environ['ENTRY_REPLIES']))
name = event.get('event', '')
if name == 'session_start' and any(entry.get('customType') == 'graphtraj:completion-checker'
                                   for entry in event.get('entries') or []):
    name = 'session_start:checker'
if name == 'check_result' and replies.get(name) == 'parse':
    # Answer as the real native entry does: its own parser, errors as {'error': ...}.
    from graphtraj.execution.main_finalize import parse_check_result
    try:
        print(json.dumps(parse_check_result(event['output'])))
    except Exception as error:
        print(json.dumps({'error': str(error)}))
    sys.exit(0)
print(json.dumps(replies.get(name + (':delayed' if event.get('delayed') else ''), replies.get(name, {}))))
'''

# The task lookups a checker can make, standing in for the `graphtraj` CLI and the
# graphtraj MCP server (a minimal stdio MCP server with one `tasks` tool). Each
# answers Task 1's state, complete once probe-697.txt exists, and the Session
# whose GraphTraj environment the call carried.
LOOKUP = """import os
def lookup(entry):
    state = 'complete' if os.path.exists('probe-697.txt') else 'ready'
    return f"Task 1 {state}; {entry} caller {os.environ.get('GRAFTLING_NATIVE_SESSION', 'none')}"
"""
CLI = LOOKUP + "print(lookup('cli'))\n"
MCP = LOOKUP + """import json, sys
for line in sys.stdin:
    message = json.loads(line)
    if message.get('id') is None:
        continue
    method = message.get('method')
    if method == 'initialize':
        result = {'protocolVersion': message['params']['protocolVersion'], 'capabilities': {'tools': {}},
                  'serverInfo': {'name': 'graphtraj', 'version': '0'}}
    elif method == 'tools/list':
        result = {'tools': [{'name': 'tasks', 'description': 'GraphTraj Task features.',
                             'inputSchema': {'type': 'object'}}]}
    elif method == 'tools/call':
        result = {'content': [{'type': 'text', 'text': lookup('mcp')}]}
    else:
        result = {}
    print(json.dumps({'jsonrpc': '2.0', 'id': message['id'], 'result': result}), flush=True)
"""

# Drive tool.mjs as DSH would. Steps: stop (turn-stopping), idle, running,
# claimed, disposed, cleanup (plugin effect), wait <ms>, until [<log prefix>, <max ms>].
DSH = '''
import { pathToFileURL } from 'node:url';
const [module, steps] = [process.argv[1], JSON.parse(process.argv[2])];
const plugin = await import(pathToFileURL(module).href);
const handlers = {}, logs = [], cleanups = [], created = [], sent = [], steered = [];
const ctx = { shellEnv: { register() {} }, effect: fn => cleanups.push(fn()),
  logger: { info: m => logs.push(m), error: m => logs.push('error: ' + m) },
  on: (name, handler) => { (handlers[name] ??= []).push(handler); } };
plugin.apply(ctx, { finishCheck: true });
const emit = async (name, payload) => { for (const handler of handlers[name] ?? []) await handler(payload); };
const config = () => ({ config: { provider: 'p', model: 'm', reasoningEffort: 'e' } });
const header = { version: 4, id: 'dsh-main', isSeeded: false, cwd: process.cwd() };
const agent = { status: 'running',
  session: { id: header.id, header, snapshotEvents: () => [], requestHeader: config },
  send: (message, target, wake) => sent.push({ text: message.content[0].text, kind: message.source.kind, target, wake }),
  steer: message => steered.push(message.content[0].text),
  ctx: { agents: { create: async () => {
    created.push(Date.now());
    const child = { session: { id: 'checker-' + created.length, snapshotEvents: () => [], requestHeader: config },
      followup() {}, whenIdle: async () => {}, cancel() {} };
    return { agent: child, dispose: async () => {} };
  } } } };
for (const [step, value] of steps) {
  if (step === 'stop') {
    await emit('agent/turn-stopping', { agent, turn: 1, signal: new AbortController().signal });
  } else if (step === 'idle' || step === 'running') {
    agent.status = step;
    await emit('agent/status', { agent, status: step });
  } else if (step === 'claimed') await emit('agent/inbox/claimed', { agent, message: {}, turn: 2 });
  else if (step === 'disposed') await emit('session/disposed', { id: header.id });
  else if (step === 'cleanup') cleanups.forEach(fn => fn?.());
  else if (step === 'wait') await new Promise(done => setTimeout(done, value));
  else if (step === 'until') {
    // Poll for a log line starting with value[0], for at most value[1] ms.
    const end = Date.now() + value[1];
    while (!logs.some(line => line.startsWith(value[0])) && Date.now() < end) {
      await new Promise(done => setTimeout(done, 50));
    }
  }
}
console.log(JSON.stringify({ created: created.length, sent, steered, logs }));
process.exit(0);
'''

# Drive extension.mjs as Pi would. Steps: start (session_start), settle
# (agent_before_settle), idle, busy, <any Pi event name>, wait <ms>.
PI = '''
import { pathToFileURL } from 'node:url';
const [module, steps] = [process.argv[1], JSON.parse(process.argv[2])];
const { default: graphtraj } = await import(pathToFileURL(module).href);
const handlers = {}, notes = [], sent = [], returned = [];
const base = { on: (name, handler) => { (handlers[name] ??= []).push(handler); },
  getFlag: name => name === 'graphtraj-finish-check',
  sendMessage: (message, options) => sent.push({ type: message.customType, text: message.content, ...options }) };
const pi = new Proxy(base, { get: (target, key) => key in target ? target[key] : () => {} });
graphtraj(pi);
let idle = false;
const cwd = process.cwd();
const ctx = { cwd, hasUI: false, ui: { notify: message => notes.push(message) }, signal: undefined,
  sessionManager: { getHeader: () => ({ type: 'session', id: 'pi-main', cwd }), getEntries: () => [],
    getLeafId: () => null, getSessionId: () => 'pi-main', getSessionFile: () => cwd + '/pi-main.jsonl' },
  isIdle: () => idle, hasPendingMessages: () => false };
const emit = async (name, event) => {
  const results = [];
  for (const handler of handlers[name] ?? []) results.push(await handler(event, ctx));
  return results.filter(Boolean);
};
for (const [step, value] of steps) {
  if (step === 'start') await emit('session_start', { type: 'session_start', reason: 'startup' });
  else if (step === 'settle') {
    idle = false;
    ctx.signal = new AbortController().signal;
    returned.push(...await emit('agent_before_settle', { type: 'agent_before_settle', outcome: 'completed' }));
    ctx.signal = undefined;
  } else if (step === 'idle') idle = true;
  else if (step === 'busy') idle = false;
  else if (step === 'wait') await new Promise(done => setTimeout(done, value));
  else await emit(step, { type: step });
}
console.log(JSON.stringify({ notes, sent, returned }));
process.exit(0);
'''


# Drive extension.mjs inside the installed Pi SDK: a real forked Session file, the
# real SettingsManager, DefaultResourceLoader and createAgentSession, and pi-ai's
# own offline faux provider as the model. Steps as PI, plus until <max ms> or
# [<max ms>, <n>]: wait for the n-th check's closing notice, and touch <name>:
# Main writes that file into the project.
PI_SDK = '''
import { realpathSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
const [module, steps, pi_cli, pi_ai] = [process.argv[1], JSON.parse(process.argv[2]), process.argv[3], process.argv[4]];
// The faux model's one reply: { text, stopReason, errorMessage }.
const reply = JSON.parse(process.argv[5] ?? '{}');
// loadHostSdk finds the owning Pi from the running CLI, as inside `pi`.
process.argv[1] = realpathSync(pi_cli);
const { default: graphtraj, loadHostSdk } = await import(pathToFileURL(module).href);
const sdk = await loadHostSdk();
const ai = await import(pathToFileURL(pi_ai).href);
const faux = ai.registerFauxProvider({ provider: 'faux', api: 'graphtraj-faux' });
faux.setResponses([ai.fauxAssistantMessage(reply.text ?? '{"status": "scripted"}',
  { stopReason: reply.stopReason, errorMessage: reply.errorMessage })]);
if (reply.calls) {
  // Each checker makes the tool calls [name, arguments] in reply.calls, then answers
  // what they returned: completed once a lookup reports Task 1 complete, else actionable.
  const lookups = () => ai.fauxAssistantMessage(reply.calls.map(([name, args]) => ai.fauxToolCall(name, args)),
    { stopReason: 'toolUse' });
  const answer = context => {
    const seen = context.messages.filter(item => item.role === 'toolResult').map(item =>
      (item.isError ? 'ERROR ' : '') + item.content.map(block => block.text ?? '').join(''));
    const status = seen.some(text => !text.startsWith('ERROR') && text.includes('Task 1 complete')) ? 'completed'
      : 'actionable';
    return ai.fauxAssistantMessage(JSON.stringify({ status, conclusion: 'Checked.', reason: seen.join(' | '),
      nodes: status === 'actionable' ? ['1'] : [] }));
  };
  faux.setResponses([lookups, answer, lookups, answer]);
}
const cwd = process.cwd();
const manager = sdk.SessionManager.create(cwd, cwd + '/sessions');
manager.appendMessage({ role: 'user', content: 'Main work', timestamp: 1 });
manager.appendMessage({ role: 'assistant', content: [{ type: 'text', text: 'done' }], model: 'faux-1',
  provider: 'faux', api: 'graphtraj-faux', timestamp: 2, stopReason: 'stop',
  usage: { input: 1, output: 1, cacheRead: 0, cacheWrite: 0, totalTokens: 2 } });
const handlers = {}, notes = [], sent = [], returned = [];
const base = { on: (name, handler) => { (handlers[name] ??= []).push(handler); },
  getFlag: name => name === 'graphtraj-finish-check', getSettings: () => ({}), getThinkingLevel: () => 'off',
  sendMessage: (message, options) => sent.push({ type: message.customType, text: message.content, ...options }) };
const pi = new Proxy(base, { get: (target, key) => key in target ? target[key] : () => {} });
graphtraj(pi);
let idle = false;
const ctx = { cwd, hasUI: false, ui: { notify: message => notes.push(message) }, signal: undefined,
  sessionManager: manager, model: faux.getModel(), thinkingLevel: 'off', getSystemPrompt: () => 'Main prompt',
  isProjectTrusted: () => false, isIdle: () => idle, hasPendingMessages: () => false };
const emit = async (name, event) => {
  const results = [];
  for (const handler of handlers[name] ?? []) results.push(await handler(event, ctx));
  return results.filter(Boolean);
};
const closed = () => notes.filter(note => /^Completion check (failed|actionable|completed|waiting|error)/.test(note)).length;
// A check ends after its checker's teardown (disposal); an actionable wake follows it.
let disposed = 0;
const dispose = sdk.AgentSession.prototype.dispose;
sdk.AgentSession.prototype.dispose = function () { disposed++; return dispose.call(this); };
for (const [step, value] of steps) {
  if (step === 'start') await emit('session_start', { type: 'session_start', reason: 'startup' });
  else if (step === 'settle') {
    idle = false;
    ctx.signal = new AbortController().signal;
    returned.push(...await emit('agent_before_settle', { type: 'agent_before_settle', outcome: 'completed' }));
    ctx.signal = undefined;
  } else if (step === 'idle') idle = true;
  else if (step === 'touch') writeFileSync(cwd + '/' + value, 'DONE-697\\n');
  else if (step === 'wait') await new Promise(done => setTimeout(done, value));
  else if (step === 'until') {
    // value: max ms, or [max ms, the number of checks that must have closed].
    const [max, count] = Array.isArray(value) ? value : [value, 1];
    const end = Date.now() + max;
    while ((closed() < count || disposed < count) && Date.now() < end) await new Promise(done => setTimeout(done, 50));
  } else await emit(step, { type: step });
}
console.log(JSON.stringify({ notes, sent, returned, calls: faux.state.callCount }));
process.exit(0);
'''


class Host:
    """Run one shipped extension in Node against a scripted stand-in native entry."""

    def __init__(self, root: Path) -> None:
        node = shutil.which('node')
        if node is None:
            pytest.skip('Node is not installed')
        self.node = node
        self.root = root
        self.log = root / 'entry.jsonl'
        self.replies = root / 'replies.json'
        bin_directory = root / 'bin'
        bin_directory.mkdir()
        entry = bin_directory / 'graphtraj-session'
        entry.write_text(f'#!{sys.executable}\n' + ENTRY)
        (bin_directory / 'graphtraj').write_text(f'#!{sys.executable}\n' + CLI)
        (bin_directory / 'graphtraj-mcp').write_text(f'#!{sys.executable}\n' + MCP)
        for path in bin_directory.iterdir():
            path.chmod(0o755)
        for name, source in STUBS.items():
            package = root / 'node_modules/@deepseek-ai' / name
            package.mkdir(parents=True)
            (package / 'package.json').write_text(json.dumps({'name': name, 'main': 'index.mjs'}))
            (package / 'index.mjs').write_text(source)
        (root / 'package.json').write_text('{}')
        clean = {key: value for key, value in os.environ.items()
                 if not key.startswith(('GRAPHTRAJ_', 'GRAFTLING_', 'DSH_', 'PI_'))}
        self.environment = {
            **clean, 'PATH': str(bin_directory) + os.pathsep + clean.get('PATH', ''),
            'GRAFTLING_PYTHON': sys.executable, 'GRAPHTRAJ_DSH_PACKAGE': str(root / 'package.json'),
            'GRAFTLING_DSH_PACKAGE': str(root / 'package.json'),
            'GRAPHTRAJ_DSH_TOOL': str(entry), 'ENTRY_LOG': str(self.log), 'ENTRY_REPLIES': str(self.replies),
        }

    def run(self, runtime: str, replies: dict, steps: list, extra: list[str] | None = None) -> dict:
        """Run ``steps`` against ``replies``; return what the host recorded.

        ``runtime`` is ``dsh``, ``pi`` or ``pi-sdk`` (the installed Pi SDK; ``extra``
        then names the Pi CLI and its pi-ai compat module).
        """
        self.replies.write_text(json.dumps(replies))
        self.log.unlink(missing_ok=True)
        script, module = {
            'dsh':    (DSH, 'src/graphtraj/runtimes/dsh/tool.mjs'),
            'pi':     (PI, 'src/graphtraj/runtimes/pi/extension.mjs'),
            'pi-sdk': (PI_SDK, 'src/graphtraj/runtimes/pi/extension.mjs'),
        }[runtime]
        command = [self.node, '--input-type=module', '-e', script, str(ROOT / module), json.dumps(steps),
                   *(extra or [])]
        result = subprocess.run(command, cwd=self.root, env=self.environment, capture_output=True, text=True,
                                timeout=90, check=False)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout.splitlines()[-1])

    def checks(self) -> list[dict]:
        """Return the check events the extension sent to its native entry."""
        if not self.log.exists():
            return []
        events = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [event for event in events if event['event'] in ('check_context', 'checker_created', 'check_result')]


@pytest.fixture
def host(tmp_path: Path) -> Host:
    """A fresh stand-in host directory."""
    return Host(tmp_path)


QUIET = {'check_context': {'quiet_seconds': 0.4}}


def verdict(status: str) -> dict:
    """A checker verdict of ``status``."""
    return {**VERDICT, 'status': status, 'nodes': VERDICT['nodes'] if status == 'actionable' else []}


def delayed(host: Host) -> list[dict]:
    """Return the delayed check requests."""
    return [event for event in host.checks() if event.get('delayed') is True]


def test_dsh_turn_end_settles_at_once_and_actionable_wakes_the_idle_main(host: Host) -> None:
    """The turn stops without a check; after the quiet delay the verdict is sent as a next-turn relay."""
    replies = {**QUIET, 'check_context:delayed': {'result': verdict('actionable')}}
    stopped = host.run('dsh', replies, [['stop'], ['idle'], ['wait', 150]])
    assert stopped['created'] == 0 and stopped['sent'] == [] and stopped['steered'] == []
    assert [event.get('delayed') for event in host.checks()] == [False]

    woken = host.run('dsh', replies, [['stop'], ['idle'], ['wait', 1000]])
    assert len(delayed(host)) == 1 and woken['created'] == 0 and woken['steered'] == []
    message, = woken['sent']
    assert (message['kind'], message['target'], message['wake']) == ('agent-message', 'next-turn', True)
    assert message['text'].startswith('Completion Check · actionable') and '236' in message['text']


def test_dsh_fork_checker_waits_and_completed_does_not_wake(host: Host) -> None:
    """The native checker starts only after the delay; a completed verdict is logged, not sent."""
    replies = {**QUIET, 'check_context:delayed': {'prompt': 'check'},
               'checker_created': {'session': 'checker-1'}, 'check_result': verdict('completed')}
    result = host.run('dsh', replies, [['stop'], ['idle'], ['until', ['Completion check completed', 20000]]])
    assert result['created'] == 1 and result['sent'] == [] and result['steered'] == []
    assert any(line.startswith('Completion check completed') for line in result['logs'])
    assert [event['event'] for event in host.checks()] == ['check_context', 'check_context',
                                                          'checker_created', 'check_result']


@pytest.mark.parametrize('activity', [
    [['running']], [['claimed']], [['disposed']], [['cleanup']], [['stop'], ['running']],
])
def test_dsh_activity_or_disposal_drops_the_timer_without_a_checker(host: Host, activity: list) -> None:
    """A new turn, claimed input, disposal or plugin cleanup leaves no check at all."""
    replies = {**QUIET, 'check_context:delayed': {'prompt': 'check'}}
    result = host.run('dsh', replies, [['stop'], ['idle'], ['wait', 100], *activity, ['wait', 900]])
    assert result['created'] == 0 and result['sent'] == [] and delayed(host) == []


def test_dsh_main_still_running_at_the_timer_end_is_not_checked(host: Host) -> None:
    """A Main that is not idle when the delay ends is left to its own next turn end."""
    result = host.run('dsh', {**QUIET, 'check_context:delayed': {'prompt': 'check'}}, [['stop'], ['wait', 900]])
    assert result['created'] == 0 and delayed(host) == []


@pytest.mark.parametrize('status', ['waiting', 'error'])
def test_dsh_waiting_error_and_skip_do_not_wake(host: Host, status: str) -> None:
    """Only actionable wakes Main; a skipped delayed check (pause, takeover) does nothing."""
    for reply in ({'result': verdict(status)}, {'skip': 'The user paused Main.'}):
        result = host.run('dsh', {**QUIET, 'check_context:delayed': reply}, [['stop'], ['idle'], ['wait', 1000]])
        assert len(delayed(host)) == 1 and result['sent'] == [] and result['created'] == 0


def test_dsh_quiet_zero_checks_and_steers_at_the_turn_end(host: Host) -> None:
    """quiet_seconds 0: the turn end forks the checker and steers its actionable verdict at once."""
    replies = {'check_context': {'prompt': 'check'}, 'checker_created': {'session': 'checker-1'},
               'check_result': verdict('actionable')}
    result = host.run('dsh', replies, [['stop'], ['idle'], ['wait', 600]])
    assert result['created'] == 1 and result['sent'] == []
    assert result['steered'] == ['Task 236 has work left.\n236']


def pi_replies(delayed_reply: dict, quiet: dict | None = None) -> dict:
    """Pi stand-in replies: a Main session start, then the given check decisions."""
    return {'session_start': {'source': 'main'}, **(quiet or QUIET), 'check_context:delayed': delayed_reply}


def test_pi_settle_returns_at_once_and_actionable_wakes_the_idle_main(host: Host) -> None:
    """The run settles without a check; after the delay the verdict is an idle followUp turn."""
    result = host.run('pi', pi_replies({'result': verdict('actionable')}),
                      [['start'], ['settle'], ['idle'], ['wait', 1000]])
    assert result['returned'] == [] and len(delayed(host)) == 1
    message, = result['sent']
    assert message['type'] == 'graphtraj:remaining-work'
    assert (message['triggerTurn'], message['deliverAs']) == (True, 'followUp')
    assert message['text'].startswith('Completion Check · actionable')


@pytest.mark.parametrize('status', ['completed', 'waiting'])
def test_pi_completed_and_waiting_only_notify(host: Host, status: str) -> None:
    """A delayed completed or waiting verdict is shown and starts no Main turn."""
    result = host.run('pi', pi_replies({'result': verdict(status)}), [['start'], ['settle'], ['idle'], ['wait', 1000]])
    assert result['sent'] == [] and any(note.startswith(f'Completion check {status}') for note in result['notes'])


@pytest.mark.parametrize('activity', [
    'input', 'agent_start', 'turn_start', 'tool_execution_start', 'user_bash', 'session_shutdown', 'session_start',
])
def test_pi_activity_or_session_end_drops_the_timer_without_a_checker(host: Host, activity: str) -> None:
    """New input, a new run or turn, tool work, shutdown or a session switch leaves no check."""
    steps = [['start'], ['settle'], ['idle'], ['wait', 100],
             ['start'] if activity == 'session_start' else [activity], ['wait', 900]]
    result = host.run('pi', pi_replies({'prompt': 'check'}), steps)
    assert delayed(host) == [] and result['sent'] == []


def test_pi_busy_main_at_the_timer_end_is_not_checked(host: Host) -> None:
    """A Pi that is not idle when the delay ends is not checked."""
    result = host.run('pi', pi_replies({'prompt': 'check'}), [['start'], ['settle'], ['busy'], ['wait', 900]])
    assert delayed(host) == [] and result['sent'] == []


def test_pi_quiet_zero_continues_the_same_run(host: Host) -> None:
    """quiet_seconds 0: an actionable answer at the settle continues the run synchronously."""
    result = host.run('pi', pi_replies({}, {'check_context': {'result': verdict('actionable')}}),
                      [['start'], ['settle'], ['idle'], ['wait', 600]])
    assert result['sent'] == [] and delayed(host) == []
    returned, = result['returned']
    assert returned['continue'] is True and returned['entries'][0]['content'] == 'Task 236 has work left.\n236'


# ---------------------------------------------------------------- the installed Pi SDK

def installed_pi(host: Host) -> list[str]:
    """Point ``host`` at the installed Pi SDK with an offline faux model; return its run arguments.

    The faux provider is pi-ai's own scripted model; a private agent directory
    gives it a key, so neither Home settings nor a network model are used.
    """
    cli = shutil.which('pi')
    if cli is None:
        pytest.skip('The installed Pi CLI is required')
    package = Path(os.path.realpath(cli)).parent
    while package != package.parent and not (
            (package / 'package.json').exists() and
            json.loads((package / 'package.json').read_text()).get('name') == '@earendil-works/pi-coding-agent'):
        package = package.parent
    compat = package / 'node_modules/@earendil-works/pi-ai/dist/compat.js'
    if not compat.exists():
        pytest.skip('The installed Pi SDK has no pi-ai faux provider')

    agent = host.root / 'pi-agent'
    agent.mkdir()
    (agent / 'models.json').write_text(json.dumps({'providers': {'faux': {
        'baseUrl': 'http://127.0.0.1:9', 'api': 'graphtraj-faux', 'apiKey': 'offline', 'models': [{'id': 'faux-1'}],
    }}}))
    host.environment['PI_CODING_AGENT_DIR'] = str(agent)
    return [cli, str(compat)]


def sdk_replies(check_context: dict, status: str) -> dict:
    """Stand-in replies that make the extension fork a real checker answered with ``status``."""
    return {'session_start': {'source': 'main'}, 'session_start:checker': {'source': 'child'},
            'check_context': check_context, 'check_context:delayed': {'prompt': 'Check this Main.'},
            'checker_created': {}, 'check_result': verdict(status)}


@pytest.mark.parametrize('status', ['actionable', 'completed'])
def test_pi_sdk_delayed_checker_runs_and_only_actionable_wakes(host: Host, status: str) -> None:
    """After the quiet delay the installed Pi SDK forks and runs the checker; only actionable wakes Main."""
    extra = installed_pi(host)
    result = host.run('pi-sdk', sdk_replies(QUIET['check_context'], status),
                      [['start'], ['settle'], ['idle'], ['wait', 400], ['until', 60000]], extra)

    assert not any(note.startswith('Completion check failed') for note in result['notes']), result['notes']
    assert result['returned'] == [] and result['calls'] == 1
    assert f'Completion check {status}: Task 236 has work left.' in result['notes']
    events = [event['event'] for event in host.checks()]
    assert events == ['check_context', 'check_context', 'checker_created', 'check_result']
    answer = host.checks()[-1]
    assert (answer['output'], answer['model'], answer['provider']) == ('{"status": "scripted"}', 'faux-1', 'faux')
    assert [message['type'] for message in result['sent']] == (
        ['graphtraj:remaining-work'] if status == 'actionable' else [])


def test_pi_sdk_quiet_zero_checker_continues_the_run(host: Host) -> None:
    """quiet_seconds 0: the settle itself runs the real SDK checker and an actionable verdict continues."""
    extra = installed_pi(host)
    result = host.run('pi-sdk', sdk_replies({'prompt': 'Check this Main.'}, 'actionable'),
                      [['start'], ['settle'], ['idle'], ['wait', 300]], extra)

    assert not any(note.startswith('Completion check failed') for note in result['notes']), result['notes']
    assert result['calls'] == 1 and result['sent'] == []
    assert [event['event'] for event in host.checks()] == ['check_context', 'checker_created', 'check_result']
    returned, = result['returned']
    assert returned['continue'] is True and returned['entries'][0]['content'] == 'Task 236 has work left.\n236'


def test_pi_sdk_fenced_real_model_answer_is_recorded(host: Host) -> None:
    """A real model's JSON verdict inside a code fence reaches the native parser and wakes Main."""
    extra = installed_pi(host)
    answer = '```json\n' + json.dumps(verdict('actionable')) + '\n```'
    replies = {**sdk_replies(QUIET['check_context'], 'actionable'), 'check_result': 'parse'}
    result = host.run('pi-sdk', replies, [['start'], ['settle'], ['idle'], ['wait', 400], ['until', 60000]],
                      [*extra, json.dumps({'text': answer})])

    assert not any(note.startswith('Completion check failed') for note in result['notes']), result['notes']
    assert 'Completion check actionable: Task 236 has work left.' in result['notes']
    assert [message['type'] for message in result['sent']] == ['graphtraj:remaining-work']


def test_pi_sdk_failed_model_run_names_its_cause(host: Host) -> None:
    """A checker run that ends in a model error sends no empty answer and names Pi's reason."""
    extra = installed_pi(host)
    replies = {**sdk_replies(QUIET['check_context'], 'actionable'), 'check_result': 'parse'}
    result = host.run('pi-sdk', replies, [['start'], ['settle'], ['idle'], ['wait', 400], ['until', 60000]],
                      [*extra, json.dumps({'text': [], 'stopReason': 'error', 'errorMessage': 'provider refused'})])

    failed = [note for note in result['notes'] if note.startswith('Completion check failed')]
    assert len(failed) == 1 and 'error: provider refused' in failed[0] and 'checker session' in failed[0], failed
    assert 'check_result' not in [event['event'] for event in host.checks()] and result['sent'] == []


# The checker's two public task lookups: the `graphtraj` CLI through its bash tool and
# the graphtraj MCP server's tasks tool.
LOOKUPS = [['bash', {'command': 'graphtraj task graph'}], ['mcp__graphtraj__tasks', {}]]


def test_pi_sdk_checker_reads_the_task_graph_and_a_finished_task_does_not_wake_again(host: Host) -> None:
    """The checker queries Task state through GraphTraj's CLI and MCP entry as its own Session.

    The first quiet check finds Task 1 open and wakes the idle Main; Main writes the
    probe file and settles; the next quiet check finds Task 1 complete and wakes no one.
    """
    extra = installed_pi(host)
    replies = {**sdk_replies(QUIET['check_context'], 'actionable'), 'check_result': 'parse'}
    steps = [['start'], ['settle'], ['idle'], ['until', [60000, 1]],
             ['agent_start'], ['touch', 'probe-697.txt'], ['settle'], ['idle'], ['until', [60000, 2]]]
    result = host.run('pi-sdk', replies, steps, [*extra, json.dumps({'calls': LOOKUPS})])

    events = [json.loads(line) for line in host.log.read_text().splitlines()]
    main = events[0]['header']['id']
    checkers = [event['session'] for event in events if event['event'] == 'checker_created']
    closing = [note for note in result['notes'] if note.startswith('Completion check ')
               and not note.endswith('started.')]
    assert len(closing) == 2 and len(checkers) == 2 and main not in checkers, result['notes']
    first, second = closing
    assert first.startswith('Completion check actionable: ') and 'ERROR' not in first, first
    assert f'Task 1 ready; cli caller {checkers[0]}' in first and f'Task 1 ready; mcp caller {checkers[0]}' in first
    assert second.startswith('Completion check completed: ') and 'ERROR' not in second, second
    assert f'Task 1 complete; cli caller {checkers[1]}' in second and f'mcp caller {checkers[1]}' in second
    assert [message['type'] for message in result['sent']] == ['graphtraj:remaining-work']

    # Each checker started its own GraphTraj entry as a fork carrying the checker marker.
    started = [event for event in events if event['event'] == 'session_start']
    assert [event['reason'] for event in started] == ['startup', 'fork', 'fork']
    assert [event['header']['id'] for event in started[1:]] == checkers
