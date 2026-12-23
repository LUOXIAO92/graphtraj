"""Alias-local observation for completed and active Runtime execution."""

from __future__ import annotations

import hashlib
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Dict, Iterator, Mapping, Sequence, Tuple

import yaml

from graphtraj.workspace.git_repository import GitRepositoryError, SourceRepository
from graphtraj.execution.runner_models import MEMBER_RUN_ENV, RunnerError, StatusResponse
from graphtraj.execution.runner_connection import current_parent_connection, session_operation
from graphtraj.execution.runner_heartbeat import any_ownership_held, ownership_is_held, read_heartbeat
from graphtraj.execution.runner_process import process_ancestors
from graphtraj.execution.runner_transport import valid_terminal_launch_failure
from graphtraj.runtimes import runtime_adapter
from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError
from graphtraj.runtimes.replacement import caller_runtime
from graphtraj.workspace.runner_project import discover_project_root, discover_runner_directory


_runtime_caller: ContextVar[tuple[Path, str | None] | None] = ContextVar('runtime_caller', default=None)
_retained_scan: ContextVar[dict[Path, tuple[list[Path], dict[str, Path]]] | None] = ContextVar('retained_scan', default=None)


class NativeCaller(str):
    """A Runtime-verified Session identifier, never a managed Agent alias.

    String compatibility preserves existing parent comparisons. The attached
    connection contains only the existing native association, not configuration.
    """

    connection: dict

    def __new__(cls, session: str, connection: dict) -> 'NativeCaller':
        """Retain the association verified at the current call boundary."""
        value = super().__new__(cls, session)
        value.connection = dict(connection)
        return value


def caller_runtime_name(runner: Path, caller: str | None) -> str | None:
    """Select Runtime from typed native context or the managed identity protocol."""
    if isinstance(caller, NativeCaller):
        return caller.connection['runtime']
    if caller is not None:
        return read_alias_mapping(runner, caller)[0]['runtime']
    return None


@contextmanager
def runtime_caller(runner_directory: Path, identity: str | None) -> Iterator[None]:
    """Scope an identity received on the private Runtime callback connection.

    This is not a CLI/MCP identity input. Native helpers use their actual thread
    ID, which cannot match a formal alias, and receive summary-only observation.
    The Adapter verifies their native parent chain or its own creation-time
    Session binding before entering this scope.
    """
    token = _runtime_caller.set((runner_directory.resolve(), identity))
    try:
        yield
    finally:
        _runtime_caller.reset(token)


# One Agent alias. A current alias names the Task, its whole-Team handover
# generation counted from zero, the configured role and the entity, joined by
# '-' with '_' inside a word group; the entity name after '@' may be any
# non-English name. A retained alias keeps its historical Team suffix, role
# marker and ordinal, so existing Sessions stay locatable. Whitespace, a path
# separator, a doubled dot and a separator inside the entity name are rejected.
ALIAS = re.compile(
    r"^(?!.*\.\.)"
    r"(?:[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*-handover[0-9]+-[A-Za-z0-9_]+@\w+"
    r"|[A-Za-z0-9._%-]+@[ldmjserx][1-9][0-9]*)$"
)
TERMINAL_OUTCOMES = frozenset({"completed", "interrupted", "runtime-error"})
# A withdrawn implementation registered hosted Main/checker Agents through a
# mapping that never implemented the current execution schema. Only that exact
# shape is recognized as a legacy record; every current record keeps its path.
LEGACY_HOSTED_ALIAS = re.compile(r"^(?:main|checker)_[0-9a-f]{32}@m1$")
SESSION_MAPPING_FIELDS = frozenset(
    {
        "alias",
        "runtime",
        "session",
        "task_id",
        "team_generation",
        "role",
        "parent",
        "retained_batch_file",
        "worktree_path",
        "trace_file",
        "worker_pid",
        "runtime_pid",
    }
)
# The Runner's own record of one Agent Entity and its direct parent. The native
# Session is bound once from the Runtime handle; these fields are established
# with it and a later launch input or request may not change them.
SESSION_BINDING_FIELDS = (
    "alias",
    "runtime",
    "task_id",
    "team_generation",
    "role",
    "parent",
    "parent_connection",
)


def conflicting_binding_field(
    recorded: Mapping[str, Any], requested: Mapping[str, Any]
) -> str | None:
    """Return the first binding field the request would change, if any."""

    for field in SESSION_BINDING_FIELDS:
        if requested.get(field) != recorded.get(field):
            return field
    return None


def runtime_caller_is_bound() -> bool:
    """Whether this call has native Agent context, including a Main identity of None."""
    return _runtime_caller.get() is not None


def caller_alias(runner_directory: Path) -> str | None:
    """Return the identity bound to a native callback or the calling process.

    An owned Runtime callback supplies its verified identity in a scoped
    context: the formal alias, or a native helper thread ID for summary queries.
    Ordinary CLI/MCP requests cannot select that context with their arguments.

    A control request identifies itself by the process tree it runs in, never
    by a value it carries. The Runner records each Session's Worker and native
    Runtime process identifiers in its own mapping, and the Worker holds its
    ownership lock for as long as it owns that Session, so the caller is the
    Session whose recorded owner is a live ancestor of this process. When Main
    or the user calls, no live Session owns the process and the result is
    ``None``.

    Managed identity takes precedence over inherited environment values. For
    external calls, native per-Session locators select the Runtime record; its
    actual source and current association must agree before Main is returned.
    Unknown and stale native sources never fall back to human CLI authority.
    """
    native = _runtime_caller.get()
    if native is not None:
        if native[0] != runner_directory.resolve():
            raise _authority_denied()
        return native[1]
    member = process_caller_alias(runner_directory, os.getpid())
    if member is not None:
        return member
    try:
        connection = runtime_adapter.current_host_connection()
        if connection is None:
            return None
        if connection['runtime'] == 'codex':
            from graphtraj.runtimes.codex.session_entry import caller_identity, routed_connection

            connection = routed_connection(runner_directory, connection)
        elif connection['runtime'] == 'pi':
            from graphtraj.runtimes.pi.session_entry import caller_identity
        elif connection['runtime'] == 'dsh':
            from graphtraj.runtimes.dsh.session_entry import caller_identity
        else:
            raise RunnerError('authority-denied', 'Unknown native caller Runtime.')
        identity = caller_identity(runner_directory, connection)
        return NativeCaller(identity, connection) if identity is not None else None
    except runtime_adapter.RuntimeAdapterError as error:
        raise RunnerError(error.code, error.message) from error


def process_caller_alias(runner_directory: Path, pid: int) -> str | None:
    """Resolve an OS-observed process through the existing live ownership records.

    Transport hosts must obtain ``pid`` from the kernel, never request fields.
    """
    owners = _live_session_owners(runner_directory)
    if not owners:
        return None
    for pid in process_ancestors(pid):
        alias = owners.get(pid)
        if alias is not None:
            return alias
    return None


def launched_by_agents() -> bool:
    """Return whether this process runs under a Runtime graftling launched.

    graftling starts every child Runtime, an ``agents`` child or a Task member,
    with its own ``GRAFTLING_MEMBER_RUN``; a Main the user started has none. Such
    a process never associates or continues Main, even when its native source
    reads like a root (a Codex child is ``codex exec``), 540. The variable can
    only withhold Main, never grant any authority.
    """
    return MEMBER_RUN_ENV in os.environ


