"""Retire stopped task members without deleting their Session evidence."""

from __future__ import annotations

from pathlib import Path
import time

import yaml

from graphtraj.execution.runner_heartbeat import execution_start_lock, ownership_is_held
from graphtraj.execution.runner_io import write_yaml_durably
from graphtraj.execution.runner_models import Project, RunnerError
from graphtraj.execution.approved_recovery import review_proposal
from graphtraj.execution.runner_status import (
    _read_alias_record, _recorded_sessions, _terminal_unestablished_launch,
    _unestablished_root_launch, _unstarted_allocation, caller_alias, is_direct_owner,
    read_active_legacy_hosted_mapping, read_alias_mapping,
    read_retired_legacy_hosted_mapping, require_stopped_subtree,
    retained_session_directories, session_record_directory,
)
from graphtraj.graph.delivery_state import (
    RESULT_DECISION_EVENTS, apply_delivery_state_request, read_team,
)
from graphtraj.graph.delivery_worldline import read_worldline
from graphtraj.graph.task_graph import UnknownTask, _load_task_state
from graphtraj.workspace.runner_project import discover_project

# Longer than a Worker's end needs: its close, then one parent delivery window.
WORKER_EXIT_SECONDS = 30.0


def _main_continuity_references(runner_directory: Path, session: str) -> bool:
    """Whether ``main-sessions/continuity.jsonl`` names ``session`` (fail-closed if unreadable)."""
    path = runner_directory / "main-sessions" / "continuity.jsonl"
    if not path.exists() and not path.is_symlink():
        return False
    if path.is_symlink() or not path.is_file():
        return True
    try:
        from graphtraj.execution.main_continuity import claims

        return any(
            isinstance(claim, dict) and claim.get("session") == session
            for claim in claims(runner_directory)
        )
    except (OSError, UnicodeError, ValueError):
        return True


def _cleanup_retired_native_session(
    runner_directory: Path,
    runtime: object,
    session: object,
    *,
    cwd: object = None,
    project_root: Path | None = None,
) -> None:
    """Best-effort native Runtime cleanup after durable retirement is recorded.

    Uses ``graftling.cleanup_native_session`` (PUBLIC_API.md §1.3). Never
    touches any session referenced by Main associations or continuity claims,
    never deletes GraphTraj Traces or graftling Session v5 archives, and never
    fails retirement.
    """
    if not isinstance(runtime, str) or not runtime or not isinstance(session, str) or not session:
        return
    if _main_association_references(runner_directory, session) or _main_continuity_references(
        runner_directory, session
    ):
        return

    from graftling import cleanup_native_session

    work_dir = Path(cwd) if isinstance(cwd, str) and cwd else None
    extra: dict[str, object] = {}
    if runtime == "antigravity":
        from graphtraj.runtimes.antigravity.host import (
            active_conversation_service,
            cleanup_endpoint_kwargs,
        )

        extra = cleanup_endpoint_kwargs(
            cleanup_native_session,
            active_conversation_service(project_root),
        )
    try:
        cleanup_native_session(runtime, session, cwd=work_dir, **extra)
    except Exception:
        pass


