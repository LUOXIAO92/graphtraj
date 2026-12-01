"""The Antigravity workspace plugin's ``Stop`` command: the Main completion check, then the notice poke.

``python -P -m graphtraj.runtimes.antigravity.stop_hook --config <host
configuration>`` reads one agy ``Stop`` event on stdin and prints one JSON
object. Only a verified top-level Main conversation is checked. Before any
paid work it skips, and records why, a checker's own Session, a GraphTraj
member, an Antigravity subagent and a turn the user cancelled
(``terminationReason`` ``USER_CANCELED``).

agy shows ``{"decision": "continue", "reason": ...}`` to the same Main, which
goes on; every other answer is ``{}``, which allows the stop. agy's Stop has
no documented field that shows a message while allowing it, so the completed,
waiting and error messages are written to
``<runner>/main-sessions/antigravity-stop-messages.jsonl`` (and a checker's
full result to its ``checks/*/execution.yml``).

After the check the event goes to graftling's own hook command for ``Stop``
(the plugin's previous handler), which ends the turn for the host and pokes
the notice push, exactly as before.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from uuid import UUID

from graphtraj.execution.main_finalize import bind_session, check_main_finalize, session_binding
from graphtraj.runtimes.antigravity import RUNTIME
from graphtraj.runtimes.antigravity.finalize import CHECKER_ENV

# Every skipped Stop and every shown message without a channel to agy, one JSON line each.
SKIPS    = 'antigravity-stop-skips.jsonl'
MESSAGES = 'antigravity-stop-messages.jsonl'
# The native Stop fields kept per Main Stop (no message text).
EVENT_FIELDS = ('hookEventName', 'conversationId', 'transcriptPath', 'modelName', 'terminationReason',
                'continuationActive', 'fullyIdle', 'executionNum')
# Seconds graftling's own Stop handler may take (its plugin default).
FORWARD_SECONDS = 30


def _record(runner: Path, name: str, document: dict) -> None:
    """Append one JSON line beside the Main bindings; a denied write never changes the answer."""
    try:
        directory = runner / 'main-sessions'
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / name).open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'at': time.time(), 'pid': os.getpid(), **document},
                                    sort_keys=True, ensure_ascii=False) + '\n')
    except OSError:
        pass


def _skip(runner: Path, session: object, reason: str) -> dict:
    """Record one skipped Stop and allow it."""
    _record(runner, SKIPS, {'session': session, 'reason': reason})
    return {}


def non_main_reason(event: dict, runner: Path) -> str | None:
    """Why this Stop is not a verified top-level Main's, or None.

    Each test can only withhold Main; none grants it.
    """
    from graphtraj.execution.runner_status import launched_by_agents, process_caller_alias
    from graphtraj.runtimes.claude.stop_hook import _recorded

    session = event.get('conversationId')
    if os.environ.get(CHECKER_ENV):
        return 'this agy is a completion checker.'
    if 'GRAFTLING_CONNECTION' in os.environ or 'GRAPHTRAJ_CLI_CONNECTION' in os.environ or launched_by_agents():
        return 'this agy runs as a GraphTraj member.'
    root, parent = event.get('rootConversationId'), event.get('parentConversationId')
    if (root not in (None, '') and root != session) or parent not in (None, ''):
        return 'an Antigravity subagent conversation is not Main.'
    if event.get('lastUserInput') == '':
        return 'a conversation without user input (an Antigravity subagent) is not Main.'
    if event.get('terminationReason') == 'USER_CANCELED':
        return 'the user cancelled this turn.'
    managed = process_caller_alias(runner, os.getpid())
    if managed is not None:
        return f'process ownership resolved to managed Agent {managed}.'
    if isinstance(session, str):
        recorded = _recorded(runner, session, RUNTIME)
        if recorded == 'checker':
            return f'conversation {session} is a recorded completion checker.'
        if recorded == 'member':
            return f'conversation {session} is a recorded GraphTraj member.'
    return None


def native_event(event: dict, project: Path) -> dict:
    """Route one agy Stop: skip every non-Main turn, check the verified Main's."""
    from graphtraj.workspace.runner_project import discover_project_root, discover_runner_directory

    root    = discover_project_root(project)
    runner  = discover_runner_directory(root)
    session = event.get('conversationId')
    reason  = non_main_reason(event, runner)
    if reason is not None:
        return _skip(runner, session, reason)
    if not isinstance(session, str) or str(UUID(session)) != session:
        raise ValueError('Stop did not identify its conversation.')
    binding = session_binding(root, RUNTIME, session)
    if not binding.is_file():
        # As for Claude Code: the first verified Stop associates the conversation.
        bind_session({'runtime': RUNTIME, 'session': session, 'runner': str(runner),
                      'transcript_path': event.get('transcriptPath')}, root)
    _record(runner, 'antigravity-stop-events.jsonl',
            {key: event.get(key) for key in EVENT_FIELDS if key in event})
    return check_main_finalize(binding, event)


