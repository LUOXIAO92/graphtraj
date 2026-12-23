"""Antigravity Main completion check: a fresh ``agy acp`` checker over a fixed transcript snapshot.

The turn end is the workspace plugin's ``Stop`` command hook
(``graphtraj.runtimes.antigravity.stop_hook``). agy offers no Session fork and
``session/load`` would continue Main's own conversation, so the checker is a
new Session of the official, unmodified ``agy acp --stdio`` (``session/new``),
started in an empty temporary directory with no ``ANTIGRAVITY_*``,
``GRAFTLING_*`` or ``GRAPHTRAJ_*`` variable and with :data:`CHECKER_ENV`.
Real agy still loads the project's workspace plugin into the checker (likely
through ``--add-dir``, which names a directory inside the project; not
proven). No check recurses all the same: the plugin's ``Stop`` hook skips the
checker (:data:`CHECKER_ENV`), and the host refuses the plugin's MCP server
there because Main's host already serves the project, so the checker gets no
project tools.

Main's ``transcript.jsonl`` (``transcriptPath`` of the Stop) is read up to its
last complete line; that byte offset is the snapshot. The checker gets one
prompt, in this order so successive checks share a cacheable prefix after
agy's own system prompt::

    shared checker prompt + Task-state access note      (static per project)
    dialogue slice since the latest <CONTEXT_SUMMARY>   (changes per check)
      + transcript path and snapshot offset

The slice keeps user input, assistant text and one summary line per tool call;
tool results and thinking are left out.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable
from uuid import UUID

from graphtraj.runtimes.runtime_adapter import CheckUsage

# Above the checker wait, below the hook's own deadline (HOOK_TIMEOUT_SECONDS).
CHECK_WAIT_SECONDS   = 570
HOOK_TIMEOUT_SECONDS = 600
# Seconds for one ACP request other than the prompt, for agy to end a cancelled prompt,
# and for best-effort native conversation cleanup on checker exit.
REQUEST_SECONDS         = 60
CANCEL_SECONDS          = 10
CLEANUP_TIMEOUT_SECONDS = 15
HOOK_MODULE = 'graphtraj.runtimes.antigravity.stop_hook'
# Set only in the checker's own environment. It can withhold a check, never grant one.
CHECKER_ENV = 'GRAPHTRAJ_ANTIGRAVITY_FINALIZE_CHECKER'
# Variable prefixes the checker never inherits: Antigravity's own and GraphTraj's or graftling's channels.
STRIPPED_PREFIXES = ('ANTIGRAVITY_', 'GRAFTLING_', 'GRAPHTRAJ_')
# agy marks a compaction by a step holding this tag; the slice starts there.
SUMMARY_TAG = '<CONTEXT_SUMMARY>'
# The slice keeps the last few user turns, each text cut to this many characters.
SLICE_TURNS = 8
SLICE_CHARACTERS = 4000
# The optional checker override in the host configuration (.graphtraj/antigravity-host/config.json).
CHECKER_KEYS = frozenset({'model', 'reasoning_effort'})
# agy tool-call kinds that only read. The checker may read project files, its Task state and Main's
# transcript (the spec's read-only access); every other kind is refused, so it never writes or executes.
READ_KINDS = frozenset({'read', 'search'})
# The verdict is the last ```json fenced block when the checker wrote one, else the whole final text.
VERDICT_FENCE = re.compile(r'```(?:json)?[ \t]*\n(.*?)\n[ \t]*```', re.DOTALL | re.IGNORECASE)
ACCESS_NOTE = """
This checker is a separate `agy acp` session started only for this check. It is not
Main and has none of Main's tools: do not run commands, call MCP tools or change files.
Read Task state with your file-reading tools: the light index `{state}/task-index.json`,
each `{state}/tasks/<task>/task.yml` (its `current_definition` names the current
definition file under `definitions/`) and that Task's reports. Main's conversation
below is a trimmed snapshot; the transcript it names may be read for more context.
Your final message is only the JSON object.
"""


def stop_handler(config: Path) -> dict:
    """The plugin's ``hooks.json`` ``Stop`` handler: this hook module with the host configuration.

    It runs through the shell Antigravity uses for hook commands, so the
    command line is quoted for it (``cmd`` rules on Windows, POSIX otherwise).
    """
    argv = [sys.executable, '-P', '-m', HOOK_MODULE, '--config', str(config)]
    command = subprocess.list2cmdline(argv) if sys.platform == 'win32' else shlex.join(argv)
    return {'type': 'command', 'command': command, 'timeout': HOOK_TIMEOUT_SECONDS}


def hook(path: Path, binding: dict) -> dict:
    """Return the Stop handler that ``configuration --write`` puts in the plugin's ``hooks.json``."""
    from graphtraj.runtimes.antigravity.host import CONFIG

    return {'hooks': {'Stop': [stop_handler(Path(binding['cwd']) / CONFIG)]}}


