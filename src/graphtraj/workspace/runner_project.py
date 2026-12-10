"""Project discovery and Git Worktree provisioning for Agent Runner."""

from __future__ import annotations

from graphtraj.configuration.project_configuration import runner_directory as project_runner_directory

import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List

from graphtraj.execution.runner_models import (
    Project,
    RunnerError,
    Task,
)
from graphtraj.configuration.project_configuration import (
    ProjectConfiguration,
    ProjectConfigurationError,
    load_project_configuration,
)
from graphtraj.configuration.project_roles import ProjectRolesError, load_project_roles


ALLOWLISTED_RUNTIMES = frozenset({"codex", "pi"})


def provision_worktree(
    project: Project,
    task: Task,
    branch: str,
    worktree: Path,
) -> None:
    """Reuse or create the one deterministic Task Worktree from validated dev."""

    if preflight_worktree(project, task, branch, worktree):
        return
    expected_branch = "refs/heads/{0}".format(branch)
    branch_exists = git_succeeds(
        project.repository,
        "show-ref",
        "--verify",
        "--quiet",
        expected_branch,
    )
    try:
        worktree.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise RunnerError(
            "WORKTREE_PROVISION_FAILED",
            "The derived Task Worktree could not be provisioned from dev.",
        ) from error
    try:
        if branch_exists:
            run_git(project.repository, "worktree", "add", str(worktree), branch)
        else:
            run_git(
                project.repository,
                "worktree",
                "add",
                "-b",
                branch,
                str(worktree),
                project.dev_commit,
            )
    except RunnerError as error:
        raise RunnerError(
            "WORKTREE_PROVISION_FAILED",
            "The derived Task Worktree could not be provisioned from dev. " + error.message,
        ) from error

    # Retain the existing ownership link before any post-add validation can fail.
    # Retry can then attribute this clean Worktree without inventing a Session.
    evidence = project.state_directory / "tasks" / (task.task_id + "-" + task.task_name)
    try:
        (worktree / ".state").symlink_to(
            os.path.relpath(evidence, worktree), target_is_directory=True,
        )
    except OSError as error:
        raise RunnerError(
            "STATE_LINK_FAILED", "The Task Worktree ownership link could not be retained.",
        ) from error

    record = next(
        (
            item
            for item in registered_worktrees(project.repository)
            if _resolve_path(
                Path(item["worktree"]),
                code="GIT_FAILED",
                message="Could not resolve a listed Git Worktree path.",
                allow_missing=True,
            )
            == worktree
        ),
        None,
    )
    if (
        record is None
        or record.get("branch") != expected_branch
        or run_git(worktree, "rev-parse", "--git-common-dir") == ""
        or (
            branch_exists
            and run_git(worktree, "rev-parse", "HEAD") != project.dev_commit
        )
    ):
        raise RunnerError(
            "WORKTREE_PROVISION_FAILED",
            "The derived Task Worktree could not be validated.",
        )


def preflight_worktree(
    project: Project,
    task: Task,
    branch: str,
    worktree: Path,
) -> bool:
    """Validate one derived Worktree without provisioning it.

    Return whether the exact registered Task Worktree already exists.
    """

    records = registered_worktrees(project.repository)
    expected_branch = "refs/heads/{0}".format(branch)
    registered = None
    for record in records:
        record_path = Path(record["worktree"]).resolve()
        record_branch = record.get("branch")
        if record_path == worktree:
            registered = record
        if record_branch == expected_branch and record_path != worktree:
            raise RunnerError(
                "WORKTREE_CONFLICT",
                "The derived Task branch is registered at a different Worktree.",
            )
    if registered is not None:
        if registered.get("branch") != expected_branch or not worktree.is_dir():
            raise RunnerError(
                "WORKTREE_CONFLICT",
                "The derived Task Worktree does not match its registered branch.",
            )
        return True
    if os.path.lexists(str(worktree)):
        raise RunnerError(
            "WORKTREE_CONFLICT",
            "The derived Task Worktree path exists but is not registered.",
        )

    branch_exists = git_succeeds(
        project.repository,
        "show-ref",
        "--verify",
        "--quiet",
        expected_branch,
    )
    if (
        branch_exists
        and run_git(project.repository, "rev-parse", expected_branch)
        != project.dev_commit
    ):
        raise RunnerError(
            "WORKTREE_CONFLICT",
            "The existing Task branch is not at the current validated dev state.",
        )
    return False


