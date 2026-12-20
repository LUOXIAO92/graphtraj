"""Zero-side-effect review pre-building and snapshot matching for Antigravity Main.

Antigravity's workspace plugin runs ``PreToolUse`` synchronously before a tool
call executes and supports ``{"decision": "force_ask", "reason": <text>}``
across CLI, Remote Control, Desktop App and IDE. This module builds the exact
review proposal for all six human-reviewed Main operations without claiming
``main_continuity``, consuming ``main_notices`` or writing any file, and
normalizes proposals for fail-closed comparison at ``tools/call`` time.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from graftling import AgentsError, ValidationErrors, validate_envelope, validate_request
from graphtraj.configuration.project_configuration import ProjectConfigurationError, runner_directory
from graphtraj.execution.runner_connection import parent_connection
from graphtraj.execution.runner_models import RunnerError
from graphtraj.execution.runner_status import runtime_caller
from graphtraj.interfaces.gateway import argument_errors, read_arguments_file
from graphtraj.interfaces.mcp import format_review_message
from graphtraj.runtimes.antigravity import RUNTIME
from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError


# The six (tool, feature) pairs whose Main execution can require human review.
REVIEWED_OPERATIONS = frozenset({
    ('tasks', 'approved_recovery'),
    ('tasks', 'task_extend_budget'),
    ('tasks', 'role_organization'),
    ('tasks', 'runtime_connections'),
    ('subagents', 'retire'),
    ('tasks', 'replace'),
})

def proposal_snapshot(proposal: dict[str, Any]) -> dict[str, Any]:
    """Return the normalized ``request``, ``before`` and ``after`` snapshot of one proposal.

    ``runtime_connections`` carries ``scope`` and ``path`` instead of a
    ``request`` mapping, matching :func:`graphtraj.interfaces.mcp.format_review_message`.
    """
    reviewed = proposal.get('request', {'scope': proposal.get('scope'), 'path': proposal.get('path')})
    return {'request': reviewed, 'before': proposal['before'], 'after': proposal['after']}


def _retire_member_alias(root: Path, agent: str) -> str | None:
    """Resolve ``agent`` to its Task member Runner alias, or ``None`` for a plain core Agent."""
    from graphtraj.interfaces.agents import AGENT_PREFIX, member_alias

    return member_alias(root, agent) if agent.startswith(AGENT_PREFIX) else agent


def _build_proposal(root: Path, tool: str, feature: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
    """Return the exact proposal for one validated reviewed operation, or ``None`` when exempt."""
    if tool == 'tasks' and feature == 'approved_recovery':
        from graphtraj.execution.approved_recovery import preview_recovery_proposal

        return preview_recovery_proposal(arguments, root)
    if tool == 'tasks' and feature == 'task_extend_budget':
        from graphtraj.execution.budget_extension import preview_budget_extension_proposal

        return preview_budget_extension_proposal(arguments, root)
    if tool == 'tasks' and feature == 'role_organization':
        from graphtraj.execution.role_organization import preview_role_proposal

        return preview_role_proposal(arguments, cwd=root)
    if tool == 'tasks' and feature == 'runtime_connections':
        from graphtraj.configuration.runtime_connections import preview_connection_proposal

        return preview_connection_proposal(arguments, cwd=root)
    if tool == 'subagents' and feature == 'retire':
        from graphtraj.execution.runner_retirement import preview_retirement_proposal

        alias = _retire_member_alias(root, arguments['agent'])
        if alias is None:
            return None
        return preview_retirement_proposal(alias, root)
    if tool == 'tasks' and feature == 'replace':
        from graphtraj.teams.team_replacement import preview_replacement_proposal

        return preview_replacement_proposal(
            arguments['alias'], tuple(arguments['caused_by_event_ids']), root,
        )
    return None


def prepare_preapproval(
    root: Path,
    cwd: Path,
    session: str,
    tool: str,
    request: dict[str, Any],
) -> dict[str, Any] | None:
    """Pre-build one single-use preapproval record at ``PreToolUse`` with zero side effects.

    Resolves any workspace-bounded ``arguments_file`` under ``cwd`` and builds
    the same proposal live execution will produce. Returns ``None`` when the
    call needs no human review or fails validation/preconditions before the
    review point (letting ``tools/call`` execute normally or report its own
    structured error).
    """
    if not isinstance(request, dict) or request.get('action') != 'execute':
        return None
    feature = request.get('feature')
    if (tool, feature) not in REVIEWED_OPERATIONS:
        return None
    try:
        resolved = read_arguments_file(request, cwd)
        validate_envelope(resolved)
        arguments = resolved['arguments']
        if tool == 'subagents':
            if 'action' in arguments:
                return None
            validate_request({'action': feature, **arguments})
        elif feature == 'task_extend_budget':
            from graphtraj.execution.budget_extension import budget_extension_input_errors

            if budget_extension_input_errors(arguments):
                return None
        elif argument_errors(feature, arguments):
            return None
    except (ValidationErrors, AgentsError, KeyError, TypeError, ValueError):
        return None

    runner     = runner_directory(root)
    connection = {'runtime': RUNTIME, 'session': session, 'runner': str(runner)}
    try:
        with parent_connection(connection), runtime_caller(runner, None):
            proposal = _build_proposal(root, tool, feature, arguments)
    except (AgentsError, RunnerError, RuntimeAdapterError, ProjectConfigurationError,
            OSError, UnicodeError, ValueError, yaml.YAMLError):
        return None
    if proposal is None:
        return None

    _, reason = format_review_message(proposal, feature)
    return {
        'resolved_request': copy.deepcopy(resolved),
        'proposal':         copy.deepcopy(proposal_snapshot(proposal)),
        'reason':           reason,
        'consumed':         False,
    }
