"""Shared operation definitions and handlers for local GraphTraj callers."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping

from graphtraj.configuration.project_configuration import (
    load_project_configuration,
)
from graphtraj.configuration.project_diagnosis import diagnose_project
from graphtraj.execution.runner_control import (
    read_session_reports,
    submit_session_report,
)
from graphtraj.execution.execution_budget import read_execution_budget
from graphtraj.execution.budget_extension import (
    budget_extension_input_errors,
    extend_task_budget,
)
from graphtraj.execution.runner_launch import launch_swarm, launch_swarm_file
from graphtraj.graph.delivery_state import apply_delivery_state_request, delivery_request_errors
from graphtraj.graph.delivery_worldline import (
    append_project_worldline_event,
    read_worldline,
    supplied_event_errors,
)
from graphtraj.graph.task_graph import (
    read_graph,
    register_task,
    register_tasks,
    revise_tasks,
    revision_errors,
    state_change_errors,
    completion_errors,
    update_task_state,
    complete_task,
)
from graphtraj.teams.task_integration import integrate_task, push_input_errors
from graphtraj.workspace.git_repository import GitRepositoryError
from graphtraj.workspace.host_setup import HOST_CHOICES
from graphtraj.workspace.project_initialization import (
    ProjectSetupError,
    execute_project_setup,
)
from graphtraj.workspace.runner_project import resolve_project_root

from graphtraj.graph.task_protocol import (
    REGISTER_SCHEMA as _ISSUE_SCHEMA,
    REVISION_SCHEMA as _REVISION_SCHEMA,
    COMPLETE_SCHEMA,
    TASK_SCHEMA,
    STATE_CHANGE_SCHEMA as _STATE_CHANGE_SCHEMA,
    register_input_errors,
)

_EMPTY_SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}
_ALIAS_SCHEMA = {
    "type": "object",
    "properties": {"alias": {"type": "string"}},
    "required":             ["alias"],
    "additionalProperties": False,
}
_SWARM_TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id":   {"type": "string"},
        "task_name": {"type": "string"},
        "role":        {"type": ["string", "object"]},
        "instruction": {"type": "string"},
    },
    "required":             ["role"],
    "additionalProperties": False,
}
_SWARM_SCHEMA = {
    "type": "object",
    "properties": {"tasks": {"type": "array", "items": _SWARM_TASK_SCHEMA}},
    "required":             ["tasks"],
    "additionalProperties": False,
}
_BUDGET_EXTENSION_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id": {
            "type": "string",
            "description": "Active, non-integrated Task ID whose execution budget to extend.",
        },
        "additional_minutes": {
            "type": "number",
            "description": "Positive finite increment in minutes to add to the budget (never a new total).",
        },
        "reason": {
            "type": "string",
            "description": "Concrete investigation summary of observed member progress and remaining work (>= 8 chars, no bare placeholders).",
        },
        "caused_by_event_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Optional unique retained Project Worldline event IDs explaining the extension.",
        },
        "resume": {
            "type": "boolean",
            "default": False,
            "description": "When true on a live dispatched Task, resume stopped root Sessions while leaving already-running roots undisturbed.",
        },
    },
    "required":             ["task_id", "additional_minutes", "reason"],
    "additionalProperties": False,
}
_CONTINUE_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id":           {"type": "string"},
        "caused_by_event_ids": {"type": "array", "items": {"type": "string"}},
        "budget_only":         {"type": "boolean", "default": False,
                                "description": "Restore budget permission without executing old Sessions."},
    },
    "required":             ["task_id", "caused_by_event_ids"],
    "additionalProperties": False,
}
_PROJECT_SETUP_SCHEMA = {
    "type": "object",
    "properties": {
        "source_repository": {
            "type": ["string", "null"],
            "description": "Source Repository directory (Harness root or direct Git child).",
        },
        "apply": {
            "type": "boolean",
            "default": False,
            "description": "Apply setup when true; return a read-only preview when false.",
        },
        "create_dev": {
            "type": "boolean",
            "default": False,
            "description": "Explicitly confirm creating the dev branch when apply is true.",
        },
        "init_git": {
            "type": "boolean",
            "default": False,
            "description": "Initialize a Git repository on main and create an initial commit when absent.",
        },
        "hosts": {
            "type": "array",
            "items": {"type": "string", "enum": list(HOST_CHOICES)},
            "description": "Configure one or more Main hosts (repeatable: auto, claude, antigravity, codex, dsh, pi).",
        },
        "no_sidecar": {
            "type": "boolean",
            "default": False,
            "description": "Skip Antigravity managed Sidecar registration when configuring --host antigravity.",
        },
        "dsh_finish_check": {
            "type": "boolean",
            "default": True,
            "description": "Enable or disable config.finishCheck in generated DSH Main patch.",
        },
        "roles": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Declare or merge a child role preset (repeatable: <name>=<runtime>/<provider>/<model>[@read|@write] or <name>=<runtime>:<model>[@read|@write]).",
        },
        "backup_repo": {
            "type": ["string", "null"],
            "description": "Set config.yml backup.repository to owner/name or 'auto' (detected from origin remote).",
        },
        "backup_host": {
            "type": ["string", "null"],
            "description": "Optional GitHub host for backup.host (default: github.com).",
        },
        "write_agents_md": {
            "type": "boolean",
            "default": True,
            "description": "Write starter AGENTS.md template when absent (never overwrites existing file).",
        },
        "sync_dev": {
            "type": "boolean",
            "default": True,
            "description": "Fast-forward clean dev Integration Worktree when strictly behind HEAD.",
        },
    },
    "additionalProperties": False,
}
_PROJECT_RUNTIMES_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {
            "type": ["string", "null"],
            "description": (
                "Target project directory to probe. Omit to probe the server "
                "working directory; MCP calls restrict this path to the "
                "server working directory."
            ),
        },
    },
    "additionalProperties": False,
}
_SESSION_CLEANUP_SCHEMA = {
    "type": "object",
    "properties": {
        "apply": {
            "type": "boolean",
            "default": False,
            "description": (
                "Execute cleanup when true; return a read-only dry-run preview "
                "when false (default)."
            ),
        },
        "runtimes": {
            "type": "array",
            "items": {
                "type": "string",
                "enum": ["antigravity", "codex", "claude", "dsh", "pi"],
            },
            "description": (
                "Optional list of Runtimes to inspect (antigravity, codex, "
                "claude, dsh, pi). Omit to inspect all five."
            ),
        },
    },
    "additionalProperties": False,
}
_WORLDLINE_APPEND_SCHEMA = {
    "type": "object",
    "properties": {"event": {"type": "object"}},
    "required":             ["event"],
    "additionalProperties": False,
}
_WORLDLINE_SLICE_SCHEMA = {
    "type": "object",
    "properties": {
        "start": {"type": "integer",
                  "description": "First event index, Python slice semantics; negative counts from the end."},
        "stop":  {"type": "integer",
                  "description": "End event index (exclusive), Python slice semantics; negative counts "
                                 "from the end."},
    },
    "additionalProperties": False,
}
# Without start or stop a tool call returns at most this many latest events.
WORLDLINE_DEFAULT_COUNT = 20
# A worldline tool document may serialize to at most this many UTF-8 bytes.
# graftling's MCP reply carries the document twice (JSON-escaped text plus
# structuredContent), so one stdio frame is roughly 2.2 times the document;
# 256 KiB keeps that frame well under 1 MiB, the smallest line limit we can
# rely on in stdio MCP hosts (graftling's own arguments_file limit is 1 MiB).
WORLDLINE_DOCUMENT_LIMIT = 256 * 1024
_DELIVERY_STATE_SCHEMA = {
    "type": "object",
    "properties": {
        "request": {"type": "object"},
        "facts":   {"type": "object"},
    },
    "required":             ["request", "facts"],
    "additionalProperties": False,
}
_INTEGRATE_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id":          {"type": "string"},
        "validation_command": {
            "type": "array", "minItems": 1, "items": {"type": "string"},
        },
        "resolve_conflict":   {"type": ["string", "null"],
                               "description": "Dispatch an explicitly selected role for a retained conflict. After escalation this launches a new resolver once every earlier resolver has ended; role and diagnosis may then change, staged work stays in dev, and the earlier resolver loses the assignment."},
        "confirmed_commit":   {"type": ["string", "null"],
                               "description": "Confirm the exact committed resolution when adopting an escalated integration."},
        "role":               {"type": ["string", "object", "null"],
                               "description": "Explicit configured role reference or inline YAML role definition for conflict work; an inline role cannot set api_key_env, pass_env, base_url, pi.agent_dir, pi.sandbox_python, pi.sandbox_path or codex.approval model/base_url/api_key_env; select connection (or codex.approval.connection) instead."},
        "push_remote":        {"type": ["string", "null"],
                               "description": "Optional configured Git remote name (for example origin) to fast-forward push refs/heads/dev:refs/heads/dev after local integration reaches status integrated. Omit or null to skip remote push."},
        "push_worktree":      {"type": ["string", "null"],
                               "description": "Optional clean dev Git worktree under <Harness>/.graphtraj/core/worktrees/ to push when push_remote is set; defaults to the configured dev Integration Worktree."},
    },
    "required":             ["task_id", "validation_command"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class ToolResult:
    """One tool's structured document and whether the operation failed."""

    document: dict[str, Any]
    failed: bool = False


