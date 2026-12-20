"""Shared Task definition schemas and versioned storage projections."""

from __future__ import annotations

import re
from typing import Any

import yaml

from graphtraj.execution.execution_budget import (
    ExecutionBudgetError, read_execution_budget, split_execution_budget_front_matter,
)

TASK_ID = re.compile(r"[1-9]\d*\Z")
TASK_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
STATUSES = [
    "pending", "ready", "implementing", "reviewing", "reworking",
    "awaiting-integration", "integrating", "resolving-integration", "integrated",
    "blocked", "escalated",
]

TASK_PROPERTIES = {
    "task_id": {"type": "string"},
    "task_name": {"type": "string"},
    "source": {"type": "string"},
    "title": {"type": "string"},
    "body": {"type": "string"},
    "dependencies": {"type": "array", "items": {"type": "string"}},
    "dependency_artifacts": {
        "type": "object", "additionalProperties": {"type": "string"},
        "description": "Each dependency Task ID mapped to the concrete deliverable this Task "
                       "consumes from it: a file or module, function or protocol interface, "
                       "release package or tag, standalone report or environment state, in "
                       "one line of 4-80 characters. Keys equal dependencies; {} without "
                       "dependencies.",
    },
    "schema_version": {"const": 2},
    "parent_id": {"type": ["string", "null"]},
    "disposition": {"enum": ["active", "superseded", "cancelled"]},
    "replaced_by": {"type": "array", "items": {"type": "string"}},
    "retirement_reason": {"type": ["string", "null"]},
}
EXECUTION_FIELDS = {
    "task_id", "task_name", "current_definition", "status",
    "active_team_ordinal", "worktree", "branch", "current_candidate", "schema_version",
}


def object_schema(properties: dict, required: set | None = None) -> dict:
    """Describe a closed object with the supplied required properties."""
    return {"type": "object", "properties": properties,
            "required": sorted(properties if required is None else required),
            "additionalProperties": False}


_BODY_DESCRIPTION = (
    "Complete Task body. A Task that Agents will execute starts with YAML front matter "
    "(--- ... ---) holding exactly difficulty, difficulty_reason (free text, no fixed "
    "scale) and execution_budget with estimated_minutes.total, planned_sessions (role: "
    "count, roles configured in roles.yml), correction_rounds, estimation_note and "
    "on_exceed; swarm refuses to dispatch Agents onto a Task without it. A Task the user "
    "completes without dispatched Agents may omit it. Any other front matter is refused. "
    "See manuals/task-breakdown/guide.md and "
    "manuals/task-delivery/references/command-inputs.md."
)


_REVISION_BODY_DESCRIPTION = (
    _BODY_DESCRIPTION + " Adding or changing a budget also sets "
    "execution_budget.revision_reason; a budget cannot be removed."
)

EXECUTION_BUDGET_PATCH_SCHEMA = object_schema({
    "additional_minutes": {
        "type":        "number",
        "description": "Positive increment in minutes to add to execution_budget.estimated_minutes.total.",
    },
    "revision_reason": {
        "type":        "string",
        "description": "Concrete reason recorded in execution_budget.revision_reason.",
    },
}, {"additional_minutes", "revision_reason"})

REVISION_TASK_SCHEMA = object_schema({
    **TASK_PROPERTIES,
    "body": {
        "type":        "string",
        "description": _REVISION_BODY_DESCRIPTION,
    },
    "current_definition": {
        "type":        ["string", "null"],
        "description": "Current definition version for an existing Task patch, or null to register a new Task.",
    },
    "execution_budget_patch": {
        **EXECUTION_BUDGET_PATCH_SCHEMA,
        "description": (
            "Optional budget increment patch for an existing Task; increments "
            "execution_budget.estimated_minutes.total and sets revision_reason "
            "without re-sending body (cannot be combined with body)."
        ),
    },
}, {"task_id", "current_definition"})


def definition_schema(*, revision: bool = False) -> dict:
    """Describe one Task definition, or a revision item when ``revision=True``."""
    if revision:
        return REVISION_TASK_SCHEMA
    properties         = dict(TASK_PROPERTIES)
    properties["body"] = {"type": "string", "description": _BODY_DESCRIPTION}
    return object_schema(properties)


