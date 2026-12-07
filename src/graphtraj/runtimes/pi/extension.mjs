/** Pi's session-local GraphTraj entry; loading this file is a native trust step. */
import { spawn } from 'node:child_process';
import { accessSync, constants, statSync } from 'node:fs';
import { delimiter, join } from 'node:path';
import { fileURLToPath } from 'node:url';
// The installed graftling distribution (the range in pyproject.toml), wherever it is.
import { graftlingModule } from '../graftling.mjs';

const { childServer, loadHostSdk, registerAgents, registerAgentDisplay, registerNoticeDisplay, sessionEnvironment,
  startAgentHost } = graftlingModule('pi/extension.mjs');
export { loadHostSdk, registerAgentDisplay, sessionEnvironment, startAgentHost };
// The custom message type of a GraphTraj Main notice.
const NOTICE_TYPE = 'graphtraj:main-notice';
// Pi events of a running Main that drop its pending quiet timer (as do input, user_bash,
// session_start and session_shutdown).
const MAIN_ACTIVITY = new Set(['agent_start', 'turn_start', 'tool_execution_start']);

// This installation's scripts: <prefix>/lib/pythonX.Y/site-packages/graphtraj/runtimes/pi
// -> <prefix>/bin, as in a venv, a `pip install --user` or a framework Python.
const installedBin = fileURLToPath(new URL('../../../../../../bin/', import.meta.url));

/** Return this installation's command, else one on PATH; name every place looked when absent. */
export function installedCommand(name, path = process.env.PATH ?? '') {
  const places = [installedBin, ...path.split(delimiter).filter(Boolean)];
  for (const place of places) {
    const candidate = join(place, name);
    try {
      if (statSync(candidate).isFile()) {
        accessSync(candidate, constants.X_OK);
        return candidate;
      }
    } catch {}
  }
  throw new Error(`GraphTraj cannot start ${name}: no executable ${name} in this installation's ` +
    `${installedBin} or on PATH (${places.slice(1).join(delimiter) || 'empty'}).`);
}

/** Use a child-process overlay; never change the shared host's process.env. */
export function nativeEntry(ctx, environment, event, signal) {
  return new Promise((resolve, reject) => {
    const env = { ...process.env, ...environment };
    const child = spawn(installedCommand('graphtraj-session', env.PATH), ['pi'], {
      cwd: ctx.cwd, env,
      stdio: ['pipe', 'pipe', 'pipe'], signal,
    });
    let output = '';
    let diagnostic = '';
    child.stdout.setEncoding('utf8');
    child.stderr.setEncoding('utf8');
    child.stdout.on('data', value => { output += value; });
    child.stderr.on('data', value => { diagnostic += value; });
    child.on('error', reject);
    child.on('close', code => {
      if (code !== 0) reject(new Error(diagnostic || 'GraphTraj native entry failed'));
      else {
        try { resolve(JSON.parse(output)); } catch (error) { reject(error); }
      }
    });
    child.stdin.end(JSON.stringify(event));
  });
}

/** Keep one collector pipe per native Session; no per-token subprocess or log. */
export function startCollection(ctx, environment) {
  return new Promise((resolve, reject) => {
    const env = { ...process.env, ...environment };
    const child = spawn(installedCommand('graphtraj-session', env.PATH), ['pi', '--collect'], {
      cwd: ctx.cwd, env, stdio: ['pipe', 'pipe', 'pipe'],
    });
    let diagnostic = '';
    let failure;
    let ready = false;
    child.stderr.setEncoding('utf8');
    child.stderr.on('data', value => { diagnostic = (diagnostic + value).slice(-8192); });
    const ended = new Promise(done => child.on('close', code => {
      if (code !== 0 || !ready) failure = new Error(diagnostic || 'Pi Session collection failed');
      if (failure) reject(failure);
      done();
    }));
    child.on('error', error => { failure = error; reject(error); });
    child.stdin.on('error', error => { failure = error; });
    child.stdin.write(JSON.stringify({header: ctx.sessionManager?.getHeader(),
      entries: ctx.sessionManager?.getEntries(), leafId: ctx.sessionManager?.getLeafId?.()}) + '\n');
    child.stdout.once('data', () => {
      ready = true;
      resolve({
        write(event) {
          if (failure) return Promise.reject(failure);
          return new Promise((done, failed) => child.stdin.write(JSON.stringify(event) + '\n',
            error => error ? failed(error) : done()));
        },
        async close() {
          child.stdin.end();
          await ended;
          if (failure) throw failure;
        },
      });
    });
  });
}