@dataclass(frozen=True)
class Tool:
    """One operation's stable name, schema, handler and optional method material.

    ``manual_ref`` identifies caller-managed text; registering or executing an
    operation does not read it. A ``None`` handler marks a method-only feature:
    it carries guidance and no executable action. ``examples`` holds structured
    argument examples. ``check`` returns the feature's own problems with its
    arguments as ``{"path", "reason"}`` items; it reads no project state, so
    the gateway reports them with schema errors in one answer (556).
    """

    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[..., ToolResult] | None
    manual_ref: str | None = None
    examples: tuple[dict[str, Any], ...] = ()
    cli_path: tuple[str, ...] = ()
    cli_parameters: dict[str, tuple[str, str]] = field(default_factory=dict)
    check: Callable[[Any], list[dict[str, str]]] | None = None


TOOLS: dict[str, Tool] = {}

def register_tool(
    name: str,
    description: str,
    input_schema: dict[str, Any],
    handler: Callable[..., ToolResult] | None,
    *,
    manual_ref: str | None = None,
    examples: tuple[dict[str, Any], ...] = (),
    check: Callable[[Any], list[dict[str, str]]] | None = None,
) -> None:
    """Bind an operation and optional manual reference/examples/check to its schema."""
    TOOLS[name] = Tool(name, description, input_schema, handler, manual_ref, examples, check=check)


