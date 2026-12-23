"""The quiet delay before a Main completion check (``main_finalize.quiet_seconds``).

With a positive delay, the Codex, Claude Code and Antigravity ``Stop`` hooks
never wait: a turn end that still needs a check records one pending check for
its Main Session and returns at once. A detached process started here then
waits until the Main has stayed quiet for the whole delay and runs that one
check::

    Stop -> pending check (due_at = now + quiet_seconds) -> Stop returns
         -> quiet for the whole delay? -> check under the Main's check lock
         -> actionable? -> deliver through the host's idle wakeup channel

Each Main Session has at most one pending check (``quiet.yml`` beside its
binding); a later Stop replaces it. It is dropped, without any checker, when
a new Main turn starts after its snapshot (user input, a delivered notice or
tool work), the user pauses Main, another Main Session takes control, the
Main's host process ends, or Codex reports ``SessionEnd``. Every outcome is
one line in ``quiet.jsonl`` beside the binding.

Only ``actionable`` wakes Main. Codex receives it as a host event on the
Main's own ``app-server`` thread; Claude Code and Antigravity receive it
through the Main notice queue their host pushes into the idle conversation.
A Main for which no live host process has registered its push (see
:func:`mark_idle_push`) is checked at the ``Stop`` itself instead.

``python -m graphtraj.execution.main_finalize_quiet <binding> <token>`` is the
detached process.
"""

from __future__ import annotations

import json
import os
from contextvars import ContextVar
import hashlib
from importlib import import_module
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid
from typing import Any

import yaml

from graphtraj import file_lock
from graphtraj.execution.runner_io import write_yaml_durably

QUIET_FILE   = 'quiet.yml'
QUIET_LOG    = 'quiet.jsonl'
# Per-Main-binding counter of consecutive identical pre-filter wakeups.
PREFILTER_WAKEUPS_FILE = 'prefilter-wakeups.json'
# At most 1 initial wakeup + 1 reminder wakeup while the pre-filter state is unchanged.
MAX_IDENTICAL_PREFILTER_WAKEUPS = 2
SUPPRESSED_REASON = 'Consecutive identical pre-filter wakeups reached limit without state change.'
# Seconds between the waiting process's looks at the Main and its pending check.
POLL_SECONDS = 1.0
# Hosts whose Stop hook defers its check; others check at the Stop.
RUNTIMES = frozenset({'codex', 'claude', 'antigravity'})
# Process names that only carry a hook command; the host is above them.
SHELLS = frozenset({'sh', 'bash', 'zsh', 'dash', 'fish', 'ksh', 'cmd', 'powershell', 'pwsh'})
# The notice alias and event an actionable delayed check is delivered as.
NOTICE_ALIAS = 'completion-check'

# Set while the waiting process runs its check: the Main's turn has already ended.
delayed_check: ContextVar[bool] = ContextVar('delayed_check', default=False)
# Set during wait_and_check so a pre-filter wakeup is counted only after host delivery succeeds.
pending_prefilter_fingerprint: ContextVar[list[str] | None] = ContextVar(
    'pending_prefilter_fingerprint', default=None,
)


def push_mark(runner: Path, runtime: str, session: str) -> Path:
    """Return the file a host touches while its idle push serves ``session``."""
    return runner / 'main-sessions' / 'idle-push' / f'{runtime}-{session}'


def mark_idle_push(runner: Path, runtime: str, session: str) -> None:
    """Record that this host process's idle push serves ``session``.

    The Claude Code host marks when its mod polls the notice push; the
    Antigravity host marks while its ``NoticePush`` holds ``agentapi``. The
    mark names this process, so it counts for as long as this process runs.
    """
    from graphtraj.execution.runner_process import process_executable

    path   = push_mark(runner, runtime, session)
    record = {'pid': os.getpid(), 'executable': str(process_executable(os.getpid()))}
    try:
        if path.is_file() and json.loads(path.read_text(encoding='utf-8')) == record:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record), encoding='utf-8')
    except (OSError, ValueError):
        pass  # Without the mark the next Stop checks at once.