def _prepare_retirement(
    alias: str, cwd: Path, *, replacement: dict | None = None,
) -> tuple[Project, dict | None, dict | None]:
    """Validate retirement preconditions without side effects; return ``(project, legacy, proposal)``."""
    project = discover_project(cwd, require_clean_integration=False)
    legacy = read_active_legacy_hosted_mapping(project.runner_directory, alias)
    if legacy is None:
        # A record already retired by this branch reports the same result again.
        legacy = read_retired_legacy_hosted_mapping(project.runner_directory, alias)
    if legacy is not None:
        if replacement is not None:
            raise RunnerError(
                'unsupported-operation', 'A withdrawn hosted record cannot be replaced.')
        mapping = legacy
        directory = session_record_directory(project.runner_directory, alias)
    else:
        mapping, directory = read_alias_mapping(project.runner_directory, alias)
        require_stopped_subtree(project.runner_directory, alias)
        _require_no_undecided_submission(project, alias)
    caller = caller_alias(project.runner_directory)
    proposal = None
    if not is_direct_owner(caller, mapping, runner_directory=project.runner_directory):
        from graphtraj.runtimes.replacement import caller_runtime

        from graphtraj.execution.runner_status import caller_runtime_name

        runtime = caller_runtime_name(project.runner_directory, caller) or caller_runtime()
        # Keep the supported Runtime with no approval mechanism distinct from
        # an unavailable or refusing selected reviewer.
        if runtime != 'pi':
            retired = bool(yaml.safe_load((directory / 'session.yml').read_text()).get('retirement'))
            proposal = {
                'request': {'operation': 'replace' if replacement is not None else 'retire',
                            'alias': alias,
                            **({'registration': replacement} if replacement is not None else {})},
                'before': {'mapping': None if retired else mapping, 'retired': retired},
                'after': {'mapping': None, 'retired': True,
                          **({'registration': replacement} if replacement is not None else {})},
                'caller': caller, 'parent': mapping.get('parent'),
                'preserved': ['Session', 'Trace', 'parent relationships', 'Worktree'],
            }
    return project, legacy, proposal


def preview_retirement_proposal(alias: str, cwd: Path, *, replacement: dict | None = None) -> dict | None:
    """Return the exact reviewed retirement or replacement proposal without side effects, or ``None``."""
    return _prepare_retirement(alias, cwd, replacement=replacement)[2]


def retire_session(alias: str, cwd: Path, *, replacement: dict | None = None) -> dict:
    """Review and retire a stopped member inside this public operation.

    The replacement caller supplies its concrete registration as part of the
    same review. This context is not a public tool argument or approval flag.
    A withdrawn hosted Main/checker record takes the limited legacy branch;
    every current record keeps the existing path unchanged.
    """
    project, legacy, proposal = _prepare_retirement(alias, cwd, replacement=replacement)
    reviewed = None
    if proposal is not None:
        if review_proposal(proposal, cwd, project.runner_directory) != {'decision': 'accept'}:
            raise RunnerError('retirement-denied', 'Retirement was not approved; no retirement was applied.')
        reviewed = proposal['before']['mapping']
    if legacy is not None:
        return _retire_legacy_session(alias, cwd, reviewed)
    return _retire_session(alias, cwd, reviewed)


def _require_reviewed(mapping: dict, reviewed: dict | None) -> None:
    """Refuse a retirement whose Session changed after its review; nothing is applied."""
    if reviewed is not None and mapping != reviewed:
        raise RunnerError('retirement-stale', 'This Agent changed during its review; '
                          'no retirement was applied. Repeating the same call shows the dialog again.')


def _retire_session(alias: str, cwd: Path, reviewed: dict | None = None) -> dict:
    """Check the stopped subtree under the existing startup lock, then retire."""
    project = discover_project(cwd, require_clean_integration=False)
    wait_for_worker_exit(project.runner_directory, alias)
    with execution_start_lock(project.runner_directory):
        _require_reviewed(read_alias_mapping(project.runner_directory, alias)[0], reviewed)
        return retire_stopped_session(project, alias)


def wait_for_worker_exit(runner_directory: Path, alias: str) -> None:
    """Give a stopped Session's Worker time to finish writing into its directory.

    An interrupted execution reads as idle before its Worker has written
    ``execution.yml`` and told the parent. The wait stays outside the startup
    lock, and a caller waits before taking the Session's input lock, because
    that delivery or a Driver's results turn can need them. The caller
    rechecks under them.
    """
    mapping, directory = read_alias_mapping(runner_directory, alias)
    deadline = time.monotonic() + WORKER_EXIT_SECONDS
    while ownership_is_held(directory, mapping["worker_pid"]) and time.monotonic() < deadline:
        time.sleep(0.05)


