"""Codex Stop carrier and native context fork for one bound Main."""

from __future__ import annotations

import asyncio
import hashlib
from contextlib import ExitStack
import json
import os
import re
import shlex
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from graftling import DECISION_METHOD
from graphtraj.runtimes.codex.app_server import CodexAppServer, CodexServerRequest
from graphtraj.runtimes.runtime_adapter import CheckUsage, RuntimeAdapterError
from graphtraj.workspace.runner_project import runtime_executable
from graphtraj.runtimes.codex.session_entry import session_source, event_record
from graphtraj.runtimes.codex.usage import CodexCheckUsage

# Above the checker wait (540 s), below the default 600 s hook deadline.
CHECK_WAIT_SECONDS = 570


def control_socket(codex_home: str) -> str:
    """Return the daemon control socket as its resolved target.

    The published socket may be a symlink; the proxy connects to its target.
    """
    return os.path.realpath(Path(codex_home) / 'app-server-control' / 'app-server-control.sock')


def end_stale_check(binding: dict, child: str) -> dict | None:
    """Interrupt a stale checker's in-progress turn; return facts only if confirmed.

    Returns None when nothing was running or no confirmation arrived; failures raise.
    """
    async def run() -> dict | None:
        async with proxy(binding['connection']) as client:
            active = [turn for turn, status in await client.turn_states(child) if status == 'inProgress']
            if not active:
                return None
            requested_at = time.time()
            await client.interrupt_turn(child, active[0])
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if dict(await client.turn_states(child)).get(active[0]) == 'interrupted':
                    return {'interrupted_turn': active[0], 'requested_at': requested_at,
                            'confirmed_at': time.time()}
                await asyncio.sleep(0.1)
            return None

    return asyncio.run(run())  # Read or interrupt failures reach the caller's record.


def proxy(
    connection: dict,
    on_request: Callable[[CodexServerRequest], Awaitable[dict]] | None = None,
) -> CodexAppServer:
    """Connect to the already owning daemon; never start a replacement service."""
    if any(not isinstance(connection.get(k), str) or not connection[k]
           for k in ('session', 'codex_home')):
        raise ValueError('Invalid owning Codex connection.')
    from graphtraj.runtimes.codex.local_websocket import configured_connection
    websocket = configured_connection(Path.cwd(), connection['codex_home'])
    return CodexAppServer(
        cwd=Path.cwd(),
        local_websocket=websocket,
        command=(str(runtime_executable('codex')), 'app-server', 'proxy',
                 '--sock', control_socket(connection['codex_home'])),
        environment={'CODEX_HOME': connection['codex_home']}, experimental_api=True,
        on_request=on_request,
        request_handler_timeout=None,
    )


def verify_main(connection: dict) -> str:
    """Check native root metadata for the Session captured by the caller boundary."""
    async def read() -> str:
        """Read metadata through the existing host, without reading conversation turns."""
        async with proxy(connection) as client:
            thread = await client.read_thread(connection['session'])
            if session_source(thread) != 'main':
                raise RuntimeAdapterError('authority-denied', 'A child or unknown native source cannot bind Main Stop.')
            hook_session = thread.get('sessionId')
            if not isinstance(hook_session, str) or not hook_session:
                raise ValueError('The native hook Session identity is unavailable.')
            if 'hook_session' in connection and connection['hook_session'] != hook_session:
                raise ValueError('Codex lifecycle event belongs to a different native Session.')
            connection['hook_session'] = hook_session
            return thread['id']
    return asyncio.run(read())


def hook(path: Path, binding: dict) -> dict:
    """Return Session-scoped adoption material without installing or trusting it."""
    command = shlex.join([
        sys.executable, '-m', 'graphtraj.runtimes.codex.stop_hook',
    ])
    messages = {
        'SessionStart': 'GraphTraj: associating Main session',
        'Stop': 'GraphTraj: checking task completion',
        'SessionEnd': 'GraphTraj: retaining Main session',
    }
    return {'hooks': {
        event: [{'hooks': [{'type': 'command', 'command': command, 'statusMessage': message}]}]
        for event, message in messages.items()
    }}