def wakeup_available(binding: dict) -> bool:
    """Whether a delayed ``actionable`` result can wake this idle Main later.

    Codex Main always has its ``app-server`` thread. Claude Code and
    Antigravity need a host process that registered its idle push for this
    Session (:func:`mark_idle_push`) and still runs.
    """
    from graphtraj.workspace.runner_project import discover_runner_directory

    if binding['runtime'] == 'codex':
        return True
    path = push_mark(discover_runner_directory(Path(binding['cwd'])), binding['runtime'], binding['session'])
    try:
        host = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    return _host_alive(host)


def _finalize(runtime: str) -> Any:
    """Return the Runtime's completion check module."""
    return import_module(f'graphtraj.runtimes.{runtime}.finalize')


def _latest_worldline_event_id(root: Path) -> str | None:
    """Return the newest Project Worldline ``event_id``, or None when absent or unreadable."""
    from graphtraj.configuration.project_configuration import ProjectConfigurationError, load_project_configuration
    from graphtraj.graph.task_index import _last_event_id

    try:
        worldline = load_project_configuration(root).state / 'worldline'
        if not worldline.is_dir():
            return None
        descriptor = os.open(str(worldline / '.lock'), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            file_lock.flock(descriptor, file_lock.LOCK_SH)
            return _last_event_id(worldline)
        finally:
            file_lock.flock(descriptor, file_lock.LOCK_UN)
            os.close(descriptor)
    except (ProjectConfigurationError, OSError, ValueError, KeyError, TypeError):
        return None


def prefilter_fingerprint(binding: dict, context: dict, gated: dict) -> str:
    """Compute a deterministic fingerprint of the active pre-filter condition and progress watermarks.

    Includes pending owned direct-child requests, pending owned direct-child
    undecided submissions, the latest Project Worldline ``event_id``, and the
    Runtime's genuine user-input watermark (excluding GraphTraj's own pushed
    notices). Any change in these inputs produces a new fingerprint so real
    progress wakes Main with zero delay.
    """
    module       = _finalize(binding['runtime'])
    watermark_fn = getattr(module, 'user_input_watermark', None)
    user_mark    = watermark_fn(binding, context) if watermark_fn is not None else None
    event_id     = _latest_worldline_event_id(Path(binding['cwd']))

    if isinstance(gated.get('prefilter'), dict):
        prefilter = gated['prefilter']
        basis: dict[str, Any] = {
            'requests':              prefilter.get('requests', []),
            'undecided_submissions': prefilter.get('undecided_submissions', []),
            'worldline_event_id':    event_id,
            'user_input_watermark':  user_mark,
        }
    else:
        basis = {
            'output':               gated.get('output'),
            'worldline_event_id':   event_id,
            'user_input_watermark': user_mark,
        }

    encoded = json.dumps(basis, sort_keys=True, ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _read_prefilter_wakeups(directory: Path) -> dict | None:
    """Return the persisted pre-filter wakeup counter record, or None when absent or invalid."""
    try:
        document = json.loads((directory / PREFILTER_WAKEUPS_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if (isinstance(document, dict)
            and isinstance(document.get('fingerprint'), str)
            and type(document.get('count')) is int):
        return document
    return None


def clear_prefilter_wakeups(directory: Path) -> None:
    """Reset the persisted pre-filter wakeup counter when the condition clears or changes."""
    try:
        (directory / PREFILTER_WAKEUPS_FILE).unlink(missing_ok=True)
    except OSError:
        pass


def prefilter_suppressed(directory: Path, fingerprint: str) -> bool:
    """Whether ``fingerprint`` already reached :data:`MAX_IDENTICAL_PREFILTER_WAKEUPS`.

    A changed fingerprint clears the earlier counter immediately so new state
    starts from zero.
    """
    saved = _read_prefilter_wakeups(directory)
    if saved is None:
        return False
    if saved['fingerprint'] != fingerprint:
        clear_prefilter_wakeups(directory)
        return False
    return saved['count'] >= MAX_IDENTICAL_PREFILTER_WAKEUPS


def record_prefilter_wakeup(directory: Path, fingerprint: str) -> int:
    """Persist one delivered or emitted pre-filter wakeup for ``fingerprint`` and return its count."""
    saved = _read_prefilter_wakeups(directory)
    count = saved['count'] + 1 if (saved is not None and saved['fingerprint'] == fingerprint) else 1
    record = {'fingerprint': fingerprint, 'count': count, 'updated_at': time.time()}
    temporary = directory / f'.{PREFILTER_WAKEUPS_FILE}.{os.getpid()}-{threading.get_ident()}.tmp'
    try:
        temporary.write_text(json.dumps(record, sort_keys=True) + '\n', encoding='utf-8')
        os.replace(temporary, directory / PREFILTER_WAKEUPS_FILE)
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return count


def prefilter_decision(directory: Path, binding: dict, context: dict, gated: dict) -> dict | None:
    """Apply the identical pre-filter wakeup cap for an active ``_owned_request_result``.

    In a delayed check (:data:`pending_prefilter_fingerprint` set), records the
    fingerprint for :func:`wait_and_check` to count only after host delivery
    succeeds. In a synchronous Stop check, counts immediately before returning
    ``gated`` and logs suppression when the cap has been reached.
    """
    fingerprint = prefilter_fingerprint(binding, context, gated)
    deferred    = pending_prefilter_fingerprint.get()
    if prefilter_suppressed(directory, fingerprint):
        if deferred is None:
            _log(directory, {
                'outcome':     'suppressed',
                'reason':      SUPPRESSED_REASON,
                'fingerprint': fingerprint,
            })
        return None
    if deferred is not None:
        deferred.append(fingerprint)
    else:
        record_prefilter_wakeup(directory, fingerprint)
    return gated


def _settle_state(directory: Path, binding: dict, context: dict) -> tuple[str | None, str | None]:
    """Classify whether this turn end is already settled without running a checker.

    Returns ``('suppressed', fingerprint)`` when an active pre-filter condition
    already reached :data:`MAX_IDENTICAL_PREFILTER_WAKEUPS`, ``('reused', None)``
    when no pre-filter is active and a valid earlier completed/waiting result
    covers this boundary, or ``(None, None)`` when a check still needs to run.
    """
    import asyncio
    from graphtraj.runtimes.codex.finalize import _owned_request_result, previous_result

    gated = asyncio.run(_owned_request_result(binding))
    if gated:
        fingerprint = prefilter_fingerprint(binding, context, gated)
        if prefilter_suppressed(directory, fingerprint):
            return 'suppressed', fingerprint
        return None, None
    if gated is None:
        clear_prefilter_wakeups(directory)
    else:
        # Unreadable Runner or result evidence forbids reuse.
        return None, None
    boundary = _finalize(binding['runtime']).completion_boundary(binding, context)
    reused   = previous_result(directory, boundary)
    if reused is not None and reused['status'] in ('completed', 'waiting'):
        return 'reused', None
    return None, None


def settled(binding_file: Path, binding: dict, context: dict) -> bool:
    """Whether a still-valid completed or waiting result already covers this turn end.

    A direct child's pending request or undecided result outranks reuse, as in
    the check itself, so it leaves the turn end unsettled unless identical
    pre-filter wakeups have already reached :data:`MAX_IDENTICAL_PREFILTER_WAKEUPS`
    without any state change.
    """
    kind, fingerprint = _settle_state(binding_file.parent, binding, context)
    if kind == 'suppressed':
        _log(binding_file.parent, {
            'outcome':     'suppressed',
            'reason':      SUPPRESSED_REASON,
            'fingerprint': fingerprint,
        })
        return True
    return kind == 'reused'


def _host_process() -> dict | None:
    """Return the nearest ancestor that is not a shell: the host that ran this hook."""
    from graphtraj.execution.runner_process import process_ancestors, process_executable

    for pid in process_ancestors(os.getpid())[1:]:
        executable = process_executable(pid)
        if executable is None:
            return None
        if Path(executable).stem.lower() not in SHELLS:
            return {'pid': pid, 'executable': str(executable)}
    return None


def _host_alive(host: dict | None) -> bool:
    """Whether the recorded host process still runs.

    A host that could not be determined at the Stop counts as alive: its
    exit then cancels nothing, and the other conditions still apply.
    """
    from graphtraj.execution.runner_process import process_executable

    if host is None:
        return True
    executable = process_executable(host['pid'])
    return executable is not None and str(executable) == host['executable']


def _read(directory: Path) -> dict | None:
    """Return the pending check, or None."""
    try:
        return yaml.safe_load((directory / QUIET_FILE).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None


def _log(directory: Path, document: dict) -> None:
    """Append one outcome line; a failed write never changes the outcome."""
    try:
        with (directory / QUIET_LOG).open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'at': time.time(), 'pid': os.getpid(), **document},
                                    sort_keys=True, ensure_ascii=False) + '\n')
    except OSError:
        pass


def _take(directory: Path, token: str | None) -> dict | None:
    """Remove the pending check (only ``token``'s, unless None) and return it."""
    with (directory / 'quiet.lock').open('a+b') as lock:
        file_lock.flock(lock, file_lock.LOCK_EX)
        state = _read(directory)
        if state is None or (token is not None and state['token'] != token):
            return None
        (directory / QUIET_FILE).unlink()
        return state


def cancel(binding_file: Path, reason: str) -> None:
    """Drop this Main's pending check, if any, without running a checker."""
    state = _take(binding_file.parent, None)
    if state is not None:
        _log(binding_file.parent, {'token': state['token'], 'outcome': 'cancelled', 'reason': reason})


def arm(binding_file: Path, binding: dict, context: dict, seconds: float) -> str:
    """Record or replace this Main's one pending check and start its waiting process.

    Returns the pending check's token.
    """
    directory  = binding_file.parent
    token      = uuid.uuid4().hex
    transcript = context.get('transcript_path')
    try:
        offset = Path(transcript).stat().st_size if transcript else None
    except OSError:
        offset = None
    now = time.time()
    with (directory / 'quiet.lock').open('a+b') as lock:
        file_lock.flock(lock, file_lock.LOCK_EX)
        previous = _read(directory)
        write_yaml_durably(directory / QUIET_FILE, {
            'token': token, 'armed_at': now, 'due_at': now + seconds,
            # Kept verbatim: the check fingerprints its context.
            'context': json.dumps(context, sort_keys=True),
            'transcript_offset': offset, 'host': _host_process(),
        })
    if previous is not None:
        _log(directory, {'token': previous['token'], 'outcome': 'replaced', 'by': token})
    _log(directory, {'token': token, 'outcome': 'armed', 'due_at': now + seconds})
    spawn(binding_file, token, Path(binding['cwd']))
    return token


def spawn(binding_file: Path, token: str, cwd: Path) -> None:
    """Start the detached waiting process; it never holds the hook's output open."""
    log = binding_file.parent / 'quiet-worker.log'
    options: dict[str, Any] = (
        {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS}
        if os.name == 'nt' else {'start_new_session': True})
    with log.open('ab') as stream:
        subprocess.Popen([sys.executable, '-m', __name__, str(binding_file), token], cwd=cwd,
                         stdin=subprocess.DEVNULL, stdout=stream, stderr=stream, close_fds=True, **options)


def _stale_reason(binding_file: Path, state: dict) -> str | None:
    """Why a pending check no longer applies, or None while the Main stays quiet at its turn end."""
    from graphtraj.execution.main_continuity import current_main
    from graphtraj.workspace.runner_project import discover_runner_directory

    binding = yaml.safe_load(binding_file.read_text(encoding='utf-8'))
    if binding.get('user_pause', {}).get('paused') is True:
        return 'The user paused Main.'
    current = current_main(discover_runner_directory(Path(binding['cwd'])))
    if current is not None and (current['runtime'], current['session']) != (binding['runtime'], binding['session']):
        return 'Another Main Session continues the project.'
    if not _host_alive(state.get('host')):
        return "The Main's host process ended."
    if _finalize(binding['runtime']).moved_on(json.loads(state['context']), state.get('transcript_offset')):
        return 'A new Main turn started after the snapshot.'
    return None


def wait_and_check(binding_file: Path, token: str) -> dict:
    """Wait out the quiet delay, then run this pending check once; return its logged outcome.

    Waiting only reads local files. The check runs under the Main's check
    lock after the same conditions are confirmed again; only an
    ``actionable`` result is delivered, once more confirmed quiet first.
    """
    from graphtraj.execution.main_finalize import no_task_result, run_check
    from graphtraj.runtimes.codex.finalize import response
    from graphtraj.runtimes.runtime_adapter import select_runtime_adapter

    directory = binding_file.parent
    while True:
        state = _read(directory)
        if state is None or state['token'] != token:
            return {'token': token, 'outcome': 'replaced'}
        if (reason := _stale_reason(binding_file, state)) is not None:
            if _take(directory, token) is None:
                return {'token': token, 'outcome': 'replaced'}
            outcome = {'token': token, 'outcome': 'cancelled', 'reason': reason}
            _log(directory, outcome)
            return outcome
        remaining = state['due_at'] - time.time()
        if remaining <= 0:
            break
        time.sleep(min(POLL_SECONDS, remaining))

    with (directory / 'check.lock').open('a+b') as lock:
        file_lock.flock(lock, file_lock.LOCK_EX)
        state = _take(directory, token)
        if state is None:
            return {'token': token, 'outcome': 'replaced'}
        outcome: dict[str, Any] = {'token': token, 'outcome': 'cancelled'}
        if (reason := _stale_reason(binding_file, state)) is not None:
            outcome['reason'] = reason
            _log(directory, outcome)
            return outcome
        binding = yaml.safe_load(binding_file.read_text(encoding='utf-8'))
        context = json.loads(state['context'])
        if no_task_result(binding) is not None:
            outcome['reason'] = 'The project has no local Task.'
            _log(directory, outcome)
            return outcome
        kind, fingerprint = _settle_state(directory, binding, context)
        if kind == 'suppressed':
            outcome = {
                'token':       token,
                'outcome':     'suppressed',
                'reason':      SUPPRESSED_REASON,
                'fingerprint': fingerprint,
            }
            _log(directory, outcome)
            return outcome
        if kind == 'reused':
            outcome['reason'] = 'A valid earlier result covers this turn end.'
            _log(directory, outcome)
            return outcome
        adapter  = select_runtime_adapter(binding['runtime'])
        deferred: list[str] = []
        marker    = delayed_check.set(True)
        fp_marker = pending_prefilter_fingerprint.set(deferred)
        try:
            result = run_check(binding_file, binding, adapter, context)
        finally:
            pending_prefilter_fingerprint.reset(fp_marker)
            delayed_check.reset(marker)
        if result is None or result.get('outcome') == 'cancelled':
            outcome['reason'] = 'The check ended without a verdict.'
            _log(directory, outcome)
            return outcome
        outcome = {'token': token, 'outcome': 'checked', 'status': result['status'], 'delivered': False}
        if result['status'] == 'actionable':
            # The verdict wakes Main only while it still stays quiet at that turn end.
            if (reason := _stale_reason(binding_file, state)) is not None:
                outcome['reason'] = reason
            else:
                message = response(result, False)['reason']
                try:
                    adapter.send_host_event(binding['connection'], {
                        'source': 'graphtraj', 'alias': NOTICE_ALIAS, 'event': NOTICE_ALIAS,
                        'message': message, 'execution': token,
                    })
                    outcome['delivered'] = True
                    if deferred:
                        record_prefilter_wakeup(directory, deferred[-1])
                except Exception as error:  # noqa: BLE001 - kept visible in the outcome
                    outcome['error'] = f'{type(error).__name__}: {error}'
        else:
            shown = response(result, False)
            outcome['message'] = shown.get('systemMessage') or shown.get('stopReason')
        _log(directory, outcome)
        return outcome


def main() -> None:
    """Run one detached waiting process: ``<binding file> <token>``."""
    binding_file, token = Path(sys.argv[1]), sys.argv[2]
    try:
        wait_and_check(binding_file, token)
    except Exception as error:  # noqa: BLE001 - the process is detached; its record is the outcome
        _log(binding_file.parent, {'token': token, 'outcome': 'error', 'error': f'{type(error).__name__}: {error}'})
        raise


if __name__ == '__main__':
    # Run the imported module, not this __main__ copy: the Runtime check reads
    # that module's ``delayed_check``.
    from graphtraj.execution import main_finalize_quiet

    main_finalize_quiet.main()