def _retire_legacy_session(alias: str, cwd: Path, reviewed: dict | None = None) -> dict:
    """Retire a withdrawn hosted record under the existing startup lock."""
    project = discover_project(cwd, require_clean_integration=False)
    mapping = read_active_legacy_hosted_mapping(project.runner_directory, alias)
    if mapping is None:
        mapping = read_retired_legacy_hosted_mapping(project.runner_directory, alias)
    if mapping is None:
        raise RunnerError('operation-failed', 'The requested Agent alias mapping is invalid.')
    with execution_start_lock(project.runner_directory):
        _require_reviewed(mapping, reviewed)
        return retire_legacy_hosted_session(project, alias, mapping)


def retire_legacy_hosted_session(project: Project, alias: str, mapping: dict) -> dict:
    """Retire a withdrawn hosted Main/checker mapping that is proven unused.

    The implementation that registered these mappings was withdrawn, so the
    record is not a current Runner identity. Retirement is fail-closed: it
    proceeds only while every condition holds, and any unmet or unverifiable
    condition leaves all records untouched and names the reason. It reuses the
    existing evidence mechanism, so it removes only the active mapping while
    the record keeps its native evidence, and it never signals a process or a
    native Session.
    """
    runner_directory = project.runner_directory
    directory        = session_record_directory(runner_directory, alias)
    reasons: list[str] = []

    # A live owner process still uses this record, so it is not obsolete.
    worker_pid  = mapping.get('worker_pid')
    runtime_pid = mapping.get('runtime_pid')
    if not _positive_int(worker_pid) or not _positive_int(runtime_pid):
        reasons.append('owner-process-unknown')
    elif _owner_processes_alive(worker_pid, runtime_pid):
        reasons.append('owner-process-alive')

    # Current Main integration stays in main-sessions records; a recorded
    # native Session one still references blocks this retirement.
    session = mapping.get('session')
    if session is not None and _main_association_references(runner_directory, session):
        reasons.append('main-association-active')

    # Another current record that names this alias as its parent still depends
    # on it. A record that already retired keeps its historical parent without
    # blocking, and an unreadable or unparented record cannot prove exclusion.
    descendant, unknown = _descendant_state(runner_directory, alias)
    if unknown:
        reasons.append('descendant-state-unknown')
    elif descendant is not None:
        reasons.append('descendant-record-present:' + descendant)

    if reasons:
        raise RunnerError(
            'retirement-refused',
            'The withdrawn hosted record cannot be retired: ' + ', '.join(reasons) + '.',
        )

    # Reuse the existing evidence mechanism: retire the active mapping in place
    # and keep the original mapping as evidence. This record owns no Trace
    # directory, so it is not relocated.
    record_file = directory / 'session.yml'
    record = yaml.safe_load(record_file.read_text(encoding='utf-8'))
    if not isinstance(record, dict):
        raise RunnerError(
            'retirement-refused', 'The withdrawn hosted record cannot be read.')
    if record.get('retirement') is None:
        write_yaml_durably(
            record_file, {**record, 'retirement': {'member': None, 'mapping': mapping}})
    (directory / 'mapping.yml').unlink(missing_ok=True)
    if mapping.get('purpose') == 'checker':
        _cleanup_retired_native_session(
            runner_directory,
            mapping.get('runtime'),
            session,
            cwd=mapping.get('worktree_path'),
            project_root=project.harness_root,
        )
    return {'alias': alias, 'retire_status': 'retired', 'member': None,
            'session': session, 'team_ordinal': None,
            'worktree_path': mapping.get('worktree_path')}


def _positive_int(value: object) -> bool:
    """Whether a value is a usable positive process identifier."""
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _owner_processes_alive(worker_pid: int, runtime_pid: int) -> bool:
    """Whether either recorded owner process identifier still resolves.

    Reuses the existing cleanup probe. Imported here because cleanup already
    imports this module at load time.
    """
    from graphtraj.execution.runner_cleanup import _process_alive

    return _process_alive(worker_pid) or _process_alive(runtime_pid)