def read_steps(path: Path, end: int | None = None) -> tuple[list[dict], int]:
    """Read complete transcript steps up to ``end`` (default: the last newline) and their end offset.

    A partly written last line is not read; any other unreadable line raises.
    """
    with Path(path).open('rb') as stream:
        data = stream.read() if end is None else stream.read(end)
    size  = data.rfind(b'\n') + 1
    steps = []
    for line in data[:size].splitlines():
        if line.strip():
            step = json.loads(line)
            if not isinstance(step, dict):
                raise ValueError('An Antigravity transcript step is not an object.')
            steps.append(step)
    return steps, size


def is_user_input(step: dict) -> bool:
    """Whether a step is input the user typed (agy's ``USER_INPUT``)."""
    return step.get('type') == 'USER_INPUT'


def _is_pushed_notice_step(step: dict) -> bool:
    """Whether a step holds a GraphTraj pushed notice or Stop-hook continuation feedback."""
    from graphtraj.runtimes.claude.finalize import NOTICE_TITLE

    content = step.get('content')
    if not isinstance(content, str):
        return False
    lines = [
        line.strip() for line in content.splitlines()
        if line.strip() and line.strip() not in ('<USER_REQUEST>', '</USER_REQUEST>',
                                                 '<SYSTEM_MESSAGE>', '</SYSTEM_MESSAGE>')
    ]
    if not lines:
        return False
    first = lines[0]
    if NOTICE_TITLE.match(first) is not None or first.startswith('Completion Check ·'):
        return True
    return first.startswith('Stop hook feedback:') and 'Completion Check ·' in content


def user_input_watermark(binding: dict, context: dict) -> str | None:
    """Return a deterministic watermark of genuine user input up to this Stop snapshot.

    Pushed notices (``SYSTEM_MESSAGE`` steps or ``USER_INPUT`` steps carrying a
    GraphTraj notice title) are excluded so ``completion-check`` wakeups never
    reset the identical pre-filter wakeup counter.
    """
    transcript = context.get('transcript_path')
    if not isinstance(transcript, str) or not transcript:
        return None
    try:
        steps, _ = read_steps(Path(transcript), context.get('offset'))
    except (OSError, ValueError):
        return None
    digest = hashlib.sha256()
    count  = 0
    for step in steps:
        if is_user_input(step) and not _is_pushed_notice_step(step):
            count += 1
            entry = {
                'step_index': step.get('step_index'),
                'created_at': step.get('created_at'),
                'content':    step.get('content'),
            }
            digest.update(json.dumps(entry, sort_keys=True, ensure_ascii=False).encode('utf-8') + b'\n')
    return f'{count}:{digest.hexdigest()}'


def verify_main(connection: dict) -> str:
    """Return the conversation a trusted host call or Stop event names.

    A Stop's transcript must be that conversation's own: agy keeps it under a
    directory named by the conversation id.
    """
    session = connection.get('session')
    if not isinstance(session, str) or str(UUID(session)) != session:
        raise ValueError('Invalid Antigravity conversation identity.')
    transcript = connection.get('transcript_path')
    if transcript and session not in Path(transcript).parts:
        raise ValueError('The Stop transcript does not belong to its conversation.')
    return session


