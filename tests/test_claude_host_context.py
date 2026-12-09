"""Native mod contract checks; actual load and screen evidence stay separate."""
from pathlib import Path
import re
import subprocess

from graphtraj.runtimes.claude.host import adoption_material
import graftling
GRAFTLING = Path(graftling.__file__).resolve().parent  # the installed graftling package


def written_mod() -> str:
    """The module GraphTraj's adoption writes, with its tasks tool declared."""
    root = Path('/project').resolve()
    return adoption_material(root, Path('/claude'))[
        str(root / '.claude/skills/graphtraj-claude-host/hooks/host_context.mjs')]


def test_native_context_is_per_call_and_permissions_are_unchanged(tmp_path: Path) -> None:
    """Current host facts bind each MCP call; rendering never adds model input."""
    module = tmp_path / 'host_context.mjs'
    module.write_text(written_mod())
    program = r'''
import assert from 'node:assert/strict';
const {register} = await import(process.argv[1]);
const handlers = new Map();
register((name, matcher, fn) => {
 const key = fn && matcher.tool ? `${name}:${matcher.tool}` : name;
 handlers.set(key, fn ?? matcher); return {catch() {}};
});
let session = 'first', fail = false;
const contexts = [], log = [], registrations = [];
const host = {
 session: {id: async () => session, cwd: async () => '/native/current'},
 command: {register: async entry => registrations.push(entry)},
 tool: {list: async () => [{name: 'mcp__graphtraj__subagents'}]},
 env: {get: async key => key.endsWith('PYTHON') ? '/venv/python' : '/host/config'},
 process: {run: async (argv, options) => {
   assert.deepEqual(argv, ['/venv/python', '-m', 'graftling.claude.host', 'context', '--config', '/host/config']);
   contexts.push(JSON.parse(options.stdin));
   return {exitCode: fail ? 1 : 0, stdout: '{}', stderr: fail ? 'native owner unavailable' : ''};
 }},
 clock: {setTimeout: () => {}},
 ui: {log: value => log.push(value)},
};
await handlers.get('session.start')(host, {}, async () => 'started');
assert.equal(registrations[0].name, 'agents-context');
assert.deepEqual(await handlers.get('command.run')(host), {});
assert.ok(log.includes('MCP subagents registered') && log.includes('MCP tasks missing'));
assert.ok(log.at(-1).includes('notice push: waiting'));
const input = {action: 'execute', feature: 'send', arguments: {agent: 'agent-child', message: 'hello child\nsecond line'}};
for (session of ['first', 'after-clear', 'resumed']) {
 for (const decision of ['allow', 'ask', 'deny']) {
  const native = {decision, reason: 'native reason', ceiling: 'ask'};
  const before = contexts.length;
  // The permission check keeps the native decision and starts no process.
  const result = await handlers.get('tool.check:mcp__graphtraj__subagents')(host, {tool: 'mcp__graphtraj__subagents', input}, async () => native);
  assert.equal(result, native);
  assert.equal(contexts.length, before);
 }
 // The allowed call is associated at tool.run, before its MCP request.
 const ran = await handlers.get('tool.run:mcp__graphtraj__subagents')(host, {tool: 'mcp__graphtraj__subagents', ...input}, async () => 'sent');
 assert.equal(ran, 'sent');
 assert.deepEqual(contexts.at(-1), {operation: 'prepare', tool: 'subagents', session, cwd: '/native/current', agent: null, request: input});
}
// tasks uses the same per-call association, naming its own entry.
const task = {action: 'execute', feature: 'task_graph', arguments: {}};
await handlers.get('tool.run:mcp__graphtraj__tasks')(host, {tool: 'mcp__graphtraj__tasks', ...task}, async () => 'sent');
assert.deepEqual(contexts.at(-1), {operation: 'prepare', tool: 'tasks', session, cwd: '/native/current', agent: null, request: task});
const taskChild = await handlers.get('tool.check:mcp__graphtraj__tasks')(host, {agentId: 'native-child', input: task}, async () => ({decision: 'allow'}));
assert.equal(taskChild.decision, 'deny');
const count = contexts.length;
const child = await handlers.get('tool.check:mcp__graphtraj__subagents')(host, {agentId: 'native-child', input}, async () => ({decision: 'allow'}));
assert.equal(child.decision, 'deny');
assert.equal(contexts.length, count);
fail = true;
const broken = await handlers.get('tool.run:mcp__graphtraj__subagents')(host, {...input}, async () => 'sent');
assert.ok(typeof broken.deny === 'string');
fail = false;
const event = {tool: 'mcp__graphtraj__subagents', ...input};
const document = {agent: 'agent-child', execution: 'execution-one', result: {last_result: {id: 'execution-one', last_message: 'hello parent'}}};
const native = {result: [{type: 'text', text: JSON.stringify(document)}]};
// A resumed plugin has no in-memory display receipts. A new execution's
// status includes the previous last_result, which is not its new reply.
const stale = {result: [{type: 'text', text: JSON.stringify({...document, execution: 'execution-two'})}]};
await handlers.get('tool.call:mcp__graphtraj__subagents')(host, {...event, feature: 'status', arguments: {}}, async () => stale);
assert.equal(log.filter(line => line.includes('hello parent')).length, 0);
const returned = await handlers.get('tool.call:mcp__graphtraj__subagents')(host, event, async received => {
 assert.equal(received, event);
 // Calls may overlap; one ending names only its own association.
 const other = {tool: 'mcp__graphtraj__subagents', action: 'execute', feature: 'status', arguments: {}};
 const before = contexts.length;
 await handlers.get('tool.call:mcp__graphtraj__subagents')(host, other, async () => stale);
 assert.deepEqual(contexts.slice(before).filter(item => item.operation === 'end'), [{operation: 'end', tool: 'subagents', request: {action: 'execute', feature: 'status', arguments: {}}, session}]);
 return native;
});
assert.equal(returned, native);
assert.ok(log.some(line => line.includes('resumed → agent-child')));
assert.ok(log.some(line => line.includes('agent-child → resumed')));
assert.ok(log.includes('│ hello child'));
assert.ok(log.includes('│ second line'));
assert.equal(event.arguments.message, 'hello child\nsecond line');
assert.ok(log.includes('│ hello parent'));
assert.ok(log.every(line => !line.includes('\n') && !line.includes('\r')));
assert.deepEqual(contexts.at(-1), {operation: 'end', tool: 'subagents', request: input, session});
const replies = log.filter(line => line.includes('│ hello parent')).length;
await handlers.get('tool.call:mcp__graphtraj__subagents')(host, {...event, feature: 'status', arguments: {}}, async () => native);
assert.equal(log.filter(line => line.includes('│ hello parent')).length, replies);
// A queued member notice arrives with the next tasks result and is shown once.
const queued = {main_notices: [{at: 1, event: {source: 'graphtraj', alias: 'leader@l1', event: 'completed', message: 'Session execution ended'}}]};
await handlers.get('tool.call:mcp__graphtraj__tasks')(host, {tool: 'mcp__graphtraj__tasks', ...task}, async () => ({result: [{type: 'text', text: JSON.stringify(queued)}]}));
assert.ok(log.includes('┌ subagents · leader@l1 → resumed'));
assert.ok(log.includes('│ Session execution ended'));
let ended = false;
await handlers.get('session.end')(host, {reason: 'clear'}, async () => {ended = true;});
assert.equal(ended, true);
assert.deepEqual(contexts.at(-1), {operation: 'end'});
'''
    result = subprocess.run(['node', '--input-type=module', '-e', program, module.as_uri()],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_queued_notices_are_pushed_into_main_then_acknowledged(tmp_path: Path) -> None:
    """The mod claims pending notices, submits them once and returns them on a failed submit."""
    module = tmp_path / 'host_context.mjs'
    module.write_text(written_mod())
    program = r'''
import assert from 'node:assert/strict';
const {register} = await import(process.argv[1]);
const handlers = new Map();
register((name, matcher, fn) => {handlers.set(fn && matcher.tool ? `${name}:${matcher.tool}` : name, fn ?? matcher); return {catch() {}};});
const operations = [], submitted = [], timers = [];
let fail = true;
const pending = {notices: [{at: 1, id: 'e1:completed', event: {source: 'graphtraj', alias: 'leader@l1', event: 'completed', message: 'done'}}], position: 0};
const host = {
 session: {id: async () => 'main-session', cwd: async () => '/p'},
 command: {register: async () => {}},
 env: {get: async key => key.endsWith('PYTHON') ? '/venv/python' : '/host/config'},
 process: {run: async (argv, options) => {
   const document = JSON.parse(options.stdin);
   operations.push(document);
   const reply = document.operation === 'notices' ? pending : {requeued: 1};
   return {exitCode: 0, stdout: JSON.stringify(reply), stderr: ''};
 }},
 prompt: {submit: async input => {
   if (fail) { const error = new Error('takes { text } (a string)'); error.name = 'HooksError'; throw error; }
   assert.deepEqual(Object.keys(input), ['text']);
   assert.equal(typeof input.text, 'string');
   submitted.push(input.text);
 }},
 clock: {setTimeout: (fn) => timers.push(fn)},
 ui: {log: () => {}},
};
await handlers.get('session.start')(host, {}, async () => 'started');
await timers.shift()();
assert.equal(submitted.length, 0);
// A failed submission returns the claimed notices; the loop keeps running.
assert.deepEqual(operations.at(-1), {operation: 'requeue', session: 'main-session', ids: ['e1:completed']});
assert.equal(timers.length, 1);
fail = false;
await timers.shift()();
assert.equal(submitted.length, 1);
assert.ok(submitted[0].includes('leader@l1') && submitted[0].includes('done'));
assert.deepEqual(operations.at(-1), {operation: 'acknowledge', session: 'main-session', position: 0, ids: ['e1:completed']});
assert.equal(timers.length, 1);
'''
    result = subprocess.run(['node', '--input-type=module', '-e', program, module.as_uri()],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr


# Claude Code's plugin validator accepts a ``$`` noun only at a call site:
# ``$.noun.event(...)``. Reading one as a value refuses the whole mod.
DOLLAR_VALUE = re.compile(r'\$\.[A-Za-z_]+\b(?!\.[A-Za-z_]+\()')


def test_mod_spells_every_host_noun_at_its_call_site() -> None:
    """The validator's ``$.noun`` rule holds for the shipped mod; a value probe is caught."""
    text = (GRAFTLING / 'claude/host_context.mjs').read_text()
    assert DOLLAR_VALUE.findall(text) == []
    assert DOLLAR_VALUE.findall("if (typeof $.prompt?.submit !== 'function') {}") == ['$.prompt']
    assert DOLLAR_VALUE.findall("await $.prompt.submit({text});") == []


def test_mod_stops_pushing_only_when_prompt_submission_is_missing(tmp_path: Path) -> None:
    """Without prompt.submit the claimed notices are requeued and the push stops for good."""
    module = tmp_path / 'host_context.mjs'
    module.write_text(written_mod())
    program = r"""
import assert from 'node:assert/strict';
const {register} = await import(process.argv[1]);
const handlers = new Map();
register((name, matcher, fn) => {handlers.set(fn && matcher.tool ? `${name}:${matcher.tool}` : name, fn ?? matcher); return {catch() {}};});
const operations = [], timers = [];
const pending = {notices: [{at: 1, id: 'e1:completed', event: {alias: 'a', event: 'completed', message: 'done'}}], position: 0};
const host = {
 session: {id: async () => 'main-session', cwd: async () => '/p'},
 command: {register: async () => {}},
 env: {get: async key => key.endsWith('PYTHON') ? '/venv/python' : '/host/config'},
 process: {run: async (argv, options) => {
   const document = JSON.parse(options.stdin);
   operations.push(document);
   return {exitCode: 0, stdout: JSON.stringify(document.operation === 'notices' ? pending : {requeued: 1}), stderr: ''};
 }},
 prompt: {},
 clock: {setTimeout: (fn) => timers.push(fn)},
 ui: {log: () => {}},
};
await handlers.get('session.start')(host, {}, async () => 'started');
await timers.shift()();
assert.deepEqual(operations.at(-1), {operation: 'requeue', session: 'main-session', ids: ['e1:completed']});
const count = operations.length;
await timers.shift()();
assert.equal(operations.length, count);
"""
    result = subprocess.run(['node', '--input-type=module', '-e', program, module.as_uri()],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