def event_context(binding: dict, event: dict) -> dict | None:
    """Confirm Main's exact native turn, ignoring other lifecycle events."""
    if event.get('hook_event_name') != 'Stop' or event.get('session_id') != binding['connection']['hook_session']:
        return None
    if not isinstance(event.get('turn_id'), str) or not event['turn_id']:
        raise ValueError('Stop did not identify its native turn.')
    if type(event.get('stop_hook_active')) is not bool:
        raise ValueError('Stop did not identify continuation state.')
    if not isinstance(event.get('model'), str) or not event['model']:
        raise ValueError('Stop did not identify its actual native model.')

    async def belongs_to_main() -> bool:
        """A fork shares session_id; the exact native Main turn owns this Stop."""
        async with proxy(binding['connection']) as client:
            return await client.is_current_turn(binding['session'], event['turn_id'])

    if not asyncio.run(belongs_to_main()):
        return None
    context = {'turn': event['turn_id'], 'continued': event['stop_hook_active'],
               'model': event['model']}
    if event.get('transcript_path'):
        metadata, settings = event_record(event)
        if metadata['id'] != binding['session'] or session_source(metadata) != 'main':
            raise ValueError('The Stop transcript does not belong to the bound Main.')
        if settings.get('model') != event['model']:
            raise ValueError('The Stop model conflicts with its native turn settings.')
        context['settings'] = settings
        context['transcript_path'] = event['transcript_path']
    return context


def response(result: dict | None, continued: bool) -> dict:
    """Return one layered Stop message; repeated checker errors cannot self-continue forever.

    The message keeps an English title with its status token, the checker's own
    conclusion and reason, related Tasks, and this check's compact usage on
    separate lines without blank separators. A mechanical failure that never
    reached a checker conclusion falls back to fixed English, since the checker
    language is unknown; all four statuses still produce exactly one message.
    A normally cancelled execution has no task verdict and emits no chat entry.
    """
    if result is None:
        return {}
    if result.get('outcome') == 'cancelled':
        return {}
    status = result['status']
    conclusions = {
        'completed': 'Main may end this turn: the task is complete.',
        'waiting': 'Main may end this turn: the task is still pending.',
        'actionable': 'Main must continue this turn.',
        'error': 'Unable to determine whether Main may end this turn: check failure.',
    }
    conclusion = str(result.get('conclusion') or conclusions[status]).strip()
    lines = [f'Completion Check · {status}',
             f'Conclusion · {conclusion}',
             f'Reason · {result["reason"].strip()}']
    if result['nodes']:
        lines.append('Related · ' + ', '.join(dict.fromkeys(result['nodes'])))
    if result.get('usage_summary'):
        lines.append('Reviewer Usage · This Check · ' + result['usage_summary'])
    message = '\n'.join(lines)
    # Codex renders each of these fields as a separate hook entry. The block
    # reason is already both visible feedback and the same Main's continuation.
    if status in ('completed', 'waiting'):
        return {'systemMessage': message}
    if status == 'actionable':
        return {'decision': 'block', 'reason': message}
    return {'continue': False, 'stopReason': message}


def _pending_request(mapping: dict, request: dict) -> str:
    """Name one pending request of Main's child so Main can act on it.

    An ``ask_parent`` request has no native ID and is addressed by its token.
    It stays pending until answered, so a child's timed-out question still counts.
    """
    if request.get('method') == DECISION_METHOD:
        return (f"{mapping['alias']} asks Main to answer {DECISION_METHOD} request {request.get('request_token')}: "
                'read it with requests and answer once with reply. It stays pending until answered, '
                'even after the asking call timed out')
    return f"{mapping['alias']} awaits {request.get('method')} request {request.get('request_id')}"


# Graftling notice title line (with optional Codex blockquote prefix).
_NOTICE_TITLE = re.compile(r'^(?:>\s*)?\[Graftling notice from .+\]$')