def _main_association_references(runner_directory: Path, session: str) -> bool:
    """Whether any current Main association records this native Session."""
    main_root = runner_directory / 'main-sessions'
    records = [*main_root.glob('*/session.yml'), *main_root.glob('*/checks/*/session.yml')]
    for record_file in records:
        try:
            record = yaml.safe_load(record_file.read_text(encoding='utf-8'))
        except (OSError, UnicodeError, yaml.YAMLError):
            # An unreadable Main association cannot prove exclusion.
            return True
        if isinstance(record, dict) and record.get('session') == session:
            return True
    return False


def _record_is_retired(directory: Path) -> bool:
    """Whether a record's active mapping is gone and its retirement is retained.

    Retirement removes only the active mapping, so a record that still has a
    mapping is current whatever directory it was read from; the retained
    retirement marker proves the retired state instead of the location.
    """
    if (directory / 'mapping.yml').is_file():
        return False
    try:
        record = yaml.safe_load((directory / 'session.yml').read_text(encoding='utf-8'))
    except (OSError, UnicodeError, yaml.YAMLError):
        return False
    return bool(isinstance(record, dict) and record.get('retirement'))


def _descendant_state(runner_directory: Path, alias: str) -> tuple[str | None, bool]:
    """Return the first current record naming this alias as parent, and uncertainty.

    The scan mirrors the stopped-subtree check: an allocation that never
    established an identity is skipped, a record that already retired keeps its
    historical parent without blocking, and an unreadable or unparented record
    cannot prove exclusion and is reported as unknown.
    """
    session_root = runner_directory / 'sessions'
    if session_root.is_symlink() or not session_root.is_dir():
        return None, False
    entries = list(session_root.iterdir()) + retained_session_directories(runner_directory)
    for path in entries:
        name = path.parent.name if path.name == 'runner' else path.name
        if name == alias:
            continue
        if not path.is_dir() and not path.is_symlink():
            continue
        if (_unstarted_allocation(path) or _terminal_unestablished_launch(path)
                or _unestablished_root_launch(path)):
            continue
        try:
            record, directory = _read_alias_record(runner_directory, name)
        except RunnerError:
            return None, True
        if not isinstance(record, dict) or 'parent' not in record:
            return None, True
        if record['parent'] == alias and not _record_is_retired(directory):
            return name, False
    return None, False


def _require_no_undecided_submission(project: Project, alias: str) -> None:
    """Refuse retirement when ``alias`` or a descendant holds an undecided submission.

    Inspects every active Team current-Round ``result-submitted`` event owned
    by ``alias`` or any member in its descendant subtree (``parent`` chain).
    Called both before any review dialog and again under ``execution_start_lock``
    so a concurrent submission cannot slip between preflight and retirement.
    """
    state_directory = getattr(project, "state_directory", None)
    harness_root    = getattr(project, "harness_root", None)
    if state_directory is None or harness_root is None:
        return

    records, _ = _recorded_sessions(project.runner_directory)
    if alias not in records:
        records[alias] = read_alias_mapping(project.runner_directory, alias)[0]

    subtree: list[tuple[str, dict]] = []
    pending = [alias]
    seen: set[str] = set()
    while pending:
        current = pending.pop(0)
        if current in seen:
            continue
        seen.add(current)
        current_mapping = records.get(current)
        if current_mapping is None:
            continue
        subtree.append((current, current_mapping))
        pending.extend(
            sorted(
                name
                for name, child in records.items()
                if child.get("parent") == current and name not in seen
            )
        )

    events  = read_worldline(project.state_directory, project.harness_root)
    decided = {
        event.get("submission_id")
        for event in events
        if event["event"] in RESULT_DECISION_EVENTS
    }
    team_cache: dict[tuple[str, int], dict | None] = {}

    for member_alias, member_mapping in subtree:
        task_id         = member_mapping.get("task_id")
        team_generation = member_mapping.get("team_generation")
        if not isinstance(task_id, str) or not isinstance(team_generation, int):
            continue
        cache_key = (task_id, team_generation)
        if cache_key not in team_cache:
            try:
                task_directory, task = _load_task_state(
                    project.state_directory / "tasks", task_id,
                )
            except UnknownTask:
                team_cache[cache_key] = None
            else:
                team_file = (
                    task_directory / "teams" / str(team_generation) / "team.yml"
                )
                if (
                    not task["active"]
                    or task["active_team_ordinal"] != team_generation
                    or not team_file.is_file()
                ):
                    team_cache[cache_key] = None
                else:
                    team = read_team(team_file)
                    team_cache[cache_key] = team if team["status"] == "active" else None

        active_team = team_cache[cache_key]
        if active_team is None:
            continue

        submissions = [
            event
            for event in events
            if event["event"] == "result-submitted"
            and event.get("task_id") == task_id
            and event.get("team_ordinal") == team_generation
            and event.get("round") == active_team["current_round"]
        ]
        if not submissions:
            continue
        latest = submissions[-1]
        if (
            latest.get("alias") == member_alias
            and latest.get("session") == member_mapping.get("session")
            and latest["event_id"] not in decided
        ):
            submission_id = latest["event_id"]
            subject = (
                f"undecided submission {submission_id}"
                if member_alias == alias
                else f"descendant {member_alias} holds undecided submission {submission_id}"
            )
            raise RunnerError(
                "undecided-submission",
                f"Cannot retire {alias}: {subject} for Task {task_id}. "
                "The direct parent must call decide_result (accepted or rejected) "
                "before retiring or replacing this member.",
            )


