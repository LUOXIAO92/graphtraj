"""Task registration and current Task Graph views."""

from __future__ import annotations

from graphtraj.configuration.project_configuration import runner_directory as project_runner_directory

import copy
import json
import math
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import yaml

from graphtraj import file_lock
from graphtraj.graph import task_protocol as protocol
from graphtraj.graph.task_protocol import validate_definition as _validate_issue
from graphtraj.graph.delivery_worldline import (
    append_project_worldline_event, read_worldline,
)
from graphtraj.configuration.project_roles import (
    ProjectRolesError, configured_role_name, load_project_roles, roles_exist,
)
from graphtraj.execution.execution_budget import (
    read_execution_budget, split_execution_budget_front_matter, unplanned_session_roles,
)
from graphtraj.workspace.git_repository import is_full_commit_oid


_TASK_ID = protocol.TASK_ID
_TASK_NAME = protocol.TASK_NAME
_EVENT_DEFINITION = re.compile(
    r"\d{8}T\d{6}\.\d{6}[+-]\d{4}(?:-[1-9]\d*)?\.md\Z"
)
_STATUSES = frozenset(protocol.STATUSES)
_STATE_CHANGE_FIELDS = frozenset(protocol.STATE_CHANGE_SCHEMA["properties"])
_TRANSITIONS = {
    # Pending and ready both mean not started; dependencies decide readiness.
    "pending": {"ready", "implementing", "blocked", "escalated"},
    "ready": {"pending", "implementing", "blocked", "escalated"},
    "implementing": {"reviewing", "blocked", "escalated"},
    "reviewing": {"reworking", "awaiting-integration", "blocked", "escalated"},
    "reworking": {"implementing", "reviewing", "blocked", "escalated"},
    "awaiting-integration": {"reworking", "integrating", "blocked", "escalated"},
    "integrating": {"integrated", "resolving-integration", "blocked", "escalated"},
    "resolving-integration": {"integrating", "blocked", "escalated"},
    "integrated": set(),
    "blocked": {"pending", "ready", "escalated"},
    "escalated": {"pending", "ready", "blocked"},
}


def definition_name(event_id: str) -> str:
    """Return the Task-relative file name of one definition version.

    Every version, including the initial text, is stored as
    ``definitions/<event_id>.md``, named by the Worldline event that recorded
    it. Event IDs are capture times, so names sort in version order.

    Examples
    --------
    >>> definition_name("20261122T021401.150004+0900")
    'definitions/20261122T021401.150004+0900.md'
    """
    return "definitions/{0}.md".format(event_id)


def _validate_revision(revision: Any) -> None:
    """Validate the shared schema and definition semantics before any write."""
    from graphtraj.interfaces.gateway import _validate

    _validate(revision, protocol.REVISION_SCHEMA, "revision")
    errors = revision_errors(revision, "revision")
    if errors:
        raise ValueError("; ".join(error["reason"] for error in errors))


_EXPORT_TASK_FIELDS = (
    "schema_version",
    "task_id",
    "task_name",
    "parent_id",
    "disposition",
    "replaced_by",
    "retirement_reason",
    "source",
    "title",
    "dependencies",
    "dependency_artifacts",
    "current_definition",
    "body",
)


def _budget_patch_errors(
    definition: dict[str, Any],
    item_path: str,
) -> list[dict[str, str]]:
    """Return stateless validation problems for ``execution_budget_patch``."""
    if "execution_budget_patch" not in definition:
        return []
    errors: list[dict[str, str]] = []
    if "body" in definition:
        errors.append({
            "path":   f"{item_path}.execution_budget_patch",
            "reason": "cannot be combined with body in the same revision item",
        })
    patch = definition["execution_budget_patch"]
    if not isinstance(patch, dict):
        return errors
    additional = patch.get("additional_minutes")
    if (
        isinstance(additional, (int, float))
        and not isinstance(additional, bool)
        and (not math.isfinite(additional) or additional <= 0)
    ):
        errors.append({
            "path":   f"{item_path}.execution_budget_patch.additional_minutes",
            "reason": "must be a finite positive number",
        })
    reason = patch.get("revision_reason")
    if isinstance(reason, str) and not reason.strip():
        errors.append({
            "path":   f"{item_path}.execution_budget_patch.revision_reason",
            "reason": "must be nonempty text",
        })
    return errors


def _apply_execution_budget_patch(
    task_id: str,
    old_body: str,
    patch: dict[str, Any],
) -> str:
    """Increment ``estimated_minutes.total`` and set ``revision_reason`` preserving body text."""
    budget = read_execution_budget(old_body)
    split  = split_execution_budget_front_matter(old_body)
    if budget is None or split is None:
        raise ValueError("Task {0} has no execution_budget to patch".format(task_id))

    _, raw_yaml, markdown_tail = split
    document  = yaml.safe_load(raw_yaml)
    estimated = document["execution_budget"]["estimated_minutes"]
    new_total = estimated["total"] + patch["additional_minutes"]
    if isinstance(new_total, float) and new_total.is_integer():
        new_total = int(new_total)
    estimated["total"]                              = new_total
    document["execution_budget"]["revision_reason"] = patch["revision_reason"]
    return (
        "---\n"
        + yaml.safe_dump(document, sort_keys=False, allow_unicode=True)
        + "---\n"
        + markdown_tail
    )


def revision_errors(revision: Any, path: str) -> list[dict[str, str]]:
    """Return every definition-level problem of a revision as ``{"path", "reason"}``.

    Schema problems are the schema's; this adds the checks the schema cannot
    express, one per list field and one per Task definition, so a caller sees
    them all in one answer (556). Nothing here reads project state.
    """
    if not isinstance(revision, dict):
        return []

    errors = []
    for field, allow_empty in (("caused_by_event_ids", True), ("evidence_refs", False),
                               ("reopen_task_ids", True)):
        if field in revision:
            try:
                _validate_string_list(revision, field, allow_empty=allow_empty)
            except ValueError as error:
                errors.append({"path": f"{path}.{field}", "reason": str(error)})

    identifiers: list[str] = []
    tasks = revision.get("tasks")
    for index, definition in enumerate(tasks if isinstance(tasks, list) else []):
        if not isinstance(definition, dict):
            continue
        item_path = f"{path}.tasks[{index}]"
        task_id   = definition.get("task_id")
        if isinstance(task_id, str):
            identifiers.append(task_id)

        has_current = "current_definition" in definition
        current_def = definition.get("current_definition")
        present     = {key: definition[key] for key in protocol.TASK_PROPERTIES if key in definition}

        if has_current and current_def is None:
            for field in protocol.TASK_PROPERTIES:
                if field not in definition:
                    errors.append({
                        "path":   f"{item_path}.{field}",
                        "reason": "required when current_definition is null (new Task)",
                    })
            if "execution_budget_patch" in definition:
                errors.append({
                    "path":   f"{item_path}.execution_budget_patch",
                    "reason": "cannot be used when registering a new Task (current_definition is null)",
                })
            errors += protocol.definition_errors(present, item_path, partial=False)
        elif has_current and isinstance(current_def, str):
            if not current_def.strip():
                errors.append({
                    "path":   f"{item_path}.current_definition",
                    "reason": "must be nonempty text or null",
                })
            errors += protocol.definition_errors(present, item_path, partial=True)
            errors += _budget_patch_errors(definition, item_path)
        else:
            # Missing or wrong-type current_definition is reported by the schema;
            # still report semantic errors on present Task fields together (556).
            partial = not (set(protocol.TASK_PROPERTIES) <= set(definition))
            errors += protocol.definition_errors(present, item_path, partial=partial)
            errors += _budget_patch_errors(definition, item_path)

    if len(identifiers) != len(set(identifiers)):
        errors.append({"path": f"{path}.tasks", "reason": "Task revision repeats a Task"})
    return errors


def _validate_string_list(
    document: dict[str, Any], field: str, *, allow_empty: bool
) -> None:
    value = document[field]
    if (
        not isinstance(value, list)
        or (not allow_empty and not value)
        or any(not isinstance(item, str) or not item for item in value)
        or len(value) != len(set(value))
    ):
        raise ValueError("Task revision has invalid {0}".format(field))


def _validate_state_change(change: Any) -> None:
    if not isinstance(change, dict) or set(change) != _STATE_CHANGE_FIELDS:
        raise ValueError("Task state change is invalid")
    _validate_string_list(change, "caused_by_event_ids", allow_empty=True)
    _validate_string_list(change, "evidence_refs", allow_empty=False)
    if (
        not isinstance(change["task_id"], str)
        or _TASK_ID.fullmatch(change["task_id"]) is None
        or change["status"] not in _STATUSES
        or (change["active_team_ordinal"] is not None and (
            isinstance(change["active_team_ordinal"], bool)
            or not isinstance(change["active_team_ordinal"], int)
            or change["active_team_ordinal"] < 1
        ))
        or any(
            value is not None and (not isinstance(value, str) or not value)
            for value in (change["worktree"], change["branch"])
        )
        or (
            change["current_candidate"] is not None
            and not is_full_commit_oid(change["current_candidate"])
        )
    ):
        raise ValueError("Task state change is invalid")


def _list_errors(
    document: dict[str, Any],
    fields: tuple[tuple[str, bool], ...],
    path: str,
) -> list[dict[str, str]]:
    """Return one error per present field that is not a list of unique nonempty strings."""
    errors = []
    for field, allow_empty in fields:
        if field in document:
            try:
                _validate_string_list(document, field, allow_empty=allow_empty)
            except ValueError:
                errors.append({"path": f"{path}.{field}", "reason": "must be a list of unique nonempty strings"
                               + ("" if allow_empty else " with at least one item")})
    return errors


