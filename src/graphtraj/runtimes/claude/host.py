"""Native Claude Main's per-call association and single MCP control owner.

The trusted mod supplies current Session facts over the existing PID-verified
local transport. MCP arguments never select their caller. The native permission
chain still decides whether the MCP call is made; association does not approve it.

The verified Main continues the project's Main working state through the
shared ``main_continuity`` record. Claude has no native entry event this host
can observe, so a Session's first control call in this host process is its
entry; reads never take control. ``subagents`` and ``tasks`` share that identity.
"""
from __future__ import annotations

import argparse
import copy
import faulthandler
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
from typing import Callable, TextIO
from uuid import UUID

from graftling.claude import (REFUSAL_FILE, NativeCalls as NativeCallsBase, claim_channel, claude_executables,
                                claude_host_plugin, claude_parent, configured_claude, context_endpoint,
                                ended_by_claude, kept_host_paths, log_replaced_channel, require_free_channel,
                                serve_refusal, write_adoption)
from graftling import (AgentsError, AgentsResult, Caller, bind, connection_operation, exit_if_owned_unconfirmed,
                         handle_request, on_discard, process_ancestors, stop_owned, stop_requested, worker_connection)
from graphtraj.configuration.project_configuration import runner_directory
from graphtraj.execution.runner_process import process_executable
from graphtraj.interfaces.agents import GraphTrajAgents, configured_archive
from graphtraj.interfaces.gateway import delivered_manuals_root
from graphtraj.runtimes.claude.mcp import SERVER, descriptors, serve


# The tool GraphTraj serves beside subagents on its MCP server and declares to the plugin.
ADDED_TOOLS = ('tasks',)

# The project directory of the entry Skill configuration copies, and the file beside its
# SKILL.md that holds the SHA-256 of the text GraphTraj wrote there.
ENTRY_SKILL  = Path('.claude') / 'skills' / 'graphtraj'
ENTRY_MARKER = '.graphtraj-managed'

NO_CLAUDE = ('no Claude Code executable was found (claude on PATH, ~/.local/bin/claude or the Claude '
             'Desktop App); name the one you start with --claude <path>')

# Printed after a successful write: what to keep out of Git and how Claude Code loads it.
WRITE_REMINDERS = '''\
These files hold absolute paths of this machine or local installation output; add them to .gitignore:
  .mcp.json
  .claude/settings.local.json
  .claude/skills/graphtraj-claude-host/
  .claude/skills/graphtraj/
  .graphtraj/claude-host/
Restart the Claude Code CLI process, or fully quit and reopen the Claude Desktop App, so it loads .mcp.json \
and the plugin hooks.'''


def claim_main_notices(runner: Path, session: str, runtime: str = 'claude') -> list[dict]:
    """Claim this Main's queued notices, each with the shared notice ``text`` the mod submits and draws.

    Both hand-overs use it: the mod's push and ``main_notices`` on a result (533). The queue record is
    unchanged; ``text`` is ``graftling.notice_text`` of its event, whose ``request_id`` names the request.
    ``runtime`` names the Main host's queue (``antigravity`` for the Antigravity host).
    """
    from graftling import notice_text
    from graphtraj.execution.main_continuity import claim_notices

    return [notice if isinstance(notice.get('text'), str) else
            {**notice, 'text': notice_text({**notice['event'], 'request': notice['event'].get('request_id')})}
            for notice in claim_notices(runner, runtime, session)]


class NativeCalls(NativeCallsBase):
    """Supply GraphTraj's tasks tool and durable Main notice queue to the native association."""

    def __init__(self, make_call: Callable[[str, Path], Callable], cwd: Path, runner: Path | None = None) -> None:
        """Associate agents and tasks calls of this project's Main."""
        super().__init__(make_call, cwd, runner, tools=ADDED_TOOLS)

    def notices(self, document: dict) -> dict:
        """Let the mod push queued notices into the idle Main.

        ``notices`` claims them, so a tool result cannot attach them again;
        ``requeue`` returns those whose prompt submission failed. Only the
        authenticated mod of this same Claude process reaches this.
        """
        from graphtraj.execution.main_continuity import requeue_notices
        from graphtraj.execution.main_finalize_quiet import mark_idle_push

        def claim(session: str) -> list[dict]:
            """Claim for the mod's push, which shows the push serves this idle Main."""
            mark_idle_push(self.runner, 'claude', session)
            return claim_main_notices(self.runner, session)

        return notice_operation(document, self.runner is not None, claim,
                                lambda session, ids: requeue_notices(self.runner, 'claude', session, ids))


