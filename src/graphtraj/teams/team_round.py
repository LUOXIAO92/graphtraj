"""Formal task execution with retained Task, Team and Session evidence."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

from graphtraj import file_lock
from graphtraj.configuration.project_configuration import links_worktree_documents
from graphtraj.workspace.project_files import ignore_worktree_documents
from graphtraj.execution.execution_budget import (
    caller_notice_fd,
    execution_budget_monitor,
)
from graphtraj.configuration.role_definitions import resolve_child_role
from graphtraj.graph.delivery_worldline import append_project_worldline_event, read_worldline
from graphtraj.configuration.project_roles import (
    ProjectRolesError,
    configured_role_name,
)
from graphtraj.execution.runner_batch import (
    parse_batch,
    read_batch,
    read_session_task,
    retain_batch,
    valid_task_id,
)
from graphtraj.execution.runner_capacity import capacity_positions
from graphtraj.execution.runner_connection import (
    current_parent_connection, inherited_parent_connection, parent_connection,
)
from graphtraj.execution.runner_io import write_yaml_durably
from graphtraj.execution.runner_heartbeat import execution_start_lock, ownership_is_held
from graphtraj.execution.runner_models import (
    Batch,
    LaunchResponse,
    RunnerError,
    Task,
)
from graphtraj.workspace.runner_project import (
    discover_project,
    discover_project_root,
    preflight_worktree,
    provision_worktree,
    registered_worktrees,
    run_git,
)
from graphtraj.execution.runner_status import (
    caller_alias,
    conflicting_binding_field,
    owning_execution,
    read_alias_mapping,
    read_terminal_outcome,
    session_occupied,
    require_execution_allowed,
    require_direct_authority,
    require_stopped_subtree,
)
from graphtraj.execution.runner_transport import record_runtime_identity
from graphtraj.runtimes import runtime_adapter
from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError
from graphtraj.execution.runner_models import MEMBER_RUN_ENV
from graphtraj.graph.task_graph import _load_states, _result_complete


_AGENT_EVIDENCE_ERROR = "AGENT_EVIDENCE_INVALID"


def register_child_batch(batch: Batch, cwd: Path, registration: Path) -> LaunchResponse:
    """Register authorized direct children for the actual calling Session."""

    # The entry's own working directory locates the project, and the Runner's
    # own record decides which Session this registration belongs to; a request
    # cannot name another Session's registration path.
    project = discover_project(
        discover_project_root(cwd), require_clean_integration=False
    )
    caller = caller_alias(project.runner_directory)
    parent = (
        read_alias_mapping(project.runner_directory, caller)[0]
        if caller is not None else None
    )
    if (
        parent is None
        or registration
        != project.runner_directory / "sessions" / caller / "child-registration.yml"
    ):
        raise RunnerError(
            "authority-denied",
            "A caller may register a direct child Batch only "
            "through its own Session registration.",
        )
    parent_task = parent["task_id"]
    _require_dispatch_roles(project, batch, parent)
    if any(task.task_id != parent_task for task in batch.tasks):
        raise RunnerError("authority-denied", "Children must belong to their parent's Task.")
    # The role_tree alone bounds how deep dispatch can go: every edge above
    # was checked against it, so no separate depth limit applies.
    from graphtraj.teams.team_replacement import require_active_session

    require_active_session(project, caller)
    try:
        with execution_start_lock(project.runner_directory):
            mapping = read_alias_mapping(project.runner_directory, caller)[0]
            require_execution_allowed(project.runner_directory, caller, mapping)
            earlier = _withdraw_ended_registration(registration, mapping["execution_id"])
            # A later dispatch in the same turn joins the pending child Batch,
            # so all members start together when this turn completes.
            entries = [*earlier["entries"], *yaml.safe_load(batch.source_bytes)["tasks"]]
            combined = parse_batch({"tasks": entries})
            taken = {child["alias"] for child in earlier["tasks"]}
            children = list(earlier["tasks"])
            for task in batch.tasks:
                alias = _agent_alias(project, task, task.role, parent["team_generation"], taken)
                taken.add(alias)
                children.append({"task_id": task.task_id, "role": task.role,
                                 "alias": alias, "launch_status": "registered"})
            retained = retain_batch(project.state_directory, combined)
            write_yaml_durably(registration, {
                "execution_id": mapping["execution_id"],
                "retained_batch_file": str(retained), "tasks": children,
            })
    except (OSError, yaml.YAMLError) as error:
        raise RunnerError("BATCH_RETENTION_FAILED", "The parent worker could not register the child Batch.") from error
    return LaunchResponse(
        document={
            "retained_batch_file": str(retained),
            "tasks": children,
        },
        succeeded=True,
    )


def _task_policy(task: Task, role: str | None = None) -> str:
    """Return the fixed policy applied to this invocation."""

    if role is None or task.role == role:
        return task.policy_role or task.role
    return role


def _require_dispatch_roles(project: Any, batch: Batch, parent: dict | None) -> None:
    """Validate every configured direct edge before retaining or starting work."""
    parent_reference = parent.get("role_reference", parent["role"]) if parent else None
    for task in batch.tasks:
        reference = task.role_reference or task.role
        if not project.roles.permits_dispatch(parent_reference, reference):
            raise RunnerError("authority-denied", "role_tree does not permit this direct dispatch.")
        if task.inline_preset is None:
            try:
                project.roles.preset(reference)
            except ProjectRolesError as error:
                raise RunnerError("ROLE_NOT_CONFIGURED", str(error)) from error


def launch_team_batch(batch: Batch, cwd: Path) -> LaunchResponse:
    """Execute the selected authorized roles through the common task driver."""
    project = discover_project(cwd, require_clean_integration=False)
    _require_dispatch_roles(project, batch, None)
    host = current_parent_connection() or runtime_adapter.current_host_connection()
    with parent_connection(host):
        return _run_batch_workers(project, batch)


def continue_stopped_task(
    task_id: str,
    caused_by_event_ids: tuple[str, ...],
    cwd: Path,
    *,
    budget_only: bool = False,
) -> dict[str, Any]:
    """Restore budget permission, optionally leaving all original Sessions stopped."""

    if not valid_task_id(task_id):
        raise RunnerError("invalid-input", "Task identity is invalid.")
    if (
        not caused_by_event_ids
        or len(caused_by_event_ids) != len(set(caused_by_event_ids))
        or any(not event_id for event_id in caused_by_event_ids)
    ):
        raise RunnerError(
            "invalid-input",
            "Continuation requires unique causal Project Worldline event IDs.",
        )
    project = discover_project(cwd, require_clean_integration=False)
    try:
        states = _load_states(project.state_directory / "tasks")
        task_directory, state = states[task_id]
    except KeyError:
        raise RunnerError("invalid-input", "The supplied Task is not registered.") from None
    except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
        raise RunnerError(
            "TASK_FILE_INVALID", "The selected registered Task is invalid."
        ) from error
    generation = state["active_team_ordinal"]
    roots = {}
    team_context = {}
    if not state["active"]:
        raise RunnerError("invalid-input", "Explicit continuation requires an active Task.")
    if generation is None:
        # Before native creation there is no member whose parent can authorize
        # recovery. Use the same actual root caller identity as root dispatch.
        if caller_alias(project.runner_directory) is not None:
            raise RunnerError("authority-denied", "Only the root caller may continue this Task.")
        if state["status"] not in {"pending", "ready"} or any(
            not _result_complete({key: value for key, (_, value) in states.items()}, dependency)
            for dependency in state["dependencies"]
        ):
            raise RunnerError("invalid-input", "Explicit continuation requires a ready Task.")
    elif state["status"] not in {"implementing", "reviewing", "reworking"} and not (
        # Integration recovery may restore budget permission, but must not
        # resume the accepted roots or change the retained integration state.
        budget_only and state["status"] in {"integrating", "resolving-integration", "escalated"}
        and any(
            event.get("task_id") == task_id
            and event["event"].startswith("task-integration-")
            and event.get("to_status") == state["status"]
            and event.get("candidate") == state["current_candidate"]
            for event in read_worldline(project.state_directory, project.harness_root)
        )
    ):
        raise RunnerError(
            "invalid-input", "Explicit continuation requires the current active Team."
        )
    if generation is not None:
        try:
            team = yaml.safe_load(
                (task_directory / "teams" / str(generation) / "team.yml").read_text(
                    encoding="utf-8"
                )
            )
            if team["status"] != "active":
                raise ValueError("Team is not active")
            members = {}
            for member in team["members"].values():
                alias = member.get("session_ref")
                if isinstance(alias, str):
                    mapping, _ = read_alias_mapping(project.runner_directory, alias)
                    if (mapping["task_id"] != task_id
                            or mapping["team_generation"] != generation):
                        raise ValueError("Member mapping does not match the current Team")
                    members[alias] = mapping
            team_context = {"team_ordinal": generation, "team_round": team["current_round"]}
            for alias, mapping in members.items():
                parent = mapping["parent"]
                if parent is not None:
                    parent_mapping, _ = read_alias_mapping(project.runner_directory, parent)
                    # Replacing a parent does not promote its retained children to
                    # task roots or transfer their control to the replacement.
                    if (parent_mapping["task_id"] == task_id
                            and parent_mapping["team_generation"] == generation):
                        continue
                roots[alias] = mapping
            if not roots:
                if members or not budget_only:
                    raise ValueError("The Team has no actual root Sessions")
                # Retired members stay retired. Main may restore only the
                # Task's budget permission before a separately scoped swarm.
                if caller_alias(project.runner_directory) is not None:
                    raise RunnerError("authority-denied", "Only the root caller may continue this Task.")
            # Validate the whole operation before clearing its sampled stop. Explicit
            # subtree stops stay bound to the old entities and require replacement.
            # A budget-only continuation resumes no root, so their stops still
            # refuse them later but do not block a separately scoped swarm.
            for alias, mapping in roots.items():
                require_direct_authority(project.runner_directory, alias, mapping)
                if not budget_only:
                    require_stopped_subtree(project.runner_directory, alias)
                    require_execution_allowed(project.runner_directory, alias, mapping)
        except (OSError, TypeError, ValueError, yaml.YAMLError, RunnerError) as error:
            if isinstance(error, RunnerError):
                raise
            raise RunnerError(
                "operation-failed", "The stopped Team cannot resume its retained lifecycle."
            ) from error
    monitor = execution_budget_monitor(task_directory, task_id, state["task_name"])
    if monitor is None or not monitor.is_stopped():
        raise RunnerError(
            "invalid-input", "Explicit continuation requires a sampled stopped Task."
        )
    try:
        events = read_worldline(project.state_directory, project.harness_root)
    except (OSError, ValueError) as error:
        raise RunnerError(
            "operation-failed", "The Project Worldline could not be read."
        ) from error
    decisions = [
        event for event in events if event["event_id"] in caused_by_event_ids
    ]
    if len(decisions) != len(caused_by_event_ids):
        raise RunnerError(
            "invalid-input",
            "causal Project Worldline event IDs must identify retained events.",
        )
    try:
        continuation = append_project_worldline_event(
            project.state_directory,
            project.harness_root,
            {
                "event": "team-continuation-started",
                "caused_by_event_ids": list(caused_by_event_ids),
                "evidence_refs": list(
                    dict.fromkeys(
                        reference
                        for event in decisions
                        for reference in event["evidence_refs"]
                    )
                ),
                "task_id": task_id,
                **team_context,
            },
        )
    except (OSError, ValueError) as error:
        raise RunnerError(
            "operation-failed", "The continuation could not be recorded in the Project Worldline."
        ) from error
    monitor.continue_after_stop()
    from graphtraj.execution.runner_control import send_instruction

    resumed = [
        send_instruction(
            alias,
            "Continue the accepted task in this original Session within its retained "
            "budget and permissions. Preserve prior reports, results and Trace evidence.",
            cwd, (continuation["event_id"],),
        )
        for alias in roots if not budget_only
    ]
    if not budget_only:
        # Ends and notices held while their parent was stopped now reach the
        # resumed tree once. A budget-only continuation resumes no parent.
        for alias in roots:
            # A live Driver still shows its own children's 'driver' holds (F3).
            deliver_released_ends(project.runner_directory, alias, frozenset({"budget-stop"}))
        observers = {notice.get("observer") for notice in monitor.pending_parent_notices()}
        for observer in sorted(name for name in observers if isinstance(name, str)):
            directory = project.runner_directory / "sessions" / observer
            if directory.is_dir():
                try:
                    monitor.deliver_parent_notices(directory)
                except (RunnerError, OSError, ValueError, yaml.YAMLError):
                    pass  # Still pending; the observer's next delivery retries.
    return {"task_id": task_id, "continuation_event_id": continuation["event_id"],
            "tasks": resumed}


def _run_batch_workers(
    project: Any,
    batch: Batch,
    retained: Path | None = None,
    parent_alias: str = "",
    capacity_fd: int | None = None,
) -> LaunchResponse:
    """Dispatch the retained Batch through its task workers."""
    notice_fd, close_notice_fd = caller_notice_fd()
    try:
        workers = []
        with capacity_positions(project, len(batch.tasks), capacity_fd) as positions:
            if retained is None:
                retained = retain_batch(project.state_directory, batch)
            for index, position in enumerate(positions):
                try:
                    environment = dict(os.environ)
                    environment.pop(MEMBER_RUN_ENV, None)  # managed, not escaped (450)
                    environment.pop("GRAPHTRAJ_PARENT_CONNECTION", None)
                    host = current_parent_connection()
                    if not parent_alias and host is not None:
                        environment["GRAPHTRAJ_PARENT_CONNECTION"] = (
                            json.dumps(host) if isinstance(host, dict) else host
                        )
                    if notice_fd is not None:
                        environment["GRAPHTRAJ_BUDGET_NOTICE_FD"] = str(notice_fd)
                    worker = subprocess.Popen(
                        [sys.executable, "-I", "-m", "graphtraj.teams.team_round",
                         str(retained), str(index), str(position.fileno()), parent_alias],
                        cwd=project.harness_root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                        env=environment,
                        pass_fds=(position.fileno(),) if notice_fd is None else (position.fileno(), notice_fd),
                    )
                except OSError as error:
                    worker = RunnerError("RUNTIME_WORKER_START_FAILED", str(error))
                workers.append(worker)
                position.close()
        results = []
        for task, worker in zip(batch.tasks, workers):
            if isinstance(worker, RunnerError):
                results.append(_failed_task(task, worker))
                continue
            output, diagnostic = worker.communicate()
            if worker.returncode == 0:
                results.append(yaml.safe_load(output))
            else:
                results.append(_failed_task(task, RunnerError("RUNTIME_WORKER_FAILED", diagnostic.strip())))
        return LaunchResponse(
            document={"retained_batch_file": str(retained), "tasks": results},
            succeeded=all("error" not in result for result in results),
        )
    finally:
        if close_notice_fd and notice_fd is not None:
            os.close(notice_fd)


def _failed_task(
    task: Task, error: RunnerError, launched: dict[str, Any] | None = None,
    runner_directory: Path | None = None,
) -> dict[str, Any]:
    """Name a failed launch's child, if it started, by its alias and execution id.

    A child's failed, interrupted or erroring end already reached the parent
    when it happened (375 F10). Its entry then only refers to that delivered
    end, ``end: delivered``, and keeps the error code without repeating it.
    """
    entry: dict[str, Any] = {
        "task_id": task.task_id, "task_name": task.task_name, "role": task.role,
        **{key: launched[key] for key in ("alias", "execution_id") if (launched or {}).get(key)},
        "launch_status": "failed", "error": error.as_document(),
    }
    if runner_directory is not None and _end_delivered(runner_directory, entry.get("alias"),
                                                         entry.get("execution_id")):
        entry["end"] = "delivered"
        entry["error"] = {"code": entry["error"]["code"]}
    return entry


def _end_delivered(runner_directory: Path, alias: str | None, execution_id: str | None) -> bool:
    """Whether this execution's end notice was received by the child's parent."""
    if not alias or not execution_id:
        return False
    try:
        lines = (runner_directory / "sessions" / alias / "parent-notices.jsonl").read_text(
            encoding="utf-8").splitlines()
        return any(record.get("delivery") == "received"
                   and (record.get("identity") or {}).get("execution_id") == execution_id
                   and (record.get("identity") or {}).get("type") in {"failed", "interrupted", "runtime-error"}
                   for record in map(json.loads, lines))
    except (OSError, ValueError, AttributeError):
        return False


def _registered_batch_task(project: Any, requested: Task) -> Task:
    """Read one registered Task definition without changing its state."""

    task_directory = project.state_directory / "tasks" / (
        requested.task_id + "-" + requested.task_name
    )
    try:
        state = yaml.safe_load((task_directory / "task.yml").read_text(encoding="utf-8"))
        definition = task_directory / state["current_definition"]
        content = definition.read_text(encoding="utf-8")
    except (KeyError, OSError, TypeError, yaml.YAMLError) as error:
        raise RunnerError("TASK_FILE_INVALID", "The selected registered Task is invalid.") from error
    if state.get("task_id") != requested.task_id or state.get("task_name") != requested.task_name:
        raise RunnerError("TASK_FILE_INVALID", "The selected registered Task is invalid.")
    return replace(requested, task_file=definition.resolve(), task_content=content)


def _deliver_task(
    project: Any,
    requested: Task,
    retained_batch: Path,
    capacity_fd: int,
    parent_alias: str | None = None,
    registered: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Prepare a Task workspace and run exactly the selected actual member.

    ``registered`` receives the member's alias and own execution id once known.

    The existing native Worker creates, binds and registers the Session before
    its first turn. Execution completion does not decide task acceptance.
    """
    task = _registered_batch_task(project, requested)
    evidence = project.state_directory / "tasks" / (task.task_id + "-" + task.task_name)
    with execution_start_lock(project.runner_directory):
        states = _load_states(project.state_directory / "tasks")
        state = states[task.task_id][1]
        if not state["active"] or any(
            not _result_complete({key: value for key, (_, value) in states.items()}, dependency)
            for dependency in state["dependencies"]
        ):
            raise RunnerError("TASK_NOT_READY", "The Task needs active disposition and completed dependencies.")
        generation = state.get("active_team_ordinal")
        team = None
        if generation is not None:
            team = yaml.safe_load((evidence / "teams" / str(generation) / "team.yml").read_text())
        reopened = parent_alias is None and reopened_without_worktree(project, state, team)
        if parent_alias is None and (generation is None or reopened):
            # Dependencies and disposition decide readiness above; a stored
            # pending or ready status both mean the Task has not started.
            if not reopened and state["status"] not in {"pending", "ready"}:
                raise RunnerError("TASK_ALREADY_ACTIVE", "The selected Task has already started.")
            generation = generation or 1
            worktree = prepare_task_worktree(project, task)
        else:
            if team["status"] != "active":
                raise RunnerError("team-not-active", "The task Team has stopped starting work.")
            worktree = project.harness_root / state["worktree"]
            if parent_alias is not None:
                parent, _ = read_alias_mapping(project.runner_directory, parent_alias)
                _require_dispatch_roles(project, Batch((task,), b""), parent)
                if parent["task_id"] != task.task_id or parent["team_generation"] != generation:
                    raise RunnerError("authority-denied", "Child must retain its parent's active task.")
        if not worktree.is_dir():
            raise RunnerError("WORKTREE_CONFLICT", "The task Worktree is unavailable.")
    if state["status"] == "resolving-integration":
        from graphtraj.teams.merge_resolution import integration_assignment

        worktree, prompt = integration_assignment(project, task, parent_alias)
    else:
        prompt = None
    traces = evidence / "teams" / str(generation) / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    (traces.parent / "rounds/1").mkdir(parents=True, exist_ok=True)
    registered = {} if registered is None else registered
    alias, session = _run_agent(
        project, task, task.role, worktree, evidence, traces, None, None,
        None, parent_alias, retained_batch, prompt, capacity_fd=capacity_fd,
        # A conflict resolver is an ordinary root: its caller answers its
        # permission requests, so waiting here for its end would deadlock (402).
        register_member=True, wait_for_completion=parent_alias is not None,
        driver_reports_end=parent_alias is not None, registered=registered,
    )
    if parent_alias is not None:
        _run_registered_children(project, task, alias, session, retained_batch, capacity_fd)
    mapping = read_alias_mapping(project.runner_directory, alias)[0]
    return {"task_id": task.task_id, "task_name": task.task_name,
            "role": task.role, "alias": alias, "session": session,
            # The member's core Agent reference, which every agents control
            # (status, wait, send, interrupt, retire) accepts as its alias does.
            "agent": registered.get("agent") or mapping.get("agent"),
            # This launch's own execution: a parent's send may already have
            # started a successor under the alias (372).
            "execution_id": registered.get("execution_id") or mapping["execution_id"],
            "worktree_path": str(worktree),
            "launch_status": "completed" if parent_alias is not None else "launched"}