def _request_key(mapping: dict, request: dict) -> list[str]:
    """Return a deterministic sortable key for one pending direct-child request."""
    method   = str(request.get('method') or '')
    primary  = 'request_token' if method == DECISION_METHOD else 'request_id'
    fallback = 'request_id' if primary == 'request_token' else 'request_token'
    identity = request.get(primary)
    if identity is None:
        identity = request.get(fallback)
    return [str(mapping.get('alias') or ''), method, '' if identity is None else str(identity)]


def _sorted_submission_keys(undecided: list[tuple[dict, dict]]) -> list[list[Any]]:
    """Return deterministic sortable keys for pending undecided submissions."""
    items = [
        [
            str(mapping.get('alias') or ''),
            str(submission.get('task_id') or mapping.get('task_id') or ''),
            submission.get('team_ordinal') if submission.get('team_ordinal') is not None
            else mapping.get('team_generation'),
            submission.get('round'),
            str(submission.get('event_id') or ''),
            str(submission.get('candidate') or ''),
        ]
        for mapping, submission in undecided
    ]
    return sorted(items, key=lambda item: tuple('' if value is None else str(value) for value in item))


async def _owned_request_result(binding: dict) -> dict | None:
    """Return an actionable result when Main's own direct child awaits Main.

    A pending native or ``ask_parent`` request needs Main's reply, and a latest-Round result of
    Main's own root Session needs Main's decision, so no checker is needed.
    Unreadable Runner or result evidence is not proof of neither; the full
    check decides. An empty mapping marks this unreadable case and forbids reuse.
    """
    from graphtraj.execution.runner_control import owned_root_requests, owned_root_undecided_results
    from graphtraj.execution.runner_models import RunnerError
    from graphtraj.workspace.runner_project import discover_runner_directory

    root = Path(binding['cwd'])
    request_items:    list[list[str]] = []
    submission_items: list[list[Any]] = []
    try:
        owned = await asyncio.to_thread(owned_root_requests, discover_runner_directory(root), binding['connection'])
        if owned:
            pending = '; '.join(_pending_request(mapping, request) for mapping, request in owned)
            native  = all(request.get('method') != DECISION_METHOD for _, request in owned)
            reply   = 'its native reply' if native else "Main's reply"
            reason  = f"Main's direct child Session needs {reply}; no checker ran. {pending}."
            request_items = sorted(_request_key(mapping, request) for mapping, request in owned)
            # Best-effort snapshot of undecided submissions so a new submission while a request
            # is already pending also changes the pre-filter fingerprint.
            try:
                undecided = await asyncio.to_thread(owned_root_undecided_results, root, binding['connection'])
                submission_items = _sorted_submission_keys(undecided)
            except (RunnerError, OSError, ValueError, KeyError, TypeError):
                submission_items = []
        else:
            owned = await asyncio.to_thread(owned_root_undecided_results, root, binding['connection'])
            submitted = '; '.join(f"{mapping['alias']} submitted {submission['candidate']}"
                                  for mapping, submission in owned)
            reason = f'Main must decide this result; no checker ran. {submitted}.'
            submission_items = _sorted_submission_keys(owned)
    except (RunnerError, OSError, ValueError, KeyError, TypeError):
        return {}
    if not owned:
        return None
    return {
        'outcome':             'completed',
        'decided_before_fork': True,
        'prefilter':           {'requests': request_items, 'undecided_submissions': submission_items},
        'usage':               CheckUsage(0, 0, 0, 0, 0, 0),
        'output':              json.dumps({
            'status':     'actionable',
            'conclusion': 'Main must continue this turn.',
            'reason':     reason,
            'nodes':      sorted({mapping['task_id'] for mapping, _ in owned}),
        }),
    }


