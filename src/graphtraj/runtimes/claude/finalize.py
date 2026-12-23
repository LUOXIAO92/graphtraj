"""Claude Code Stop carrier and native fork checker for one bound Main (655).

The turn end is Claude Code's own ``Stop`` command hook; ``SubagentStop`` is a
separate event this hook is not registered for, so native subagents never
reach it. The checker is a native fork of the Main Session
(``claude -p --resume <Main> --fork-session``) with the turn's actual model,
reasoning effort and permission mode read from the Main's native transcript,
and Main's own environment, so its provider and login are Main's. The fork
copies the transcript as it is when the check starts: a fixed snapshot.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Callable
from uuid import UUID

from graphtraj.runtimes.runtime_adapter import CheckUsage

# Above the checker wait, below the hook's own deadline (HOOK_TIMEOUT_SECONDS).
CHECK_WAIT_SECONDS = 570
# Claude Code's command hook timeout, in seconds; its default is shorter.
HOOK_TIMEOUT_SECONDS = 600
HOOK_MODULE = 'graphtraj.runtimes.claude.stop_hook'
STATUS_MESSAGE = 'GraphTraj: checking task completion'
# Set only in the checker's own environment. It can withhold a check, never grant one.
CHECKER_ENV = 'GRAPHTRAJ_CLAUDE_FINALIZE_CHECKER'
# graftling.notice_text's title line: a member notice the Claude mod submitted.
NOTICE_TITLE = re.compile(r'^\[Graftling notice from .+\]$')
# Claude Code's provider switches; the checker inherits whichever Main has.
PROVIDERS = (('CLAUDE_CODE_USE_BEDROCK', 'bedrock'), ('CLAUDE_CODE_USE_VERTEX', 'vertex'),
             ('CLAUDE_CODE_USE_FOUNDRY', 'foundry'))
# Claude Code's markers of a running parent session; the fork is a session of its own.
NESTING = ('CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT')
# Claude Code 2.1.330's help also lists `manual` (655 real run).
PERMISSION_MODES = ('default', 'acceptEdits', 'plan', 'auto', 'dontAsk', 'bypassPermissions', 'manual')
# Appended to the shared prompt: how this forked checker reaches Task state.
ACCESS_NOTE = """
This checker is a forked Claude Code process. The project's `graphtraj` MCP entry
belongs to Main's process and refuses calls from this one, so do not call it.
Read Task state with your read tools: the light index `{state}/task-index.json`,
each `{state}/tasks/<task>/task.yml` (its `current_definition` names the current
definition file under `definitions/`) and that Task's reports, or with
`{graphtraj} task graph` (add `--task-id <id>` or `--details <id>`) if your
permissions allow running it. Your final message is only the JSON object.
"""


def quoted(path: str, windows: bool | None = None) -> str:
    """Quote an executable path as one word of a hook command line.

    POSIX shells get shell quoting. On native Windows Claude Code runs hook
    commands through its Bash, so the path is written with forward slashes in
    double quotes, which that Bash and cmd both read as one word.
    """
    if os.name == 'nt' if windows is None else windows:
        return f'"{PureWindowsPath(path).as_posix()}"'
    return shlex.quote(path)


def hook_command(python: str | None = None, windows: bool | None = None) -> str:
    """Return the Stop hook command line for this interpreter."""
    return f'{quoted(python or sys.executable, windows)} -m {HOOK_MODULE}'


def graphtraj_cli() -> str:
    """Return this installation's ``graphtraj`` command for the checker's note."""
    script = Path(sys.executable).with_name('graphtraj.exe' if os.name == 'nt' else 'graphtraj')
    return quoted(str(script)) if script.exists() else 'graphtraj'


def is_hook_entry(entry: object) -> bool:
    """Whether one ``hooks.Stop`` or ``hooks.SessionEnd`` matcher entry is this hook (any interpreter)."""
    return (isinstance(entry, dict) and isinstance(entry.get('hooks'), list)
            and any(isinstance(hook, dict) and isinstance(hook.get('command'), str)
                    and HOOK_MODULE in hook['command'] for hook in entry['hooks']))


def hook(path: Path, binding: dict) -> dict:
    """Return the settings ``hooks`` material without installing or trusting it.

    ``Stop`` runs the check; ``SessionEnd`` drops a pending delayed check.
    """
    return {'hooks': {
        'Stop': [{'hooks': [{
            'type': 'command', 'command': hook_command(),
            'timeout': HOOK_TIMEOUT_SECONDS, 'statusMessage': STATUS_MESSAGE,
        }]}],
        'SessionEnd': [{'hooks': [{'type': 'command', 'command': hook_command()}]}],
    }}


def settings_hooks(existing: object) -> dict:
    """Return ``hooks`` for ``.claude/settings.local.json`` keeping the user's other entries.

    Every other event and every other Stop or SessionEnd entry stays as it
    is; an earlier copy of this hook is replaced, so a re-run adds exactly one.
    """
    hooks = dict(existing) if isinstance(existing, dict) else {}
    for event, ours in hook(Path(), {})['hooks'].items():
        entries = hooks.get(event) if isinstance(hooks.get(event), list) else []
        hooks[event] = [entry for entry in entries if not is_hook_entry(entry)] + ours
    return hooks


def _records(path: Path, end: int | None = None) -> tuple[list[dict], int]:
    """Read complete JSONL records up to ``end`` (default: the last newline).

    A partly written last line is not read; any other unreadable line raises.
    """
    with Path(path).open('rb') as stream:
        data = stream.read() if end is None else stream.read(end)
    size = data.rfind(b'\n') + 1
    records = []
    for line in data[:size].splitlines():
        if line.strip():
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError('A Claude transcript record is not an object.')
            records.append(record)
    return records, size


def _text(record: dict) -> str | None:
    """Return a user record's prompt text, or None for tool results."""
    content = record.get('message', {}).get('content') if isinstance(record.get('message'), dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        if any(isinstance(part, dict) and part.get('type') == 'tool_result' for part in content):
            return None
        return '\n'.join(part.get('text', '') for part in content
                         if isinstance(part, dict) and part.get('type') == 'text')
    return None


def _prompt(record: dict) -> bool:
    """Whether a record is real input that starts or joins a Main turn."""
    return record.get('type') == 'user' and not record.get('isMeta') and _text(record) is not None


def _notice(record: dict) -> bool:
    """Whether a user record holds only member notices the Claude mod submitted."""
    text = _text(record) if record.get('type') == 'user' else None
    lines = [line for line in (text or '').splitlines() if line.strip()]
    return bool(lines) and NOTICE_TITLE.match(lines[0]) is not None


def _stop_hook_feedback(record: dict) -> bool:
    """Whether a user record carries only GraphTraj's Stop hook continuation feedback."""
    text = _text(record) if record.get('type') == 'user' else None
    if not isinstance(text, str):
        return False
    stripped = text.lstrip()
    return stripped.startswith('Stop hook feedback:') and 'Completion Check ·' in stripped


def user_input_watermark(binding: dict, context: dict) -> str | None:
    """Return a deterministic watermark of genuine user input up to this Stop snapshot.

    Pushed notices submitted by the Claude mod (including ``completion-check``
    wakeups) and Stop hook feedback records are excluded so self-wakeups never
    reset the identical pre-filter wakeup counter.
    """
    transcript = context.get('transcript_path')
    if not isinstance(transcript, str) or not transcript:
        return None
    try:
        records, _ = _records(Path(transcript), context.get('offset'))
    except (OSError, ValueError):
        return None
    digest = hashlib.sha256()
    count  = 0
    for record in records:
        if record.get('sessionId') not in (None, binding.get('session')):
            continue
        if _prompt(record) and not _notice(record) and not _stop_hook_feedback(record):
            count += 1
            entry = {'uuid': record.get('uuid'), 'promptId': record.get('promptId'), 'text': _text(record)}
            digest.update(json.dumps(entry, sort_keys=True, ensure_ascii=False).encode('utf-8') + b'\n')
    return f'{count}:{digest.hexdigest()}'


def provider(environment: dict | None = None) -> str:
    """Name Main's model provider from the environment the checker inherits."""
    environment = os.environ if environment is None else environment
    for name, label in PROVIDERS:
        if environment.get(name, '').strip().lower() in {'1', 'true', 'yes', 'on'}:
            return label
    base = environment.get('ANTHROPIC_BASE_URL')
    if base:
        from urllib.parse import urlsplit

        return 'anthropic-compatible:' + (urlsplit(base).hostname or 'unknown')
    return 'anthropic'


def _said(record: dict) -> str:
    """An assistant record's text parts, joined."""
    content = record.get('message', {}).get('content')
    return '\n'.join(part.get('text', '') for part in content if isinstance(part, dict)
                     and part.get('type') == 'text') if isinstance(content, list) else ''


# Claude Code can deliver Stop before the turn's final response is complete in the transcript file: in the
# real run (655 correction 2, Bx) the response record was created 0.12 s before the Stop yet absent or partly
# written when the hook read the file. A Stop whose event names a final response waits for it this long.
RESPONSE_WAIT_SECONDS = 5.0
RESPONSE_POLL_SECONDS = 0.1


def _own_records(path: Path, session: str) -> tuple[list[dict], int]:
    """The Session's complete transcript records (a partly written last line is not read) and their end offset.

    The transcript must belong to the Session and be its root conversation, not a sidechain.
    """
    records, size = _records(path)
    own = [record for record in records if record.get('sessionId') in (None, session)]
    if not any(record.get('sessionId') == session for record in own):
        raise ValueError('The Stop transcript does not belong to its Session.')
    if any(record.get('isSidechain') for record in own if record.get('type') in ('user', 'assistant')):
        raise ValueError('The Stop transcript is a sidechain, not a Main conversation.')
    return own, size


def current_turn(path: Path, session: str, last_message: str | None = None, wait: float = 0.0) -> dict:
    """Read the Stop turn's actual model, effort and permission mode from native records.

    The turn starts at the last real input; its last non-synthetic assistant
    response names the model Claude Code used and the effort it sent. When the
    Stop says the turn has a response (``last_message``, its
    ``last_assistant_message``), the file is read again every 0.1 s, up to
    ``wait`` seconds, until that final response is complete in it, so the
    checker's snapshot holds it. Without a response at the end of the wait, or
    at once when the Stop names none, it is a visible error, never a guess. A
    missing effort stays None (unknown), never a default.
    """
    deadline = time.monotonic() + (wait if last_message else 0.0)
    while True:
        own, size = _own_records(path, session)
        start =max((index for index, record in enumerate(own) if _prompt(record)), default=-1)
        responses = [record for record in own[start + 1:] if record.get('type') == 'assistant'
                     and isinstance(record.get('message'), dict)
                     and record['message'].get('model') not in (None, '<synthetic>')]
        # The final response, when the Stop names it; else any response of the turn.
        final = bool(responses) and (not last_message or _said(responses[-1]).strip() == last_message.strip())
        if final or (responses and time.monotonic() >= deadline):
            break
        if time.monotonic() >= deadline:
            waited = f' after waiting {wait:g} s for the response the Stop names' if last_message else ''
            raise ValueError(f'This Stop turn has no native model response{waited}; its actual model is unknown.')
        time.sleep(RESPONSE_POLL_SECONDS)
    last = responses[-1]
    prompt = own[start] if start >= 0 else {}
    effort = last.get('effort')
    return {'prompt': prompt.get('uuid'), 'prompt_id': prompt.get('promptId'),
            'model': last['message']['model'], 'requested_model': last.get('requestedModel'),
            'effort': effort if isinstance(effort, str) and effort else None,
            'permission_mode': prompt.get('permissionMode'), 'offset': size}


def verify_main(connection: dict) -> str:
    """Return the Session a trusted Claude host or Stop event names.

    A Stop event's transcript must be that Session's root conversation. The
    host connection was already associated by the trusted Claude mod.
    """
    session = connection.get('session')
    if not isinstance(session, str) or str(UUID(session)) != session:
        raise ValueError('Invalid Claude Code Session identity.')
    if connection.get('transcript_path'):
        # Ownership only: the turn's response may not be in the file yet (event_context awaits it).
        _own_records(Path(connection['transcript_path']), session)
    return session


def event_context(binding: dict, event: dict) -> dict | None:
    """Confirm Main's own Stop and fix its snapshot boundary and settings."""
    if event.get('hook_event_name') != 'Stop' or event.get('session_id') != binding['session']:
        return None
    if type(event.get('stop_hook_active')) is not bool:
        raise ValueError('Stop did not identify continuation state.')
    transcript = event.get('transcript_path')
    if not isinstance(transcript, str) or not Path(transcript).is_file():
        raise ValueError('Stop did not supply its native transcript.')
    # The Stop's own native fields name its final response (awaited if not yet in the file), effort and mode;
    # the event's effort and mode are preferred to the transcript's.
    text = lambda key: event.get(key) if isinstance(event.get(key), str) and event.get(key) else None
    turn = current_turn(Path(transcript), binding['session'], last_message=text('last_assistant_message'),
                        wait=RESPONSE_WAIT_SECONDS)
    mode = event.get('permission_mode') or turn['permission_mode']
    return {'turn': turn['prompt'] or f"offset:{turn['offset']}", 'continued': event['stop_hook_active'],
            'model': turn['model'], 'transcript_path': transcript, 'offset': turn['offset'],
            'settings': {'effort': text('effort') or turn['effort'], 'requested_model': turn['requested_model'],
                         'permission_mode': mode if mode in PERMISSION_MODES else None,
                         'provider': provider()}}


def new_input(context: dict) -> dict | None:
    """Return the first input Claude Code accepted after this Stop's snapshot.

    Claude Code records queued input as ``queue-operation`` ``enqueue`` and a
    submitted prompt as a ``user`` record. Either means a later Main turn, so
    a verdict for this snapshot is stale. Hook output records are neither.
    """
    path = Path(context['transcript_path'])
    with path.open('rb') as stream:
        stream.seek(context['offset'])
        data = stream.read()
    for line in data[:data.rfind(b'\n') + 1].splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if record.get('type') == 'queue-operation' and record.get('operation') == 'enqueue':
            return {'record': 'queue-operation', 'timestamp': record.get('timestamp')}
        if _prompt(record):
            return {'record': 'user', 'uuid': record.get('uuid'), 'timestamp': record.get('timestamp')}
    return None


def moved_on(context: dict, offset: int | None = None) -> bool:
    """Whether a later Main turn started after this Stop's snapshot.

    Input Claude Code accepted (typed, queued or a pushed notice) starts every
    later turn, so it alone shows one; ``offset`` is not needed.
    """
    return new_input(context) is not None


def completion_boundary(binding: dict, context: dict) -> dict[str, str] | None:
    """Fingerprint the snapshot and the facts supporting a release conclusion.

    As for Codex: an actionable result stays bound to the exact conversation;
    a completed or waiting release survives a later turn holding only assistant
    prose or a member notice, while user input, tool work, compaction, Task
    facts, member activity and the user pause invalidate it. Only user and
    assistant records count, so Claude Code's own bookkeeping and hook output
    records never make one end look like two.
    """
    from graphtraj.execution.main_finalize import boundary_facts

    try:
        records, _ = _records(Path(context['transcript_path']), context['offset'])
        digest = hashlib.sha256()
        waiting = hashlib.sha256()
        for record in records:
            if record.get('sessionId') not in (None, binding['session']) or record.get('type') not in ('user', 'assistant'):
                continue
            line = json.dumps(record, sort_keys=True).encode()
            digest.update(line)
            if record['type'] == 'user':
                if not _notice(record):
                    waiting.update(line)
            else:
                content = record.get('message', {}).get('content')
                work = [part for part in content if isinstance(part, dict) and part.get('type') == 'tool_use'] \
                    if isinstance(content, list) else []
                if work:
                    waiting.update(json.dumps(work, sort_keys=True).encode())
        facts = boundary_facts(binding)
        if facts is None:
            return None
        index, activities, member_facts = facts
        settings = context.get('settings', {})
        digest.update(json.dumps({
            'context': {key: value for key, value in context.items() if key != 'continued'},
            'summary_issue': binding['summary_issue'], 'tasks': index, 'agents': activities,
            'user_pause': binding.get('user_pause'),
        }, sort_keys=True).encode())
        waiting.update(json.dumps({
            'model': context['model'], 'settings': settings,
            'summary_issue': binding['summary_issue'],
            'tasks': {key: {field: value for field, value in node.items() if field != 'stamp'}
                      for key, node in index['tasks'].items()},
            'deliveries': index['deliveries'], 'revision': index['revision'],
            'agents': member_facts, 'user_pause': binding.get('user_pause'),
        }, sort_keys=True).encode())
        return {'completion_boundary': digest.hexdigest(), 'waiting_boundary': waiting.hexdigest()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


class ClaudeCheckUsage:
    """This check's usage from the checker's own stream-json events.

    Each API response is one message ID, counted once whatever number of
    content events repeat it. Input is that response's uncached, cache-written
    and cache-read input; cached is its cache-read part. Output includes
    thinking; reasoning is shown only where Claude Code reports thinking tokens
    for every response, otherwise it is unknown. Nothing inherited from Main's
    history is counted: the fork's stream carries only this check's responses.
    """

    def __init__(self) -> None:
        self.responses: dict[str, dict] = {}
        self.models: list[str] = []
        self.tools: set[str] = set()
        self.started = False

    def observe(self, event: dict) -> None:
        """Account one stream-json event of the checker."""
        if event.get('type') == 'system' and event.get('subtype') == 'init':
            self.started = True
        if event.get('type') != 'assistant' or not isinstance(event.get('message'), dict):
            return
        message = event['message']
        identity = message.get('id')
        usage = message.get('usage')
        if isinstance(identity, str) and isinstance(usage, dict):
            previous = self.responses.get(identity, {})
            # A later event of the same response never lowers its counters.
            self.responses[identity] = {key: usage.get(key) if not isinstance(previous.get(key), int)
                                        or (isinstance(usage.get(key), int) and usage[key] >= previous[key])
                                        else previous[key] for key in {*usage, *previous}}
        if isinstance(message.get('model'), str) and message['model'] not in self.models \
                and message['model'] != '<synthetic>':
            self.models.append(message['model'])
        for part in message.get('content') or []:
            if isinstance(part, dict) and part.get('type') == 'tool_use' and isinstance(part.get('id'), str):
                self.tools.add(part['id'])

    def response_evidence(self) -> list[dict]:
        """Each response's native input/cache/output facts, first response first."""
        return [{'id': identity, **{key: usage.get(key) for key in (
            'input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens', 'output_tokens')}}
            for identity, usage in self.responses.items()]

    def finish(self) -> CheckUsage:
        """Return the whole check's increments; a missing stream stays unknown."""
        if not self.started:
            return CheckUsage()
        if not self.responses:
            return CheckUsage(0, 0, 0, 0, len(self.tools), 0, 0)

        def known(key: str) -> list[int] | None:
            values = [usage.get(key) for usage in self.responses.values()]
            return values if all(isinstance(value, int) for value in values) else None

        uncached, written, read, output = (known(key) for key in (
            'input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens', 'output_tokens'))
        thinking = [usage.get('output_tokens_details', {}).get('thinking_tokens')
                    if isinstance(usage.get('output_tokens_details'), dict) else None
                    for usage in self.responses.values()]
        inputs = ([a + b + c for a, b, c in zip(uncached, written, read)]
                  if uncached is not None and written is not None and read is not None else None)
        return CheckUsage(
            input_tokens=sum(inputs) if inputs is not None else None,
            cached_input_tokens=sum(read) if read is not None else None,
            output_tokens=sum(output) if output is not None else None,
            reasoning_tokens=(sum(thinking) if all(isinstance(value, int) for value in thinking) else None),
            tool_calls=len(self.tools), model_requests=len(self.responses),
            largest_request_input_tokens=max(inputs) if inputs is not None else None,
        )


def _unfenced(text: object) -> object:
    """Return a final message without one surrounding Markdown code fence."""
    if not isinstance(text, str):
        return text
    match = re.fullmatch(r'\s*```(?:json)?\s*\n(.*?)\n\s*```\s*', text, re.DOTALL)
    return match.group(1) if match else text


def checker_executable(binding: dict) -> str:
    """Return the Claude CLI the project's trusted host configuration names.

    That is the CLI the Main host requires as its parent; without a host
    configuration, the official CLI the Adapter resolves.
    """
    from graphtraj.runtimes.claude.adapter import current_cli

    config = Path(binding['cwd']) / '.graphtraj' / 'claude-host' / 'config.json'
    try:
        claude = json.loads(config.read_text(encoding='utf-8'))['claude']
        if isinstance(claude, str) and Path(claude).is_absolute() and Path(claude).exists():
            return str(Path(claude).resolve())
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return current_cli()[0]


def checker_argv(executable: str, binding: dict, context: dict) -> list[str]:
    """Fork Main's Session with the turn's own model, effort and permission mode.

    The fork loads the same project settings, so Main's approval rules and
    its configured hooks and MCP entries apply unchanged; nothing is added.
    """
    settings = context['settings']
    argv = [executable, '--print', '--verbose', '--output-format', 'stream-json',
            '--resume', binding['session'], '--fork-session', '--model', context['model']]
    if settings.get('effort'):
        argv += ['--effort', settings['effort']]
    if settings.get('permission_mode'):
        argv += ['--permission-mode', settings['permission_mode']]
    return argv


def _terminate(process: subprocess.Popen) -> None:
    """Stop the checker and its own process group; confirm it exited."""
    if process.poll() is not None:
        return
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)],
                           capture_output=True, timeout=10)
        else:
            os.killpg(process.pid, signal.SIGTERM)
        process.wait(5)
    except (OSError, subprocess.SubprocessError):
        pass
    if process.poll() is None:
        if os.name == 'nt':
            process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass
        process.wait(5)


