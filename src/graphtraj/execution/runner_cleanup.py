"""Fail-closed cleanup for one integrated or cancelled Task Worktree."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from graphtraj.execution.runner_batch import valid_task_id
from graphtraj.execution.runner_heartbeat import execution_start_lock
from graphtraj.execution.runner_process import process_is_zombie
from graphtraj.execution.runner_status import one_retained_scan, read_alias_mapping, require_stopped_subtree
from graphtraj.execution.runner_models import CleanupResponse, Project, RunnerError
from graphtraj.workspace.runner_project import (
    discover_project,
    git_succeeds,
    registered_worktrees,
    run_git,
)
from graphtraj.execution.runner_transport import valid_terminal_launch_failure
from graphtraj.graph.task_graph import _load_states


@dataclass(frozen=True)
class CleanupTarget:
    """The canonical disposable resources for one integrated or cancelled Task."""

    project: Project
    task_id: str
    task_name: str
    task_directory: Path
    worktree: Path
    branch: str
    status: str
    candidate: str | None
    # Cancelled and never integrated: its unmerged branch is removed (603).
    cancelled: bool = False


def cleanup_task(cwd: Path, task_id: str, worktree_branch: str | None = None) -> CleanupResponse:
    """Remove one integrated Task's disposable resources by Task identity.

    A Task whose current disposition is ``cancelled`` and that was never
    integrated is cleaned the same way without the integration check (603):
    its Worktree and its unmerged branch are removed, the branch's last
    commit is reported as ``task_commit``, and its records, status and Team
    stay as they are.

    ``worktree_branch`` names the branch actually checked out in the Task's
    registered Worktree when it differs from the registered branch, for
    example after an adoption merge on a new branch. That Worktree is removed
    only when its branch head contains the accepted candidate and is
    integrated into dev; both branches are kept.
    """

    if not valid_task_id(task_id):
        raise RunnerError(
            "TASK_ID_INVALID",
            "task_id must be 1-32 ASCII letters, digits, dots, underscores, or hyphens.",
        )
    project = discover_project(cwd, require_clean_integration=False)
    target = _target(project, task_id)
    if isinstance(target, CleanupResponse):
        return target
    try:
        return _cleanup(target, worktree_branch)
    except RunnerError as error:
        return _refused(
            target,
            "cleanup-failed",
            "A required cleanup operation could not be verified.",
            {"cause": error.as_document()["code"]},
        )


def _target(project: Project, task_id: str) -> CleanupTarget | CleanupResponse:
    try:
        states = _load_states(project.state_directory / "tasks")
    except (OSError, UnicodeError, ValueError, yaml.YAMLError):
        return _unknown_refusal(
            task_id,
            "cleanup-ownership-mismatch",
            "The canonical Task state cannot be verified.",
            {"task": "invalid"},
        )
    if task_id not in states:
        return _unknown_refusal(
            task_id,
            "cleanup-ownership-mismatch",
            "No canonical Task belongs to the supplied identity.",
            {"task": "not-found"},
        )
    task_directory, state = states[task_id]
    task_name = state["task_name"]
    worktree = project.worktree_root / (task_id + "-" + task_name)
    branch = "agent/" + task_id + "-" + task_name
    try:
        relative_worktree = worktree.relative_to(project.harness_root).as_posix()
    except ValueError:
        return _unknown_refusal(
            task_id,
            "cleanup-ownership-mismatch",
            "The canonical Task state cannot be verified.",
            {"task": "invalid"},
        )
    if state["worktree"] != relative_worktree or state["branch"] != branch:
        return _unknown_refusal(
            task_id,
            "cleanup-ownership-mismatch",
            "The canonical Task resources do not match its current state.",
            {"task": "coordinates-mismatch"},
        )
    return CleanupTarget(
        project=project,
        task_id=task_id,
        task_name=task_name,
        task_directory=task_directory,
        worktree=worktree,
        branch=branch,
        status=state["status"],
        candidate=state["current_candidate"],
        cancelled=state["disposition"] == "cancelled" and state["status"] != "integrated",
    )


def _cleanup(target: CleanupTarget, worktree_branch: str | None = None) -> CleanupResponse:
    """Verify and remove the Task's resources; see ``cleanup_task``."""
    with one_retained_scan():
        return _cleanup_in_scan(target, worktree_branch)