_SINGLE_REGISTER_SCHEMA = definition_schema()
_BATCH_REGISTER_SCHEMA = object_schema({
    "tasks": {
        "type":        "array",
        "minItems":    1,
        "items":       definition_schema(),
        "description": "Ordered list of Task definitions to validate and register atomically.",
    },
})
# Keep top-level properties alongside anyOf so both single-task and batch
# payloads validate through graftling.schema.schema_errors and CLI projection.
REGISTER_SCHEMA = {
    "type":       "object",
    "properties": {
        **_SINGLE_REGISTER_SCHEMA["properties"],
        "tasks": _BATCH_REGISTER_SCHEMA["properties"]["tasks"],
    },
    "anyOf": [_SINGLE_REGISTER_SCHEMA, _BATCH_REGISTER_SCHEMA],
}
REVISION_SCHEMA = object_schema({
    "product_preserving": {"const": True},
    "caused_by_event_ids": {"type": "array", "items": {"type": "string"}},
    "evidence_refs": {"type": "array", "minItems": 1, "items": {"type": "string"}},
    "tasks": {"type": "array", "minItems": 1, "items": REVISION_TASK_SCHEMA},
    "dry_run": {"type": "boolean", "default": False},
    "reopen_task_ids": {"type": "array", "items": {"type": "string"}},
    "completed_input_corrections": {
        "type": "object", "additionalProperties": {"type": "string"},
        "description": "Completed task IDs mapped to the owner's evidence-backed reason for recording already-consumed completed inputs without changing the accepted scope.",
    },
}, {"product_preserving", "caused_by_event_ids", "evidence_refs", "tasks"})
COMPLETE_SCHEMA = object_schema({
    "task_id": {"type": "string"},
    "current_definition": {"type": "string"},
    "reason": {"type": "string"},
    "cancelled_scope": {"type": "object", "additionalProperties": {"type": "string"}},
    "caused_by_event_ids": {"type": "array", "items": {"type": "string"}},
    "evidence_refs": {"type": "array", "minItems": 1, "items": {"type": "string"}},
})


def execution_record(record: dict[str, Any]) -> dict[str, Any]:
    """Persist only execution facts; the immutable definition holds the rest."""
    return {key: value for key, value in record.items() if key in EXECUTION_FIELDS}


def render_definition(definition: dict[str, Any]) -> str:
    """Store structured metadata and the exact authored body in one definition.

    Execution readers unwrap the Task metadata before reading the budget.
    The Task body remains the unchanged text following the metadata delimiter.
    """
    body = definition["body"]
    metadata = {"task": {key: definition[key] for key in TASK_PROPERTIES if key != "body"}}
    return "---\n" + yaml.safe_dump(metadata, sort_keys=False, allow_unicode=True) + "---\n" + body


def read_definition(snapshot: str) -> dict[str, Any]:
    """Read the v2 definition, preserving the body's exact bytes as text.

    Definitions written before ``dependency_artifacts`` existed read with
    their string entries only, or ``{}`` when the field is absent or null.
    """
    split = split_execution_budget_front_matter(snapshot)
    metadata = yaml.safe_load(split[1]) if split is not None else None
    if not isinstance(metadata, dict) or not isinstance(metadata.get("task"), dict):
        raise ValueError("Task definition is invalid")

    artifacts = metadata["task"].get("dependency_artifacts")
    artifacts = {
        key: value for key, value in (artifacts.items() if isinstance(artifacts, dict) else ())
        if isinstance(key, str) and isinstance(value, str)
    }
    return {**metadata["task"], "dependency_artifacts": artifacts, "body": split[2]}