def end_stale_check(binding: dict, child: str) -> dict | None:
    """Stop a checker whose hook ended before recording it; return facts only if confirmed.

    Its process group was recorded when it was bound (``process.yml``); a
    process that no longer runs the recorded executable is not touched. The
    Antigravity checker (``agy acp``) records its process the same way.
    """
    import yaml
    from graphtraj.execution.main_finalize import session_binding
    from graphtraj.execution.runner_process import process_executable

    directory = (session_binding(Path(binding['cwd']), binding['runtime'], binding['session']).parent
                 / 'checks' / hashlib.sha256(child.encode()).hexdigest())
    path = directory / 'process.yml'
    if not path.is_file():
        return None
    recorded = yaml.safe_load(path.read_text(encoding='utf-8'))
    pid = recorded['pid']
    actual = process_executable(pid)
    if actual is None or str(actual.resolve()) != recorded['executable'] or os.name == 'nt':
        return None
    requested_at = time.time()
    os.killpg(pid, signal.SIGTERM)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process_executable(pid) is None:
            return {'terminated_pid': pid, 'requested_at': requested_at, 'confirmed_at': time.time()}
        time.sleep(0.1)
    return None


def pause_or_input(binding: dict, directory: Path, later_input: Callable[[], dict | None]) -> Callable[[], dict | None]:
    """Return ``receipt()``: accepted later input or an explicit owning-Main pause transition, else None.

    ``directory`` holds the Main binding ``session.yml``; ``later_input`` reads
    the Runtime's own record of input after the snapshot.
    """
    import yaml

    def receipt() -> dict | None:
        """Read accepted later input or an explicit owning-Main pause transition."""
        current = yaml.safe_load((directory / 'session.yml').read_text(encoding='utf-8'))
        default_pause = {'paused': False, 'revision': 0}
        if current.get('user_pause', default_pause) != binding.get('user_pause', default_pause):
            return {'reason': 'The owning Main changed the explicit user pause state.',
                    'user_pause': current.get('user_pause')}
        return later_input()

    return receipt