def _cleanup_in_scan(target: CleanupTarget, worktree_branch: str | None = None) -> CleanupResponse:
    """Run ``_cleanup`` inside one shared retained-session scan."""
    if target.status != "integrated" and not target.cancelled:
        return _refused(
            target,
            "cleanup-not-integrated",
            "The Task has not completed validated integration.",
            {"task_status": target.status},
        )

    allocation_failures: dict[str, Any] = {}
    mappings, mapping_errors, busy_aliases = _task_mappings(target, allocation_failures)
    if mapping_errors:
        return _refused(
            target,
            "cleanup-ownership-mismatch",
            "The live Runner mappings cannot be attributed safely.",
            {"mapping_mismatches": mapping_errors,
             "allocation_failures": allocation_failures},
        )
    if busy_aliases:
        return _refused(
            target,
            "worktree-busy",
            "The Task Worktree has an executing Agent.",
            {"aliases": busy_aliases},
        )

    # A named Worktree branch replaces the registered branch in every check
    # below, and the removal keeps both branches.
    mismatched   = worktree_branch is not None and worktree_branch != target.branch
    expected_ref = "refs/heads/" + (worktree_branch if mismatched else target.branch)
    records = registered_worktrees(target.project.repository)
    path_records = [
        record for record in records if record.get("worktree") == str(target.worktree)
    ]
    branch_records = [
        record for record in records if record.get("branch") == expected_ref
    ]
    branch_exists = git_succeeds(
        target.project.repository,
        "show-ref",
        "--verify",
        "--quiet",
        expected_ref,
    )
    worktree_exists = os.path.lexists(str(target.worktree))
    # Task completion does not retire its members: their stopped mappings stay
    # as standby Agents. Only unstarted allocations are disposable resources.
    unstarted = [directory for directory in mappings
                 if not (directory / "mapping.yml").is_file()]
    if not worktree_exists and not path_records and (
            mismatched or (not branch_exists and not branch_records)):
        return _already_cleaned(target)
    # Integration retains the exact accepted branch even after its Worktree and
    # mappings have been removed. Absence alone never authorizes ref deletion.
    branch_only = (
        not mismatched and branch_exists and not worktree_exists and not path_records
        and not branch_records and not unstarted and target.candidate is not None
        and run_git(target.project.repository, "rev-parse", expected_ref) == target.candidate
    )
    if not branch_only and (
        not branch_exists
        or not worktree_exists
        or target.worktree.is_symlink()
        or not target.worktree.is_dir()
        or len(path_records) != 1
        or path_records[0].get("branch") != expected_ref
        or len(branch_records) != 1
    ):
        return _refused(
            target,
            "cleanup-ownership-mismatch",
            "The canonical Task Worktree and branch cannot be verified.",
            {"worktree": str(target.worktree), "branch": target.branch},
        )

    status = [] if branch_only else run_git(
        target.worktree, "status", "--porcelain", "--untracked-files=all"
    ).splitlines()
    if status:
        return _refused(
            target,
            "cleanup-dirty",
            "The Task Worktree is not clean.",
            {"worktree_status": status},
        )
    task_commit = (target.candidate if branch_only else
                     run_git(target.project.repository, "rev-parse", expected_ref))
    # Another branch belongs to this Task only when it carries the Task's
    # accepted candidate; any other checkout stays a foreign Worktree.
    if mismatched and (target.candidate is None or not git_succeeds(
            target.project.repository, "merge-base", "--is-ancestor", target.candidate, task_commit)):
        return _refused(
            target,
            "cleanup-ownership-mismatch",
            "The Worktree branch does not contain the Task's accepted candidate.",
            {"worktree_branch": worktree_branch, "task_commit": task_commit,
             "candidate": target.candidate},
        )
    content_integrated = None
    # A cancelled Task's own branch is removed unmerged; its tip is reported.
    cancelled = target.cancelled and not mismatched
    if not cancelled and not git_succeeds(
        target.project.repository,
        "merge-base",
        "--is-ancestor",
        task_commit,
        target.project.dev_commit,
    ) and (branch_only or (content_integrated := _content_integrated(target, task_commit)) is None):
        return _refused(
            target,
            "cleanup-not-integrated",
            "The Task branch is not merged into registered dev.",
            {
                "integration_branch": target.project.integration_branch,
                "integration_commit": target.project.dev_commit,
                "task_commit": task_commit,
            },
        )

    completed_actions: list[str] = []
    try:
        for directory in unstarted:
            trace = next(target.task_directory.glob("teams/*/traces/" + directory.name))
            directory.rename(trace / "runner")
        # A shared Worktree user can start between the initial check and removal.
        # Hold the same lock as every execution startup through resource deletion.
        with execution_start_lock(target.project.runner_directory):
            remaining, errors, busy = _task_mappings(target)
            remaining = [directory for directory in remaining
                         if not (directory / "mapping.yml").is_file()]
            if errors or busy or (branch_only and remaining):
                return _refused(target, "worktree-busy", "The Worktree is still in use.",
                                {"aliases": busy, "mapping_mismatches": errors,
                                 "completed_actions": completed_actions})
            if branch_only:
                # Recheck under the startup lock: a new allocation must not lose
                # its branch after the earlier absence/ownership checks.
                records = registered_worktrees(target.project.repository)
                if os.path.lexists(str(target.worktree)) or any(
                    record.get("worktree") == str(target.worktree)
                    or record.get("branch") == expected_ref for record in records
                ):
                    return _refused(target, "cleanup-ownership-mismatch",
                                    "The Task resources changed during cleanup.", {})
            else:
                run_git(target.project.repository, "worktree", "remove", str(target.worktree))
                if os.path.lexists(str(target.worktree)):
                    raise OSError("Task Worktree path still exists")
                completed_actions.append("worktree-removed")
            if not mismatched:
                _delete_branch_if_dev_unchanged(target, task_commit)
                completed_actions.append("branch-removed")
    except (OSError, RunnerError, shutil.Error) as error:
        return _refused(
            target,
            "cleanup-failed",
            "The Task Worktree could not be cleaned up.",
            {"completed_actions": completed_actions,
             **({"cause": error.as_document()} if isinstance(error, RunnerError) else {})},
        )
    return CleanupResponse(
        document={
            "task_id": target.task_id,
            "cleanup_status": "cleaned",
            "worktree_path": str(target.worktree),
            "branch": target.branch,
            "aliases_removed": [directory.name for directory in unstarted],
            "standby_aliases": [directory.name for directory in mappings
                                if directory not in unstarted],
            "evidence": {"task_disposition": "cancelled", "task_commit": task_commit} if cancelled else {
                "integration_branch": target.project.integration_branch,
                "integration_commit": target.project.dev_commit,
                "task_commit": task_commit,
                **({"content_integrated": content_integrated} if content_integrated else {}),
                **({"worktree_branch": worktree_branch, "branches_kept": [
                    branch for branch in (target.branch, worktree_branch)
                    if git_succeeds(target.project.repository, "show-ref", "--verify",
                                    "--quiet", "refs/heads/" + branch)
                ]} if mismatched else {}),
            },
        },
        succeeded=True,
    )


