"""Serialized integration of an accepted task result into dev."""

from __future__ import annotations

from graphtraj.configuration.project_configuration import runner_directory as project_runner_directory

import subprocess
from pathlib import Path
from typing import TextIO

import yaml

from graftling import CallCancelled, run_stoppable
from graphtraj import file_lock
from graphtraj.execution.runner_models import Batch
from graphtraj.execution.runner_status import caller_alias, read_alias_mapping, require_task_authority
from graphtraj.graph.delivery_worldline import append_project_worldline_event, read_worldline
from graphtraj.workspace.git_repository import GitRepositoryError, SourceRepository, _git
from graphtraj.configuration.project_configuration import ProjectConfiguration
from graphtraj.graph.task_graph import _load_states, _lock, _restore, _unlock, _write_yaml, _result_complete


# Maximum time one non-forced dev fast-forward push may wait before failing decoupled from integration.
PUSH_TIMEOUT_SECONDS = 120


def push_input_errors(push_remote: object, push_worktree: object) -> list[dict[str, str]]:
    """Return stateless validation problems for optional ``task_integrate`` push inputs."""
    if push_remote is None:
        if push_worktree is not None:
            return [{
                "path":   "arguments.push_worktree",
                "reason": "push_worktree may only be set when push_remote is provided",
            }]
        return []

    errors: list[dict[str, str]] = []
    if (
        not isinstance(push_remote, str)
        or not push_remote
        or push_remote.startswith("-")
        or "://" in push_remote
        or "/" in push_remote
        or "\\" in push_remote
        or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7f for ch in push_remote)
    ):
        errors.append({
            "path":   "arguments.push_remote",
            "reason": "push_remote must be a valid Git remote name (no leading '-', whitespace, control chars, path separators or URL)",
        })
    if push_worktree is not None and (
        not isinstance(push_worktree, str)
        or not push_worktree.strip()
        or "\x00" in push_worktree
    ):
        errors.append({
            "path":   "arguments.push_worktree",
            "reason": "push_worktree must be a non-empty worktree path",
        })
    return errors


def _resolve_push_target(
    root: Path,
    dev: Path,
    push_remote: str,
    push_worktree: str | None,
) -> Path:
    """Validate and resolve the target ``dev`` worktree and configured remote before any mutation."""
    if push_worktree is None:
        target = dev.resolve()
    else:
        raw     = Path(push_worktree)
        target  = (raw if raw.is_absolute() else root / raw).resolve()
        allowed = (root / ".graphtraj" / "core" / "worktrees").resolve()
        if target == allowed or not target.is_relative_to(allowed):
            raise ValueError(
                "push_worktree must resolve strictly inside <Harness>/.graphtraj/core/worktrees/"
            )
        if not target.is_dir():
            raise ValueError(f"push_worktree does not exist or is not a directory: {push_worktree}")
        try:
            top_level = Path(_git(target, "rev-parse", "--show-toplevel")).resolve()
        except GitRepositoryError as error:
            raise ValueError(f"push_worktree is not a Git worktree: {error}") from error
        if top_level != target:
            raise ValueError("push_worktree must name the root of a Git worktree")
        if _git(target, "branch", "--show-current") != "dev":
            raise ValueError("push_worktree must be checked out on branch dev")
        merge_head = target / _git(target, "rev-parse", "--git-path", "MERGE_HEAD")
        if _git(target, "status", "--porcelain") or merge_head.exists():
            raise ValueError("push_worktree must be clean with no uncommitted changes or MERGE_HEAD")

    remotes = set(_git(target, "remote").splitlines())
    if push_remote not in remotes:
        raise ValueError(f"Git remote {push_remote!r} is not configured in {target}")
    return target