def _codex_message_text(content: object) -> str:
    """Extract plain text from a Codex ``response_item`` message content field."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(
            part.get('text', '') for part in content
            if isinstance(part, dict) and isinstance(part.get('text'), str)
        )
    return ''


def _is_pushed_notice_text(text: str) -> bool:
    """Whether ``text`` is a GraphTraj pushed notice or Stop-hook continuation feedback."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return False
    first = re.sub(r'^>\s*', '', lines[0])
    if _NOTICE_TITLE.match(lines[0]) is not None:
        return True
    if lines[0] == '<codex_delegation>' and '<source_thread_id>completion-check</source_thread_id>' in text:
        return True
    if first.startswith('Completion Check ·'):
        return True
    if first.startswith('Stop hook feedback:') and 'Completion Check ·' in text:
        return True
    return False


def user_input_watermark(binding: dict, context: dict) -> str | None:
    """Return a deterministic watermark of genuine user input in Main's Codex rollout.

    Pushed host notices (recorded as ``function_call_output`` or carrying a
    GraphTraj notice header) are excluded so a ``completion-check`` wakeup
    never resets the identical pre-filter wakeup counter.
    """
    transcript = context.get('transcript_path')
    if not isinstance(transcript, str) or not transcript:
        return None
    try:
        data = Path(transcript).read_bytes()
    except OSError:
        return None
    digest = hashlib.sha256()
    count  = 0
    for line in data[:data.rfind(b'\n') + 1].splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        payload = record.get('payload')
        if not isinstance(payload, dict):
            continue
        if record.get('type') == 'event_msg' and payload.get('type') == 'user_message':
            text = payload.get('message')
            if isinstance(text, str) and not _is_pushed_notice_text(text):
                count += 1
                digest.update(json.dumps(('user_message', text), ensure_ascii=False).encode('utf-8') + b'\n')
        elif (record.get('type') == 'response_item' and payload.get('type') == 'message'
              and payload.get('role') == 'user'):
            text = _codex_message_text(payload.get('content'))
            if not _is_pushed_notice_text(text):
                count += 1
                digest.update(json.dumps(('user_item', text), ensure_ascii=False).encode('utf-8') + b'\n')
    return f'{count}:{digest.hexdigest()}'


def _member_notice(payload: dict) -> bool:
    """Whether a response item is a GraphTraj member notice delivered by the host.

    ``send_host_event`` starts the Main turn with tool output named
    ``graphtraj``; Codex records it as a ``function_call_output`` without a
    ``call_id``, whose output is exactly the notice document.
    """
    if (payload.get('type') != 'function_call_output' or payload.get('name') != 'graphtraj'
            or 'call_id' in payload or not isinstance(payload.get('output'), str)):
        return False
    try:
        notice = json.loads(payload['output'])
    except json.JSONDecodeError:
        return False
    return (isinstance(notice, dict) and set(notice) - {'execution'} == {'source', 'alias', 'event', 'message'}
            and notice['source'] == 'graphtraj')


def moved_on(context: dict, offset: int | None) -> bool:
    """Whether a later Main turn started in the rollout after ``offset``.

    ``offset`` is the rollout size when the Stop returned; Codex records a
    ``turn_context`` (or a task start or user message event) for each later
    turn, including one a host event starts. Without a rollout this is
    False: the delayed check itself still confirms the latest native turn.
    """
    transcript = context.get('transcript_path')
    if not transcript or offset is None:
        return False
    with Path(transcript).open('rb') as stream:
        stream.seek(offset)
        data = stream.read()
    for line in data[:data.rfind(b'\n') + 1].splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if (record.get('type') == 'turn_context'
                or (record.get('type') == 'event_msg'
                    and record.get('payload', {}).get('type') in ('task_started', 'user_message'))):
            return True
    return False


