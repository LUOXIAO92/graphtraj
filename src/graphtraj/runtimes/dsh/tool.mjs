/** GraphTraj lifecycle/context hooks; Agents MCP belongs to the independent adapter. */
import { realpathSync } from 'node:fs';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
import { spawn } from 'node:child_process';
import { installCollection } from './collection.mjs';
// The installed graftling distribution (the range in pyproject.toml), wherever it is.
import { graftlingImport } from '../graftling.mjs';

const { sessionEnvironment: nativeSessionEnvironment } = await graftlingImport('dsh/plugin.mjs');

// A user-started DSH sets no package variable: resolve from its real entry file,
// since an installed `dsh` command is usually a symlink to it.
const require = createRequire(process.env.GRAPHTRAJ_DSH_PACKAGE || realpathSync(process.argv[1]));
const { default: z } = await import(pathToFileURL(require.resolve('@deepseek-ai/schemastery')));
const { createUserMessage } = await import(pathToFileURL(require.resolve('@deepseek-ai/dsh-llm')));
export const name = 'graphtraj';
export const inject = ['tools', 'shellEnv', 'sessionQuery', 'agents'];
// python: set only by a user-started Main's patch (`graphtraj.runtimes.dsh.main_entry`).
// It names the GraphTraj installation whose commands this plugin starts.
export const Config = z.object({ finishCheck: z.boolean().default(false), python: z.string() });

/** Inherit the host shell environment without stale DSH_* keys, then stamp this Session. */
export function mainMcpEnvironment(agent, source = process.env) {
  const env = {};
  for (const [key, value] of Object.entries(source)) {
    if (value !== undefined && !key.toUpperCase().startsWith('DSH_')) env[key] = value;
  }
  const { DSH_SESSION_ID, DSH_AGENT_SOURCE } = nativeSessionEnvironment(agent);
  return { ...env, DSH_SESSION_ID, DSH_AGENT_SOURCE };
}

const ENTRY_TAIL_CHARS = 4096;

function tailSummary(text) {
  return text.replace(/\s+/g, ' ').trim().slice(-ENTRY_TAIL_CHARS);
}

function abortError(signal) {
  if (signal?.reason instanceof Error) return signal.reason;
  const error = new Error(signal?.reason ? String(signal.reason) : 'The operation was aborted');
  error.name = 'AbortError';
  if (signal?.reason !== undefined) error.cause = signal.reason;
  return error;
}

/** The Main's own tasks/agents MCP server; its Session comes only from the native header. */
async function attachMain(agent, python) {
  const mcpClient = await import(pathToFileURL(require.resolve('@deepseek-ai/dsh-mcp-client')));
  await agent.ctx.plugin(mcpClient, {
    transport: 'stdio', serverName: 'graphtraj', command: python,
    args: ['-I', '-m', 'graphtraj.interfaces.mcp'], cwd: agent.session.header.cwd,
    env: mainMcpEnvironment(agent), toolCallTimeoutMs: 300000, failOnStartupError: true,
  }).await();
}

/**
 * Deliver the DSH Main's queued GraphTraj notices through its native inbox,
 * as the agents plugin relays Agent messages; acknowledge only after send.
 * Each notice is one relay from the member that ended (538): the model reads
 * its `graftling.notice_text` (title with the execution, Markdown content,
 * Facts), and the sender is the member's alias, so graftling-dsh's browser
 * module names the member rather than 'graphtraj'.
 * Each relay goes to the next-turn inbox (545): a running turn's later steps
 * claim only next-step input, so a notice that arrives mid-turn opens its own
 * turn when that turn ends (one per notice), shown as a notice block rather
 * than folded into the running turn as a context node.
 */
export async function deliverNotices(agent, entry) {
  const pending = await entry(agent, { event: 'notices' });
  if (!pending.notices) return 0;
  pending.items.forEach(({ text, sender }, index) => agent.send(createUserMessage({
    content: [{ type: 'text', text }],
    source: { kind: 'agent-message', form: 'relay', senderSessionId: sender, senderAgentId: sender,
      recipientAgentId: agent.session.id,
      communicationId: `graphtraj-notice:${agent.session.id}:${pending.position}:${index}` },
  }), 'next-turn', true));
  await entry(agent, { event: 'notices_ack', position: pending.position });
  return pending.notices;
}