# Values that name no deliverable: placeholders, bare Task references and
# pure ordering or conflict-avoidance excuses. Compared case-insensitively
# after stripping surrounding whitespace.
_PLACEHOLDER_ARTIFACTS = frozenset({
    "none", "null", "n/a", "na", "nil", "tbd", "todo", "temp", "placeholder",
    "artifact", "dependency", "output", "result",
    "无", "空", "待定", "无产物", "依赖产物",
})
_NOT_ARTIFACTS = (
    re.compile(r"#?(?:task\s*)?\d+", re.IGNORECASE),
    re.compile(r"(?:run|execute|finish|complete|wait)\s+(?:after|before|first)\b.*", re.IGNORECASE),
    re.compile(r"avoid\s+(?:merge\s+)?conflicts?\b.*", re.IGNORECASE),
    re.compile(r"(?:顺序执行|先后顺序|按序执行|等待前置完成|避免(?:合并)?冲突|防冲突)"),
)
_ARTIFACT_GUIDANCE = (
    "name the concrete deliverable consumed from Task {0}: a file or module, function or "
    "protocol interface, release package or tag, standalone report or environment state, "
    "in one line of 4-80 characters"
)


def dependency_artifact_errors(
    issue: dict[str, Any],
    *,
    require_all: bool = True,
) -> list[tuple[str, str]]:
    """Return ``(field, reason)`` for every invalid dependency artifact of a written definition.

    Applies only to definitions being registered or revised; stored
    definitions keep whatever they recorded. When ``require_all`` is True
    (default), ``dependencies`` must already be a list of Task IDs and keys
    must equal ``dependencies`` exactly. When ``require_all`` is False (for
    stateless partial-patch checks before inherited entries are merged),
    missing dependency keys are deferred while every supplied key and value is
    still checked. Each value must be one line whose stripped text has 4 to 80
    characters, at least one letter or ideograph, and is not a placeholder, a
    bare Task reference or an ordering excuse.

    Examples
    --------
    >>> dependency_artifact_errors({"dependencies": ["7"],
    ...                             "dependency_artifacts": {"7": "task_graph edge projection"}})
    []
    >>> dependency_artifact_errors({"dependencies": [], "dependency_artifacts": {"7": "x"}})[0][0]
    'dependency_artifacts.7'
    """
    artifacts    = issue["dependency_artifacts"]
    dependencies = issue["dependencies"] if require_all else issue.get("dependencies")
    if not isinstance(artifacts, dict):
        return [("dependency_artifacts", "must map each dependency to its consumed deliverable")]

    errors = []
    if require_all:
        for key in dependencies:
            if key not in artifacts:
                errors.append(("dependency_artifacts.{0}".format(key),
                               "is missing: " + _ARTIFACT_GUIDANCE.format(key)))
    for key, value in artifacts.items():
        field = "dependency_artifacts.{0}".format(key)
        if dependencies is not None and key not in dependencies:
            errors.append((field, "is not a dependency: dependency_artifacts keys must equal dependencies"))
            continue
        if not isinstance(value, str):
            errors.append((field, "must be text: " + _ARTIFACT_GUIDANCE.format(key)))
            continue

        text = value.strip()
        if any(ord(character) < 32 for character in value):
            problem = "contains a line break or control character"
        elif not 4 <= len(text) <= 80:
            problem = "has {0} characters".format(len(text))
        elif not any(character.isalpha() for character in text):
            problem = "has no letter or ideograph"
        elif (text.casefold() in _PLACEHOLDER_ARTIFACTS
              or any(pattern.fullmatch(text) for pattern in _NOT_ARTIFACTS)):
            problem = "is a placeholder, a bare Task reference or an ordering excuse"
        else:
            continue
        errors.append((field, "{0}; {1}".format(problem, _ARTIFACT_GUIDANCE.format(key))))
    return errors


TASK_SCHEMA = object_schema({
    **TASK_PROPERTIES,
    "current_definition": {"type": "string"},
    "status": {"type": "string", "enum": STATUSES},
    "active_team_ordinal": {"type": ["integer", "null"]},
    "worktree": {"type": ["string", "null"]},
    "branch": {"type": ["string", "null"]},
    "current_candidate": {"type": ["string", "null"]},
    "active": {"type": "boolean"},
    "ready": {"type": "boolean"},
    "children": {"type": "array", "items": {"type": "string"}},
    "progress": object_schema({"total": {"type": "integer"}, "completed": {"type": "integer"}}),
    "delivery": {"type": "array", "items": object_schema({
        "event_id": {"type": "string"},
        "event": {"type": "string"},
        "task_id": {"type": "string"},
        "candidate": {"type": ["string", "null"]},
        "dev_commit": {"type": ["string", "null"]},
        "reason": {"type": ["string", "null"]},
        "accepted_definition": {"type": ["string", "null"]},
        "evidence_refs": {"type": "array", "items": {"type": "string"}},
    })},
})