def state_change_errors(change: Any, path: str) -> list[dict[str, str]]:
    """Return every invalid field of one Task state change as ``{"path", "reason"}`` (556).

    Missing fields and wrong types are the schema's; nothing here reads state.
    """
    if not isinstance(change, dict):
        return []

    errors = _list_errors(change, (("caused_by_event_ids", True), ("evidence_refs", False)), path)
    if "task_id" in change and (not isinstance(change["task_id"], str)
                                or _TASK_ID.fullmatch(change["task_id"]) is None):
        errors.append({"path": f"{path}.task_id", "reason": "must be a Task ID"})
    ordinal = change.get("active_team_ordinal")
    if ordinal is not None and (isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 1):
        errors.append({"path": f"{path}.active_team_ordinal", "reason": "must be a positive integer or null"})
    for field in ("worktree", "branch"):
        value = change.get(field)
        if value is not None and (not isinstance(value, str) or not value):
            errors.append({"path": f"{path}.{field}", "reason": "must be nonempty text or null"})
    candidate = change.get("current_candidate")
    if candidate is not None and not is_full_commit_oid(candidate):
        errors.append({"path": f"{path}.current_candidate", "reason": "must be a full commit or null"})
    return errors


def completion_errors(request: Any, path: str) -> list[dict[str, str]]:
    """Return every invalid field of a task_complete request (556); reads no state."""
    if not isinstance(request, dict):
        return []

    errors = _list_errors(request, (("evidence_refs", False), ("caused_by_event_ids", True)), path)
    if isinstance(request.get("reason"), str) and not request["reason"].strip():
        errors.append({"path": f"{path}.reason", "reason": "must be the task's own nonempty acceptance reason"})
    return errors


def register_task(state: Path, harness_root: Path, issue: dict[str, Any]) -> Path:
    """Validate an accepted definition and return its durable Task directory.

    Invalid definitions or graph changes raise ValueError before registration.
    The snapshot, current state and causal Worldline event are committed together.
    """
    registered = register_tasks(state, harness_root, [issue])
    return Path(registered[0]["task_directory"])