def _worktree_for_branch(repository: Path, branch: str) -> Path:
    matches = [
        _resolve_path(
            Path(record["worktree"]),
            code="GIT_FAILED",
            message="A required Git operation failed.",
        )
        for record in registered_worktrees(repository)
        if record.get("branch") == "refs/heads/{0}".format(branch)
    ]
    if len(matches) != 1:
        raise RunnerError(
            "INTEGRATION_WORKTREE_INVALID",
            "The registered dev Integration Worktree is invalid.",
        )
    return matches[0]


def registered_worktrees(repository: Path) -> List[Dict[str, str]]:
    """Return the Source Repository's current porcelain Worktree records."""

    output = run_git(repository, "worktree", "list", "--porcelain")
    records: List[Dict[str, str]] = []
    record: Dict[str, str] = {}
    for line in output.splitlines():
        if not line:
            if record:
                records.append(record)
                record = {}
            continue
        key, separator, value = line.partition(" ")
        record[key] = value if separator else ""
    if record:
        records.append(record)
    return records


def run_git(
    repository: Path,
    *arguments: str,
    input_text: str | None = None,
) -> str:
    """Run a required Git operation with stable Runner failure semantics."""

    try:
        result = subprocess.run(
            ["git", *arguments],
            cwd=repository,
            input=input_text,
            check=False,
            text=True,
            capture_output=True,
        )
    except OSError as error:
        raise RunnerError(
            "GIT_FAILED", f"{_git_action(arguments)} in {repository} could not start (errno {error.errno}).",
        ) from error
    if result.returncode != 0:
        raise RunnerError(
            "GIT_FAILED",
            f"{_git_action(arguments)} in {repository} exited {result.returncode}.",
        ) from subprocess.CalledProcessError(
            result.returncode, _git_action(arguments), stderr=result.stderr,
        )
    return result.stdout.strip()


