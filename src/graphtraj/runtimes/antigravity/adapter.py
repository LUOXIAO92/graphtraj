"""The Antigravity Main host's side of the Runtime Adapter: notices and approvals.

Task-free children run through graftling's driver (``AdapterDriver``), never
this Adapter, so a Runner member launch is refused.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from graphtraj.runtimes.antigravity import NOT_A_TASK_MEMBER
from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError, current_recovery_reviewer


def child_refused(*args: object, **kwargs: object) -> Any:
    """Refuse preparing or running Antigravity as a Runner Task member."""
    raise RuntimeAdapterError('unsupported-runtime', NOT_A_TASK_MEMBER)


class AntigravityRuntimeAdapter:
    """Deliver notices to, and take approvals from, a verified Antigravity Main."""

    preflight_runtime_context = staticmethod(child_refused)
    managed_execution         = staticmethod(child_refused)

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