def register_tasks(
    state: Path,
    harness_root: Path,
    issues: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate and atomically register one or more accepted Task definitions.

    All definitions in ``issues`` are validated together as one proposed graph
    update (including batch-internal ``parent_id`` and ``dependencies``
    references, local Summary hierarchy constraints, causal input connectivity
    and cross-stage convergence) under a single exclusive ``tasks`` lock. Any
    write failure rolls back every created Task directory, Worldline event and
    index update before re-raising.

    Parameters
    ----------
    state : Path
        Project state directory containing ``tasks/`` and ``worldline/``.
    harness_root : Path
        Harness Project Root used to resolve configuration and evidence paths.
    issues : list of dict
        Non-empty ordered list of accepted v2 Task definitions.

    Returns
    -------
    list of dict
        One ``{"task_id", "task_directory", "has_execution_budget"}`` mapping
        per registered Task, in the caller's input order.

    Raises
    ------
    ValueError
        If the batch is empty, repeats a ``task_id``, collides with existing
        state, or violates any schema, budget, hierarchy or convergence rule.
    """
    if not isinstance(issues, list) or not issues:
        raise ValueError("Task registration batch must be a non-empty list")

    entries: list[tuple[dict[str, Any], Path, dict[str, Any], str, bool]] = []
    seen_ids: set[str] = set()
    tasks = state / "tasks"
    for issue in issues:
        _validate_issue(issue)
        artifact_errors = protocol.dependency_artifact_errors(issue)
        if artifact_errors:
            raise ValueError("; ".join("{0} {1}".format(*error) for error in artifact_errors))
        task_id = issue["task_id"]
        if task_id in seen_ids:
            raise ValueError("Task {0} is repeated in the registration batch".format(task_id))
        seen_ids.add(task_id)
        _require_planned_roles(harness_root, issue["body"])
        directory = tasks / "{0}-{1}".format(task_id, issue["task_name"])
        # The initial definition is named by its registration event, assigned
        # when the event is appended; this placeholder only passes graph checks.
        state_record = {
            **issue,
            "current_definition":  None,
            "active":              issue["disposition"] == "active",
            "status":              "pending",
            "active_team_ordinal": None,
            "worktree":            None,
            "branch":              None,
            "current_candidate":   None,
        }
        snapshot   = protocol.render_definition(issue)
        has_budget = read_execution_budget(issue["body"]) is not None
        entries.append((issue, directory, state_record, snapshot, has_budget))

    exempt = _exempt_tasks(harness_root)
    if tasks.is_dir():
        for issue, directory, _, _, _ in entries:
            task_id = issue["task_id"]
            if directory.exists() or any(tasks.glob("{0}-*".format(task_id))):
                raise ValueError("Task {0} is already registered".format(task_id))

    tasks.mkdir(parents=True, exist_ok=True)
    lock = _lock(tasks, exclusive=True)
    try:
        for issue, directory, _, _, _ in entries:
            task_id = issue["task_id"]
            if directory.exists() or any(tasks.glob("{0}-*".format(task_id))):
                raise ValueError("Task {0} is already registered".format(task_id))

        current   = _load_states(tasks)
        before    = {key: record for key, (_, record) in current.items()}
        proposed  = dict(before)
        batch_ids = set(seen_ids)
        for issue, _, state_record, _, _ in entries:
            proposed[issue["task_id"]] = state_record

        _validate_graph(proposed)
        _require_reopened_ancestors(proposed, before)
        _require_local_summary_hierarchy(before, proposed, batch_ids, exempt)
        _require_causal_inputs(before, proposed, batch_ids, exempt)
        _require_cross_stage_convergence(before, proposed, batch_ids, exempt)

        ordered         = _registration_order(entries)
        worldline_dir   = state / "worldline"
        original_shards = (
            {path: path.stat().st_size for path in worldline_dir.glob("*.jsonl")}
            if worldline_dir.is_dir() else {}
        )
        index_path      = state / "task-index.json"
        original_index  = index_path.read_bytes() if index_path.is_file() else None
        created_dirs: list[Path] = []
        try:
            for issue, directory, state_record, snapshot, _ in ordered:
                def mutation(
                    recorded: dict[str, Any],
                    target_dir: Path = directory,
                    target_snapshot: str = snapshot,
                    target_record: dict[str, Any] = state_record,
                ):
                    target_record["current_definition"] = definition_name(recorded["event_id"])
                    try:
                        _create_task_directory(target_dir, target_snapshot, target_record)
                    except Exception:
                        _remove_task_directory(target_dir)
                        raise
                    snapshot_path = target_dir / target_record["current_definition"]
                    recorded["evidence_refs"] = [snapshot_path.relative_to(harness_root).as_posix()]
                    return lambda: _remove_task_directory(target_dir)

                append_project_worldline_event(
                    state,
                    harness_root,
                    {
                        "event":               "task-registered",
                        "caused_by_event_ids": [],
                        "evidence_refs":       [],
                        "task_id":             issue["task_id"],
                        "dependencies":        issue["dependencies"],
                    },
                    mutation,
                )
                created_dirs.append(directory)
        except Exception:
            for directory in reversed(created_dirs):
                _remove_task_directory(directory)
            _rollback_worldline_batch(worldline_dir, original_shards, index_path, original_index)
            raise
    finally:
        _unlock(lock)

    return [
        {
            "task_id":              issue["task_id"],
            "task_directory":       str(directory),
            "has_execution_budget": has_budget,
        }
        for issue, directory, _, _, has_budget in entries
    ]


def _registration_order(
    entries: list[tuple[dict[str, Any], Path, dict[str, Any], str, bool]],
) -> list[tuple[dict[str, Any], Path, dict[str, Any], str, bool]]:
    """Order batch entries so batch-internal parents and dependencies write first.

    Preserves the caller's input order whenever entries are already ordered or
    independent.
    """
    if len(entries) <= 1:
        return list(entries)

    by_id      = {entry[0]["task_id"]: entry for entry in entries}
    input_rank = {entry[0]["task_id"]: index for index, entry in enumerate(entries)}
    prereqs: dict[str, set[str]] = {task_id: set() for task_id in by_id}
    dependents: dict[str, list[str]] = {task_id: [] for task_id in by_id}
    for issue, _, _, _, _ in entries:
        task_id = issue["task_id"]
        refs = list(issue["dependencies"]) + list(issue["replaced_by"])
        if issue.get("parent_id") is not None:
            refs.append(issue["parent_id"])
        for ref in refs:
            if ref in by_id and ref != task_id and ref not in prereqs[task_id]:
                prereqs[task_id].add(ref)
                dependents[ref].append(task_id)

    indegree = {task_id: len(items) for task_id, items in prereqs.items()}
    ready    = sorted((task_id for task_id, count in indegree.items() if count == 0),
                      key=input_rank.__getitem__)
    ordered: list[str] = []
    while ready:
        current = ready.pop(0)
        ordered.append(current)
        for child in dependents[current]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
                ready.sort(key=input_rank.__getitem__)

    # Append any remaining entries in input order if parent/replacement edges cross.
    if len(ordered) < len(entries):
        placed = set(ordered)
        ordered.extend(entry[0]["task_id"] for entry in entries if entry[0]["task_id"] not in placed)
    return [by_id[task_id] for task_id in ordered]


def _rollback_worldline_batch(
    worldline_dir: Path,
    original_shards: dict[Path, int],
    index_path: Path,
    original_index: bytes | None,
) -> None:
    """Restore Worldline shards and cached index after a mid-batch failure."""
    def restore_index() -> None:
        if original_index is None:
            if index_path.exists():
                index_path.unlink()
        else:
            _restore(index_path, original_index)

    if worldline_dir.is_dir():
        lock_descriptor = os.open(
            str(worldline_dir / ".lock"), os.O_RDWR | os.O_CREAT, 0o600
        )
        try:
            file_lock.flock(lock_descriptor, file_lock.LOCK_EX)
            for shard in list(worldline_dir.glob("*.jsonl")):
                if shard not in original_shards:
                    if shard.exists():
                        shard.unlink()
                else:
                    original_size = original_shards[shard]
                    if shard.exists() and shard.stat().st_size != original_size:
                        os.truncate(shard, original_size)
            restore_index()
        finally:
            file_lock.flock(lock_descriptor, file_lock.LOCK_UN)
            os.close(lock_descriptor)
    else:
        restore_index()


def revise_tasks(
    state: Path, harness_root: Path, revision: dict[str, Any]
) -> dict[str, Any]:
    """Validate and commit a product-preserving revision with its causal event."""

    _validate_revision(revision)
    exempt = _exempt_tasks(harness_root)
    tasks  = state / "tasks"
    if not tasks.is_dir():
        raise ValueError("no Tasks are registered")
    lock = _lock(tasks, exclusive=True)
    try:
        current     = _load_states(tasks)
        raw_revised = {item["task_id"]: item for item in revision["tasks"]}
        revised: dict[str, dict[str, Any]] = {}
        proposed = {
            task_id: dict(record) for task_id, (_, record) in current.items()
        }
        meaningful = False
        for task_id, item in raw_revised.items():
            if task_id in current:
                directory, old = current[task_id]
                if item["current_definition"] != old["current_definition"]:
                    raise ValueError("Task current_definition changed; inspect the current definition")

                definition = {
                    key: (copy.deepcopy(item[key]) if key in item else copy.deepcopy(old[key]))
                    for key in protocol.TASK_PROPERTIES
                }
                definition["current_definition"] = item["current_definition"]

                if "dependencies" in item:
                    new_deps = list(item["dependencies"])
                    retained = {
                        key: old["dependency_artifacts"][key]
                        for key in new_deps
                        if key in old["dependency_artifacts"]
                    }
                    if "dependency_artifacts" in item:
                        definition["dependency_artifacts"] = {**retained, **item["dependency_artifacts"]}
                    else:
                        definition["dependency_artifacts"] = retained

                if "execution_budget_patch" in item:
                    if "body" in item:
                        raise ValueError("execution_budget_patch cannot be combined with body")
                    definition["body"] = _apply_execution_budget_patch(
                        task_id, old["body"], item["execution_budget_patch"]
                    )

                complete_definition = {key: definition[key] for key in protocol.TASK_PROPERTIES}
                _validate_issue(complete_definition)
                artifact_errors = protocol.dependency_artifact_errors(complete_definition)
                if artifact_errors:
                    raise ValueError("; ".join("{0} {1}".format(*error) for error in artifact_errors))

                if old["task_name"] != definition["task_name"]:
                    raise ValueError("a stable Task identity cannot change")
                old_snapshot    = (directory / old["current_definition"]).read_text(encoding="utf-8")
                previous_budget = read_execution_budget(old_snapshot)
                revised_budget  = read_execution_budget(definition["body"])
                if previous_budget is not None and revised_budget is None:
                    raise ValueError("a Task execution budget cannot be removed")
                if (
                    (
                        previous_budget is None
                        or previous_budget.definition != revised_budget.definition
                    )
                    and revised_budget is not None
                    and revised_budget.revision_reason is None
                ):
                    raise ValueError(
                        "a revised execution budget requires its reason: set "
                        "execution_budget.revision_reason in the revised body front matter"
                    )
                if previous_budget != revised_budget:
                    _require_planned_roles(harness_root, definition["body"])
                meaningful = meaningful or (old_snapshot != _render_definition(definition))
                record = dict(old)
                record.update(
                    active=definition["disposition"] == "active",
                    replaced_by=definition["replaced_by"],
                    dependencies=definition["dependencies"],
                )
            else:
                if item["current_definition"] is not None:
                    raise ValueError(
                        "Unknown Task {0} cannot specify a non-null current_definition".format(task_id)
                    )
                definition          = dict(item)
                complete_definition = {key: definition[key] for key in protocol.TASK_PROPERTIES}
                _validate_issue(complete_definition)
                artifact_errors = protocol.dependency_artifact_errors(complete_definition)
                if artifact_errors:
                    raise ValueError("; ".join("{0} {1}".format(*error) for error in artifact_errors))
                meaningful = True
                _require_planned_roles(harness_root, definition["body"])
                directory = tasks / "{0}-{1}".format(
                    task_id, definition["task_name"]
                )
                if directory.exists() or any(tasks.glob("{0}-*".format(task_id))):
                    raise ValueError("Task identity collides with existing state")
                record = {
                    "task_id": task_id,
                    "task_name": definition["task_name"],
                    # Named by the revision event when it is appended.
                    "current_definition": None,
                    "active": definition["disposition"] == "active",
                    "replaced_by": definition["replaced_by"],
                    "dependencies": definition["dependencies"],
                    "status": "pending",
                    "active_team_ordinal": None,
                    "worktree": None,
                    "branch": None,
                    "current_candidate": None,
                }
            record.update({key: definition[key] for key in protocol.TASK_PROPERTIES})
            revised[task_id]  = definition
            proposed[task_id] = record
        reopened = revision.get("reopen_task_ids", [])
        for task_id in reopened:
            if task_id not in revised or task_id not in current:
                raise ValueError("Reopening requires an explicit revision of each existing Task")
            record = proposed[task_id]
            if record["status"] != "integrated":
                raise ValueError("Only an integrated Task can be reopened by graph revision")
            if record["active_team_ordinal"] is not None:
                from graphtraj.execution.runner_status import caller_alias, require_task_authority
                from graphtraj.graph.delivery_worldline import read_worldline

                runner = project_runner_directory(harness_root)
                if caller_alias(runner) is not None:
                    submissions = [event for event in read_worldline(state, harness_root)
                                   if event["event"] == "result-submitted"
                                   and event.get("task_id") == task_id
                                   and event.get("candidate") == record["current_candidate"]]
                    if not submissions:
                        raise ValueError("Reopening file delivery requires its actual accepting parent")
                    require_task_authority(state, runner, task_id, submissions[-1]["alias"], "accept")
            record["status"] = "reworking" if record["active_team_ordinal"] is not None else "pending"
            meaningful = True
        if not meaningful:
            raise ValueError("Task revision does not introduce a new durable fact")
        _validate_graph(proposed)
        before = {key: record for key, (_, record) in current.items()}
        corrections = revision.get("completed_input_corrections", {})
        _validate_completed_input_corrections(proposed, before, revised, corrections)
        _require_reopened_ancestors(proposed, before, set(corrections))
        _require_local_summary_hierarchy(before, proposed, set(revised), exempt)
        _require_causal_inputs(before, proposed, set(revised), exempt)
        _require_cross_stage_convergence(before, proposed, set(revised), exempt)
        if revision.get("dry_run", False):
            from graphtraj.graph.delivery_worldline import _validate_evidence, _validate_causes, read_worldline

            _validate_evidence(harness_root, revision["evidence_refs"])
            _validate_causes(revision, read_worldline(state, harness_root))
            return {"dry_run": True, "affected_task_ids": list(revised),
                    "reopened_task_ids": reopened,
                    "current_definitions": {key: current[key][1]["current_definition"] if key in current else None
                                            for key in revised}}

        event = {
            "event": "task-graph-revised",
            "caused_by_event_ids": revision["caused_by_event_ids"],
            "evidence_refs": revision["evidence_refs"],
            "affected_task_ids": list(revised),
            "product_preserving": True,
            "reopened_task_ids": reopened,
            "completed_input_corrections": corrections,
            "reopened_results": {
                key: {"team_ordinal": current[key][1]["active_team_ordinal"],
                      "candidate": current[key][1]["current_candidate"]}
                for key in reopened
            },
        }

        def mutation(recorded: dict[str, Any]):
            changed: list[tuple[Path, bytes | None, Path]] = []
            definition_refs: dict[str, str] = {}
            try:
                for task_id, definition in revised.items():
                    if task_id in current:
                        directory, old = current[task_id]
                        definition_path = directory / definition_name(
                            recorded["event_id"]
                        )
                        definition_path.parent.mkdir(exist_ok=True)
                        state_path = directory / "task.yml"
                        changed.append(
                            (state_path, state_path.read_bytes(), definition_path)
                        )
                        definition_path.write_text(
                            _render_definition(definition), encoding="utf-8"
                        )
                        definition_path.chmod(0o444)
                        proposed[task_id]["current_definition"] = (
                            definition_path.relative_to(directory).as_posix()
                        )
                        _write_yaml(state_path, proposed[task_id])
                    else:
                        directory = tasks / "{0}-{1}".format(
                            task_id, definition["task_name"]
                        )
                        proposed[task_id]["current_definition"] = definition_name(
                            recorded["event_id"]
                        )
                        definition_path = (
                            directory / proposed[task_id]["current_definition"]
                        )
                        state_path = directory / "task.yml"
                        _create_task_directory(
                            directory, _render_definition(definition), proposed[task_id]
                        )
                        changed.append((state_path, None, definition_path))
                    definition_refs[task_id] = definition_path.relative_to(
                        harness_root
                    ).as_posix()
                recorded["definition_refs"] = definition_refs
                recorded["evidence_refs"] = list(
                    dict.fromkeys(
                        (*recorded["evidence_refs"], *definition_refs.values())
                    )
                )
            except Exception:
                _rollback_revision(changed)
                raise
            return lambda: _rollback_revision(changed)

        return append_project_worldline_event(
            state, harness_root, event, mutation
        )
    finally:
        _unlock(lock)


def _validate_export_path(harness_root: Path, output_path: str | Path) -> Path:
    """Resolve ``output_path`` inside ``harness_root`` and outside ``.graphtraj``."""
    if not isinstance(output_path, (str, Path)) or not str(output_path).strip():
        raise ValueError("export_file must be a non-empty workspace path")

    root      = harness_root.resolve()
    raw       = Path(output_path)
    candidate = raw if raw.is_absolute() else root / raw
    if candidate.is_symlink():
        raise ValueError("export_file cannot target a symbolic link")

    resolved = candidate.resolve()
    if not resolved.is_relative_to(root) or resolved == root:
        raise ValueError("export_file must resolve to a file inside the project workspace")
    if ".graphtraj" in resolved.relative_to(root).parts:
        raise ValueError("export_file must lie outside GraphTraj private state (.graphtraj)")
    if resolved.is_symlink():
        raise ValueError("export_file cannot target a symbolic link")
    if resolved.is_dir():
        raise ValueError("export_file cannot target a directory")
    return resolved


def export_revision_document(
    state: Path,
    harness_root: Path,
    task_ids: list[str],
    output_path: str | Path,
) -> Path:
    """Export one clean ``task_revise``-compatible JSON document to ``output_path``.

    Only ``REVISION_SCHEMA`` Task definition fields are written (excluding
    read-only execution fields such as ``status`` or ``worktree``), so the file
    can be edited locally and passed directly as ``task_revise`` input.

    Parameters
    ----------
    state : Path
        Project state directory containing ``tasks/`` and ``worldline/``.
    harness_root : Path
        Harness Project Root defining the allowed workspace boundary.
    task_ids : list of str
        Non-empty list of registered Task IDs to export (deduplicated in order).
    output_path : str or Path
        Target JSON file path inside ``harness_root`` and outside ``.graphtraj``.

    Returns
    -------
    Path
        The resolved written JSON file path.
    """
    from graphtraj.graph.task_index import read_index, task_directory

    ordered_ids = list(dict.fromkeys(task_ids))
    if not ordered_ids:
        raise ValueError("export_revision_document requires at least one task_id")

    resolved_output = _validate_export_path(harness_root, output_path)
    root            = harness_root.resolve()
    index           = read_index(state)
    records         = index["tasks"]
    for tid in ordered_ids:
        if tid not in records:
            raise ValueError("Task {0} is not registered".format(tid))

    exported_tasks: list[dict[str, Any]] = []
    evidence_refs:  list[str]            = []
    for tid in ordered_ids:
        directory = task_directory(state, index, tid)
        _, record = _load_state(directory / "task.yml")
        exported_tasks.append({field: record[field] for field in _EXPORT_TASK_FIELDS})
        definition_path = (directory / record["current_definition"]).resolve()
        evidence_ref    = definition_path.relative_to(root).as_posix()
        if evidence_ref not in evidence_refs:
            evidence_refs.append(evidence_ref)

    target_set      = set(ordered_ids)
    latest_event_id = next(
        (
            event["event_id"]
            for event in reversed(read_worldline(state))
            if event.get("task_id") in target_set
            or bool(target_set.intersection(event.get("affected_task_ids", ())))
        ),
        None,
    )
    document = {
        "product_preserving":  True,
        "caused_by_event_ids": [latest_event_id] if latest_event_id is not None else [],
        "evidence_refs":       evidence_refs,
        "reopen_task_ids":     [],
        "tasks":               exported_tasks,
    }
    resolved_output.parent.mkdir(parents=True, exist_ok=True)
    resolved_output.write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return resolved_output


def read_graph(
    state: Path,
    view: str = "current",
    task_id: str | None = None,
    details: list[str] | tuple[str, ...] = (),
    harness_root: Path | None = None,
    export_file: str | Path | None = None,
) -> dict[str, Any]:
    """Project the light Task Graph from its current index.

    Parameters
    ----------
    state : Path
        Project state directory.
    view : {"current", "full"}
        ``full`` returns every Task. ``current`` expands unfinished work in the
        scope plus its necessary inputs and their summaries; other Tasks fold
        into their nearest visible ancestor. Unfinished top-level Tasks stay
        full entries. A finished (completed, cancelled or superseded)
        top-level Task that the expanded work reaches is a coarse node with
        only ``task_id``, ``title``, ``status``, ``outcome`` and
        ``dependency_artifacts``, unless it is
        the scope; every other finished top-level Task is counted only in
        ``history``.
    task_id : str or None
        Scope of the ``current`` view: this Task and its descendants. None
        uses the whole project.
    details : list of str
        Tasks whose full definitions and execution facts are read from disk.
    harness_root : Path or None
        Harness Project Root required when ``export_file`` is supplied.
    export_file : str or Path or None
        Optional workspace path outside ``.graphtraj`` to write a clean
        ``task_revise``-compatible JSON document for ``details`` or
        ``[task_id]``.

    Returns
    -------
    dict
        ``tasks`` with readiness, progress, delivery and ``outcome``; the
        ``current`` view adds ``edges`` between visible endpoints (a
        dependency edge names the deliverables it carries in ``artifact``), each full
        entry's ``folded`` outcome counts and ``history``: the number and
        outcomes of the finished top-level Tasks it leaves out. When
        ``export_file`` is supplied, ``exported_file`` gives its written path.
    """
    from graphtraj.graph.task_index import read_index, task_directory

    if view not in {"current", "full"}:
        raise ValueError("Task graph view must be current or full")

    export_ids: list[str] = []
    if export_file is not None:
        if harness_root is None:
            raise ValueError("export_file requires harness_root")
        export_ids = list(details) if details else ([task_id] if task_id is not None else [])
        if not export_ids:
            raise ValueError(
                "export_file requires task_id or non-empty details naming the Task(s) to export"
            )

    index   = read_index(state)
    records = index["tasks"]
    for key in [*([task_id] if task_id is not None else []), *details]:
        if key not in records:
            raise ValueError("Task {0} is not registered".format(key))

    delivery = _delivery_facts(index["deliveries"], records)
    children: dict[str, list[str]] = {key: [] for key in records}
    for key in sorted(records, key=int):
        if records[key]["parent_id"] is not None:
            children[records[key]["parent_id"]].append(key)
    visible, coarse = (set(records), set()) if view == "full" else _visible(records, children, task_id)

    rendered = []
    for key in sorted(visible, key=int):
        if key in coarse:
            rendered.append({"task_id": key, "title": records[key]["title"],
                             "status": records[key]["status"], "outcome": _outcome(records[key]),
                             "dependency_artifacts": records[key]["dependency_artifacts"]})
            continue
        record = {field: value for field, value in records[key].items() if field != "stamp"}
        record.update(
            children=children[key],
            progress={
                "total":     len(children[key]),
                "completed": sum(_result_complete(records, child) for child in children[key]),
            },
            delivery=delivery[key],
            # Dispatch follows this derived flag, not the stored pending/ready.
            ready=record["active"] and record["status"] in {"pending", "ready"}
            and all(_result_complete(records, item) for item in record["dependencies"]),
            outcome=_outcome(record),
        )
        rendered.append(record)
    graph = {"schema_version": 2, "revision": index["revision"], "view": view, "tasks": rendered}

    if view == "current":
        _fold(graph, records, delivery, visible, coarse)
        graph["scope"] = task_id
        history: dict[str, int] = {}
        for key, record in records.items():
            if record["parent_id"] is None and key not in visible:
                history[_outcome(record)] = history.get(_outcome(record), 0) + 1
        graph["history"] = {
            "tasks": sum(history.values()), "outcomes": history,
            "hint": "Finished top-level Tasks unrelated to the shown work; "
                    "view full or task_id lists them.",
        }
    if details:
        graph["details"] = {
            key: _load_state(task_directory(state, index, key) / "task.yml")[1]
            for key in details
        }
    if export_file is not None:
        exported_path = export_revision_document(state, harness_root, export_ids, export_file)
        graph["exported_file"] = str(exported_path)
    return graph


def _outcome(record: dict[str, Any]) -> str:
    """Name a Task's result without presenting retired or halted work as done."""
    if record["disposition"] != "active":
        return record["disposition"]
    return "completed" if record["status"] == "integrated" else record["status"]


def _visible(
    records: dict[str, dict[str, Any]],
    children: dict[str, list[str]],
    scope: str | None,
) -> tuple[set[str], set[str]]:
    """Select the Tasks the current view lists and those it lists coarsely.

    Unfinished work means an active Task that is not integrated, so blocked or
    escalated Tasks stay open while an adopted completed Task does not. Every
    other Task is finished, including a retired one whatever its status.
    """
    def unfinished(key: str) -> bool:
        return records[key]["active"] and records[key]["status"] != "integrated"

    region = [scope] if scope is not None else list(records)
    if scope is not None:
        for key in region:
            region.extend(children[key])
    shown = {key for key in region if unfinished(key)} | ({scope} if scope else set())

    # Necessary inputs: every dependency stays visible; unfinished inputs and
    # replacement chains are followed to the work they still wait for.
    pending = list(shown)
    while pending:
        key = pending.pop()
        for other in (*records[key]["dependencies"], *records[key]["replaced_by"]):
            if other not in shown:
                shown.add(other)
                if unfinished(other) or records[other]["replaced_by"]:
                    pending.append(other)

    # Summaries give context to what is shown.
    for key in list(shown):
        parent = records[key]["parent_id"]
        while parent is not None and parent not in shown:
            shown.add(parent)
            parent = records[parent]["parent_id"]

    # Unfinished top-level Tasks stay listed; finished ones only when reached.
    roots  = {key for key, record in records.items() if record["parent_id"] is None}
    coarse = {key for key in shown & roots if not unfinished(key) and key != scope}
    return shown | {key for key in roots if unfinished(key)}, coarse


def _fold(
    graph: dict[str, Any],
    records: dict[str, dict[str, Any]],
    delivery: dict[str, list[dict]],
    visible: set[str],
    coarse: set[str],
) -> None:
    """Project hidden Tasks and relationships onto visible ancestors.

    Each relationship keeps its direction and kind between the nearest
    visible ancestors of its real endpoints; relationships inside one folded
    summary disappear, as do those with an endpoint counted only in
    ``history``. Only full entries carry ``folded`` counts. Native
    relationships are not changed.

    A dependency edge carries ``artifact``: the recorded deliverables of the
    real dependencies it shows, ordered by source and target ID, without
    duplicates and joined by ``" · "``; None when none is recorded.
    """
    def shown(key: str | None) -> str | None:
        while key is not None and key not in visible:
            key = records[key]["parent_id"]
        return key

    relations = []
    for key, record in records.items():
        relations += [(item, key, "dependency") for item in record["dependencies"]]
        relations += [(key, item, "replacement") for item in record["replaced_by"]]
        relations += [
            (key, fact["task_id"], "acceptance") for fact in delivery[key]
            if fact["event"] == "task-completed" and fact["task_id"] != key
        ]

    # Each visible edge collects the artifacts of the real relations it shows.
    edges: dict[tuple[str, str, str], list[str]] = {}
    for source, target, kind in sorted(relations, key=lambda edge: (int(edge[0]), int(edge[1]))):
        if None in (shown(source), shown(target)) or shown(source) == shown(target):
            continue
        artifacts = edges.setdefault((shown(source), shown(target), kind), [])
        artifact  = records[target]["dependency_artifacts"].get(source) if kind == "dependency" else None
        if artifact and artifact not in artifacts:
            artifacts.append(artifact)
    graph["edges"] = [
        {"source": source, "target": target, "kind": kind,
         **({"artifact": " · ".join(artifacts) or None} if kind == "dependency" else {})}
        for (source, target, kind), artifacts
        in sorted(edges.items(), key=lambda edge: (int(edge[0][0]), int(edge[0][1]), edge[0][2]))
    ]

    folded: dict[str, dict[str, int]] = {}
    for key in records.keys() - visible:
        if shown(key) is None or shown(key) in coarse:
            continue
        counts = folded.setdefault(shown(key), {})
        outcome = _outcome(records[key])
        counts[outcome] = counts.get(outcome, 0) + 1
    for task in graph["tasks"]:
        if task["task_id"] not in coarse:
            task["folded"] = folded.get(task["task_id"], {})


def _delivery_facts(
    latest: dict[str, dict], records: dict[str, dict[str, Any]]
) -> dict[str, list[dict]]:
    """Project actual integration and summary acceptance from indexed events.

    Membership alone does not establish receipt. Summary completion records
    identify the exact checked results; reopened or withdrawn tasks cannot
    inherit a current completion claim from their old events.
    """
    result: dict[str, list[dict]] = {key: [] for key in records}
    for key, event in latest.items():
        record = records.get(key)
        if not record or not record["active"] or record["status"] != "integrated":
            continue
        if event.get("candidate") != record["current_candidate"]:
            continue
        fact = {field: event.get(field) for field in (
            "event_id", "event", "task_id", "candidate", "dev_commit", "reason", "evidence_refs",
        )}
        result[key].append({**fact, "accepted_definition": event.get("current_definition")})
        if event["event"] == "task-completed":
            for child, definition in (event.get("checked_definitions") or {}).items():
                child_record = records.get(child)
                if child_record and child_record["active"] and child_record["status"] == "integrated":
                    result[child].append({**fact, "accepted_definition": definition})
    return result


def update_task_state(
    state: Path, harness_root: Path, change: dict[str, Any]
) -> dict[str, Any]:
    """Validate an evidence-backed state transition and return its causal event.

    Integration states require integrate_task; invalid transitions raise
    ValueError without changing the Task or its Worldline.
    """
    _validate_state_change(change)
    tasks = state / "tasks"
    if not tasks.is_dir():
        raise ValueError("no Tasks are registered")
    lock = _lock(tasks, exclusive=True)
    try:
        current = _load_states(tasks)
        task_id = change["task_id"]
        if task_id not in current:
            raise ValueError("Task {0} is not registered".format(task_id))
        directory, record = current[task_id]
        if not record["active"]:
            raise ValueError("an inactive Task cannot change delivery state")
        old_status = record["status"]
        if change["status"] in {"integrating", "integrated"}:
            raise ValueError("Integration state requires Main's task integrate command")
        if old_status == "awaiting-integration" and change["status"] == "reworking":
            raise ValueError("Returning an accepted result requires its parent's result decision")
        if change["status"] not in _TRANSITIONS[old_status]:
            raise ValueError(
                "Task transition from {0} to {1} is invalid".format(
                    old_status, change["status"]
                )
            )
        if any(
            record[field] is not None and change[field] is None
            for field in ("active_team_ordinal", "worktree", "branch", "current_candidate")
        ):
            raise ValueError("Execution associations cannot be cleared by a generic state update")
        updated = dict(record)
        for field in (
            "status",
            "active_team_ordinal",
            "worktree",
            "branch",
            "current_candidate",
        ):
            updated[field] = change[field]
        event = {
            "event": "task-state-changed",
            "caused_by_event_ids": change["caused_by_event_ids"],
            "evidence_refs": change["evidence_refs"],
            "task_id": task_id,
            "from_status": old_status,
            "to_status": change["status"],
            "active_team_ordinal": change["active_team_ordinal"],
            "worktree": change["worktree"],
            "branch": change["branch"],
            "current_candidate": change["current_candidate"],
        }
        state_path = directory / "task.yml"

        def mutation(_: dict[str, Any]):
            previous = state_path.read_bytes()
            try:
                _write_yaml(state_path, updated)
            except Exception:
                _restore(state_path, previous)
                raise
            return lambda: _restore(state_path, previous)

        return append_project_worldline_event(
            state, harness_root, event, mutation
        )
    finally:
        _unlock(lock)


def complete_task(state: Path, harness_root: Path, request: dict[str, Any]) -> dict[str, Any]:
    """Accept a task without file delivery, preserving its own completion evidence.

    The existing top-level caller authority applies when there is no Team or
    submitted result to delegate acceptance. Actual file results must use the
    submission, acceptance and integration workflow.
    """
    from graphtraj.interfaces.gateway import _validate
    from graphtraj.execution.runner_status import caller_alias

    _validate(request, protocol.COMPLETE_SCHEMA, "completion")
    _validate_string_list(request, "evidence_refs", allow_empty=False)
    _validate_string_list(request, "caused_by_event_ids", allow_empty=True)
    if not request["reason"].strip():
        raise ValueError("Completion requires the task's own acceptance reason")
    if caller_alias(project_runner_directory(harness_root)) is not None:
        raise ValueError("Completion without a Team requires the owning top-level caller")
    exempt = _exempt_tasks(harness_root)
    tasks = state / "tasks"
    if not tasks.is_dir():
        raise ValueError("no Tasks are registered")
    lock = _lock(tasks, exclusive=True)
    try:
        current = _load_states(tasks)
        records = {key: record for key, (_, record) in current.items()}
        _validate_graph(records)
        task_id = request["task_id"]
        if task_id not in records:
            raise ValueError("Completion names an unknown Task")
        directory, record = current[task_id]
        if not record["active"]:
            raise ValueError("Completion requires an active task")
        if record["current_definition"] != request["current_definition"]:
            raise ValueError("Completion current_definition is stale")
        if record["status"] not in {"pending", "ready", "blocked", "escalated"}:
            raise ValueError("Task is already completed or has delivery in progress")
        if any(record[field] is not None for field in (
            "active_team_ordinal", "worktree", "branch", "current_candidate",
        )) or (directory / "teams").exists():
            raise ValueError("File delivery requires result submission, acceptance and integration")
        if any(not _result_complete(records, dependency) for dependency in record["dependencies"]):
            raise ValueError("Completion requires all dependency results")
        children = [key for key, child in records.items() if child.get("parent_id") == task_id]
        unfinished, cancelled, checked = _required_results(records, children)
        if unfinished:
            raise ValueError(f"Required child results are not complete: {sorted(unfinished)}")
        if set(request["cancelled_scope"]) != cancelled or any(
            not reason.strip() for reason in request["cancelled_scope"].values()
        ):
            raise ValueError("Completion must explicitly confirm every cancelled child's withdrawn scope")
        _require_summary_convergence(records, task_id, exempt)
        updated = {**record, "status": "integrated"}
        event = {
            "event": "task-completed", "task_id": task_id,
            "from_status": record["status"], "to_status": "integrated",
            "reason": request["reason"], "cancelled_scope": request["cancelled_scope"],
            "current_definition": record["current_definition"],
            "checked_definitions": {key: records[key]["current_definition"] for key in checked},
            "caused_by_event_ids": request["caused_by_event_ids"],
            "evidence_refs": request["evidence_refs"],
        }
        path = directory / "task.yml"
        previous = path.read_bytes()

        def mutation(_: dict[str, Any]):
            """Commit completion with the existing Worldline rollback contract."""
            try:
                _write_yaml(path, updated)
            except Exception:
                _restore(path, previous)
                raise
            return lambda: _restore(path, previous)

        return append_project_worldline_event(state, harness_root, event, mutation)
    finally:
        _unlock(lock)


def _require_planned_roles(harness_root: Path, body: str) -> None:
    """Refuse planned_sessions roles that a valid roles.yml does not configure.

    Without a roles.yml, or with one that does not load, nothing is checked:
    dispatch reports that configuration separately.
    """
    budget = read_execution_budget(body)
    if budget is None or not roles_exist(harness_root):
        return
    try:
        names = configured_role_names(harness_root)
    except ProjectRolesError:
        return
    unknown = unplanned_session_roles(budget, names)
    if unknown:
        raise ValueError(
            "execution_budget.planned_sessions names roles that roles.yml does not "
            "configure: {0}; configured roles: {1}".format(
                ", ".join(unknown), ", ".join(sorted(names)) or "none",
            )
        )


def configured_role_names(harness_root: Path) -> frozenset[str]:
    """Return the role names a valid roles.yml configures.

    Raises ProjectRolesError when roles.yml is missing or invalid.
    """
    roles = load_project_roles(harness_root)
    references = {*roles.presets, *roles.roots, *roles.children}
    for children in roles.children.values():
        references.update(children)
    return frozenset(configured_role_name(reference) for reference in references)


def _render_definition(definition: dict[str, Any]) -> str:
    """Render the immutable Task definition."""
    return protocol.render_definition(definition)


def _load_states(tasks: Path) -> dict[str, tuple[Path, dict[str, Any]]]:
    """Merge each execution record with its single current immutable definition."""
    states: dict[str, tuple[Path, dict[str, Any]]] = {}
    for path in tasks.glob("*/task.yml"):
        task_id, record = _load_state(path)
        if task_id in states:
            raise ValueError("Task state is invalid")
        states[task_id] = (path.parent, record)
    # Hidden entries (for example a Runtime's ``.claude`` write marker) are
    # foreign to the Task layout, never a Task or a corruption of one.
    directories = {path for path in tasks.iterdir() if path.is_dir() and not path.name.startswith(".")}
    if directories != {directory for directory, _ in states.values()}:
        raise ValueError("Task state is invalid")
    return states


class UnknownTask(KeyError, ValueError):
    """The named Task is not registered.

    It is a ValueError like any other refused Task state, and a KeyError so a
    caller that looked the Task up in ``_load_states`` keeps its handling.
    """

    def __str__(self) -> str:
        """Return a single message as written, without KeyError's quoting."""
        if len(self.args) == 1 and isinstance(self.args[0], str):
            return self.args[0]
        return super().__str__()


def _load_task_state(tasks: Path, task_id: str) -> tuple[Path, dict[str, Any]]:
    """Load and fully validate one Task without reading any other Task.

    An unrelated Task directory that is missing, partly written or corrupt
    cannot refuse this Task; the full views still expose such damage.
    Raises UnknownTask when no visible directory names the Task, and
    ValueError when its state is ambiguous or invalid.
    """
    if not isinstance(task_id, str) or _TASK_ID.fullmatch(task_id) is None:
        raise UnknownTask("Task {0!r} is not registered".format(task_id))
    directories = [
        path for path in tasks.glob("{0}-*".format(task_id))
        if path.is_dir() and not path.name.startswith(".")
    ]
    if not directories:
        raise UnknownTask("Task {0} is not registered".format(task_id))
    path = directories[0] / "task.yml"
    if len(directories) != 1 or not path.is_file():
        raise ValueError("Task state is invalid")
    loaded, record = _load_state(path)
    if loaded != task_id:
        raise ValueError("Task state is invalid")
    return directories[0], record


def _load_state(path: Path) -> tuple[str, dict[str, Any]]:
    """Merge one execution record with its single current immutable definition."""
    record = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or set(record) != protocol.EXECUTION_FIELDS:
        raise ValueError("Task state is invalid")
    task_id = record["task_id"]
    if os.path.lexists(path.parent / "task.md"):
        raise ValueError(
            "Task {0} keeps a definition in the retired unversioned task.md; "
            "run `graphtraj migrate-task-definitions` first".format(task_id)
        )
    definition = (
        Path(record["current_definition"])
        if isinstance(record["current_definition"], str)
        else None
    )
    valid_definition = (
        definition is not None
        and definition.parent == Path("definitions")
        and _EVENT_DEFINITION.fullmatch(definition.name) is not None
    )
    definition_path = path.parent / definition if definition is not None else path
    if valid_definition and definition_path.is_file() and not definition_path.is_symlink():
        definition_record = protocol.read_definition(definition_path.read_text(encoding="utf-8"))
        _validate_issue(definition_record)
        if any(definition_record[key] != record[key] for key in ("task_id", "task_name", "schema_version")):
            raise ValueError("Task definition identity differs from execution state")
        record.update(definition_record, active=definition_record["disposition"] == "active")
    if (
        not isinstance(task_id, str)
        or _TASK_ID.fullmatch(task_id) is None
        or not isinstance(record["task_name"], str)
        or _TASK_NAME.fullmatch(record["task_name"]) is None
        or path.parent.name != "{0}-{1}".format(task_id, record["task_name"])
        or not valid_definition
        or definition_path.is_symlink()
        or not definition_path.is_file()
        or not isinstance(record["active"], bool)
        or not isinstance(record["replaced_by"], list)
        or not isinstance(record["dependencies"], list)
        or any(not isinstance(item, str) for item in record["replaced_by"])
        or any(not isinstance(item, str) for item in record["dependencies"])
        or not isinstance(record["status"], str)
        or record["status"] not in _STATUSES
        or (record["active_team_ordinal"] is not None and (
            isinstance(record["active_team_ordinal"], bool)
            or not isinstance(record["active_team_ordinal"], int)
            or record["active_team_ordinal"] < 1
        ))
        or any(
            value is not None and (not isinstance(value, str) or not value)
            for value in (record["worktree"], record["branch"])
        )
        or (
            record["current_candidate"] is not None
            and not is_full_commit_oid(record["current_candidate"])
        )
    ):
        raise ValueError("Task state is invalid")
    return task_id, record


def _validate_graph(records: dict[str, dict[str, Any]]) -> None:
    """Reject dangling edges and cycles, including combined result waits."""
    parents = {key: [record["parent_id"]] if record.get("parent_id") is not None else []
               for key, record in records.items()}
    dependencies = {key: record["dependencies"] for key, record in records.items()}
    replacements = {key: record["replaced_by"] for key, record in records.items()}
    for edges in (parents, dependencies, replacements):
        for key, targets in edges.items():
            if len(targets) != len(set(targets)) or any(target not in records or target == key for target in targets):
                raise ValueError("Task graph contains a dangling or self relationship")
        _validate_dag(edges)
    waits = {key: list(dependencies[key]) + list(replacements[key]) for key in records}
    for child, parent_ids in parents.items():
        for parent in parent_ids:
            waits[parent].append(child)
    _validate_dag(waits)
    for record in records.values():
        if record["active"] and record["replaced_by"]:
            raise ValueError("An active Task cannot have replacements")


def _validate_dag(edges: dict[str, list[str]]) -> None:
    """Check a directed graph using indegrees, without recursion depth limits."""
    degrees = dict.fromkeys(edges, 0)
    for targets in edges.values():
        for target in targets:
            degrees[target] += 1
    ready = [key for key, degree in degrees.items() if not degree]
    count = 0
    while ready:
        key = ready.pop()
        count += 1
        for target in edges[key]:
            degrees[target] -= 1
            if not degrees[target]:
                ready.append(target)
    if count != len(edges):
        raise ValueError("Task relationships and combined waits must form a DAG")


def _required_results(
    records: dict[str, dict[str, Any]], task_ids: list[str]
) -> tuple[set[str], set[str], set[str]]:
    """Resolve replacement chains into unfinished, cancelled and checked tasks."""
    pending = list(task_ids)
    checked, unfinished, cancelled = set(), set(), set()
    while pending:
        key = pending.pop()
        if key in checked:
            continue
        checked.add(key)
        record = records[key]
        if record["replaced_by"]:
            pending.extend(record["replaced_by"])
        elif record.get("disposition") == "cancelled":
            cancelled.add(key)
        elif not record["active"] or record["status"] != "integrated":
            unfinished.add(key)
    return unfinished, cancelled, checked


def _result_complete(records: dict[str, dict[str, Any]], task_id: str) -> bool:
    """Cancellation does not deliver a result, even at the end of a replacement."""
    unfinished, cancelled, _ = _required_results(records, [task_id])
    return not unfinished and not cancelled


def _validate_completed_input_corrections(
    records: dict[str, dict[str, Any]],
    before: dict[str, dict[str, Any]],
    revised: dict[str, dict[str, Any]],
    corrections: dict[str, str],
) -> None:
    """Check the narrow historical-input correction declared by the task owner.

    The existing revision authority, evidence and immutable definitions retain
    the semantic decision. Only additive, already-completed inputs qualify;
    this declaration cannot change lifecycle, ownership or execution budgets.
    """
    for key, reason in corrections.items():
        if key not in revised or key not in before or not reason.strip():
            raise ValueError("A completed input correction needs an existing revised task and its reason")
        old, record = before[key], records[key]
        added = set(record["dependencies"]) - set(old["dependencies"])
        if (
            old["status"] != "integrated" or record["status"] != "integrated"
            or not old["active"] or not record["active"]
            or not added or not set(old["dependencies"]) <= set(record["dependencies"])
            or any(old.get(field) != record.get(field)
                   for field in protocol.TASK_PROPERTIES
                   if field not in {"body", "dependencies", "dependency_artifacts"})
            or read_execution_budget(old["body"]) != read_execution_budget(record["body"])
            or any(dependency not in before or not _result_complete(before, dependency)
                   or not _result_complete(records, dependency) for dependency in added)
        ):
            raise ValueError("Completed input correction may only add already-completed inputs to unchanged accepted scope")


def _exempt_tasks(harness_root: Path) -> frozenset[str]:
    """Return the project's configured exempt Tasks; no configuration exempts none."""
    from graphtraj.configuration.project_configuration import (
        configuration_exists, load_project_configuration,
    )

    if not configuration_exists(harness_root):
        return frozenset()
    return load_project_configuration(harness_root).exempt_tasks


_BUDGETED_SUMMARY_CONTAINER = (
    "Summary Task {0} has children and must not carry an execution_budget; "
    "omit execution_budget on the Summary parent and place budgets on "
    "executable child Tasks"
)
_LOCAL_SUMMARY_GUIDANCE = (
    "Multi-task work must be grouped under a local Summary Task (parent_id): "
    "register a Summary Task (without execution_budget) first and set parent_id "
    "on its child Tasks so the stage maintains a local summary DAG."
)


def _has_execution_budget(record: dict[str, Any]) -> bool:
    """Return whether a Task record carries an execution budget in its body."""
    return read_execution_budget(record["body"]) is not None


def _children_map(records: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Map every Task ID to its sorted list of direct child Task IDs."""
    children: dict[str, list[str]] = {key: [] for key in records}
    for key in sorted(records, key=int):
        parent = records[key].get("parent_id")
        if parent is not None and parent in children:
            children[parent].append(key)
    return children


def _subtree(children_map: dict[str, list[str]], root_id: str) -> set[str]:
    """Return ``root_id`` and all of its recursive descendants."""
    seen, pending = {root_id}, list(children_map.get(root_id, ()))
    while pending:
        node = pending.pop()
        if node not in seen:
            seen.add(node)
            pending.extend(children_map.get(node, ()))
    return seen


def _unconsumed_active_children(
    records: dict[str, dict[str, Any]],
    children_map: dict[str, list[str]],
    summary_id: str,
) -> list[str]:
    """Return active direct children of ``summary_id`` not consumed inside its subtree."""
    active_children = [
        child for child in children_map.get(summary_id, ())
        if records[child]["disposition"] == "active"
    ]
    if not active_children:
        return []

    summary_descendants = _subtree(children_map, summary_id) - {summary_id}
    unconsumed: list[str] = []
    for child in active_children:
        child_subtree = _subtree(children_map, child)
        targets       = _terminal_targets(records, children_map, child)
        consumed      = any(
            records[other]["disposition"] != "cancelled"
            and bool(targets.intersection(records[other]["dependencies"]))
            for other in summary_descendants - child_subtree
        )
        if not consumed:
            unconsumed.append(child)
    return sorted(unconsumed, key=int)


def _terminal_targets(
    records: dict[str, dict[str, Any]],
    children_map: dict[str, list[str]],
    node_id: str,
) -> set[str]:
    """Return ``node_id`` and its unconsumed active terminal descendants."""
    targets = {node_id}
    for child in _unconsumed_active_children(records, children_map, node_id):
        targets |= _terminal_targets(records, children_map, child)
    return targets


def _terminal_sinks(
    records: dict[str, dict[str, Any]],
    children_map: dict[str, list[str]],
    node_id: str,
) -> list[str]:
    """Return the deepest unconsumed active terminal deliverables of ``node_id``."""
    unconsumed = _unconsumed_active_children(records, children_map, node_id)
    if not unconsumed:
        return [node_id]
    sinks: list[str] = []
    for child in unconsumed:
        sinks.extend(_terminal_sinks(records, children_map, child))
    return sorted(dict.fromkeys(sinks), key=int)


def _format_frontier(
    records: dict[str, dict[str, Any]],
    children_map: dict[str, list[str]],
    unit_id: str,
) -> str:
    """Format a completed top-level frontier unit and its active terminal sink."""
    sinks = _terminal_sinks(records, children_map, unit_id)
    if sinks == [unit_id]:
        return unit_id
    return "{0} (active terminal sink: {1})".format(unit_id, ", ".join(sinks))


def _require_local_summary_hierarchy(
    before: dict[str, dict[str, Any]],
    records: dict[str, dict[str, Any]],
    touched: set[str],
    exempt: frozenset[str],
) -> None:
    """Enforce local Summary container rules on registrations and revisions.

    Summary parents with children must not carry an ``execution_budget``.
    Outside ``exempt``, at most one unfinished standalone top-level budgeted
    executable Task may exist at any moment, and a touched top-level budgeted
    executable Task cannot depend directly on another unfinished top-level Task.
    """
    children_now    = _children_map(records)
    children_before = _children_map(before)

    # 1. Refuse attaching a child to a budgeted parent or budgeting a parent with children.
    for child in sorted(touched, key=int):
        parent = records[child].get("parent_id")
        attached = parent is not None and (
            child not in before or before[child].get("parent_id") != parent
        )
        if attached and _has_execution_budget(records[parent]):
            raise ValueError(_BUDGETED_SUMMARY_CONTAINER.format(parent))

    for parent in sorted(touched, key=int):
        if not children_now[parent] or not _has_execution_budget(records[parent]):
            continue
        # Retiring an untouched legacy budgeted container remains allowed.
        legacy_retiring = (
            parent in before
            and _has_execution_budget(before[parent])
            and bool(children_before.get(parent))
            and not records[parent]["active"]
        )
        if not legacy_retiring:
            raise ValueError(_BUDGETED_SUMMARY_CONTAINER.format(parent))

    # 2. Enforce at most one unfinished standalone top-level budgeted executable Task.
    def unfinished_top_budgeted(key: str) -> bool:
        record = records[key]
        return (
            key not in exempt
            and record.get("parent_id") is None
            and record["disposition"] == "active"
            and record["status"] != "integrated"
            and _has_execution_budget(record)
        )

    touched_top_budgeted = [key for key in sorted(touched - exempt, key=int) if unfinished_top_budgeted(key)]
    if not touched_top_budgeted:
        return

    all_top_budgeted = [key for key in sorted(set(records) - exempt, key=int) if unfinished_top_budgeted(key)]
    if len(all_top_budgeted) > 1:
        raise ValueError(_LOCAL_SUMMARY_GUIDANCE)

    for key in touched_top_budgeted:
        for dependency in records[key]["dependencies"]:
            dep_record = records[dependency]
            if (
                dependency not in exempt
                and dep_record.get("parent_id") is None
                and dep_record["disposition"] == "active"
                and dep_record["status"] != "integrated"
            ):
                raise ValueError(_LOCAL_SUMMARY_GUIDANCE)


def _require_summary_convergence(
    records: dict[str, dict[str, Any]],
    task_id: str,
    exempt: frozenset[str],
) -> None:
    """Require a non-exempt Summary Task's active children to converge before completion."""
    if task_id in exempt:
        return
    children_map = _children_map(records)
    if not children_map.get(task_id):
        return
    unconsumed = _unconsumed_active_children(records, children_map, task_id)
    if len(unconsumed) > 1:
        raise ValueError(
            "Summary Task {0} cannot complete with multiple unconsumed active terminal "
            "children ({1}): active parallel branches must converge into a single "
            "terminal synthesis, verification or acceptance Task (or withdrawn branches "
            "must be cancelled).".format(task_id, ", ".join(unconsumed))
        )


def _top_unit(records: dict[str, dict[str, Any]], task_id: str) -> str:
    """Return the top-level ancestor (``parent_id is None``) of ``task_id``."""
    current = task_id
    parent  = records[current].get("parent_id")
    while parent is not None:
        current = parent
        parent  = records[current].get("parent_id")
    return current


def _externally_consumed_units(
    records: dict[str, dict[str, Any]],
    unit_of: dict[str, str],
) -> set[str]:
    """Return every top-level unit consumed by a non-cancelled Task in another unit."""
    consumed: set[str] = set()
    for key, record in records.items():
        if record["disposition"] == "cancelled":
            continue
        consumer_unit = unit_of[key]
        for dependency in record["dependencies"]:
            dep_unit = unit_of[dependency]
            if dep_unit != consumer_unit:
                consumed.add(dep_unit)
    return consumed


def _reachable_nodes(adjacency: dict[str, set[str]], start: str) -> set[str]:
    """Return all nodes strictly reachable from ``start`` along directed edges."""
    seen: set[str] = set()
    pending = list(adjacency.get(start, ()))
    while pending:
        node = pending.pop()
        if node != start and node not in seen:
            seen.add(node)
            pending.extend(adjacency.get(node, ()))
    return seen


def _require_cross_stage_convergence(
    before: dict[str, dict[str, Any]],
    records: dict[str, dict[str, Any]],
    touched: set[str],
    exempt: frozenset[str],
) -> None:
    """Prevent new top-level stages from bypassing or stranding completed frontiers.

    Only newly introduced active non-exempt top-level units (``parent_id is None``
    and not in ``before``) are checked, so open exploration inside a Summary and
    pre-existing historical orphan leaves remain unaffected.
    """
    if not before:
        return

    new_top_units = [
        key for key in sorted(touched - set(before) - exempt, key=int)
        if records[key].get("parent_id") is None and records[key]["disposition"] == "active"
    ]
    if not new_top_units:
        return

    before_unit     = {key: _top_unit(before, key) for key in before}
    before_children = _children_map(before)
    before_members: dict[str, set[str]] = {}
    for key, unit in before_unit.items():
        before_members.setdefault(unit, set()).add(key)

    completed_before = {
        unit for unit, members in before_members.items()
        if unit not in exempt
        and before[unit]["disposition"] == "active"
        and before[unit]["status"] == "integrated"
        and all(
            before[member]["status"] == "integrated"
            for member in members
            if before[member]["disposition"] == "active"
        )
    }
    if not completed_before:
        return

    records_unit        = {key: _top_unit(records, key) for key in records}
    consumed_before     = _externally_consumed_units(before, before_unit)
    consumed_records    = _externally_consumed_units(records, records_unit)
    unconsumed_proposed = completed_before - consumed_records
    if not unconsumed_proposed:
        return

    unit_forward: dict[str, set[str]]     = {}
    unit_dep_parents: dict[str, set[str]] = {}
    for key, record in before.items():
        dst_unit = before_unit[key]
        if record["disposition"] != "cancelled":
            for dependency in record["dependencies"]:
                src_unit = before_unit[dependency]
                if src_unit != dst_unit:
                    unit_forward.setdefault(src_unit, set()).add(dst_unit)
                    unit_dep_parents.setdefault(dst_unit, set()).add(src_unit)
        for replacement in record["replaced_by"]:
            if before[replacement]["disposition"] != "cancelled":
                rep_unit = before_unit[replacement]
                if rep_unit != dst_unit:
                    unit_forward.setdefault(dst_unit, set()).add(rep_unit)

    unconsumed_both = unconsumed_proposed - consumed_before
    for new_unit in new_top_units:
        new_members = [
            key for key in sorted(records, key=int)
            if records_unit[key] == new_unit and records[key]["disposition"] != "cancelled"
        ]
        consumed_completed_by_new: set[str] = set()
        for member in new_members:
            for dependency in records[member]["dependencies"]:
                if dependency not in before:
                    continue
                dep_unit = before_unit[dependency]
                if dep_unit in completed_before:
                    consumed_completed_by_new.add(dep_unit)
                reachable = _reachable_nodes(unit_forward, dep_unit)
                bypassed  = sorted(reachable & unconsumed_proposed, key=int)
                if bypassed:
                    frontier = _format_frontier(before, before_children, bypassed[0])
                    raise ValueError(
                        "Task {0} branches from {1} behind completed unconsumed frontier "
                        "{2}; connect new stage work from the current frontier deliverable "
                        "instead of leaving completed work unconsumed.".format(
                            member, dependency, frontier
                        )
                    )

        if not unconsumed_both or not consumed_completed_by_new:
            continue

        for frontier_one in sorted(consumed_completed_by_new, key=int):
            direct_upstream = {
                unit for unit in unit_dep_parents.get(frontier_one, set())
                if unit not in exempt
            }
            if not direct_upstream:
                continue
            cutoff       = max(int(unit) for unit in direct_upstream)
            f1_ancestors = {
                unit for unit in _reachable_nodes(unit_dep_parents, frontier_one)
                if unit not in exempt
            }
            for frontier_two in sorted(unconsumed_both - {frontier_one}, key=int):
                f2_ancestors = {
                    unit for unit in _reachable_nodes(unit_dep_parents, frontier_two)
                    if unit not in exempt
                }
                common = f1_ancestors & f2_ancestors
                if any(int(ancestor) >= cutoff for ancestor in common):
                    frontier_label = _format_frontier(before, before_children, frontier_two)
                    raise ValueError(
                        "Task {0} advances from completed frontier {1} while leaving "
                        "parallel completed frontier {2} unconsumed; consume all completed "
                        "parallel frontier deliverables before starting the next stage.".format(
                            new_unit, frontier_one, frontier_label
                        )
                    )


def _require_causal_inputs(
    before: dict[str, dict[str, Any]],
    records: dict[str, dict[str, Any]],
    touched: set[str],
    exempt: frozenset[str],
) -> None:
    """Require every added or revised Task to consume results and stay connected.

    Edges carry results, so a Task without ``dependencies`` would make its
    result from nothing. Each touched Task outside ``exempt`` therefore needs
    upstream ``dependencies`` unless it is a genesis entry: every other
    non-exempt Task is one of its ``parent_id`` ancestors or lies downstream
    of it (children, dependents and replacements, followed transitively).
    A direct replacement of a sourceless genesis entry, or of such a
    replacement, shares that allowance.

    Treating ``dependencies``, ``parent_id`` and ``replaced_by`` as undirected
    edges, each touched non-exempt Task must also reach a non-exempt Task of
    ``before`` other than itself, and non-exempt Tasks of ``before`` that were
    connected stay connected. Exempt Tasks keep their edges but may stand alone.

    Parameters
    ----------
    before : dict
        Task records before the change.
    records : dict
        Complete proposed Task records, already free of dangling edges and cycles.
    touched : set of str
        Tasks added or explicitly revised by the change.
    exempt : frozenset of str
        Tasks from the project configuration's ``task_graph.exempt_tasks``.

    Raises
    ------
    ValueError
        Naming the offending Task or Tasks and the missing input or connection.
    """
    advice = ("; a standing independent Task must be declared in the project "
              "config.yml task_graph.exempt_tasks")

    # Downstream edges point from a result to the Tasks that build on it.
    downstream: dict[str, list[str]] = {key: [] for key in records}
    for key, record in records.items():
        for item in record["dependencies"]:
            downstream[item].append(key)
        downstream[key] += record["replaced_by"]
        if record.get("parent_id") is not None:
            downstream[record["parent_id"]].append(key)

    def genesis(key: str) -> bool:
        """Return whether a sourceless Task may stand at the start of the graph."""
        if any(key in record["replaced_by"] and not record["dependencies"] and genesis(other)
               for other, record in records.items()):
            return True
        ancestors, parent = set(), records[key].get("parent_id")
        while parent is not None:
            ancestors.add(parent)
            parent = records[parent].get("parent_id")
        seen, pending = {key}, [key]
        while pending:
            for other in downstream[pending.pop()]:
                if other not in seen:
                    seen.add(other)
                    pending.append(other)
        return set(records) - exempt - ancestors <= seen

    checked   = sorted(touched - exempt, key=int)
    offenders = [key for key in checked if not records[key]["dependencies"] and not genesis(key)]
    # Two sourceless Tasks deny each other the start; name those this change made sourceless.
    offenders = [key for key in offenders
                 if key not in before or before[key]["dependencies"]] or offenders
    if offenders:
        raise ValueError(
            ("Task {0} has" if len(offenders) == 1 else "Tasks {0} have").format(", ".join(offenders))
            + " no upstream dependencies: a Task added or revised in a non-empty "
            "project must list the Tasks whose results it consumes" + advice
        )

    parts, previous = _components(records), _components(before)
    for key in checked:
        anchors = set(before) - exempt - {key}
        if anchors and parts[key] not in {parts[other] for other in anchors}:
            raise ValueError(f"Task {key} is not connected to the existing Task Graph" + advice)

    # A change may join separate parts of the graph but never split one.
    first: dict[int, str] = {}
    for key in sorted(set(before) - exempt, key=int):
        other = first.setdefault(previous[key], key)
        if parts[key] != parts[other]:
            raise ValueError(
                f"Task {key} would be disconnected from Task {other} and the "
                "existing Task Graph" + advice
            )


def _components(records: dict[str, dict[str, Any]]) -> dict[str, int]:
    """Label each Task with its weakly connected part of the Task Graph.

    ``dependencies``, ``parent_id`` and ``replaced_by`` count as undirected
    edges; two Tasks share a label exactly when such edges join them.
    """
    neighbours: dict[str, set[str]] = {key: set() for key in records}
    for key, record in records.items():
        parent = record.get("parent_id")
        for other in (*record["dependencies"], *record["replaced_by"],
                      *((parent,) if parent is not None else ())):
            neighbours[key].add(other)
            neighbours[other].add(key)

    labels: dict[str, int] = {}
    for label, start in enumerate(records):
        if start in labels:
            continue
        labels[start], pending = label, [start]
        while pending:
            for other in neighbours[pending.pop()]:
                if other not in labels:
                    labels[other] = label
                    pending.append(other)
    return labels


def _require_reopened_ancestors(
    records: dict[str, dict[str, Any]],
    before: dict[str, dict[str, Any]],
    completed_input_corrections: set[str] | frozenset[str] = frozenset(),
) -> None:
    """Require explicit reopening when necessary scope or its results change."""
    for child, record in records.items():
        old = before.get(child, {})
        changed_scope = bool(old) and any(
            old.get(field) != record.get(field)
            for field in ("body", "dependencies", "disposition", "replaced_by", "retirement_reason")
        )
        if (record["status"] == "integrated" and record["active"] and changed_scope
                and child not in completed_input_corrections):
            raise ValueError(f"Explicitly reopen completed task {child} when revising its required scope")
        # ponytail: scan replacement chains per revision; index reverse edges if project size warrants it.
        unfinished, cancelled, _ = _required_results(records, [child])
        if not unfinished:
            if not cancelled:
                continue
            previous_cancelled = _required_results(before, [child])[1] if old else set()
            unchanged_withdrawal = (
                cancelled == previous_cancelled and not changed_scope
                and old.get("parent_id") == record.get("parent_id")
                and all(all(records[key].get(field) == before[key].get(field)
                            for field in ("body", "retirement_reason")) for key in cancelled)
            )
            if unchanged_withdrawal:
                continue
        parent = record.get("parent_id")
        while parent is not None:
            if records[parent]["status"] == "integrated":
                raise ValueError(f"Explicitly reopen completed ancestor {parent} in the same revision")
            parent = records[parent].get("parent_id")


def _write_yaml(path: Path, value: dict[str, Any]) -> None:
    """Write execution facts without duplicating a v2 immutable definition."""
    temporary = path.with_name(".{0}.tmp".format(path.name))
    stored = protocol.execution_record(value) if path.name == "task.yml" else value
    temporary.write_text(yaml.safe_dump(stored, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(temporary, path)


def _restore(path: Path, contents: bytes) -> None:
    temporary = path.with_name(".{0}.rollback".format(path.name))
    temporary.write_bytes(contents)
    os.replace(temporary, path)


def _rollback_revision(changed: list[tuple[Path, bytes | None, Path]]) -> None:
    for state_path, contents, definition_path in reversed(changed):
        if contents is None:
            _remove_task_directory(state_path.parent)
            continue
        _restore(state_path, contents)
        if definition_path.exists():
            definition_path.chmod(0o644)
            definition_path.unlink()


def _create_task_directory(
    directory: Path, definition: str, state_record: dict[str, Any]
) -> None:
    """Build a new Task directory aside and move it into place complete.

    Readers that do not take the Task lock therefore never see a Task
    directory without its task.yml. The staging directory is hidden and holds
    the Task one level down, so no Task view counts it as a Task.
    """
    staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=directory.parent))
    try:
        built = staging / directory.name
        built.mkdir()
        snapshot = built / state_record["current_definition"]
        snapshot.parent.mkdir()
        snapshot.write_text(definition, encoding="utf-8")
        snapshot.chmod(0o444)
        _write_yaml(built / "task.yml", state_record)
        if directory.exists():
            raise ValueError("Task directory {0} already exists".format(directory.name))
        os.rename(built, directory)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _remove_task_directory(directory: Path) -> None:
    if directory.exists():
        for snapshot in directory.glob("definitions/*.md"):
            snapshot.chmod(0o644)
        shutil.rmtree(directory)


def _lock(tasks: Path, *, exclusive: bool) -> int:
    descriptor = os.open(str(tasks / ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    file_lock.flock(descriptor, file_lock.LOCK_EX if exclusive else file_lock.LOCK_SH)
    return descriptor


def _unlock(descriptor: int) -> None:
    file_lock.flock(descriptor, file_lock.LOCK_UN)
    os.close(descriptor)