def _push_dev(root: Path, target: Path, remote: str) -> dict[str, str]:
    """Run a non-forced fast-forward push of ``refs/heads/dev`` without affecting local integration state."""
    head = _git(target, "rev-parse", "HEAD")
    try:
        worktree_label = target.relative_to(root).as_posix()
    except ValueError:
        worktree_label = str(target)

    # Fixed fast-forward refspec only: never --force, never main, never tags.
    command = ("git", "push", remote, "refs/heads/dev:refs/heads/dev")
    try:
        completed = subprocess.run(
            command,
            cwd            = target,
            capture_output = True,
            text           = True,
            timeout        = PUSH_TIMEOUT_SECONDS,
            check          = False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        message = str(error).strip()[-500:] or type(error).__name__
        return {
            "outcome":  "failed",
            "remote":   remote,
            "branch":   "dev",
            "worktree": worktree_label,
            "commit":   head,
            "error":    message,
        }

    if completed.returncode != 0:
        output  = completed.stderr.strip() or completed.stdout.strip()
        message = (output or f"git push exited with status {completed.returncode}")[-500:]
        return {
            "outcome":  "failed",
            "remote":   remote,
            "branch":   "dev",
            "worktree": worktree_label,
            "commit":   head,
            "error":    message,
        }

    return {
        "outcome":  "pushed",
        "remote":   remote,
        "branch":   "dev",
        "worktree": worktree_label,
        "commit":   head,
    }


def integrate_task(
    configuration: ProjectConfiguration,
    task_id: str,
    validation_command: tuple[str, ...],
    diagnosis: str | None = None,
    role: str | dict | None = None,
    confirmed_commit: str | None = None,
    push_remote: str | None = None,
    push_worktree: str | None = None,
) -> dict:
    """Integrate under the actual task authority and retain its version evidence.

    Run validation_command as argv in dev after merging the Team-accepted
    candidate. A failed merge or validation returns a non-integrated status and
    retained evidence. When ``push_remote`` is supplied, a non-forced
    fast-forward push of ``refs/heads/dev`` runs only after integration reaches
    ``status == "integrated"`` and its outcome is reported under ``push``
    without ever rolling back local integration state. Authority, lock, push
    precondition and readiness failures raise ValueError; Caller verification,
    configuration and filesystem errors retain their existing exception types.
    """
    if (
        not isinstance(validation_command, tuple)
        or not validation_command
        or not validation_command[0]
        or any(not isinstance(arg, str) for arg in validation_command)
    ):
        raise ValueError("Integration requires a non-empty validation command argv")
    push_errors = push_input_errors(push_remote, push_worktree)
    if push_errors:
        raise ValueError("; ".join(item["reason"] for item in push_errors))
    with (configuration.harness_root / ".graphtraj/integration.lock").open("a") as lock:
        try:
            file_lock.flock(lock, file_lock.LOCK_EX | file_lock.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Another integration is in progress") from error
        return _integrate(
            configuration,
            task_id,
            validation_command,
            diagnosis,
            role,
            confirmed_commit,
            push_remote,
            push_worktree,
        )


def _integrate(
    configuration: ProjectConfiguration,
    task_id: str,
    validation_command: tuple[str, ...],
    diagnosis: str | None = None,
    role: str | dict | None = None,
    confirmed_commit: str | None = None,
    push_remote: str | None = None,
    push_worktree: str | None = None,
) -> dict:
    """Merge or adopt the retained accepted version, then validate completion."""
    root, state = configuration.harness_root, configuration.state
    current = _load_states(state / "tasks")
    if task_id not in current:
        raise ValueError("Task is not registered")
    directory, record = current[task_id]
    candidate = record["current_candidate"]
    events = read_worldline(state, root)
    acceptance = next((event for event in reversed(events) if (
        event["event"] == "team-round-accepted"
        and event.get("task_id") == task_id
        and event.get("candidate") == candidate
        and event.get("team_ordinal") == record["active_team_ordinal"]
    )), None)
    runner = project_runner_directory(root)
    caller = caller_alias(runner)
    if caller is not None:
        submission = next((event for event in events if acceptance is not None
                           and event['event_id'] == acceptance.get('submission_id')), None)
        if submission is None:
            raise ValueError("Integration requires the actual accepted result's parent")
        require_task_authority(state, runner, task_id, submission['alias'], 'integrate')
    if (diagnosis is None) != (role is None):
        raise ValueError("Conflict resolution requires an explicitly selected role and diagnosis")
    batch = None
    if diagnosis is not None:
        from graphtraj.execution.runner_batch import parse_batch
        from graphtraj.teams.team_round import _require_dispatch_roles
        from graphtraj.workspace.runner_project import discover_project

        batch = parse_batch({"tasks": [{"task_id": task_id, "task_name": record["task_name"],
                                       "role": role, "instruction": diagnosis}]})
        parent = read_alias_mapping(runner, caller)[0] if caller is not None else None
        _require_dispatch_roles(discover_project(root, require_clean_integration=False), batch, parent)
    resolving = record["status"] == "resolving-integration"
    retrying = record["status"] == "escalated" and diagnosis is not None
    recovering = record["status"] == "escalated" and not retrying
    if not record["active"] or record["status"] not in {"awaiting-integration", "integrating", "escalated", "resolving-integration"} or acceptance is None:
        raise ValueError("Integration requires acceptance of the current candidate")
    escalated_integrations = {
        event.get("task_id") for event in events
        if event["event"] == "task-integration-escalated"
    }
    if any(other_id != task_id and (
        other["status"] in {"integrating", "resolving-integration"}
        or other["status"] == "escalated" and other_id in escalated_integrations
    ) for other_id, (_, other) in current.items()):
        raise ValueError("Another Task has unfinished integration")
    repository = SourceRepository.from_root(configuration.project_root)
    dev = configuration.integration_worktree
    if repository.worktree_for_branch("dev") != dev or _git(dev, "branch", "--show-current") != "dev":
        raise ValueError("Integration requires the configured dev Integration Worktree")
    push_target = (
        _resolve_push_target(root, dev, push_remote, push_worktree)
        if push_remote is not None
        else None
    )
    predecessor = next((event for event in reversed(events) if event.get("task_id") == task_id and event["event"].startswith("task-integration-")), acceptance)
    ended = (_ended_without_submission(runner, events, record, predecessor, validation_command)
             if resolving and diagnosis is None else None)
    if ended is not None:
        # dev keeps whatever the resolver left, for adoption after escalation.
        return _escalate_ended_resolution(configuration, directory, record, predecessor, ended)
    if diagnosis is None and (_git(dev, "status", "--porcelain")
                              or (dev / _git(dev, "rev-parse", "--git-path", "MERGE_HEAD")).exists()):
        raise ValueError("The dev Integration Worktree must be clean")
    before = _git(dev, "rev-parse", "HEAD")
    if resolving and diagnosis is None:
        conflict = next(event for event in reversed(events)
                        if event.get('task_id') == task_id
                        and event['event'] == 'task-integration-conflict-started')
        submitted = next((event for event in reversed(events)
                          if event['event'] == 'result-submitted' and event.get('task_id') == task_id
                          and event.get('team_ordinal') == record['active_team_ordinal']
                          and event['event_id'] > conflict['event_id']), None)
        decision = next((event for event in reversed(events)
                         if submitted is not None and event.get('submission_id') == submitted['event_id']
                         and event['event'] == 'team-round-accepted'), None)
        if decision is None or submitted['candidate'] != before:
            raise ValueError("Integration requires acceptance of the latest committed resolution")
        mapping = read_alias_mapping(runner, submitted['alias'])[0]
        if (Path(mapping['worktree_path']) != dev
                or predecessor.get('validation_command') != list(validation_command)):
            raise ValueError("Resolution acceptance must match this retained integration")
        _git(dev, 'merge-base', '--is-ancestor', candidate, before)
        _git(dev, 'merge-base', '--is-ancestor', predecessor['dev_commit'], before)
    if confirmed_commit is not None and (not recovering or confirmed_commit != before):
        raise ValueError("Confirmation must name the current committed escalated integration")
    if recovering:
        if confirmed_commit != before:
            raise ValueError("Recovery requires explicit confirmation of the committed resolution")
        if (diagnosis is not None or predecessor["event"] != "task-integration-escalated"
            or predecessor.get("candidate") != candidate
            or predecessor.get("validation_command") != list(validation_command)):
            raise ValueError("Recovery requires the retained accepted candidate and the same integration validation")
        # A committed resolution must contain both sides of the retained attempt.
        # Adoption runs no specialist and never resets the stopped task budget.
        try:
            _git(dev, "merge-base", "--is-ancestor", candidate, before)
            _git(dev, "merge-base", "--is-ancestor", predecessor["dev_commit"], before)
        except GitRepositoryError as error:
            raise ValueError("Recovery requires the accepted candidate and retained dev commit in HEAD") from error
    superseded: list[str] = []
    if diagnosis is not None:
        if (not diagnosis.strip() or predecessor["event"] != (
                "task-integration-escalated" if retrying else "task-integration-failed")
            or predecessor.get("conflict_kind") not in {"textual", "semantic"}
            or predecessor.get("candidate") != candidate or predecessor.get("dev_commit") != before
            or predecessor.get("validation_command") != list(validation_command)):
            raise ValueError("Resolution requires a retained conflict at the same candidate and dev state, with the same integration validation")
        if predecessor["conflict_kind"] == "textual" and _git(dev, "rev-parse", "MERGE_HEAD") != candidate:
            raise ValueError("The retained merge must still target the fixed candidate")
        if retrying:
            from graphtraj.teams.merge_resolution import require_resolver_redispatch

            superseded = require_resolver_redispatch(configuration, record, events, batch.tasks[0], caller)
    started = _record(configuration, directory, record, "integrating" if diagnosis is None else "resolving-integration", {
        "event": "task-integration-started" if diagnosis is None else "task-integration-conflict-started",
        "caused_by_event_ids": [predecessor["event_id"]] + ([decision["event_id"]] if resolving and diagnosis is None else []),
        "alias": caller,
        "session": read_alias_mapping(runner, caller)[0]["session"] if caller is not None else None,
        "evidence_refs": acceptance["evidence_refs"] if diagnosis is None else predecessor["evidence_refs"],
        "candidate": candidate,
        **({"confirmed_commit": confirmed_commit} if recovering else {}),
        "dev_before": before if diagnosis is None else predecessor["dev_before"],
        **({"dev_commit": before, "diagnosis": diagnosis,
            "role_reference": batch.tasks[0].role_reference or batch.tasks[0].role,
            "instruction": batch.tasks[0].instruction, "parent": caller,
            "validation_command": list(validation_command)} if diagnosis is not None else {}),
        **({"superseded_resolvers": superseded} if superseded else {}),
    })
    evidence = directory / "integration" / (started["event_id"] + ".log")
    evidence.parent.mkdir(exist_ok=True)
    succeeded = False
    conflict_kind = predecessor["conflict_kind"] if diagnosis is not None else None
    resolution = None
    validated_commit = None
    with evidence.open("x", encoding="utf-8") as log:
        log.write(f"Candidate: {candidate}\nIntegration Worktree: {dev.relative_to(root)}\nDev before: {before}\n")
        commands = [validation_command] if recovering or resolving else [("git", "merge", "--no-edit", candidate), validation_command]
        if diagnosis is not None:
            resolution = _resolve(configuration, batch, log)
            commands = []
        for command in commands:
            if command == validation_command:
                validated_commit = _git(dev, "rev-parse", "HEAD")
            log.write("Command: " + yaml.safe_dump(list(command), default_flow_style=True).strip() + "\n")
            log.flush()
            try:
                # The merge is a state change and always finishes. A cancelled
                # validation leaves the Task as a stopped host does: "integrating",
                # with no recorded result, for the same call to continue.
                completed = (run_stoppable(command, cwd=dev, stdout=log, stderr=subprocess.STDOUT)
                             if command == validation_command else
                             subprocess.run(command, cwd=dev, stdout=log, stderr=subprocess.STDOUT, check=False))
            except OSError as error:
                log.write(str(error) + "\n")
                break
            except CallCancelled:
                log.write("Validation cancelled by the caller; nothing was recorded.\n")
                evidence.chmod(0o444)
                raise
            log.write(f"Exit status: {completed.returncode}\n")
            if completed.returncode:
                if command == validation_command:
                    conflict_kind = "semantic"
                elif command[:2] == ("git", "merge") and _git(dev, "diff", "--name-only", "--diff-filter=U"):
                    conflict_kind = "textual"
                break
        else:
            try:
                _git(dev, "merge-base", "--is-ancestor", candidate, "refs/heads/dev")
                if validated_commit is not None and _git(dev, "rev-parse", "HEAD") != validated_commit:
                    raise ValueError("Integration validation changed the committed version")
                if _git(dev, "branch", "--show-current") != "dev":
                    raise ValueError("Integration validation must leave dev checked out")
                if (_git(dev, "status", "--porcelain")
                        or (dev / _git(dev, "rev-parse", "--git-path", "MERGE_HEAD")).exists()):
                    raise ValueError("Integration validation left dev dirty")
                succeeded = bool(commands)
            except (GitRepositoryError, ValueError) as error:
                log.write(str(error) + "\n")
    evidence.chmod(0o444)
    evidence_refs = [evidence.relative_to(root).as_posix()]
    # A failed or stopped launch names its child (c67b4b4) but may have no
    # mapping: only an established resolver has a trace or a Session to cite.
    established = bool(resolution and resolution.get("alias")
                       and resolution.get("launch_status") not in {"failed", "stopped"})
    if established and resolution.get("launch_status") != "registered":
        mapping, _ = read_alias_mapping(runner, resolution["alias"])
        # A just-launched resolver may not have written its trace yet (Claude
        # links it to a transcript created later); its session_ref still names it.
        if Path(mapping["trace_file"]).is_file():
            evidence_refs.append(Path(mapping["trace_file"]).relative_to(root).as_posix())
    if resolving and diagnosis is None:
        evidence_refs.extend(decision['evidence_refs'])
    if diagnosis is not None or recovering:
        evidence_refs.extend(ref for ref in predecessor["evidence_refs"] if ref not in evidence_refs)
    # A launched resolver keeps working after this call; its result arrives
    # through submit_result and its parent's decision (402).
    status = ("integrated" if succeeded else "escalated" if recovering or (resolution and not established)
              else "resolving-integration" if resolution or resolving else "integrating")
    integrated = _record(configuration, directory, record, status, {
        "event": ("task-integration-conflict-resolved" if resolving else "task-integrated") if succeeded else "task-integration-escalated" if status == "escalated" else "task-integration-conflict-dispatched" if resolution else "task-integration-failed",
        "caused_by_event_ids": [started["event_id"]],
        "evidence_refs": evidence_refs,
        "candidate": candidate,
        "dev_before": started["dev_before"],
        "dev_commit": before if resolution else _git(dev, "rev-parse", "HEAD"),
        "validation_command": list(validation_command),
        **({"conflict_kind": conflict_kind} if conflict_kind else {}),
        **({"session_ref": resolution["alias"]} if established else {}),
    })
    unlocked = []
    if succeeded:
        current = _load_states(state / "tasks")
        for dependent_id, (dependent_directory, dependent) in current.items():
            if (dependent["active"] and dependent["status"] == "pending"
                and task_id in dependent["dependencies"]
                and all(_result_complete({key: value for key, (_, value) in current.items()}, blocker)
                        for blocker in dependent["dependencies"])):
                _record(configuration, dependent_directory, dependent, "ready", {
                    "event": "task-dependency-unlocked",
                    "caused_by_event_ids": [integrated["event_id"]],
                    "evidence_refs": integrated["evidence_refs"],
                })
                unlocked.append(dependent_id)
    push_result = (
        _push_dev(root, push_target, push_remote)
        if succeeded and push_remote is not None and push_target is not None
        else None
    )
    return {
        "task_id":           task_id,
        "candidate":         candidate,
        "status":            status,
        **({"resolution": resolution} if resolution else {}),
        "event_id":          integrated["event_id"],
        "evidence":          evidence.relative_to(root).as_posix(),
        "unlocked_task_ids": unlocked,
        **({"push": push_result} if push_result is not None else {}),
    }


def _current_resolver(events: list[dict], record: dict, retained: dict) -> tuple[str | None, str | None]:
    """Return this resolution's resolver and the event its submission must follow.

    ``retained`` is the Task's latest integration event: the dispatch, or the
    escalation that an approved recovery reopened for the same Session. That
    escalation can lack a Session reference, so the reopening names the resolver.
    """
    if retained["event"] == "task-integration-conflict-dispatched":
        return retained.get("session_ref"), retained["caused_by_event_ids"][0]
    if retained["event"] == "task-integration-escalated":
        reopened = next((event for event in reversed(events)
                         if event["event"] == "recovery-applied" and event.get("task_id") == record["task_id"]
                         and event["event_id"] > retained["event_id"]
                         and event["proposal"]["after"]["task"]["status"] == "resolving-integration"), None)
        if reopened is not None:
            return reopened["alias"], reopened["event_id"]
    return None, None


def _ended_without_submission(
    runner: Path,
    events: list[dict],
    record: dict,
    retained: dict,
    validation_command: tuple[str, ...],
) -> str | None:
    """Return the current resolver if its execution ended with no submitted result.

    Only a launched or reopened resolver of this integration counts; a
    submission made after that keeps the ordinary decision path.
    """
    from graphtraj.execution.runner_status import owning_execution

    alias, started = _current_resolver(events, record, retained)
    if alias is None or retained.get("validation_command") != list(validation_command):
        return None
    if any(event["event"] == "result-submitted" and event.get("task_id") == record["task_id"]
           and event.get("team_ordinal") == record["active_team_ordinal"] and event["event_id"] > started
           for event in events):
        return None
    mapping, directory = read_alias_mapping(runner, alias)
    return alias if owning_execution(alias, directory, mapping) is None else None


def _escalate_ended_resolution(
    configuration: ProjectConfiguration,
    directory: Path,
    record: dict,
    dispatched: dict,
    alias: str,
) -> dict:
    """Escalate a resolution whose resolver ended without submitting a result.

    The retained conflict facts stay unchanged, so Main may adopt a committed
    resolution with ``confirmed_commit`` as for any escalated integration.
    """
    escalated = _record(configuration, directory, record, "escalated", {
        "event": "task-integration-escalated",
        "caused_by_event_ids": [dispatched["event_id"]],
        "evidence_refs": dispatched["evidence_refs"],
        "candidate": dispatched["candidate"],
        "dev_before": dispatched["dev_before"],
        "dev_commit": dispatched["dev_commit"],
        "validation_command": dispatched["validation_command"],
        "conflict_kind": dispatched["conflict_kind"],
        "session_ref": alias,
    })
    return {"task_id": record["task_id"], "candidate": dispatched["candidate"], "status": "escalated",
            "event_id": escalated["event_id"], "evidence": dispatched["evidence_refs"][0],
            "unlocked_task_ids": []}


def _resolve(configuration: ProjectConfiguration, batch: Batch, log: TextIO) -> dict:
    """Dispatch the explicitly selected role through ordinary Runner execution."""
    from graphtraj.execution.runner_launch import launch_batch
    from graphtraj.execution.runner_models import RunnerError

    log.flush()
    try:
        response = launch_batch(batch, configuration.harness_root)
    except RunnerError as error:
        log.write(yaml.safe_dump({"error": error.as_document()}, sort_keys=False))
        return {"launch_status": "failed"}
    log.write(yaml.safe_dump(response.document, sort_keys=False))
    return response.document["tasks"][0]


def _record(configuration: ProjectConfiguration, directory: Path, record: dict, status: str, event: dict) -> dict:
    """Recheck the current version and record one integration lifecycle event."""
    lock = _lock(configuration.state / "tasks", exclusive=True)
    try:
        current = _load_states(configuration.state / "tasks")
        latest = current[record["task_id"]][1]
        if (latest["current_definition"] != record["current_definition"]
                or latest["current_candidate"] != record["current_candidate"]):
            raise ValueError("The Task changed during integration; inspect its current definition and result")
        if status == "integrated":
            records = {key: value for key, (_, value) in current.items()}
            required = list(latest["dependencies"]) + [
                key for key, child in records.items()
                if child.get("parent_id") == record["task_id"] and child.get("disposition") != "cancelled"
            ]
            if any(not _result_complete(records, key) for key in required):
                raise ValueError("Integration completion requires the task's necessary child and dependency results")
        path = directory / "task.yml"
        previous = path.read_bytes()
        updated = {**record, "status": status}
        event.update(task_id=record["task_id"], from_status=record["status"], to_status=status)

        def mutation(_):
            try:
                _write_yaml(path, updated)
            except Exception:
                _restore(path, previous)
                raise
            return lambda: _restore(path, previous)

        result = append_project_worldline_event(configuration.state, configuration.harness_root, event, mutation)
        record.update(updated)
        return result
    finally:
        _unlock(lock)