def _live_session_owners(runner_directory: Path) -> Dict[int, str]:
    """Map each live Session's recorded process identifiers to its alias.

    Liveness is the ownership lock the recorded Worker still holds, so an
    identifier the operating system later handed to an unrelated process
    cannot present an earlier owner's lock.
    """
    session_root = runner_directory / "sessions"
    try:
        if session_root.is_symlink() or not session_root.is_dir():
            return {}
        aliases = sorted(os.listdir(session_root))
    except OSError as error:
        # Inaccessible ownership records do not establish a Main caller.
        raise RunnerError(
            "authority-denied",
            "Caller identity cannot be verified because Session records are inaccessible.",
        ) from error
    owners: Dict[int, str] = {}
    for alias in aliases:
        # A Session none of whose owner locks is held has no live owner; the
        # check below would refuse it, so its mapping need not be parsed.
        if (not ALIAS.fullmatch(alias)
                or not any_ownership_held(session_record_directory(runner_directory, alias))):
            continue
        try:
            mapping, session_directory = read_alias_mapping(runner_directory, alias)
        except RunnerError:
            continue
        if not ownership_is_held(session_directory, mapping["worker_pid"]):
            continue
        owners.setdefault(mapping["runtime_pid"], alias)
        owners.setdefault(mapping["worker_pid"], alias)
    return owners


def is_direct_owner(
    caller: str | None,
    mapping: Mapping[str, Any],
    *,
    runner_directory: Path | None = None,
) -> bool:
    """Return whether one caller directly owns the Agent this mapping records.

    A Session directly owns the children the Runner recorded with it as their
    parent. A caller with no live Session owner is Main or the user, which
    directly owns the top-level Sessions the Runner recorded without a parent;
    a sibling, a grandchild or another branch stays outside that relation.
    Existing external roots also retain their native owning connection, and
    when ``runner_directory`` is supplied a verified continuing Main inherits
    project Main roots through ``owns_main_root``. That relation requires the
    verified native caller and its current connection; no request field or
    projected environment alone can widen it.
    """
    parent = mapping.get("parent")
    if caller is None:
        return parent is None
    if parent == caller:
        return True
    owner = mapping.get("parent_connection")
    if parent is not None or not isinstance(owner, dict):
        return False
    # Old top-level launches recorded their actual native owner here. A
    # verified native caller can retain that specific relation without being
    # reclassified as Main or acquiring authority over unrelated roots.
    connection = (
        caller.connection
        if isinstance(caller, NativeCaller)
        else runtime_adapter.current_host_connection()
    )
    if connection is None:
        return False
    if owner.get("session") == caller and all(
        connection.get(key) == owner.get(key)
        for key in ("runtime", "session", "codex_home")
    ):
        return True
    if runner_directory is not None and isinstance(caller, NativeCaller):
        from graphtraj.execution.main_continuity import owns_main_root

        return owns_main_root(runner_directory, owner, connection)
    return False


def require_direct_authority(
    runner_directory: Path, alias: str, mapping: Mapping[str, Any]
) -> None:
    """Refuse ordinary control of a target outside the caller's direct relation.

    A Session addresses itself and its recorded direct children. Main and the
    user, which have no live Session owner, address the top-level Sessions the
    Runner recorded without a parent. A message, an approval query, an
    approval reply and a created child Batch all use this one judgement.
    """
    caller = caller_alias(runner_directory)
    if caller == alias or is_direct_owner(
        caller, mapping, runner_directory=runner_directory,
    ):
        return
    raise RunnerError(
        'authority-denied',
        "Only the target's direct parent may control this Session. "
        f"Resolved caller: {caller!r}; target is a "
        f"{'root' if mapping.get('parent') is None else 'child'} Session.",
    )


_CONTROL_SECRET = re.compile(r'(?i)(control[_-]?(key|socket|directory)|socket|request[_-]?token)')


def project_redact(value: Any) -> Any:
    """Remove credentials and control material from a project development read."""
    from graphtraj.runtimes.activity import redact

    if isinstance(value, dict):
        return {key: '[redacted]' if _CONTROL_SECRET.search(str(key)) else project_redact(item)
                for key, item in redact(value).items()}
    if isinstance(value, list):
        return [project_redact(item) for item in value]
    return redact(value)


def require_project_reader(runner_directory: Path) -> str | None:
    """Resolve the verified caller of a project development read.

    Reports, results and linked Session history are readable across Agents,
    models and non-direct relations inside this project under the caller's
    real identity. Main, the user, a registered member and a verified native
    Session qualify; an unknown native source is refused by ``caller_alias``
    and never becomes human. This grants no control: sending, replying,
    approval, recovery, stopping and replacement keep
    ``require_direct_authority``. A native helper thread or an unregistered
    identity is not a project caller.
    """
    caller = caller_alias(runner_directory)
    if caller is None and _runtime_caller.get() is None and runtime_adapter.current_host_connection() is None:
        # None is Main verified by its native association, Main bound on the
        # Runtime callback or its host receiver, or the user's own process.
        # Native ancestry without that verified association is not a caller.
        if current_parent_connection() is None and caller_runtime() is not None:
            raise RunnerError('authority-denied', 'Project reads require a verified project caller.')
    if isinstance(caller, NativeCaller):
        connection = caller.connection
        if not connection.get('runtime') or connection.get('session') != str(caller):
            raise RunnerError('authority-denied', 'Project reads require a verified project caller.')
    elif caller is not None:
        try:
            read_alias_mapping(runner_directory, caller)
        except RunnerError as error:
            raise RunnerError('authority-denied', 'Project reads require a verified project caller.') from error
    return caller


def has_active_alias_mapping(runner_directory: Path, alias: str) -> bool:
    """Return whether ``alias`` currently has an active, unretired ``mapping.yml``."""
    if not ALIAS.fullmatch(alias):
        return False
    session_root = runner_directory / "sessions"
    if session_root.is_symlink() or not session_root.is_dir():
        return False
    active = session_root / alias
    mapping_file = active / "mapping.yml"
    if (
        active.is_symlink()
        or not active.is_dir()
        or mapping_file.is_symlink()
        or not mapping_file.is_file()
    ):
        return False
    session_file = active / "session.yml"
    if session_file.is_symlink():
        return False
    if session_file.is_file():
        try:
            record = yaml.safe_load(session_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError):
            return False
        if isinstance(record, dict) and record.get("retirement"):
            return False
    return True


def read_retired_alias_mapping(
    runner_directory: Path,
    alias: str,
    *,
    task_directory: Path | None = None,
    team_ordinal: int | None = None,
) -> Tuple[Dict[str, Any], Path] | None:
    """Read a retired Session's retained mapping from ``session.yml``, or ``None``.

    Checks ``runner/sessions/<alias>/session.yml`` and, when ``task_directory``
    and ``team_ordinal`` are supplied, that active Team's
    ``traces/<alias>/runner/session.yml``. Symlinks, missing retirement blocks
    and invalid mappings return ``None``.
    """
    if not ALIAS.fullmatch(alias):
        return None
    session_root = runner_directory / "sessions"
    if session_root.is_symlink():
        return None

    candidates: list[Path] = []
    active = session_root / alias
    if os.path.lexists(str(active)):
        candidates.append(active)
    if task_directory is not None and team_ordinal is not None:
        trace_runner = (
            task_directory / "teams" / str(team_ordinal) / "traces" / alias / "runner"
        )
        if os.path.lexists(str(trace_runner)) and trace_runner not in candidates:
            candidates.append(trace_runner)
    else:
        for directory in retained_session_directories(runner_directory):
            if directory.parent.name == alias and directory not in candidates:
                candidates.append(directory)

    for directory in candidates:
        if directory.is_symlink() or not directory.is_dir():
            continue
        session_file = directory / "session.yml"
        if session_file.is_symlink() or not session_file.is_file():
            continue
        try:
            record = yaml.safe_load(session_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError):
            continue
        if not isinstance(record, dict):
            continue
        retirement = record.get("retirement")
        if not isinstance(retirement, dict):
            continue
        mapping = retirement.get("mapping")
        if _valid_mapping(mapping, alias):
            return mapping, directory
    return None