def decide_before_checker(
    binding: dict,
    context: dict,
    directory: Path,
    receipt: Callable[[], dict | None],
    boundary_of: Callable[[dict, dict], dict | None],
) -> tuple[bool, dict | None, dict | None]:
    """Settle a Stop without a checker when the shared rules allow it.

    The order is the Codex and Claude Code one: an explicit user pause allows
    the stop; a direct child's pending request or undecided result is
    actionable without a model; a valid earlier result for the same boundary
    is reused (completed/waiting once, never shown twice); later input
    cancels silently.

    Returns
    -------
    ``(decided, result, boundary)``: when ``decided`` the caller returns
    ``result`` as its check result; otherwise it runs a checker and keeps
    ``boundary`` (None when no reusable boundary exists) for its record.
    """
    import asyncio
    from graphtraj.execution.main_finalize_quiet import clear_prefilter_wakeups, prefilter_decision
    from graphtraj.runtimes.codex.finalize import _owned_request_result, previous_result

    zero = CheckUsage(0, 0, 0, 0, 0, 0, 0)
    if binding.get('user_pause', {}).get('paused') is True:
        return True, None, None  # Explicit user pause outranks notifications and pending results.
    gated = asyncio.run(_owned_request_result(binding))
    if gated:
        if receipt() is not None:
            return True, {'outcome': 'cancelled', 'decided_before_fork': True, 'usage': zero}, None
        return True, prefilter_decision(directory, binding, context, gated), None
    if gated is None:
        clear_prefilter_wakeups(directory)
    boundary = boundary_of(binding, context) if gated is None else None
    reused = previous_result(directory, boundary)
    if reused is not None:
        if receipt() is not None or boundary_of(binding, context) != boundary:
            return True, {'outcome': 'cancelled', 'decided_before_fork': True, 'usage': zero}, None
        if reused['status'] in ('completed', 'waiting'):
            return True, None, None  # Already displayed; no second verdict or wakeup.
        return True, {'outcome': 'completed', 'decided_before_fork': True, 'usage': zero,
                      'output': json.dumps(reused)}, None
    if (accepted := receipt()) is not None:
        return True, {'outcome': 'cancelled', 'decided_before_fork': True, 'usage': zero,
                      'cancellation': accepted}, None
    return False, None, boundary