def _content_integrated(target: CleanupTarget, branch_head: str) -> dict[str, str] | None:
    """Accept a Worktree branch head whose content dev already holds exactly.

    A later merge on the Task branch (for example of its accepted candidate
    with another accepted line) need not be an ancestor of dev. It is still
    integrated when the accepted candidate is in dev and merging the head into
    dev conflicts nowhere and changes nothing. The head and the equal tree are
    returned so the removed ref can be recreated.
    """
    repository, dev = target.project.repository, target.project.dev_commit
    if target.candidate is None or not git_succeeds(
            repository, "merge-base", "--is-ancestor", target.candidate, dev):
        return None
    try:
        merged = run_git(repository, "merge-tree", "--write-tree", dev, branch_head).splitlines()
    except RunnerError:
        return None  # a conflict exits nonzero
    tree = run_git(repository, "rev-parse", dev + "^{tree}")
    if not merged or merged[0] != tree:
        return None
    return {"branch_head": branch_head, "tree": tree}


def _task_mappings(
    target: CleanupTarget,
    allocation_failures: dict[str, Any] | None = None,
) -> tuple[list[Path], list[str], list[str]]:
    with one_retained_scan():
        return _scan_task_mappings(target, allocation_failures)


def _scan_task_mappings(
    target: CleanupTarget,
    allocation_failures: dict[str, Any] | None = None,
) -> tuple[list[Path], list[str], list[str]]:
    sessions = target.project.runner_directory / "sessions"
    if not os.path.lexists(str(sessions)):
        return [], [], []
    if sessions.is_symlink() or not sessions.is_dir():
        raise RunnerError("GIT_FAILED", "A required cleanup operation failed.")
    mappings: list[Path] = []
    errors: list[str] = []
    busy: list[str] = []
    # A current alias spells the Task name with underscores and names the
    # whole-Team handover generation; a retained alias keeps its historical
    # hyphenated name, Team suffix and role marker.
    retained_prefix = re.escape(target.task_id + "-" + target.task_name)
    current_prefix = re.escape(
        target.task_id + "-" + target.task_name.replace("-", "_")
    )
    prefix = re.compile(
        retained_prefix + r"(?:-team[1-9][0-9]*)?@"
        + r"|" + current_prefix + r"-handover[0-9]+-"
    )
    unstarted_alias = re.compile(
        retained_prefix + r"(?:-team(?P<generation>[2-9][0-9]*|1[0-9]+))?@[deljmsrx][1-9][0-9]*"
        + r"|" + current_prefix + r"-handover(?P<handover>[0-9]+)-[A-Za-z0-9_]+@\w+"
    )
    for directory in sessions.iterdir():
        alias_candidate = prefix.match(directory.name) is not None
        mapping_file = directory / "mapping.yml"
        if not directory.is_dir() or directory.is_symlink():
            if alias_candidate:
                errors.append(directory.name)
            continue
        if not mapping_file.is_file() or mapping_file.is_symlink():
            record_file = directory / "session.yml"
            if record_file.is_file() and not record_file.is_symlink():
                try:
                    record = yaml.safe_load(record_file.read_text())
                    if record.get("retirement"):
                        read_alias_mapping(target.project.runner_directory, directory.name)
                        continue
                except (OSError, ValueError, TypeError, RunnerError, yaml.YAMLError):
                    pass
            if alias_candidate:
                match = unstarted_alias.fullmatch(directory.name)
                evidence: dict[str, Any] = {}
                if match is not None and _unstarted_session_directory(
                    target, directory, _alias_generation(match), evidence
                ):
                    mappings.append(directory)
                else:
                    errors.append(directory.name)
                    if allocation_failures is not None and evidence:
                        allocation_failures[directory.name] = evidence
            continue
        try:
            mapping = yaml.safe_load(mapping_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError):
            if alias_candidate:
                errors.append(directory.name)
            continue
        if not isinstance(mapping, dict):
            if alias_candidate:
                errors.append(directory.name)
            continue
        shares_worktree = mapping.get("worktree_path") == str(target.worktree)
        if shares_worktree:
            try:
                require_stopped_subtree(target.project.runner_directory, directory.name)
            except RunnerError:
                busy.append(directory.name)
        if mapping.get("task_id") != target.task_id or "run_id" in mapping:
            if alias_candidate:
                errors.append(directory.name)
            continue
        if not alias_candidate or not _valid_mapping(
            mapping, directory.name, target.task_id
        ):
            errors.append(directory.name)
            continue
        mappings.append(directory)
        if _process_alive(mapping["worker_pid"]) or _process_alive(
            mapping["runtime_pid"]
        ):
            busy.append(directory.name)
    return mappings, errors, busy