/**
 * Deliver this Main's queued GraphTraj notices, each as one custom message that
 * starts a turn when idle; acknowledge only after Pi took them. The model reads
 * each notice's whole text; `details` is what registerNoticeDisplay draws (536).
 */
export async function deliverNotices(pi, ctx, environment) {
  const pending = await nativeEntry(ctx, environment, { event: 'notices' });
  if (pending.error) throw new Error(pending.error);
  if (!pending.notices) return 0;
  for (const { text, sender, event, body } of pending.items) {
    pi.sendMessage({ customType: NOTICE_TYPE, content: text, display: true,
      details: { sender, event, body, source: 'graphtraj' } },
    { triggerTurn: true, deliverAs: 'followUp' });
  }
  const acknowledged = await nativeEntry(ctx, environment, { event: 'notices_ack', position: pending.position });
  if (acknowledged.error) throw new Error(acknowledged.error);
  return pending.notices;
}

/** The layered message a delayed actionable verdict wakes the idle Main with. */
function actionableMessage(result) {
  return ['Completion Check · actionable', `Conclusion · ${result.conclusion}`, `Reason · ${result.reason}`,
    ...(result.nodes.length ? [`Related · ${result.nodes.join(', ')}`] : [])].join('\n');
}

/** Quote an environment value for the existing POSIX bash tool backend. */
function quote(value) {
  return "'" + value.replaceAll("'", "'\\''") + "'";
}

