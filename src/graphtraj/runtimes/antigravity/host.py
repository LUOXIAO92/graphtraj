"""GraphTraj's Google Antigravity Main host: subagents and tasks in one workspace plugin.

``configuration`` prints, and with ``--write`` writes, the plugin
``<project>/.agents/plugins/graphtraj/`` (``plugin.json``, ``mcp_config.json``,
``hooks.json``) and the host configuration
``<project>/.graphtraj/antigravity-host/config.json``. Antigravity (the ``agy``
CLI, the 2.0 desktop app or the IDE) then starts ``serve`` as the plugin's
stdio MCP server ``graphtraj`` and runs graftling's hook command
(``graftling.antigravity.hook``) with this configuration through a shell.

Each MCP call is served only for the top-level conversation whose
``PreToolUse`` hook prepared that exact call
(``graftling.antigravity.AntigravityCalls``), and a hook is accepted only from
the Antigravity process that started this server (``verify_hook_caller``). The
conversation is then a verified Main Session with Runtime ``antigravity``:
reads never take control, and its first control call in this host process
continues the project's Main (``main_continuity``), exactly as the Claude Code
host's calls do. Reviewed changes ask Antigravity through MCP elicitation.

Notices queued for that conversation (``main_continuity``'s durable queue,
written by this process or by any Runner worker) are pushed into it while it
is idle with ``agentapi send-message`` (:func:`notice_push`); otherwise they
come with the next result as ``main_notices``. There is no finish check and no
sidecar, no ``agentapi`` command other than ``send-message`` to that
conversation runs, and Antigravity itself is never started here.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time
from typing import Callable, Iterator

from graftling import AgentsError, exit_if_owned_unconfirmed, stop_owned, worker_connection
from graftling.antigravity import (AgentapiEnvironment, AntigravityCalls, NoticePush, antigravity_plugin,
                                   verify_hook_caller)
from graftling.claude import (REFUSAL_FILE, claim_channel, kept_host_paths, log_replaced_channel,
                              require_free_channel, write_adoption)
from graphtraj.configuration.project_configuration import runner_directory
from graphtraj.runtimes.antigravity import RUNTIME
from graphtraj.runtimes.claude.host import ADDED_TOOLS, claim_main_notices, isolate_stdio, main_calls, refuse
from graphtraj.runtimes.claude.mcp import SERVER, serve as serve_mcp


# The plugin's name; with the server key graphtraj, Antigravity shows the tools
# as mcp_graphtraj_graphtraj_subagents and mcp_graphtraj_graphtraj_tasks.
PLUGIN      = 'graphtraj'
DESCRIPTION = 'GraphTraj Main host: the subagents and tasks tools of this project.'
# The host configuration, relative to the project; host.log and the channel stay beside it.
CONFIG      = Path('.graphtraj') / 'antigravity-host' / 'config.json'
CONFIG_KEYS = frozenset({'root', 'cwd', 'channel_file'})
# Seconds between looks at the served conversation's notice queue, and the
# longest one agentapi send-message may run (graftling's documented default).
WATCH_INTERVAL = 0.5
PUSH_TIMEOUT   = 30.0


def configuration_material(project: Path) -> dict[str, object]:
    """Return the host configuration and the plugin's three files, keyed by absolute path.

    Nothing is written here. A re-run keeps the ``root`` and ``channel_file``
    an existing host configuration declares (``kept_host_paths``).

    Raises
    ------
    ValueError
        An existing host configuration does not parse or hold an object.
    """
    project = Path(project).resolve()
    config  = project / CONFIG
    kept    = kept_host_paths(config, project, {'root': str(project),
                                                'channel_file': str(config.parent / 'live' / 'channel.json')})

    # -P: the project and the plugin directory (the hook's cwd), which a model
    # can write, never come first on sys.path.
    python = sys.executable
    server = {'command': python, 'args': ['-P', '-m', 'graphtraj.runtimes.antigravity.host', 'serve',
                                          '--config', str(config)],
              'cwd': str(project)}
    tools  = [item for tool in ('subagents', *ADDED_TOOLS) for item in ('--tool', tool)]
    hook   = [python, '-P', '-m', 'graftling.antigravity.hook', '--config', str(config),
              '--plugin', PLUGIN, '--server', SERVER['name'], *tools]
    return {
        str(config): {'root': kept['root'], 'cwd': str(project), 'channel_file': kept['channel_file']},
        **antigravity_plugin(project / '.agents' / 'plugins' / PLUGIN, PLUGIN, DESCRIPTION, server, hook,
                             server=SERVER['name'], tools=ADDED_TOOLS),
    }


def main_host_calls(root: Path, cwd: Path, backend: object, archive: object) -> AntigravityCalls:
    """Return the hook associations serving one verified Antigravity Main's subagents and tasks calls.

    ``backend`` is the project's ``subagents`` backend (``GraphTrajAgents``).
    Each associated call runs as the Main Session ``antigravity:<conversationId>``
    through the Claude Code host's per-call path (``main_calls``): the first
    control call of a conversation in this process continues the project's Main,
    and queued Main notices come with its results as ``main_notices``. An
    Antigravity subagent's hook is refused (``AntigravityCalls``), so it never
    reaches Main.
    """
    return AntigravityCalls(main_calls(root, backend, archive, RUNTIME), cwd, tools=ADDED_TOOLS, plugin=PLUGIN)


def notice_push(
    calls: AntigravityCalls,
    runner: Path,
    agentapi: AgentapiEnvironment,
    *,
    interval: float = WATCH_INTERVAL,
    timeout: float = PUSH_TIMEOUT,
) -> Callable[[], None]:
    """Push the served conversation's queued Main notices into it while it is idle; return ``stop``.

    graftling's :class:`NoticePush` does the pushing over GraphTraj's durable
    queue: while ``calls.idle()`` it claims the conversation's notices
    (``claim_main_notices``), runs one ``agentapi send-message <served> <texts>``
    and keeps them claimed on exit 0, or gives them back in order
    (``requeue_notices``) on any failure, so the next ``wait``, ``status`` or
    result's ``main_notices`` takes them.

    The conversation's ``Stop`` hook pokes the push; so does this function's
    watcher, which looks at the queue file every ``interval`` seconds, since
    Runner workers in other processes append notices to it (a member's end, a
    ``submit_report`` with ``notify_parent``, ``submit_result``, a request or
    a budget notice). It pokes only when the file changed and holds a pending
    notice other than those a failed push gave back, so a failure is not
    retried by itself::

        queue file grows -> pending id not given back -> poke -> idle? -> claim -> send

    Claiming is atomic under the queue lock and happens only while no call of
    the conversation is prepared or running, so a notice reaches it once:
    pushed, or carried by ``wait``, ``status`` or ``main_notices``.

    Parameters
    ----------
    calls
        The host's associations; nothing is sent before a conversation is served.
    runner
        The project's Runner directory holding the queue.
    agentapi
        The ``ANTIGRAVITY_*`` variables and ``PATH`` kept at the host's start;
        only the ``agentapi`` process gets them.
    interval, timeout
        Seconds between looks at the queue, and for one ``send-message``.

    Returns
    -------
    Callable
        ``stop()``: no push starts after it, so no ``agentapi`` runs; a look at
        the queue or an attempt already running finishes on its own.
    """
    from graphtraj.execution.main_continuity import inbox_path, pending_notices, requeue_notices

    # Notices a failed push gave back; their requeue alone is not news.
    returned: set[str] = set()

    def requeue(session: str, notices: list[dict]) -> None:
        """Give back notices the push could not deliver, in their order."""
        identities = [notice['id'] for notice in notices]
        returned.update(identities)
        requeue_notices(runner, RUNTIME, session, identities)

    push    = NoticePush(calls, agentapi, lambda session: claim_main_notices(runner, session, RUNTIME),
                         lambda session, notices: None, requeue, timeout=timeout)
    stopped = threading.Event()

    def watch() -> None:
        """Poke the push when the served conversation's queue holds a new pending notice."""
        seen = None
        while not stopped.wait(interval):
            session = calls.served
            if session is None:
                continue
            try:
                status    = inbox_path(runner, RUNTIME, session).stat()
                signature = (session, status.st_size, status.st_mtime_ns)
                if signature == seen:
                    continue
                seen = signature
                pending, _ = pending_notices(runner, RUNTIME, session)
            except FileNotFoundError:
                continue
            except Exception as error:  # noqa: BLE001 - the next look or the Stop hook tries again
                print(time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                      f'subagents-notice queue unreadable: {type(error).__name__}', file=sys.stderr, flush=True)
                continue
            if any(notice.get('id') not in returned for notice in pending):
                push.poke()

    def stop() -> None:
        """Close the push and its watcher."""
        push.close()
        stopped.set()

    threading.Thread(target=watch, name='antigravity-notice-watch', daemon=True).start()
    return stop