def completion_boundary(binding: dict, context: dict) -> dict[str, str] | None:
    """Fingerprint exact context and the facts supporting a release conclusion.

    Actionable results remain bound to exact native history. A completed or
    waiting release can survive a later turn containing only assistant
    explanation, native compaction or a member notice: none is new external
    input. The notice's state facts stay in the basis through Task facts,
    deliveries and member activity; pending requests and undecided results are
    checked before any reuse. User/developer input and tool work still
    invalidate it. Unreadable input or execution evidence never establishes a
    reusable result.
    """
    from graphtraj.execution.main_finalize import boundary_facts

    transcript = context.get('transcript_path')
    if not transcript:
        return None
    try:
        digest = hashlib.sha256()
        waiting = hashlib.sha256()
        with Path(transcript).open(encoding='utf-8') as stream:
            for line in stream:
                record = json.loads(line)
                if (record.get('type') in {'response_item', 'compacted', 'turn_context', 'retained_context'}
                        or (record.get('type') == 'event_msg'
                            and record.get('payload', {}).get('type') == 'user_message')):
                    digest.update(line.encode())
                payload = record.get('payload', {})
                if record.get('type') == 'response_item':
                    if (payload.get('type') != 'reasoning'
                            and not (payload.get('type') == 'message'
                                     and payload.get('role') == 'assistant')
                            and not _member_notice(payload)):
                        waiting.update(line.encode())
                elif (record.get('type') == 'retained_context'
                      or (record.get('type') == 'compacted' and payload.get('replacement_history'))):
                    waiting.update(line.encode())
                elif record.get('type') == 'event_msg' and payload.get('type') == 'user_message':
                    waiting.update(line.encode())
        facts = boundary_facts(binding)
        if facts is None:
            return None
        index, activities, member_facts = facts
        settings ={key: value for key, value in context.get('settings', {}).items()
                    if key != 'check_usage_baseline'}
        digest.update(json.dumps({
            'context': {**{key: value for key, value in context.items() if key != 'continued'},
                        'settings': settings},
            'summary_issue': binding['summary_issue'], 'tasks': index, 'agents': activities,
            'user_pause': binding.get('user_pause'),
        }, sort_keys=True).encode())
        # File stamps are not task facts. Keep the Worldline revision: recovery
        # and authorization events need not change the light Task node fields.
        # Pending submissions/requests are checked separately before any reuse.
        facts = {key: {field: value for field, value in node.items() if field != 'stamp'}
                 for key, node in index['tasks'].items()}
        # Turn identities and the per-turn access program (set on user turns,
        # absent on notice turns) are not Main settings or Task facts.
        waiting.update(json.dumps({
            'model': context['model'],
            'settings': {key: value for key, value in settings.items()
                         if key not in ('turn_id', 'root_turn_id', 'timestamp', 'cyber_access_program')},
            'summary_issue': binding['summary_issue'], 'tasks': facts,
            'deliveries': index['deliveries'], 'revision': index['revision'],
            'agents': member_facts, 'user_pause': binding.get('user_pause'),
        }, sort_keys=True).encode())
        return {'completion_boundary': digest.hexdigest(), 'waiting_boundary': waiting.hexdigest()}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def previous_result(directory: Path, boundary: dict[str, str] | None) -> dict | None:
    """Reuse only a validated successful result for exactly this boundary."""
    import yaml
    from graphtraj.execution.main_finalize import parse_check_result

    if boundary is None:
        return None
    # ponytail: reuse existing execution evidence; index it only if this scan
    # becomes material for a long-lived Main with many retained checks.
    for path in directory.glob('checks/*/execution.yml'):
        native = yaml.safe_load(path.read_text(encoding='utf-8'))
        if native.get('outcome') != 'completed':
            continue
        try:
            result = parse_check_result(native['output'])
        except (ValueError, KeyError, TypeError):
            continue
        field = ('waiting_boundary' if result['status'] in ('completed', 'waiting')
                 else 'completion_boundary')
        if result['status'] != 'error' and native.get(field) == boundary[field]:
            return result
    return None