export default function graphtraj(pi) {
  const sessions = new WeakMap();
  const collectors = new WeakMap();
  // Members reach subagents through GraphTraj's own MCP server as well; in
  // Sessions started before 514 that server's key was agents. An independent child registers the
  // server its owner named (GraphTraj's children: graphtraj, 551), as graftling's own extension does.
  const agents = registerAgents(pi, { server: childServer?.(), displayServers: ['graphtraj', 'agents'] });
  const independent = agents.independent;
  // One notice loop for the Session currently associated as Main; a later
  // session_start or shutdown ends the earlier loop.
  let noticeLoop = 0;
  let noticeDisplay = false;
  let agentDisplay = false;
  const pullNotices = (ctx, environment, loop = ++noticeLoop) => {
    const timer = setTimeout(async () => {
      if (loop !== noticeLoop) return;
      try { await deliverNotices(pi, ctx, environment); }
      catch (error) { ctx.ui.notify(`GraphTraj notice delivery failed: ${error.message}`, 'error'); }
      if (loop === noticeLoop) pullNotices(ctx, environment, loop);
    }, 5000);
    timer.unref?.();
  };
  // At most one quiet timer (main_finalize.quiet_seconds) for the Main this Pi runs:
  // armed at a settle, it runs the completion check once Pi has stayed idle for the whole
  // delay. Input, a new run or turn, tool work, a session switch or shutdown drops it.
  let quietCheck;
  const stopQuiet = () => {
    if (!quietCheck) return;
    clearTimeout(quietCheck.timer);
    quietCheck.controller.abort();
    quietCheck = undefined;
  };
  const armQuiet = (ctx, environment, seconds) => {
    stopQuiet();
    const controller = new AbortController();
    const pending = { controller };
    pending.timer = setTimeout(async () => {
      try {
        if (!ctx.isIdle() || ctx.hasPendingMessages()) return;
        const result = await completionCheck(ctx, environment, controller.signal, true);
        if (result?.status !== 'actionable' || controller.signal.aborted || !ctx.isIdle()) return;
        // Pi's own idle custom message starts the run; it is not user input.
        pi.sendMessage({ customType: 'graphtraj:remaining-work', content: actionableMessage(result), display: true },
          { triggerTurn: true, deliverAs: 'followUp' });
      } finally {
        if (quietCheck === pending) quietCheck = undefined;
      }
    }, seconds * 1000);
    pending.timer.unref?.();
    quietCheck = pending;
  };
  pi.registerFlag('graphtraj-finish-check', { type: 'boolean', default: false,
    description: 'Check Main completion using the current native Session context.' });
  pi.on('session_start', async (event, ctx) => {
    noticeLoop++;
    stopQuiet();
    await collectors.get(ctx.sessionManager)?.close();
    collectors.delete(ctx.sessionManager);
    // A GraphTraj-bound Session keeps its GraphTraj owner: it adopts neither
    // an inherited independent connection nor a standalone subagents host.
    if (Object.hasOwn(process.env, 'GRAPHTRAJ_CLI_CONNECTION')) {
      if (Object.hasOwn(process.env, 'GRAFTLING_CONNECTION')) {
        throw new Error('Conflicting existing Agent connections; no identity was adopted.');
      }
      if (pi.getFlag?.('agents-config')) {
        throw new Error('Standalone agents config cannot replace an existing managed Agent context; retain its owning connection.');
      }
    }
    // Only an existing agents connection or an explicit --agents-config hands the
    // Session to graftling. Since graftling 572 start() would otherwise start a
    // default graftling host and take the Session over (582); keep GraphTraj's own
    // entry, doing what start() did before 572 when it returned false (583).
    if (Object.hasOwn(process.env, 'GRAFTLING_CONNECTION') || pi.getFlag?.('agents-config')) {
      if (await agents.start(ctx)) return;
    } else {
      await agents.close();
      independent.delete(ctx.sessionManager);
      if (ctx.hasUI && !agentDisplay) {
        registerAgentDisplay(pi, await loadHostSdk(), [childServer?.() ?? 'graftling', 'graphtraj', 'agents']);
        agentDisplay = true;
      }
    }
    const environment = sessionEnvironment(ctx, process.env);
    sessions.set(ctx.sessionManager, environment);
    const result = await nativeEntry(ctx, environment, {
      event: 'session_start', reason: event.reason,
      header: ctx.sessionManager.getHeader(),
      entries: ctx.sessionManager.getEntries().filter(entry => entry.type === 'custom'),
    });
    if (result.error) ctx.ui.notify(result.error, 'error');
    else if (result.source === 'main') {
      ctx.ui.notify('GraphTraj Main Session associated.', 'info');
      if (ctx.hasUI && !noticeDisplay) {
        registerNoticeDisplay(pi, await loadHostSdk(), NOTICE_TYPE);
        noticeDisplay = true;
      }
      pullNotices(ctx, environment);
    }
    if (!result.error && ['main', 'child'].includes(result.source)) {
      collectors.set(ctx.sessionManager, await startCollection(ctx, environment));
    }
    // A missing MCP command leaves the started Session running and says what is absent.
    let command;
    try { command = installedCommand('graphtraj-mcp', environment.PATH ?? process.env.PATH); }
    catch (error) { ctx.ui.notify(error.message, 'error'); return; }
    pi.registerMcpServer('graphtraj', { command, cwd: ctx.cwd, env: environment, exposure: 'direct' });
  });
  for (const kind of ['before_agent_start', 'model_select', 'tool_result', 'agent_start', 'turn_start', 'message_start', 'message_update',
    'message_end', 'tool_execution_start', 'tool_execution_update', 'tool_execution_end',
    'turn_end', 'agent_end', 'session_tree', 'session_compact']) {
    pi.on(kind, async (event, ctx) => {
      if (MAIN_ACTIVITY.has(kind)) stopQuiet();
      const piNative = ['turn_end', 'agent_end', 'session_tree', 'session_compact'].includes(kind)
        ? {entries: ctx.sessionManager.getEntries(), leafId: ctx.sessionManager.getLeafId()} : undefined;
      await collectors.get(ctx.sessionManager)?.write(piNative ? {...event, piNative} : event);
    });
  }
  pi.on('session_shutdown', async (_event, ctx) => {
    noticeLoop++;
    stopQuiet();
    await agents.close();
    await collectors.get(ctx.sessionManager)?.write({type: 'session_shutdown', piNative: {
      entries: ctx.sessionManager.getEntries(), leafId: ctx.sessionManager.getLeafId(),
    }});
    await collectors.get(ctx.sessionManager)?.close();
    collectors.delete(ctx.sessionManager);
  });
  for (const kind of ['input', 'user_bash']) pi.on(kind, () => { stopQuiet(); });
  pi.on('tool_call', async (event, ctx) => {
    await collectors.get(ctx.sessionManager)?.write(event);
    if (event.toolName !== 'bash') return;
    if (independent.has(ctx.sessionManager)) return;
    const environment = sessions.get(ctx.sessionManager);
    if (!environment) return { block: true, reason: 'GraphTraj Session entry is unavailable.' };
    // Preserve the selected bash backend and all native tool/approval handlers.
    // The export affects only this shell and its children, not the Pi process.
    const exports = Object.entries(environment).map(([key, value]) => `${key}=${quote(value)}`).join(' ');
    event.input.command = `export ${exports}\n${event.input.command}`;
  });

  /**
   * Run one completion check for this Main. At a settle (`delayed` false) a
   * positive quiet delay returns `{ quiet: seconds }` instead; otherwise the
   * verdict is returned, or nothing when skipped or aborted.
   */
  async function completionCheck(ctx, environment, signal, delayed) {
    let checker;
    let bound = false;
    const abort = () => { void checker?.abort(); };
    try {
      const prepared = await nativeEntry(ctx, environment, { event: 'check_context', delayed }, signal);
      if (prepared.error) throw new Error(prepared.error);
      if (prepared.quiet_seconds) return { quiet: prepared.quiet_seconds };
      if (prepared.skip) return;
      ctx.ui.notify('GraphTraj completion check started.', 'info');
      // Answered without a checker (no local Task, or a child awaits Main): fork nothing.
      if (prepared.result) {
        ctx.ui.notify(`Completion check ${prepared.result.status}: ${prepared.result.reason}`, 'info');
        return prepared.result;
      }
      // Load the SDK belonging to the running Pi, rather than a second installation.
      const sdk = await loadHostSdk();
      const manager = sdk.SessionManager.forkFrom(ctx.sessionManager.getSessionFile(), ctx.cwd);
      manager.appendCustomEntry('graphtraj:completion-checker', {
        session: manager.getSessionId(), parent: ctx.sessionManager.getSessionId(),
      });
      const created = await nativeEntry(ctx, environment, {
        event: 'checker_created', session: manager.getSessionId(),
      }, signal);
      if (created.error) throw new Error(created.error);
      const settings = sdk.SettingsManager.inMemory(pi.getSettings(), { projectTrusted: ctx.isProjectTrusted() });
      const effort = ctx.thinkingLevel ?? pi.getThinkingLevel();
      const systemPrompt = ctx.getSystemPrompt();
      // The running Pi's agent directory; the loader requires it and resolves no default.
      const loader = new sdk.DefaultResourceLoader({
        cwd: ctx.cwd, agentDir: sdk.getAgentDir(), settingsManager: settings,
        additionalExtensionPaths: [fileURLToPath(import.meta.url), 'builtin:mcp'],
        // 'builtin:mcp' resolves only to a built-in factory the loader is given, as Pi's own CLI
        // gives it; otherwise the checker has no MCP connection, GraphTraj's included.
        extensionFactories: [{ name: 'mcp', factory: sdk.createMcpExtension(), replaceable: true, builtin: true },
          { name: 'graphtraj:inherited-prompt', factory: api => {
          api.on('before_agent_start', event => {
            event.systemPromptOptions.forceSystemPrompt = systemPrompt;
          });
        } }],
      });
      await loader.reload();
      ({ session: checker } = await sdk.createAgentSession({
        cwd: ctx.cwd, model: ctx.model, thinkingLevel: effort,
        settingsManager: settings, resourceLoader: loader, sessionManager: manager,
        sessionStartEvent: { type: 'session_start', reason: 'fork', previousSessionFile: ctx.sessionManager.getSessionFile() },
      }));
      if (checker.model?.id !== ctx.model?.id || checker.model?.provider !== ctx.model?.provider ||
          checker.thinkingLevel !== effort) throw new Error('Pi changed the checker model or thinking level.');
      // createAgentSession emits no session_start; Pi's modes do it by binding the extensions.
      // Without it the checker's own GraphTraj entry has no Session (its bash is refused) and
      // no MCP server connects, so the checker could not read the task graph. The native
      // entry sees the checker marker and keeps the checker a child, never Main.
      await checker.bindExtensions({});
      bound = true;
      signal?.addEventListener('abort', abort, { once: true });
      if (signal?.aborted) return;
      await checker.prompt(prepared.prompt);
      if (signal?.aborted) return;
      const message = checker.messages.findLast(item => item.role === 'assistant');
      // A failed or aborted model run has no answer text; name Pi's own reason instead.
      if (!message || ['error', 'aborted'].includes(message.stopReason)) {
        throw new Error(`the Pi checker model run ended without an answer (${message?.stopReason ?? 'no reply'}` +
          `${message?.errorMessage ? ': ' + message.errorMessage : ''}); checker session ${manager.getSessionFile()}`);
      }
      const output = message.content.filter(item => item.type === 'text').map(item => item.text).join('\n');
      const result = await nativeEntry(ctx, environment, {
        event: 'check_result', session: manager.getSessionId(), output,
        model: checker.model.id, provider: checker.model.provider, effort: checker.thinkingLevel,
      }, signal);
      if (result.error) {
        throw new Error(`${result.error}; checker answer began ${JSON.stringify(output.slice(0, 160))}; ` +
          `checker session ${manager.getSessionFile()}`);
      }
      ctx.ui.notify(`Completion check ${result.status}: ${result.reason}`, result.status === 'error' ? 'error' : 'info');
      return result;
    } catch (error) {
      if (!signal?.aborted) ctx.ui.notify(`Completion check failed: ${error.message}`, 'error');
    } finally {
      signal?.removeEventListener('abort', abort);
      if (checker) {
        await checker.abort();
        // As Pi's own dispose: end the checker's MCP connections and Session collection.
        if (bound) await checker.extensionRunner.emit({ type: 'session_shutdown', reason: 'quit' });
        checker.dispose();
      }
    }
  }

  pi.on('agent_before_settle', async (event, ctx) => {
    const environment = sessions.get(ctx.sessionManager);
    if (!pi.getFlag('graphtraj-finish-check') || !environment || event.outcome !== 'completed') return;
    const markers = ctx.sessionManager.getEntries();
    if (environment.PI_SUBAGENT_CHILD === '1' || Number(environment.PI_SUBAGENT_DEPTH) > 0 ||
        markers.some(entry => entry.type === 'custom' && (
          entry.customType === 'graphtraj:completion-checker' && entry.data?.session === environment.GRAFTLING_NATIVE_SESSION ||
          entry.customType === 'pi-subagent:delegation' && entry.data?.childSessionId === environment.GRAFTLING_NATIVE_SESSION
        ))) return;
    stopQuiet();
    const outcome = await completionCheck(ctx, environment, ctx.signal, false);
    // Settle this run now; the check waits for the quiet delay instead.
    if (outcome?.quiet) {
      if (!ctx.signal?.aborted) armQuiet(ctx, environment, outcome.quiet);
      return;
    }
    if (outcome?.status === 'actionable' && !ctx.signal?.aborted) return { continue: true, entries: [{
      type: 'custom_message', customType: 'graphtraj:remaining-work',
      content: [outcome.reason, ...outcome.nodes].join('\n'), display: true,
    }] };
  });
}