def read_configuration(config: Path) -> tuple[Path, Path, Path]:
    """Return the configured ``root``, ``cwd`` and ``channel_file``; raise ``ValueError`` naming the file."""
    try:
        document = json.loads(config.read_text(encoding='utf-8'))
        if not isinstance(document, dict) or set(document) != CONFIG_KEYS:
            raise ValueError('Expected root, cwd and channel_file in the host configuration.')
        if not all(isinstance(document[key], str) and os.path.isabs(document[key]) for key in CONFIG_KEYS):
            raise ValueError('Host configuration paths must be absolute.')
    except (OSError, ValueError) as error:
        raise ValueError(f'{config}: {error}') from None
    return Path(document['root']), Path(document['cwd']), Path(document['channel_file'])


def host_parent() -> int:
    """Return the process that started this server, refusing an orphan or a managed child.

    A child Agent's environment names its owner (or graftling's member run
    marker), as for the Claude Code host; it uses that owner, never Main.
    """
    from graphtraj.execution.runner_status import launched_by_agents

    if 'GRAFTLING_CONNECTION' in os.environ or 'GRAPHTRAJ_CLI_CONNECTION' in os.environ or launched_by_agents():
        raise AgentsError('authority-denied', 'A bound child must use its existing owner, not adopt Main.')
    parent = os.getppid()
    if parent <= 1:
        raise AgentsError('authority-denied', "This host has no live parent. Antigravity starts it from the "
                                              "plugin's mcp_config.json; it is not started by hand.")
    return parent