def _worldline_records_team_member(
    state_directory: Path,
    runner_directory: Path,
    task_id: str,
    team_ordinal: int,
    alias: str,
    mapping: Mapping[str, Any],
    session_directory: Path,
    *,
    events: Sequence[Mapping[str, Any]] | None = None,
) -> bool:
    """Return whether Worldline records ``alias`` submitting or retiring in this Team."""
    from graphtraj.graph.delivery_worldline import read_worldline

    worldline = read_worldline(state_directory) if events is None else events
    try:
        harness_root = discover_project_root(runner_directory)
    except RunnerError:
        harness_root = state_directory.parent
    session_file = (session_directory / "session.yml").resolve()

    for event in worldline:
        if (
            event.get("task_id") != task_id
            or event.get("team_ordinal") != team_ordinal
        ):
            continue
        kind = event.get("event")
        if (
            kind == "result-submitted"
            and event.get("alias") == alias
            and event.get("session") == mapping.get("session")
        ):
            return True
        if kind == "team-member-retired":
            if event.get("alias") == alias or event.get("session_ref") == alias:
                return True
            if any(
                isinstance(ref, str) and (harness_root / ref).resolve() == session_file
                for ref in event.get("evidence_refs", ())
            ):
                return True
    return False


def require_task_authority(
    state_directory: Path,
    runner_directory: Path,
    task_id: str,
    alias: str,
    operation: str,
    *,
    events: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Authorize a task operation against the actual Session and current Team.

    Submission belongs to the member itself; acceptance and member registration
    belong to its real direct parent (including a top-level caller). Registration
    may precede membership, but never the Runner's Session binding. For
    ``accept``, an already-retired member of the current active Team may still
    be judged by its verified direct parent when its retained retirement
    mapping matches this active Team and its Team membership or Worldline
    provenance confirms it belonged to the Team. Retired members remain
    forbidden from ``submit``, ``integrate`` and ``register-member``.
    Role names and caller-supplied identity fields confer no authority.
    """
    from graphtraj.graph.delivery_state import read_team
    from graphtraj.graph.task_graph import UnknownTask, _load_task_state

    try:
        directory, task = _load_task_state(state_directory / "tasks", task_id)
    except UnknownTask:
        raise _authority_denied() from None

    active_ordinal = task["active_team_ordinal"]
    if has_active_alias_mapping(runner_directory, alias):
        mapping, session_directory = read_alias_mapping(runner_directory, alias)
        retired = False
    elif operation == "accept":
        found = read_retired_alias_mapping(
            runner_directory,
            alias,
            task_directory=directory,
            team_ordinal=active_ordinal,
        )
        if found is None:
            raise _authority_denied()
        mapping, session_directory = found
        retired = True
    else:
        # Retired members stay strictly forbidden from submit, integrate and register-member.
        if (
            read_retired_alias_mapping(
                runner_directory,
                alias,
                task_directory=directory,
                team_ordinal=active_ordinal,
            )
            is not None
            or read_retired_alias_mapping(runner_directory, alias) is not None
        ):
            raise _authority_denied()
        mapping, session_directory = read_alias_mapping(runner_directory, alias)
        retired = False

    if mapping["alias"] != alias or mapping["task_id"] != task_id:
        raise _authority_denied()
    if active_ordinal != mapping["team_generation"]:
        raise _authority_denied()
    team = read_team(directory / "teams" / str(mapping["team_generation"]) / "team.yml")
    if team["status"] != "active":
        raise _authority_denied()
    members = {member["session_ref"] for member in team["members"].values()}
    if retired:
        if alias not in members and not _worldline_records_team_member(
            state_directory,
            runner_directory,
            task_id,
            mapping["team_generation"],
            alias,
            mapping,
            session_directory,
            events=events,
        ):
            raise _authority_denied()
    elif operation != "register-member" and alias not in members:
        raise _authority_denied()

    caller = caller_alias(runner_directory)
    if operation == "submit" and caller == alias:
        return mapping
    if operation in {"accept", "integrate", "register-member"} and is_direct_owner(
        caller, mapping, runner_directory=runner_directory,
    ):
        return mapping
    raise _authority_denied()


def require_descendant_authority(
    runner_directory: Path, alias: str, mapping: Mapping[str, Any]
) -> None:
    """Refuse interruption of a target outside the caller's own descent.

    This is the one control exception: a caller may interrupt the subtree it
    owns without an intermediary Agent responding. It grants no message,
    approval or replacement authority.
    """
    caller = caller_alias(runner_directory)
    if caller is None or caller == alias or is_direct_owner(caller, mapping):
        return
    seen = {alias}
    parent = mapping.get("parent")
    while isinstance(parent, str) and parent not in seen:
        if parent == caller:
            return
        seen.add(parent)
        ancestor = read_alias_mapping(runner_directory, parent)[0]
        if is_direct_owner(caller, ancestor):
            return
        parent = ancestor.get("parent")
    raise _authority_denied()


def require_replacement_authority(
    runner_directory: Path,
    alias: str,
    mapping: Mapping[str, Any],
    command: Sequence[str] | None = None,
) -> dict | None:
    """Run the specified replacement through the caller's native approval.

    Direct owners and a recorded Runtime without approvals continue locally.
    Otherwise the native execution interface runs the remaining operation;
    its returned document is the replacement result, never an approval record.
    """
    from graphtraj.runtimes import runtime_adapter
    from graphtraj.runtimes.replacement import caller_runtime

    caller = caller_alias(runner_directory)
    if is_direct_owner(caller, mapping):
        return None
    runtime = caller_runtime_name(runner_directory, caller) or caller_runtime()
    try:
        execute = runtime_adapter.native_replacement_approval(runtime)
    except runtime_adapter.RuntimeAdapterError as error:
        if error.code == "RUNTIME_UNSUPPORTED":
            raise _replacement_denied() from error
        raise RunnerError("native-approval-unavailable", error.message) from error
    if execute is None:
        return None
    if command is None:
        raise _replacement_denied()
    result = execute(command)
    if not isinstance(result, dict):
        raise RunnerError("operation-failed", "The native replacement returned no result.")
    return result


def require_stopped_subtree(runner_directory: Path, alias: str, *, operation: str = "replacement") -> None:
    """Require terminal execution for the target and every recorded descendant.

    ``operation`` names the refused action; the refusal names the member that
    is still running.
    """
    with one_retained_scan():
        # The target must always be an established, valid Session. Other allocated
        # directories may precede launch or retain a confirmed startup failure.
        mappings = {alias: read_alias_mapping(runner_directory, alias)}
        launching: set[str] = set()
        for path in [*(runner_directory / "sessions").iterdir(), *retained_session_directories(runner_directory)]:
            name = path.parent.name if path.name == "runner" else path.name
            # A name no alias can take (for example a Runtime's own `.claude`
            # directory written under sessions/) is no Agent and parents none.
            if name == alias or not ALIAS.fullmatch(name):
                continue
            if not path.is_dir() and not path.is_symlink():
                continue
            if (_unstarted_allocation(path) or _terminal_unestablished_launch(path)
                    or _unestablished_root_launch(path)):
                continue
            parent = _launching_child_parent(path)
            if parent is not None:
                # Parentage only; walking into it below refuses it as not stopped.
                launching.add(name)
                mappings[name] = {"alias": name, "parent": parent}, path
                continue
            if path.name == "runner" and name in mappings:
                continue
            known_directory = (
                path
                if path.name == "runner"
                or any(os.path.lexists(path / marker) for marker in ("mapping.yml", "session.yml", "launch.yml"))
                else None
            )
            mapping, directory = _read_alias_record(
                runner_directory, name, session_directory=known_directory
            )
            if (not isinstance(mapping, dict) or mapping.get("alias") != name
                    or "parent" not in mapping
                    or (mapping["parent"] is not None and not isinstance(mapping["parent"], str))):
                raise _invalid_mapping()
            mappings[name] = mapping, directory
        # Parentage determines the subtree; unrelated records need not implement
        # the current execution schema. An unresolved parent cannot prove exclusion.
        if any(mapping.get("parent") is not None and mapping["parent"] not in mappings
               for mapping, _ in mappings.values()):
            raise _invalid_mapping()
        pending = [alias]
        seen: set[str] = set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            if current in launching:
                raise RunnerError(
                    "replacement-not-stopped",
                    f"The target and all descendants must be stopped before {operation}; {current} is still launching.",
                )
            mapping, directory = read_alias_mapping(runner_directory, current)
            if _status_session(mapping, directory, current, respond_to_abnormal=False)["activity"] != "idle":
                raise RunnerError(
                    "replacement-not-stopped",
                    f"The target and all descendants must be stopped before {operation}; {current} is not idle.",
                )
            pending.extend(
                name for name, (child, _) in mappings.items()
                if child.get("parent") == current
            )


def require_execution_allowed(
    runner_directory: Path,
    alias: str,
    mapping: Mapping[str, Any],
    *,
    reports_only: bool = False,
) -> None:
    """Reject work in a stopped subtree, including a not-yet-created child.

    The caller holds the execution startup lock until input is delivered or
    the new native execution is recorded. A stop stays bound to the old
    entity; replacing it never clears its descendants' prohibition.
    ``reports_only`` admits a report collection into a stopped subtree: it
    drives no children, samples no budget and has read-only Worktree access.
    A retired subtree is still refused.
    """
    current: str | None = alias
    seen: set[str] = set()
    while current is not None and current not in seen:
        seen.add(current)
        record_file = session_record_directory(runner_directory, current) / "session.yml"
        if record_file.is_file() and yaml.safe_load(record_file.read_text()).get("retirement"):
            raise RunnerError("session-retired", f"{alias} belongs to retired subtree {current}.")
        stop_file = session_record_directory(runner_directory, current) / "stop.yml"
        if (not reports_only and stop_file.exists()
                and yaml.safe_load(stop_file.read_text()).get("resumed") is not True):
            raise RunnerError(
                "subtree-stopped", f"{alias} belongs to stopped subtree {current}.",
            )
        parent = mapping.get("parent")
        current = parent if isinstance(parent, str) else None
        if current is not None:
            mapping, _ = read_alias_mapping(runner_directory, current)


def _unstarted_allocation(directory: Path) -> bool:
    """Recognize only the empty records written before a launch request existed.

    Runner writes launch.yml before starting a Worker. Any other entry, link,
    or nonempty event record makes ownership uncertain and needs validation.
    """
    if directory.is_symlink():
        return False
    entries = list(directory.iterdir())
    return not entries or (
        len(entries) == 1
        and entries[0].name == "events.jsonl"
        and not entries[0].is_symlink()
        and entries[0].is_file()
        and entries[0].stat().st_size == 0
    )


def _unestablished_root_launch(directory: Path) -> bool:
    """Exclude an authoritative root allocation without certifying it stopped.

    Runner retains launch parentage before native creation. An explicit root
    cannot descend from the valid target. Missing parentage or any established
    identity still requires strict mapping validation.
    """
    if directory.is_symlink() or any(
        os.path.lexists(directory / name)
        for name in ("mapping.yml", "session.yml", "native-session.yml", "execution.yml")
    ):
        return False
    launch_file = directory / "launch.yml"
    if launch_file.is_symlink() or not launch_file.is_file():
        return False
    try:
        launch = yaml.safe_load(launch_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        return False
    return (
        isinstance(launch, dict) and launch.get("operation") == "launch"
        and isinstance(launch.get("mapping"), dict)
        and launch["mapping"].get("alias") == directory.name
        and "parent" in launch["mapping"] and launch["mapping"]["parent"] is None
    )


def _launching_child_parent(directory: Path) -> str | None:
    """Return the recorded parent of a child allocation that is still launching.

    Runner retains launch.yml (with parentage) and may start events.jsonl
    before the Session is established. Until mapping.yml or a terminal
    launch-error.yml exists, launch.yml is its only ownership record (Task 476,
    production 461 engineer_2). Established, failed or malformed records
    return None and keep strict validation.
    """
    if directory.is_symlink() or any(
        os.path.lexists(directory / name)
        for name in ("mapping.yml", "session.yml", "native-session.yml", "execution.yml", "launch-error.yml")
    ):
        return None
    launch_file = directory / "launch.yml"
    if launch_file.is_symlink() or not launch_file.is_file():
        return None
    try:
        launch = yaml.safe_load(launch_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        return None
    if (isinstance(launch, dict) and launch.get("operation") == "launch"
            and isinstance(launch.get("mapping"), dict)
            and launch["mapping"].get("alias") == directory.name
            and isinstance(launch["mapping"].get("parent"), str) and launch["mapping"]["parent"]):
        return launch["mapping"]["parent"]
    return None


def _terminal_unestablished_launch(directory: Path) -> bool:
    """Recognize a retained, terminated launch that never established a Session.

    Anything with identity/turn evidence, including a broken link, still needs
    strict mapping validation. Missing or uncertain failure evidence does not
    exempt an allocation from the stopped-subtree check.
    """
    if directory.is_symlink() or any(
        os.path.lexists(directory / name)
        for name in ("mapping.yml", "session.yml", "native-session.yml", "execution.yml")
    ):
        return False
    launch_file = directory / "launch.yml"
    error_file = directory / "launch-error.yml"
    if any(path.is_symlink() or not path.is_file() for path in (launch_file, error_file)):
        return False
    try:
        launch = yaml.safe_load(launch_file.read_text(encoding="utf-8"))
        failure = yaml.safe_load(error_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        return False
    return (
        isinstance(launch, dict)
        and launch.get("operation") == "launch"
        and isinstance(launch.get("mapping"), dict)
        and launch["mapping"].get("alias") == directory.name
        and valid_terminal_launch_failure(failure)
    )


def status_aliases(
    aliases: Sequence[str],
    cwd: Path,
    *,
    operation_total: bool = False,
    baseline: str | None = None,
    candidate: str | None = None,
) -> StatusResponse:
    """Read exactly the supplied durable aliases; never discover a Run."""

    _require_git_pair(baseline, candidate)
    runner_directory = discover_runner_directory(cwd)
    try:
        caller = caller_alias(runner_directory)
    except RunnerError as error:
        return StatusResponse(document={
            'error': error.as_document(),
            'diagnostic': {'feature': 'alias_status', 'stage': 'caller_identity',
                           'requested_aliases': list(aliases), 'native_error_code': error.code},
        }, succeeded=False, errors=(error,))
    results = []
    errors = []
    for alias in aliases:
        try:
            results.append(
                _status_alias(
                    runner_directory,
                    alias,
                    caller=caller,
                    operation_total=operation_total,
                    baseline=baseline,
                    candidate=candidate,
                )
            )
        except RunnerError as error:
            results.append({"alias": alias, "error": error.as_document()})
            errors.append(error)
    return StatusResponse(
        document={"aliases": results},
        succeeded=not errors,
        errors=tuple(errors),
    )


def status_tree(cwd: Path, **options: Any) -> StatusResponse:
    """Return the visible Agent status tree; see ``_status_tree``.

    The whole view resolves retained records from one shared scan.
    """
    with one_retained_scan():
        return _status_tree(cwd, **options)


def _status_tree(
    cwd: Path,
    *,
    operation_total: bool = False,
    baseline: str | None = None,
    candidate: str | None = None,
    owner_connection: Mapping[str, Any] | None = None,
    current_members: set[str] | None = None,
) -> StatusResponse:
    """Return the visible Agent status tree from the Runner's own records.

    Every Session this Runner recorded for the project is enumerated from its
    retained ``sessions/<alias>/mapping.yml`` record, so one query needs no
    alias list and no process identifier, and a later caller reads the same
    tree after a restart.

    Visibility reuses the recorded direct relation unchanged. A live Session
    owns the subtree rooted at itself; a caller with no live Session owner,
    which is Main or the user, owns every recorded top-level Session and its
    subtree. Each node keeps its ``parent`` and ``children`` names and the
    per-Agent detail ``_status_alias`` already allows, so only the caller
    itself and its recorded direct children carry a full status and every
    deeper node keeps the coarse activity and last outcome.

    One unreadable record or one Session whose status cannot be judged adds
    that node's own error and leaves the remaining tree intact. A record with
    no known parent appears at the top level for Main and the user and stays
    out of a Session caller's tree, which the recorded relation defines.

    ``owner_connection`` narrows a caller without a live Session to the
    top-level Sessions whose recorded ``parent_connection`` is that native
    Main (same Runtime and Session) or any verified project Main it
    continues, not retired, with their subtrees. Records
    that do not name that Main, cannot be read or are retired stay out of this
    view and remain readable by explicit alias.

    ``current_members`` further keeps only top-level Task members that hold a
    seat in the current Team of an unfinished Task; replaced, retired and
    completed members stay readable by explicit alias.
    """
    _require_git_pair(baseline, candidate)
    runner_directory = discover_runner_directory(cwd)
    try:
        caller = caller_alias(runner_directory)
    except RunnerError as error:
        return StatusResponse(document={
            'error': error.as_document(),
            'diagnostic': {'feature': 'alias_status', 'stage': 'caller_identity',
                           'requested_aliases': None, 'native_error_code': error.code},
        }, succeeded=False, errors=(error,))
    records, failures = _recorded_sessions(runner_directory)

    children: Dict[str, list[str]] = {}
    for alias, mapping in records.items():
        parent = mapping.get("parent")
        if isinstance(parent, str):
            children.setdefault(parent, []).append(alias)
    def owned(mapping: Mapping[str, Any]) -> bool:
        """Return whether a top-level record names ``owner_connection`` or any project Main.

        Every verified Main reads the project's Main working state, including
        roots that an earlier Main Session dispatched (``main_continuity``).
        """
        from graphtraj.execution.main_continuity import recorded_by_main

        recorded = mapping.get("parent_connection")
        return isinstance(recorded, dict) and (all(
            recorded.get(key) == owner_connection.get(key) for key in ("runtime", "session"))
            or recorded_by_main(runner_directory, recorded))

    roots = (
        [alias for alias, mapping in records.items() if mapping.get("parent") is None
         and (owner_connection is None or owned(mapping))
         and (current_members is None or alias in current_members)]
        if caller is None
        else [caller] if caller in records else [
            alias for alias, mapping in records.items() if is_direct_owner(caller, mapping)
        ]
    )

    nodes: list[Dict[str, Any]] = []
    errors: list[RunnerError] = []
    seen: set[str] = set()
    # A view root keeps its real recorded parent; trimming the view above it
    # does not rewrite the control relation.
    pending = [(alias, records.get(alias, {}).get("parent")) for alias in reversed(roots)]
    while pending:
        alias, parent = pending.pop()
        # A recorded parent cycle is cut once the walk revisits an alias.
        if alias in seen:
            continue
        seen.add(alias)
        node: Dict[str, Any] = {
            "alias": alias,
            "parent": parent,
            "children": sorted(children.get(alias, ())),
        }
        try:
            node.update(
                _status_alias(
                    runner_directory,
                    alias,
                    caller=caller,
                    operation_total=operation_total,
                    baseline=baseline,
                    candidate=candidate,
                )
            )
        except RunnerError as error:
            node["error"] = error.as_document()
            errors.append(error)
        if owner_connection is not None and node.get("retire_status") == "retired":
            # Retired members appear only through an explicit historical query.
            continue
        nodes.append(node)
        pending.extend(
            (child, alias) for child in reversed(sorted(children.get(alias, ())))
        )
    if caller is None and owner_connection is None:
        for alias, error in failures:
            if read_retired_legacy_hosted_mapping(runner_directory, alias) is not None:
                # A retired withdrawn hosted record is not a broken active
                # Session, so it never adds an invalid-mapping error node.
                nodes.append(
                    {"alias": alias, "parent": None, "children": [],
                     "activity": "idle", "retire_status": "retired"}
                )
                continue
            nodes.append(
                {"alias": alias, "parent": None, "children": [],
                 "error": error.as_document()}
            )
            errors.append(error)
    return StatusResponse(
        document={"agents": nodes},
        succeeded=not errors,
        errors=tuple(errors),
    )


def _recorded_sessions(
    runner_directory: Path,
    *,
    ownership_only: bool = False,
) -> Tuple[Dict[str, Dict[str, Any]], list[Tuple[str, RunnerError]]]:
    """Read every Session record the Runner retains for this project.

    Returns the valid records by alias and the alias of each record that could
    not be read with the error it raised, so one unreadable Session never stops
    the enumeration of the rest. Subtree interruption may read only parentage
    first; every selected member still requires its complete execution mapping.
    """
    with one_retained_scan():
        return _read_recorded_sessions(runner_directory, ownership_only=ownership_only)


def _read_recorded_sessions(
    runner_directory: Path, *, ownership_only: bool,
) -> Tuple[Dict[str, Dict[str, Any]], list[Tuple[str, RunnerError]]]:
    session_root = runner_directory / "sessions"
    if session_root.is_symlink():
        return {}, []
    try:
        active_entries = set(os.listdir(session_root)) if session_root.is_dir() else set()
        entries = sorted(active_entries | {
            directory.parent.name for directory in retained_session_directories(runner_directory)
        })
    except OSError:
        return {}, []
    records: Dict[str, Dict[str, Any]] = {}
    failures: list[Tuple[str, RunnerError]] = []
    for alias in entries:
        try:
            if ownership_only:
                record, _ = _read_alias_record(runner_directory, alias)
                if (not isinstance(record, dict) or record.get("alias") != alias
                        or "parent" not in record
                        or (record["parent"] is not None
                            and not isinstance(record["parent"], str))):
                    raise _invalid_mapping()
                records[alias] = record
            else:
                records[alias] = read_alias_mapping(runner_directory, alias)[0]
        except RunnerError as error:
            failures.append((alias, error))
    if ownership_only:
        failures.extend(
            (alias, _invalid_mapping()) for alias, record in records.items()
            if record["parent"] is not None and record["parent"] not in records
        )
    return records, failures


def _require_git_pair(baseline: str | None, candidate: str | None) -> None:
    """Require the two Git diagnostics commits together or not at all."""

    if (baseline is None) != (candidate is None):
        raise RunnerError(
            "invalid-input",
            "Git diagnostics require both --baseline and --candidate.",
        )


def _status_alias(
    runner_directory: Path,
    alias: str,
    *,
    caller: str | None,
    operation_total: bool,
    baseline: str | None,
    candidate: str | None,
) -> Dict[str, Any]:
    try:
        mapping, session_directory = read_alias_mapping(runner_directory, alias)
    except RunnerError:
        retired = read_retired_legacy_hosted_mapping(runner_directory, alias)
        if retired is None:
            raise
        # The withdrawn hosted record is retired, not an invalid active mapping.
        return {"alias": alias, "activity": "idle", "retire_status": "retired",
                "parent": retired.get("parent")}
    # A cross-level observation keeps only the coarse activity, for an Agent
    # caller and for a caller with no live Session owner alike.
    if caller != alias and not is_direct_owner(caller, mapping):
        return _status_summary(mapping, session_directory, alias)
    status = _status_session(mapping, session_directory, alias)
    if "agent" in mapping:
        from graphtraj.execution.task_agents import core_status

        # The core's record of this member: its Agent and two-state view.
        status.update(core_status(runner_directory, mapping))
    if operation_total:
        status["operation_total"] = _operation_total(mapping)
    if baseline is not None and candidate is not None:
        status["diff"] = _commit_diff(
            Path(mapping["worktree_path"]), baseline, candidate
        )
    return status


def owning_execution(
    alias: str,
    session_directory: Path,
    mapping: Mapping[str, Any] | None,
) -> Dict[str, Any] | None:
    """Return the execution that still owns one Session directory, if any.

    One Session directory owns one Agent Entity and at most one live
    execution. The public create claims a directory that records nothing, and
    a continue starts the next execution only after the retained terminal
    record confirms the recorded execution ended. While the recorded owner
    runs, normally waits, or holds its ownership lock without answering a
    control call, that execution still owns the directory and neither entry
    may start another.

    Parameters
    ----------
    alias
        Agent alias of the Session directory being claimed.
    session_directory
        Directory a create or continue would own.
    mapping
        The Session's recorded execution, or ``None`` for a create, which
        claims a directory that records no Session at all.

    Returns
    -------
    The owning execution's status document - ``activity`` plus ``session`` and
    ``execution_id`` when recorded - or ``None`` once the retained terminal
    record confirms the end, or when a create finds the directory free.
    ``activity`` is ``running`` while that owner still answers for the
    execution, ``unreachable`` while it holds its ownership lock without
    answering, ``abnormal`` when that owner is gone without a terminal record,
    and ``recorded`` when a create finds a directory that already holds a
    Session record.
    """
    if mapping is None:
        return {"activity": "recorded"} if os.path.lexists(
            str(session_directory)
        ) else None
    status = _status_session(mapping, session_directory, alias)
    return None if status["activity"] == "idle" else status


def session_occupied(alias: str, owning: Mapping[str, Any] | None) -> RunnerError:
    """Return the refusal a create or continue reports for an owned directory.

    The message names the recorded execution so its caller can still deliver
    to or stop it, and the refusal changes nothing about the Session.
    """
    facts = ""
    if owning is not None and "session" in owning:
        facts = " Recorded session {0}, execution {1}, activity {2}.".format(
            owning["session"], owning.get("execution_id"), owning["activity"]
        )
    return RunnerError(
        "operation-failed",
        "The Session alias {0} still owns a Session record or execution, so no "
        "other execution may start for it.{1}".format(alias, facts),
    )


def _status_session(
    mapping: Dict[str, Any],
    session_directory: Path,
    alias: str,
    *,
    respond_to_abnormal: bool = True,
) -> Dict[str, str]:
    """Read execution activity, optionally handling abnormality during observation."""
    identity = {"alias": alias}
    if "execution_id" in mapping:
        identity.update(session=mapping["session"], execution_id=mapping["execution_id"])
    crash = crashed_start(mapping, session_directory)
    if crash is not None:
        identity.update(session=mapping["session"], execution_id=crash["execution_id"])
        return {**identity, "activity": "idle", "last_outcome": "runtime-error", "crash": crash}
    execution_file = session_directory / "execution.yml"
    if os.path.lexists(str(execution_file)):
        return {**identity, **_retained_activity(mapping, session_directory)}
    try:
        status = session_operation(mapping, "status")
    except RunnerError:
        # Completion can close the socket between the file read and the request.
        if execution_file.is_file():
            return {**identity, **_retained_activity(mapping, session_directory)}
        unresponsive = _unresponsive_status(mapping, session_directory)
        if unresponsive["activity"] == "abnormal" and respond_to_abnormal:
            # The judged abnormality is answered here, as part of the judgement
            # the Runner already makes: the Session's direct parent is notified
            # and its subtree stops, both without the lost Agent forwarding
            # anything (T9c). Imported here because the control operations read
            # this module for the judgment they repeat.
            from graphtraj.execution.runner_control import respond_to_abnormal_session

            respond_to_abnormal_session(alias, session_directory, unresponsive)
        return {**identity, **unresponsive}
    if "last_outcome" in mapping and "last_outcome" not in status:
        status["last_outcome"] = mapping["last_outcome"]
    return {**identity, **status}


def crashed_start(mapping: Mapping[str, Any], session_directory: Path) -> Dict[str, Any] | None:
    """Recognize a Worker that died after binding its native Session, and how.

    The Worker writes mapping.yml without ``execution_id`` when the native
    Session is created and adds it only when the execution is recorded. A
    Worker that crashed in between, for example during member registration,
    left no terminal record, so readers would otherwise wait for an execution
    that no mapping names. Such a start counts as stopped only when every
    retained and live fact agrees that nothing still runs it:

    - mapping.yml has no ``execution_id`` and no execution.yml exists;
    - no process holds the recorded Worker's ownership lock;
    - heartbeat.yml names this alias, Worker and Runtime process, the
      execution, and a ``process_outcome`` with ``terminal_confirmed: true``;
    - the recorded Runtime process identifier no longer resolves.

    Nothing is written; the Worker's own records stay the evidence.

    Returns
    -------
    ``None`` unless all of the above hold; otherwise the crash facts:
    ``execution_id``, ``runtime_exit_code``, ``message`` (the last line the
    Worker wrote to worker-stderr.log) and ``evidence_refs`` (file names in
    the Session directory).
    """
    if "execution_id" in mapping or os.path.lexists(str(session_directory / "execution.yml")):
        return None
    if ownership_is_held(session_directory, mapping["worker_pid"]):
        return None
    heartbeat = read_heartbeat(session_directory)
    outcome = None if heartbeat is None else heartbeat.get("process_outcome")
    if (
        heartbeat is None
        or any(heartbeat.get(key) != mapping[key] for key in ("alias", "worker_pid", "runtime_pid"))
        or not isinstance(heartbeat.get("execution_id"), str) or not heartbeat["execution_id"]
        or not isinstance(outcome, dict) or outcome.get("terminal_confirmed") is not True
    ):
        return None
    try:
        os.kill(mapping["runtime_pid"], 0)
    except ProcessLookupError:
        pass
    except OSError:
        return None
    else:
        return None

    # The Worker's own traceback ends with the exception that stopped it.
    stderr_file = session_directory / "worker-stderr.log"
    try:
        lines = [] if stderr_file.is_symlink() else stderr_file.read_text(
            encoding="utf-8", errors="replace"
        ).splitlines()
    except OSError:
        lines = []
    cause = next((line.strip() for line in reversed(lines) if line.strip()), "no Worker diagnostic")
    return {
        "execution_id":      heartbeat["execution_id"],
        "runtime_exit_code": outcome.get("runtime_exit_code"),
        "message":           "The Worker exited before recording its execution: " + cause,
        "evidence_refs":     ["worker-stderr.log", "heartbeat.yml"],
    }


def _status_summary(
    mapping: Dict[str, Any], session_directory: Path, alias: str
) -> Dict[str, Any]:
    """Return only the coarse activity of a Session outside the caller's branch.

    A cross-level observation exposes neither the private native Session
    identity nor Session diagnostics, so the caller cannot read another
    branch's execution or evidence through status.
    """
    status = _status_session(mapping, session_directory, alias)
    summary = {"alias": alias, "activity": status["activity"]}
    if "last_outcome" in status:
        summary["last_outcome"] = status["last_outcome"]
    return summary


def _unresponsive_status(
    mapping: Dict[str, Any], session_directory: Path
) -> Dict[str, Any]:
    """Judge one execution whose Worker did not answer a control request.

    The judgement combines the control response with the recorded heartbeat,
    the ownership lock the recorded Worker still holds and any terminal
    record. No single signal decides: a heartbeat's age, silence in the native
    Trace, a process identifier that resolves or even one that the operating
    system handed to an unrelated process are never taken alone as proof that
    the execution lives or died.

    Returns
    -------
    ``activity: unreachable`` while the recorded owner still holds its
    ownership lock, so the execution cannot be confirmed; ``activity:
    abnormal`` when that owner is gone, including after its identifier was
    reused, and no terminal record was published. A heartbeat that names this
    Worker adds ``heartbeat_at``, the last moment it held the execution.
    """
    activity = "abnormal"
    if ownership_is_held(session_directory, mapping["worker_pid"]):
        activity = "unreachable"
    heartbeat = read_heartbeat(session_directory)
    if heartbeat is not None and heartbeat["worker_pid"] == mapping["worker_pid"]:
        return {"activity": activity, "heartbeat_at": heartbeat["updated_at"]}
    return {"activity": activity}


def _operation_total(mapping: Mapping[str, Any]) -> int:
    """Return one Session's operation count from its selected Runtime Adapter.

    The selected Runtime Adapter interprets its own native records, so this
    count stays Runtime-specific without status reaching into any one
    Runtime's event shapes. A Runtime whose Adapter cannot be selected is
    reported as unsupported for this alias; a record the Adapter cannot read
    remains a diagnostic failure rather than a successful count of zero.
    """
    try:
        adapter = runtime_adapter.select_runtime_adapter(mapping["runtime"])
        return adapter.operation_total(
            Path(mapping["trace_file"]), mapping["session"]
        )
    except RuntimeAdapterError as error:
        if error.code == "RUNTIME_UNSUPPORTED":
            raise RunnerError("RUNTIME_UNSUPPORTED", error.message) from error
        raise _diagnostic_failure() from error


def _commit_diff(worktree: Path, baseline: str, candidate: str) -> Dict[str, Any]:
    """Read one resulting Git change without recording a diagnostic."""

    try:
        repository = SourceRepository.from_root(worktree)
        resolved_baseline = repository.resolved_commit(baseline)
        resolved_candidate = repository.resolved_commit(candidate)
        entries = repository.diff_numstat(resolved_baseline, resolved_candidate)
        files = [_numstat_file(entry) for entry in entries.split(b"\0") if entry]
    except (GitRepositoryError, UnicodeError, ValueError) as error:
        raise _diagnostic_failure() from error
    return {
        "baseline": resolved_baseline,
        "candidate": resolved_candidate,
        "files": files,
    }


def _numstat_file(entry: bytes) -> Dict[str, Any]:
    additions, deletions, path = entry.split(b"\t", maxsplit=2)
    return {
        "path": path.decode(errors="replace"),
        "additions": None if additions == b"-" else int(additions),
        "deletions": None if deletions == b"-" else int(deletions),
    }


@contextmanager
def one_retained_scan() -> Iterator[None]:
    """Share one scan of the retained Session records across one enumeration.

    Every alias without an active directory is otherwise resolved by its own
    scan of all Task Traces, so a whole-project view costs one scan per
    retained Session. The shared result lives only for this call's context.
    """
    if _retained_scan.get() is not None:
        yield
        return
    token = _retained_scan.set({})
    try:
        yield
    finally:
        _retained_scan.reset(token)


def _retained_entries(runner_directory: Path) -> tuple[list[Path], dict[str, Path]]:
    """Return retained Session directories and a first-match alias index."""
    from graphtraj.configuration.project_configuration import load_project_configuration
    from graphtraj.workspace.runner_project import discover_project_root

    shared = _retained_scan.get()
    if shared is not None and runner_directory in shared:
        return shared[runner_directory]
    try:
        configuration = load_project_configuration(discover_project_root(runner_directory))
    except (OSError, ValueError, RunnerError):
        return [], {}
    directories = [
        directory
        for directory in (configuration.state / "tasks").glob("*/teams/*/traces/*/runner")
        if (directory / "session.yml").is_file()
    ]
    index: dict[str, Path] = {}
    for directory in directories:
        index.setdefault(directory.parent.name, directory)
    result = (directories, index)
    if shared is not None:
        shared[runner_directory] = result
    return result


def retained_session_directories(runner_directory: Path) -> list[Path]:
    """Locate retired Session records within the existing durable Task Traces."""
    return _retained_entries(runner_directory)[0]


def session_record_directory(runner_directory: Path, alias: str) -> Path:
    """Resolve an active entity or its retained Trace records without a new registry.

    Retirement moves these three records away and a late write never creates
    them, so a directory lacking all of them cannot hide a retained record. One
    with no retained record is an allocation and still resolves here.
    """
    active = runner_directory / "sessions" / alias
    if any(os.path.lexists(active / name) for name in ("mapping.yml", "session.yml", "launch.yml")):
        return active
    return _retained_entries(runner_directory)[1].get(alias, active)


def read_alias_mapping(
    runner_directory: Path, alias: str
) -> Tuple[Dict[str, Any], Path]:
    """Read a Session record and require the complete current execution identity."""
    mapping, session_directory = _read_alias_record(runner_directory, alias)
    if not _valid_mapping(mapping, alias):
        raise _invalid_mapping()
    return mapping, session_directory


def _read_alias_record(
    runner_directory: Path,
    alias: str,
    *,
    session_directory: Path | None = None,
) -> Tuple[Any, Path]:
    """Read retained ownership without interpreting its execution schema."""
    if not ALIAS.fullmatch(alias):
        raise _alias_not_found()
    session_root = runner_directory / "sessions"
    if session_directory is None:
        session_directory = session_record_directory(runner_directory, alias)
    mapping_file = session_directory / "mapping.yml"
    if session_root.is_symlink():
        raise _invalid_mapping()
    if not os.path.lexists(str(session_directory)):
        raise _alias_not_found()
    if session_directory.is_symlink() or not session_directory.is_dir():
        raise _invalid_mapping()
    if mapping_file.is_symlink():
        raise _invalid_mapping()
    session_file = session_directory / "session.yml"
    if not mapping_file.is_file() and session_file.is_symlink():
        raise _invalid_mapping()
    try:
        if mapping_file.is_file():
            mapping = yaml.safe_load(mapping_file.read_text(encoding="utf-8"))
        else:
            record = yaml.safe_load(session_file.read_text(encoding="utf-8"))
            mapping = record["retirement"]["mapping"]
    except (OSError, UnicodeError, KeyError, TypeError, yaml.YAMLError) as error:
        raise _invalid_mapping() from error
    return mapping, session_directory


def is_session_mapping(mapping: Mapping[str, Any]) -> bool:
    return "run_id" not in mapping and SESSION_MAPPING_FIELDS.issubset(mapping)


def is_legacy_hosted_mapping(mapping: object) -> bool:
    """Whether a value is the withdrawn hosted Main/checker mapping shape.

    The withdrawn implementation marked those records ``hosted`` with a
    ``purpose`` and never wrote the complete current execution schema, so the
    schema test distinguishes them from a current record without guessing.
    """
    return (
        isinstance(mapping, dict)
        and mapping.get("hosted") is True
        and mapping.get("purpose") in {"main", "checker"}
        and not is_session_mapping(mapping)
    )


def read_active_legacy_hosted_mapping(
    runner_directory: Path, alias: str
) -> Dict[str, Any] | None:
    """Read a withdrawn hosted record's active mapping, or return ``None``.

    Every other alias, including a record whose active mapping is already
    removed, keeps the existing path unchanged.
    """
    if LEGACY_HOSTED_ALIAS.fullmatch(alias) is None:
        return None
    if not (session_record_directory(runner_directory, alias) / "mapping.yml").is_file():
        return None
    try:
        mapping, _ = _read_alias_record(runner_directory, alias)
    except RunnerError:
        return None
    return mapping if is_legacy_hosted_mapping(mapping) else None


def read_retired_legacy_hosted_mapping(
    runner_directory: Path, alias: str
) -> Dict[str, Any] | None:
    """Read a retired withdrawn hosted record's retained mapping, or ``None``.

    Retirement keeps the original mapping as evidence, so an alias query
    reports the record as retired instead of an invalid active mapping.
    """
    if LEGACY_HOSTED_ALIAS.fullmatch(alias) is None:
        return None
    session_directory = session_record_directory(runner_directory, alias)
    if (session_directory / "mapping.yml").is_file():
        return None
    try:
        record = yaml.safe_load((session_directory / "session.yml").read_text(encoding="utf-8"))
        mapping = record["retirement"]["mapping"]
    except (OSError, UnicodeError, KeyError, TypeError, yaml.YAMLError):
        return None
    return mapping if is_legacy_hosted_mapping(mapping) else None


def _valid_mapping(mapping: object, alias: str) -> bool:
    if not isinstance(mapping, dict):
        return False
    return is_session_mapping(mapping) and _valid_session_mapping(mapping, alias)


def _valid_session_mapping(mapping: Dict[str, Any], alias: str) -> bool:
    if mapping["alias"] != alias:
        return False
    string_fields = SESSION_MAPPING_FIELDS - {
        "team_generation", "parent", "worker_pid", "runtime_pid"
    }
    if any(
        not isinstance(mapping[field], str) or not mapping[field]
        for field in string_fields
    ):
        return False
    if mapping["parent"] is not None and not isinstance(mapping["parent"], str):
        return False
    if "last_outcome" in mapping and (
        not isinstance(mapping["last_outcome"], str)
        or mapping["last_outcome"] not in TERMINAL_OUTCOMES
    ):
        return False
    return (
        isinstance(mapping["team_generation"], int)
        and not isinstance(mapping["team_generation"], bool)
        and mapping["team_generation"] > 0
        and all(
            isinstance(mapping[field], int)
            and not isinstance(mapping[field], bool)
            and mapping[field] > 0
            for field in ("worker_pid", "runtime_pid")
        )
    )


def read_execution_result(turn_file: Path) -> dict:
    """Read a valid retained outcome without claiming termination was confirmed."""
    if turn_file.is_symlink() or not turn_file.is_file():
        raise _invalid_activity()
    try:
        turn = yaml.safe_load(turn_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise _invalid_activity() from error
    if (
        not isinstance(turn, dict)
        or not isinstance(turn.get("outcome"), str)
        or turn["outcome"] not in TERMINAL_OUTCOMES
    ):
        raise _invalid_activity()
    return turn


def read_terminal_outcome(turn_file: Path) -> str:
    """Require original terminal evidence or a separately retained confirmation."""
    turn = read_execution_result(turn_file)
    if turn.get('terminal_confirmed') is False:
        try:
            directory = turn_file.parent
            alias = directory.parent.name if directory.name == 'runner' else directory.name
            runner = discover_runner_directory(discover_project_root(directory))
            mapping, _ = read_alias_mapping(runner, alias)
            receipt_file = directory / f"terminal-confirmation-{mapping['execution_id']}.yml"
            if receipt_file.parent != directory or receipt_file.is_symlink():
                raise ValueError('Invalid confirmation path')
            receipt = yaml.safe_load(receipt_file.read_text())
            if (not isinstance(receipt, dict) or receipt.get('terminal_confirmed') is not True
                    or receipt.get('execution_sha256') != hashlib.sha256(turn_file.read_bytes()).hexdigest()
                    or any(receipt.get(key) != mapping[key] for key in
                           ('session', 'execution_id', 'worker_pid', 'runtime_pid'))):
                raise ValueError('Confirmation does not match this execution')
        except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
            raise _invalid_activity() from error
    return turn['outcome']


def _retained_activity(mapping: dict, directory: Path) -> dict:
    """Expose unconfirmed failures without treating them as an idle execution."""
    turn_file = directory / 'execution.yml'
    turn = read_execution_result(turn_file)
    try:
        outcome = read_terminal_outcome(turn_file)
    except RunnerError:
        if turn.get('terminal_confirmed') is not False:
            raise
        return {**_unresponsive_status(mapping, directory), 'last_outcome': turn['outcome'],
                'terminal_confirmed': False}
    return {'activity': 'idle', 'last_outcome': outcome}


def _authority_denied() -> RunnerError:
    return RunnerError(
        "authority-denied",
        "Only the target's direct parent may control this Session.",
    )


def _replacement_denied() -> RunnerError:
    return RunnerError(
        "authority-denied",
        "Only the target's direct parent may replace it; this caller did not "
        "receive the Runtime's approval for this replacement.",
    )


def _alias_not_found() -> RunnerError:
    return RunnerError("alias-not-found", "The requested Agent alias was not found.")


def _invalid_mapping() -> RunnerError:
    return RunnerError(
        "operation-failed", "The requested Agent alias mapping is invalid."
    )


def _invalid_activity() -> RunnerError:
    return RunnerError(
        "operation-failed",
        "The requested Agent alias has no valid Runtime execution or terminal outcome.",
    )


def _diagnostic_failure() -> RunnerError:
    return RunnerError(
        "operation-failed", "The requested Session diagnostics could not be read."
    )