def notice_operation(document: dict, available: bool, claim: Callable, requeue: Callable) -> dict:
    """Serve the mod's notice protocol over one claiming queue.

    ``acknowledge`` remains accepted from an earlier mod; claiming already
    took the notices, so it changes nothing.
    """
    session = document.get('session')
    if (not available or not isinstance(session, str) or str(UUID(session)) != session
            or set(document) - {'operation', 'session', 'position', 'ids'}):
        raise AgentsError('invalid-input', 'Expected one native notice operation.')
    if document['operation'] == 'notices':
        return {'notices': claim(session), 'position': 0}
    if document['operation'] == 'requeue':
        ids = document.get('ids')
        if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
            raise AgentsError('invalid-input', 'Expected the notice ids to queue again.')
        return {'requeued': requeue(session, ids)}
    if type(document.get('position')) is not int:
        raise AgentsError('invalid-input', 'Expected the position returned by notices.')
    return {'acknowledged': True}


def native_parent(executable: Path, *, stage: str = 'serve') -> int:
    """Verify the actual native parent is the pinned ``executable``, not an environment assertion or PID flag."""
    return claude_parent([executable], stage=stage)[0]


def reconfigure_hint(project: Path) -> str:
    """How to change the Claude Code executables the host of ``project`` accepts."""
    return (f'Run graphtraj claude-host --project {project} --write to record every Claude Code found on '
            'this machine (or name each with --claude <path>); then restart Claude Code.')


def main_calls(
    root: Path, backend: object, archive: object, runtime: str = 'claude',
) -> Callable[[str, Path], Callable]:
    """Return the per-Session factory serving one verified Main's agents and tasks calls.

    ``runtime`` names the verified Main's host (``claude``, or ``antigravity``
    for the Antigravity host, which shares this per-call path).

    Each call runs as Main (Runner caller ``None``) with this Session's host
    connection, so dispatched roots record it as their owner. A Session's
    first control call in this process claims Main (``main_continuity``); after
    another Main continues the project, its control calls are refused until a
    new host process. ``backend`` is the same ``subagents`` backend the Codex Main
    uses (``GraphTrajAgents``: every Runtime driver and Task member Sessions).
    Queued member notices not yet delivered are claimed and returned with each
    result; a pickup failure is reported beside the result and never fails the
    executed call. An end the result itself shows (``wait``/``status``) was
    acknowledged by the backend, so it is not attached or pushed again.
    """
    from graphtraj.execution.main_continuity import claimable, requeue_notices
    from graphtraj.execution.runner_connection import parent_connection
    from graphtraj.execution.runner_status import runtime_caller
    from graphtraj.interfaces.gateway import handle_request as handle_task, read_arguments_file

    runner = runner_directory(root)
    callers: dict[str, Callable] = {}
    # Sessions that already entered as Main in this process.
    claimed: set[str] = set()
    binding = threading.Lock()

    def make_call(session: str, current: Path) -> Callable:
        """Bind one verified Main Session; the model request never selects it."""
        with binding:
            if session not in callers:
                callers[session] = bind(backend, Caller(f'{runtime}-native', None, session, runtime),
                                        archive=archive)
        connection = {'runtime': runtime, 'session': session, 'runner': str(runner)}

        def call(tool: str, request: dict) -> AgentsResult:
            """Run one call as this Main; return queued Main notices with it.

            The association matched ``request`` exactly as Claude Code sent it,
            so its ``arguments_file`` is read only now, inside the project (575).
            """
            request = read_arguments_file(request, current)
            entry = None if session in claimed else (lambda: claimed.add(session))
            with claimable(entry), parent_connection(connection), runtime_caller(runner, None):
                if tool == 'subagents':
                    result = handle_request(request, callers[session])
                else:
                    result = handle_task(request, cwd=root)
            # A cancelled call's result is never shown, so it claims nothing.
            if stop_requested():
                return result
            try:
                notices = claim_main_notices(runner, session, runtime)
            except Exception as error:
                # Unclaimed notices are offered again; never fail the call.
                return AgentsResult({**result.document, 'main_notices_error': str(error)}, failed=result.failed)
            if not notices:
                return result
            on_discard(lambda: requeue_notices(runner, runtime, session, [notice['id'] for notice in notices]))
            return AgentsResult({**result.document, 'main_notices': notices}, failed=result.failed)

        return call

    return make_call


