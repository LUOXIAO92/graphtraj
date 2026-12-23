"""Host-callable GraphTraj operations over MCP stdio JSON-RPC.

The installed ``graphtraj-mcp`` entry point answers the MCP methods a host
needs to discover and run tools: ``initialize``, ``notifications/initialized``,
``tools/list``, ``tools/call`` and ``ping``. Only ``subagents`` and ``tasks`` are
published, with individual feature schemas disclosed on demand.

The server speaks newline-delimited JSON-RPC 2.0 over stdin/stdout and uses
only the standard library, so no MCP SDK dependency is required. It reads the
Harness Project Root from its own working directory, exactly like the CLI.
"""

from __future__ import annotations

import copy
import os
import sys
import hashlib
import json
import queue
import signal
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterator, Mapping, TextIO

import yaml

from graftling import mcp_error_response as _error_response, mcp_result_response as _result_response

from graphtraj import __version__
from graphtraj.configuration.project_configuration import ProjectConfigurationError
from graphtraj.configuration import project_configuration
from graphtraj.execution.execution_budget import budget_notice_output, caller_notice_fd
from graphtraj.execution.runner_models import RunnerError
from graphtraj.interfaces import gateway
from graphtraj.runtimes.codex.app_server import CodexMainRecovery
from graphtraj.runtimes.codex.codex_adapter import CodexAdapterError

if TYPE_CHECKING:
    from graftling import ConcurrentServer