def _cleanup_forked_session(child: str | None, binding: dict, context: dict) -> None:
    """Remove only this checker's distinct forked Claude session files, never Main's.

    Runs best-effort after the forked process has exited and its output/usage
    have been read. GraphTraj's own ``checks/<sha256>/`` evidence directory and
    Main's native ``<session>.jsonl`` transcript are never touched.
    """
    parent = binding.get('session')
    if (not isinstance(child, str) or not child or child == parent
            or Path(child).name != child or '/' in child or '\\' in child or child in ('.', '..')):
        return

    protected:   set[Path]  = set()
    search_dirs: list[Path] = []
    transcript = context.get('transcript_path')
    if isinstance(transcript, str) and transcript:
        transcript_path = Path(transcript)
        try:
            protected.add(transcript_path.resolve())
        except OSError:
            protected.add(transcript_path)
        try:
            if transcript_path.parent.is_dir():
                search_dirs.append(transcript_path.parent)
        except OSError:
            pass

    try:
        claude_home  = Path(os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))
        projects_dir = claude_home / 'projects'
        if projects_dir.is_dir():
            search_dirs.extend(entry for entry in projects_dir.iterdir() if entry.is_dir())
    except (OSError, RuntimeError):
        pass

    seen: set[Path] = set()
    for folder in search_dirs:
        try:
            resolved_folder = folder.resolve()
        except OSError:
            continue
        if resolved_folder in seen:
            continue
        seen.add(resolved_folder)

        fork_file = resolved_folder / f'{child}.jsonl'
        try:
            if fork_file.exists() and not fork_file.is_symlink():
                if fork_file.resolve() not in protected and fork_file.name != f'{parent}.jsonl':
                    fork_file.unlink(missing_ok=True)
        except OSError:
            pass

        side_dir = resolved_folder / child
        try:
            if side_dir.is_dir() and not side_dir.is_symlink():
                if side_dir.resolve() not in protected and side_dir.name != parent:
                    shutil.rmtree(side_dir, ignore_errors=True)
        except OSError:
            pass


