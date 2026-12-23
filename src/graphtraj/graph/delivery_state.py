"""Strict Delivery State requests for Task and Team semantic state."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Mapping

import yaml

from graphtraj.configuration.project_roles import ROLE_REFERENCE
from graphtraj.graph.delivery_worldline import (
    _read_shards,
    _validate_evidence,
    append_project_worldline_event,
    read_worldline,
)
from graphtraj.execution.runner_io import write_yaml_durably, _sync_directory
from graphtraj.execution.runner_models import RunnerError
from graphtraj.execution.runner_status import (
    NativeCaller,
    caller_alias,
    read_alias_mapping,
    require_task_authority,
)
from graphtraj.workspace.git_repository import is_full_commit_oid, repository_object_format
from graphtraj.workspace.runner_project import discover_runner_directory, run_git
from graphtraj.graph.task_graph import _TRANSITIONS, UnknownTask, _load_task_state
from graphtraj.graph.task_protocol import execution_record


_COMMON = {"phase", "task_id", "caused_by_event_ids", "evidence_refs"}

# Worldline events that record a parent's decision on one result submission.
RESULT_DECISION_EVENTS = frozenset({"team-round-accepted", "team-round-implementation-rejected"})


class StaleDeliverySnapshot(ValueError):
    """The Task or Team changed between a request's read and its Worldline lock.

    The request was derived from ``task.yml``/``team.yml`` contents that another
    transition rewrote before this one took the Project Worldline lock. Nothing
    was written. A caller that derived its request from those files may rebuild
    it from the current state; the check itself keeps lost updates out.
    """


def current_result_rework_cause(
    events: list[dict[str, Any]],
    task: Mapping[str, Any],
    team: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Return a rejection or explicit reopening until result work consumes it.

    Member and unrelated facts do not change a decision. A later submission,
    decision or rework transition does; never search past one for an old rejection.
    """
    for event in reversed(events):
        if event["event"] == "task-graph-revised" and task["task_id"] in event.get("reopened_task_ids", []):
            reopened = event.get("reopened_results", {}).get(task["task_id"], {})
            if (reopened.get("team_ordinal") == task["active_team_ordinal"]
                    and reopened.get("candidate") == task["current_candidate"]):
                return event
            return None
        if (event.get("task_id") != task["task_id"]
                or event.get("team_ordinal") != task["active_team_ordinal"]):
            continue
        if event["event"] not in {
            "result-submitted", "team-round-accepted",
            "team-round-implementation-rejected", "team-round-rework-started",
        }:
            continue
        if (event["event"] == "team-round-implementation-rejected"
                and event.get("team_round") == team["current_round"]):
            return event
        return None
    return None


# Fields each Delivery State request phase carries.
_PHASE_FIELDS = {
    "start": _COMMON | {"worktree", "branch", "members"},
    "member": _COMMON | {"member", "role", "session_ref"},
    "final": _COMMON | {"candidate", "decision", "submission_id", "reason"},
    "rework": _COMMON,
    "retiring": _COMMON | {"actor"},
    "retired": _COMMON | {"session_ref", "trace_ref"},
    "retire-member": _COMMON | {"member", "session_ref"},
    "replace-member": _COMMON | {"member", "role", "session_ref"},
}


def delivery_request_errors(request: Any, facts: Any, path: str) -> list[dict[str, str]]:
    """Return every problem of a Delivery State request itself as ``{"path", "reason"}`` (556).

    ``path`` names the arguments object holding ``request`` and ``facts``.
    Nothing here reads Task or Team state.
    """
    if not isinstance(request, dict):
        return [{"path": f"{path}.request", "reason": "must be a mapping"}]

    errors = []
    if request != facts:
        errors.append({"path": f"{path}.facts", "reason": "Delivery State request differs from authoritative facts"})
    phase = request.get("phase")
    if not isinstance(phase, str) or phase not in _PHASE_FIELDS:
        errors.append({"path": f"{path}.request.phase", "reason": f"must be one of {sorted(_PHASE_FIELDS)}"})
    else:
        for field in sorted(_PHASE_FIELDS[phase] - set(request)):
            errors.append({"path": f"{path}.request.{field}", "reason": f"required for phase {phase}"})
        for field in sorted(set(request) - _PHASE_FIELDS[phase]):
            errors.append({"path": f"{path}.request.{field}", "reason": f"not valid for phase {phase}"})
    for field in ("caused_by_event_ids", "evidence_refs"):
        if field not in request:
            continue
        try:
            _validate_string_list(request, field, empty=False)
        except ValueError:
            errors.append({"path": f"{path}.request.{field}",
                           "reason": "must be a nonempty list of unique nonempty strings"})
    return errors


