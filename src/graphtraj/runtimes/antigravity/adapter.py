"""The Antigravity Runtime Adapter: Runner members on ``agy acp``, and the Main host's side.

The Main host's side delivers notices, takes approvals and runs the completion check.

A member runs graftling's ``agy acp`` execution through
:class:`~graphtraj.runtimes.antigravity.managed_session.AntigravityManagedExecution`;
Task-free children reuse :meth:`AntigravityRuntimeAdapter.preflight_runtime_context`.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

from graftling import AgentsError
from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError, current_recovery_reviewer, finalize_usage


class AntigravityContext:
    """A frozen, credential-free ``agy acp`` launch request; agy keeps its own login."""

    runtime = 'antigravity'

    def __init__(self, request: dict, role: str) -> None:
        """Keep a detached copy, so preparation and recovery cannot change an earlier launch."""
        self.request = copy.deepcopy(request)
        self.role    = role

    def finalize(self) -> AntigravityContext:
        """Return the validated Context; nothing starts at preparation."""
        return self

    def launch_document(self) -> dict:
        """Return the launch request; it holds no credential."""
        return {'runtime': self.runtime, 'adapter_request': copy.deepcopy(self.request), 'connection': {}}

    def evidence_document(self) -> dict:
        """Disclose the effective model and agy settings, and the missing read-only mode."""
        return {'runtime': self.runtime, 'effective_role': self.role,
                'model': self.request.get('model'), 'reasoning_effort': self.request.get('reasoning_effort'),
                'mode': self.request.get('mode'), 'arguments': list(self.request.get('arguments') or []),
                'auto_review': {'requested': 'default', 'native': 'unavailable',
                                'reason': 'agy asks before each shell command and MCP tool call; '
                                          'the parent answers each request.'}}

    def session_document(self) -> dict:
        """Return the same request for native Session operations."""
        return self.launch_document()

    def runtime_environment(self) -> Mapping[str, str]:
        """agy uses its own login; no credential is resolved here."""
        return {}


class AntigravityRuntimeAdapter:
    """Prepare and run Antigravity members; serve notices, approvals and turn-end checks to an Antigravity Main."""

    finalize_usage = staticmethod(finalize_usage)

    def preflight_runtime_context(
        self,
        *,
        harness_root: Path,
        git_common_directory: Path,
        role: Any,
        worktree: Path,
        evidence: Path,
        requested_skills: tuple[str, ...],
        report_files: tuple[Path, ...] = (),
    ) -> AntigravityContext:
        """Check the role and agy through graftling and freeze the launch request; nothing starts."""
        from graphtraj.runtimes.antigravity.child import launch_request

        if requested_skills:
            raise RuntimeAdapterError('ROLE_CONFIG_UNSUPPORTED', 'Antigravity uses its own Skill discovery.')
        for path in report_files:
            if path.is_absolute() or '..' in path.parts or path.parts[:1] != ('.state',):
                raise RuntimeAdapterError('ROLE_CONFIG_INVALID', 'Reports must be assigned inside .state.')
        try:
            request = launch_request(role, worktree, harness_root)
        except AgentsError as error:
            raise RuntimeAdapterError(error.code, error.message) from None
        request['reports'] = [str(path) for path in report_files]
        return AntigravityContext(request, role.name)

    def managed_execution(
        self,
        request: dict,
        prompt: str,
        session_directory: Path,
        session_started: Any,
        context_evidence: dict,
        *,
        trace_file: Path,
        expected_session: str | None = None,
        session_created: Any,
    ) -> Any:
        """Construct one unstarted member execution; its Session reaches both Worker callbacks."""
        from graphtraj.runtimes.antigravity.managed_session import runner_execution

        return runner_execution(request, prompt, session_directory, session_started, session_created,
                                expected_session)

    def read_session_identity(self, session_directory: Path) -> str:
        """Read the native Session the member's execution recorded."""
        from graphtraj.runtimes.antigravity.managed_session import read_session

        try:
            return read_session(session_directory)
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise RuntimeAdapterError('RUNTIME_SESSION_MISSING', 'The agy Session is unavailable.') from error

    def recovery_environment(self, connection: Mapping[str, Any]) -> Mapping[str, str]:
        """Recovery needs no credential: agy keeps its own login."""
        if connection:
            raise RuntimeAdapterError('RUNTIME_REQUEST_INVALID', 'Unexpected antigravity connection settings.')
        return {}

    def recover_report_files(self, request: Mapping[str, Any], evidence: Path) -> tuple[str, ...]:
        """Recover the original report assignments."""
        return tuple(request['reports'])

    def refresh_report_paths(
        self,
        request: Mapping[str, Any],
        *,
        worktree: Path,
        evidence: Path,
        report_files: tuple[Path, ...],
        role: str,
        reports_only: bool = False,
        session_directory: Path | None = None,
    ) -> dict:
        """Refresh the report assignments; a reports-only resume runs in agy's ``default`` mode.

        agy has no read-only mode. Runner's restriction text tells the member
        to report only; in ``default`` mode agy asks the parent before each
        edit and command, so the parent's replies are what holds it to that.
        """
        if str(worktree) != request['worktree_path']:
            raise RuntimeAdapterError('RUNTIME_REQUEST_INVALID', 'An antigravity resume cannot change workspace.')
        refreshed = {**copy.deepcopy(dict(request)), 'reports': [str(path) for path in report_files]}
        if reports_only:
            refreshed['mode'] = 'default'
        return refreshed

    def operation_total(self, trace_file: Path, session: str) -> int:
        """Count the tool calls in the member's Session archive (the project's data root)."""
        from graftling.sessions import find_session
        from graphtraj.interfaces.agents import swarm_root
        from graphtraj.workspace.runner_project import discover_project_root

        store = find_session(swarm_root(discover_project_root(Path(trace_file).parent)), session)
        if store is None:
            return 0
        return sum(1 for event in store.events() if event['type'] == 'tool/call')

    def current_execution_diagnostic(
        self,
        session_directory: Path,
        trace_file: Path,
        stderr_offset: int,
        trace_offset: int,
    ) -> str:
        """Read the current execution's agy stderr only."""
        try:
            with (session_directory / 'stderr.log').open('rb') as stream:
                stream.seek(stderr_offset)
                return stream.read().decode('utf-8', errors='replace')
        except OSError:
            return ''

    # The Antigravity Main's completion check: the plugin's Stop hook and an agy acp checker.
    def verify_finalize_main(self, connection: dict) -> str:
        """Verify the conversation a trusted host call or Stop event names."""
        from graphtraj.runtimes.antigravity.finalize import verify_main

        return verify_main(connection)

    def finalize_hook(self, path: Path, binding: dict) -> dict:
        """Return the plugin's Stop handler that ``configuration --write`` delivers."""
        from graphtraj.runtimes.antigravity.finalize import hook

        return hook(path, binding)

    def finalize_event(self, binding: dict, event: dict) -> dict | None:
        """Confirm the bound Main's own Stop and fix its snapshot."""
        from graphtraj.runtimes.antigravity.finalize import event_context

        return event_context(binding, event)

    def check_main_finalize(self, binding: dict, context: dict, prompt: str, created: Any) -> dict | None:
        """Reuse a valid result or run one agy acp checker."""
        from graphtraj.runtimes.antigravity.finalize import check

        return check(binding, context, prompt, created)

    def finalize_response(self, result: dict | None, continued: bool) -> dict:
        """agy's Stop answer: continue for actionable, else allow the stop and keep the message."""
        from graphtraj.runtimes.antigravity.finalize import response

        return response(result, continued)

    def end_stale_check(self, binding: dict, child: str) -> dict | None:
        """Stop a checker whose hook ended before recording it."""
        from graphtraj.runtimes.claude.finalize import end_stale_check

        return end_stale_check(binding, child)

    def current_host_connection(self) -> None:
        """The Main host supplies its connection per call, not this Adapter."""
        return None

    def send_host_event(self, connection: Mapping[str, Any], event: dict) -> dict:
        """Queue a notice in the project's durable queue (``main_continuity``) for this Main.

        The host pushes it into the idle conversation (``host.notice_push``),
        or the next ``subagents`` or ``tasks`` result carries it.
        """
        from graphtraj.execution.main_continuity import queue_host_notice

        return queue_host_notice(connection, event)

    def native_replacement_approval(self) -> Any:
        """Antigravity has approvals; this channel is never one, so it is unavailable."""
        raise RuntimeAdapterError('native-approval-unavailable',
                                  'Antigravity native replacement approval is unavailable.')

    def native_recovery_approval(self, proposal: dict, cwd: Path) -> dict:
        """Use the host's MCP elicitation reviewer, or refuse."""
        reviewer = current_recovery_reviewer()
        if reviewer is None:
            raise RuntimeAdapterError('native-approval-unavailable',
                                      'Antigravity native recovery approval is unavailable.')
        return reviewer(proposal)