def isolate_stdio(log: Path) -> tuple[TextIO, TextIO]:
    """Reserve the MCP stdio for this host and send everything else to ``log``.

    Returns private streams over the original stdin/stdout. File descriptors
    0, 1 and 2 then point at /dev/null and the log, so stray output of any
    Task operation or subprocess can neither corrupt nor consume the MCP
    channel, and tracebacks are kept for diagnosis.
    """
    log.parent.mkdir(parents=True, exist_ok=True)
    mcp_in  = os.fdopen(os.dup(0), 'r', encoding='utf-8')
    mcp_out = os.fdopen(os.dup(1), 'w', encoding='utf-8')
    sink = open(log, 'a', encoding='utf-8', buffering=1)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(sink.fileno(), 1)
    os.dup2(sink.fileno(), 2)
    sys.stdout = sys.stderr = sink
    faulthandler.enable(sink)
    return mcp_in, mcp_out


def installed_entry_skill() -> Path:
    """Return the entry ``SKILL.md`` this installation carries below ``share/graphtraj``."""
    return delivered_manuals_root() / 'skills' / 'graphtraj' / 'SKILL.md'


def managed_entry_skill(directory: Path) -> bool:
    """Whether ``directory``'s ``SKILL.md`` is still the text GraphTraj wrote there.

    The marker beside it holds the SHA-256 of that text, so a file the user
    edited, or one GraphTraj never wrote, is not GraphTraj's.
    """
    try:
        recorded = (directory / ENTRY_MARKER).read_text(encoding='utf-8').strip()
        current  = hashlib.sha256((directory / 'SKILL.md').read_bytes()).hexdigest()
    except OSError:
        return False
    return recorded == current


def entry_skill_material(root: Path) -> dict[str, str]:
    """Return the project's entry Skill and its marker as adoption material, or nothing.

    The installed entry Skill goes to ``<root>/.claude/skills/graphtraj/SKILL.md``
    when that file is missing, GraphTraj's own (``managed_entry_skill``) or
    already the same text. Any other existing file is the user's and is kept:
    the result is empty, as it is for an installation without the Skill.
    """
    source = installed_entry_skill()
    if not source.is_file():
        return {}
    text   = source.read_text(encoding='utf-8')
    target = root / ENTRY_SKILL
    skill  = target / 'SKILL.md'
    if skill.exists() and not managed_entry_skill(target) and skill.read_bytes() != text.encode('utf-8'):
        return {}
    return {skill.as_posix(): text,
            (target / ENTRY_MARKER).as_posix(): hashlib.sha256(text.encode('utf-8')).hexdigest() + '\n'}


def claude_value(executables: list[Path]) -> str | list[str]:
    """The configuration's ``claude``: one absolute path as a string, several as a list."""
    paths = [os.path.abspath(path) for path in executables]
    return paths[0] if len(paths) == 1 else paths


def adoption_material(root: Path, claude: Path | list[Path]) -> dict[str, object]:
    """Return every file a user adopts to host Claude Code Main in one project.

    Keys are absolute paths; a value is JSON content or, for the mod and the
    entry Skill, its text. Nothing is written or trusted here: Claude Code
    loads the plugin directory under ``.claude/skills/`` and its own project MCP
    approval and trust prompts decide adoption. The host configuration names
    the Claude Code executables that may launch this host: ``claude`` is one
    of them or a list. ``.claude/settings.local.json`` also gets the Main's
    completion-check Stop hook beside any Stop hooks already there, and the
    installed entry Skill is copied as ``entry_skill_material`` allows.
    """
    # Keep the user's stable launcher (for example ~/.local/bin/claude), not the
    # versioned file it selects now: serve resolves it when it checks its parent,
    # so a Claude Code self-update does not invalidate this configuration.
    from graphtraj.runtimes.claude.finalize import settings_hooks

    root   = root.resolve()
    claude = claude_value(claude if isinstance(claude, list) else [claude])
    config = root / '.graphtraj' / 'claude-host' / 'config.json'
    settings = root / '.claude' / 'settings.local.json'
    try:
        existing = json.loads(settings.read_text(encoding='utf-8')).get('hooks')
    except (OSError, ValueError, AttributeError):
        existing = None  # write_adoption refuses an unreadable file, naming it.
    plugin = root / '.claude' / 'skills' / 'graphtraj-claude-host'
    python = Path(sys.executable)
    kept = kept_host_paths(config, root, {'root': str(root),
                                          'channel_file': str(config.parent / 'live' / 'channel.json')})
    return {
        config.as_posix(): {
            'root': kept['root'], 'cwd': str(root), 'claude': claude,
            'channel_file': kept['channel_file'],
        },
        (root / '.mcp.json').as_posix(): {'mcpServers': {SERVER['name']: {
            'command': str(python),
            'args': ['-m', 'graphtraj.runtimes.claude.host', 'serve', '--config', str(config)],
        }}},
        # The Main's completion check is Claude Code's own Stop hook (655); the
        # user's other hooks stay. Removing this entry, or Claude Code's
        # disableAllHooks, turns the check off.
        settings.as_posix(): {'env': {
            'GRAFTLING_CLAUDE_HOST_PYTHON': str(python),
            'GRAFTLING_CLAUDE_HOST_CONFIG': str(config),
        }, 'hooks': settings_hooks(existing)},
        **claude_host_plugin(plugin, 'graphtraj-claude-host',
                             'GraphTraj Main host context for the subagents and tasks MCP entries.', ADDED_TOOLS,
                             server=SERVER['name']),
        **entry_skill_material(root),
    }