def _alias_generation(match: re.Match[str]) -> str:
    """Return the Team generation one unstarted Session alias names.

    A retained alias carries its Team suffix, or implies generation 1 when the
    first Team wrote none; a current alias counts whole-Team handovers from zero.
    """
    generation = match.group("generation")
    if generation is None and match.group("handover") is not None:
        generation = str(int(match.group("handover")) + 1)
    return generation or "1"


def _unstarted_session_directory(
    target: CleanupTarget, directory: Path, generation: str,
    evidence: dict[str, Any],
) -> bool:
    """Validate failed launch cleanup and expose only non-sensitive proof fields.

    The summary distinguishes launch attribution from confirmed termination;
    it never interprets diagnostic prose or a stale PID as stopping evidence.
    """
    events = directory / "events.jsonl"
    trace = (
        target.task_directory
        / "teams"
        / generation
        / "traces"
        / directory.name
        / "events.jsonl"
    )
    try:
        # The Trace entry reads the Runtime-owned native Session record through
        # a link, so these are no longer the same record. An allocation that
        # still holds no record is safe to remove; anything else must be
        # attributed by its own launch documents before removal.
        trace_valid = not (
            events.is_symlink()
            or not events.is_file()
            or trace.is_symlink()
            or not trace.is_file()
        )
        evidence["trace_valid"] = trace_valid
        launch_file = directory / "launch.yml"
        if not os.path.lexists(str(launch_file)):
            return trace_valid and events.stat().st_size == 0 and trace.stat().st_size == 0
        error_file = directory / "launch-error.yml"
        if launch_file.is_symlink() or not launch_file.is_file():
            return False
        launch = yaml.safe_load(launch_file.read_text(encoding="utf-8"))
        mapping = launch.get("mapping") if isinstance(launch, dict) else None
        launch_matches = (
            isinstance(launch, dict)
            and launch.get("operation") == "launch"
            and isinstance(mapping, dict)
            and mapping.get("alias") == directory.name
            and mapping.get("task_id") == target.task_id
            and mapping.get("team_generation") == int(generation)
            and isinstance(mapping.get("retained_batch_file"), str)
            and bool(mapping["retained_batch_file"])
        )
        evidence["launch_matches_task"] = launch_matches
        # Attribution remains useful when a Worker failed before publishing its
        # error. Missing or unreadable terminal evidence never proves stopping.
        evidence["terminal_confirmed"] = None
        if launch_matches:
            evidence["artifacts"] = _allocation_artifacts(target, directory, trace, mapping)
        if error_file.is_symlink() or not error_file.is_file():
            return False
        failure = yaml.safe_load(error_file.read_text(encoding="utf-8"))
        evidence["terminal_confirmed"] = (
            failure.get("terminal_confirmed")
            if isinstance(failure, dict) and isinstance(failure.get("terminal_confirmed"), bool)
            else None
        )
        # Never publish failure messages or diagnostics: they can contain
        # credentials or task output retained by the Runtime.
        return trace_valid and launch_matches and valid_terminal_launch_failure(failure)
    except (OSError, TypeError, ValueError, yaml.YAMLError):
        return False


