"""The Antigravity Main host's side of the Runtime Adapter: notices, approvals and the completion check.

Antigravity is never a child Runtime, so every child operation is refused.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from graphtraj.runtimes.antigravity import HOST_ONLY
from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError, current_recovery_reviewer, finalize_usage


def child_refused(*args: object, **kwargs: object) -> Any:
    """Refuse preparing or running Antigravity as a child Runtime."""
    raise RuntimeAdapterError('unsupported-runtime', HOST_ONLY)


class AntigravityRuntimeAdapter:
    """Deliver notices to, take approvals from, and check the turn ends of a verified Antigravity Main."""

    preflight_runtime_context = staticmethod(child_refused)
    managed_execution         = staticmethod(child_refused)
    finalize_usage            = staticmethod(finalize_usage)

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