SERVER_INFO      = {"name": "graphtraj", "version": __version__}
_SERVICE = {'executable': sys.executable, 'module': __file__,
            'sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'configuration_sha256': hashlib.sha256(Path(project_configuration.__file__).read_bytes()).hexdigest()}

INVALID_PARAMS   = -32602

# Seconds a pending change waits for the user's native review dialog. Only this
# host sets it; no tool argument can extend it.
NATIVE_REVIEW_TIMEOUT = 300
_EXPIRED_REVIEWS: set[str] = set()


def _tool_documents() -> list[dict[str, Any]]:
    """Publish the two lightweight entries on every supported host."""
    return [
        {'name': name, 'description': f'Discover, describe, or execute {name} features.',
         'inputSchema': gateway.INPUT_SCHEMA}
        for name in ('subagents', 'tasks')
    ]


@contextmanager
def _caller_notices(
    params: Mapping[str, Any],
) -> Iterator[CodexMainRecovery | None]:
    """Route live budget notices to the Codex Main that made this request.

    A worker's inherited channel wins. Otherwise the request's own Codex
    thread identity selects its Main through the existing recovery binding, so
    a stop produced by this operation reaches the conversation that called it.
    A request carrying no Codex caller context keeps the generic behaviour of
    no notice channel.
    """

    if 'GRAPHTRAJ_CLI_CONNECTION' in os.environ:
        # The authenticated owner already routes its native notices/approvals.
        yield None
        return
    descriptor, owned = caller_notice_fd()
    if descriptor is None:
        recovery = CodexMainRecovery.from_request(
            params.get("_meta")
        )
        if recovery is not None:
            with recovery:
                with budget_notice_output(recovery.notice_fd):
                    yield recovery
            return
        yield None
        return
    try:
        with budget_notice_output(descriptor):
            yield None
    finally:
        if owned:
            os.close(descriptor)


def _tool_call_response(
    request_id: Any, params: Mapping[str, Any]
) -> dict[str, Any]:
    """Forward a registered function request and return its MCP tool result.

    The request's outer arguments are the gateway's discover/describe/execute
    envelope. The server's own working directory is the trusted project
    location; model arguments cannot supply it. Business failures keep the
    shared document and the CLI's message instead of stopping the server.
    """

    name = params.get("name")
    if name not in ('subagents', 'tasks'):
        return _error_response(
            request_id, INVALID_PARAMS, "Unknown tool: {0}".format(name)
        )
    arguments = params.get("arguments", {})
    if not isinstance(arguments, dict):
        return _error_response(
            request_id, INVALID_PARAMS, "Tool arguments must be an object."
        )
    try:
        # This server runs in its caller's own workspace (the project for
        # Main, a member's Worktree), which bounds the arguments file it reads.
        arguments = gateway.read_arguments_file(arguments, Path.cwd())
    except gateway.ValidationErrors as error:
        document = gateway.invalid_input(error.errors).document
        return _result_response(request_id, {
            "content": [{"type": "text", "text": yaml.safe_dump(document, sort_keys=False, allow_unicode=True)}],
            "structuredContent": document,
            "isError": True,
        })
    try:
        # Keep the selected entry's scope before forwarding into the already
        # authenticated host. The host still owns feature authorization.
        if name == 'tasks' and arguments.get('action') != 'discover':
            if arguments.get('feature') == 'subagents':
                raise ValueError('Feature does not belong to this MCP entry.')
        from graphtraj.runtimes.codex.host_events import calling_session

        metadata = params.get('_meta', {})
        session = metadata.get('threadId') if isinstance(metadata, dict) else None
        if session is not None and (not isinstance(session, str) or not session):
            raise ValueError('Invalid native MCP Session metadata.')
        with calling_session(session), _caller_notices(params) as recovery:
            from graphtraj.interfaces.hosted_cli import forward_request

            def dispatch(request: dict) -> Any:
                """Keep the existing host binding and shared business gateway."""
                from graftling import client_native_context

                result = forward_request(request, Path.cwd(), native_context=client_native_context(metadata))
                return result if result is not None else gateway.handle_request(request, cwd=Path.cwd())

            if name == 'subagents':
                from graftling import handle_request

                from graftling import client_native_context
                from graphtraj.interfaces.hosted_cli import agents_dispatch

                result = handle_request(arguments, lambda request: agents_dispatch(
                    request, Path.cwd(), native_context=client_native_context(metadata)))
            else:
                result = dispatch(arguments)
                if arguments.get('action') == 'discover' and not result.failed:
                    result.document['features'] = [item for item in result.document.get('features', [])
                                                   if item['feature'] != 'subagents']
                    # Capture in the serving process, not from a caller's CLI
                    # installation. A forwarded host supplies its own stamp.
                    result.document.setdefault('service', {})['mcp'] = _SERVICE
            document = (
                recovery.attach_stop_deliveries(result.document)
                if recovery is not None
                else result.document
            )
    except (
        OSError,
        UnicodeError,
        ValueError,
        yaml.YAMLError,
        ProjectConfigurationError,
        RunnerError,
        CodexAdapterError,
    ) as error:
        # A rejected operation is a tool failure, not a protocol failure, so the
        # host receives the same message the CLI reports for the same input and
        # this server keeps answering later calls. RunnerError carries the
        # shared operations' own rejections, such as a status query outside a
        # Harness Project Root or incomplete Git diagnostics arguments.
        return _result_response(
            request_id,
            {"content": [{"type": "text", "text": str(error)}], "isError": True},
        )
    # Codex (its calls carry _meta.threadId) shows content in its tool card:
    # a create/send/resume gets a short display text there (544). The model
    # keeps the whole document in structuredContent. Every other host and
    # every other result keep the CLI's YAML rendering.
    card = (_agents_card(arguments, document)
            if name == 'subagents' and session is not None and not result.failed else None)
    return _result_response(
        request_id,
        {
            "content":           [
                {"type": "text", "text": card or yaml.safe_dump(document, sort_keys=False, allow_unicode=True)}
            ],
            "structuredContent": document,
            "isError":           result.failed,
        },
    )


def _agents_card(arguments: Mapping[str, Any], document: Mapping[str, Any]) -> str | None:
    """Return Codex's card text for a create/send/resume, else None.

    Codex's collapsed MCP card shows the last content lines; the expanded
    card adds the call's arguments, which already hold the message. So the
    text is only the recipient line ``→ <name> [<agent>]``: never the message
    (in code mode the model also reads content) and never an earlier reply
    carried in the result, which would read as a reply to this message.
    """
    record, agent, given = document.get('result'), document.get('agent'), arguments.get('arguments')
    feature = arguments.get('feature')
    if (arguments.get('action') != 'execute' or feature not in {'create', 'send', 'resume'}
            or document.get('action') != feature or document.get('error') or not isinstance(record, dict)
            or record.get('resumed') is False or not isinstance(agent, str) or not agent
            or not isinstance(given, dict) or not isinstance(given.get('instruction', given.get('message')), str)):
        return None
    return f"→ {record.get('name') or agent} [{agent}]"


def _respond(message: Mapping[str, Any]) -> dict[str, Any] | None:
    """Use the shared MCP dispatcher with this host's existing caller binding."""
    from graftling import mcp_respond

    return mcp_respond(message, _tool_documents, _tool_call_response, SERVER_INFO)


# Native dialog text for each reviewed operation, by language. Claude Code
# shows only the first three message lines before folding the rest, so each
# operation has (action, change summary, what Accept applies) kept short.
REVIEW_TEXT = {
    'en': {
        'approved_recovery':   ('add execution time to', 'add {minutes} min of execution time{resume}{restore}',
                                'apply the added time and repair'),
        'task_extend_budget':  ('extend execution budget of', 'add {minutes} min of execution time{resume}',
                                'apply the budget extension'),
        'role_organization':   ('change child roles in', 'remove {removed}, add {added}, change {changed}: {fields}',
                                'save this change'),
        'runtime_connections': ('save Runtime connections in',
                                'models: remove {removed}, add {added}, change {changed}; other settings: {other}',
                                'save this file'),
        'retire':              ('retire', 'stopped Agent becomes history; Session, Trace and Worktree are kept',
                                'retire it now'),
        'replace':             ('replace', '{replacement} takes over; Session, Trace and Worktree are kept',
                                'retire and replace it now'),
        'heading':             'GraphTraj review: {action} {target} (requested by {requester})',
        'choices':             'Accept: {accept}. Decline: nothing is written.',
        'requester':           'Requested by: ',
        'target':              'Target: ',
        'full':                'Full request (authoritative):',
        'main':                'Main',
        'parent':              ' (parent {0})',
        'resume':              ', resume its Session',
        'restore':             ', reactivate its Task',
        'roles':               'roles.yml',
        'replacement':         'the {role} seat {member} of Task {task_id} Team {team_ordinal}',
    },
    'zh': {
        'approved_recovery':   ('追加执行时间', '追加 {minutes} 分钟{resume}{restore}',
                                '应用追加时间与修复'),
        'task_extend_budget':  ('延长任务预算', '追加 {minutes} 分钟{resume}',
                                '应用预算延长'),
        'role_organization':   ('修改子角色配置', '删除 {removed} 项、新增 {added} 项、修改 {changed} 项：{fields}',
                                '保存此变更'),
        'runtime_connections': ('保存 Runtime 连接',
                                '模型删除 {removed} 个、新增 {added} 个、修改 {changed} 个；其他设置 {other} 项',
                                '保存此文件'),
        'retire':              ('清退 Agent', '已停止的 Agent 变为历史记录；Session、Trace、Worktree 保留',
                                '立即清退'),
        'replace':             ('替换 Agent', '由 Task {task_id} 第 {team_ordinal} 组 {role} 席位 {member} 接替；'
                                'Session、Trace、Worktree 保留', '立即清退并替换'),
        'heading':             'GraphTraj 审查：{action} {target}（{requester} 请求）',
        'choices':             'Accept：{accept}；Decline：不写入任何变更',
        'requester':           '请求者：',
        'target':              '对象：',
        'full':                '完整请求（以此为准）：',
        'main':                'Main',
        'parent':              '（父级 {0}）',
        'resume':              '，并恢复其 Session',
        'restore':             '，并重新激活其 Task',
        'roles':               'roles.yml',
        'replacement':         'Task {task_id} 第 {team_ordinal} 组 {role} 席位 {member}',
    },
}


def review_language() -> str:
    """Return the review dialog language from the user's message locale.

    The first nonempty of ``LANGUAGE`` (its first entry), ``LC_ALL``,
    ``LC_MESSAGES`` and ``LANG`` decides, as in gettext. Chinese locales
    (``zh``, ``zh_CN`` ...) select ``'zh'``; every other value, or none,
    selects the default ``'en'``.
    """
    for name in ('LANGUAGE', 'LC_ALL', 'LC_MESSAGES', 'LANG'):
        value = os.environ.get(name, '').split(':')[0]
        if value:
            return 'zh' if value.lower().startswith('zh') else 'en'
    return 'en'


def _short(alias: str) -> str:
    """Shorten a long alias to its Task prefix and final seat for the first line.

    ``364-readable_review-handover0-engineer@engineer`` becomes
    ``364-…-engineer@engineer``; the full alias follows on a later line.
    """
    if len(alias) <= 32 or '-' not in alias:
        return alias
    return alias.split('-', 1)[0] + '-…-' + alias.rsplit('-', 1)[1]


def _models(catalog: Any) -> dict[tuple, Any]:
    """Return a connection catalog's models keyed by (entry, provider, model)."""
    found = {}
    for entry, runtime in ((catalog or {}).get('runtimes') or {}).items():
        for provider, settings in ((runtime or {}).get('providers') or {}).items():
            for model, value in ((settings or {}).get('models') or {}).items():
                found[(entry, provider, model)] = value
    return found


def _without_models(catalog: Any) -> Any:
    """Return a connection catalog copy whose providers list no models."""
    copied = copy.deepcopy(catalog or {})
    for runtime in (copied.get('runtimes') or {}).values():
        for settings in ((runtime or {}).get('providers') or {}).values():
            if isinstance(settings, dict):
                settings.pop('models', None)
    return copied


def review_message(proposal: dict, operation: str, summary: dict) -> tuple[str, str]:
    """Return the dialog heading and the message a host shows for one review.

    Lines 1-3 name the operation, target and requester, summarize the change
    with what it removes, and state what Accept and Decline do; a host that
    folds the rest still shows them. The full requester, the full target and
    the authoritative reviewed request follow.
    """
    from graphtraj.execution.approved_recovery import _differences

    text = REVIEW_TEXT[review_language()]
    action, change, accept = text[operation]
    request   = summary['request']
    requester = proposal.get('caller') or text['main']

    # Each operation names its own target; long aliases are shortened on line 1.
    if operation in ('retire', 'replace', 'approved_recovery'):
        target = request.get('alias', '')
        short  = _short(target)
        if proposal.get('parent'):
            target += text['parent'].format(proposal['parent'])
    elif operation == 'task_extend_budget':
        target = short = f"Task {request.get('task_id', '')}"
    elif operation == 'role_organization':
        target = short = text['roles']
    else:
        target = request.get('path') or ''
        short  = Path(target).name

    # Count what the change removes, adds and modifies.
    if operation == 'runtime_connections':
        before, after = _models(proposal['before']), _models(proposal['after'])
        counts = {'removed': len(before.keys() - after.keys()), 'added': len(after.keys() - before.keys()),
                  'changed': sum(before[key] != after[key] for key in before.keys() & after.keys()),
                  'other':   len(_differences(_without_models(proposal['before']),
                                              _without_models(proposal['after'])))}
    else:
        changes = summary['changes']
        fields  = [item['field'] for item in changes]
        counts  = {'removed': sum(item['actual'] is None for item in changes),
                   'added':   sum(item['expected'] is None for item in changes),
                   'changed': sum(item['expected'] is not None and item['actual'] is not None for item in changes),
                   'other':   0,
                   'fields':  ', '.join(fields[:2]) + (', …' if len(fields) > 2 else '')}
    registration = request.get('registration') or {}
    change = change.format(
        minutes     = request.get('additional_minutes', 0),
        resume      = text['resume'] if request.get('resume') else '',
        restore     = text['restore'] if request.get('restore_active') else '',
        replacement = text['replacement'].format_map({key: registration.get(key)
                      for key in ('task_id', 'team_ordinal', 'role', 'member')}),
        **{key: registration.get(key) for key in ('task_id', 'team_ordinal', 'role', 'member')},
        **{'fields': '', **counts},
    )

    heading = text['heading'].format(action=action, target=short, requester=_short(requester))
    lines   = [
        heading,
        change,
        text['choices'].format(accept=accept),
        text['requester'] + requester,
        text['target'] + target,
        text['full'],
        json.dumps(summary, ensure_ascii=False),
    ]
    return heading, '\n'.join(lines)


class ReviewInput:
    """Read client lines; a timed-out review leaves its unfinished read for the next reader.

    Without a timeout a line is read directly, as the serve loop always did.
    A bounded read runs one ``readline`` in a thread, so no line is read ahead
    and none is lost when the wait ends first.
    """

    def __init__(self, stream: TextIO) -> None:
        self.stream  = stream
        self.pending: queue.Queue | None = None

    def readline(self, timeout: float | None = None) -> str:
        """Return the next line; raise ``queue.Empty`` if ``timeout`` passes first."""
        if self.pending is None:
            if timeout is None:
                return self.stream.readline()
            self.pending = pending = queue.Queue(maxsize=1)

            def read() -> None:
                try:
                    pending.put(self.stream.readline())
                except BaseException as error:
                    pending.put(error)

            threading.Thread(target=read, daemon=True).start()
        line = self.pending.get(timeout=timeout)
        self.pending = None
        if isinstance(line, BaseException):
            raise line
        return line

    def __iter__(self) -> Iterator[str]:
        while line := self.readline():
            yield line


def format_review_message(proposal: dict, feature: str) -> tuple[str, str]:
    """Return the localized dialog heading and message for one reviewed proposal.

    A retirement or replacement proposal names itself; otherwise ``feature``
    selects the operation text. Shared by MCP elicitation and Antigravity's
    ``PreToolUse`` confirmation prompt.
    """
    from graphtraj.execution.approved_recovery import _differences

    # A connection save reviews the user catalog file, not a request document.
    reviewed  = proposal.get('request', {'scope': proposal.get('scope'), 'path': proposal.get('path')})
    summary   = {'request': reviewed,
                 'changes': _differences(proposal['before'], proposal['after']),
                 **({'authority': proposal['authority']} if 'authority' in proposal else {})}
    operation = reviewed.get('operation')
    return review_message(
        proposal,
        operation if operation in ('retire', 'replace')
        else feature if feature in ('task_extend_budget', 'role_organization', 'runtime_connections')
        else 'approved_recovery',
        summary,
    )


def _review_request(proposal: dict, feature: str) -> tuple[str, dict]:
    """Return the id and the elicitation request of one reviewed change.

    The dialog names the reviewed operation: a retirement or replacement
    proposal names itself, otherwise ``feature`` does.
    """
    request_id = 'recovery-' + uuid.uuid4().hex
    reviewed   = proposal.get('request', {'scope': proposal.get('scope'), 'path': proposal.get('path')})
    title, message = format_review_message(proposal, feature)
    request = {'jsonrpc': '2.0', 'id': request_id, 'method': 'elicitation/create',
               'params': {
                   'mode': 'form',
                   'message': message,
                   'requestedSchema': {'type': 'object', 'properties': {}},
                   '_meta': {
                       'codex_request_type': 'approval_request',
                       'codex_approval_kind': 'mcp_tool_call',
                       'codex_strict_auto_review': True,
                       'codex_sensitive_action': True,
                       'tool_name': 'tasks',
                       'tool_title': title,
                       'tool_description': message,
                       'tool_params': {'action': 'execute', 'feature': feature,
                                       'arguments': reviewed},
                   },
               }}
    return request_id, request


def _dialog_cancelled(request_id: str, reason: str) -> dict:
    """Return the notification that closes one native review dialog."""
    return {'jsonrpc': '2.0', 'method': 'notifications/cancelled', 'params': {
        'requestId': request_id, 'reason': reason}}


def _review_timed_out(timeout: float) -> RunnerError:
    """Return the refusal of a review nobody answered in time."""
    return RunnerError('native-approval-timeout', (
        f"The change waited {timeout:g} s for the user's native review dialog without a decision; "
        'nothing was applied. Repeating the same call shows the dialog again.'))


def _review_decision(response: dict, request_id: str, accepted: Callable[[dict], bool]) -> dict:
    """Interpret the client's response to one review; anything unclear raises."""
    if response.get('id') != request_id or 'error' in response:
        raise RunnerError('native-approval-unavailable', 'Native recovery review did not return a decision.')
    result = response.get('result', {})
    if not isinstance(result, dict):
        raise RunnerError('native-approval-unavailable', 'Invalid native recovery decision.')
    metadata = result.get('_meta') or {}
    if not isinstance(metadata, dict):
        raise RunnerError('native-approval-unavailable', 'Invalid native recovery metadata.')
    if result.get('action') in ('decline', 'cancel'):
        return {'decision': 'decline', 'rationale': metadata.get('message', 'Native review refused this change.')}
    if result.get('action') == 'accept' and accepted(result):
        return {'decision': 'accept'}
    raise RunnerError('native-approval-unavailable', 'Recovery requires an actual native approval decision.')


def elicit_review(
    input_stream: TextIO | ReviewInput, output_stream: TextIO, proposal: dict, call_id: Any, feature: str,
    accepted: Callable[[dict], bool],
) -> dict:
    """Keep the change pending until the client's strict native review response arrives.

    The client's own elicitation handling decides; ``accepted`` checks the
    accept result for what that client's native decision requires.
    Decline and cancel refuse; any other answer or a disconnect raises.
    After ``NATIVE_REVIEW_TIMEOUT`` seconds the dialog is cancelled and nothing
    is applied; a serve loop reading the same ``ReviewInput`` ignores its late answer.
    """
    request_id, request = _review_request(proposal, feature)
    output_stream.write(json.dumps(request, ensure_ascii=False) + '\n')
    output_stream.flush()
    reader   = input_stream if isinstance(input_stream, ReviewInput) else ReviewInput(input_stream)
    timeout  = NATIVE_REVIEW_TIMEOUT
    deadline = time.monotonic() + timeout
    while True:
        try:
            line = reader.readline(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            _EXPIRED_REVIEWS.add(request_id)
            output_stream.write(json.dumps(_dialog_cancelled(request_id, 'Native review timed out.')) + '\n')
            output_stream.flush()
            raise _review_timed_out(timeout) from None
        if not line:
            break
        response = json.loads(line)
        if not isinstance(response, dict):
            raise RunnerError('native-approval-unavailable', 'Invalid native recovery response.')
        if response.get('method') == 'notifications/cancelled':
            if response.get('params', {}).get('requestId') in (call_id, request_id):
                raise RunnerError('recovery-denied', 'Native recovery review was cancelled.')
            continue
        if 'method' not in response and response.get('id') in _EXPIRED_REVIEWS:
            # A late answer to an earlier, timed-out dialog decides nothing.
            continue
        if 'method' in response:
            # Do not run another mutation while the reviewed snapshot waits.
            if 'id' in response:
                reply = (_result_response(response['id'], {}) if response['method'] == 'ping'
                         else _error_response(response['id'], -32000, 'Recovery review is pending.'))
                output_stream.write(json.dumps(reply, ensure_ascii=False) + '\n')
                output_stream.flush()
            continue
        return _review_decision(response, request_id, accepted)
    raise RunnerError('native-approval-unavailable', 'Native recovery review disconnected before deciding.')


def elicit_routed(server: 'ConcurrentServer', proposal: dict, feature: str, accepted: Callable[[dict], bool]) -> dict:
    """Run one review on a concurrent server: its answer comes back by JSON-RPC id.

    Other calls keep running meanwhile, so what the review protects is rechecked
    by each reviewed operation when it applies. Decisions match ``elicit_review``.
    """
    from graftling import CallCancelled, ClientGone

    request_id, request = _review_request(proposal, feature)
    timeout = NATIVE_REVIEW_TIMEOUT
    try:
        response = server.ask(request, timeout)
    except TimeoutError:
        server.send(_dialog_cancelled(request_id, 'Native review timed out.'))
        raise _review_timed_out(timeout) from None
    except CallCancelled:
        server.send(_dialog_cancelled(request_id, 'The call was cancelled.'))
        raise RunnerError('recovery-denied', 'Native recovery review was cancelled.') from None
    except ClientGone:
        raise RunnerError('native-approval-unavailable', 'Native recovery review disconnected before deciding.') from None
    return _review_decision(response, request_id, accepted)


def serve(input_stream: TextIO, output_stream: TextIO) -> None:
    """Serve tools and bind native review for recovery and child-role changes."""
    from graftling import mcp_serve as serve_stdio
    from graphtraj.runtimes.runtime_adapter import recovery_review

    if 'GRAPHTRAJ_CLI_CONNECTION' not in os.environ:
        try:
            from graphtraj.workspace.host_setup import refresh_managed_project_materials
            from graphtraj.workspace.runner_project import discover_project_root

            refresh_managed_project_materials(discover_project_root(Path.cwd()))
        except Exception:
            pass

    capabilities = {}
    input_stream = ReviewInput(input_stream)

    def review(proposal: dict, call_id: Any, feature: str) -> dict:
        """Accept only Codex's actual auto_review decision."""
        return elicit_review(input_stream, output_stream, proposal, call_id, feature,
                             lambda result: result.get('content') == {}
                             and (result.get('_meta') or {}).get('approvals_reviewer') == 'auto_review')

    def respond(message: Mapping[str, Any]) -> dict | None:
        """Bind these direct Codex mutations to their existing client review channel."""
        nonlocal capabilities
        params = message.get('params', {})
        if message.get('method') == 'initialize':
            capabilities = params.get('capabilities', {}) if isinstance(params, dict) else {}
        if not isinstance(params, dict):
            return _respond(message)
        arguments = params.get('arguments', {})
        metadata = params.get('_meta', {})
        elicitation = capabilities.get('elicitation') if isinstance(capabilities, dict) else None
        if (message.get('method') == 'tools/call' and params.get('name') == 'tasks'
                and isinstance(arguments, dict) and arguments.get('action') == 'execute'
                and arguments.get('feature') in {'approved_recovery', 'task_extend_budget', 'role_organization'}
                and isinstance(metadata, dict) and isinstance(metadata.get('threadId'), str)
                and isinstance(elicitation, dict) and (not elicitation or 'form' in elicitation)
                and 'GRAPHTRAJ_CLI_CONNECTION' not in os.environ):
            with recovery_review(lambda proposal: review(proposal, message['id'], arguments['feature'])):
                return _respond(message)
        return _respond(message)

    serve_stdio(input_stream, output_stream, respond)


def _owns_running(path: Path) -> bool:
    """Whether the Agent record at ``path`` has a running execution this process owns (read without lock)."""
    try:
        executions = json.loads(path.read_text(encoding='utf-8'))['executions']
        return (bool(executions) and executions[-1]['state'] == 'running'
                and executions[-1]['process'].get('worker_pid') == os.getpid())
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def stop_owned_agents() -> None:
    """Stop the Agents whose execution this server process runs, as its host closes it (486).

    An Agent created through this server, such as a DSH Main's root Agent, runs
    its execution here, so it cannot outlive the process. Each stop records an
    ``interrupted`` end, which reaches its parent or the current Main's notice
    queue as any end does. A process that owns nothing changes nothing.
    """
    from graftling import exit_if_owned_unconfirmed, stop_owned
    from graphtraj.interfaces.agents import GraphTrajAgents, swarm_root
    from graphtraj.workspace.runner_project import discover_project_root

    try:
        root = discover_project_root(Path.cwd())
    except Exception:
        return  # outside a project this process created nothing
    if any(_owns_running(path) for path in (swarm_root(root) / 'control' / 'agents').glob('*.json')):
        exit_if_owned_unconfirmed(stop_owned(GraphTrajAgents(root).control))


def _terminated(signum: int, frame: object) -> None:
    """End serving on SIGTERM, so the stop in :func:`main` still runs."""
    raise SystemExit(128 + signum)


def main() -> None:
    """Run the MCP stdio server installed as the ``graphtraj-mcp`` command.

    A host closes it with input EOF, then SIGTERM (DSH: 2 s later, then SIGKILL
    2 s after that). Either ends serving, and the Agents this process runs are
    stopped and their ends recorded before it exits; a later SIGTERM does not
    cut that stop short.
    """
    from graftling import client_native_context

    if 'GRAPHTRAJ_CLI_CONNECTION' in os.environ:
        # A DSH host names its native Session only through its own environment;
        # the hosted CLI binding checks that Session against this channel.
        native = client_native_context()
        if native is not None and native['runtime'] == 'dsh':
            os.environ['GRAFTLING_NATIVE_RUNTIME'] = 'dsh'
    signal.signal(signal.SIGTERM, _terminated)
    try:
        serve(sys.stdin, sys.stdout)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        stop_owned_agents()


if __name__ == '__main__':
    main()