# The .mcp.json key this host had before 514.
OLD_SERVER = 'agents'


def drop_old_entry(root: Path) -> None:
    """Remove the ``agents`` entry an earlier configuration --write left in ``.mcp.json``.

    Kept beside the ``graphtraj`` entry, it would start a second host and show
    the model a second set of tools. Only an entry that starts this host goes;
    any other ``agents`` entry stays.
    """
    path = Path(root).resolve() / '.mcp.json'
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
        entry = document['mcpServers'][OLD_SERVER]
        ours = 'graphtraj.runtimes.claude.host' in entry['args']
    except (OSError, ValueError, KeyError, TypeError):
        return
    if ours:
        del document['mcpServers'][OLD_SERVER]
        path.write_text(json.dumps(document, indent=2) + '\n', encoding='utf-8')


def configure_project(project: Path, claude: list[Path], write: bool) -> None:
    """Print the project's adoption material, or write it and print the written paths.

    This is ``graphtraj claude-host`` and ``python -m graphtraj.runtimes.claude.host
    configuration``. ``claude`` lists the Claude Code executables to accept
    (the caller supplies the found ones when none was named). Stdout carries
    the JSON as before; notes go to stderr: an entry Skill not written, and
    after a write, the ``.gitignore`` and restart reminders.

    Raises
    ------
    ValueError
        An existing JSON file does not parse or hold an object; nothing is written.
    """
    material = adoption_material(project, claude)
    if write:
        write_adoption(material)
        drop_old_entry(project)
    print(json.dumps(material if not write else sorted(material), indent=2, ensure_ascii=False))

    # Say why the entry Skill is not part of this material.
    skill = project.resolve() / ENTRY_SKILL / 'SKILL.md'
    if skill.as_posix() not in material:
        if installed_entry_skill().is_file():
            print(f'Kept {skill}: it is not the entry Skill GraphTraj wrote. Remove it and run again to '
                  'install the entry Skill of this GraphTraj version.', file=sys.stderr)
        else:
            print(f'This installation carries no entry Skill ({installed_entry_skill()}); '
                  f'{skill} was not written.', file=sys.stderr)
    if write:
        print(WRITE_REMINDERS, file=sys.stderr)


def refuse(error: Exception, log: Path) -> None:
    """Answer every agents and tasks call with why this host did not start."""
    serve_refusal(error, log, descriptors, SERVER)