def checker_override(project: Path) -> dict:
    """Return the host configuration's optional ``checker`` object (``model``, ``reasoning_effort``).

    Absent means the checker runs Main's own model and thinking level. A
    malformed value raises ``ValueError`` naming the file.
    """
    from graphtraj.runtimes.antigravity.host import CONFIG

    path = project / CONFIG
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    checker = document.get('checker', {}) if isinstance(document, dict) else None
    if (not isinstance(checker, dict) or not set(checker) <= CHECKER_KEYS
            or not all(isinstance(value, str) and value for value in checker.values())):
        raise ValueError(f'{path}: checker must be an object with optional non-empty string '
                         'model and reasoning_effort.')
    return checker


def event_context(binding: dict, event: dict) -> dict | None:
    """Confirm Main's own Stop and fix its snapshot, model and thinking level.

    The model is the one the turn's last model step recorded in the
    transcript (agy's ids end with their thinking level), else the Stop's
    ``modelName``; a host configuration ``checker`` override replaces it.
    """
    # The plugin registers this hook for Stop only, so the event is one.
    if event.get('conversationId') != binding['session']:
        return None
    transcript = event.get('transcriptPath')
    if not isinstance(transcript, str) or not Path(transcript).is_file():
        raise ValueError('Stop did not supply its native transcript.')
    verify_main({'session': binding['session'], 'transcript_path': transcript})
    steps, offset = read_steps(Path(transcript))
    start  = max((index for index, step in enumerate(steps) if is_user_input(step)), default=-1)
    models = [step['model'] for step in steps[start + 1:]
              if step.get('type') == 'PLANNER_RESPONSE' and isinstance(step.get('model'), str) and step['model']]
    main_model = models[-1] if models else event.get('modelName')
    if not isinstance(main_model, str) or not main_model:
        raise ValueError("This Stop turn names no model; Main's actual model is unknown.")
    override = checker_override(Path(binding['cwd']))
    turn     = steps[start].get('step_index') if start >= 0 else None
    return {'turn': f'step:{turn}' if turn is not None else f'offset:{offset}',
            'continued': event.get('continuationActive') is True,
            'model': override.get('model', main_model), 'transcript_path': transcript, 'offset': offset,
            'settings': {'main_model': main_model, 'reasoning_effort': override.get('reasoning_effort'),
                         'model_source': 'checker-config' if 'model' in override else 'main-turn'}}


def new_input(context: dict) -> dict | None:
    """Return the first user input agy recorded after this Stop's snapshot, else None.

    A notice, a hook's system message or the model's own steps are not user
    input and never make a snapshot stale.
    """
    with Path(context['transcript_path']).open('rb') as stream:
        stream.seek(context['offset'])
        data = stream.read()
    for line in data[:data.rfind(b'\n') + 1].splitlines():
        try:
            step = json.loads(line)
        except ValueError:
            continue
        if isinstance(step, dict) and is_user_input(step):
            return {'record': 'USER_INPUT', 'step_index': step.get('step_index'),
                    'created_at': step.get('created_at')}
    return None


def later_turn(context: dict) -> dict | None:
    """Return the first step of a later Main turn after this Stop's snapshot, else None.

    User input or a model step starts one; a notice the host pushed is
    followed by the model's step.
    """
    with Path(context['transcript_path']).open('rb') as stream:
        stream.seek(context['offset'])
        data = stream.read()
    for line in data[:data.rfind(b'\n') + 1].splitlines():
        try:
            step = json.loads(line)
        except ValueError:
            continue
        if isinstance(step, dict) and (is_user_input(step) or step.get('type') == 'PLANNER_RESPONSE'):
            return {'record': step.get('type'), 'step_index': step.get('step_index'),
                    'created_at': step.get('created_at')}
    return None


def moved_on(context: dict, offset: int | None = None) -> bool:
    """Whether a later Main turn started after this Stop's snapshot; ``offset`` is not needed."""
    return later_turn(context) is not None