def definition_errors(
    issue: Any,
    path: str,
    *,
    partial: bool = False,
) -> list[dict[str, str]]:
    """Return every invalid field of one Task definition as ``{"path", "reason"}`` (556).

    Fields the schema reports as missing or of the wrong type are skipped
    when absent; nothing here reads project state. When ``partial`` is True,
    cross-field checks that depend on omitted inherited values (such as
    ``replaced_by`` without ``disposition`` or omitted retained
    ``dependency_artifacts``) are deferred until merge time.
    """
    if not isinstance(issue, dict):
        return [{"path": path, "reason": "must be a Task definition object"}]

    errors = []

    def bad(field: str, reason: str) -> None:
        """Record one field problem."""
        errors.append({"path": f"{path}.{field}", "reason": reason})

    def task_ids(value: Any) -> bool:
        """Whether ``value`` is a list of unique Task IDs."""
        return (isinstance(value, list)
                and all(isinstance(item, str) and TASK_ID.fullmatch(item) for item in value)
                and len(value) == len(set(value)))

    task_id = issue.get("task_id")
    if "task_id" in issue and (not isinstance(task_id, str) or TASK_ID.fullmatch(task_id) is None):
        bad("task_id", "must be a Task ID")
    if "task_name" in issue and (not isinstance(issue["task_name"], str)
                                 or TASK_NAME.fullmatch(issue["task_name"]) is None):
        bad("task_name", "must be a lowercase hyphenated Task name")
    for field in ("source", "title"):
        if field in issue and (not isinstance(issue[field], str) or not issue[field].strip()):
            bad(field, "must be nonempty text")
    if "dependencies" in issue:
        dependencies = issue["dependencies"]
        if not task_ids(dependencies):
            bad("dependencies", "must be a list of unique Task IDs")
        elif task_id in dependencies:
            bad("dependencies", "must not include the Task itself")
        elif "dependency_artifacts" in issue:
            for field, reason in dependency_artifact_errors(issue, require_all=not partial):
                bad(field, reason)
    elif partial and "dependency_artifacts" in issue:
        for field, reason in dependency_artifact_errors(issue, require_all=False):
            bad(field, reason)
    if "schema_version" in issue and type(issue["schema_version"]) is not int:
        bad("schema_version", "must be an integer")
    parent = issue.get("parent_id")
    if parent is not None and (not isinstance(parent, str) or TASK_ID.fullmatch(parent) is None):
        bad("parent_id", "must be a Task ID or null")
    disposition = issue.get("disposition")
    if "disposition" in issue and disposition not in {"active", "superseded", "cancelled"}:
        bad("disposition", "must be active, superseded or cancelled")
    replacements = issue.get("replaced_by")
    if "replaced_by" in issue:
        if not task_ids(replacements):
            bad("replaced_by", "must be a list of unique Task IDs")
        elif (not partial or "disposition" in issue) and (disposition == "superseded") != bool(replacements):
            bad("replaced_by", "must be nonempty exactly when the disposition is superseded")
    reason = issue.get("retirement_reason")
    if disposition == "active" and reason is not None:
        bad("retirement_reason", "must be null for an active Task")
    elif (
        disposition in {"superseded", "cancelled"}
        and "retirement_reason" in issue
        and (not isinstance(reason, str) or not reason.strip())
    ):
        bad("retirement_reason", "must be nonempty text for a retired Task")
    elif (
        partial
        and "retirement_reason" in issue
        and reason is not None
        and (not isinstance(reason, str) or not reason.strip())
    ):
        bad("retirement_reason", "must be nonempty text or null")
    if "body" in issue:
        if not isinstance(issue["body"], str):
            bad("body", "must be text")
        else:
            try:
                read_execution_budget(issue["body"])
            except ExecutionBudgetError as error:
                bad("body", f"execution budget is invalid: {error}")
    return errors