def _allocation_artifacts(
    target: CleanupTarget,
    directory: Path,
    trace: Path,
    mapping: dict[str, Any],
) -> dict[str, Any]:
    """Inspect retained allocation artifacts without exposing task text or following links.

    Presence and identity field names are inspection evidence, never proof of
    process ownership or termination. Input artifacts can exist before launch.
    """
    paths = [directory / name for name in (
        "launch.yml", "launch-error.yml", "mapping.yml", "session.yml",
        "native-session.yml", "heartbeat.yml", "execution.yml", "pi-process.json",
    )]
    paths.extend((trace, trace.with_suffix(".pi") / "rpc.jsonl",
                  trace.with_suffix(".pi") / "session.jsonl",
                  trace.with_suffix(".pi") / "role-instructions.txt"))
    batch = Path(mapping["retained_batch_file"])
    if batch.is_relative_to(target.project.state_directory / "batches"):
        paths.append(batch)
    paths.extend(directory.glob("control-*"))
    result: dict[str, Any] = {}
    for path in paths:
        key = path.relative_to(target.project.harness_root).as_posix()
        try:
            if path.resolve() != path:
                result[key] = {"status": "linked"}
                continue
            metadata = path.lstat()
            if not stat.S_ISREG(metadata.st_mode):
                result[key] = {"status": "directory" if stat.S_ISDIR(metadata.st_mode) else "other"}
                continue
            item: dict[str, Any] = {"status": "file", "bytes": metadata.st_size}
            if path.suffix == ".yml" and path.parent == directory:
                document = yaml.safe_load(path.read_text(encoding="utf-8"))
                if path.name == "launch.yml" and isinstance(document, dict):
                    document = document.get("mapping")
                item["identity_fields"] = [name for name in (
                    "runtime_pid", "worker_pid", "session", "execution_id", "control_directory",
                ) if isinstance(document, dict) and document.get(name) is not None]
            if path.parent == directory and path.name in {"launch-error.yml", "pi-process.json"}:
                document = (json.loads(path.read_text(encoding="utf-8"))
                            if path.suffix == ".json" else document)
                fields = (("policy", "argv") if path.suffix == ".json" else
                          ("code", "message", "diagnostic", "terminal_confirmed"))
                item["document_type"] = type(document).__name__
                if isinstance(document, dict):
                    item["field_types"] = {name: type(document[name]).__name__
                                           for name in fields if name in document}
                    item["other_field_count"] = len(set(document) - set(fields))
                    if path.name == "pi-process.json":
                        argv = document.get("argv")
                        if isinstance(argv, list) and all(isinstance(arg, str) for arg in argv):
                            item["argv_strings"] = True
                            sessions = [argv[index + 1] for index, arg in enumerate(argv[:-1])
                                        if arg == "--session"]
                            item["requested_session_matches_trace"] = sessions == [
                                str(trace.with_suffix(".pi") / "session.jsonl")]
                        else:
                            item["argv_strings"] = False
            result[key] = item
        except FileNotFoundError:
            result[key] = {"status": "absent"}
        except (OSError, UnicodeError, ValueError, yaml.YAMLError):
            result[key] = {"status": "unreadable"}
    return result


