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
host's calls do. Reviewed changes prompt through the plugin's ``PreToolUse``
``force_ask`` confirmation dialog and verify their single-use snapshot when
``tools/call`` runs.

Notices queued for that conversation (``main_continuity``'s durable queue,
written by this process or by any Runner worker) are pushed into it while it
is idle with ``agentapi send-message`` (:func:`notice_push`); otherwise they
come with the next result as ``main_notices``.

Antigravity starts ``serve`` without ``agentapi`` or any ``ANTIGRAVITY_*``
variable, so the push waits until one of two processes Antigravity starts
with them hands them over through graftling's handshake
(``graftling.antigravity.AgentapiHandshake``), in memory only:

- the managed Sidecar ``sidecar --project <dir>``, which ``configuration
  --write`` enables in Antigravity's user configuration (``--gemini-config-dir``,
  default ``~/.gemini/config``; ``--no-sidecar`` leaves it alone) and
  ``uninstall`` removes;
- the served conversation itself: while the push has no ``agentapi``, the
  plugin's ``SessionStart`` and ``PreInvocation`` hooks ask it once to run the
  plugin's ``register_agentapi.py`` (or ``register-agentapi --project <dir>``)
  with ``run_command``.

The plugin's ``Stop`` handler is the Main completion check
(``graphtraj.runtimes.antigravity.stop_hook``), which then runs graftling's
own ``Stop`` handling, so the turn end still pokes the push. The check starts
its checker with the official ``agy acp`` (``finalize``); the host itself
runs no ``agentapi`` command other than ``send-message`` to the served
conversation and never starts Antigravity.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import inspect
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time
from typing import Any, Callable, Iterable, Iterator
import urllib.error
import urllib.request

import yaml

from graftling import AgentsError, AgentsResult, exit_if_owned_unconfirmed, stop_owned, worker_connection
from graftling.antigravity import (AgentapiEnvironment, AgentapiHandshake, AntigravityCalls, NoticePush,
                                   antigravity_plugin, default_gemini_config_dir, register_agentapi,
                                   registration_command, remove_registration_script, remove_sidecar, run_sidecar,
                                   sidecar_id, sidecar_material, verify_hook_caller)
from graftling.claude import (REFUSAL_FILE, claim_channel, kept_host_paths, log_replaced_channel,
                              require_free_channel, write_adoption)
from graphtraj.configuration.project_configuration import runner_directory
from graphtraj.execution.runner_models import RunnerError
from graphtraj.interfaces.gateway import read_arguments_file
from graphtraj.runtimes.antigravity import RUNTIME
from graphtraj.runtimes.antigravity.review import prepare_preapproval, proposal_snapshot
from graphtraj.runtimes.claude.host import ADDED_TOOLS, claim_main_notices, isolate_stdio, main_calls, refuse
from graphtraj.runtimes.claude.mcp import SERVER, serve as serve_mcp
from graphtraj.runtimes.runtime_adapter import recovery_review


# The plugin's name; with the server key graphtraj, Antigravity shows the tools
# as mcp_graphtraj_graphtraj_subagents and mcp_graphtraj_graphtraj_tasks.
PLUGIN      = 'graphtraj'
DESCRIPTION = 'GraphTraj Main host: the subagents and tasks tools of this project.'
# The host configuration, relative to the project; host.log and the channel stay beside it.
CONFIG      = Path('.graphtraj') / 'antigravity-host' / 'config.json'
CONFIG_KEYS = frozenset({'root', 'cwd', 'channel_file'})
HOST_MODULE = 'graphtraj.runtimes.antigravity.host'
# Seconds between looks at the served conversation's notice queue, and the
# longest one agentapi send-message may run (graftling's documented default).
WATCH_INTERVAL               = 0.5
PUSH_TIMEOUT                 = 30.0
CONVERSATION_SERVICE_TIMEOUT = 5.0
# Generous timeout for PreToolUse hook review pre-building on large Worldlines.
PRE_TOOL_USE_TIMEOUT = 60

# Standard POSIX package-manager binary directories appended when present on disk.
_POSIX_STANDARD_SYSTEM_BIN_DIRS = ('/opt/homebrew/bin', '/opt/homebrew/sbin', '/usr/local/bin')