def completion_boundary(binding: dict, context: dict) -> dict[str, str] | None:
    """Fingerprint the snapshot and the facts a release conclusion rests on.

    As for Codex and Claude Code: an actionable result stays bound to the exact
    conversation; a completed or waiting release survives a later turn of only
    assistant text or a member notice, while user input, tool calls, Task
    facts, member activity, the checker model and the user pause invalidate it.
    """
    from graphtraj.execution.main_finalize import boundary_facts

    try:
        steps, _ = read_steps(Path(context['transcript_path']), context['offset'])
        digest  = hashlib.sha256()
        waiting = hashlib.sha256()
        for step in steps:
            line = json.dumps(step, sort_keys=True).encode()
            digest.update(line)
            if is_user_input(step):
                waiting.update(line)
            elif step.get('type') == 'PLANNER_RESPONSE' and step.get('tool_calls'):
                waiting.update(json.dumps(step['tool_calls'], sort_keys=True).encode())
        facts = boundary_facts(binding)
        if facts is None:
            return None
        index, activities, member_facts = facts
        digest.update(json.dumps({
            'context': {key: value for key, value in context.items() if key != 'continued'},
            'summary_issue': binding['summary_issue'], 'tasks': index, 'agents': activities,
            'user_pause': binding.get('user_pause'),
        }, sort_keys=True).encode())
        waiting.update(json.dumps({
            'model': context['model'], 'settings': context.get('settings', {}),
            'summary_issue': binding['summary_issue'],
            'tasks': {key: {field: value for field, value in node.items() if field != 'stamp'}
                      for key, node in index['tasks'].items()},
            'deliveries': index['deliveries'], 'revision': index['revision'],
            'agents': member_facts, 'user_pause': binding.get('user_pause'),
        }, sort_keys=True).encode())
        return {'completion_boundary': digest.hexdigest(), 'waiting_boundary': waiting.hexdigest()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _cut(text: str) -> str:
    """``text`` stripped, cut to :data:`SLICE_CHARACTERS` with a marker when longer."""
    text = text.strip()
    if len(text) <= SLICE_CHARACTERS:
        return text
    return text[:SLICE_CHARACTERS] + f' [... {len(text) - SLICE_CHARACTERS} characters cut]'


def _call_summary(call: object) -> str:
    """One line for a tool call: its name and agy's ``toolSummary``, never its arguments or result."""
    if not isinstance(call, dict):
        return 'unknown tool'
    arguments = call.get('args') if isinstance(call.get('args'), dict) else {}
    summary   = arguments.get('toolSummary')
    return f"{call.get('name', 'unknown tool')}" + (f': {summary}' if isinstance(summary, str) and summary else '')


def dialogue_slice(context: dict) -> str:
    """Main's recent conversation up to the snapshot, trimmed for the checker.

    The slice starts at the latest compaction step (one holding
    ``<CONTEXT_SUMMARY>``), else the conversation's start, and keeps the last
    :data:`SLICE_TURNS` user turns of it: user input, the summary, assistant
    text and one line per tool call. Tool results, system messages and
    thinking are left out.
    """
    steps, _ = read_steps(Path(context['transcript_path']), context['offset'])
    start = max((index for index, step in enumerate(steps) if SUMMARY_TAG in str(step.get('content') or '')),
                default=0)
    steps = steps[start:]
    users = [index for index, step in enumerate(steps) if is_user_input(step)]
    if len(users) > SLICE_TURNS:
        steps = steps[users[-SLICE_TURNS]:]
    lines = []
    for step in steps:
        content = step.get('content') if isinstance(step.get('content'), str) else ''
        if SUMMARY_TAG in content:
            lines.append(f'[summary] {_cut(content)}')
        elif is_user_input(step):
            lines.append(f'[user] {_cut(content)}')
        elif step.get('type') == 'PLANNER_RESPONSE':
            if content.strip():
                lines.append(f'[assistant] {_cut(content)}')
            for call in step.get('tool_calls') or []:
                lines.append(f'[assistant tool call] {_call_summary(call)}')
    return '\n'.join(lines)


def checker_prompt(prompt: str, state: Path, context: dict) -> str:
    """The checker's one prompt: the static part first, then this snapshot's slice."""
    static  = prompt + '\n' + ACCESS_NOTE.format(state=state.as_posix())
    snapshot = (f"Main conversation snapshot: {context['transcript_path']} up to byte {context['offset']} "
                '(tool results left out).\n' + dialogue_slice(context))
    return static + '\n' + snapshot


class AntigravityCheckUsage:
    """This check's usage and final text from its own ``agy acp`` Session.

    agy reports usage only in the ``session/prompt`` result, with input and
    cached reads disjoint and thoughts inside output, so input is
    ``inputTokens + cachedReadTokens``, cached is ``cachedReadTokens`` and
    reasoning is ``thoughtTokens``. The Session is new, so nothing of Main's is
    counted. agy does not report its model requests: they stay unknown.
    """

    def __init__(self) -> None:
        self.tools: set[str] = set()
        self.text: list[str] = []
        self.usage: dict | None = None
        self.prompted = False

    def observe(self, message: dict) -> None:
        """Account one ``session/update`` notification of the checker."""
        update = (message.get('params') or {}).get('update') if message.get('method') == 'session/update' else None
        if not isinstance(update, dict):
            return
        kind = update.get('sessionUpdate')
        if kind in ('tool_call', 'tool_call_update') and isinstance(update.get('toolCallId'), str):
            self.tools.add(update['toolCallId'])
            # Only the text after the last tool call is the checker's final message.
            self.text.clear()
        content = update.get('content')
        if kind == 'agent_message_chunk' and isinstance(content, dict) and content.get('type') == 'text':
            self.text.append(str(content.get('text', '')))

    def finish(self) -> CheckUsage:
        """Return the whole check's figures; a figure agy did not report stays unknown."""
        if not self.prompted:
            return CheckUsage()
        usage = self.usage if isinstance(self.usage, dict) else {}

        def figure(key: str) -> int | None:
            return usage[key] if isinstance(usage.get(key), int) else None

        uncached, cached = figure('inputTokens'), figure('cachedReadTokens')
        return CheckUsage(
            input_tokens=uncached + cached if uncached is not None and cached is not None else None,
            cached_input_tokens=cached, output_tokens=figure('outputTokens'),
            reasoning_tokens=figure('thoughtTokens'), tool_calls=len(self.tools),
        )


class AcpSession:
    """One ``agy acp --stdio`` process: JSON-RPC requests out; responses, updates and agy's requests in.

    agy's permission requests are allowed once for a read-only tool kind
    (:data:`READ_KINDS`) and refused for every other kind, recorded in
    ``refused``; any other method agy calls is answered ``-32601``.
    """

    def __init__(self, process: subprocess.Popen, observe: Callable[[dict], None]) -> None:
        self.process   = process
        self.observe   = observe
        self.responses: dict[int, dict] = {}
        self.ready     = threading.Condition()
        self.writing   = threading.Lock()
        self.counter   = 0
        self.closed    = False
        self.refused: list[str] = []
        threading.Thread(target=self._read, daemon=True).start()

    def _write(self, message: dict) -> None:
        with self.writing:
            self.process.stdin.write((json.dumps(message) + '\n').encode('utf-8'))
            self.process.stdin.flush()

    def send(self, method: str, params: dict) -> int:
        """Send one request; return its id."""
        with self.ready:
            self.counter += 1
            identity = self.counter
        self._write({'jsonrpc': '2.0', 'id': identity, 'method': method, 'params': params})
        return identity

    def notify(self, method: str, params: dict) -> None:
        """Send one notification."""
        self._write({'jsonrpc': '2.0', 'method': method, 'params': params})

    def response(self, identity: int, timeout: float) -> dict | None:
        """Wait up to ``timeout`` seconds for one response; None when it has not come."""
        deadline = time.monotonic() + timeout
        with self.ready:
            while identity not in self.responses:
                remaining = deadline - time.monotonic()
                if self.closed:
                    raise ValueError(f'agy acp exited (code {self.process.poll()}) before answering.')
                if remaining <= 0:
                    return None
                self.ready.wait(min(remaining, 0.1))
            return self.responses.pop(identity)

    def call(self, method: str, params: dict) -> dict:
        """Send one request and return its result; an error or no answer raises."""
        message = self.response(self.send(method, params), REQUEST_SECONDS)
        if message is None:
            raise TimeoutError(f'agy acp gave no {method} answer within {REQUEST_SECONDS} s.')
        if 'error' in message:
            error = message['error'] if isinstance(message['error'], dict) else {}
            raise ValueError(f"agy acp refused {method}: {error.get('message', message['error'])}")
        return message.get('result') or {}

    def _answer(self, message: dict) -> None:
        """Answer a request agy sent: a read is allowed once, any other permission refused, anything else not offered."""
        if message['method'] == 'session/request_permission':
            params  = message.get('params') or {}
            options = [option for option in params.get('options') or [] if isinstance(option, dict)]
            kind    = (params.get('toolCall') or {}).get('kind')
            wanted  = 'allow_once' if kind in READ_KINDS else 'reject'
            chosen  = next((option['optionId'] for option in options
                            if str(option.get('kind', '')).startswith(wanted)), None)
            if wanted == 'reject' or chosen is None:
                self.refused.append(kind if isinstance(kind, str) and kind else 'missing')
                chosen = next((option['optionId'] for option in options
                               if str(option.get('kind', '')).startswith('reject')), None)
            outcome = {'outcome': 'selected', 'optionId': chosen} if chosen else {'outcome': 'cancelled'}
            self._write({'jsonrpc': '2.0', 'id': message['id'], 'result': {'outcome': outcome}})
        else:
            self._write({'jsonrpc': '2.0', 'id': message['id'],
                         'error': {'code': -32601, 'message': f"{message['method']} is not offered."}})

    def _read(self) -> None:
        try:
            for line in self.process.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(message, dict):
                    continue
                if 'method' in message:
                    if 'id' in message:
                        self._answer(message)
                    else:
                        self.observe(message)
                elif isinstance(message.get('id'), int):
                    with self.ready:
                        self.responses[message['id']] = message
                        self.ready.notify_all()
        except (OSError, ValueError):
            pass
        finally:
            with self.ready:
                self.closed = True
                self.ready.notify_all()


def checker_environment(session: str) -> dict[str, str]:
    """This hook's environment without Antigravity's, graftling's or GraphTraj's variables, plus the checker mark."""
    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith(STRIPPED_PREFIXES)}
    environment[CHECKER_ENV] = session
    return environment