def _valid_mapping(mapping: dict[str, Any], alias: str, task_id: str) -> bool:
    strings = ("alias", "runtime", "session", "task_id", "role", "retained_batch_file")
    return (
        all(isinstance(mapping.get(key), str) and mapping[key] for key in strings)
        and mapping["alias"] == alias
        and mapping["task_id"] == task_id
        and isinstance(mapping.get("team_generation"), int)
        and not isinstance(mapping["team_generation"], bool)
        and mapping["team_generation"] > 0
        and all(
            isinstance(mapping.get(key), int)
            and not isinstance(mapping[key], bool)
            and mapping[key] > 0
            for key in ("worker_pid", "runtime_pid")
        )
    )


def _process_alive(pid: int) -> bool:
    """Whether the recorded process still executes; an uncollected ended one does not (490)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return not process_is_zombie(pid)


def _delete_branch_if_dev_unchanged(
    target: CleanupTarget, task_commit: str
) -> None:
    """Delete only the verified ref while dev still names the checked commit."""
    project = target.project
    transaction = (
        "option no-deref\n"
        "start\n"
        "verify refs/heads/{0} {1}\n"
        "delete refs/heads/{2} {3}\n"
        "prepare\n"
        "commit\n"
    ).format(
        project.integration_branch,
        project.dev_commit,
        target.branch,
        task_commit,
    )
    try:
        run_git(project.repository, "update-ref", "--stdin", input_text=transaction)
    except RunnerError as error:
        # Git diagnostics can contain private hook/configuration output. Expose
        # only known failure classes, retaining the original command exit code.
        cause = error.__cause__
        if isinstance(cause, subprocess.CalledProcessError):
            diagnostic = cause.stderr or ""
            reason = next((label for text, label in (
                ("Permission denied", "permission denied"),
                ("File exists", "lock file already exists"),
                ("but expected", "reference changed"),
                ("cannot lock ref", "reference lock failed"),
            ) if text in diagnostic), "unclassified Git failure")
            raise RunnerError(error.code, error.message + " " + reason + ".") from error
        raise


def _refused(
    target: CleanupTarget,
    code: str,
    message: str,
    evidence: dict[str, Any],
) -> CleanupResponse:
    return CleanupResponse(
        document={
            "task_id": target.task_id,
            "cleanup_status": "refused",
            "worktree_path": str(target.worktree),
            "branch": target.branch,
            "error": {"code": code, "message": message},
            "evidence": evidence,
        },
        succeeded=False,
    )


def _unknown_refusal(
    task_id: str,
    code: str,
    message: str,
    evidence: dict[str, Any],
) -> CleanupResponse:
    return CleanupResponse(
        document={
            "task_id": task_id,
            "cleanup_status": "refused",
            "error": {"code": code, "message": message},
            "evidence": evidence,
        },
        succeeded=False,
    )


def _already_cleaned(target: CleanupTarget) -> CleanupResponse:
    return CleanupResponse(
        document={
            "task_id": target.task_id,
            "cleanup_status": "already-cleaned",
            "worktree_path": str(target.worktree),
            "branch": target.branch,
            "aliases_removed": [],
            "evidence": {"disposable_state": "absent"},
        },
        succeeded=True,
    )