def run_session_children(job_file: Path) -> None:
    """Drive registered children after a standalone launch or send turn ends."""
    registration = job_file.parent / "child-registration.yml"
    if not registration.exists() or read_terminal_outcome(job_file.parent / "execution.yml") != "completed":
        return
    project = discover_project(discover_project_root(job_file), require_clean_integration=False)
    mapping, _ = read_alias_mapping(project.runner_directory, job_file.parent.name)
    retained = Path(mapping["retained_batch_file"])
    task = read_session_task(mapping, project.harness_root)
    _run_registered_children(
        project, _registered_batch_task(project, task), mapping["alias"],
        mapping["session"], retained, int(os.environ["GRAPHTRAJ_CAPACITY_FD"]),
    )


def _run_registered_children(
    project: Any,
    task: Task,
    alias: str,
    session: str,
    retained_batch: Path,
    capacity_fd: int,
) -> None:
    """Execute registered children, then deliver their outcomes to their parent.

    The Driver keeps a shared lock on ``driver.lock`` while it may still show
    its children's held ends; :func:`release_orphaned_driver_ends` reads a
    free lock as a Driver that ended before its results turn.
    """
    lock_file = project.runner_directory / "sessions" / alias / "driver.lock"
    with lock_file.open("ab") as lock:
        file_lock.flock(lock, file_lock.LOCK_SH)
        _drive_registered_children(project, task, alias, session, retained_batch, capacity_fd)