def retire_stopped_session(project: Project, alias: str) -> dict:
    """Retire an authorized member while the caller holds the startup lock.

    The Runtime Session record retains the complete last Runner binding before
    its active mapping is removed. Launch inputs, native records, results and
    Trace paths stay intact. Descendants keep their original parent and cannot
    start work through a retired ancestor.
    """
    mapping, directory = read_alias_mapping(project.runner_directory, alias)
    require_stopped_subtree(project.runner_directory, alias)

    # The record moves next, so a Worker still writing would lose its directory.
    if ownership_is_held(directory, mapping["worker_pid"]):
        raise RunnerError(
            "replacement-not-stopped",
            f"The Worker of {alias} is still finishing; no retirement was applied. Repeat the call.",
        )
    _require_no_undecided_submission(project, alias)

    record_file = directory / "session.yml"
    record = yaml.safe_load(record_file.read_text())
    retirement = record.get("retirement")
    task_directory, task = _load_task_state(project.state_directory / "tasks", mapping["task_id"])
    team_file = task_directory / "teams" / str(mapping["team_generation"]) / "team.yml"
    team = read_team(team_file)
    member = next((name for name, entry in team["members"].items()
                   if entry["session_ref"] == alias), None)
    if retirement is None:
        retirement = {"member": member, "mapping": mapping}
        write_yaml_durably(record_file, {**record, "retirement": retirement})
    (directory / "mapping.yml").unlink(missing_ok=True)
    retained_directory = Path(mapping["trace_file"]).parent / "runner"
    if directory != retained_directory:
        directory.rename(retained_directory)
        directory = retained_directory
        record_file = directory / "session.yml"
    if (member is not None and task["active_team_ordinal"] == mapping["team_generation"]
            and team["status"] == "active"):
        cause = next(event["event_id"] for event in reversed(
            read_worldline(project.state_directory, project.harness_root)
        ) if event.get("task_id") == mapping["task_id"])
        request = {
            "phase": "retire-member", "task_id": mapping["task_id"],
            "member": member, "session_ref": alias,
            "caused_by_event_ids": [cause],
            "evidence_refs": [record_file.relative_to(project.harness_root).as_posix()],
        }
        apply_delivery_state_request(project.state_directory, project.harness_root, request, request)
    _cleanup_retired_native_session(
        project.runner_directory,
        mapping.get("runtime"),
        mapping.get("session"),
        cwd=mapping.get("worktree_path"),
        project_root=project.harness_root,
    )
    return {"alias": alias, "retire_status": "retired", "member": retirement["member"],
            "session": mapping["session"], "team_ordinal": mapping["team_generation"],
            "worktree_path": mapping["worktree_path"]}