def git_succeeds(repository: Path, *arguments: str) -> bool:
    """Run a Git predicate, distinguishing a negative result from an error."""

    try:
        result = subprocess.run(
            ["git", *arguments],
            cwd=repository,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise RunnerError(
            "GIT_FAILED",
            f"{_git_action(arguments)} in {repository} could not start (errno {error.errno}).",
        ) from error
    if result.returncode not in (0, 1):
        raise RunnerError(
            "GIT_FAILED",
            f"{_git_action(arguments)} in {repository} exited {result.returncode}.",
        )
    return result.returncode == 0


def _git_action(arguments: tuple[str, ...]) -> str:
    """Name the Git action without exposing operands, config values or stderr."""
    action = arguments[:2] if arguments[:1] == ("worktree",) else arguments[:1]
    return "git " + " ".join(action)


def _resolve_path(
    path: Path,
    *,
    code: str,
    message: str,
    allow_missing: bool = False,
) -> Path:
    """Resolve one trusted path or translate every resolution failure."""

    try:
        if allow_missing and not os.path.lexists(str(path)):
            return path.absolute()
        return path.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise RunnerError(code, message) from error


def runtime_executable(runtime_name: str) -> Path:
    """Resolve the executable for one selected reusable role Runtime."""
    if runtime_name not in ALLOWLISTED_RUNTIMES:
        raise RunnerError(
            "RUNTIME_UNSUPPORTED",
            "The selected Agent Runtime is not supported by this Runner.",
        )
    unavailable = f"The selected Agent Runtime executable '{runtime_name}' is unavailable."
    executable = shutil.which(runtime_name)
    if executable is None:
        raise RunnerError("RUNTIME_EXECUTABLE_INVALID", unavailable)
    resolved = _resolve_path(
        Path(executable),
        code="RUNTIME_EXECUTABLE_INVALID",
        message=unavailable,
    )
    if not resolved.is_file() or not os.access(resolved, os.X_OK):
        raise RunnerError("RUNTIME_EXECUTABLE_INVALID", unavailable)
    return resolved


def discover_project(
    cwd: Path,
    *,
    require_clean_integration: bool = True,
) -> Project:
    """Discover one project from its single general configuration."""

    configuration = _load_graphtraj_configuration(cwd)
    try:
        roles = load_project_roles(configuration.harness_root)
    except ProjectRolesError as error:
        raise RunnerError("ROLE_CONFIG_INVALID", str(error)) from error
    invalid = "GraphTraj Config contains invalid project paths."
    repository = configuration.project_root
    common = _validate_source_repository(repository, invalid)
    branch = "dev"
    integration = _worktree_for_branch(repository, branch)
    expected_integration = _resolve_path(
        configuration.integration_worktree,
        code="INTEGRATION_WORKTREE_INVALID",
        message="The registered dev Integration Worktree is invalid.",
    )
    if integration != expected_integration or not integration.is_dir():
        raise RunnerError(
            "INTEGRATION_WORKTREE_INVALID",
            "The registered dev Integration Worktree is invalid.",
        )
    if require_clean_integration and run_git(
        integration, "status", "--porcelain"
    ):
        raise RunnerError(
            "INTEGRATION_WORKTREE_DIRTY",
            "The dev Integration Worktree must be clean before launch.",
        )
    dev_commit = run_git(repository, "rev-parse", "refs/heads/{0}".format(branch))
    if run_git(integration, "rev-parse", "HEAD") != dev_commit:
        raise RunnerError(
            "INTEGRATION_WORKTREE_INVALID",
            "The dev Integration Worktree is not at the registered dev state.",
        )
    return Project(
        harness_root=configuration.harness_root,
        repository=repository,
        common_directory=common,
        runner_directory=project_runner_directory(configuration.harness_root),
        worktree_root=configuration.agent_worktrees,
        state_directory=_resolve_path(
            configuration.state,
            code="PROJECT_CONFIG_MISMATCH",
            message=invalid,
            allow_missing=True,
        ),
        documents_directory=configuration.docs,
        integration_branch=branch,
        integration_worktree=integration,
        dev_commit=dev_commit,
        roles=roles,
        max_concurrency=configuration.max_concurrency,
    )


def discover_runner_directory(cwd: Path) -> Path:
    """Locate Runner-owned transport state from the Harness Project Root."""
    configuration = _load_graphtraj_configuration(cwd)
    return project_runner_directory(configuration.harness_root)


def discover_project_root(cwd: Path) -> Path:
    """Locate the Harness Project Root that contains one working directory.

    A Batch dispatch may be invoked from inside the project, such as from the
    Task Worktree of the Session that dispatches it, so the entry walks up
    from its own working directory instead of trusting a projected root path.
    When an Agent Session inside the project resolves its root this way, the
    directory it resolves is the same one Main reaches from the project root.

    A Worktree derived from a single-repository project checks out the
    committed ``.graphtraj/config.yml`` too. Such a derived Worktree is never
    a project of its own, so the walk continues to the project that owns it.
    """
    current = _resolve_path(
        cwd,
        code="PROJECT_NOT_FOUND",
        message="Agent Runner must be invoked from the Harness Project Root.",
    )
    candidates = (current, *current.parents)
    for index, candidate in enumerate(candidates):
        try:
            configuration = load_project_configuration(candidate)
        except ProjectConfigurationError:
            continue
        if _is_derived_worktree(candidate, candidates[index + 1:]):
            continue
        return configuration.harness_root
    raise RunnerError(
        "PROJECT_NOT_FOUND",
        "Agent Runner must be invoked from the Harness Project Root.",
    )


def resolve_project_root(cwd: Path | None = None) -> Path:
    """Return the project root a project-scoped operation called from ``cwd`` acts on.

    A call from a project subdirectory or from one of its derived Agent
    Worktrees resolves to the owning Harness Project Root through
    :func:`discover_project_root`. Where no project contains the directory,
    the directory itself is returned, so the caller's own configuration
    loading or probing still reports a missing or invalid configuration
    there exactly as before.
    """
    base = (cwd or Path.cwd()).resolve()
    try:
        return discover_project_root(base)
    except RunnerError as error:
        if error.code != "PROJECT_NOT_FOUND":
            raise
        return base


def in_derived_worktree(directory: Path) -> bool:
    """Return whether ``directory`` lies in an Agent Worktree derived from a project.

    This covers the ``dev`` Integration Worktree, each Task Worktree and
    their subdirectories, for single-repository and external Harness
    projects alike. An independent project nested elsewhere is not one.
    """
    current = directory.resolve()
    candidates = (current, *current.parents)
    return any(
        _is_derived_worktree(candidate, candidates[index + 1:])
        for index, candidate in enumerate(candidates)
    )


def _is_derived_worktree(candidate: Path, ancestors: tuple[Path, ...]) -> bool:
    """Return whether ``candidate`` is an Agent Worktree of an outer project.

    Parameters
    ----------
    candidate
        A resolved directory. :func:`discover_project_root` passes one that
        holds a readable GraphTraj configuration; :func:`in_derived_worktree`
        passes any directory or ancestor of the directory it checks.
    ancestors
        The candidate's parents, nearest first.

    Returns
    -------
    bool
        True when an enclosing project's ``agent_worktrees`` contains the
        candidate, or when the candidate is a linked Git Worktree whose main
        repository (or that repository's parent, an outer Harness) is a
        project whose ``agent_worktrees`` contains it. An independent project
        nested in another directory is neither, so it stays its own root.
    """
    owners = list(ancestors)
    pointer = candidate / ".git"
    if pointer.is_file():
        main = _main_repository(pointer)
        if main is not None:
            owners.extend((main, main.parent))
    for owner in owners:
        try:
            agent_worktrees = load_project_configuration(owner).agent_worktrees
        except ProjectConfigurationError:
            continue
        if candidate != owner and candidate.is_relative_to(agent_worktrees):
            return True
    return False


def _main_repository(pointer: Path) -> Path | None:
    """Return the main working tree of the linked Worktree whose ``.git`` file is ``pointer``.

    The pointer names the Worktree's private Git directory; its ``commondir``
    names the shared ``.git`` directory, whose parent is the main working
    tree. Anything unreadable or of another shape yields None.
    """
    try:
        prefix, _, value = pointer.read_text(encoding="utf-8").strip().partition(":")
        if prefix != "gitdir" or not value.strip():
            return None
        private = (pointer.parent / value.strip()).resolve()
        common = (private / (private / "commondir").read_text(encoding="utf-8").strip()).resolve()
    except (OSError, UnicodeError):
        return None
    return common.parent if common.name == ".git" else None


def _load_graphtraj_configuration(cwd: Path) -> ProjectConfiguration:
    root = _resolve_path(
        cwd,
        code="PROJECT_NOT_FOUND",
        message="Agent Runner must be invoked from the Harness Project Root.",
    )
    try:
        return load_project_configuration(root)
    except ProjectConfigurationError as error:
        raise RunnerError("PROJECT_CONFIG_MISMATCH", str(error)) from error


def _validate_source_repository(
    repository: Path,
    invalid: str,
) -> Path:
    try:
        top_level = _resolve_path(
            Path(run_git(repository, "rev-parse", "--show-toplevel")),
            code="PROJECT_CONFIG_MISMATCH",
            message=invalid,
        )
        common_text = run_git(repository, "rev-parse", "--git-common-dir")
        discovered_common = Path(common_text)
        if not discovered_common.is_absolute():
            discovered_common = repository / discovered_common
        discovered_common = _resolve_path(
            discovered_common,
            code="PROJECT_CONFIG_MISMATCH",
            message=invalid,
        )
    except RunnerError as error:
        raise RunnerError("PROJECT_CONFIG_MISMATCH", invalid) from error
    if top_level != repository:
        raise RunnerError("PROJECT_CONFIG_MISMATCH", invalid)
    return discovered_common