def release_orphaned_driver_ends(runner_directory: Path, alias: str) -> None:
    """Hold again as ``driver-ended`` the 'driver' holds no live Driver will show (gap a).

    A Driver that died between a child's end and its results turn leaves its
    children's completed ends held for a turn that never comes. With no
    Driver holding the lock, each such end is held for its own delivery once,
    which a continuation or a later delivery of held ends performs.
    """
    from graphtraj.execution.runner_control import held_ends, rehold_ends

    try:
        lock = (runner_directory / "sessions" / alias / "driver.lock").open("ab")
    except OSError:
        return
    with lock:
        try:
            file_lock.flock(lock, file_lock.LOCK_EX | file_lock.LOCK_NB)
        except OSError:
            return                      # a live Driver still shows them
        rehold_ends(held_ends(runner_directory, alias, frozenset({"driver"})), "driver-ended")


def deliver_released_ends(
    runner_directory: Path, alias: str, kinds: frozenset[str] = frozenset(),
) -> None:
    """Deliver once the held ends of ``kinds`` and those no live Driver will show."""
    from graphtraj.execution.runner_control import deliver_held_ends, held_ends

    release_orphaned_driver_ends(runner_directory, alias)
    deliver_held_ends(held_ends(runner_directory, alias, kinds | {"driver-ended"}))