def apply_delivery_state_request(
    state_directory: Path,
    harness_root: Path,
    request: Mapping[str, Any],
    authoritative_facts: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate one Agent request and commit state with its causal event."""

    if (
        not isinstance(request, dict)
        or not isinstance(authoritative_facts, dict)
        or request != authoritative_facts
    ):
        raise ValueError("Delivery State request differs from authoritative facts")
    phase = request.get("phase")
    allowed = {
        "start": _COMMON | {"worktree", "branch", "members"},
        "member": _COMMON | {"member", "role", "session_ref"},
        "final": _COMMON | {"candidate", "decision", "submission_id", "reason"},
        "rework": _COMMON,
        "retiring": _COMMON | {"actor"},
        "retired": _COMMON | {"session_ref", "trace_ref"},
        "retire-member": _COMMON | {"member", "session_ref"},
        "replace-member": _COMMON | {"member", "role", "session_ref"},
    }
    if (
        not isinstance(phase, str)
        or phase not in allowed
        or set(request) != allowed[phase]
    ):
        raise ValueError("Delivery State request has an invalid schema")
    _validate_string_list(request, "caused_by_event_ids", empty=False)
    _validate_string_list(request, "evidence_refs", empty=False)

    tasks = state_directory / "tasks"
    task_id = request["task_id"]
    try:
        task_directory, task = _load_task_state(tasks, task_id)
    except UnknownTask:
        raise ValueError("Delivery State request names an unknown Task") from None
    if phase in {"start", "final", "rework"} and not task["active"]:
        raise ValueError("Delivery requires an active Task")
    if phase == "start" and task["status"] == "integrated":
        raise ValueError("Completed tasks must explicitly reopen through task-graph revision")
    ordinal = task["active_team_ordinal"] or 1
    replacing = False
    if phase == "start" and task["active_team_ordinal"] is not None:
        previous = read_team(task_directory / "teams" / str(ordinal) / "team.yml")
        if previous["status"] != "retired":
            raise ValueError("The previous Team must be retired before replacement")
        ordinal += 1
        replacing = True
    team_directory = task_directory / "teams" / str(ordinal)
    team_file = team_directory / "team.yml"
    original_task = (task_directory / "task.yml").read_bytes()
    original_team = team_file.read_bytes() if team_file.is_file() else None
    team_directory_existed = team_directory.exists()
    task_update = dict(task)
    team_update: dict[str, Any] | None = None
    close_round = False
    open_round = False
    round_ordinal = 1

    if phase == "start":
        if (
            not replacing and (task["status"] not in {"pending", "ready"}
            or task["active_team_ordinal"] is not None
            or task["current_candidate"] is not None)
            or team_file.exists()
        ):
            raise ValueError("Task cannot start Team generation 1")
        # Retained callers may still supply empty seats. Persist actual members only.
        members = {
            name: member for name, member in _validate_members(request["members"]).items()
            if member["session_ref"] is not None
        }
        if not members:
            raise ValueError("Team start must identify at least one actual Session")
        worktree = _validate_worktree(harness_root, request["worktree"])
        if request["branch"] != "agent/{0}-{1}".format(
            task_id, task["task_name"]
        ):
            raise ValueError("Delivery State request has an invalid branch")
        task_update.update(
            status="implementing" if replacing else _transition(task, "implementing"),
            active_team_ordinal=ordinal,
            current_candidate=None,
            worktree=worktree,
            branch=request["branch"],
        )
        if replacing and (worktree != task["worktree"] or request["branch"] != task["branch"]):
            raise ValueError("A replacement Team must reuse the Task Worktree and branch")
        kind = "team-replaced" if replacing else "team-started"
    else:
        if not team_file.is_file():
            raise ValueError("Team generation 1 does not exist")
        team_update = read_team(team_file)
        round_ordinal = team_update["current_round"]
        if team_update["status"] != "active" and phase not in {"retired", "retire-member"}:
            raise ValueError("The Team has stopped starting new work")
        if phase == "retiring":
            if request["actor"] not in {"main", "user"} or os.environ.get("GRAPHTRAJ_ROLE"):
                raise ValueError("Only Main or the user may retire a Team")
            team_update.update(status="retiring", retired_by=request["actor"])
            kind = "team-retiring"
        elif phase == "retired":
            if team_update["status"] != "retiring":
                raise ValueError("The Team is not retiring")
            if request["session_ref"] not in {
                member["session_ref"] for member in team_update["members"].values()
            }:
                raise ValueError("Retirement must retain a current member Session")
            expected_trace = (team_directory / "traces" / request["session_ref"] / "events.jsonl").relative_to(harness_root).as_posix()
            if request["trace_ref"] != expected_trace or expected_trace not in request["evidence_refs"]:
                raise ValueError("Retirement must retain the member Trace")
            team_update.update(status="retired", final_session_ref=request["session_ref"], final_trace_ref=expected_trace)
            kind = "team-retired"
        elif phase == "retire-member":
            # Only the authorized Runner retirement may release a member. The
            # public semantic-state input cannot manufacture its Session record.
            mapping, session_directory = read_alias_mapping(
                discover_runner_directory(harness_root), request["session_ref"],
            )
            retirement = yaml.safe_load((session_directory / "session.yml").read_text()).get("retirement")
            if (not retirement or retirement["mapping"] != mapping
                    or mapping["task_id"] != task_id or mapping["team_generation"] != ordinal):
                raise ValueError("Member retirement requires the Runner's retained Session binding")
            member = team_update["members"].get(request["member"])
            if member is None or member["session_ref"] != request["session_ref"]:
                raise ValueError("Retirement must identify the current member")
            member["session_ref"] = None
            kind = "team-member-retired"
        elif phase == "replace-member":
            member = request["member"]
            if not isinstance(member, str) or member not in team_update["members"]:
                raise ValueError("Replacement names an unknown Team member")
            configured = team_update["members"][member]
            if configured["role"] != request["role"] or not request["session_ref"] or configured["session_ref"] == request["session_ref"]:
                raise ValueError("Replacement must identify a fresh Session for the seat")
            configured["session_ref"] = request["session_ref"]
            kind = "team-member-replaced"
        elif phase == "member":
            member = request["member"]
            if not isinstance(member, str):
                raise ValueError("Delivery State request names an invalid Team member")
            registered = _validate_members({
                member: {"role": request["role"], "session_ref": request["session_ref"]},
            })
            configured = team_update["members"].get(member)
            if request["session_ref"] is None or (
                configured is not None
                and (configured["role"] != request["role"] or configured["session_ref"] is not None)
            ):
                raise ValueError("Delivery State member request conflicts with the Team")
            # A conflict starts actual work after the accepted Round closed.
            # Open its next Round once, preserving all original reports.
            round_directory = team_directory / "rounds" / str(round_ordinal)
            if task["status"] == "resolving-integration" and not round_directory.stat().st_mode & 0o200:
                team_update["current_round"] += 1
                open_round = True
            team_update["members"].update(registered)
            kind = "team-member-started"
        elif phase == "rework":
            previous = current_result_rework_cause(
                read_worldline(state_directory, harness_root), task, team_update,
            )
            if (
                task["status"] not in {"reworking", "resolving-integration"}
                or previous is None
                or request["caused_by_event_ids"] != [previous["event_id"]]
            ):
                raise ValueError("Rework requires a confirmed result rejection or explicit graph reopening")
            runner = discover_runner_directory(harness_root)
            author = caller_alias(runner)
            if author is None:
                raise ValueError("Result correction requires its own Session")
            require_task_authority(state_directory, runner, task_id, author, "submit")
            if task["status"] != "resolving-integration":
                task_update.update(status=_transition(task, "implementing"), current_candidate=None)
            team_update["current_round"] += 1
            open_round = True
            kind = "team-round-rework-started"
        else:
            events = read_worldline(state_directory, harness_root)
            submission, author, prior_acceptance, mapping = _validate_result_decision(
                state_directory, harness_root, request, task, team_update, events,
            )
            snapshots = _decision_evidence(
                harness_root, tasks, submission, mapping, author, request["evidence_refs"], events,
            )
            integration = task["status"] == "resolving-integration"
            if not integration:
                task_update["current_candidate"] = submission["candidate"]
            # Submission and acceptance can happen without a separate Review step.
            if task["status"] == "implementing":
                task_update["status"] = _transition(task, "reviewing")
            close_round = True
            if request["decision"] == "accepted":
                if not integration:
                    task_update["status"] = _transition(task_update, "awaiting-integration")
                kind = "team-round-accepted"
            else:
                if not integration:
                    task_update["status"] = _transition(task_update, "reworking")
                # Retain the existing event kind for all rejected task results.
                kind = "team-round-implementation-rejected"

    event = {
        "event": kind,
        "caused_by_event_ids": list(request["caused_by_event_ids"]),
        "evidence_refs": list(request["evidence_refs"]),
        "task_id": task_id,
        "team_ordinal": ordinal,
        "team_round": round_ordinal + 1 if open_round else round_ordinal,
    }
    if phase == "final":
        if prior_acceptance is not None and prior_acceptance["event_id"] not in event["caused_by_event_ids"]:
            event["caused_by_event_ids"].append(prior_acceptance["event_id"])
        event["candidate"] = request["candidate"]
        event.update(
            decision=request["decision"],
            submission_id=request["submission_id"],
            reason=request["reason"],
            alias=author,
            session=_author_session(discover_runner_directory(harness_root), author),
        )

    def mutation(recorded: dict[str, Any]):
        nonlocal team_update
        previous_modes: dict[Path, int] = {}
        retained: Path | None = None
        current_team = team_file.read_bytes() if team_file.is_file() else None
        if ((task_directory / "task.yml").read_bytes() != original_task
                or current_team != original_team):
            raise StaleDeliverySnapshot("The task changed before the delivery transition; inspect it again")
        if phase == "rework":
            rejection = current_result_rework_cause(
                _read_shards(state_directory)[1], task, read_team(team_file),
            )
            if rejection is None or request["caused_by_event_ids"] != [rejection["event_id"]]:
                raise ValueError("Rework requires a confirmed result rejection or explicit graph reopening")
        if phase == "final":
            _validate_result_decision(
                state_directory, harness_root, request, task, team_update,
                _read_shards(state_directory)[1],
            )
        try:
            if phase == "final":
                retained = team_directory / "traces" / submission["alias"] / recorded["event_id"]
                retained.mkdir(parents=True)
                recorded["evidence_refs"] = []
                for index, (name, content) in enumerate(snapshots):
                    path = retained / f"{index}-{name}"
                    with path.open("xb") as stream:
                        stream.write(content)
                        stream.flush()
                        os.fsync(stream.fileno())
                    recorded["evidence_refs"].append(path.relative_to(harness_root).as_posix())
                _sync_directory(retained)
                _sync_directory(retained.parent)
            if phase == "start":
                team_directory.mkdir(parents=True, exist_ok=True)
                team_update = {
                    "team_ordinal": ordinal,
                    "status": "active",
                    "members": members,
                    "current_round": 1,
                    "started_at": recorded["captured_at"],
                }
                _validate_team(team_update)
                write_yaml_durably(team_file, team_update)
            elif team_update is not None:
                if phase == "retiring":
                    team_update["retirement_event_id"] = recorded["event_id"]
                elif phase == "retired":
                    team_update["retired_at"] = recorded["captured_at"]
                _validate_team(team_update)
                write_yaml_durably(team_file, team_update)
            write_yaml_durably(task_directory / "task.yml", execution_record(task_update))
            _load_task_state(tasks, task_id)
            if open_round:
                (team_directory / "rounds" / str(round_ordinal + 1)).mkdir(parents=True)
            if close_round:
                round_directory = team_directory / "rounds" / str(round_ordinal)
                if round_directory.exists():
                    _freeze_round(round_directory, previous_modes)
        except Exception:
            if retained is not None and retained.exists():
                shutil.rmtree(retained)
            _restore(task_directory / "task.yml", original_task)
            _restore_team(
                team_directory, team_file, original_team, team_directory_existed
            )
            _restore_modes(previous_modes)
            raise

        def rollback() -> None:
            if retained is not None:
                shutil.rmtree(retained)
            if open_round:
                (team_directory / "rounds" / str(round_ordinal + 1)).rmdir()
            _restore(task_directory / "task.yml", original_task)
            _restore_team(
                team_directory, team_file, original_team, team_directory_existed
            )
            _restore_modes(previous_modes)

        return rollback

    return append_project_worldline_event(
        state_directory, harness_root, event, mutation
    )


def _author_session(runner: Path, author: str | None) -> str | None:
    """Resolve the native Session ID recorded for a decision author."""
    if author is None:
        return None
    if isinstance(author, NativeCaller):
        return author.connection.get("session")
    return read_alias_mapping(runner, author)[0]["session"]


def _decision_evidence(
    harness: Path,
    tasks: Path,
    submission: Mapping[str, Any],
    mapping: Mapping[str, Any],
    author: str | None,
    references: list[str],
    events: list[dict[str, Any]],
) -> list[tuple[str, bytes]]:
    """Read the evidence a result decision may cite.

    A mapped decider may cite submitted or retained evidence, its own
    reports, project development records (Task state records below
    ``tasks`` such as member reports, integration evidence and Main records,
    the Project Worldline and Harness Project Documents) and files committed
    at the submitted candidate. Any other path, such as Runner records,
    Session Trace directories or uncommitted Worktree files, is refused. A
    caller without a mapping (Main or the user) may cite any project file.
    """
    from graphtraj.configuration.project_configuration import load_project_configuration
    from graphtraj.execution.runner_results import task_report_paths

    _validate_evidence(harness, references)
    runner   = discover_runner_directory(harness)
    worktree = Path(mapping["worktree_path"]).resolve()
    records  = tasks.resolve()
    shared   = (tasks.parent.resolve() / "worldline", load_project_configuration(harness).docs.resolve())
    retained = [ref for event in events if event["event"] == "evidence-retained"
                and event["caused_by_event_ids"] == [submission["event_id"]]
                for ref in event["evidence_refs"]]
    allowed = {(harness / ref).resolve() for ref in (*submission["evidence_refs"], *retained)}
    unmapped_owner = author is None or isinstance(author, NativeCaller)
    if not unmapped_owner:
        owner, _ = read_alias_mapping(runner, author)
        allowed.update(path.resolve() for path in task_report_paths(owner, harness))
    snapshots = []
    for reference in references:
        path = (harness / reference).resolve()
        # Session Traces hold retained Runner records (settings, logs and
        # control files), which are not development records to cite.
        record = ((path.is_relative_to(records)
                   and path.relative_to(records).parts[1:4:2] != ("teams", "traces"))
                  or any(path.is_relative_to(directory) for directory in shared))
        if path in allowed or unmapped_owner or record:
            content = path.read_bytes()
        elif not path.is_relative_to(worktree):
            raise ValueError(
                f'Decision evidence {reference} is neither a project development record, '
                f'submitted evidence nor a file of the submitted Worktree'
            )
        else:
            relative = path.relative_to(worktree).as_posix()
            # Read committed bytes, so the evidence is tied to the judged version.
            try:
                kind = run_git(worktree, 'cat-file', '-t', f'{submission["candidate"]}:{relative}')
            except RunnerError:
                kind = None
            if kind != 'blob':
                raise ValueError(
                    f'Decision evidence {reference} is neither a committed file at '
                    f'{submission["candidate"]} nor an assigned report'
                )
            content = subprocess.check_output(
                ['git', 'show', f'{submission["candidate"]}:{relative}'], cwd=worktree,
            )
        snapshots.append((path.name, content))
    return snapshots


def _validate_result_decision(
    state: Path,
    harness: Path,
    request: Mapping[str, Any],
    task: Mapping[str, Any],
    team: Mapping[str, Any],
    events: list[dict[str, Any]],
) -> tuple[dict[str, Any], str | None, dict[str, Any] | None, dict[str, Any]]:
    """Bind an authorized decision to the latest submitted version in this Round."""
    candidate = _validate_candidate(request["candidate"])
    if not isinstance(request["decision"], str) or request["decision"] not in {"accepted", "rejected"}:
        raise ValueError("Result decision must be accepted or rejected")
    if not isinstance(request["reason"], str) or not request["reason"].strip():
        raise ValueError("Result decision requires a reason")
    submissions = [event for event in events if event["event"] == "result-submitted"
                   and event.get("task_id") == task["task_id"]
                   and event.get("team_ordinal") == task["active_team_ordinal"]
                   and event.get("round") == team["current_round"]]
    if not submissions or submissions[-1]["event_id"] != request["submission_id"]:
        raise ValueError("Decision must identify the latest submission in the current Round")
    submission = submissions[-1]
    runner = discover_runner_directory(harness)
    mapping = require_task_authority(
        state, runner, task["task_id"], submission["alias"], "accept", events=events,
    )
    author = caller_alias(runner)
    # Retained evidence also names its submission but is not a decision.
    decisions = [event for event in events if event["event"] in RESULT_DECISION_EVENTS
                 and event.get("submission_id") == request["submission_id"]]
    returning = task["status"] == "awaiting-integration"
    if (mapping["session"] != submission["session"]
            or task["status"] not in {"implementing", "reviewing", "resolving-integration", "awaiting-integration"}
            or candidate != submission["candidate"]
            or request["submission_id"] not in request["caused_by_event_ids"]
            or (decisions and not returning)):
        raise ValueError("Decision does not match an undecided submitted version")
    if returning:
        session = _author_session(runner, author)
        if (request["decision"] != "rejected" or candidate != task["current_candidate"]
                or len(decisions) != 1 or decisions[0]["event"] != "team-round-accepted"
                or decisions[0].get("alias") != author or decisions[0].get("session") != session):
            raise ValueError("Only the accepting parent may return the current accepted result for correction")
        # The author may already have committed a correction. Return the retained
        # accepted version; its replacement still needs a fresh submission/decision.
        return submission, author, decisions[0], mapping
    worktree = Path(mapping["worktree_path"])
    if task["status"] == "resolving-integration":
        from graphtraj.configuration.project_configuration import load_project_configuration

        if worktree != load_project_configuration(harness).integration_worktree:
            raise ValueError("Integration decisions require an Integration Worktree result")
    if (not is_full_commit_oid(candidate, object_format=repository_object_format(worktree))
            or run_git(worktree, "rev-parse", "HEAD") != candidate
            or run_git(worktree, "diff", "--name-only")
            or run_git(worktree, "diff", "--cached", "--name-only")):
        raise ValueError("The submitted version differs from the current Worktree")
    return submission, author, None, mapping


def _validate_members(value: Any) -> dict[str, dict[str, str | None]]:
    """Validate actual members; null Sessions remain readable in historical records."""
    if not isinstance(value, dict) or not value:
        raise ValueError("Delivery State request has invalid Team members")
    members: dict[str, dict[str, str | None]] = {}
    sessions: set[str] = set()
    for name, member in value.items():
        role = member.get("role") if isinstance(member, dict) else None
        if (
            not isinstance(name, str) or not name.strip()
            or not isinstance(member, dict)
            or set(member) != {"role", "session_ref"}
            or not isinstance(role, str) or ROLE_REFERENCE.fullmatch(role) is None
            or (member.get("session_ref") is not None and (
                not isinstance(member["session_ref"], str) or not member["session_ref"]
                or member["session_ref"] in sessions
            ))
        ):
            raise ValueError("Delivery State request has invalid Team members")
        if member["session_ref"] is not None:
            sessions.add(member["session_ref"])
        members[name] = dict(member)
    return members


def read_team(path: Path) -> dict[str, Any]:
    """Read a Team, including retained records with the former four seats."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    _validate_team(document)
    return document


def _validate_team(team: Any) -> None:
    required = {"team_ordinal", "status", "members", "current_round", "started_at"}
    if isinstance(team, dict) and team.get("status") in {"retiring", "retired"}:
        required |= {"retired_by", "retirement_event_id"}
        if team["status"] == "retired":
            required |= {"retired_at", "final_session_ref", "final_trace_ref"}
    if (
        not isinstance(team, dict)
        or set(team) != required
        or not isinstance(team.get("team_ordinal"), int)
        or isinstance(team["team_ordinal"], bool)
        or team["team_ordinal"] < 1
        or team.get("status") not in {"active", "retiring", "retired"}
        or type(team["current_round"]) is not int
        or team["current_round"] < 1
        or not isinstance(team["started_at"], str)
    ):
        raise ValueError("Team state is invalid")
    if team["status"] != "active" and (
        team["retired_by"] not in {"main", "user"}
        or any(not isinstance(team[name], str) or not team[name]
               for name in required - {"team_ordinal", "status", "members", "current_round", "started_at"})
    ):
        raise ValueError("Team retirement facts are invalid")
    _validate_members(team["members"])


def _validate_worktree(harness_root: Path, value: Any) -> str:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError("Task Worktree must be Harness-root relative")
    relative = Path(value)
    normalized = Path(os.path.normpath(value))
    if normalized.as_posix() != relative.as_posix():
        raise ValueError("Task Worktree must use a normalized relative path")
    resolved = (harness_root / relative).resolve()
    try:
        resolved.relative_to(harness_root.resolve())
    except ValueError as error:
        raise ValueError("Task Worktree escapes the Harness Project") from error
    return relative.as_posix()


def _validate_candidate(value: Any) -> str:
    if not is_full_commit_oid(value):
        raise ValueError("Delivery State request has an invalid candidate")
    return value


def _transition(task: Mapping[str, Any], status: str) -> str:
    if status not in _TRANSITIONS[task["status"]]:
        raise ValueError("Delivery State request has an invalid Task transition")
    return status


def _validate_string_list(request: Mapping[str, Any], field: str, *, empty: bool) -> None:
    value = request.get(field)
    if (
        not isinstance(value, list)
        or (not empty and not value)
        or any(not isinstance(item, str) or not item for item in value)
        or len(value) != len(set(value))
    ):
        raise ValueError("Delivery State request has invalid {0}".format(field))


def _restore(path: Path, content: bytes) -> None:
    temporary = path.with_name(".{0}.rollback".format(path.name))
    temporary.write_bytes(content)
    os.replace(temporary, path)


def _restore_team(
    directory: Path,
    path: Path,
    content: bytes | None,
    directory_existed: bool,
) -> None:
    if content is None:
        if not directory_existed and directory.exists():
            shutil.rmtree(directory)
        elif path.exists():
            path.unlink()
        if (
            not directory_existed
            and directory.parent.is_dir()
            and not any(directory.parent.iterdir())
        ):
            directory.parent.rmdir()
    else:
        _restore(path, content)


def _freeze_round(round_directory: Path, previous_modes: dict[Path, int]) -> None:
    """Make a closed Round's tree read-only while keeping its directories enterable.

    Files become 0o444 and directories 0o555, recursively. Top-level hidden
    entries (a Runtime's ``.claude`` write marker) are foreign and stay
    untouched; symlinks are neither changed nor followed. Each changed path's
    previous mode is recorded so a failed transition can restore it.
    """
    pending = [round_directory]
    while pending:
        directory = pending.pop()
        for path in directory.iterdir():
            if path.is_symlink() or (directory == round_directory and path.name.startswith(".")):
                continue
            if path.is_dir():
                pending.append(path)
            elif path.is_file():
                previous_modes[path] = path.stat().st_mode & 0o777
                path.chmod(0o444)
        previous_modes[directory] = directory.stat().st_mode & 0o777
        directory.chmod(0o555)


def _restore_modes(modes: Mapping[Path, int]) -> None:
    for path, mode in modes.items():
        if path.exists():
            path.chmod(mode)
