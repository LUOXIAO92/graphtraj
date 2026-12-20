"""Increment-based Task budget extension without disrupting running workers."""

from __future__ import annotations

import copy
import math
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from graphtraj import file_lock
from graphtraj.configuration.project_configuration import (
    ProjectConfiguration,
    load_project_configuration,
    runner_directory as project_runner_directory,
)
from graphtraj.execution.approved_recovery import review_proposal
from graphtraj.execution.execution_budget import (
    read_execution_budget,
    split_execution_budget_front_matter,
    start_approved_window,
)
from graphtraj.execution.runner_control import _send_session
from graphtraj.execution.runner_heartbeat import execution_start_lock
from graphtraj.execution.runner_io import write_yaml_durably
from graphtraj.execution.runner_models import RunnerError
from graphtraj.execution.runner_status import (
    caller_alias,
    owning_execution,
    read_alias_mapping,
)
from graphtraj.graph import task_protocol as protocol
from graphtraj.graph.delivery_state import read_team
from graphtraj.graph.delivery_worldline import (
    _read_shards,
    append_project_worldline_event,
    read_worldline,
)
from graphtraj.graph.task_graph import (
    _load_task_state,
    _lock,
    _unlock,
    definition_name,
)
from graphtraj.workspace.runner_project import discover_project_root


@dataclass(frozen=True)
class _BudgetProject:
    """Resolved Harness paths and configuration for budget extension."""

    harness_root: Path
    state_directory: Path
    runner_directory: Path
    configuration: ProjectConfiguration


def _resolve_budget_project(cwd: Path) -> _BudgetProject:
    """Resolve Harness paths from ``cwd`` without spawning Git subprocesses."""
    root   = discover_project_root(cwd)
    config = load_project_configuration(root)
    return _BudgetProject(
        harness_root=config.harness_root,
        state_directory=config.state,
        runner_directory=project_runner_directory(config.harness_root),
        configuration=config,
    )


_ALLOWED_ARGUMENTS = frozenset({
    "task_id",
    "additional_minutes",
    "reason",
    "caused_by_event_ids",
    "resume",
})

_MIN_REASON_LENGTH = 8

_PLACEHOLDER_REASONS = frozenset({
    "timeout",
    "timed out",
    "more time",
    "need more time",
    "extend",
    "extend budget",
    "budget exceeded",
    "continue",
    "超时",
    "加时",
    "续时",
    "延长预算",
    "需要更多时间",
    "继续",
})

_PLACEHOLDER_COMPACT = frozenset(
    item.replace(" ", "") for item in _PLACEHOLDER_REASONS
)

_REASON_GUIDANCE = (
    "must be at least 8 characters and not a bare placeholder; inspect member "
    "status, session_reports, or recent session_read events and state observed "
    "progress and remaining work"
)

_MAIN_ONLY_MESSAGE = (
    "Only Main may extend a Task execution budget; ask your parent with "
    "concrete progress and remaining work."
)


def _normalize_reason(text: str) -> str:
    """Fold case, strip punctuation/symbols, and collapse whitespace for placeholder checks."""
    cleaned = "".join(
        " " if unicodedata.category(ch)[0] in ("P", "S") else ch
        for ch in text
    )
    return " ".join(cleaned.split()).casefold()


def _is_placeholder_reason(trimmed: str) -> bool:
    """Return whether ``trimmed`` is a bare placeholder instead of an investigation summary."""
    normalized = _normalize_reason(trimmed)
    return (
        not normalized
        or normalized in _PLACEHOLDER_REASONS
        or normalized.replace(" ", "") in _PLACEHOLDER_COMPACT
    )