def _batch_aliases(runner_directory: Path, retained_batch: Path) -> list[str]:
    """Return the aliases of the Sessions launched from ``retained_batch``."""
    aliases = []
    sessions = runner_directory / "sessions"
    for directory in sorted(sessions.iterdir()) if sessions.is_dir() else ():
        try:
            launch = yaml.safe_load((directory / "launch.yml").read_text(encoding="utf-8"))
            if Path(launch["mapping"]["retained_batch_file"]).resolve() == Path(retained_batch).resolve():
                aliases.append(directory.name)
        except (OSError, UnicodeError, yaml.YAMLError, KeyError, TypeError):
            continue
    return aliases


def _drive_registered_children(
    project: Any,
    task: Task,
    alias: str,
    session: str,
    retained_batch: Path,
    capacity_fd: int,
) -> None:
    from graphtraj.execution.runner_control import (
        _send_session, batch_ends, deliver_held_ends, held_ends, mark_ends_aggregated, rehold_ends,
    )

    directory = project.runner_directory / "sessions" / alias
    registration = directory / "child-registration.yml"
    while True:
        # Existing input and startup locks serialize registration consumption
        # with sends, registration and stops; children need no lifetime lock.
        with (directory / "launch.yml").open("rb") as lock:
            file_lock.flock(lock, file_lock.LOCK_EX)
            with execution_start_lock(project.runner_directory):
                mapping, _ = read_alias_mapping(project.runner_directory, alias)
                if (_registered_execution(registration) != mapping["execution_id"]
                        or not (directory / "execution.yml").is_file()
                        or read_terminal_outcome(directory / "execution.yml") != "completed"):
                    return
                require_execution_allowed(project.runner_directory, alias, mapping)
                batch, retained = _registered_batch(registration, Path(mapping["worktree_path"]))
        children = _run_batch_workers(project, batch, retained, alias, capacity_fd)
        monitor = execution_budget_monitor(
            project.state_directory / "tasks" / (task.task_id + "-" + task.task_name),
            task.task_id, task.task_name,
        )
        if monitor is not None and monitor.is_stopped():
            # A budget stop stopped this parent too; its results must not resume it.
            # Their held ends reach it once when it is continued or resumed.
            rehold_ends(held_ends(project.runner_directory, alias, frozenset({"driver"})), "budget-stop")
            raise RunnerError("EXECUTION_BUDGET_STOPPED", "Runner stopped the parent's Task.")
        # Each child's Worker, and the Driver inside it, has now ended, so the
        # ends a dead Driver left for its results turn reach that child (gap a).
        for child in _batch_aliases(project.runner_directory, retained):
            deliver_released_ends(project.runner_directory, child)
        # Each child's own end was held for this turn (Q7): it is shown once here.
        held = batch_ends(held_ends(project.runner_directory, alias), retained)
        try:
            # The stop is checked again under the parent's input lock (F7c).
            _send_session(
                alias, "Direct child execution results:\n" + yaml.safe_dump(children.document, allow_unicode=True),
                directory, mapping, (), project.harness_root, capacity_fd=capacity_fd,
                retain_notice_channel=True, parent_input=False, require_budget_permission=True,
            )
        except RunnerError as error:
            if error.code == "execution-budget-stopped":
                rehold_ends(held, "budget-stop")
                raise RunnerError("EXECUTION_BUDGET_STOPPED", "Runner stopped the parent's Task.") from error
            deliver_held_ends(held)  # Not shown by this turn; deliver each end itself.
            raise
        mark_ends_aggregated(held)
        # Input acknowledgement is not completion. Each Driver retains its
        # results until the parent finishes any further registration.
        while True:
            with (directory / "launch.yml").open("rb") as lock:
                file_lock.flock(lock, file_lock.LOCK_EX)
                mapping, _ = read_alias_mapping(project.runner_directory, alias)
                if (directory / "execution.yml").is_file():
                    outcome = read_terminal_outcome(directory / "execution.yml")
                    terminal = yaml.safe_load((directory / "execution.yml").read_text())
                    if terminal.get("budget_stopped"):
                        raise RunnerError("EXECUTION_BUDGET_STOPPED", "Runner stopped the parent execution.")
                    if outcome != "completed":
                        raise RunnerError("RUNTIME_PROVIDER_FAILED", "The parent ended with " + outcome)
                    break
                if not ownership_is_held(directory, mapping["worker_pid"]):
                    raise RunnerError("RUNTIME_WORKER_FAILED", "The parent Worker ended without a terminal result.")
            time.sleep(0.05)


def _registered_batch(registration: Path, worktree: Path) -> tuple[Batch, Path]:
    if not registration.is_file():
        raise RunnerError("BATCH_SCHEMA_INVALID", "The parent did not register its required direct child Batch.")
    document = yaml.safe_load(registration.read_text(encoding="utf-8"))
    registration.unlink()
    retained = Path(document["retained_batch_file"])
    return read_batch(retained, worktree), retained


def _registered_execution(registration: Path) -> str | None:
    """Return the execution that registered a pending child Batch, if recorded."""
    if not registration.is_file():
        return None
    return yaml.safe_load(registration.read_text(encoding="utf-8")).get("execution_id")


def _withdraw_ended_registration(registration: Path, execution_id: str) -> dict[str, list]:
    """Return this execution's pending registration, clearing one an ended execution left.

    The caller holds the execution startup lock, so the live execution is
    ``execution_id`` and any other recorded owner has ended without starting
    its Batch. An unattributed registration is neither started nor discarded.

    Returns
    -------
    dict
        ``entries`` holds the task entries this execution already registered
        and ``tasks`` their registered children; both are empty otherwise.

    Raises
    ------
    RunnerError
        When the existing registration records no owning execution.
    """
    if not registration.is_file():
        return {"entries": [], "tasks": []}
    document = yaml.safe_load(registration.read_text(encoding="utf-8"))
    owner = document.get("execution_id")
    if owner == execution_id:
        retained = Path(document["retained_batch_file"])
        return {"entries": yaml.safe_load(retained.read_bytes())["tasks"],
                "tasks": document["tasks"]}
    if owner is None:
        raise RunnerError(
            "child-registration-unowned",
            f"{registration} (Batch {document['retained_batch_file']}) records no owning "
            "execution, so Runner can neither start nor discard it. Return this to the "
            "direct parent: interrupting this Session withdraws the registration, then "
            "approved recovery resumes it.",
        )
    withdraw_child_registration(registration, f"Execution {owner} ended without starting it.")
    return {"entries": [], "tasks": []}