# Active single-use preapproval bound to the currently executing tools/call.
_ACTIVE_REVIEW: ContextVar[dict | None] = ContextVar('antigravity_active_review', default=None)

# Live in-memory ConversationService lookups keyed by resolved project root while serve() runs.
_CONVERSATION_SERVICES: dict[Path, Callable[[], tuple[str, str] | None]] = {}
_CONVERSATION_SERVICES_LOCK = threading.Lock()


def _push_conversation_service(push: NoticePush | None) -> tuple[str, str] | None:
    """Return the live ``(ls_address, csrf_token)`` held in memory by ``push``, or ``None``."""
    if push is None:
        return None
    changed = getattr(push, 'changed', None)
    if changed is not None:
        with changed:
            agentapi = getattr(push, 'agentapi', None)
    else:
        agentapi = getattr(push, 'agentapi', None)
    if agentapi is None:
        return None
    return agentapi.conversation_service()


def active_conversation_service(root: Path | None = None) -> tuple[str, str] | None:
    """Return the live ``(ls_address, csrf_token)`` held by an active Antigravity host in this process.

    Bound only while :func:`serve` runs and cleared on exit. When ``root`` is
    supplied, returns the endpoint registered for that resolved project root;
    when ``None`` and exactly one host is active in this process, returns its
    endpoint. Never reads disk or environment variables.
    """
    with _CONVERSATION_SERVICES_LOCK:
        if root is not None:
            lookup = _CONVERSATION_SERVICES.get(Path(root).resolve())
        elif len(_CONVERSATION_SERVICES) == 1:
            lookup = next(iter(_CONVERSATION_SERVICES.values()))
        else:
            lookup = None
    if lookup is None:
        return None
    try:
        return lookup()
    except Exception:  # noqa: BLE001 - best-effort in-memory lookup
        return None