def answer(raw: str, project: Path) -> dict:
    """Handle one event; a failure is a visible error message, never a verdict."""
    try:
        try:
            event = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ValueError(f'agy hook stdin ({len(raw)} characters) is not a Stop event JSON: {error}') from None
        if not isinstance(event, dict):
            raise ValueError('Invalid agy Stop event.')
        return native_event(event, project)
    except KeyboardInterrupt:
        raise
    except Exception as error:
        from graphtraj.runtimes.antigravity.finalize import response
        from graphtraj.runtimes.runtime_adapter import CheckUsage

        return response({'status': 'error', 'reason': f'Completion hook failed: {error}',
                         'nodes': [], 'usage_summary': CheckUsage().summary()}, False)


def output(document: dict, project: Path, raw: str) -> dict:
    """Return what agy reads; record a message agy has no field for."""
    if 'message' not in document:
        return document
    from graphtraj.workspace.runner_project import discover_runner_directory

    try:
        session = json.loads(raw).get('conversationId')
    except (ValueError, AttributeError):
        session = None
    _record(discover_runner_directory(project), MESSAGES, {'session': session, 'message': document['message']})
    return {}


def forward(raw: str, config: Path) -> None:
    """Give the event to graftling's own Stop handler: it ends the turn for the host and pokes the notice push."""
    from graphtraj.runtimes.antigravity.host import graftling_hook_argv

    try:
        subprocess.run([*graftling_hook_argv(config), 'Stop'], input=raw.encode('utf-8'),
                       capture_output=True, timeout=FORWARD_SECONDS)
    except (OSError, subprocess.SubprocessError) as error:
        print(f'graftling Stop hook failed: {type(error).__name__}: {error}', file=sys.stderr)


def main() -> None:
    """Read one agy Stop event; print the answer agy reads; always exit 0 unless agy ends the hook.

    SIGTERM becomes KeyboardInterrupt so a running checker is cancelled and
    recorded without a message.
    """
    from graphtraj.runtimes.antigravity.host import read_configuration

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--config', type=Path, required=True)
    options = parser.parse_args()

    def interrupted(signum: int, frame: object) -> None:
        """Preserve a host cancellation instead of interpreting it as an error."""
        raise KeyboardInterrupt

    raw = sys.stdin.read()
    previous = signal.signal(signal.SIGTERM, interrupted)
    try:
        try:
            _, project, _ = read_configuration(options.config)
        except ValueError as error:
            # No project to record in: the reason goes to the hook's stderr; the stop is allowed.
            print(f'Completion hook failed: {error}', file=sys.stderr)
            reply = {}
        else:
            reply = output(answer(raw, project), project, raw)
    except KeyboardInterrupt:
        raise SystemExit(130)
    finally:
        signal.signal(signal.SIGTERM, previous)
    forward(raw, options.config)
    sys.stdout.write(json.dumps(reply, ensure_ascii=False) + '\n')
    sys.stdout.flush()


if __name__ == '__main__':
    main()