def withdraw_pending_children(directory: Path) -> None:
    """Withdraw a stopped Session's unstarted Batch under the caller's startup lock.

    Registration and consumption take the same lock. Already consumed Batches
    observe the stop through their parent before starting further work.
    """
    registration = directory / "child-registration.yml"
    if registration.is_file():
        withdraw_child_registration(registration, "The Session was interrupted before it started.")


def withdraw_child_registration(registration: Path, reason: str) -> None:
    """Retain the withdrawn registration in its Session events, then remove it."""
    document = yaml.safe_load(registration.read_text(encoding="utf-8"))
    with (registration.parent / "events.jsonl").open("a", encoding="utf-8") as events:
        events.write(json.dumps({
            "type": "runner-child-registration-withdrawn",
            "registration": document, "reason": reason,
        }) + "\n")
        events.flush()
        os.fsync(events.fileno())
    registration.unlink()


def _trace_ref(project: Any, traces: Path, alias: str) -> str:
    return (traces / alias / "events.jsonl").relative_to(project.harness_root).as_posix()


def _runtime_access_failure(
    diagnostic: str, reports: tuple[Path, ...]
) -> bool:
    observed = diagnostic.lower()
    if any(
        marker in observed
        for marker in (
            "permission denied",
            "operation not permitted",
            "filesystem sandbox",
        )
    ):
        return True
    if (
        "writable root" in observed
        and "symlink" in observed
        and "not supported" in observed
    ):
        return True
    condition = "the report target is not authorized for this role"
    return condition in observed and any(
        "resolved={0}; condition={1}".format(
            report.resolve(strict=False), condition
        ) in diagnostic
        for report in reports
    )


def _runtime_command_parse_error(diagnostic: str) -> str | None:
    observed = diagnostic.lower()
    for marker in ("cannot verify ", "cannot parse "):
        index = observed.rfind(marker)
        if index >= 0:
            return diagnostic[index:].splitlines()[0].strip()
    return None


def _readiness_predecessor(project: Any, task_id: str) -> str:
    event = next(
        (
            item
            for item in reversed(
                read_worldline(project.state_directory, project.harness_root)
            )
            if item.get("task_id") == task_id
            and item.get("to_status") == "ready"
        ),
        None,
    )
    if event is None:
        raise RunnerError(
            "TASK_FILE_INVALID",
            "The ready Task has no causal readiness event.",
        )
    return event["event_id"]


def _run_agent(
    project: Any,
    task: Task,
    role: str,
    worktree: Path,
    evidence: Path,
    traces: Path,
    alias: str | None,
    expected_session: str | None,
    registration: Path | None,
    parent_alias: str | None,
    retained_batch: Path,
    prompt: str | None = None,
    *,
    capacity_fd: int | None = None,
    reports_only: bool = False,
    wait_for_completion: bool = True,
    task_environment: dict[str, str] | None = None,
    register_member: bool = False,
    replaces_alias: str | None = None,
    driver_reports_end: bool = False,
    registered: dict[str, Any] | None = None,
) -> tuple[str, str]:
    team_file = traces.parent / "team.yml"
    if team_file.exists():
        team = yaml.safe_load(team_file.read_text())
        if team["status"] != "active":
            raise RunnerError("team-not-active", "The Team has stopped starting new work.")
    with capacity_positions(project, 1, capacity_fd) as positions:
        return _execute_agent(
            project, task, role, worktree, evidence, traces, alias,
            expected_session, registration, parent_alias, retained_batch, prompt,
            positions[0].fileno(), reports_only,
            wait_for_completion=wait_for_completion,
            task_environment=task_environment,
            register_member=register_member, replaces_alias=replaces_alias,
            driver_reports_end=driver_reports_end, registered=registered,
        )