def budget_extension_input_errors(
    arguments: Any,
    path: str = "arguments",
) -> list[dict[str, str]]:
    """Return every stateless problem in ``task_extend_budget`` arguments.

    Parameters
    ----------
    arguments : Any
        Caller-supplied arguments mapping.
    path : str, optional
        Dotted location prefix reported in each ``{"path", "reason"}`` entry.

    Returns
    -------
    list of dict
        Every validation error found without reading project state.
    """
    if not isinstance(arguments, Mapping):
        return [{"path": path, "reason": "must be an object"}]

    errors: list[dict[str, str]] = []
    for key in sorted(set(arguments) - _ALLOWED_ARGUMENTS):
        errors.append({"path": f"{path}.{key}", "reason": "unknown argument"})

    task_id = arguments.get("task_id")
    if not isinstance(task_id, str) or protocol.TASK_ID.fullmatch(task_id) is None:
        errors.append({"path": f"{path}.task_id", "reason": "must be a Task ID"})

    minutes = arguments.get("additional_minutes")
    if (
        isinstance(minutes, bool)
        or not isinstance(minutes, (int, float))
        or not math.isfinite(minutes)
        or minutes <= 0
    ):
        errors.append({
            "path":   f"{path}.additional_minutes",
            "reason": "must be a positive finite increment in minutes (> 0)",
        })

    reason = arguments.get("reason")
    if not isinstance(reason, str):
        errors.append({"path": f"{path}.reason", "reason": _REASON_GUIDANCE})
    else:
        trimmed = reason.strip()
        if len(trimmed) < _MIN_REASON_LENGTH or _is_placeholder_reason(trimmed):
            errors.append({"path": f"{path}.reason", "reason": _REASON_GUIDANCE})

    if "caused_by_event_ids" in arguments:
        causes = arguments["caused_by_event_ids"]
        if not isinstance(causes, list):
            errors.append({
                "path":   f"{path}.caused_by_event_ids",
                "reason": "must be a list of unique non-empty Worldline event IDs",
            })
        elif (
            any(not isinstance(item, str) or not item.strip() for item in causes)
            or len(set(causes)) != len(causes)
        ):
            errors.append({
                "path":   f"{path}.caused_by_event_ids",
                "reason": "must contain unique non-empty Worldline event IDs",
            })

    if "resume" in arguments and not isinstance(arguments["resume"], bool):
        errors.append({"path": f"{path}.resume", "reason": "must be a boolean"})

    return errors


def _require_main_caller(runner_directory: Path) -> None:
    """Reject any bound child Agent caller; only top-level Main may extend budgets."""
    if caller_alias(runner_directory) is not None:
        raise RunnerError("authority-denied", _MAIN_ONLY_MESSAGE)


def _require_valid_arguments(arguments: Any) -> dict[str, Any]:
    """Validate and normalize ``task_extend_budget`` arguments."""
    errors = budget_extension_input_errors(arguments)
    if errors:
        raise RunnerError(
            "invalid-input",
            "; ".join(f"{item['path']}: {item['reason']}" for item in errors),
        )
    return {
        "task_id":             arguments["task_id"],
        "additional_minutes":  arguments["additional_minutes"],
        "reason":              arguments["reason"].strip(),
        "caused_by_event_ids": list(arguments.get("caused_by_event_ids", [])),
        "resume":              arguments.get("resume", False),
    }


def _require_retained_causes(
    events: Sequence[Mapping[str, Any]],
    causes: Sequence[str],
) -> None:
    """Require non-empty ``caused_by_event_ids`` to name retained Worldline events."""
    if not causes:
        return
    known_ids = {event["event_id"] for event in events}
    if any(event_id not in known_ids for event_id in causes):
        raise RunnerError(
            "invalid-input",
            "causal Project Worldline event IDs must identify retained events.",
        )


def _require_extendable_task(task: Mapping[str, Any]) -> None:
    """Require an active, non-integrated Task before extending its budget."""
    task_id = task["task_id"]
    if task.get("disposition") != "active":
        raise ValueError(
            f"Task {task_id} is not active (disposition={task.get('disposition')})"
        )
    if task.get("status") == "integrated":
        raise ValueError(f"Task {task_id} is already integrated")


