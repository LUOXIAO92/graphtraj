"""DSH entry() diagnostics, incremental collection, Main flush resilience and Pi provider preservation."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from graphtraj.configuration.project_roles import RolePreset
from graphtraj.configuration.role_definitions import ResolvedChildRole
from graphtraj.runtimes.runtime_adapter import select_runtime_adapter


ROOT = Path(__file__).resolve().parents[1]


def _run_node(script: str, args: list[str], cwd: Path, env: dict[str, str]) -> dict:
    """Run an ES module snippet with Node and parse its final JSON line."""
    node, dsh = shutil.which('node'), shutil.which('dsh')
    if node is None or dsh is None:
        pytest.skip('Node and the installed DSH are required')
    completed = subprocess.run(
        [node, '--input-type=module', '-e', script, str(Path(dsh).resolve()), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize('api_key_env', ['CUSTOM_PI_KEY', None], ids=['with-api-key-env', 'stored-login'])
def test_pi_adapter_preserves_real_provider_with_base_url(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    api_key_env: str | None,
) -> None:
    """PiRuntimeAdapter keeps the configured provider name when base_url is set."""
    if api_key_env:
        monkeypatch.setenv(api_key_env, 'controlled-key-value')

    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    pi_bin = bin_dir / 'pi'
    pi_bin.write_text('#!/bin/sh\necho 1.9.0\n')
    pi_bin.chmod(0o755)
    srt_bin = bin_dir / 'srt'
    srt_bin.write_text('#!/bin/sh\nexit 0\n')
    srt_bin.chmod(0o755)

    sandbox_pkg = tmp_path / 'pkg' / 'agent_sandbox'
    sandbox_pkg.mkdir(parents=True)
    (sandbox_pkg / '__init__.py').write_text(
        'def wrap_command(*a, **k): return []\n'
        'def is_sandbox_available(): return True\n'
        'def resolve_profile(*a, **k): return {}\n',
    )
    monkeypatch.setenv('PYTHONPATH', str(tmp_path / 'pkg'))
    monkeypatch.setenv('PATH', str(bin_dir) + os.pathsep + os.environ.get('PATH', ''))

    worktree = tmp_path / 'worktree'
    worktree.mkdir()
    evidence = tmp_path / 'evidence'
    evidence.mkdir()
    agent_dir = tmp_path / 'pi-home'
    agent_dir.mkdir()

    role = ResolvedChildRole(
        'engineer',
        'Implement changes',
        RolePreset(
            runtime='pi',
            model='my-ext-provider/custom-model-v1',
            base_url='https://custom.invalid/v1',
            provider_api='openai-completions',
            api_key_env=api_key_env,
            worktree_access='write',
            pi={'sandbox_python': sys.executable, 'sandbox_path': str(bin_dir), 'agent_dir': str(agent_dir)},
        ),
    )
    context = select_runtime_adapter('pi').preflight_runtime_context(
        harness_root=tmp_path,
        git_common_directory=tmp_path / '.git',
        role=role,
        worktree=worktree,
        evidence=evidence,
        requested_skills=(),
    ).finalize()

    request  = context.launch_document()['adapter_request']
    evidence_doc = context.evidence_document()
    assert request['provider'] == 'my-ext-provider'
    assert request['model'] == 'custom-model-v1'
    assert request['base_url'] == 'https://custom.invalid/v1'
    assert evidence_doc['provider'] == 'my-ext-provider'


def test_dsh_entry_reports_diagnostics_handles_epipe_and_distinguishes_abort(tmp_path: Path) -> None:
    """entry() logs and raises structured details for failures, and rejects aborts as AbortError."""
    stub = tmp_path / 'entry_stub.mjs'
    stub.write_text(
        '''#!/usr/bin/env node
const mode = process.env.STUB_MODE;
if (mode === 'nonzero') {
  process.stderr.write('HEAD_TRUNCATED_MARKER ' + 'x'.repeat(6000) + '\\nTAIL_NONZERO_SENTINEL\\n');
  process.exit(42);
}
if (mode === 'signal') {
  process.stderr.write('TAIL_SIGNAL_SENTINEL\\n', () => {
    process.kill(process.pid, 'SIGKILL');
  });
} else if (mode === 'epipe') {
  // Exit immediately without reading stdin to trigger EPIPE on large writes.
  process.stderr.write('TAIL_EPIPE_SENTINEL\\n');
  process.exit(7);
} else if (mode === 'badjson') {
  process.stderr.write('TAIL_JSON_WARN\\n');
  process.stdout.write('not-valid-json-output\\n');
  process.exit(0);
} else if (mode === 'sleep') {
  setTimeout(() => {
    process.stdout.write(JSON.stringify({ source: 'main' }));
  }, 10000);
}
''',
        encoding='utf-8',
    )
    stub.chmod(0o755)

    script = '''
import { pathToFileURL } from 'node:url';
const [, toolPath, cwd] = process.argv.slice(1);
const plugin = await import(pathToFileURL(toolPath).href);
const handlers = {}, logs = [];
const ctx = {
  shellEnv: { register() {} },
  effect() {},
  logger: { error: message => logs.push(message), info() {} },
  on: (name, handler) => { handlers[name] = handler; },
  sessionQuery: { observeSession: async () => ({ events: [], cursor: -1, [Symbol.dispose]() {} }) },
};
plugin.apply(ctx, { finishCheck: false });
const baseHeader = { version: 4, id: 'dsh-entry-test', createdAt: 1, isSeeded: false, cwd };
const runCase = async (mode, { source = 'startup', signal, abortAfterMs, extraHeader } = {}) => {
  process.env.STUB_MODE = mode;
  logs.length = 0;
  const header = extraHeader ? { ...baseHeader, ...extraHeader } : baseHeader;
  const agent = { session: { id: header.id, header }, send() {}, ctx: {} };
  const controller = signal ? null : new AbortController();
  const activeSignal = signal ?? controller.signal;
  if (abortAfterMs !== undefined) setTimeout(() => controller.abort(), abortAfterMs);
  try {
    await handlers['agent/created']({ agent, source, signal: activeSignal });
    return { ok: true, logs: [...logs] };
  } catch (error) {
    return { ok: false, name: error.name, message: error.message, logs: [...logs] };
  }
};
const preAborted = new AbortController();
preAborted.abort();
const results = {
  nonzero: await runCase('nonzero'),
  signal: await runCase('signal'),
  epipe: await runCase('epipe', { extraHeader: { pad: 'A'.repeat(256 * 1024) } }),
  badjson: await runCase('badjson'),
  preAborted: await runCase('sleep', { signal: preAborted.signal }),
  midAborted: await runCase('sleep', { abortAfterMs: 60 }),
};
console.log(JSON.stringify(results));
'''
    env = {
        **os.environ,
        'GRAPHTRAJ_DSH_TOOL': str(stub),
        'SECRET_SHOULD_NOT_ECHO': 'super-secret-value-never-logged',
    }
    env.pop('GRAPHTRAJ_ROLE', None)
    results = _run_node(script, [str(ROOT / 'src/graphtraj/runtimes/dsh/tool.mjs'), str(tmp_path)], tmp_path, env)

    # Non-zero exit: bounded stderr tail retained, head truncated, no env echo.
    nonzero = results['nonzero']
    assert not nonzero['ok']
    assert nonzero['message'].startswith('GraphTraj DSH Session entry failed')
    for token in ('event=agent/created', 'code=42', 'signal=null', 'TAIL_NONZERO_SENTINEL'):
        assert token in nonzero['message']
        assert any(token in line for line in nonzero['logs'])
    assert 'HEAD_TRUNCATED_MARKER' not in nonzero['message']
    assert 'super-secret-value-never-logged' not in nonzero['message']

    # Signal termination (code === null).
    sig = results['signal']
    assert not sig['ok']
    assert sig['message'].startswith('GraphTraj DSH Session entry failed')
    for token in ('event=agent/created', 'code=null', 'signal=SIGKILL', 'TAIL_SIGNAL_SENTINEL'):
        assert token in sig['message']
        assert any(token in line for line in sig['logs'])

    # Early stdin close / EPIPE on large payload does not crash or hide exit code/stderr.
    epipe = results['epipe']
    assert not epipe['ok']
    assert epipe['message'].startswith('GraphTraj DSH Session entry failed')
    for token in ('event=agent/created', 'code=7', 'signal=null', 'TAIL_EPIPE_SENTINEL'):
        assert token in epipe['message']
        assert any(token in line for line in epipe['logs'])

    # Invalid JSON stdout on exit 0.
    badjson = results['badjson']
    assert not badjson['ok']
    assert badjson['message'].startswith('GraphTraj DSH Session entry failed')
    for token in ('event=agent/created', 'code=0', 'signal=null', 'not-valid-json-output', 'TAIL_JSON_WARN'):
        assert token in badjson['message']
        assert any(token in line for line in badjson['logs'])

    # AbortSignal cancellation (pre-aborted and mid-flight) throws AbortError with no failure log.
    for key in ('preAborted', 'midAborted'):
        aborted = results[key]
        assert not aborted['ok']
        assert aborted['name'] == 'AbortError'
        assert 'GraphTraj DSH Session entry failed' not in aborted['message']
        assert aborted['logs'] == []


def test_collection_incremental_suffix_checkpoint_resilience_and_worker_barrier(tmp_path: Path) -> None:
    """Verify incremental suffix drain, Main checkpoint non-deadlock under DSH 0.3, and Worker barrier."""
    script = '''
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

const [nativePackage, collectionPath] = process.argv.slice(1);
const req = createRequire(nativePackage);
const load = name => import(pathToFileURL(req.resolve(name)).href);

const { Context } = await load('@deepseek-ai/cordis');
const dshSession = await load('@deepseek-ai/dsh-session');
const { buildSessionHeader } = dshSession;
const SessionStore = dshSession.SessionStore ?? (await load('@deepseek-ai/dsh-session-store')).SessionStore;
const { SessionQueryEngine } = await load('@deepseek-ai/dsh-session-query');
const { installCollection } = await import(pathToFileURL(collectionPath).href);

// Load DSH 0.3's real session-checkpoint-policy when installed.
let checkpointPolicy = null;
try { checkpointPolicy = await load('@deepseek-ai/dsh-session-checkpoint-policy'); } catch {}

const ctx = new Context();
let ArraySessionData = null;
if (!dshSession.SessionStore) {
  const { SessionDataService, ArraySessionData: Data } = await load('@deepseek-ai/dsh-session-data');
  const { SessionProjectionRegistry } = await load('@deepseek-ai/dsh-session-projection');
  ArraySessionData = Data;
  await ctx.plugin(SessionDataService).await();
  await ctx.plugin(SessionStore).await();
  await ctx.plugin(SessionProjectionRegistry).await();
} else {
  await ctx.plugin(SessionStore).await();
}
await ctx.plugin(SessionQueryEngine).await();
function createSession(id, options) {
  if (typeof ctx.sessions.create === 'function') return ctx.sessions.create(id, options);
  const header = buildSessionHeader(id, options.meta);
  const data = new ArraySessionData({
    header,
    events: options.seed ?? [],
    inheritedEventCount: options.inheritedEventCount ?? 0,
  }, ctx.sessionData);
  const session = ctx.sessions.prepare(data, { mode: 'create' });
  ctx.sessions.enter(session);
  ctx.sessions.announce(session);
  return session;
}

const attachmentReads = [];
ctx.attachments = {
  readImage: async ref => { attachmentReads.push(ref.attachmentId); return { data: Buffer.from('img') }; },
  async *readFileStream(ref) { attachmentReads.push(ref.attachmentId); yield Buffer.from('abc'); },
};
const errors = [];
const originalError = ctx.logger.error.bind(ctx.logger);
ctx.logger.error = (...args) => {
  errors.push(args.map(String).join(' '));
  return originalError(...args);
};

// Wire real checkpoint policy if present, otherwise mirror its fail-closed tools/execute flush.
if (checkpointPolicy) {
  checkpointPolicy.apply(ctx);
} else {
  ctx.on('tools/execute', async (exec, next) => {
    if (exec.agent && !exec.parent) await ctx.sessions.flush(exec.agent.session);
    return next();
  });
}

const sentBatches = [];
let mode = 'ok';
let failCount = 0;
async function entry(agent, payload) {
  if (mode === 'fail') {
    failCount += 1;
    throw new Error('GraphTraj DSH Session entry failed (event=session/collect, code=1, signal=null, stderr=simulated crash)');
  }
  if (mode === 'deferred') return { deferred: true };
  const seqs = payload.records.map(r => r.event.seq);
  sentBatches.push({ session: agent.session.id, seqs });
  return { session: 'dsh:test', position: seqs.at(-1) ?? -1, saved: true };
}

const collect = installCollection(ctx, entry);

// 1. Main session: initial prefix with attachment, then incremental suffix only.
delete process.env.GRAPHTRAJ_ROLE;
const session = createSession('main-resilience', { meta: { cwd: process.cwd() } });
const agent = { session };
session.append('extension/attachment', { file: { attachmentId: 'att-0', bytes: 3 } });
await collect(agent, 'startup');
await ctx.sessions.flush(session);

session.append('turn/start', { turn: 0 });
await ctx.sessions.flush(session);
session.append('step/start', { turn: 0, step: 0 });
await ctx.sessions.flush(session);

// 2. Persistent session/collect failure during Main checkpoint must NOT deadlock tools/execute.
mode = 'fail';
failCount = 0;
errors.length = 0;
session.append('tool/call', { turn: 0, step: 0, callId: 'c1', name: 'mcp__graphtraj__tasks', arguments: '{}' });

let toolRan = false;
const toolResult = await ctx.waterfall(
  'tools/execute',
  { agent, parent: undefined, signal: new AbortController().signal },
  async () => { toolRan = true; return { ok: true }; },
);

// 3. Once collection recovers, pending events from the failed flush drain incrementally.
mode = 'ok';
await ctx.sessions.flush(session);

// 4. Controlled worker (GRAPHTRAJ_ROLE set) keeps strict flush barrier on deferred and error.
process.env.GRAPHTRAJ_ROLE = 'engineer';
const workerSession = createSession('worker-strict', { meta: { cwd: process.cwd() } });
const workerAgent = { session: workerSession };
mode = 'deferred';
await collect(workerAgent, 'startup');
let workerDeferredError = null;
try { await ctx.sessions.flush(workerSession); } catch (error) { workerDeferredError = error.message; }

mode = 'fail';
let workerFailError = null;
try { await ctx.sessions.flush(workerSession); } catch (error) { workerFailError = error.message; }

// Let shutdown clean up without throwing.
mode = 'ok';
delete process.env.GRAPHTRAJ_ROLE;
await ctx.fiber.dispose();

console.log(JSON.stringify({
  hasRealCheckpointPolicy: Boolean(checkpointPolicy),
  sentBatches,
  attachmentReads,
  failCount,
  toolRan,
  toolResult,
  errors,
  workerDeferredError,
  workerFailError,
}));
'''
    env = {**os.environ}
    env.pop('GRAPHTRAJ_ROLE', None)
    data = _run_node(script, [str(ROOT / 'src/graphtraj/runtimes/dsh/collection.mjs')], tmp_path, env)

    # Initial batch sends [0], then incremental batches send [1], [2], and after recovery [3].
    main_batches = [item['seqs'] for item in data['sentBatches'] if item['session'] == 'main-resilience']
    assert main_batches == [[0], [1], [2], [3]]
    # Attachment on seq=0 was read exactly once (never re-read on subsequent flushes).
    assert data['attachmentReads'] == ['att-0']
    # Main flush retried at least once, logged full diagnostic, and did NOT block tools/execute.
    assert data['failCount'] >= 2
    assert data['toolRan'] is True
    assert data['toolResult'] == {'ok': True}
    assert any(
        'Session flush collection deferred' in line
        and 'session=main-resilience' in line
        and 'acknowledged=2' in line
        and 'code=1' in line
        and 'stderr=simulated crash' in line
        for line in data['errors']
    )
    # Controlled worker (GRAPHTRAJ_ROLE) still fails closed on deferred and error.
    assert data['workerDeferredError'] == 'GraphTraj Session collection awaits its Runner binding'
    assert 'simulated crash' in (data['workerFailError'] or '')


def test_collection_idle_flush_does_not_stall_main_or_worker(tmp_path: Path) -> None:
    """An idle session/flush after initialization must not throw or stall later collection."""
    script = '''
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

const [nativePackage, collectionPath] = process.argv.slice(1);
const req = createRequire(nativePackage);
const load = name => import(pathToFileURL(req.resolve(name)).href);

const { Context } = await load('@deepseek-ai/cordis');
const dshSession = await load('@deepseek-ai/dsh-session');
const { buildSessionHeader } = dshSession;
const SessionStore = dshSession.SessionStore ?? (await load('@deepseek-ai/dsh-session-store')).SessionStore;
const { SessionQueryEngine } = await load('@deepseek-ai/dsh-session-query');
const { installCollection } = await import(pathToFileURL(collectionPath).href);

let checkpointPolicy = null;
try { checkpointPolicy = await load('@deepseek-ai/dsh-session-checkpoint-policy'); } catch {}

const ctx = new Context();
let ArraySessionData = null;
if (!dshSession.SessionStore) {
  const { SessionDataService, ArraySessionData: Data } = await load('@deepseek-ai/dsh-session-data');
  const { SessionProjectionRegistry } = await load('@deepseek-ai/dsh-session-projection');
  ArraySessionData = Data;
  await ctx.plugin(SessionDataService).await();
  await ctx.plugin(SessionStore).await();
  await ctx.plugin(SessionProjectionRegistry).await();
} else {
  await ctx.plugin(SessionStore).await();
}
await ctx.plugin(SessionQueryEngine).await();
function createSession(id, options) {
  if (typeof ctx.sessions.create === 'function') return ctx.sessions.create(id, options);
  const header = buildSessionHeader(id, options.meta);
  const data = new ArraySessionData({
    header,
    events: options.seed ?? [],
    inheritedEventCount: options.inheritedEventCount ?? 0,
  }, ctx.sessionData);
  const session = ctx.sessions.prepare(data, { mode: 'create' });
  ctx.sessions.enter(session);
  ctx.sessions.announce(session);
  return session;
}

const errors = [];
const originalError = ctx.logger.error.bind(ctx.logger);
ctx.logger.error = (...args) => {
  errors.push(args.map(String).join(' '));
  return originalError(...args);
};

if (checkpointPolicy) {
  checkpointPolicy.apply(ctx);
} else {
  ctx.on('tools/execute', async (exec, next) => {
    if (exec.agent && !exec.parent) await ctx.sessions.flush(exec.agent.session);
    return next();
  });
}

const sentBatches = [];
async function entry(agent, payload) {
  const seqs = payload.records.map(r => r.event.seq);
  sentBatches.push({ session: agent.session.id, seqs });
  return { session: `dsh:${agent.session.id}`, position: seqs.at(-1) ?? -1, saved: true };
}

const collect = installCollection(ctx, entry);

// 1. Main session: drain seq 0, then trigger idle flushes (direct and via checkpoint policy), then append seq 1.
delete process.env.GRAPHTRAJ_ROLE;
const mainSession = createSession('main-idle', { meta: { cwd: process.cwd() } });
const mainAgent = { session: mainSession };
mainSession.append('turn/start', { turn: 0 });
await collect(mainAgent, 'startup');
await ctx.sessions.flush(mainSession);

const callsBeforeIdle = sentBatches.length;
await ctx.sessions.flush(mainSession);
const toolResult = await ctx.waterfall(
  'tools/execute',
  { agent: mainAgent, parent: undefined, signal: new AbortController().signal },
  async () => ({ ok: true }),
);
const callsAfterIdle = sentBatches.length;

mainSession.append('step/start', { turn: 0, step: 0 });
await ctx.sessions.flush(mainSession);

// 2. Controlled worker (GRAPHTRAJ_ROLE set): drain seq 0, idle flush must resolve without error, then append seq 1.
process.env.GRAPHTRAJ_ROLE = 'engineer';
const workerSession = createSession('worker-idle', { meta: { cwd: process.cwd() } });
const workerAgent = { session: workerSession };
workerSession.append('turn/start', { turn: 0 });
await collect(workerAgent, 'startup');
await ctx.sessions.flush(workerSession);

let workerIdleError = null;
try {
  await ctx.sessions.flush(workerSession);
  await ctx.sessions.flush(workerSession);
} catch (error) {
  workerIdleError = `${error.name}: ${error.message}`;
}

workerSession.append('step/start', { turn: 0, step: 0 });
await ctx.sessions.flush(workerSession);

// Shutdown with idle sessions must also resolve cleanly.
await ctx.fiber.dispose();

console.log(JSON.stringify({
  sentBatches,
  callsBeforeIdle,
  callsAfterIdle,
  toolResult,
  errors,
  workerIdleError,
}));
'''
    env = {**os.environ}
    env.pop('GRAPHTRAJ_ROLE', None)
    data = _run_node(script, [str(ROOT / 'src/graphtraj/runtimes/dsh/collection.mjs')], tmp_path, env)

    assert data['errors'] == []
    assert data['toolResult'] == {'ok': True}
    assert data['callsAfterIdle'] == data['callsBeforeIdle']
    assert data['workerIdleError'] is None
    assert [item['seqs'] for item in data['sentBatches'] if item['session'] == 'main-idle'] == [[0], [1]]
    assert [item['seqs'] for item in data['sentBatches'] if item['session'] == 'worker-idle'] == [[0], [1]]