def busy(error: Exception, channel_file: Path) -> Exception:
    """Name the other Antigravity host in a ``host-busy`` refusal; return any other error as is.

    Only GraphTraj's Antigravity host uses this channel file, so its live
    occupant is another one of them.
    """
    if getattr(error, 'code', None) != 'host-busy':
        return error
    try:
        owner = json.loads(channel_file.read_text(encoding='utf-8')).get('parent')
    except (OSError, ValueError, AttributeError):
        owner = None
    return AgentsError('host-busy', f'{channel_file}: another GraphTraj Antigravity host (started by pid {owner}) '
                                    'is serving this project. One host serves a project: close the other '
                                    'Antigravity session.')


@contextmanager
def ended_by_antigravity() -> Iterator[None]:
    """Log Antigravity ending the server (SIGINT or SIGTERM) as one stop line, not a crash."""
    try:
        yield
    except KeyboardInterrupt:
        print(time.strftime('%Y-%m-%dT%H:%M:%S%z'),
              'subagents host stopped: Antigravity ended the session (signal).', flush=True)


def serve(config_file: Path) -> None:
    """Serve the plugin's MCP server until Antigravity closes its input or signals it.

    A refused start still completes the MCP handshake and answers every
    ``subagents`` and ``tasks`` call with its reason, also kept in ``host.log``
    beside the configuration. On input end, SIGINT or SIGTERM the host stops
    its notice push, then the work this process runs (``stop_owned``), before
    it exits.
    """
    from graphtraj.interfaces.agents import GraphTrajAgents, configured_archive

    # Kept for the notice push's agentapi process only, before the variables leave this environment.
    agentapi = AgentapiEnvironment(os.environ)
    # Antigravity's own variables stay with Antigravity: nothing this host starts inherits one.
    for name in [name for name in os.environ if name.upper().startswith('ANTIGRAVITY_')]:
        del os.environ[name]
    log = config_file.absolute().parent / 'host.log'
    try:
        root, cwd, channel_file = read_configuration(config_file)
    except ValueError as error:
        refuse(error, log)
        return
    directory = channel_file.parent
    log       = directory.parent / 'host.log'
    try:
        parent  = host_parent()
        started = time.time()
        if Path.cwd().resolve() != cwd.resolve():
            raise ValueError(f'Antigravity started this host in {Path.cwd().resolve()}, but it is configured for '
                             f'{cwd.resolve()}. Run configuration --write for the workspace you open.')
        try:
            require_free_channel(channel_file)
        except AgentsError as error:
            raise busy(error, channel_file) from None
        archive = configured_archive(root)
        agents  = GraphTrajAgents(root, cwd)
    except Exception as error:
        refuse(error, log)
        return
    calls     = main_host_calls(root, cwd, agents, archive)
    stop_push = notice_push(calls, runner_directory(root), agentapi)

    def authenticate(pid: int) -> None:
        """Accept only a hook Antigravity itself ran, under the process that started this host."""
        if os.getppid() != parent:
            raise AgentsError('authority-denied', f'The Antigravity process (pid {parent}) that started this '
                                                  'host has ended; this host serves nobody else.')
        verify_hook_caller(pid, parent, started)

    directory.mkdir(parents=True, exist_ok=True)
    (directory.parent / REFUSAL_FILE).unlink(missing_ok=True)
    if os.name != 'nt':
        # Antigravity may end its server with SIGTERM: stop children as for SIGINT.
        signal.signal(signal.SIGTERM, signal.default_int_handler)
    refused = None
    try:
        with worker_connection(directory, calls.context, authenticate=authenticate) as address:
            # Exclusive creation keeps a second host from replacing a live one.
            try:
                replaced = claim_channel(channel_file, {'host': RUNTIME, 'parent': parent, 'address': address})
            except (AgentsError, OSError) as error:
                refused = error
            else:
                try:
                    mcp_in, mcp_out = isolate_stdio(log)
                    if replaced:
                        log_replaced_channel(channel_file)
                    with ended_by_antigravity():
                        serve_mcp(mcp_in, mcp_out, cwd, native_call=calls.call)
                finally:
                    channel_file.unlink(missing_ok=True)
    finally:
        # Stopping: no agentapi starts from here on, not for the ends of the children stopped below.
        stop_push()
        # A refused start has nothing to stop, and its stdout is still the MCP channel.
        if refused is None:
            exit_if_owned_unconfirmed(stop_owned(agents.control))
    if refused is not None:
        refuse(busy(refused, channel_file), log)


def main() -> None:
    """``configuration --project <dir> [--write]`` or ``serve --config <file>``."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('operation', choices=['configuration', 'serve'])
    parser.add_argument('--project', type=Path, help='Harness Project Root for configuration.')
    parser.add_argument('--config', type=Path, help='The host configuration serve reads.')
    parser.add_argument('--write', action='store_true', help='Write the configuration material.')
    options = parser.parse_args()
    if options.operation == 'configuration':
        if options.project is None:
            parser.error('configuration requires --project')
        try:
            material = configuration_material(options.project)
            if options.write:
                write_adoption(material)
        except ValueError as error:
            sys.exit(f'configuration: {error}')
        print(json.dumps(sorted(material) if options.write else material, indent=2, ensure_ascii=False))
        return
    if options.config is None:
        parser.error('serve requires --config')
    serve(options.config)


if __name__ == '__main__':
    main()