def _host_conversation_endpoint() -> tuple[str, str] | None:
    """Read ``(ANTIGRAVITY_LS_ADDRESS, ANTIGRAVITY_CSRF_TOKEN)`` from this hook's memory, or ``None``."""
    address = os.environ.get('ANTIGRAVITY_LS_ADDRESS')
    token   = os.environ.get('ANTIGRAVITY_CSRF_TOKEN')
    return (address, token) if address and token else None


def _cleanup_checker_session(
    agy: str,
    child: str | None,
    parent_session: str,
    *,
    conversation_endpoint: tuple[str, str] | None = None,
) -> None:
    """Best-effort, bounded-timeout deletion of this checker's ephemeral native agy conversation.

    Delegates to ``graftling.cleanup_native_session`` for ``DeleteConversation``,
    ``agy conversations clean --yes`` and ``brain/<child>`` removal. Never
    touches ``parent_session`` or GraphTraj's retained ``checks/<sha256>/``
    evidence directory.
    """
    if not isinstance(child, str) or not child or child == parent_session:
        return
    from graftling import cleanup_native_session
    from graphtraj.runtimes.antigravity.host import cleanup_endpoint_kwargs

    try:
        cleanup_native_session(
            'antigravity',
            child,
            executable=agy,
            timeout=CLEANUP_TIMEOUT_SECONDS,
            **cleanup_endpoint_kwargs(cleanup_native_session, conversation_endpoint),
        )
    except Exception:
        pass