def _read_live_budget(budget_path: Path) -> dict[str, Any]:
    """Read and minimally validate ``execution-budget.yml``."""
    try:
        state = yaml.safe_load(budget_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise RunnerError(
            "TASK_FILE_INVALID",
            "The Task execution budget accounting is invalid.",
        ) from error
    if not isinstance(state, dict) or not isinstance(state.get("budget"), dict):
        raise RunnerError(
            "TASK_FILE_INVALID",
            "The Task execution budget accounting is invalid.",
        )
    return state


def _initial_minutes_from_state(
    state: Mapping[str, Any],
    task: Mapping[str, Any],
) -> int | float:
    """Extract planned ``estimated_minutes.total`` from live state or definition."""
    budget_block = state.get("budget", {}).get("execution_budget", {})
    estimated    = budget_block.get("estimated_minutes", {})
    if "total" in estimated:
        return estimated["total"]
    parsed = read_execution_budget(task["body"])
    if parsed is None:
        raise ValueError(f"Task {task['task_id']} has no execution_budget to extend")
    return parsed.definition["execution_budget"]["estimated_minutes"]["total"]


def _build_live_proposal(
    request: Mapping[str, Any],
    live_state: Mapping[str, Any],
    task: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Build the review proposal for a live budget extension.

    Snapshots only the budget-extension fields (``initial_minutes``,
    ``approved_minutes``, ``stopped``) so concurrent worker writes to
    ``notifications``, ``stopping_checks``, or ``sessions`` during human review
    never trigger a false stale error.
    """
    task_id           = request["task_id"]
    additional        = request["additional_minutes"]
    initial_minutes   = _initial_minutes_from_state(live_state, task)
    previous_approved = live_state.get("approved_minutes", 0)
    causes            = set(request["caused_by_event_ids"])

    before = {
        "task_id":          task_id,
        "initial_minutes":  initial_minutes,
        "approved_minutes": previous_approved,
        "stopped":          bool(live_state.get("stopped", False)),
    }
    after = {
        "task_id":          task_id,
        "initial_minutes":  initial_minutes,
        "approved_minutes": previous_approved + additional,
        "stopped":          False,
    }
    return {
        "request":   dict(request),
        "before":    before,
        "after":     after,
        "authority": [event for event in events if event["event_id"] in causes],
    }


def _count_task_extensions(
    events: Sequence[Mapping[str, Any]],
    task_id: str,
) -> int:
    """Count retained ``task-budget-extended`` and positive-minute ``recovery-applied`` events."""
    count = 0
    for event in events:
        if event.get("task_id") != task_id:
            continue
        kind = event.get("event")
        if kind == "task-budget-extended":
            count += 1
        elif kind == "recovery-applied":
            minutes = (
                event.get("proposal", {})
                .get("request", {})
                .get("additional_minutes", 0)
            )
            if (
                isinstance(minutes, (int, float))
                and not isinstance(minutes, bool)
                and minutes > 0
            ):
                count += 1
    return count


def preview_budget_extension_proposal(
    arguments: dict[str, Any],
    cwd: Path,
) -> dict[str, Any] | None:
    """Return the reviewed live budget-extension proposal without side effects, or ``None``.

    Returns ``None`` when ``execution_budget.require_human_approval`` is
    ``False`` (the default) or when the Task has no ``execution-budget.yml``
    yet (pre-dispatch extension).
    """
    project = _resolve_budget_project(cwd)
    _require_main_caller(project.runner_directory)
    request = _require_valid_arguments(arguments)

    if not project.configuration.require_budget_approval:
        return None

    task_directory, task = _load_task_state(
        project.state_directory / "tasks",
        request["task_id"],
    )
    _require_extendable_task(task)

    budget_path = task_directory / "execution-budget.yml"
    if not budget_path.is_file():
        return None

    events = read_worldline(project.state_directory, project.harness_root)
    _require_retained_causes(events, request["caused_by_event_ids"])
    live_state = _read_live_budget(budget_path)
    return _build_live_proposal(request, live_state, task, events)


def _resume_stopped_root_sessions(
    project: Any,
    task_directory: Path,
    task: Mapping[str, Any],
    additional_minutes: int | float,
    reason: str,
    event_id: str,
) -> tuple[list[str], list[str]]:
    """Resume stopped root Sessions of the Task's active Team; leave running roots untouched.

    Returns ``(resumed_aliases, already_running_aliases)``.
    """
    resumed_aliases:         list[str] = []
    already_running_aliases: list[str] = []

    ordinal = task.get("active_team_ordinal")
    if ordinal is None:
        return resumed_aliases, already_running_aliases

    team_path = task_directory / "teams" / str(ordinal) / "team.yml"
    if not team_path.is_file():
        return resumed_aliases, already_running_aliases

    team = read_team(team_path)
    if team.get("status") != "active":
        return resumed_aliases, already_running_aliases

    member_aliases = sorted({
        member["session_ref"]
        for member in team.get("members", {}).values()
        if isinstance(member, dict) and isinstance(member.get("session_ref"), str)
    })

    continuation = (
        f"Task execution budget extended by +{additional_minutes:g} minutes "
        f"({reason}). Continue within the accepted Task scope."
    )

    for alias in member_aliases:
        try:
            mapping, session_dir = read_alias_mapping(project.runner_directory, alias)
        except RunnerError:
            continue
        if (
            mapping.get("task_id") != task["task_id"]
            or mapping.get("team_generation") != ordinal
            or mapping.get("parent") is not None
        ):
            continue

        # Never lock or interrupt a root Session that is already executing.
        owning = owning_execution(alias, session_dir, mapping)
        if owning is not None:
            already_running_aliases.append(alias)
            continue

        stop_file = session_dir / "stop.yml"
        if stop_file.is_file() and not stop_file.is_symlink():
            with execution_start_lock(project.runner_directory):
                stop_record = yaml.safe_load(stop_file.read_text(encoding="utf-8"))
                if isinstance(stop_record, dict) and stop_record.get("resumed") is not True:
                    write_yaml_durably(stop_file, {**stop_record, "resumed": True})

        _send_session(
            alias,
            continuation,
            session_dir,
            mapping,
            (event_id,),
            project.harness_root,
            require_budget_permission=True,
        )
        resumed_aliases.append(alias)

    return resumed_aliases, already_running_aliases


def _extend_live_task(
    project: Any,
    request: Mapping[str, Any],
    task_directory: Path,
    task: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Apply a live non-disruptive increment to ``execution-budget.yml``."""
    task_id            = request["task_id"]
    additional_minutes = request["additional_minutes"]
    reason             = request["reason"]
    causes             = request["caused_by_event_ids"]
    resume             = request["resume"]
    budget_path        = task_directory / "execution-budget.yml"

    if project.configuration.require_budget_approval:
        live_snapshot = _read_live_budget(budget_path)
        proposal      = _build_live_proposal(request, live_snapshot, task, events)
        decision      = review_proposal(
            proposal, project.harness_root, project.runner_directory,
        )
        if decision != {"decision": "accept"}:
            rationale = decision.get("rationale")
            message   = "Budget extension was not approved; no change was applied."
            if isinstance(rationale, str) and rationale.strip():
                message += " Reviewer reason: " + rationale
            raise RunnerError("recovery-denied", message)

    summary_state: dict[str, Any] = {}
    tasks_dir = project.state_directory / "tasks"
    tasks_lock = _lock(tasks_dir, exclusive=True)
    try:
        # Lock order matches approved_recovery: tasks/.lock then .execution-budget.lock.
        # Running workers' launch.yml locks are never touched.
        with (task_directory / ".execution-budget.lock").open("a+b") as budget_lock:
            file_lock.flock(budget_lock, file_lock.LOCK_EX)

            def mutate(recorded: dict[str, Any]) -> Any:
                locked_dir, locked_task = _load_task_state(tasks_dir, task_id)
                _require_extendable_task(locked_task)
                locked_budget_path = locked_dir / "execution-budget.yml"
                if not locked_budget_path.is_file():
                    raise RunnerError(
                        "TASK_FILE_INVALID",
                        "The Task execution budget accounting is missing.",
                    )

                # Re-read the freshest on-disk state so concurrent worker writes
                # (notifications, stopping_checks, sessions) survive intact.
                original_bytes    = locked_budget_path.read_bytes()
                live_state        = yaml.safe_load(original_bytes.decode("utf-8"))
                if not isinstance(live_state, dict) or not isinstance(live_state.get("budget"), dict):
                    raise RunnerError(
                        "TASK_FILE_INVALID",
                        "The Task execution budget accounting is invalid.",
                    )

                now               = time.time()
                before_state      = copy.deepcopy(live_state)
                initial_minutes   = _initial_minutes_from_state(live_state, locked_task)
                previous_approved = live_state.get("approved_minutes", 0)
                new_approved      = previous_approved + additional_minutes
                was_stopped       = bool(live_state.get("stopped", False))

                updated_state = dict(live_state)
                updated_state["approved_minutes"] = new_approved
                updated_state["stopped"]          = False
                updated_state = start_approved_window(before_state, updated_state, now)

                write_yaml_durably(locked_budget_path, updated_state)

                total_budget = initial_minutes + new_approved
                elapsed      = round(max(0.0, (now - live_state["started_at"]) / 60), 2)
                locked_events = _read_shards(project.state_directory)[1]
                ext_count     = _count_task_extensions(locked_events, task_id) + 1

                recorded["initial_minutes"]           = initial_minutes
                recorded["previous_approved_minutes"] = previous_approved
                recorded["total_budget_minutes"]      = total_budget
                recorded["stopped_cleared"]           = was_stopped
                recorded["evidence_refs"]             = [
                    locked_budget_path.resolve().relative_to(
                        project.harness_root.resolve()
                    ).as_posix()
                ]

                summary_state.update({
                    "task":                      locked_task,
                    "task_directory":            locked_dir,
                    "initial_minutes":           initial_minutes,
                    "previous_approved_minutes": previous_approved,
                    "total_budget_minutes":      total_budget,
                    "elapsed_minutes":           elapsed,
                    "extension_count":           ext_count,
                    "stopped_cleared":           was_stopped,
                })

                def restore() -> None:
                    locked_budget_path.write_bytes(original_bytes)

                return restore

            recorded = append_project_worldline_event(
                project.state_directory,
                project.harness_root,
                {
                    "event":               "task-budget-extended",
                    "task_id":             task_id,
                    "mode":                "live",
                    "additional_minutes":  additional_minutes,
                    "reason":              reason,
                    "resume":              resume,
                    "caused_by_event_ids": list(causes),
                    "evidence_refs":       [],
                },
                mutate,
            )
    finally:
        _unlock(tasks_lock)

    resumed_aliases:         list[str] = []
    already_running_aliases: list[str] = []
    if resume:
        resumed_aliases, already_running_aliases = _resume_stopped_root_sessions(
            project,
            summary_state["task_directory"],
            summary_state["task"],
            additional_minutes,
            reason,
            recorded["event_id"],
        )

    return {
        "task_id":                   task_id,
        "mode":                      "live",
        "initial_minutes":           summary_state["initial_minutes"],
        "previous_approved_minutes": summary_state["previous_approved_minutes"],
        "added_minutes":             additional_minutes,
        "total_budget_minutes":      summary_state["total_budget_minutes"],
        "elapsed_minutes":           summary_state["elapsed_minutes"],
        "extension_count":           summary_state["extension_count"],
        "stopped_cleared":           summary_state["stopped_cleared"],
        "resumed_aliases":           resumed_aliases,
        "already_running_aliases":   already_running_aliases,
        "event_id":                  recorded["event_id"],
    }


def _extend_pre_dispatch_task(
    project: Any,
    request: Mapping[str, Any],
) -> dict[str, Any]:
    """Increment ``estimated_minutes.total`` in front matter without altering Markdown prose."""
    task_id            = request["task_id"]
    additional_minutes = request["additional_minutes"]
    reason             = request["reason"]
    causes             = request["caused_by_event_ids"]
    resume             = request["resume"]

    summary_state: dict[str, Any] = {}
    tasks_dir  = project.state_directory / "tasks"
    tasks_lock = _lock(tasks_dir, exclusive=True)
    try:
        def mutate(recorded: dict[str, Any]) -> Any:
            locked_dir, locked_task = _load_task_state(tasks_dir, task_id)
            _require_extendable_task(locked_task)
            if (locked_dir / "execution-budget.yml").is_file():
                raise RunnerError(
                    "operation-failed",
                    "Task execution budget started concurrently; retry task_extend_budget.",
                )

            old_body = locked_task["body"]
            budget   = read_execution_budget(old_body)
            if budget is None:
                raise ValueError(f"Task {task_id} has no execution_budget to extend")

            # Preserve the Markdown prose below the closing '---' byte-for-byte.
            split = split_execution_budget_front_matter(old_body)
            assert split is not None
            _, raw_front_matter, markdown_body = split
            budget_doc = yaml.safe_load(raw_front_matter)

            initial_minutes = budget_doc["execution_budget"]["estimated_minutes"]["total"]
            new_total       = initial_minutes + additional_minutes
            budget_doc["execution_budget"]["estimated_minutes"]["total"] = new_total
            budget_doc["execution_budget"]["revision_reason"]            = reason

            new_front_matter = yaml.safe_dump(
                budget_doc, sort_keys=False, allow_unicode=True,
            )
            new_body = f"---\n{new_front_matter}---\n{markdown_body}"

            updated_definition         = {key: locked_task[key] for key in protocol.TASK_PROPERTIES}
            updated_definition["body"] = new_body
            protocol.validate_definition(updated_definition)

            definition_rel  = definition_name(recorded["event_id"])
            definition_path = locked_dir / definition_rel
            state_path      = locked_dir / "task.yml"
            original_state  = state_path.read_bytes()

            definition_path.parent.mkdir(exist_ok=True)
            try:
                definition_path.write_text(
                    protocol.render_definition(updated_definition),
                    encoding="utf-8",
                )
                definition_path.chmod(0o444)
                write_yaml_durably(
                    state_path,
                    protocol.execution_record({
                        **locked_task,
                        "current_definition": definition_rel,
                    }),
                )
            except Exception:
                if definition_path.exists():
                    definition_path.chmod(0o600)
                    definition_path.unlink(missing_ok=True)
                state_path.write_bytes(original_state)
                raise

            locked_events = _read_shards(project.state_directory)[1]
            ext_count     = _count_task_extensions(locked_events, task_id) + 1

            recorded["initial_minutes"]      = initial_minutes
            recorded["total_budget_minutes"] = new_total
            recorded["current_definition"]   = definition_rel
            recorded["evidence_refs"]        = [
                definition_path.resolve().relative_to(
                    project.harness_root.resolve()
                ).as_posix()
            ]

            summary_state.update({
                "initial_minutes":      initial_minutes,
                "total_budget_minutes": new_total,
                "extension_count":      ext_count,
            })

            def restore() -> None:
                if definition_path.exists():
                    definition_path.chmod(0o600)
                    definition_path.unlink(missing_ok=True)
                state_path.write_bytes(original_state)

            return restore

        recorded = append_project_worldline_event(
            project.state_directory,
            project.harness_root,
            {
                "event":               "task-budget-extended",
                "task_id":             task_id,
                "mode":                "pre_dispatch",
                "additional_minutes":  additional_minutes,
                "reason":              reason,
                "resume":              resume,
                "caused_by_event_ids": list(causes),
                "evidence_refs":       [],
            },
            mutate,
        )
    finally:
        _unlock(tasks_lock)

    return {
        "task_id":                   task_id,
        "mode":                      "pre_dispatch",
        "initial_minutes":           summary_state["initial_minutes"],
        "previous_approved_minutes": 0,
        "added_minutes":             additional_minutes,
        "total_budget_minutes":      summary_state["total_budget_minutes"],
        "elapsed_minutes":           0.0,
        "extension_count":           summary_state["extension_count"],
        "stopped_cleared":           False,
        "resumed_aliases":           [],
        "already_running_aliases":   [],
        "event_id":                  recorded["event_id"],
    }


def extend_task_budget(
    arguments: Mapping[str, Any],
    *,
    cwd: Path | None = None,
) -> dict[str, Any]:
    """Extend a Task's execution budget by a positive increment ``additional_minutes``.

    Supports both live dispatched Tasks (updating ``execution-budget.yml`` under
    the Task and budget locks without interrupting running workers) and
    pre-dispatch Tasks (updating ``estimated_minutes.total`` in front matter
    while preserving the Markdown body byte-for-byte).

    Parameters
    ----------
    arguments : Mapping[str, Any]
        Validated input containing ``task_id``, ``additional_minutes``,
        ``reason``, and optional ``caused_by_event_ids`` and ``resume``.
    cwd : Path or None, optional
        Working directory inside the Harness Project; defaults to ``Path.cwd()``.

    Returns
    -------
    dict
        Structured budget summary including ``mode``, ``total_budget_minutes``,
        ``extension_count``, ``stopped_cleared``, ``resumed_aliases``, and
        ``event_id``.
    """
    working_dir = cwd if cwd is not None else Path.cwd()
    project     = _resolve_budget_project(working_dir)
    _require_main_caller(project.runner_directory)
    request = _require_valid_arguments(arguments)

    events = read_worldline(project.state_directory, project.harness_root)
    _require_retained_causes(events, request["caused_by_event_ids"])

    task_directory, task = _load_task_state(
        project.state_directory / "tasks",
        request["task_id"],
    )
    _require_extendable_task(task)

    if (task_directory / "execution-budget.yml").is_file():
        return _extend_live_task(project, request, task_directory, task, events)
    return _extend_pre_dispatch_task(project, request)