def check(
    binding: dict,
    context: dict,
    prompt: str,
    created: Callable[[str], None],
) -> dict[str, Any] | None:
    """Fork native context, bind the returned child and append only its check task."""
    async def run(resources: ExitStack) -> dict | None:
        """Keep the child owned until terminal; inherited hooks filter its distinct ID."""
        child_id: str | None = None
        approvals: dict = {}

        def resolve(notice: dict) -> None:
            """Mark a checker approval its native owner has resolved."""
            params = notice.get('params', {})
            if notice.get('method') == 'serverRequest/resolved' and params.get('requestId') in approvals:
                approvals[params['requestId']]['resolved'] = True

        async def handle(request: CodexServerRequest) -> dict:
            """Leave native approvals with Main; project queries now use CLI/MCP."""
            if child_id is None or request.params.get('threadId') != child_id:
                # Subscribing to Main can replay its pending native requests.
                # Its UI owns the response; serverRequest/resolved or connection
                # shutdown cancels this observer without answering on its behalf.
                await asyncio.Future()
            if request.method.endswith('/requestApproval'):
                # The checker's request belongs to the same owner, or its
                # configured reviewer, as Main's. Resolution or shutdown
                # cancels this observer; the check limit still bounds it.
                approvals[request.request_id] = {'request_id': request.request_id,
                                                 'method': request.method, 'resolved': False}
                await asyncio.Future()
            if request.method == 'item/tool/call':
                return {'success': False, 'contentItems': [{'type': 'inputText',
                        'text': 'Project native tools were removed; use the tasks MCP entry or CLI.'}]}
            raise RuntimeAdapterError('authority-denied', 'The checker cannot approve or control work.')

        from graphtraj.execution.main_finalize_quiet import (
            clear_prefilter_wakeups, delayed_check, prefilter_decision,
        )

        delayed = delayed_check.get()

        async with proxy(binding['connection'], handle) as client:
            async def at_turn_end() -> bool:
                """Whether Main is still at this Stop's turn: in progress at the Stop, ended and latest when delayed."""
                if not delayed:
                    return await client.is_current_turn(binding['session'], context['turn'])
                states = await client.turn_states(binding['session'])
                return bool(states) and states[0][0] == context['turn'] and states[0][1] != 'inProgress'

            parent = await client.read_thread(binding['session'])
            if not await at_turn_end():
                return None
            configuration = await client.subscribe_host(binding['session'])
            # Hook model is the active turn's slug; Thread.model is configuration,
            # and can differ from actual per-turn model selection.
            parent = {**parent, 'model': context['model'], 'configuration': configuration}
            parent['turn_settings'] = dict(context.get('settings', {}))
            if 'effort' not in parent['turn_settings'] and 'reasoningEffort' in configuration:
                parent['turn_settings']['effort'] = configuration['reasoningEffort']
            # Register this attempt before requesting its fixed native fork:
            # new input during the request also invalidates the pending check.
            # Distinct addresses keep older sends away from later same-turn checks.
            from graphtraj.execution.main_finalize import session_binding

            directory = session_binding(Path(binding['cwd']), 'codex', binding['session']).parent
            pending = Path(resources.enter_context(tempfile.TemporaryDirectory(
                prefix='pending-', dir=directory,
            )))
            if os.name != 'nt':
                # Held for this attempt; the kernel releases it on any exit.
                from graphtraj import file_lock

                held = os.open(pending, os.O_RDONLY)
                resources.callback(os.close, held)
                file_lock.flock(held, file_lock.LOCK_EX)
            (pending / 'turn').write_text(context['turn'] + '\n', encoding='utf-8')

            def receipt() -> dict | None:
                """Read accepted input or an explicit owning-Main pause transition."""
                import yaml

                current = yaml.safe_load((directory / 'session.yml').read_text(encoding='utf-8'))
                default_pause = {'paused': False, 'revision': 0}
                if current.get('user_pause', default_pause) != binding.get('user_pause', default_pause):
                    return {'reason': 'The owning Main changed the explicit user pause state.',
                            'user_pause': current.get('user_pause')}
                lines = (pending / 'turn').read_text(encoding='utf-8').splitlines()
                if len(lines) < 2:
                    return None
                try:
                    return json.loads(lines[1])
                except json.JSONDecodeError:
                    # The sender appends to this file only after native success.
                    # A concurrent write need not delay cancellation for timing data.
                    return {'turn': context['turn'], 'submitted_at': None, 'accepted_at': None}

            if binding.get('user_pause', {}).get('paused') is True:
                return None  # Explicit user pause outranks notifications and pending results.
            gated = await _owned_request_result(binding)
            if gated:
                # A verdict for a superseded Main turn is never returned.
                if (not await at_turn_end()
                        or receipt() is not None):
                    return {'outcome': 'cancelled', 'decided_before_fork': True,
                            'usage': CheckUsage(0, 0, 0, 0, 0, 0)}
                return prefilter_decision(directory, binding, context, gated)
            if gated is None:
                clear_prefilter_wakeups(directory)
            boundary = completion_boundary(binding, context) if gated is None else None
            reused = previous_result(directory, boundary)
            if reused is not None:
                if (not await at_turn_end()
                        or receipt() is not None
                        or completion_boundary(binding, context) != boundary):
                    return {'outcome': 'cancelled', 'decided_before_fork': True,
                            'usage': CheckUsage(0, 0, 0, 0, 0, 0)}
                if reused['status'] in ('completed', 'waiting'):
                    return None  # Already displayed; no second verdict or wakeup.
                return {'outcome': 'completed', 'decided_before_fork': True,
                        'usage': CheckUsage(0, 0, 0, 0, 0, 0), 'output': json.dumps(reused)}
            # Main's own permissions, unchanged (485): Codex 0.169.0 fails every
            # model request of a fork given a custom permission profile through
            # config ('failed to load workspace requirements'). The checker reads
            # Task state through the tasks MCP entry, whose server runs outside
            # its sandbox, so it needs no socket or network beyond Main's.
            child = await client.fork_session(parent)
            child_id = child.thread_id
            created(child_id)
            from graphtraj.configuration.project_configuration import load_project_configuration
            from graphtraj.interfaces.agents import archive_project, configured_archive, graphtraj_fields
            from graftling.sessions import CodexJsonlArchive

            project = load_project_configuration(Path(binding['cwd']))
            archive = configured_archive(project.harness_root)
            if child.rollout_path is not None:
                trace = directory / 'checks' / hashlib.sha256(child_id.encode()).hexdigest() / 'events.jsonl'
                client.retain_native_trace(child, trace, archive=CodexJsonlArchive(
                    archive, child_id, child.rollout_path, new_session=True,
                    extra_fields=graphtraj_fields(archive_project(archive), 'checker:' + child_id),
                ))
            else:
                await client.retain_ordered_history(child, archive, 'checker:' + child_id)
            usage = CodexCheckUsage(child.rollout_path, child_id,
                                    parent['turn_settings'].get('check_usage_baseline'))
            evidence = {
                'session': child_id, 'parent': binding['session'], 'parent_turn': context['turn'],
                'model': parent['model'], 'provider': parent['modelProvider'],
                'configuration': child.configuration,
                'parent_configuration': {key: configuration[key] for key in child.configuration
                                         if key != 'thread' and key in configuration},
            }

            # At the Stop its turn is still in progress, and a delayed check runs
            # after it ended, so native lastTurnId is not used either way.
            # The fork itself fixes its history boundary. Reject a superseding
            # Main turn before starting any model request against that snapshot.
            if not await at_turn_end():
                return {**evidence, 'outcome': 'cancelled', 'usage': usage.finish('')}
            if (accepted := receipt()) is not None:
                return {**evidence, 'outcome': 'cancelled', 'cancellation': accepted,
                        'usage': usage.finish('')}
            try:
                execution = await client.start_execution(child, prompt)
            except Exception as error:
                return {**evidence, 'outcome': 'error', 'error': str(error), 'usage': usage.finish('')}

            async def main_stopped() -> None:
                """Observe the owning turn's native stop without polling or waking it."""
                while True:
                    notice = await client.next_notification()
                    usage.observe(notice)
                    resolve(notice)
                    params = notice.get('params', {})
                    if params.get('threadId') != binding['session']:
                        continue
                    if notice.get('method') == 'thread/closed':
                        return
                    if notice.get('method') == 'turn/completed':
                        return
                    if notice.get('method') == 'turn/started' and params.get('turn', {}).get('id') != context['turn']:
                        return

            stopped = asyncio.create_task(main_stopped())
            checked = asyncio.create_task(client.wait(execution, timeout=540))

            async def input_received() -> dict:
                """Wait for an acknowledged send targeting this exact snapshot."""
                while True:
                    if (accepted := receipt()) is not None:
                        return accepted
                    await asyncio.sleep(0.05)

            received = asyncio.create_task(input_received())

            async def cancel_execution() -> None:
                """Confirm termination even if completion raced with cancellation."""
                try:
                    await client.interrupt(execution)
                except RuntimeAdapterError:
                    # A terminal result proves no execution remains to interrupt.
                    # A failed wait still exposes the cleanup failure to the caller.
                    await client.wait(execution, timeout=10)
                else:
                    await client.wait(execution, timeout=10)

            outcome = 'completed'
            failure = None
            result = {}
            try:
                # Leave time for native cancellation before the default 600s hook
                # deadline; a delayed check, outside any hook, keeps the same bound.
                finished, _ = await asyncio.wait((stopped, checked, received), timeout=CHECK_WAIT_SECONDS,
                                                 return_when=asyncio.FIRST_COMPLETED)
                if not finished:
                    # The checker's own wait is bounded; this bounds a client that ignores it.
                    raise TimeoutError(f'The completion checker gave no result within {CHECK_WAIT_SECONDS} s.')
                accepted = receipt()
                if stopped in finished or received in finished or accepted is not None:
                    if received in finished:
                        evidence['cancellation'] = received.result()
                    elif accepted is not None:
                        evidence['cancellation'] = accepted
                    else:
                        stopped.result()
                    await cancel_execution()
                    if 'cancellation' in evidence:
                        evidence['cancellation']['confirmed_at'] = time.time()
                    outcome = 'cancelled'
                else:
                    result = checked.result()
            except BaseException as error:
                try:
                    await cancel_execution()
                except RuntimeAdapterError as cleanup_error:
                    error.add_note(f'Checker cancellation: {cleanup_error}')
                if not isinstance(error, Exception):
                    raise
                outcome = 'error'
                failure = str(error)
            finally:
                stopped.cancel()
                checked.cancel()
                received.cancel()
                await asyncio.gather(stopped, checked, received, return_exceptions=True)
                for notice in client.drain_notifications():
                    usage.observe(notice)
                    resolve(notice)
            try:
                if (not await at_turn_end()
                        and outcome != 'error'):
                    outcome = 'cancelled'
                if outcome != 'error' and (accepted := receipt()) is not None:
                    evidence.setdefault('cancellation', accepted)
                    outcome = 'cancelled'
            except Exception as error:
                outcome = 'error'
                failure = failure or str(error)
            if outcome == 'completed' and result.get('outcome') != 'completed':
                outcome = 'error'
                failure = 'Completion checker was interrupted.'
            current_boundary = completion_boundary(binding, context)
            if boundary is not None and current_boundary == boundary:
                evidence.update(boundary)
            elif boundary is not None and current_boundary is not None and outcome != 'error':
                outcome = 'cancelled'
                evidence.setdefault('cancellation', {
                    'reason': 'Native input or Task facts changed during the completion check.',
                })
            observed_usage = usage.finish(execution.turn_id)
            return {**evidence, 'output': result.get('last_agent_message'),
                    'approval_requests': list(approvals.values()),
                    'outcome': outcome, 'error': failure, 'turn': execution.turn_id,
                    'usage': observed_usage, 'response_usage': usage.response_evidence(execution.turn_id)}
    with ExitStack() as resources:
        return asyncio.run(run(resources))