def check(
    binding: dict,
    context: dict,
    prompt: str,
    created: Callable[[str], None],
) -> dict[str, Any] | None:
    """Reuse a still-valid result, or run one ``agy acp`` checker over the fixed snapshot."""
    import yaml
    from graphtraj.configuration.project_configuration import load_project_configuration
    from graphtraj.execution.main_finalize import session_binding
    from graphtraj.execution.runner_process import process_executable
    from graphtraj.runtimes.claude.finalize import _terminate, decide_before_checker, pause_or_input

    directory = session_binding(Path(binding['cwd']), 'antigravity', binding['session']).parent
    from graphtraj.execution.main_finalize_quiet import delayed_check

    # At the Stop, Main waits in this hook, so only user input makes the
    # snapshot stale. A delayed check runs while Main is idle: any later turn,
    # one a pushed notice started too, cancels it so that turn's Stop never waits.
    later     = later_turn if delayed_check.get() else new_input
    receipt   = pause_or_input(binding, directory, lambda: later(context))
    decided, early, boundary = decide_before_checker(binding, context, directory, receipt, completion_boundary)
    if decided:
        return early

    agy = shutil.which('agy')
    if agy is None:
        raise ValueError('agy was not found on PATH, so no completion checker could start.')
    state    = load_project_configuration(Path(binding['cwd'])).state
    text     = checker_prompt(prompt, state, context)
    usage    = AntigravityCheckUsage()
    evidence: dict[str, Any] = {
        'parent': binding['session'], 'parent_turn': context['turn'], 'model': context['model'],
        'main_model': context['settings']['main_model'], 'model_source': context['settings']['model_source'],
        'reasoning_effort': context['settings']['reasoning_effort'], 'executable': agy,
        'transcript_path': context['transcript_path'], 'snapshot_offset': context['offset'],
    }
    # Extract the hook's live ConversationService endpoint in memory only before
    # checker_environment() strips all ANTIGRAVITY_* variables from the child process.
    conversation_endpoint = _host_conversation_endpoint()
    # An empty working directory. agy may still load the project's plugin (see the module docstring); its
    # Stop hook skips the checker and the host refuses its MCP server, so no check recurses.
    workspace = Path(tempfile.mkdtemp(prefix='graphtraj-antigravity-checker-'))
    stderr    = directory / 'checker-stderr.log'
    child:        str | None = None
    native_child: str | None = None
    result:       dict | None = None
    outcome, failure = 'completed', None
    with stderr.open('ab') as error_stream:
        process = subprocess.Popen(
            [agy, 'acp', '--stdio', '--add-dir', str(state)], cwd=workspace,
            env=checker_environment(binding['session']), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=error_stream, start_new_session=os.name != 'nt',
            creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) if os.name == 'nt' else 0,
        )
    acp = AcpSession(process, usage.observe)
    try:
        acp.call('initialize', {'protocolVersion': 1, 'clientCapabilities': {}})
        session = acp.call('session/new', {'cwd': str(workspace), 'mcpServers': []})
        forked  = session.get('sessionId')
        if not isinstance(forked, str) or not forked or forked == binding['session']:
            raise ValueError('agy acp did not create a distinct checker Session.')
        native_child = forked
        if conversation_endpoint is not None:
            from graphtraj.runtimes.antigravity.host import archive_conversation

            archive_conversation(
                forked,
                address=conversation_endpoint[0],
                csrf_token=conversation_endpoint[1],
            )
        created(forked)
        child = forked
        executable = process_executable(process.pid)
        bound = directory / 'checks' / hashlib.sha256(child.encode()).hexdigest()
        (bound / 'process.yml').write_text(yaml.safe_dump(
            {'pid': process.pid, 'executable': str(executable.resolve()) if executable else None}),
            encoding='utf-8')

        current = (session.get('models') or {}).get('currentModelId')
        if context['model'] != current:
            acp.call('session/set_model', {'sessionId': child, 'modelId': context['model']})
        if context['settings']['reasoning_effort']:
            acp.call('session/set_config_option', {'sessionId': child, 'configId': 'thought_level',
                                                   'value': context['settings']['reasoning_effort']})

        usage.prompted = True
        asked    = acp.send('session/prompt', {'sessionId': child, 'prompt': [{'type': 'text', 'text': text}]})
        deadline = time.monotonic() + CHECK_WAIT_SECONDS
        try:
            while result is None:
                answer = acp.response(asked, 0.1)
                if answer is not None:
                    if 'error' in answer:
                        raise ValueError(f"agy acp refused session/prompt: {answer['error']}")
                    result = answer.get('result') or {}
                    break
                if (accepted := receipt()) is not None:
                    # A newer Main input makes this snapshot stale: stop the checker, no verdict.
                    evidence['cancellation'] = accepted
                    outcome = 'cancelled'
                    acp.notify('session/cancel', {'sessionId': child})
                    ended = acp.response(asked, CANCEL_SECONDS)
                    evidence['cancel_answer'] = (ended or {}).get('result')
                    usage.usage = ((ended or {}).get('result') or {}).get('usage')
                    break
                if time.monotonic() > deadline:
                    acp.notify('session/cancel', {'sessionId': child})
                    raise TimeoutError(f'The completion checker gave no result within {CHECK_WAIT_SECONDS} s.')
        except KeyboardInterrupt:
            # Antigravity ended this hook: no verdict, no chat entry.
            acp.notify('session/cancel', {'sessionId': child})
            evidence['cancellation'] = {'reason': 'Antigravity ended the Stop hook.', 'at': time.time()}
            outcome = 'cancelled'
    except Exception as error:
        outcome, failure = 'error', str(error)
    finally:
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            pass
        _terminate(process)
        process.stdout.close()
        shutil.rmtree(workspace, ignore_errors=True)
        _cleanup_checker_session(
            agy,
            native_child,
            binding['session'],
            conversation_endpoint=conversation_endpoint,
        )
    if child is None:
        try:
            last = stderr.read_text(encoding='utf-8', errors='replace').strip().splitlines()[-1:]
        except OSError:
            last = []
        raise ValueError((failure or 'agy acp created no checker Session')
                         + (f' (stderr: {last[0][:300]})' if last else '') + '.')
    evidence['session'] = child
    if result is not None:
        usage.usage = result.get('usage')
        evidence['stop_reason'] = result.get('stopReason')
        if result.get('stopReason') != 'end_turn' and outcome == 'completed':
            outcome, failure = 'error', f"The checker turn ended {result.get('stopReason')!r}, not with a result."
    verdict = checker_verdict(''.join(usage.text))
    evidence['refused_permissions'] = list(acp.refused)
    if outcome == 'completed' and not verdict:
        kinds = ', '.join(sorted(set(acp.refused))) or 'none'
        outcome, failure = 'error', (f"The checker ended its turn ({evidence.get('stop_reason')!r}) without a verdict; "
                                     f'{len(acp.refused)} permission request(s) were refused (kinds: {kinds}).')
    if outcome == 'completed' and (accepted := receipt()) is not None:
        evidence['cancellation'] = accepted
        outcome = 'cancelled'
    current_boundary = completion_boundary(binding, context)
    if boundary is not None and current_boundary == boundary:
        evidence.update(boundary)
    elif boundary is not None and current_boundary is not None and outcome == 'completed':
        outcome = 'cancelled'
        evidence['cancellation'] = {'reason': 'Task facts changed during the completion check.'}
    return {**evidence, 'outcome': outcome, 'error': failure,
            'output': verdict if outcome == 'completed' else None,
            'native_usage': usage.usage, 'usage': usage.finish()}


def checker_verdict(text: str) -> str:
    """Return the checker's verdict text: its last fenced JSON block, else the whole text, stripped.

    A preamble before a fenced verdict is dropped; an empty result means no verdict.
    """
    blocks = VERDICT_FENCE.findall(text)
    return (blocks[-1] if blocks else text).strip()


def response(result: dict | None, continued: bool) -> dict:
    """Return the Stop hook's answer to agy, with the layered message kept beside it.

    ``actionable`` is ``{"decision": "continue", "reason": <message>}``, which
    keeps the same Main going. agy's documented Stop output has no field that
    shows a message while allowing the stop, so completed, waiting and error
    answer ``{}`` to agy; the message stays under ``message`` for the hook to
    record (it is never printed to agy). A cancelled check has neither.
    """
    from graphtraj.runtimes.codex.finalize import response as layered

    shown = layered(result, continued)
    if not shown:
        return {}
    if shown.get('decision') == 'block':
        return {'decision': 'continue', 'reason': shown['reason']}
    return {'message': shown.get('systemMessage') or shown.get('stopReason')}
