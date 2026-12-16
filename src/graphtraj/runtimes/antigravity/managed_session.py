"""GraphTraj's consumers of graftling's ``agy acp`` execution: Runner members and Task-free children.

Both reach ``subagents`` and ``tasks`` as GraphTraj's ``graphtraj`` server. A
Runner member's server is GraphTraj's own MCP entry on the hosted CLI
(``GRAPHTRAJ_CLI_CONNECTION``), as Pi and DSH members' are; a Task-free child
keeps graftling's channel with GraphTraj's ``tasks`` as an extra tool.
"""
from __future__ import annotations

from pathlib import Path
import threading
from typing import Callable, Mapping

import yaml

from graftling.antigravity import AntigravityExecution
from graphtraj.execution.runner_io import write_yaml_durably

# graftling stops agy's tree 30 s after session/cancel without an end; allow for the reaping.
INTERRUPT_SECONDS = 40


class AntigravityManagedExecution(AntigravityExecution):
    """One Runner member's ``agy acp`` execution, served by Runner's hosted CLI.

    ACP has no system prompt, so the role text in ``request['instructions']``
    leads the first prompt of a new Session; a resumed Session already holds it.
    """

    mcp_server  = 'graphtraj'
    independent = False

    def __init__(
        self,
        request: Mapping,
        prompt: str,
        directory: Path,
        created: Callable[[str, int], None],
        expected_session: str | None,
    ) -> None:
        """Keep the launch request; a Runner member also gets its archive and direct parent."""
        instructions = request.get('instructions')
        if instructions and expected_session is None:
            prompt = f'{instructions}\n\n{prompt}'
        super().__init__(request, prompt, directory, created, expected_session)
        self.done = threading.Event()
        if self.independent:
            return

        from graphtraj.execution.runner_control import notify_direct_parent
        from graphtraj.interfaces.agents import configured_archive, graphtraj_fields, mapped_task_ids

        root = Path(request['harness_root'])
        # The member's Session names its project, alias and Task, as DSH members' do.
        self.archive      = configured_archive(root)
        self.extra_fields = graphtraj_fields(str(root), self.directory.name, mapped_task_ids(self.directory))
        self.parent_notice = lambda details: notify_direct_parent(
            self.directory, f"agy asks to run {_tool_title(details)}; reply allow or deny.", details)

    def bind_connection(self):
        """Serve Runner's hosted CLI to this member; a Task-free child keeps graftling's channel."""
        if self.independent:
            return super().bind_connection()
        from graphtraj.interfaces.hosted_cli import cli_connection
        from graphtraj.runtimes.codex.managed_session import native_operation_features

        return cli_connection(Path(self.request['harness_root']), self.directory.name, native_operation_features())

    def connection_environment(self, address: str) -> dict:
        """Name the hosted CLI to GraphTraj's MCP entry for a Runner member."""
        if self.independent:
            return super().connection_environment(address)
        root = Path(self.request['harness_root']).resolve()
        return {'GRAPHTRAJ_CLI_CONNECTION': address, 'GRAPHTRAJ_HARNESS_ROOT': str(root)}

    def mcp_servers(self, address: str | None) -> list[dict]:
        """A Runner member's server runs GraphTraj's MCP entry, which alone reads the hosted CLI.

        ``-I`` keeps the member's writable Worktree, the server's working
        directory, off the import path.
        """
        servers = super().mcp_servers(address)
        if not self.independent:
            for server in servers:
                server['args'] = ['-I', '-m', 'graphtraj.interfaces.mcp']
        return servers

    def own_mcp_tools(self) -> frozenset[str]:
        """Return the tool names exposed on this execution's controlled ``graphtraj`` MCP server."""
        return frozenset({'subagents', 'tasks'})

    def record_process(self, pid: int, outcome: dict | None = None) -> None:
        """Publish a Runner member's process facts through the Worker's observer."""
        if self.independent:
            return
        from graphtraj.runtimes.runtime_adapter import record_runtime_process

        record_runtime_process(pid, outcome)

    def run(self) -> dict:
        """Run the execution to its end, then let a waiting interrupt return."""
        try:
            return super().run()
        finally:
            self.done.set()

    def operate(self, request: dict) -> dict:
        """Apply one Worker operation to this exact Session and execution.

        ``status``, ``requests``, ``send``, ``reply`` and ``interrupt``; an
        interrupt returns once agy has ended the execution (``session/cancel``
        and graftling's 30 s bound), as Pi's does.
        """
        from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError

        if (request.get('session'), request.get('execution_id')) != (self.session, self.execution_id):
            raise RuntimeAdapterError('operation-failed', 'This antigravity execution is not owned.')
        operation = request.get('operation')
        if operation == 'status':
            return {'activity': 'running', **({'waiting_for': 'runtime-request'} if self.requests() else {})}
        if operation == 'requests':
            return {'requests': self.requests()}
        if operation == 'send':
            self.deliver(request['instruction'])
            return {}
        if operation == 'reply':
            return self.reply(request.get('request_token'), request.get('response') or {})
        if operation != 'interrupt':
            raise RuntimeAdapterError('invalid-input', 'Unknown antigravity operation.')
        self.terminate()
        if not self.done.wait(INTERRUPT_SECONDS):
            raise RuntimeAdapterError('operation-failed', 'agy has not ended the interrupted execution yet.',
                                      terminal_confirmed=False)
        return {}


class AntigravityChildExecution(AntigravityManagedExecution):
    """A Task-free child's execution: graftling's channel, named ``graphtraj`` like other children."""

    independent = True


def runner_execution(
    request: Mapping,
    prompt: str,
    directory: Path,
    started: Callable[[str, int], None],
    created: Callable[[str, int], None],
    expected_session: str | None,
) -> AntigravityManagedExecution:
    """Build a Runner member's execution whose bound Session reaches both Worker callbacks.

    The Session is written to ``session.yml`` first, so the Adapter can read
    the member's identity for a later resume.
    """
    def bound(session: str, pid: int) -> None:
        """Record the Session, bind it for Runner, then acknowledge it."""
        write_yaml_durably(Path(directory) / 'session.yml', {'session': session, 'runtime': 'antigravity'})
        created(session, pid)
        started(session, pid)

    return AntigravityManagedExecution(request, prompt, directory, bound, expected_session)


def read_session(directory: Path) -> str:
    """The native Session a member's execution recorded."""
    return yaml.safe_load((Path(directory) / 'session.yml').read_text(encoding='utf-8'))['session']


def _tool_title(details: Mapping) -> str:
    """The tool agy asks about, as its permission request names it."""
    call = (details.get('params') or {}).get('toolCall') or {}
    return str(call.get('title') or call.get('name') or 'a tool')