def main() -> None:
    """Serve MCP, send one native mod context, or print adoption material.

    A refused ``serve`` still completes the MCP handshake and answers each
    call with its reason (also in ``host.log`` and ``host-refusal.json``
    beside the configuration), so Claude Code shows more than CONNECTION_CLOSED.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['serve', 'context', 'configuration'])
    parser.add_argument('--write', action='store_true', help='Write the configuration material.')
    parser.add_argument('--config', type=Path)
    parser.add_argument('--project', type=Path, help='Harness Project Root for configuration.')
    parser.add_argument('--claude', type=Path, action='append',
                        help='configuration: a Claude Code executable to accept; repeat for several. '
                             'Without it, every one found on this machine.')
    options = parser.parse_args()
    if options.operation == 'configuration':
        if options.project is None:
            parser.error('configuration requires --project')
        claude = options.claude or claude_executables()
        if not claude:
            parser.error(NO_CLAUDE)
        configure_project(options.project, claude, options.write)
        return
    if options.config is None:
        parser.error(f'{options.operation} requires --config')
    # Until the configuration names the channel, a refusal is logged beside it.
    log = options.config.absolute().parent / 'host.log'
    try:
        configuration = json.loads(options.config.read_text())
        if set(configuration) != {'root', 'cwd', 'claude', 'channel_file'}:
            raise ValueError('Expected root, cwd, claude and channel_file in the trusted host configuration.')
        root, cwd, channel_file = (Path(configuration[key]) for key in ('root', 'cwd', 'channel_file'))
        if not all(path.is_absolute() for path in (root, cwd, channel_file)):
            raise ValueError('Native host configuration paths must be absolute.')
        # One executable (a string, as before 0.14.1) or a list of them.
        allowed = configured_claude(configuration['claude'])
    except Exception as error:
        if options.operation == 'context':
            raise
        refuse(ValueError(f'{options.config}: {error}'), log)
        return
    if options.operation == 'context':
        endpoint = context_endpoint(channel_file)
        # The owner already verified its CLI at startup. A launcher symlink
        # may move during an update while that same native process is alive.
        # Use its pinned executable, never whichever version is selected now.
        native_parent(Path(endpoint['executable']), stage='context')
        print(json.dumps(connection_operation(endpoint['address'], json.load(sys.stdin), authenticate=True)))
        return
    directory = channel_file.parent
    try:
        # The verified parent's real executable is pinned for its context steps.
        parent, executable = claude_parent(allowed, hint=reconfigure_hint(cwd))
        from graphtraj.execution.runner_status import launched_by_agents

        if 'GRAFTLING_CONNECTION' in os.environ or 'GRAPHTRAJ_CLI_CONNECTION' in os.environ or launched_by_agents():
            raise AgentsError('authority-denied', 'A bound child must use its existing owner, not adopt Main.')
        if Path.cwd().resolve() != cwd.resolve():
            raise ValueError(f'Claude Code was started in {Path.cwd().resolve()}, but this host is configured '
                             f'for {cwd.resolve()}. Start or resume Claude Code from {cwd.resolve()}.')
        require_free_channel(channel_file)
        archive = configured_archive(root)
        # The same agents view and control as the Codex Main: every Runtime driver,
        # continued Main roots (MainRoots) and Task member Sessions.
        agents = GraphTrajAgents(root, cwd)
    except Exception as error:
        refuse(error, directory.parent / 'host.log')
        return
    control = agents.control
    make_call = main_calls(root, agents, archive)
    calls = NativeCalls(make_call, cwd, runner_directory(root))

    def authenticate(pid: int) -> None:
        """Require a live direct child of this same verified Claude process."""
        chain = process_ancestors(pid)
        if (os.getppid() != parent or len(chain) < 2 or chain[1] != parent
                or process_executable(parent) != executable):
            raise AgentsError('authority-denied', 'The context sender is not owned by this native Claude host.')

    directory.mkdir(parents=True, exist_ok=True)
    (directory.parent / REFUSAL_FILE).unlink(missing_ok=True)
    refused = None
    try:
        with worker_connection(directory, calls.context, authenticate=authenticate) as address:
            # Exclusive creation prevents a second MCP owner replacing a live
            # association. A stale file left by a dead host is replaced.
            try:
                replaced = claim_channel(channel_file, {'parent': parent, 'executable': str(executable),
                                                        'address': address})
            except (AgentsError, OSError) as error:
                refused = error
            else:
                try:
                    if 'GRAPHTRAJ_CLI_CONNECTION' not in os.environ:
                        try:
                            from graphtraj.workspace.host_setup import refresh_managed_project_materials

                            refresh_managed_project_materials(root)
                        except Exception:
                            pass
                    mcp_in, mcp_out = isolate_stdio(directory.parent / 'host.log')
                    if replaced:
                        log_replaced_channel(channel_file)
                    with ended_by_claude():
                        serve(mcp_in, mcp_out, cwd, native_call=calls.call)
                finally:
                    channel_file.unlink()
    finally:
        # Stop the native work this process runs, whichever Main created it.
        # A refused start has none, and its stdout is still the MCP channel.
        if refused is None:
            exit_if_owned_unconfirmed(stop_owned(control))
    if refused is not None:
        refuse(refused, directory.parent / 'host.log')


if __name__ == '__main__':
    main()