def check(
    binding: dict,
    context: dict,
    prompt: str,
    created: Callable[[str], None],
) -> dict[str, Any] | None:
    """Reuse a still-valid result, or run one fixed-snapshot native fork."""
    import yaml
    from graphtraj.configuration.project_configuration import load_project_configuration
    from graphtraj.execution.main_finalize import session_binding

    directory = session_binding(Path(binding['cwd']), 'claude', binding['session']).parent
    zero = CheckUsage(0, 0, 0, 0, 0, 0, 0)
    receipt = pause_or_input(binding, directory, lambda: new_input(context))
    decided, early, boundary = decide_before_checker(binding, context, directory, receipt, completion_boundary)
    if decided:
        return early

    state = load_project_configuration(Path(binding['cwd'])).state
    executable = checker_executable(binding)
    argv = checker_argv(executable, binding, context)
    text = prompt + '\n' + ACCESS_NOTE.format(state=state.as_posix(), graphtraj=graphtraj_cli())
    # Main's own environment, so its provider, login and settings sources; only
    # Claude Code's markers of a running parent session are left out of the fork.
    environment = {key: value for key, value in os.environ.items() if key not in NESTING}
    environment[CHECKER_ENV] = binding['session']
    usage = ClaudeCheckUsage()
    evidence: dict[str, Any] = {
        'parent': binding['session'], 'parent_turn': context['turn'],
        'model': context['model'], 'provider': context['settings'].get('provider'),
        'effort': context['settings'].get('effort'),
        'permission_mode': context['settings'].get('permission_mode'),
        'requested_model': context['settings'].get('requested_model'),
        'executable': executable, 'snapshot_offset': context['offset'],
    }
    events: queue.Queue = queue.Queue()
    stderr = directory / 'checker-stderr.log'
    child:        str | None = None
    native_child: str | None = None
    result:       dict | None = None
    outcome, failure = 'completed', None
    with stderr.open('ab') as error_stream:
        process = subprocess.Popen(
            argv, cwd=binding['cwd'], env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=error_stream, start_new_session=os.name != 'nt',
            creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) if os.name == 'nt' else 0,
        )

    def read() -> None:
        """Forward each stream-json line; EOF ends the stream."""
        for line in process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                events.put(event)
        events.put(None)

    try:
        threading.Thread(target=read, daemon=True).start()
        try:
            process.stdin.write(text.encode('utf-8'))
            process.stdin.close()
        except OSError:
            pass  # A CLI that exited at once is reported below with its exit code.
        deadline = time.monotonic() + CHECK_WAIT_SECONDS
        try:
            while True:
                try:
                    event = events.get(timeout=0.1)
                except queue.Empty:
                    event = False
                if event is None:
                    break
                if event:
                    usage.observe(event)
                    if child is None and event.get('type') == 'system' and event.get('subtype') == 'init':
                        forked = event.get('session_id')
                        if forked == binding['session'] or not isinstance(forked, str) or not forked:
                            raise ValueError('The checker did not create a distinct native fork.')
                        native_child = forked
                        created(forked)
                        child = forked
                        bound = directory / 'checks' / hashlib.sha256(child.encode()).hexdigest()
                        (bound / 'process.yml').write_text(yaml.safe_dump(
                            {'pid': process.pid, 'executable': str(Path(executable).resolve())}), encoding='utf-8')
                    if event.get('type') == 'result':
                        result = event
                if (accepted := receipt()) is not None:
                    evidence['cancellation'] = accepted
                    outcome = 'cancelled'
                    break
                if time.monotonic() > deadline:
                    raise TimeoutError(f'The completion checker gave no result within {CHECK_WAIT_SECONDS} s.')
        except KeyboardInterrupt:
            # Claude Code ended this hook (Esc or its deadline): no verdict, no chat entry.
            evidence['cancellation'] = {'reason': 'Claude Code ended the Stop hook.', 'at': time.time()}
            outcome = 'cancelled'
        except Exception as error:
            outcome, failure = 'error', str(error)
    finally:
        if outcome == 'completed' and result is not None:
            try:
                process.wait(15)  # A finished checker closes its own MCP servers.
            except subprocess.TimeoutExpired:
                pass
        _terminate(process)
        process.stdout.close()
        _cleanup_forked_session(native_child, binding, context)
    if child is None:
        if outcome == 'cancelled':
            return {'outcome': 'cancelled', 'decided_before_fork': True, 'usage': zero, **{
                key: evidence[key] for key in ('cancellation',) if key in evidence}}
        try:
            last = stderr.read_text(encoding='utf-8', errors='replace').strip().splitlines()[-1:]
        except OSError:
            last = []
        raise ValueError(failure or 'The checker exited before creating its native fork (exit '
                         f'{process.returncode}' + (f'; stderr: {last[0][:300]}' if last else '') + ').')
    evidence['session'] = child
    evidence['checker_models'] = usage.models
    if outcome == 'completed':
        if result is None:
            outcome, failure = 'error', f'The checker exited without a result (exit {process.returncode}).'
        elif result.get('is_error') or result.get('subtype') != 'success':
            outcome, failure = 'error', f"The checker failed: {result.get('subtype')}: {result.get('result')}"
        elif any(model != context['model'] for model in usage.models):
            outcome, failure = 'error', (f"The checker ran on {', '.join(usage.models)}, "
                                         f"not Main's model {context['model']}.")
    if outcome == 'completed' and (accepted := receipt()) is not None:
        evidence['cancellation'] = accepted
        outcome = 'cancelled'
    current = completion_boundary(binding, context)
    if boundary is not None and current == boundary:
        evidence.update(boundary)
    elif boundary is not None and current is not None and outcome == 'completed':
        outcome = 'cancelled'
        evidence['cancellation'] = {'reason': 'Task facts changed during the completion check.'}
    return {**evidence, 'outcome': outcome, 'error': failure,
            'output': _unfenced(result.get('result')) if result else None,
            'num_turns': result.get('num_turns') if result else None,
            'usage': usage.finish(), 'response_usage': usage.response_evidence()}