def _execute_agent(
    project: Any,
    task: Task,
    role: str,
    worktree: Path,
    evidence: Path,
    traces: Path,
    alias: str | None,
    expected_session: str | None,
    registration: Path | None,
    parent_alias: str | None,
    retained_batch: Path,
    prompt: str | None,
    capacity_fd: int,
    reports_only: bool = False,
    input_delivered: threading.Event | None = None,
    wait_for_completion: bool = True,
    task_environment: dict[str, str] | None = None,
    register_member: bool = False,
    replaces_alias: str | None = None,
    driver_reports_end: bool = False,
    registered: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Prepare a permitted execution; the Worker checks again at native startup.

    ``driver_reports_end`` marks a registered child whose end the parent's
    Driver returns in its "Direct child execution results" turn.
    """
    with execution_start_lock(project.runner_directory):
        requested = (
            read_alias_mapping(project.runner_directory, alias)[0]
            if alias is not None and expected_session is not None
            else {"parent": parent_alias}
        )
        require_execution_allowed(project.runner_directory, alias or "new child", requested)
    generation = int(traces.parent.name) if traces.parent.name.isdigit() else 1
    new_session = alias is None
    if new_session:
        # Members started together may share a role. Claiming the Session
        # directory under the startup lock gives each one its own alias.
        with execution_start_lock(project.runner_directory):
            alias = _agent_alias(project, task, role, generation)
            session_directory = project.runner_directory / "sessions" / alias
            session_directory.mkdir(parents=True)
    else:
        session_directory = project.runner_directory / "sessions" / alias
        if not session_directory.is_dir():
            raise RunnerError("RUNTIME_WORKER_FAILED", "The mapped Session is unavailable.")
        # A continue starts the next execution only after the retained terminal
        # record confirms the recorded one ended; a create claims no record.
        owning = owning_execution(
            alias,
            session_directory,
            None if expected_session is None
            else read_alias_mapping(project.runner_directory, alias)[0],
        )
        if owning is not None:
            raise session_occupied(alias, owning)

    # A reserved Session directory stays empty until the launch request is
    # written, so a refused preparation releases the alias it claimed.
    try:
        trace = traces / alias / "events.jsonl"

        policy_role = _task_policy(task, role)
        monitor = (
            None
            if reports_only
            else execution_budget_monitor(evidence, task.task_id, task.task_name)
        )
        team_file = traces.parent / "team.yml"
        ordinal = yaml.safe_load(team_file.read_text())["current_round"] if team_file.exists() else 1
        if (new_session and team_file.exists()
                and yaml.safe_load((evidence / "task.yml").read_text())["status"] == "resolving-integration"
                and not (traces.parent / "rounds" / str(ordinal)).stat().st_mode & 0o200):
            ordinal += 1
        report_files: tuple[Path, ...] = ()
        if expected_session is not None:
            from graphtraj.execution.runner_control import _session_report_paths

            report_files = tuple(
                Path('.state') / path.relative_to(evidence)
                for path in _session_report_paths(alias, project.harness_root)
            )
        # The launched entity keeps its role name; the configured reference that
        # selected its Runtime settings travels with this Session's records. A seat
        # another identity occupies is selected by its own role, not by its batch's.
        own_seat = task.role == role
        reference = task.role_reference if own_seat and task.role_reference is not None else role
        if expected_session is None:
            try:
                preset = (
                    task.inline_preset
                    if own_seat and task.inline_preset is not None
                    else project.roles.preset(reference)
                )
            except ProjectRolesError as error:
                raise RunnerError("ROLE_NOT_CONFIGURED", str(error)) from error
            report_files = _role_report_files(task, preset.reports, role, generation, ordinal, alias)
            resolved_role = resolve_child_role(policy_role, preset, project.harness_root)
            adapter = runtime_adapter.select_runtime_adapter(resolved_role.settings.runtime)
            context = adapter.preflight_runtime_context(
                harness_root=project.harness_root,
                git_common_directory=project.common_directory,
                role=resolved_role,
                worktree=worktree,
                evidence=evidence,
                requested_skills=task.requested_skills,
                report_files=report_files,
            ).finalize()

        if task.report_file is not None:
            task = replace(task, report_file=report_files[0])

        # Validate Runtime inputs before publishing an allocation. Native creation
        # still follows the atomic directory reservation and durable launch request.
    except BaseException:
        if new_session:
            session_directory.rmdir()
        raise

    if new_session:
        # One Session directory owns one Agent Entity and at most one live
        # execution; this create claimed its directory when choosing the alias.
        trace_directory = traces / alias
        trace_directory.mkdir()
        # The Trace entry later reads the Runtime-owned native Session record;
        # this Session keeps the Runner's own records for the same execution.
        (trace_directory / "events.jsonl").touch()
        (session_directory / "events.jsonl").touch()

    if expected_session is None:
        launch_file = session_directory / "launch.yml"
        write_yaml_durably(
            launch_file,
            {
                **context.launch_document(),
                "context_evidence": context.evidence_document(),
                "operation": "launch",
                "drive_children": not wait_for_completion,
                "driver_reports_end": driver_reports_end,
                "monitor_execution_budget": monitor is not None,
                "member_registration": ({"member": configured_role_name(role).replace("-", "_"), "replaces": replaces_alias}
                                        if register_member else None),
                "mapping": {
                    "alias": alias,
                    "runtime": context.runtime,
                    "task_id": task.task_id,
                    "team_generation": generation,
                    "role": role,
                    "role_reference": reference,
                    "parent": parent_alias,
                    "parent_connection": (
                        current_parent_connection() or inherited_parent_connection()
                    ) if parent_alias is None else None,
                    "retained_batch_file": str(retained_batch),
                    "worktree_path": str(worktree),
                    "trace_file": str(trace),
                    "report_files": [path.as_posix() for path in report_files],
                    "report_file": (
                        task.report_file.as_posix()
                        if task.report_file is not None else None
                    ),
                },
            },
        )
        job_file = launch_file
        runtime_environment = context.runtime_environment()
    else:
        job_file, runtime_environment = _resume_job(
            session_directory, expected_session, role, worktree, evidence, report_files,
            reports_only=reports_only,
        )

    task_prompt = prompt or task.task_content
    if task.instruction:
        task_prompt += "\n## Additional instruction\n\n" + task.instruction + "\n"
    round_directory = traces.parent / "rounds" / str(ordinal)
    task_prompt += "\nAssigned report paths: " + ', '.join(map(str, report_files)) + ".\n"
    task_prompt += (
        "Every version of this Task's definition, including the initial text, is a read-only "
        "file `.state/definitions/<event_id>.md` named by the Worldline event that recorded it, "
        "so names sort oldest to newest. A revision during execution adds a newer file; "
        "`current_definition` in `.state/task.yml` names the current one, and task_graph with "
        "this Task in details returns it.\n"
    )
    task_prompt += (
        "To submit a task result, use the tasks tool's submit_result feature "
        "including Worktree-relative result_refs, evidence_refs, completion and unresolved items.\n"
        "An authorized parent records its decision with the tasks tool's decide_result feature, "
        "supplying submission_id, commit, decision (accepted or rejected), reason "
        "and Harness-relative evidence_refs. Read the child's submission through the tasks tool's "
        "session_reports feature. A report alone does not record acceptance.\n"
    )
    if reports_only:
        task_prompt += (
            "\nThis continuation has read-only Worktree access. New implementation "
            "and dispatch are prohibited. Use only the exact report paths and Git "
            "metadata already authorized by Runner.\n"
        )
    reports = [evidence.joinpath(*path.parts[1:]) for path in report_files]
    events_file = session_directory / "events.jsonl"
    if expected_session is None:
        record_runtime_identity(events_file, context.runtime)
    try:
        stderr_offset = (session_directory / "stderr.log").stat().st_size
    except OSError:
        stderr_offset = 0
    with events_file.open("a", encoding="utf-8") as events:
        events.write(json.dumps({"type": "runner-execution-start"}) + "\n")
    try:
        # The Trace entry reads the Runtime-owned native record, which this
        # execution keeps appending to while it runs.
        trace_offset = trace.stat().st_size
    except OSError:
        trace_offset = 0
    environment = {
        **runtime_environment,
        **(task_environment or {}),
        "GRAPHTRAJ_TEAM_ROUND": str(ordinal),
        "GRAPHTRAJ_ROLE": role,
        "GRAPHTRAJ_EVIDENCE": str(evidence),
        "GRAPHTRAJ_TASK_ID": task.task_id,
        "GRAPHTRAJ_TASK_NAME": task.task_name,
        "GRAPHTRAJ_HARNESS_ROOT": str(project.harness_root),
        "GRAPHTRAJ_TEAM_GENERATION": str(generation),
    }
    # The recorded entity, never its role spelling, identifies the caller.
    environment["GRAPHTRAJ_PARENT_ALIAS"] = alias
    environment["GRAPHTRAJ_PARENT_REGISTRATION"] = str(session_directory / "child-registration.yml")
    if registered is not None:
        registered["alias"] = alias
    session_id, outcome = _run_session_worker(
        session_directory, job_file, worktree, task_prompt, environment,
        capacity_fd, input_delivered, wait_for_completion, registered,
    )
    if outcome == "budget-stopped":
        raise RunnerError(
            "EXECUTION_BUDGET_STOPPED",
            "Runner selected stopping for the Task execution budget.",
        )
    if not wait_for_completion:
        return alias, session_id
    adapter = runtime_adapter.select_runtime_adapter(
        yaml.safe_load(job_file.read_text(encoding="utf-8"))["runtime"]
    )
    diagnostic = adapter.current_execution_diagnostic(
        session_directory, trace, stderr_offset, trace_offset
    )
    if outcome == "interrupted":
        # A stop recorded for this member or its ancestors explains the
        # interruption; it is neither a provider failure nor retryable.
        require_execution_allowed(
            project.runner_directory, alias, read_alias_mapping(project.runner_directory, alias)[0],
        )
    if outcome != "completed":
        if _runtime_access_failure(diagnostic, tuple(reports)):
            raise RunnerError(
                "RUNTIME_ACCESS_DENIED",
                "The {0} Team member encountered a Runtime access/configuration failure. "
                "Return it to the responsible operator; do not ask the Agent to self-correct. "
                "Evidence: {1}. {2}".format(
                    role, _trace_ref(project, traces, alias), diagnostic.strip()
                ),
            )
        raise RunnerError(
            "RUNTIME_PROVIDER_FAILED",
            "The {0} Team member ended with {1}. Return this system/provider failure "
            "to the caller or superior for a later retry; do not ask the Agent to "
            "self-correct. Evidence: {2}. {3}".format(
                role, outcome, _trace_ref(project, traces, alias), diagnostic.strip()
            ),
        )
    if (
        any(not path.is_file() for path in reports)
        and _runtime_access_failure(diagnostic, tuple(reports))
    ):
        raise RunnerError(
            "RUNTIME_ACCESS_DENIED",
            "The {0} Team member encountered a Runtime access/configuration failure. "
            "Return it to the responsible operator; do not ask the Agent to "
            "self-correct. Evidence: {1}. {2}".format(
                role, _trace_ref(project, traces, alias), diagnostic.strip()
            ),
        )
    if any(not path.is_file() for path in reports):
        command_error = _runtime_command_parse_error(diagnostic)
        if command_error is not None:
            with events_file.open("a", encoding="utf-8") as events:
                events.write(
                    json.dumps(
                        {
                            "type": "runtime-command-parse",
                            "message": command_error,
                        }
                    )
                    + "\n"
                )
    with (session_directory / "events.jsonl").open("a", encoding="utf-8") as trace:
        for path in reports:
            if path.is_file():
                trace.write(json.dumps({"type": "report-observed", "path": path.relative_to(evidence).as_posix(),
                                        "content": path.read_text(encoding="utf-8")}) + "\n")
    return alias, session_id


def _resume_job(
    session_directory: Path,
    expected_session: str,
    role: str,
    worktree: Path,
    evidence: Path,
    report_files: tuple[Path, ...],
    *,
    reports_only: bool = False,
) -> tuple[Path, dict[str, str]]:
    launch_file = session_directory / "launch.yml"
    mapping_file = session_directory / "mapping.yml"
    try:
        launch = yaml.safe_load(launch_file.read_text(encoding="utf-8"))
        mapping = yaml.safe_load(mapping_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise RunnerError("RUNTIME_WORKER_FAILED", "The mapped Session is unavailable.") from error
    if (
        not isinstance(launch, dict)
        or not isinstance(mapping, dict)
        or launch.get("runtime") != mapping.get("runtime")
        or not isinstance(launch.get("adapter_request"), dict)
        or not isinstance(launch.get("mapping"), dict)
        or mapping.get("session") != expected_session
        or not isinstance(launch.get("connection"), dict)
    ):
        raise RunnerError("RUNTIME_WORKER_FAILED", "The mapped Session is unavailable.")
    # The Session record owns the Agent Entity and its direct parent; a retained
    # launch input that disagrees cannot re-attach or re-parent it.
    if conflicting_binding_field(mapping, launch["mapping"]) is not None:
        raise RunnerError(
            "AGENT_BINDING_CONFLICT",
            "The retained launch input does not match this Session's recorded "
            "Agent Entity, so it cannot change its ownership.",
        )
    connection = launch["connection"]
    try:
        adapter = runtime_adapter.select_runtime_adapter(mapping["runtime"])
        runtime_environment = adapter.recovery_environment(connection)
        adapter_request = adapter.refresh_report_paths(
            launch["adapter_request"],
            worktree=worktree,
            evidence=evidence,
            report_files=report_files,
            role=role,
            reports_only=reports_only,
            session_directory=session_directory,
        )
    except RuntimeAdapterError as error:
        raise RunnerError(error.code, error.message) from error
    resume_file = session_directory / "resume.yml"
    write_yaml_durably(
        resume_file,
        {
            "operation": "resume",
            "runtime": mapping["runtime"],
            "adapter_request": adapter_request,
            "context_evidence": launch.get("context_evidence", {}),
            "expected_session": expected_session,
            "monitor_execution_budget": not reports_only,
            "mapping": {
                key: value
                for key, value in mapping.items()
                if key not in {"worker_pid", "runtime_pid"}
            },
        },
    )
    return resume_file, dict(runtime_environment)


def _has_parent_notice_route(job_file: Path) -> bool:
    """Return whether the Worker's notices reach its parent without this call.

    A Worker with a recorded parent or captured parent host connection sends
    budget notices through ``notify_direct_parent``. A Worker without either
    writes them only to the caller's notice channel, which this call keeps
    read by waiting for the Worker to exit.
    """
    mapping = yaml.safe_load(job_file.read_text(encoding="utf-8"))["mapping"]
    return isinstance(mapping.get("parent"), str) or mapping.get("parent_connection") is not None


def _run_session_worker(
    session_directory: Path,
    job_file: Path,
    worktree: Path,
    prompt: str,
    runtime_environment: object,
    capacity_fd: int,
    input_delivered: threading.Event | None,
    wait_for_completion: bool = True,
    registered: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Run a native Worker, retaining a needed caller notice channel until it exits.

    ``registered`` receives this Worker's own ``execution_id``. Its mapping and
    terminal are read while they are still its own: once it has ended, a
    parent's send may start a successor that replaces both.

    A root Worker still drives its own registered children. Without
    ``wait_for_completion`` the call returns once the Worker's registration is
    confirmed when no notice channel exists or the Worker's notices have their
    own parent route. Otherwise waiting keeps the original CLI/MCP channel
    reader alive through that execution, without waiting for task acceptance,
    which belongs to the caller after this call returns.
    """
    if not isinstance(runtime_environment, dict):
        raise RunnerError("RUNTIME_WORKER_FAILED", "The Runtime Session could not be started.")
    execution = session_directory / "execution.yml"
    error = session_directory / (
        "resume-error.yml" if job_file.name == "resume.yml" else "launch-error.yml"
    )
    error.unlink(missing_ok=True)
    worker_environment = dict(os.environ)
    worker_environment.pop(MEMBER_RUN_ENV, None)  # managed, not escaped (450)
    worker_environment.update(runtime_environment)
    worker_environment["GRAPHTRAJ_CAPACITY_FD"] = str(capacity_fd)
    notice_fd, close_notice_fd = caller_notice_fd()
    if notice_fd is not None:
        worker_environment["GRAPHTRAJ_BUDGET_NOTICE_FD"] = str(notice_fd)
    try:
        with (session_directory / "worker-stderr.log").open(
            "w", encoding="utf-8"
        ) as diagnostics:
            worker = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-m",
                    "graphtraj.execution.runner_worker",
                    str(job_file),
                ],
                cwd=worktree,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=diagnostics,
                text=True,
                start_new_session=True,
                env=worker_environment,
                pass_fds=(capacity_fd,) + ((int(notice_fd),) if notice_fd else ()),
            )
            assert worker.stdin is not None
            worker.stdin.write(prompt)
            worker.stdin.close()
            if not wait_for_completion and (
                notice_fd is None or _has_parent_notice_route(job_file)
            ):
                from graphtraj.execution.runner_control import _await_session_resume

                _await_session_resume(worker, session_directory, error, None)
                mapping, _ = read_alias_mapping(session_directory.parent.parent, session_directory.name)
                return mapping["session"], "running"
            own: dict[str, Any] = {}

            def registered_own(current: object) -> bool:
                """Whether a mapping is this Worker's registered execution.

                The Worker first writes a mapping with only its pid, before the
                native execution exists (runner_worker record_created).
                """
                return (isinstance(current, dict) and current.get("worker_pid") == worker.pid
                        and bool(current.get("execution_id")))

            def observe_own() -> None:
                """Retain this Worker's mapping, then its terminal, before a successor."""
                try:
                    if "mapping" not in own:
                        current = yaml.safe_load((session_directory / "mapping.yml").read_text(encoding="utf-8"))
                        if registered_own(current):
                            own["mapping"] = current
                    if "mapping" in own and "terminal" not in own:
                        terminal = yaml.safe_load(execution.read_text(encoding="utf-8"))
                        current = yaml.safe_load((session_directory / "mapping.yml").read_text(encoding="utf-8"))
                        if registered_own(current):
                            own["mapping"], own["terminal"] = current, terminal
                except (OSError, UnicodeError, yaml.YAMLError):
                    pass

            try:
                while worker.poll() is None:
                    observe_own()
                    if input_delivered is not None and not input_delivered.is_set():
                        try:
                            current_mapping = yaml.safe_load(
                                (session_directory / "mapping.yml").read_text(
                                    encoding="utf-8"
                                )
                            )
                        except (OSError, UnicodeError, yaml.YAMLError):
                            current_mapping = None
                        if (
                            isinstance(current_mapping, dict)
                            and current_mapping.get("worker_pid") == worker.pid
                            and current_mapping.get("execution_id")
                        ):
                            input_delivered.set()
                    try:
                        worker.wait(timeout=0.05)
                    except subprocess.TimeoutExpired:
                        pass
                if input_delivered is not None and not input_delivered.is_set():
                    try:
                        final_mapping = yaml.safe_load(
                            (session_directory / "mapping.yml").read_text(
                                encoding="utf-8"
                            )
                        )
                    except (OSError, UnicodeError, yaml.YAMLError):
                        final_mapping = None
                    if (
                        isinstance(final_mapping, dict)
                        and final_mapping.get("worker_pid") == worker.pid
                    ):
                        input_delivered.set()
                exit_code = worker.returncode
                observe_own()
            except BaseException:
                worker.terminate()
                worker.wait()
                raise
        if exit_code != 0:
            if error.is_file():
                failure = yaml.safe_load(error.read_text())
                raise RunnerError(failure["code"], failure["message"])
            raise OSError("Session worker failed")
        if "terminal" in own:
            mapping, terminal = own["mapping"], own["terminal"]
        else:
            mapping = yaml.safe_load(
                (session_directory / "mapping.yml").read_text(encoding="utf-8")
            )
            terminal = yaml.safe_load(execution.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as failure:
        raise RunnerError("RUNTIME_WORKER_FAILED", "The Runtime Session could not be started.") from failure
    finally:
        if close_notice_fd and notice_fd is not None:
            os.close(notice_fd)
    if (
        not isinstance(mapping, dict)
        or not isinstance(mapping.get("session"), str)
        or not mapping["session"]
        or not isinstance(terminal, dict)
        or terminal.get("outcome") not in {"completed", "interrupted", "runtime-error"}
    ):
        raise RunnerError("RUNTIME_WORKER_FAILED", "The Runtime Session could not be started.")
    if registered is not None:
        registered["execution_id"] = mapping.get("execution_id")
        registered["agent"] = mapping.get("agent")
    return mapping["session"], (
        "budget-stopped" if terminal.get("budget_stopped") else terminal["outcome"]
    )


def _agent_alias(
    project: Any,
    task: Task,
    role: str,
    generation: int = 1,
    taken: set[str] = frozenset(),
) -> str:
    """Return a free Agent alias for one Session of this Team generation.

    The alias names the Task, the whole-Team handover generation counted from
    zero, the configured role and the entity. Word groups inside one component
    use '_'; the entity starts as the role name and takes a numbered successor
    when that name is occupied or in ``taken``, so no existing Session is
    overwritten and members registered together get distinct aliases.
    """
    role_name = configured_role_name(role).replace("-", "_")
    prefix = "{0}-{1}-handover{2}-{3}@".format(
        task.task_id, task.task_name.replace("-", "_"), generation - 1, role_name
    )
    suffix = 1
    while True:
        entity = role_name if suffix == 1 else "{0}_{1}".format(role_name, suffix)
        alias = prefix + entity
        retained = (project.state_directory / "tasks" / (task.task_id + "-" + task.task_name)
                    / "teams" / str(generation) / "traces" / alias)
        if (alias not in taken and not (project.runner_directory / "sessions" / alias).exists()
                and not retained.exists()):
            return alias
        suffix += 1


def _role_report_files(
    task: Task,
    selected_reports: tuple[str, ...],
    role: str,
    generation: int,
    ordinal: int,
    alias: str,
) -> tuple[Path, ...]:
    """Allocate explicit reports or one actual-role report without collisions."""
    from graphtraj.execution.runner_results import assign_session_reports

    directory = Path('.state') / 'teams' / str(generation) / 'rounds' / str(ordinal)
    if task.report_file is not None:
        reports = (task.report_file,)
    else:
        reports = tuple(directory / name for name in selected_reports)
    return assign_session_reports(role, alias, generation, ordinal, reports)


def reopened_without_worktree(project: Any, state: dict, team: dict | None) -> bool:
    """Whether an explicitly reopened Task's active Team lacks its cleaned Worktree.

    Cleanup removes the Task Worktree but keeps its members as standby Agents
    and its Team and result history. Only a reopening by graph revision
    (``task-graph-revised``) prepares that Worktree again; swarm and approved
    recovery share this decision.
    """
    if (team is None or team["status"] != "active" or state["status"] != "reworking"
            or any(record.get("worktree") == str(project.harness_root / state["worktree"])
                   for record in registered_worktrees(project.repository))):
        return False
    from graphtraj.graph.delivery_state import current_result_rework_cause

    cause = current_result_rework_cause(
        read_worldline(project.state_directory, project.harness_root), state, team,
    )
    return cause is not None and cause["event"] == "task-graph-revised"


def prepare_task_worktree(project: Any, task: Any) -> Path:
    """Provision or validate the canonical Task Worktree from current dev.

    The caller holds the execution startup lock. ``task`` needs only
    ``task_id`` and ``task_name``.
    """
    evidence = project.state_directory / "tasks" / (task.task_id + "-" + task.task_name)
    worktree = project.worktree_root / (task.task_id + "-" + task.task_name)
    branch = "agent/" + task.task_id + "-" + task.task_name
    if os.path.lexists(worktree):
        # Another selected root may be preparing this same Team.
        if (
            worktree.is_symlink()
            or not (worktree / ".state").is_symlink()
            or (worktree / ".state").resolve() != evidence
            or not preflight_worktree(project, task, branch, worktree)
        ):
            raise RunnerError("WORKTREE_CONFLICT", "The task Worktree belongs to another launch.")
    else:
        provision_worktree(project, task, branch, worktree)
    _link_worktree(project, worktree, evidence)
    if run_git(worktree, "status", "--porcelain", "--untracked-files=all"):
        raise RunnerError("WORKTREE_CONFLICT", "The unregistered Task Worktree is not clean.")
    return worktree


def _link_worktree(project: Any, worktree: Path, evidence: Path) -> None:
    (worktree / ".scratch").mkdir(exist_ok=True)
    links = {
        ".state": evidence,
        "CONTEXT.md": project.harness_root / "CONTEXT.md",
    }
    # Only documents at <harness>/docs are exposed as the Worktree's docs;
    # otherwise the repository's own docs/ stays the Worker's to change.
    if links_worktree_documents(project.harness_root, project.documents_directory):
        links["docs"] = project.documents_directory
    created_documents = []
    for name, target in links.items():
        link = worktree / name
        if os.path.lexists(link):
            if (name == "docs" and (link.is_dir() or link.is_symlink())) or (
                name == "CONTEXT.md" and (link.is_file() or link.is_symlink())
            ):
                if link.is_symlink():
                    created_documents.append(name)
                continue
            if not link.is_symlink() or link.resolve() != target.resolve():
                raise RunnerError("STATE_LINK_FAILED", "A Task Worktree retained path points elsewhere.")
            continue
        link.symlink_to(os.path.relpath(target, worktree), target_is_directory=target.is_dir())
        if name in {"docs", "CONTEXT.md"}:
            created_documents.append(name)
    ignore_worktree_documents(worktree, created_documents)


def _worker_main() -> None:
    # Unwind the Session worker before releasing the Team worker's capacity.
    def stop(signum: int, frame: Any) -> None:
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, stop)
    retained = Path(sys.argv[1])
    task = read_batch(retained, Path.cwd()).tasks[int(sys.argv[2])]
    launched: dict[str, Any] = {}
    project = None
    try:
        project = discover_project(Path.cwd(), require_clean_integration=False)
        capacity_fd = int(sys.argv[3])
        result = _deliver_task(project, task, retained, capacity_fd, sys.argv[4] or None, launched)
    except (RunnerError, RuntimeAdapterError) as error:
        result = _failed_task(task, RunnerError(error.code, error.message), launched,
                              project.runner_directory if project is not None else None)
        if error.code in {"EXECUTION_BUDGET_STOPPED", "subtree-stopped"}:
            result["launch_status"] = "stopped"
    print(yaml.safe_dump(result, sort_keys=False, allow_unicode=True), end="")


if __name__ == "__main__":
    _worker_main()