def register_input_errors(payload: Any, path: str = "arguments") -> list[dict[str, str]]:
    """Return every definition-level problem of a single or batch registration payload.

    Accepts either one Task definition object or ``{"tasks": [...]}``. Items
    missing required fields or of the wrong type are left to schema validation,
    matching :func:`graphtraj.graph.task_graph.revision_errors`. Nothing here
    reads project state.

    Parameters
    ----------
    payload : Any
        Decoded single Task definition or batch registration payload.
    path : str, optional
        Dotted location prefix reported in each error item.

    Returns
    -------
    list of dict
        ``{"path", "reason"}`` entries for every semantic field violation and
        any duplicate ``task_id`` within a batch.
    """
    if not isinstance(payload, dict) or "tasks" not in payload:
        return definition_errors(payload, path)

    tasks = payload.get("tasks")
    if not isinstance(tasks, list):
        return []

    errors: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(tasks):
        # A definition missing fields is reported by the schema.
        if not isinstance(item, dict) or not set(TASK_PROPERTIES) <= set(item):
            continue
        item_path = f"{path}.tasks[{index}]"
        errors += definition_errors(item, item_path)
        task_id = item.get("task_id")
        if isinstance(task_id, str):
            if task_id in seen_ids:
                errors.append({
                    "path":   f"{item_path}.task_id",
                    "reason": f"duplicate task_id {task_id} in registration batch",
                })
            seen_ids.add(task_id)
    return errors


def validate_definition(issue: Any) -> None:
    """Validate one complete Task definition; the source is any nonempty text.

    Dependency artifacts need only map text to text here, so stored legacy
    definitions stay readable; new definitions also pass
    ``dependency_artifact_errors``.
    """
    if not isinstance(issue, dict) or set(issue) != set(TASK_PROPERTIES):
        raise ValueError("accepted Task definition is invalid")
    task_id = issue["task_id"]
    task_name = issue["task_name"]
    source = issue["source"]
    title = issue["title"]
    body = issue["body"]
    dependencies = issue["dependencies"]
    artifacts = issue["dependency_artifacts"]
    if (
        not isinstance(artifacts, dict)
        or any(not isinstance(key, str) or not isinstance(value, str)
               for key, value in artifacts.items())
    ):
        raise ValueError("accepted Task definition is invalid")
    if (
        not isinstance(task_id, str)
        or TASK_ID.fullmatch(task_id) is None
        or not isinstance(task_name, str)
        or TASK_NAME.fullmatch(task_name) is None
        or not isinstance(source, str)
        or not source.strip()
        or not isinstance(title, str)
        or not title.strip()
        or not isinstance(body, str)
        or not isinstance(dependencies, list)
        or any(
            not isinstance(item, str) or TASK_ID.fullmatch(item) is None
            for item in dependencies
        )
        or len(dependencies) != len(set(dependencies))
        or task_id in dependencies
    ):
        raise ValueError("accepted Task definition is invalid")
    parent = issue["parent_id"]
    disposition = issue["disposition"]
    reason = issue["retirement_reason"]
    replacements = issue["replaced_by"]
    if (type(issue["schema_version"]) is not int
            or (parent is not None and (not isinstance(parent, str) or TASK_ID.fullmatch(parent) is None))
            or disposition not in {"active", "superseded", "cancelled"}
            or not isinstance(replacements, list)
            or any(not isinstance(item, str) or TASK_ID.fullmatch(item) is None for item in replacements)
            or len(replacements) != len(set(replacements))
            or (disposition == "superseded") != bool(replacements)
            or (disposition == "active" and reason is not None)
            or (disposition != "active" and (not isinstance(reason, str) or not reason.strip()))):
        raise ValueError("Task parent, disposition or retirement facts are invalid")
    try:
        read_execution_budget(body)
    except ExecutionBudgetError as error:
        raise ValueError("accepted Task execution budget is invalid") from error


STATE_CHANGE_SCHEMA = object_schema({
    **{key: TASK_SCHEMA["properties"][key] for key in (
        "task_id", "status", "active_team_ordinal", "worktree", "branch", "current_candidate",
    )},
    "caused_by_event_ids": {"type": "array", "items": {"type": "string"}},
    "evidence_refs": {"type": "array", "minItems": 1, "items": {"type": "string"}},
})