def read_current_graph(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Return the current Task DAG and readiness view for the project.

    The current view defaults to the calling Session's own Task; Main, the
    human desktop and helper forks have none and see the whole project's open work.
    """
    from graphtraj.execution.runner_models import RunnerError
    from graphtraj.execution.runner_status import caller_alias, read_alias_mapping
    from graphtraj.workspace.runner_project import discover_runner_directory

    if arguments.get("schema", False):
        return ToolResult(TASK_SCHEMA)
    configuration = load_project_configuration(resolve_project_root(cwd))
    view          = arguments.get("view", "current")
    task_id       = arguments.get("task_id")
    if view == "current" and task_id is None:
        runner = discover_runner_directory(configuration.harness_root)
        caller = caller_alias(runner)
        try:
            if caller is not None:
                task_id = read_alias_mapping(runner, caller)[0]["task_id"]
        except RunnerError as error:
            # Helper and checker forks act for a caller without their own Task.
            if error.code != "alias-not-found":
                raise
    export_file = _optional_string_argument(arguments, "export_file")
    return ToolResult(read_graph(
        configuration.state,
        view,
        task_id,
        arguments.get("details", []),
        harness_root=configuration.harness_root,
        export_file=export_file,
    ))


def register_current_task(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Register one accepted Task definition or an atomic batch of Tasks."""

    configuration = load_project_configuration(resolve_project_root(cwd))
    if "tasks" in arguments:
        registered = register_tasks(
            configuration.state, configuration.harness_root, list(arguments["tasks"])
        )
        return ToolResult({"tasks": registered})
    directory = register_task(
        configuration.state, configuration.harness_root, dict(arguments)
    )
    return ToolResult({
        "task_directory":       str(directory),
        "has_execution_budget": read_execution_budget(arguments["body"]) is not None,
    })


def revise_current_tasks(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Apply one validated product-preserving Task Graph revision."""

    configuration = load_project_configuration(resolve_project_root(cwd))
    recorded = revise_tasks(
        configuration.state, configuration.harness_root, arguments
    )
    return ToolResult(recorded)


def complete_current_task(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Record independent task acceptance without manufacturing file delivery."""
    configuration = load_project_configuration(resolve_project_root(cwd))
    return ToolResult(complete_task(configuration.state, configuration.harness_root, arguments))


def update_current_task_state(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Apply one evidence-backed current Task state transition."""

    configuration = load_project_configuration(resolve_project_root(cwd))
    recorded = update_task_state(
        configuration.state, configuration.harness_root, arguments
    )
    return ToolResult(recorded)


def extend_current_task_budget(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Extend a Task's execution budget by a positive increment in minutes."""
    return ToolResult(extend_task_budget(arguments, cwd=cwd))


def backup_current_task(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Publish one local Task or a batch of Tasks to GitHub Issues."""
    from graphtraj.graph.github_backup import (
        backup_task,
        backup_tasks,
        resolve_backup_target,
    )

    task_id        = _optional_string_argument(arguments, "task_id")
    repository_arg = _optional_string_argument(arguments, "repository")
    host_arg       = _optional_string_argument(arguments, "host")
    confirm_remote = _optional_string_argument(arguments, "confirm_remote")
    sync_all       = _boolean_argument(arguments, "all")

    raw_task_ids = arguments.get("task_ids")
    if raw_task_ids is not None and (
        not isinstance(raw_task_ids, list)
        or any(not isinstance(item, str) for item in raw_task_ids)
    ):
        raise ValueError("task_ids must be a list of strings or null")

    overview = arguments.get("overview")
    if overview is not None and not isinstance(overview, bool):
        raise ValueError("overview must be a boolean or null")

    if task_id is not None and sync_all:
        raise ValueError("task_id cannot be combined with all=true")
    if task_id is not None and raw_task_ids is not None:
        raise ValueError("task_id cannot be combined with task_ids")
    if sync_all and raw_task_ids is not None:
        raise ValueError("all=true cannot be combined with task_ids")
    if task_id is None and confirm_remote is not None:
        raise ValueError("confirm_remote requires a single task_id")

    configuration = load_project_configuration(resolve_project_root(cwd))
    repository, host, cfg_overview = resolve_backup_target(
        configuration.harness_root, repository_arg, host_arg
    )
    if task_id is not None:
        document, failed = backup_task(
            configuration.state,
            task_id,
            repository,
            host,
            confirm_remote,
            update_overview=overview,
        )
    else:
        include_overview = cfg_overview if overview is None else overview
        document, failed = backup_tasks(
            configuration.state,
            repository,
            host,
            task_ids=list(raw_task_ids) if raw_task_ids is not None else None,
            include_overview=include_overview,
        )
    return ToolResult(document, failed=failed)


def preview_or_apply_project_setup(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Preview or apply setup from explicit inputs instead of CLI prompts."""

    root              = (cwd or Path.cwd()).resolve()
    source_repository = _optional_string_argument(arguments, "source_repository")
    apply_setup       = _boolean_argument(arguments, "apply")
    create_dev        = _boolean_argument(arguments, "create_dev")
    init_git          = _boolean_argument(arguments, "init_git")
    hosts             = _string_list_argument(arguments, "hosts")
    no_sidecar        = _boolean_argument(arguments, "no_sidecar")
    dsh_finish_check  = _boolean_argument(arguments, "dsh_finish_check", default=True)
    roles             = _string_list_argument(arguments, "roles")
    backup_repo       = _optional_string_argument(arguments, "backup_repo")
    backup_host       = _optional_string_argument(arguments, "backup_host")
    write_agents_md   = _boolean_argument(arguments, "write_agents_md", default=True)
    sync_dev          = _boolean_argument(arguments, "sync_dev", default=True)
    try:
        document = execute_project_setup(
            root,
            source_repository=source_repository,
            apply=apply_setup,
            create_dev=create_dev,
            init_git=init_git,
            hosts=hosts,
            no_sidecar=no_sidecar,
            dsh_finish_check=dsh_finish_check,
            roles=roles,
            backup_repo=backup_repo,
            backup_host=backup_host,
            write_agents_md=write_agents_md,
            sync_dev=sync_dev,
        )
    except (ProjectSetupError, GitRepositoryError) as error:
        raise ValueError(str(error)) from error
    return ToolResult(document)


def diagnose_current_project(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Report configuration and reusable-role diagnostics for the project.

    ``warnings`` lists non-blocking findings, such as Source Repository
    commits the ``dev`` Integration Worktree does not contain; only
    ``role_diagnostics`` fail the result.
    """

    diagnosis = diagnose_project(resolve_project_root(cwd))
    return ToolResult(
        {
            "roles_checked":    diagnosis.roles_checked,
            "role_diagnostics": list(diagnosis.role_diagnostics),
            "warnings":         list(diagnosis.warnings),
        },
        failed=not diagnosis.succeeded,
    )


def probe_project_runtimes(
    arguments: Mapping[str, Any],
    *,
    cwd: Path | None = None,
    allow_outside_cwd: bool = False,
) -> ToolResult:
    """Probe local Runtime availability and project integration without side effects."""
    from graphtraj.configuration.runtime_probe import probe_runtimes

    base     = (cwd or Path.cwd()).resolve()
    supplied = _optional_string_argument(arguments, "project")
    if supplied is None:
        target = base
    else:
        if not supplied.strip() or "\x00" in supplied:
            raise ValueError("project must be a non-empty directory path.")
        target = (base / supplied).resolve()
        if not allow_outside_cwd and not target.is_relative_to(base):
            raise ValueError(
                "project must stay within the server working directory."
            )
    return ToolResult(probe_runtimes(resolve_project_root(target)))


def append_worldline_event(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Append one explicit durable fact and return a compact server receipt.

    The complete event mapping is persisted to disk via
    :func:`append_project_worldline_event`; the public tool and CLI return
    only the server-assigned receipt (``event_id``, ``captured_at``, ``event``,
    and ``task_id`` when present) without echoing large input fields.
    """

    event = arguments.get("event")
    if not isinstance(event, dict):
        raise ValueError("event file must contain one mapping")
    configuration = load_project_configuration(resolve_project_root(cwd))
    recorded = append_project_worldline_event(
        configuration.state, configuration.harness_root, event
    )
    receipt: dict[str, Any] = {
        "event_id":    recorded["event_id"],
        "captured_at": recorded["captured_at"],
        "event":       recorded["event"],
    }
    if "task_id" in recorded:
        receipt["task_id"] = recorded["task_id"]
    return ToolResult(receipt)


def cleanup_native_sessions_tool(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Preview or clean positively attributed historical native Runtime sessions."""
    from graphtraj.execution.session_cleanup import clean_native_sessions

    apply_cleanup = _boolean_argument(arguments, "apply", default=False)
    runtimes      = _string_list_argument(arguments, "runtimes")
    result = clean_native_sessions(
        cwd or Path.cwd(),
        apply=apply_cleanup,
        runtimes=runtimes or None,
    )
    return ToolResult(result, failed=result["summary"]["errors"] > 0)


def read_project_worldline(
    arguments: Mapping[str, Any], *, cwd: Path | None = None, bounded: bool = True,
) -> ToolResult:
    """Return one slice of the project's Worldline with its position.

    ``start`` and ``stop`` slice the chronological events like a Python list.
    The document is ``{"total", "start", "stop", "events"}``, where ``start``
    and ``stop`` are the resolved non-negative indices of the returned events,
    so a caller pages backwards with ``stop`` set to the returned ``start``.

    A tool call (``bounded``, the default) without ``start`` or ``stop``
    returns the latest :data:`WORLDLINE_DEFAULT_COUNT` events, dropping the
    oldest of them while the document exceeds :data:`WORLDLINE_DOCUMENT_LIMIT`.
    An explicit slice over that limit, or a latest event that alone exceeds
    it, fails as ``invalid-input`` instead of producing an oversized frame.
    The in-process CLI passes ``bounded=False``: it never reaches an MCP frame,
    so it keeps the complete Worldline by default and has no size limit.
    """

    configuration = load_project_configuration(resolve_project_root(cwd))
    events = read_worldline(configuration.state, configuration.harness_root)

    start, stop = arguments.get("start"), arguments.get("stop")
    default     = bounded and start is None and stop is None
    if default:
        start = -WORLDLINE_DEFAULT_COUNT
    selected = range(len(events))[start:stop]

    def document_for(indices: range) -> dict[str, Any]:
        """Build the slice document for resolved event indices."""
        return {
            "total":  len(events),
            "start":  indices.start,
            "stop":   max(indices.start, indices.stop),
            "events": [events[index] for index in indices],
        }

    document = document_for(selected)
    if not bounded:
        return ToolResult(document)

    def size(candidate: dict[str, Any]) -> int:
        """Return the document's UTF-8 JSON size in bytes."""
        return len(json.dumps(candidate, ensure_ascii=False).encode("utf-8"))

    # The default tail shrinks from its oldest end; an explicit slice is the
    # caller's choice and is refused whole.
    while default and len(selected) > 1 and size(document) > WORLDLINE_DOCUMENT_LIMIT:
        selected = selected[1:]
        document = document_for(selected)
    if size(document) > WORLDLINE_DOCUMENT_LIMIT:
        reason = (
            f"events [{document['start']}, {document['stop']}) of {document['total']} serialize to more "
            f"than {WORLDLINE_DOCUMENT_LIMIT} bytes; narrow [start, stop). An event that alone exceeds "
            "the limit is readable with `graphtraj worldline read --start N --stop N+1`."
        )
        return ToolResult({**{key: document[key] for key in ("total", "start", "stop")}, "error": {
            "code": "invalid-input", "message": reason,
            "errors": [{"path": "arguments", "reason": reason}],
        }}, failed=True)
    return ToolResult(document)


def apply_state_request(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Validate and atomically apply one semantic state request with its facts."""

    configuration = load_project_configuration(resolve_project_root(cwd))
    recorded = apply_delivery_state_request(
        configuration.state,
        configuration.harness_root,
        arguments.get("request"),
        arguments.get("facts"),
    )
    return ToolResult(recorded)


def integrate_current_task(
    arguments: Mapping[str, Any], *, cwd: Path | None = None
) -> ToolResult:
    """Merge or recover an accepted Task under its actual task authority."""

    validation_command = arguments.get("validation_command")
    if not isinstance(validation_command, list) or any(
        not isinstance(argument, str) for argument in validation_command
    ):
        raise ValueError("validation_command must be a list of strings")
    try:
        configuration = load_project_configuration(resolve_project_root(cwd))
        result = integrate_task(
            configuration,
            _string_argument(arguments, "task_id"),
            tuple(validation_command),
            _optional_string_argument(arguments, "resolve_conflict"),
            arguments.get("role"),
            _optional_string_argument(arguments, "confirmed_commit"),
            _optional_string_argument(arguments, "push_remote"),
            _optional_string_argument(arguments, "push_worktree"),
        )
    except GitRepositoryError as error:
        raise ValueError(str(error)) from error
    failed = result["status"] != "integrated" and not (
        result["status"] == "resolving-integration" and result.get("resolution")
    )
    return ToolResult(result, failed=failed)


def read_parent_status(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Observe only the caller root's recorded Runtime host parent."""
    from graphtraj.execution.parent_status import parent_status

    result = parent_status(cwd or Path.cwd(), arguments.get('timeout_seconds', 0),
                           include_hooks=arguments.get('include_hooks', False))
    return ToolResult(result, failed=result['outcome'] in {'timeout', 'error'})


register_tool(
    'parent_status',
    'Read a root Agent\'s recorded owning host activity and latest turn metadata, optionally '
    'waiting a finite interval for native idle within the caller\'s remaining execution budget. '
    'No input is sent. Main cannot wait on itself.',
    {'type': 'object', 'properties': {
        'include_hooks': {'type': 'boolean', 'default': False,
                          'description': 'Read owning Codex source and hooks/list; retain hook notifications during the existing wait. Does not replay past events or expose an active-registry snapshot.'},
        'timeout_seconds': {'type': 'number', 'default': 0,
                            'description': 'Zero reads once; a finite positive timeout waits for idle. Choose within the remaining execution budget.'},
    }, 'additionalProperties': False},
    read_parent_status, manual_ref='manuals/task-delivery/guide.md',
)


def _string_argument(arguments: Mapping[str, Any], name: str) -> str:
    """Return one required string argument without restating the operation."""

    value = arguments.get(name)
    if not isinstance(value, str):
        raise ValueError("{0} must be a string".format(name))
    return value


def _optional_string_argument(
    arguments: Mapping[str, Any], name: str
) -> str | None:
    """Return one optional string argument, or None when it was not supplied."""

    value = arguments.get(name)
    if value is not None and not isinstance(value, str):
        raise ValueError("{0} must be a string".format(name))
    return value


def _string_list_argument(
    arguments: Mapping[str, Any], name: str
) -> tuple[str, ...]:
    """Return one optional list of strings; the operation owns its own rules."""

    value = arguments.get(name, [])
    if not isinstance(value, list) or any(
        not isinstance(item, str) for item in value
    ):
        raise ValueError("{0} must be a list of strings".format(name))
    return tuple(value)


def _boolean_argument(
    arguments: Mapping[str, Any], name: str, *, default: bool = False
) -> bool:
    """Return one optional flag, defaulting to the operation's plain behavior."""

    value = arguments.get(name, default)
    if not isinstance(value, bool):
        raise ValueError("{0} must be a boolean".format(name))
    return value


def launch_swarm_tool(
    arguments: Mapping[str, Any],
    *,
    cwd: Path | None = None,
    input_file: Path | None = None,
) -> ToolResult:
    """Activate one swarm input; the returned identity stays owned.

    The calling Session's Task and the registered Task state supply the
    identity each task does not repeat.
    """

    # The CLI retains the original file, including comments and formatting.
    response = (
        launch_swarm_file(input_file, resolve_project_root(cwd))
        if input_file is not None
        else launch_swarm(dict(arguments), resolve_project_root(cwd))
    )
    return ToolResult(response.document, failed=not response.succeeded)


def _continuation_errors(arguments: Any) -> list[dict[str, str]]:
    """Return continue's own argument problems (556); the Task's state is checked later."""
    from graphtraj.execution.runner_batch import valid_task_id

    if not isinstance(arguments, dict):
        return []
    errors = []
    if isinstance(arguments.get("task_id"), str) and not valid_task_id(arguments["task_id"]):
        errors.append({"path": "arguments.task_id", "reason": "must be a Task ID"})
    causes = arguments.get("caused_by_event_ids")
    if isinstance(causes, list) and (not causes or len(set(map(str, causes))) != len(causes)
                                     or any(not event_id for event_id in causes)):
        errors.append({"path": "arguments.caused_by_event_ids",
                       "reason": "Continuation requires unique causal Project Worldline event IDs."})
    return errors


def continue_task_execution(
    arguments: Mapping[str, Any], *, cwd: Path | None = None,
) -> ToolResult:
    """Restore task budget permission, optionally without executing old Sessions."""

    from graphtraj.teams.team_round import continue_stopped_task

    return ToolResult(
        continue_stopped_task(
            _string_argument(arguments, "task_id"),
            _string_list_argument(arguments, "caused_by_event_ids"),
            resolve_project_root(cwd),
            budget_only=_boolean_argument(arguments, "budget_only"),
        )
    )


def read_session_archive(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Forward the transitional ``tasks`` session_read to agents' Session reading."""
    from graphtraj.sessions.query import read_session

    return ToolResult(read_session(resolve_project_root(cwd), arguments['session_id'],
                                   arguments.get('after', -1), arguments.get('limit', 200)))


register_tool(
    "session_read",
    "Transitional: prefer the subagents tool's session_read feature, which reads a slice (by default "
    "the last 5 conversation events) or searches. This forwards to it and keeps the old page: every "
    "archived event after `after`, at most `limit`, and durable unfinished output. "
    "Verified project callers, including Main and other Agents, read the project's linked Sessions with "
    "credentials and control material redacted; no messaging or control is provided.",
    {"type": "object", "properties": {
        "session_id": {"type": "string"}, "after": {"type": "integer"},
        "limit": {"type": "integer"},
    }, "required": ["session_id"], "additionalProperties": False},
    read_session_archive,
    manual_ref="manuals/task-delivery/guide.md",
)


def read_desktop_activity(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Expose the native human monitor without widening Agent report access."""
    from graphtraj.execution.desktop_activity import observe

    return ToolResult(observe(resolve_project_root(cwd), arguments.get('task_id'),
                              arguments.get('alias'), arguments.get('cursor')))


register_tool(
    "desktop_activity",
    "Read associated Main Sessions, actual project members and bounded native Chat/usage records. "
    "Omit task_id to list project sources in the human desktop. "
    "Verified project callers read project members and Main with credentials redacted; no messaging or control is provided.",
    {"type": "object", "properties": {
        "task_id": {"type": "string"}, "alias": {"type": "string"},
        "cursor": {"type": "string"},
    }, "additionalProperties": False},
    read_desktop_activity,
    manual_ref="manuals/task-delivery/guide.md",
    examples=({"task_id": "1"},),
)


register_tool(
    "task_graph",
    "Read the current Task DAG, states and dependency readiness for the project "
    "in the server working directory from its light index. The default view expands "
    "open work in the caller's scope with its necessary inputs and folds the rest into "
    "visible summaries; open top-level Tasks stay listed, finished top-level Tasks that "
    "work reaches are coarse nodes (task_id, title, status, outcome), and the other "
    "finished top-level Tasks are only counted in history. Request view full, another "
    "task_id, or details explicitly. Equivalent to `graphtraj task graph`.",
    {"type": "object", "properties": {
        "schema":  {"type": "boolean", "default": False},
        "view":    {"enum": ["current", "full"], "default": "current",
                    "description": "current expands open work in scope, keeps reached finished top-level "
                                   "Tasks as coarse nodes and counts the rest in history; full lists every Task."},
        "task_id": {"type": "string",
                    "description": "Scope of the current view; defaults to the caller's own Task."},
        "details": {"type": "array", "items": {"type": "string"},
                    "description": "Tasks whose full definitions and execution facts to include."},
        "export_file": {
            "type": ["string", "null"],
            "description": "Export clean task_revise-compatible JSON for task_id / details to this workspace path outside .graphtraj.",
        },
    }, "additionalProperties": False},
    read_current_graph,
    manual_ref="manuals/task-breakdown/guide.md",
    examples=({},),
)
def read_task_members(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """List member Agents of current summary Tasks or of one chosen summary."""
    from graphtraj.execution.desktop_activity import task_members

    return ToolResult(task_members(resolve_project_root(cwd), arguments.get("summary_task_id")))


register_tool(
    "task_members",
    "List the Agents participating in the current unfinished summary Tasks and their "
    "recursive child Tasks, with actual Agent parents and active/standby state. Supply "
    "summary_task_id to read one summary's members, including completed and retired "
    "history. Reading changes no identity or state. Equivalent to `graphtraj task members`.",
    {"type": "object", "properties": {
        "summary_task_id": {"type": "string",
                            "description": "Summary Task to read instead of the current ones."},
    }, "additionalProperties": False},
    read_task_members,
    manual_ref="manuals/task-delivery/guide.md",
    examples=({}, {"summary_task_id": "1"}),
)
register_tool(
    "task_register",
    "Register one accepted Task definition or an atomic batch (`{\"tasks\": [...]}`) "
    "with its dependencies. Equivalent to `graphtraj task register --task-file`.",
    _ISSUE_SCHEMA,
    register_current_task,
    manual_ref="manuals/task-breakdown/guide.md",
    examples=(
        {
            "schema_version": 2,
            "task_id":    "1",
            "parent_id": None,
            "disposition": "active",
            "replaced_by": [],
            "retirement_reason": None,
            "task_name":  "paper-summary",
            "source":       "local:paper-1",
            "title":        "Summarize the first paper",
            "body":         "Read the paper and deliver a cited summary with links to related papers.",
            "dependencies": [],
            "dependency_artifacts": {},
        },
        {
            "tasks": [
                {
                    "schema_version": 2,
                    "task_id": "1",
                    "parent_id": None,
                    "disposition": "active",
                    "replaced_by": [],
                    "retirement_reason": None,
                    "task_name": "stage-summary",
                    "source": "local:stage-1",
                    "title": "Stage 1 summary",
                    "body": "Coordinate stage 1 child Tasks.",
                    "dependencies": [],
                    "dependency_artifacts": {},
                },
                {
                    "schema_version": 2,
                    "task_id": "2",
                    "parent_id": "1",
                    "disposition": "active",
                    "replaced_by": [],
                    "retirement_reason": None,
                    "task_name": "stage-work",
                    "source": "local:stage-1",
                    "title": "Implement stage 1 deliverable",
                    "body": "Deliver the stage 1 implementation.",
                    "dependencies": [],
                    "dependency_artifacts": {},
                },
            ],
        },
    ),
    check=lambda arguments: register_input_errors(arguments, "arguments"),
)
register_tool(
    "task_revise",
    "Apply one validated product-preserving Task graph revision and return its "
    "recorded causal event. Equivalent to `graphtraj task revise`.",
    _REVISION_SCHEMA,
    revise_current_tasks,
    manual_ref="manuals/task-breakdown/guide.md",
    check=lambda arguments: revision_errors(arguments, "arguments"),
)
register_tool(
    "task_complete",
    "Complete a task with its own acceptance reason and existing evidence, without file delivery.",
    COMPLETE_SCHEMA,
    complete_current_task,
    manual_ref="manuals/task-delivery/guide.md",
    check=lambda arguments: completion_errors(arguments, "arguments"),
)
register_tool(
    "task_update",
    "Apply one evidence-backed Task state transition and return its recorded "
    "causal event. Equivalent to `graphtraj task update`.",
    _STATE_CHANGE_SCHEMA,
    update_current_task_state,
    manual_ref="manuals/task-delivery/guide.md",
    check=lambda arguments: state_change_errors(arguments, "arguments"),
)
def _backup_input_errors(arguments: Any) -> list[dict[str, str]]:
    """Return stateless argument problems for ``task_backup``."""
    if not isinstance(arguments, dict):
        return []
    errors: list[dict[str, str]] = []
    task_id        = arguments.get("task_id")
    sync_all       = arguments.get("all") is True
    task_ids       = arguments.get("task_ids")
    confirm_remote = arguments.get("confirm_remote")
    if task_id is not None and sync_all:
        errors.append({
            "path":   "arguments.all",
            "reason": "task_id cannot be combined with all=true",
        })
    if task_id is not None and task_ids is not None:
        errors.append({
            "path":   "arguments.task_ids",
            "reason": "task_id cannot be combined with task_ids",
        })
    if sync_all and task_ids is not None:
        errors.append({
            "path":   "arguments.task_ids",
            "reason": "all=true cannot be combined with task_ids",
        })
    if task_id is None and confirm_remote is not None:
        errors.append({
            "path":   "arguments.confirm_remote",
            "reason": "confirm_remote requires a single task_id",
        })
    return errors


register_tool(
    "task_extend_budget",
    "Extend an active Task's execution budget by a positive increment in minutes "
    "(live hot-extension without disrupting running workers, optional resume of "
    "stopped root Sessions, or pre-dispatch front-matter extension preserving "
    "Markdown prose byte-for-byte). Main only; inspect member progress before "
    "extending and supply a concrete reason. Equivalent to `graphtraj task extend-budget`.",
    _BUDGET_EXTENSION_SCHEMA,
    extend_current_task_budget,
    manual_ref="manuals/task-delivery/guide.md",
    examples=(
        {
            "task_id":            "15",
            "additional_minutes": 30,
            "reason":             "Observed active evaluation progress in session_read; needs 30 more minutes to finish and write metrics.",
        },
    ),
    check=budget_extension_input_errors,
)
register_tool(
    "task_backup",
    "Back up one local Task or synchronize the project Task Graph in two passes "
    "to mapped GitHub Issues, creating each Issue once (and again only when GitHub "
    "answers HTTP 410 deleted). When task_id is omitted (or all=true / task_ids is "
    "supplied), runs batch synchronization and refreshes the standing Macro Project "
    "Overview Issue. When repository is omitted, uses config.yml backup.repository. "
    "Publishing is one-way: remote edits are reported as a conflict and never change "
    "the local Task. Equivalent to `graphtraj task backup`.",
    {"type": "object", "properties": {
        "task_id":    {
            "type": ["string", "null"],
            "description": "Local Task ID to back up; omit (or set all=true) for batch graph sync.",
        },
        "repository": {
            "type": ["string", "null"],
            "description": "GitHub repository as owner/name; omit to use config.yml backup.repository.",
        },
        "host":       {
            "type": ["string", "null"],
            "description": "GitHub host used by the installed gh login (defaults to config.yml backup.host or github.com).",
        },
        "confirm_remote": {
            "type": ["string", "null"],
            "description": "remote_digest from a reported conflict (single-Task mode only). Supply it after reviewing "
                           "the differences and revising the local Task through Task operations "
                           "when needed; publishes the local Task over exactly that remote copy.",
        },
        "all": {
            "type": "boolean",
            "default": False,
            "description": "Synchronize all eligible local Tasks in two passes and update the project overview.",
        },
        "task_ids": {
            "type": ["array", "null"],
            "items": {"type": "string"},
            "description": "Optional explicit list of Task IDs to synchronize in batch mode.",
        },
        "overview": {
            "type": ["boolean", "null"],
            "description": "Create or refresh the standing [GraphTraj] Project Task Graph Overview Issue; omit to use config.yml backup.overview_issue.",
        },
    }, "additionalProperties": False},
    backup_current_task,
    manual_ref="manuals/task-delivery/guide.md",
    examples=(
        {},
        {"task_id": "42"},
        {"task_id": "42", "repository": "owner/name"},
    ),
    check=_backup_input_errors,
)
register_tool(
    "project_setup",
    "Initialize GraphTraj in a project directory, optionally initializing Git, "
    "wiring Main hosts, scaffolding roles, starter AGENTS.md, and GitHub backup. "
    "Equivalent to `graphtraj setup`.",
    _PROJECT_SETUP_SCHEMA,
    preview_or_apply_project_setup,
    manual_ref="manuals/setup-project/guide.md",
    examples=(
        {"source_repository": "./source", "apply": False, "create_dev": False},
        {
            "init_git": True,
            "hosts": ["auto"],
            "backup_repo": "auto",
            "apply": True,
            "create_dev": True,
        },
    ),
)
register_tool(
    "project_doctor",
    "Report configuration and roles from the active Harness Project context. "
    "Returns `roles_checked`, `role_diagnostics` (which fail the result) and "
    "non-blocking `warnings`, such as Source Repository branch commits the `dev` "
    "Integration Worktree does not contain yet. Equivalent to `graphtraj doctor`.",
    _EMPTY_SCHEMA,
    diagnose_current_project,
    manual_ref="manuals/setup-project/guide.md",
)
register_tool(
    "project_runtimes",
    "Probe local availability of supported Agent Runtimes (antigravity, claude, "
    "codex, dsh, pi), project host/hook/MCP integration and stale interpreter "
    "paths, and exact setup commands. Purely read-only: writes no files, starts "
    "no sessions, and never reads credential contents. Works in uninitialized "
    "directories. Equivalent to `graphtraj runtimes`.",
    _PROJECT_RUNTIMES_SCHEMA,
    probe_project_runtimes,
    manual_ref="manuals/setup-project/guide.md",
    examples=({}, {"project": "."}),
)
register_tool(
    "worldline_append",
    "Append one explicit durable fact to the Project Worldline and return a compact "
    "server receipt (`event_id`, `captured_at`, `event`, plus `task_id` when present). "
    "The complete event is persisted on disk and readable via `worldline_read`. "
    "Equivalent to `graphtraj worldline append --event-file`.",
    _WORLDLINE_APPEND_SCHEMA,
    append_worldline_event,
    manual_ref="manuals/task-delivery/guide.md",
    check=lambda arguments: (supplied_event_errors(arguments["event"], "arguments.event")
                             if isinstance(arguments, dict) and "event" in arguments else []),
)
register_tool(
    "session_cleanup",
    "Preview (default `apply: false`) or execute (`apply: true`) fail-closed cleanup of "
    "historical native Runtime sessions positively attributed to this project's ephemeral "
    "completion checkers/probes or retired/cleaned-Task child Agents. Unconditionally "
    "protects Main sessions, active/standby members of unfinished Tasks, and all "
    "unattributed user conversations, while preserving GraphTraj Traces and Session v5 "
    "archives. Equivalent to `graphtraj sessions clean`.",
    _SESSION_CLEANUP_SCHEMA,
    cleanup_native_sessions_tool,
    manual_ref="manuals/task-delivery/guide.md",
    examples=({}, {"apply": False, "runtimes": ["antigravity", "codex"]}),
)
register_tool(
    "worldline_read",
    "Read a slice of the chronological Worldline events: `start`/`stop` slice like a Python list "
    "(negatives count from the end); without them, the latest 20 events (fewer if needed to stay "
    "within the size limit). Returns total and the resolved start/stop, so pass stop=<returned "
    "start> to page back. A slice over 256 KiB is refused as invalid-input; narrow it. "
    "Equivalent to `graphtraj worldline read`, whose output without options is every event.",
    _WORLDLINE_SLICE_SCHEMA,
    read_project_worldline,
    manual_ref="manuals/task-delivery/guide.md",
    examples=({}, {"start": -50, "stop": -20}),
)
register_tool(
    "worldline_render",
    "Render a ledger-shaped YAML view of a Worldline slice without persisting it; slices, "
    "default and limit as worldline_read. Equivalent to `graphtraj worldline render`, whose "
    "output without options is the whole trajectory.",
    _WORLDLINE_SLICE_SCHEMA,
    read_project_worldline,
    manual_ref="manuals/task-delivery/guide.md",
    examples=({}, {"start": 0, "stop": 20}),
)
register_tool(
    "delivery_state_apply",
    "Validate and atomically apply one semantic state request. Equivalent to "
    "`graphtraj delivery-state apply`.",
    _DELIVERY_STATE_SCHEMA,
    apply_state_request,
    manual_ref="manuals/task-delivery/guide.md",
    check=lambda arguments: (delivery_request_errors(arguments["request"], arguments.get("facts"), "arguments")
                             if isinstance(arguments, dict) and "request" in arguments else []),
)
def _integrate_input_errors(arguments: Any) -> list[dict[str, str]]:
    """Return stateless argument problems for ``task_integrate``."""
    if not isinstance(arguments, dict):
        return []
    return push_input_errors(arguments.get("push_remote"), arguments.get("push_worktree"))


register_tool(
    "task_integrate",
    "Merge or recover an accepted Task under its actual task authority. "
    "Equivalent to `graphtraj task integrate`.",
    _INTEGRATE_SCHEMA,
    integrate_current_task,
    manual_ref="manuals/task-delivery/guide.md",
    check=_integrate_input_errors,
)

register_tool(
    "swarm",
    "Activate the roles this swarm input selects and return each Agent's alias, "
    "its `agent` reference, Session and `execution_id`, so later calls query, steer, "
    "stop and retire it by that alias or reference rather than by another launch "
    "input. Equivalent to `graphtraj delivery --swarm-input`.",
    _SWARM_SCHEMA,
    launch_swarm_tool,
    manual_ref="manuals/task-delivery/guide.md",
)


register_tool(
    "continue",
    "Restore a sampled stopped task budget and resume original roots by default; "
    "budget_only leaves old Sessions stopped for a later ordinary swarm dispatch. Equivalent to "
    "`graphtraj delivery continue`.",
    _CONTINUE_SCHEMA,
    continue_task_execution,
    manual_ref="manuals/task-delivery/guide.md",
    check=_continuation_errors,
    examples=(
        {
            "task_id":           "paper-1",
            "caused_by_event_ids": ["<actual-authorization-event-id>"],
            "budget_only":         True,
        },
    ),
)




def _recovery_input_errors(arguments: Any) -> list[dict[str, str]]:
    """Return approved_recovery's own argument problems (imported on use)."""
    from graphtraj.execution.approved_recovery import recovery_input_errors

    return recovery_input_errors(arguments)


def recover_execution(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Prepare native approval or retry the same applied recovery."""
    from graphtraj.execution.approved_recovery import approved_recovery

    result = approved_recovery(dict(arguments), cwd or Path.cwd())
    return ToolResult(result, failed=result['recovery_status'] in {
        'stale', 'resume-stale', 'resume-failed',
    })


register_tool(
    'approved_recovery',
    'Recover the original Session within existing authority. New spending '
    'requires the selected reviewer; refusal or review failure applies nothing. '
    'The same call applies the reviewed change and continues with explicit scope. '
    'Retry with alias and retry_event_id never adds time twice. '
    'Equivalent to `graphtraj delivery recover`.',
    {'type': 'object', 'properties': {
        'alias': {'type': 'string'},
        'reason': {'type': 'string'},
        'instruction': {'type': 'string'},
        'allowed_scope': {'type': 'string'},
        'forbidden_scope': {'type': 'string'},
        'caused_by_event_ids': {'type': 'array', 'items': {'type': 'string'}},
        'additional_minutes': {'type': 'number', 'description': 'Explicit time increment; preserves original clock and randomized allowance.'},
        'restore_active': {'type': 'boolean', 'description': 'Correct Task/Team administrative state and reopen the same Round for authorized work. Required to resume the ended resolver of an escalated integration, which reopens its conflict assignment.'},
        'resume': {'type': 'boolean', 'description': 'Resume the original Session after repair (default true). False applies administrative repair without changing stops or sending input.'},
        'retry_event_id': {'type': 'string', 'description': 'Applied recovery event; retry continuation without another repair.'},
    }, 'required': ['alias'], 'additionalProperties': False},
    recover_execution, manual_ref='manuals/task-delivery/guide.md',
    check=_recovery_input_errors,
)


_ROLE_EDGE_PROPERTIES = {
    "parent": {"type": "string"},
    "child":  {"type": "string"},
}
_ROLE_ORGANIZATION_SCHEMA = {
    "type": "object",
    "properties": {
        "expected_revision": {"type": "string", "description": "Revision returned by preview; reject a draft based on older configuration."},
        "change": {
            "type": "object",
            "description": "Explicit preset and dispatch-edge change; omit for a side-effect-free preview.",
            "properties": {
                "unset_fields": {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "string"}}},
                "rename_presets": {"type": "object", "additionalProperties": {"type": "string"}},
                "role_tree": {"type": "object", "description": "Complete nested dispatch tree; reviewed and saved atomically with preset changes."},
                "set_presets": {
                    "type": "object",
                    "description": "Exact preset reference to settings; a declared preset merges, a new reference is added.",
                    "additionalProperties": {"type": "object"},
                },
                "remove_presets": {
                    "type": "array", "minItems": 1, "items": {"type": "string"},
                },
                "add_edges": {
                    "type": "array", "minItems": 1,
                    "items": {
                        "type": "object", "properties": _ROLE_EDGE_PROPERTIES,
                        "required": ["parent", "child"], "additionalProperties": False,
                    },
                },
                "remove_edges": {
                    "type": "array", "minItems": 1,
                    "items": {
                        "type": "object", "properties": _ROLE_EDGE_PROPERTIES,
                        "required": ["parent", "child"], "additionalProperties": False,
                    },
                },
            },
            "additionalProperties": False,
        },
    },
    "additionalProperties": False,
}


def runtime_connections(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Manage user connections through the same public host and native review seam."""
    from graphtraj.configuration.runtime_connections import manage_connections

    return ToolResult(manage_connections(dict(arguments), cwd=cwd or Path.cwd()))


register_tool(
    'runtime_connections',
    'Read, preview, save or discover user Runtime/provider/model connections. '
    'Save requires expected_revision and native host review. Discovery never runs inference; '
    'account access remains unknown. Secrets are never returned.',
    {'type': 'object', 'properties': {
        'action': {'type': 'string', 'enum': ['read', 'preview', 'save', 'discover']},
        'catalog': {'type': 'object', 'description':
            'Complete version: 1 catalog. runtimes maps names to runtime (codex/pi/dsh/claude), '
            'optional absolute home, and providers. Each provider has models and optional '
            'base_url, api_key_env (variable name), pass_env (variable names a child also receives) '
            'and Pi api. models maps reference keys '
            'to id, source (manual/native), optional alias and supported_efforts. '
            'Project roles select connection: runtime-name/provider-name/model-key.'},
        'changes': {'type': 'object', 'description':
            'Partial alternative to catalog for preview and save: {runtimes: {name: entry or null}}. '
            'An entry replaces that whole Runtime entry (same shape as in catalog); null removes '
            'an existing one; other entries stay unchanged. Applies to the catalog at '
            'expected_revision, which is required; the result is validated as a complete catalog. '
            'Do not send both catalog and changes.'},
        'expected_revision': {'type': 'string', 'description':
            'Exact revision returned by read; required to save and for changes.'},
        'runtime': {'type': 'string', 'description': 'Configured runtime entry name to query for discovery.'},
        'provider': {'type': 'string', 'description':
            'Discovery only: list this provider. A provider the entry declares is queried with its '
            'base_url and api_key_env name; models are also returned grouped by provider.'},
    }, 'additionalProperties': False},
    runtime_connections, manual_ref='manuals/setup-project/guide.md',
    examples=({'action': 'read'},),
)


def organize_roles(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Preview child role presets and dispatch edges, or apply one approved change."""
    from graphtraj.execution.role_organization import organize_child_roles

    return ToolResult(organize_child_roles(arguments, cwd=resolve_project_root(cwd)))


register_tool(
    'role_organization',
    'Read the declared child role presets and direct dispatch edges, or apply one '
    'explicit change with the selected reviewer\'s decision. Omit change for a '
    'side-effect-free preview. The same call obtains authorization and writes the '
    'reviewed document; refusal, an unavailable reviewer or a target changed after '
    'review leaves roles.yml untouched. A preset keeps its existing `instructions` '
    'UTF-8 file reference and may add inline `system_prompt` and `developer_prompt` '
    'text. Codex keeps system_prompt and developer_prompt in separate native '
    'instruction layers. Pi and DSH merge authored developer content, with an '
    'explanatory label, into their system instruction channel; this does not '
    'create a separate native developer priority. The existing instructions '
    "file uses the selected Runtime's instruction channel. Authored role prompts "
    'are not passed as task text. Equivalent to '
    '`graphtraj roles organize`.',
    _ROLE_ORGANIZATION_SCHEMA,
    organize_roles, manual_ref='manuals/task-delivery/guide.md',
    examples=(
        {},
        {"change": {"set_presets": {"reviewer": {"runtime": "codex", "model": "review-model"}}}},
        {"change": {"add_edges": [{"parent": "team_leader", "child": "reviewer"}]}},
        {"change": {"set_presets": {"coding_team.engineer": {
            "system_prompt": "Check the accepted specification before changing source."}}}},
    ),
)


def read_reports(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Read retained project development reports under the verified caller identity."""
    return ToolResult(read_session_reports(_string_argument(arguments, 'alias'), cwd or Path.cwd()))


register_tool('session_reports', "Read project Session reports and retained result submissions without changing authorship or control.",
              _ALIAS_SCHEMA, read_reports, manual_ref='manuals/task-delivery/guide.md')


def submit_report(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Submit the current Session's assigned report through the shared operation."""
    return ToolResult(submit_session_report(_string_argument(arguments, 'name'),
                                           _string_argument(arguments, 'text'), cwd or Path.cwd(),
                                           notify_parent=_boolean_argument(arguments, 'notify_parent')))


register_tool('submit_report', 'Write your own assigned report by filename (for example report.md) '
              'or by its assigned path (for example .state/teams/1/rounds/1/report.md). '
              'Set notify_parent to also notify your direct parent, continuing its turn.',
              {'type': 'object', 'properties': {
                  'name': {'type': 'string',
                           'description': 'One of your assigned reports: its filename, a trailing part '
                                          'of its assigned .state/... path, or its absolute location. '
                                          'Other paths are refused; the write goes to the assigned file.'},
                  'text': {'type': 'string'},
                  'notify_parent': {'type': 'boolean', 'default': False,
                                    'description': 'Notify your direct parent of the written report, '
                                                   'which it reads through session_reports; the result '
                                                   'carries the delivery receipt.'},
              }, 'required': ['name', 'text'], 'additionalProperties': False}, submit_report,
              manual_ref='manuals/task-delivery/guide.md')


def submit_result(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Submit a versioned result using the authenticated Session context."""
    from graphtraj.execution.runner_results import submit_session_result

    if set(arguments) - {'commit', 'result_refs', 'evidence_refs', 'completion', 'unresolved'}:
        raise ValueError('Unknown result submission fields.')
    return ToolResult(submit_session_result(
        _string_argument(arguments, 'commit'),
        _string_list_argument(arguments, 'result_refs'),
        _string_list_argument(arguments, 'evidence_refs'),
        _string_argument(arguments, 'completion'),
        _string_list_argument(arguments, 'unresolved'),
        cwd or Path.cwd(),
    ))


register_tool('submit_result',
              'Submit your committed task result and retain its evidence. result_refs name committed files; '
              'a Session with read-only Worktree access may instead name its own report already written by '
              'submit_report (.state/...), which is retained with the evidence. '
              'Equivalent to graphtraj delivery submit-result.',
              {'type': 'object', 'properties': {
                  'commit': {'type': 'string'},
                  'result_refs': {'type': 'array', 'minItems': 1, 'items': {'type': 'string'}},
                  'evidence_refs': {'type': 'array', 'items': {'type': 'string'}},
                  'completion': {'type': 'string'},
                  'unresolved': {'type': 'array', 'items': {'type': 'string'}},
              }, 'required': ['commit', 'result_refs', 'completion'], 'additionalProperties': False},
              submit_result, manual_ref='manuals/task-delivery/guide.md',
              examples=({
                  'commit':      '<committed-result-version>',
                  'result_refs': ['summary.md'],
                  'completion':  'The cited summary and related-paper links are complete.',
              },))


def decide_result(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Accept or reject an identified submission as its authorized caller."""
    from graphtraj.execution.runner_results import decide_session_result

    if set(arguments) - {'submission_id', 'commit', 'decision', 'reason', 'evidence_refs'}:
        raise ValueError('Unknown result decision fields.')
    return ToolResult(decide_session_result(
        _string_argument(arguments, 'submission_id'),
        _string_argument(arguments, 'commit'),
        _string_argument(arguments, 'decision'),
        _string_argument(arguments, 'reason'),
        _string_list_argument(arguments, 'evidence_refs'), cwd or Path.cwd(),
    ))


register_tool('decide_result',
              'Accept or reject a submitted result with reasons and evidence. Equivalent to graphtraj delivery decide-result.',
              {'type': 'object', 'properties': {
                  'submission_id': {'type': 'string'}, 'commit': {'type': 'string'},
                  'decision': {'type': 'string', 'enum': ['accepted', 'rejected']},
                  'reason': {'type': 'string'},
                  'evidence_refs': {'type': 'array', 'minItems': 1, 'items': {'type': 'string'}},
              }, 'required': ['submission_id', 'commit', 'decision', 'reason', 'evidence_refs'],
               'additionalProperties': False}, decide_result,
              manual_ref='manuals/task-delivery/guide.md')


def retain_evidence(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Retain untracked Worktree files for an existing submission as its owner."""
    from graphtraj.execution.runner_results import retain_submission_evidence

    if set(arguments) - {'submission_id', 'evidence_refs'}:
        raise ValueError('Unknown retained evidence fields.')
    return ToolResult(retain_submission_evidence(
        _string_argument(arguments, 'submission_id'),
        _string_list_argument(arguments, 'evidence_refs'), cwd or Path.cwd(),
    ))


register_tool('retain_evidence',
              'Retain untracked files still only in the submitting member\'s Worktree for an existing '
              'result submission, without another submission or decision. Only the member\'s direct '
              'owner may call it; session_reports then lists the retained copies.',
              {'type': 'object', 'properties': {
                  'submission_id': {'type': 'string'},
                  'evidence_refs': {'type': 'array', 'minItems': 1, 'items': {'type': 'string'},
                                    'description': 'Paths relative to the submitting member\'s Worktree.'},
              }, 'required': ['submission_id', 'evidence_refs'], 'additionalProperties': False},
              retain_evidence, manual_ref='manuals/task-delivery/guide.md')



def replace_session_execution(
    arguments: Mapping[str, Any], *, cwd: Path | None = None,
) -> ToolResult:
    """Replace a stopped member using the existing real-caller authorization."""
    from graphtraj.teams.team_replacement import replace_session

    result = replace_session(
        _string_argument(arguments, "alias"),
        _optional_string_argument(arguments, "actor"),
        _string_list_argument(arguments, "caused_by_event_ids"),
        cwd or Path.cwd(),
    )
    return ToolResult(result, failed="error" in result)


def cleanup_task_execution(
    arguments: Mapping[str, Any], *, cwd: Path | None = None,
) -> ToolResult:
    """Return the existing cleanup result without changing its safety checks."""
    from graphtraj.execution.runner_cleanup import cleanup_task

    response = cleanup_task(cwd or Path.cwd(), _string_argument(arguments, "task_id"),
                            _optional_string_argument(arguments, "worktree_branch"))
    return ToolResult(response.document, failed=not response.succeeded)


def run_codex_main(
    arguments: Mapping[str, Any],
    *,
    cwd: Path | None = None,
    execute: Callable[[Path, str, str | None], dict[str, Any]] | None = None,
) -> ToolResult:
    """Run Codex Main through the host's native request/response transport.

    The executor is supplied by the host, never by operation arguments. The
    CLI owns stdin replies, cancellation, and the existing run_main binding.
    """
    from graphtraj.execution.runner_models import RunnerError

    if execute is None:
        raise RunnerError("unsupported-operation", "Codex Main requires graphtraj delivery main.")
    return ToolResult(execute(
        cwd or Path.cwd(),
        _string_argument(arguments, "instruction"),
        _optional_string_argument(arguments, "resume"),
    ))


register_tool(
    "replace",
    "Replace one stopped actual member while preserving its Team and evidence. "
    "The recorded direct parent or native user approval authorizes replacement. "
    "The target and all descendants must already be stopped.",
    {
        "type": "object",
        "properties": {
            "alias": {"type": "string"},
            "actor": {"type": ["string", "null"], "enum": ["main", "user", None],
                      "description": "Retained caller label; this option grants no replacement authority."},
            "caused_by_event_ids": {"type": "array", "minItems": 1,
                                    "items": {"type": "string"}},
        },
        "required": ["alias", "caused_by_event_ids"],
        "additionalProperties": False,
    },
    replace_session_execution,
    manual_ref="manuals/task-delivery/guide.md",
)
register_tool(
    "cleanup",
    "Clean up one safely integrated task, or one cancelled task (its unmerged branch's last commit "
    "is reported as task_commit), by stable identity. When its Worktree is checked "
    "out on another branch that contains the accepted candidate, name that branch in "
    "worktree_branch; the Worktree is then removed and both branches are kept.",
    {"type": "object", "properties": {"task_id": {"type": "string"},
                                      "worktree_branch": {"type": "string"}},
     "required": ["task_id"], "additionalProperties": False},
    cleanup_task_execution,
    manual_ref="manuals/task-delivery/guide.md",
)
register_tool(
    "main",
    "Run an isolated Main turn using the user's native Runtime settings. Codex only; "
    "graphtraj delivery main supplies native requests on stderr and replies on stdin.",
    {"type": "object", "properties": {
        "instruction": {"type": "string"},
        "resume": {"type": ["string", "null"],
                   "description": "Main record returned by a previous completed invocation."},
    }, "required": ["instruction"], "additionalProperties": False},
    run_codex_main,
    manual_ref="manuals/task-delivery/guide.md",
)


def run_agents(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Run the independent ``agents`` function for the caller already bound here."""
    from graphtraj.interfaces.agents import run_agents_feature

    return run_agents_feature(arguments, cwd=cwd)


def _agents_row() -> tuple[str, str, dict[str, Any]]:
    """Reuse the independent function's own name, description and schema."""
    from graftling import tool_descriptor

    descriptor = tool_descriptor()
    return descriptor["name"], descriptor["description"], descriptor["input_schema"]


# No delivered method guide describes agents; its own description is the reference.
register_tool(*_agents_row(), run_agents)


# CLI names and decoding are presentation metadata, not another parameter schema.
# Unlisted parameters use their Python name and Click's existing scalar/repeated form.
# The JSON list is the CLI form; the hidden repeated singular flag stays
# accepted for existing callers but is not documented.
_CAUSED_BY = {"caused_by_event_ids": ("caused_by_event_ids", "json"),
              "legacy_caused_by_event_ids": ("caused_by_event_ids", "value")}
_CLI = {
    "task_graph": (("graphtraj", "task", "graph"), {"export_revision": ("export_file", "value")}),
    "task_members": (("graphtraj", "task", "members"), {}),
    "task_register": (("graphtraj", "task", "register"), {"task_file": ("", "yaml")}),
    "task_revise": (("graphtraj", "task", "revise"), {"revision_file": ("", "yaml")}),
    "task_complete": (("graphtraj", "task", "complete"), {"completion_file": ("", "yaml")}),
    "task_update": (("graphtraj", "task", "update"), {"state_file": ("", "yaml")}),
    "task_extend_budget": (
        ("graphtraj", "task", "extend-budget"),
        {"caused_by": ("caused_by_event_ids", "value")},
    ),
    "task_backup": (("graphtraj", "task", "backup"), {"sync_all": ("all", "value")}),
    "project_setup": (("graphtraj", "setup"), {}),
    "project_doctor": (("graphtraj", "doctor"), {}),
    "project_runtimes": (("graphtraj", "runtimes"), {}),
    "session_cleanup": (("graphtraj", "sessions", "clean"), {}),
    "worldline_append": (("graphtraj", "worldline", "append"), {"event_file": ("event", "yaml")}),
    "worldline_read": (("graphtraj", "worldline", "read"), {}),
    "worldline_render": (("graphtraj", "worldline", "render"), {}),
    "delivery_state_apply": (("graphtraj", "delivery-state", "apply"), {
        "request_file": ("request", "yaml"), "facts_file": ("facts", "yaml"),
    }),
    "task_integrate": (("graphtraj", "task", "integrate"), {"role": ("role", "yaml-value")}),
    "parent_status": (("graphtraj", "delivery", "parent-status"), {}),
    "swarm": (("graphtraj", "delivery", "--swarm-input"), {"swarm_input": ("", "yaml")}),
    "approved_recovery": (("graphtraj", "delivery", "recover"), _CAUSED_BY),
    "continue": (("graphtraj", "delivery", "continue"), _CAUSED_BY),
    "session_reports": (("graphtraj", "delivery", "reports"), {}),
    "submit_report": (("graphtraj", "delivery", "submit-report"), {}),
    "submit_result": (("graphtraj", "delivery", "submit-result"), {}),
    "decide_result": (("graphtraj", "delivery", "decide-result"), {}),
    "retain_evidence": (("graphtraj", "delivery", "retain-evidence"), {}),
    "replace": (("graphtraj", "delivery", "replace"), _CAUSED_BY),
    "runtime_connections": (("graphtraj", "connections"), {"catalog_file": ("catalog", "yaml"),
                                                                "changes_file": ("changes", "yaml")}),
    "role_organization": (("graphtraj", "roles", "organize"), {"change_file": ("change", "yaml")}),
    "cleanup": (("graphtraj", "delivery", "cleanup"), {}),
    "main": (("graphtraj", "delivery", "main"), {"instruction_file": ("instruction", "text")}),
}
for _name, (_path, _parameters) in _CLI.items():
    TOOLS[_name] = replace(TOOLS[_name], cli_path=_path, cli_parameters=_parameters)



def bind_main_finalize(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> ToolResult:
    """Bind the root caller's actual host without accepting model identity fields."""
    from graphtraj.execution.main_finalize import bind_main_finalize as bind

    return ToolResult(bind(_string_argument(arguments, 'summary_issue'), cwd or Path.cwd(),
                           paused=arguments.get('paused')))


register_tool(
    'bind_main_finalize',
    'Bind Main completion checking to the current host and return its hook configuration.',
    {'type': 'object', 'properties': {
        'summary_issue': {'type': 'string'},
        'paused': {'type': 'boolean', 'description':
                   'Record an explicit user pause or resume of implementation; omit to retain it. '
                   'Only the owning Main may change it. Notifications never resume paused work.'},
     }, 'required': ['summary_issue'], 'additionalProperties': False},
    bind_main_finalize,
    manual_ref="manuals/task-delivery/guide.md",
)
TOOLS['bind_main_finalize'] = replace(
    TOOLS['bind_main_finalize'], cli_path=('graphtraj', 'bind-finalize'),
)


# Method-only features carry the guide's own frontmatter description and no
# executable action. Their identifiers are the delivered guide directory names,
# so the registry stays the only catalog of feature identifiers.
METHOD_FEATURES = (
    ("setup-project", "Establish a project's GraphTraj paths, task tracker, available "
     "execution resources and shared conventions while preserving existing choices."),
    ("task-breakdown", "Break an agreed goal into independently verifiable tasks, "
     "recursively sizing them for available resources and connecting the results each "
     "task needs."),
    ("task-delivery", "Coordinate accepted tasks through dispatch, result submission, "
     "acceptance, integration and recovery."),
    ("research", "Investigate a factual question across relevant primary sources and "
     "deliver an evidence-based answer with citations, limitations and unresolved "
     "uncertainty."),
    ("concept-clarification", "Clarify ambiguous terminology, concept boundaries and "
     "relationships using concrete scenarios and the project's accepted meanings. Use "
     "when shared understanding needs to change or become explicit."),
)

METHOD_FEATURE_NAMES = tuple(name for name, _ in METHOD_FEATURES)

for _feature, _description in METHOD_FEATURES:
    register_tool(
        _feature,
        _description,
        _EMPTY_SCHEMA,
        None,
        manual_ref="manuals/{0}/guide.md".format(_feature),
    )
