"""Claude Code command Stop hook; input comes from the owning native turn end (655).

Only a verified Main runs the completion check. Before any paid work the hook
skips, and records why: the checker's own fork, a GraphTraj member, a child the
``subagents`` tool started, or a native subagent. A native subagent's turn ends
with ``SubagentStop``, which this hook is not registered for.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path
from uuid import UUID

import yaml

from graphtraj.execution.main_finalize import bind_session, check_main_finalize, session_binding
from graphtraj.runtimes.claude.finalize import CHECKER_ENV

# Every skipped Stop, one JSON line each, beside the Main bindings.
SKIPS = 'claude-stop-skips.jsonl'
# The native Stop fields kept per Main Stop (no message text).
EVENT_FIELDS = ('hook_event_name', 'session_id', 'transcript_path', 'cwd', 'permission_mode', 'stop_hook_active')


def _recorded(runner: Path, session: str, runtime: str = 'claude') -> str | None:
    """Name the Runner record that makes ``session`` of ``runtime`` a checker or a member, if any."""
    from graphtraj.execution.runner_status import retained_session_directories

    for path in (runner / 'main-sessions').glob('*/checks/*/session.yml'):
        child = yaml.safe_load(path.read_text(encoding='utf-8'))
        if child.get('runtime') == runtime and child.get('session') == session:
            return 'checker'
    for directory in [*(runner / 'sessions').glob('*'), *retained_session_directories(runner)]:
        try:
            recorded = yaml.safe_load((directory / 'session.yml').read_text(encoding='utf-8'))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(recorded, dict) and recorded.get('session') == session:
            return 'member'
    return None


def _skip(runner: Path, session: object, reason: str) -> dict:
    """Record one skipped Stop, then show why without continuing that turn."""
    try:
        directory = runner / 'main-sessions'
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / SKIPS).open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'at': time.time(), 'session': session, 'pid': os.getpid(),
                                     'reason': reason}, sort_keys=True) + '\n')
    except OSError:
        pass  # A member's sandbox may deny the Runner records; the skip itself stands.
    return {'systemMessage': f'Completion check skipped: {reason}'}


def native_event(event: dict, project_root: Path | None = None) -> dict:
    """Route one native Stop: skip every non-Main turn, check the verified Main's.

    A ``SessionEnd`` only drops that Session's pending delayed check.
    """
    from graphtraj.execution.runner_status import launched_by_agents, process_caller_alias
    from graphtraj.workspace.runner_project import discover_project_root, discover_runner_directory

    if event.get('hook_event_name') not in ('Stop', 'SessionEnd'):
        return {}
    root = discover_project_root(project_root if project_root is not None else Path(event['cwd']))
    runner = discover_runner_directory(root)
    session = event.get('session_id')
    if event['hook_event_name'] == 'SessionEnd':
        # The Session ended: its pending delayed check, if any, never runs.
        if isinstance(session, str) and str(UUID(session)) == session:
            from graphtraj.execution.main_finalize_quiet import cancel

            binding = session_binding(root, 'claude', session)
            if binding.is_file():
                cancel(binding, 'The Main Session ended.')
        return {}
    # Each test below can only withhold Main; none grants it.
    if os.environ.get(CHECKER_ENV):
        return _skip(runner, session, 'this Claude Code is a completion checker fork.')
    if event.get('agent_id'):
        return _skip(runner, session, 'a native subagent turn is not Main.')
    managed = process_caller_alias(runner, os.getpid())
    if managed is not None:
        return _skip(runner, session, f'process ownership resolved to managed Agent {managed}.')
    if launched_by_agents():
        return _skip(runner, session, 'this Claude Code runs as a child the subagents tool started.')
    if not isinstance(session, str) or str(UUID(session)) != session:
        raise ValueError('Stop did not identify its native Session.')
    recorded = _recorded(runner, session)
    if recorded == 'checker':
        return _skip(runner, session, f'Session {session} is a recorded completion checker.')
    if recorded == 'member':
        return _skip(runner, session, f'Session {session} is a recorded GraphTraj member.')
    binding = session_binding(root, 'claude', session)
    if not binding.is_file():
        # Claude Code has no entry event this host observes; the first verified
        # Stop associates the Session, its transcript proving the root conversation.
        connection = {'runtime': 'claude', 'session': session, 'runner': str(runner),
                      'transcript_path': event.get('transcript_path')}
        bind_session(connection, root, activity_source=event.get('transcript_path'))
    _retain(binding.parent, event)
    return check_main_finalize(binding, event)


def _retain(directory: Path, event: dict) -> None:
    """Keep each Main Stop's native facts, so every checker launch has its Stop beside it."""
    try:
        with (directory / 'stop-events.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({**{key: event.get(key) for key in EVENT_FIELDS if key in event},
                                     'received_at': time.time(), 'pid': os.getpid()}, sort_keys=True) + '\n')
    except OSError:
        pass  # Evidence only; never changes the check.


def main() -> None:
    """Read one native hook event; write only a valid Claude Code Stop response.

    SIGTERM becomes KeyboardInterrupt so a running checker is stopped and the
    check is recorded as cancelled without a chat entry.
    """
    def interrupted(signum: int, frame: object) -> None:
        """Preserve a host cancellation instead of interpreting it as an error."""
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, interrupted)
    try:
        print(json.dumps(_main(sys.stdin.read()), ensure_ascii=False))
    except KeyboardInterrupt:
        raise SystemExit(130)
    finally:
        signal.signal(signal.SIGTERM, previous)


def _main(raw: str) -> dict:
    """Handle one event; a failure is a visible error, never a verdict."""
    try:
        try:
            event = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ValueError(f'Claude Code hook stdin ({len(raw)} characters) is not a lifecycle event JSON: '
                             f'{error}') from None
        if not isinstance(event, dict):
            raise ValueError('Invalid native lifecycle event.')
        return native_event(event)
    except KeyboardInterrupt:
        raise
    except Exception as error:
        from graphtraj.runtimes.codex.finalize import response
        from graphtraj.runtimes.runtime_adapter import CheckUsage

        return response({'status': 'error', 'reason': f'Completion hook failed: {error}',
                         'nodes': [], 'usage_summary': CheckUsage().summary()}, False)


if __name__ == '__main__':
    main()