def archive_conversation(
    session_id: str,
    *,
    address: str,
    csrf_token: str,
    timeout: float = CONVERSATION_SERVICE_TIMEOUT,
) -> bool:
    """Hide ``session_id`` from Antigravity's default conversation list (``annotations.archived = true``).

    Sends a direct proxy-bypassed Connect HTTP POST to the local Antigravity
    ``ConversationService/UpdateConversation`` endpoint, best-effort, never
    logging or persisting ``csrf_token``.
    """
    if not session_id or not address or not csrf_token:
        return False
    url     = f'http://{address}/product.v1.ConversationService/UpdateConversation'
    data    = json.dumps({'conversationId': session_id, 'annotations': {'archived': True}}).encode('utf-8')
    request = urllib.request.Request(
        url,
        data=data,
        method='POST',
        headers={
            'Content-Type':             'application/json',
            'Connect-Protocol-Version': '1',
            'x-antigravity-csrf-token': csrf_token,
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            return 200 <= getattr(response, 'status', 200) < 300
    except (OSError, ValueError, urllib.error.URLError):
        return False


def cleanup_endpoint_kwargs(
    cleanup_fn: Callable[..., Any],
    endpoint: tuple[str, str] | None,
) -> dict[str, Any]:
    """Return compatible endpoint keyword arguments for ``graftling.cleanup_native_session``.

    Uses ``conversation_endpoint`` when supported (graftling 0.14.7+), else
    ``_conversation_endpoint`` (graftling 0.14.6), and returns ``{}`` when
    ``endpoint`` is ``None`` or the callable accepts neither parameter.
    """
    if endpoint is None:
        return {}
    try:
        parameters = inspect.signature(cleanup_fn).parameters
    except (TypeError, ValueError):
        return {}
    if 'conversation_endpoint' in parameters:
        return {'conversation_endpoint': endpoint}
    if '_conversation_endpoint' in parameters:
        return {'_conversation_endpoint': endpoint}
    if any(param.kind == inspect.Parameter.VAR_KEYWORD for param in parameters.values()):
        return {'conversation_endpoint': endpoint}
    return {}


def _main_excluded_sessions(runner: Path, served: str | None) -> set[str] | None:
    """Return every Main session ID to exclude from member auto-archiving, or ``None`` if unreadable.

    Fail-closed: if ``main-sessions``, ``continuity.jsonl``, or any Main
    ``session.yml`` is symlinked, unreadable, or malformed, returns ``None`` so
    the sweep skips archiving rather than risking a Main conversation.
    """
    excluded: set[str] = set()
    if isinstance(served, str) and served:
        excluded.add(served)

    main_root = runner / 'main-sessions'
    if main_root.is_symlink():
        return None
    if not main_root.exists():
        return excluded
    if not main_root.is_dir():
        return None

    continuity_path = main_root / 'continuity.jsonl'
    if continuity_path.is_symlink():
        return None
    if continuity_path.exists():
        if not continuity_path.is_file():
            return None
        try:
            lines = continuity_path.read_text(encoding='utf-8').splitlines()
            for line in lines:
                if not line.strip():
                    continue
                record = json.loads(line)
                if not isinstance(record, dict):
                    return None
                session_id = record.get('session')
                if isinstance(session_id, str) and session_id:
                    excluded.add(session_id)
        except (OSError, UnicodeError, ValueError):
            return None

    try:
        entries = sorted(main_root.iterdir())
    except OSError:
        return None
    for entry in entries:
        if entry.name in ('inbox', 'continuity.jsonl', 'continuity.lock'):
            continue
        if entry.is_symlink():
            return None
        if not entry.is_dir():
            continue
        session_file = entry / 'session.yml'
        if session_file.is_symlink():
            return None
        if not session_file.exists():
            continue
        if not session_file.is_file():
            return None
        try:
            record = yaml.safe_load(session_file.read_text(encoding='utf-8'))
        except (OSError, UnicodeError, yaml.YAMLError):
            return None
        if not isinstance(record, dict):
            return None
        session_id = record.get('session')
        if not isinstance(session_id, str) or not session_id:
            return None
        excluded.add(session_id)

    return excluded


def _read_yaml_mapping(path: Path) -> dict[str, Any] | None:
    """Read one non-symlink YAML file and return its mapping, or ``None`` if unreadable."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        loaded = yaml.safe_load(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, yaml.YAMLError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _archive_runner_members(
    runner: Path,
    push: NoticePush,
    served: str | None,
    archived_state: dict[str, tuple[tuple[str, str], bytes | None]],
) -> None:
    """Best-effort archive Antigravity Runner member sessions on discovery and turn completion.

    Scans ``<runner>/sessions/*/session.yml`` whenever ``push`` holds a live
    in-memory ConversationService endpoint, strictly excluding ``served``, all
    Main sessions in ``main-sessions/*/session.yml`` and ``continuity.jsonl``,
    and any ``purpose == 'main'`` record. Fails closed if Main records cannot
    be read.
    """
    endpoint = _push_conversation_service(push)
    if endpoint is None:
        return

    sessions_root = runner / 'sessions'
    if sessions_root.is_symlink() or not sessions_root.is_dir():
        return

    excluded = _main_excluded_sessions(runner, served)
    if excluded is None:
        return

    try:
        entries = sorted(sessions_root.iterdir())
    except OSError:
        return

    for entry in entries:
        if entry.is_symlink() or not entry.is_dir():
            continue
        session_doc = _read_yaml_mapping(entry / 'session.yml')
        if session_doc is None:
            continue
        if session_doc.get('purpose') == 'main':
            continue
        retirement = session_doc.get('retirement')
        retired_map = retirement.get('mapping') if isinstance(retirement, dict) else None
        if isinstance(retired_map, dict) and retired_map.get('purpose') == 'main':
            continue

        # Fail closed per member directory if mapping.yml is symlinked/unreadable or marks purpose=main.
        mapping_file = entry / 'mapping.yml'
        if os.path.lexists(str(mapping_file)):
            mapping_doc = _read_yaml_mapping(mapping_file)
            if mapping_doc is None or mapping_doc.get('purpose') == 'main':
                continue

        if session_doc.get('runtime') != RUNTIME:
            continue
        session_id = session_doc.get('session')
        if not isinstance(session_id, str) or not session_id or session_id in excluded:
            continue

        exec_file = entry / 'execution.yml'
        exec_sig: bytes | None = None
        if exec_file.is_file() and not exec_file.is_symlink():
            try:
                exec_sig = hashlib.sha256(exec_file.read_bytes()).digest()
            except OSError:
                exec_sig = None

        previous = archived_state.get(session_id)
        if previous is None or previous[0] != endpoint:
            archive_conversation(session_id, address=endpoint[0], csrf_token=endpoint[1])
            archived_state[session_id] = (endpoint, exec_sig)
        elif exec_sig is None:
            if previous[1] is not None:
                archived_state[session_id] = (endpoint, None)
        elif exec_sig != previous[1]:
            archive_conversation(session_id, address=endpoint[0], csrf_token=endpoint[1])
            archived_state[session_id] = (endpoint, exec_sig)


def _standard_posix_bin_dirs() -> tuple[str, ...]:
    """Return standard POSIX user and package-manager binary directories in search order."""
    directories: list[str] = []
    try:
        directories.append(str(Path.home() / '.local' / 'bin'))
    except RuntimeError:
        pass
    directories.extend(_POSIX_STANDARD_SYSTEM_BIN_DIRS)
    return tuple(directories)


def normalize_posix_path(current: str | None = None) -> str:
    """Return an idempotent, deduplicated POSIX ``PATH`` with existing standard bin dirs appended.

    Existing non-empty entries keep their order and precedence. Standard POSIX
    directories (``~/.local/bin``, ``/opt/homebrew/bin``, ``/opt/homebrew/sbin``
    and ``/usr/local/bin``) are appended in order only when they exist on disk
    and are not already present. Non-POSIX platforms return ``current`` (or
    ``os.environ.get('PATH', '')``) unchanged without injecting POSIX paths.
    """
    raw = os.environ.get('PATH', '') if current is None else current
    if os.name != 'posix':
        return raw

    entries: list[str] = []
    seen:    set[str]  = set()
    for entry in raw.split(os.pathsep):
        if not entry:
            continue
        key = os.path.normpath(entry)
        if key not in seen:
            seen.add(key)
            entries.append(entry)

    for directory in _standard_posix_bin_dirs():
        key = os.path.normpath(directory)
        if key not in seen and Path(directory).is_dir():
            seen.add(key)
            entries.append(directory)

    return os.pathsep.join(entries)


def plugin_directory(project: Path) -> Path:
    """``<project>/.agents/plugins/graphtraj``, the project resolved."""
    return Path(project).resolve() / '.agents' / 'plugins' / PLUGIN


def host_command(operation: str, project: Path) -> list[str]:
    """``<this Python> -P -m graphtraj.runtimes.antigravity.host <operation> --project <resolved project>``."""
    return [sys.executable, '-P', '-m', HOST_MODULE, operation, '--project', str(Path(project).resolve())]


def graftling_hook_argv(config: Path) -> list[str]:
    """graftling's hook command for this plugin, without the event name.

    ``SessionStart``, ``PreInvocation``, ``PreToolUse`` and ``PostToolUse`` run
    it directly; the ``Stop`` handler (``stop_hook``) runs it after the
    completion check.
    """
    tools = [item for tool in ('subagents', *ADDED_TOOLS) for item in ('--tool', tool)]
    return [sys.executable, '-P', '-m', 'graftling.antigravity.hook', '--config', str(config),
            '--plugin', PLUGIN, '--server', SERVER['name'], *tools]


def configuration_material(
    project: Path,
    *,
    gemini_config_dir: Path | None = None,
    sidecar: bool = True,
) -> dict[str, object]:
    """Return the host configuration, the plugin's files and the managed Sidecar's, keyed by absolute path.

    Nothing is written here. A re-run keeps the ``root`` and ``channel_file``
    an existing host configuration declares (``kept_host_paths``), and
    ``write_adoption`` keeps its other keys, such as the optional ``checker``.
    The plugin holds ``plugin.json``, ``mcp_config.json``, ``hooks.json``
    (graftling's hook command for every event but ``Stop``, which runs the
    completion check, ``finalize.stop_handler``) and, on POSIX, graftling's
    stdlib-only ``register_agentapi.py``.

    Parameters
    ----------
    project
        The Harness Project Root; resolved.
    gemini_config_dir
        Antigravity's user configuration directory; ``~/.gemini/config`` when
        ``None``, read now.
    sidecar
        Whether to add the managed Sidecar (not on Windows, which has no
        handshake): ``sidecars/graphtraj-<16 hex>/sidecar.json`` running
        ``sidecar --project <project>`` and its ``config.json`` enabled entry,
        merged by ``write_adoption`` so other keys and Sidecars stay.

    Raises
    ------
    ValueError
        An existing host configuration, or Antigravity's ``config.json`` or its
        ``sidecars``, does not parse or hold an object.
    """
    from graphtraj.runtimes.antigravity.finalize import stop_handler

    project = Path(project).resolve()
    config  = project / CONFIG
    kept    = kept_host_paths(config, project, {'root': str(project),
                                                'channel_file': str(config.parent / 'live' / 'channel.json')})

    # -P: the project and the plugin directory (the hook's cwd), which a model
    # can write, never come first on sys.path.
    server: dict[str, object] = {
        'command': sys.executable,
        'args':    ['-P', '-m', HOST_MODULE, 'serve', '--config', str(config)],
        'cwd':     str(project),
    }
    if os.name == 'posix':
        normalized_path = normalize_posix_path()
        if normalized_path:
            server['env'] = {'PATH': normalized_path}
    material = {
        str(config): {'root': kept['root'], 'cwd': str(project), 'channel_file': kept['channel_file']},
        **antigravity_plugin(plugin_directory(project), PLUGIN, DESCRIPTION, server, graftling_hook_argv(config),
                             server=SERVER['name'], tools=ADDED_TOOLS),
    }
    # The completion check runs at Stop and then hands the event to graftling's handler, which pokes the push.
    hooks = material[str(plugin_directory(project) / 'hooks.json')][PLUGIN]
    for group in hooks['PreToolUse']:
        for handler in group['hooks']:
            handler['timeout'] = PRE_TOOL_USE_TIMEOUT
    hooks['Stop'] = [stop_handler(config)]

    if sidecar and os.name != 'nt':
        material.update(sidecar_material(gemini_config_dir or default_gemini_config_dir(),
                                         sidecar_id(PLUGIN, project), host_command('sidecar', project),
                                         f'GraphTraj Main host: hands agentapi to the host of {project}'))
    return material


def guided_command(project: Path) -> list[str]:
    """The command the hooks guide the served conversation to run once.

    The plugin's ``register_agentapi.py`` under ``/usr/bin/python3`` when it
    can (``registration_command``), which the standard sandbox runs;
    ``register-agentapi --project <project>`` when the plugin has no such
    script (written before it existed).
    """
    # [<interpreter>, '-I', <plugin>/register_agentapi.py, '--config', <config>]
    guided = registration_command(plugin_directory(project), Path(project).resolve() / CONFIG)
    if Path(guided[2]).is_file():
        return guided
    return host_command('register-agentapi', project)


class ReviewingAntigravityCalls(AntigravityCalls):
    """Associate Antigravity Main calls and bind single-use ``PreToolUse`` ``force_ask`` approvals.

    During ``prepare`` (``PreToolUse``), reviewed Main operations pre-build
    their proposal without side effects and return ``decision: 'force_ask'``
    with the localized review text, attaching a single-use preapproval snapshot
    to that exact ``prepared`` association. Unconsumed preapproved associations
    are discarded on ``end``, ``stop`` or ``start`` and never moved to
    ``queued``. When ``tools/call`` runs, :meth:`review` verifies single-use
    consumption, unchanged ``arguments_file`` contents and unchanged proposal
    state (fail-closed).
    """

    def __init__(
        self,
        root: Path,
        make_call: Callable[[str, Path], Callable],
        cwd: Path,
        tools: Iterable[str] = (),
        plugin: str = PLUGIN,
    ) -> None:
        """Bind the project root, wrapped Main call factory, workspace and plugin."""
        self.root = Path(root).resolve()

        def wrapped_make_call(session: str, current: Path) -> Callable[[str, dict], AgentsResult]:
            inner = make_call(session, current)

            def run(tool: str, request: dict) -> AgentsResult:
                preapproval = self._claim_preapproval(session, tool, request)
                # Read arguments_file once here so TOCTOU verification and execution see identical arguments.
                resolved    = read_arguments_file(request, current)
                if preapproval is not None and resolved != preapproval['resolved_request']:
                    preapproval['consumed'] = True
                    raise RunnerError(
                        'native-approval-stale',
                        'The request arguments changed after the Antigravity confirmation dialog; '
                        'nothing was written. Repeat the call to confirm the current change.',
                    )
                token = _ACTIVE_REVIEW.set(preapproval)
                try:
                    with recovery_review(self.review):
                        return inner(tool, resolved)
                finally:
                    _ACTIVE_REVIEW.reset(token)

            return run

        super().__init__(wrapped_make_call, cwd, tools=tools, plugin=plugin)

    def _claim_preapproval(self, session: str, tool: str, request: dict) -> dict | None:
        """Pop the single-use preapproval attached to the currently running association, if any."""
        with self.lock:
            for item in self.running:
                if (item['session'] == session and item['tool'] == tool
                        and item['request'] == request and 'preapproval' in item):
                    return item.pop('preapproval')
        return None

    def context(self, document: dict) -> dict:
        """Serve authenticated hook operations, adding ``force_ask`` review pre-build on ``prepare``."""
        if not isinstance(document, dict) or document.get('operation') != 'prepare':
            return super().context(document)
        reply   = super().context(dict(document))
        tool    = document['tool']
        session = document['session']
        request = document['request']
        with self.lock:
            matches = [item for item in self.prepared
                       if item['tool'] == tool and item['session'] == session and item['request'] == request]
            if not matches:
                return reply
            # Replace with a distinct entry object so an overlapping earlier prepare
            # for the same (tool, session, request) cannot attach to this newer entry.
            entry = {key: value for key, value in matches[-1].items() if key != 'preapproval'}
            self.prepared = [
                item for item in self.prepared
                if not (item['tool'] == tool and item['session'] == session and item['request'] == request)
            ]
            self.prepared.append(entry)
        preapproval = prepare_preapproval(self.root, self.cwd, session, tool, request)
        if preapproval is None:
            return reply
        with self.lock:
            if not any(item is entry for item in self.prepared):
                return reply
            entry['preapproval'] = {
                'resolved_request': preapproval['resolved_request'],
                'proposal':         preapproval['proposal'],
                'consumed':         False,
            }
        return {**reply, 'decision': 'force_ask', 'reason': preapproval['reason']}

    def end(self, document: dict) -> dict:
        """Discard any unconsumed preapproved association directly; never move it to ``queued``."""
        if set(document) == {'operation'}:
            self.prepared = [item for item in self.prepared if 'preapproval' not in item]
        elif set(document) == {'operation', 'tool', 'session', 'request'}:
            self.prepared = [
                item for item in self.prepared
                if not ('preapproval' in item and item['tool'] == document['tool']
                        and item['session'] == document['session'] and item['request'] == document['request'])
            ]
        return super().end(document)

    def review(self, proposal: dict, feature: object = None) -> dict:
        """Fail-closed single-use reviewer bound to the active Antigravity ``tools/call``."""
        preapproval = _ACTIVE_REVIEW.get()
        if preapproval is None or preapproval.get('consumed'):
            raise RunnerError(
                'native-approval-unavailable',
                'This change has no active single-use Antigravity PreToolUse approval; nothing was written. '
                'Repeat the call to trigger a fresh confirmation dialog.',
            )
        preapproval['consumed'] = True
        if proposal_snapshot(proposal) != preapproval['proposal']:
            raise RunnerError(
                'native-approval-stale',
                'The target state changed after the Antigravity confirmation dialog; nothing was written. '
                'Repeat the call to confirm the current change.',
            )
        return {'decision': 'accept'}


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
    return ReviewingAntigravityCalls(root, main_calls(root, backend, archive, RUNTIME), cwd,
                                     tools=ADDED_TOOLS, plugin=PLUGIN)


def notice_push(
    calls: AntigravityCalls,
    runner: Path,
    agentapi: AgentapiEnvironment | None,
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
        The ``ANTIGRAVITY_*`` variables and ``PATH`` kept at the host's start,
        or ``None`` until a Sidecar or the handshake registers them on
        ``calls.push`` (``NoticePush.register``), which pushes what is pending
        at once; only the ``agentapi`` process gets them.
    interval, timeout
        Seconds between looks at the queue, and for one ``send-message``.

    Returns
    -------
    Callable
        ``stop()``: no push starts after it, so no ``agentapi`` runs; a look at
        the queue or an attempt already running finishes on its own.
    """
    from graphtraj.execution.main_continuity import inbox_path, pending_notices, requeue_notices
    from graphtraj.execution.main_finalize_quiet import mark_idle_push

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
        """Poke the push on new Main notices and archive Antigravity Runner member sessions."""
        seen = None
        archived_members: dict[str, tuple[tuple[str, str], bytes | None]] = {}
        while not stopped.wait(interval):
            try:
                _archive_runner_members(runner, push, calls.served, archived_members)
            except Exception:  # noqa: BLE001 - best-effort member archiving never stops notice watching
                pass
            session = calls.served
            if session is None:
                continue
            if push.ready():
                # A delayed completion check can wake this conversation only through the push.
                mark_idle_push(runner, RUNTIME, session)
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
    """Return the configured ``root``, ``cwd`` and ``channel_file``; raise ``ValueError`` naming the file.

    The optional ``checker`` key is the completion checker's own (``finalize.checker_override``).
    """
    try:
        document = json.loads(config.read_text(encoding='utf-8'))
        if not isinstance(document, dict) or set(document) - {'checker'} != CONFIG_KEYS:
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
    beside the configuration. While it serves, on POSIX, it keeps graftling's
    agentapi handshake beside its channel file, and its hooks guide the served
    conversation to :func:`guided_command` while the push has no ``agentapi``.
    On input end, SIGINT or SIGTERM the host removes the handshake, stops its
    notice push, then the work this process runs (``stop_owned``), before it
    exits.
    """
    from graphtraj.interfaces.agents import GraphTrajAgents, configured_archive

    # Kept for the notice push's agentapi process only, before the variables leave this environment.
    # Real agy starts this server with none: then the push waits for a Sidecar or the handshake.
    antigravity = [name for name in os.environ if name.upper().startswith('ANTIGRAVITY_')]
    agentapi    = AgentapiEnvironment(os.environ) if antigravity else None
    # Antigravity's own variables stay with Antigravity: nothing this host starts inherits one.
    for name in antigravity:
        del os.environ[name]
    if os.name == 'posix':
        normalized_path = normalize_posix_path(os.environ.get('PATH'))
        if normalized_path:
            os.environ['PATH'] = normalized_path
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
    calls         = main_host_calls(root, cwd, agents, archive)
    stop_push     = notice_push(calls, runner_directory(root), agentapi)
    resolved_root = root.resolve()

    def live_conversation_service() -> tuple[str, str] | None:
        """Read the host's live in-memory ConversationService endpoint from ``calls.push``."""
        return _push_conversation_service(getattr(calls, 'push', None))

    driver = getattr(agents, 'driver', None)
    if driver is not None and hasattr(driver, 'antigravity'):
        driver.antigravity.conversation_service = live_conversation_service
    with _CONVERSATION_SERVICES_LOCK:
        _CONVERSATION_SERVICES[resolved_root] = live_conversation_service

    if os.name != 'nt':
        calls.register_command = guided_command(cwd)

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
                handshake = None
                try:
                    mcp_in, mcp_out = isolate_stdio(log)
                    if replaced:
                        log_replaced_channel(channel_file)
                    handshake = start_handshake(channel_file, calls.push, address, parent, started, (cwd, root))
                    with ended_by_antigravity():
                        serve_mcp(mcp_in, mcp_out, cwd, native_call=calls.call, reviewer=calls.review)
                finally:
                    if handshake is not None:
                        handshake.close()
                    channel_file.unlink(missing_ok=True)
    finally:
        with _CONVERSATION_SERVICES_LOCK:
            if _CONVERSATION_SERVICES.get(resolved_root) is live_conversation_service:
                _CONVERSATION_SERVICES.pop(resolved_root, None)
        if driver is not None and getattr(driver, '_antigravity', None) is not None:
            driver.antigravity.conversation_service = None
        # Stopping: no agentapi starts from here on, not for the ends of the children stopped below.
        stop_push()
        # A refused start has nothing to stop, and its stdout is still the MCP channel.
        if refused is None:
            exit_if_owned_unconfirmed(stop_owned(agents.control))
    if refused is not None:
        refuse(busy(refused, channel_file), log)


def start_handshake(
    channel_file: Path,
    push: NoticePush,
    address: str,
    parent: int,
    started: float,
    untrusted: tuple[Path, ...],
) -> AgentapiHandshake | None:
    """Start graftling's agentapi handshake beside ``channel_file``; ``None`` on Windows or when it cannot start.

    ``untrusted`` names the directories a sandboxed process may write (the
    project and ``root``); an ``agentapi`` there is refused. A failure is one
    ``host.log`` line: the host serves on, and its notices come by ``wait``,
    ``status`` and ``main_notices``.
    """
    if os.name == 'nt':
        return None
    try:
        return AgentapiHandshake(channel_file, push, address=address, parent=parent, started=started,
                                 untrusted=untrusted)
    except OSError as error:
        print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'subagents-notice agentapi handshake not started: '
              f'{type(error).__name__}: {error}', file=sys.stderr, flush=True)
        return None


def register_main(channel_file: Path) -> int:
    """``register-agentapi``: hand this shell's agentapi to the live host; print the outcome, never a value.

    graftling's ``register_agentapi`` raises every failure as an ``AgentsError``.
    """
    try:
        taken = register_agentapi(channel_file)
    except AgentsError as error:
        print(f'register-agentapi failed: {error.code}: {error.message}', file=sys.stderr)
        return 1
    print('register-agentapi: the GraphTraj host took agentapi; it pushes notices into the served conversation now.'
          if taken else 'register-agentapi: the GraphTraj host already holds agentapi.')
    return 0


def sidecar_main(channel_file: Path) -> int:
    """``sidecar``: register agentapi with each new live host until a stop signal or the parent's end."""
    stop = threading.Event()
    for name in ('SIGTERM', 'SIGINT', 'SIGHUP'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: stop.set())
    return run_sidecar(channel_file, stop=stop)


def main() -> None:
    """``configuration``, ``uninstall``, ``register-agentapi``, ``sidecar`` (each ``--project <dir>``) or ``serve --config <file>``."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('operation', choices=['configuration', 'serve', 'uninstall', 'register-agentapi', 'sidecar'])
    parser.add_argument('--project', type=Path, help='Harness Project Root.')
    parser.add_argument('--config', type=Path, help='The host configuration serve reads.')
    parser.add_argument('--write', action='store_true', help='Write the configuration material.')
    parser.add_argument('--gemini-config-dir', type=Path,
                        help="Antigravity's user configuration directory (default ~/.gemini/config).")
    parser.add_argument('--no-sidecar', action='store_true',
                        help="Leave Antigravity's user configuration alone: no managed Sidecar.")
    options = parser.parse_args()
    if options.operation == 'serve':
        if options.config is None:
            parser.error('serve requires --config')
        serve(options.config)
        return
    if options.project is None:
        parser.error(f'{options.operation} requires --project')
    project = options.project.resolve()

    if options.operation == 'configuration':
        try:
            material = configuration_material(project, gemini_config_dir=options.gemini_config_dir,
                                              sidecar=not options.no_sidecar)
            if options.write:
                write_adoption(material)
        except ValueError as error:
            sys.exit(f'configuration: {error}')
        print(json.dumps(sorted(material) if options.write else material, indent=2, ensure_ascii=False))
        return

    if options.operation == 'uninstall':
        # The managed Sidecar and the plugin's registration script; the plugin and host files stay.
        try:
            removed = ([] if options.no_sidecar else
                       remove_sidecar(options.gemini_config_dir or default_gemini_config_dir(),
                                      sidecar_id(PLUGIN, project)))
        except ValueError as error:
            sys.exit(f'uninstall: {error}')
        removed += remove_registration_script(plugin_directory(project))
        print(json.dumps(removed, indent=2, ensure_ascii=False))
        return

    try:
        _, _, channel_file = read_configuration(project / CONFIG)
    except ValueError as error:
        sys.exit(f'{options.operation} failed: {error}')
    raise SystemExit(register_main(channel_file) if options.operation == 'register-agentapi'
                     else sidecar_main(channel_file))


if __name__ == '__main__':
    main()