/** Read actual durable source facts from this execution's native Agent. */
export function sessionEnvironment(agent) {
  const native = nativeSessionEnvironment(agent);
  return { DSH_GRAPHTRAJ_SESSION: native.DSH_SESSION_ID, DSH_GRAPHTRAJ_SOURCE: native.DSH_AGENT_SOURCE };
}

export function apply(ctx, config = { finishCheck: false }) {
  // graftling-dsh's host row would make this Session a second, Task-free subagents host.
  if (config.python && process.env.GRAFTLING_DSH_CONFIG) {
    throw new Error('GraphTraj DSH Main: unset GRAFTLING_DSH_CONFIG; graftling-dsh must not host this Session too.');
  }
  ctx.shellEnv.register({
    name: 'graphtraj',
    variables: {
      DSH_GRAPHTRAJ_SESSION: { description: 'GraphTraj association for this native Session.' },
      DSH_GRAPHTRAJ_SOURCE: { description: 'The native Session origin used by GraphTraj.' },
    },
    resolve: execution => sessionEnvironment(execution.agent),
  });
  async function entry(agent, event, signal) {
    if (signal?.aborted) throw abortError(signal);
    // The native callback owns these facts; no model tool parameter selects them.
    const [executable, args] = config.python
      ? [config.python, ['-I', '-m', 'graphtraj.runtimes.native_entry', 'dsh']]
      : [process.env.GRAPHTRAJ_DSH_TOOL || 'graphtraj-session', ['dsh']];
    const eventName = event?.event ?? 'unknown';
    const result = await new Promise((resolve, reject) => {
      let settled = false;
      const logAndFail = (detail, cause) => {
        if (settled) return;
        settled = true;
        const message = `GraphTraj DSH Session entry failed (${detail.join(', ')})`;
        ctx.logger.error(message);
        reject(cause ? new Error(message, { cause }) : new Error(message));
      };
      const child = spawn(executable, args, {
        cwd: agent.session.header.cwd,
        env: { ...process.env, DSH_SESSION_ID: agent.session.id, ...sessionEnvironment(agent) },
        stdio: ['pipe', 'pipe', 'pipe'], signal,
      });
      let output = '';
      let stderr = '';
      let stdinError = null;
      child.stdout.setEncoding('utf8');
      child.stdout.on('data', value => { output += value; });
      child.stderr.setEncoding('utf8');
      child.stderr.on('data', value => { stderr = (stderr + value).slice(-ENTRY_TAIL_CHARS); });
      child.stdin.on('error', error => { stdinError = error; });
      child.on('error', error => {
        if (settled) return;
        if (signal?.aborted || error?.name === 'AbortError') {
          settled = true;
          return reject(abortError(signal));
        }
        logAndFail([`event=${eventName}`, 'code=null', 'signal=null', `error=${error.code || error.message}`], error);
      });
      child.on('close', (code, termSignal) => {
        if (settled) return;
        if (signal?.aborted) {
          settled = true;
          return reject(abortError(signal));
        }
        if (code !== 0) {
          const detail = [`event=${eventName}`, `code=${code ?? 'null'}`, `signal=${termSignal ?? 'null'}`];
          const tail = tailSummary(stderr);
          if (tail) detail.push(`stderr=${tail}`);
          else if (stdinError) detail.push(`stdin=${stdinError.code || stdinError.message}`);
          return logAndFail(detail);
        }
        try {
          const parsed = JSON.parse(output);
          settled = true;
          resolve(parsed);
        } catch (error) {
          const detail = [`event=${eventName}`, `code=${code}`, `signal=${termSignal ?? 'null'}`, `invalid JSON: ${error.message}`];
          const stdoutTail = tailSummary(output);
          if (stdoutTail) detail.push(`stdout=${stdoutTail}`);
          const stderrTail = tailSummary(stderr);
          if (stderrTail) detail.push(`stderr=${stderrTail}`);
          logAndFail(detail, error);
        }
      });
      child.stdin.end(JSON.stringify(event));
    });
    if (result?.error) throw new Error(result.error);
    return result;
  }
  const agentsOnly = process.env.GRAPHTRAJ_DSH_AGENTS_ONLY === '1';
  const collect = agentsOnly ? async () => {} : installCollection(ctx, entry);
  // The Main Session's notice loop: delivered at entry, then every 5 seconds.
  const noticeLoops = new Map();
  const attached = new Set();
  const stopNotices = id => { clearTimeout(noticeLoops.get(id)); noticeLoops.delete(id); };
  const pullNotices = agent => {
    const id = agent.session.id;
    const pull = async () => {
      try { await deliverNotices(agent, entry); }
      catch (error) { ctx.logger.error(`GraphTraj notice delivery failed: ${error.message}`); }
      if (noticeLoops.has(id)) noticeLoops.set(id, setTimeout(pull, 5000).unref());
    };
    noticeLoops.set(id, undefined);
    return pull();
  };
  // At most one quiet timer per Main Session (main_finalize.quiet_seconds): armed at a
  // turn end, it runs the completion check once the Main has stayed idle for the whole
  // delay. Any later activity of that Main, or its disposal, drops it with no checker.
  const quietChecks = new Map();
  const stopQuiet = id => {
    const pending = quietChecks.get(id);
    if (!pending) return;
    quietChecks.delete(id);
    clearTimeout(pending.timer);
    pending.controller.abort();
  };
  const armQuiet = (agent, seconds) => {
    const id = agent.session.id;
    stopQuiet(id);
    const controller = new AbortController();
    const pending = { controller };
    pending.timer = setTimeout(async () => {
      try {
        if (agent.status !== 'idle') return;
        const { check, actionableMessage } = await import('./finalize.mjs');
        const result = await check(ctx, agent, controller.signal, entry, true);
        if (result?.status !== 'actionable' || controller.signal.aborted || agent.status !== 'idle') return;
        // Woken like a member notice: a relay into the idle Main's next turn, not user input.
        agent.send(createUserMessage({
          content: [{ type: 'text', text: actionableMessage(result) }],
          source: { kind: 'agent-message', form: 'relay', senderSessionId: 'completion-check',
            senderAgentId: 'completion-check', recipientAgentId: id,
            communicationId: `graphtraj-completion-check:${id}:${Date.now()}` },
        }), 'next-turn', true);
      } finally {
        if (quietChecks.get(id) === pending) quietChecks.delete(id);
      }
    }, seconds * 1000);
    pending.timer.unref?.();
    quietChecks.set(id, pending);
  };
  ctx.on('agent/status', ({ agent, status }) => { if (status === 'running') stopQuiet(agent.session.id); });
  ctx.on('agent/inbox/claimed', ({ agent }) => stopQuiet(agent.session.id));
  ctx.on('agent/disposed', ({ agent }) => stopQuiet(agent.session.id));
  ctx.on('session/disposed', session => { stopNotices(session.id); stopQuiet(session.id); });
  ctx.effect(() => () => {
    for (const id of [...noticeLoops.keys()]) stopNotices(id);
    for (const id of [...quietChecks.keys()]) stopQuiet(id);
  });
  ctx.on('agent/created', async ({ agent, source, signal }) => {
    if (!agentsOnly && !process.env.GRAPHTRAJ_ROLE) {
      const result = await entry(agent, { event: 'agent/created', source, header: agent.session.header }, signal);
      // agent/created repeats for one Session (resume, compact); attach its server once.
      if (result.source === 'main' && config.python && !attached.has(agent.session.id)) {
        attached.add(agent.session.id);
        await attachMain(agent, config.python);
      }
      if (result.source === 'main' && !noticeLoops.has(agent.session.id)) await pullNotices(agent);
    }
    await collect(agent, source);
  });
  ctx.on('agent/turn-stopping', async ({ agent, signal }) => {
    if (agentsOnly || !config.finishCheck || process.env.GRAPHTRAJ_ROLE ||
        sessionEnvironment(agent).DSH_GRAPHTRAJ_SOURCE !== 'main' || signal.aborted) return;
    stopQuiet(agent.session.id);
    const { check } = await import('./finalize.mjs');
    const outcome = await check(ctx, agent, signal, entry);
    // Settle this turn now; the check waits for the quiet delay instead.
    if (outcome?.quiet && !signal.aborted) armQuiet(agent, outcome.quiet);
  });
}
