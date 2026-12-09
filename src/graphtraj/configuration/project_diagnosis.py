"""Diagnose Harness Project configuration and reusable roles."""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from graphtraj.configuration.project_configuration import (
    ProjectConfiguration,
    ProjectConfigurationError,
    configuration_exists,
    load_project_configuration,
)
from graphtraj.configuration.project_roles import (
    ProjectRoles,
    ProjectRolesError,
    load_project_roles,
    resolve_preset,
    roles_exist,
)


def _doctor_harness_root(cwd: Path) -> Path:
    """Return the project root, rejecting a known Harness child worktree."""

    if configuration_exists(cwd):
        return cwd
    for ancestor in cwd.parents:
        if configuration_exists(ancestor):
            raise DoctorError("Run doctor from the Harness Project Root.")
    return cwd


class DoctorError(ValueError):
    """The requested directory is not a supported diagnostic context."""


@dataclass(frozen=True)
class ProjectDiagnosis:
    """Reusable-role diagnostics without terminal output.

    ``warnings`` are non-blocking findings, such as Source Repository commits
    the ``dev`` Integration Worktree does not contain yet; they never fail
    the diagnosis.
    """

    roles_checked:    bool
    role_diagnostics: Tuple[str, ...]
    warnings:         Tuple[str, ...] = ()

    @property
    def succeeded(self) -> bool:
        """Return whether the checked roles are valid."""
        return not self.role_diagnostics


def _git_output(repository: Path, *arguments: str) -> Optional[str]:
    """Return one read-only Git command's stripped output, or ``None`` when it fails."""
    try:
        result = subprocess.run(
            ["git", *arguments],
            cwd=repository,
            check=False,
            text=True,
            capture_output=True,
        )
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _source_branch(repository: Path, integration_branch: str) -> Optional[str]:
    """Return the Source Repository's checked-out branch, else its ``main`` or ``master``."""
    current = _git_output(repository, "symbolic-ref", "--quiet", "--short", "HEAD")
    if current and current != integration_branch:
        return current
    for branch in ("main", "master"):
        if _git_output(repository, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch):
            return branch
    return None


def _integration_warnings(configuration: ProjectConfiguration) -> Tuple[str, ...]:
    """Warn when the Source Repository branch has commits ``dev`` does not contain.

    Checks only Git ancestry (``dev..<branch>``); nothing is fetched, merged
    or written. A project without the ``dev`` Integration Worktree or branch
    has nothing to compare.
    """
    from graphtraj.workspace.project_initialization import INTEGRATION_BRANCH

    repository  = configuration.project_root
    integration = configuration.integration_worktree
    if not integration.is_dir() or not _git_output(
        repository, "rev-parse", "--verify", "--quiet", "refs/heads/" + INTEGRATION_BRANCH,
    ):
        return ()
    branch = _source_branch(repository, INTEGRATION_BRANCH)
    if branch is None:
        return ()
    ahead = _git_output(
        repository, "rev-list", "--count",
        "refs/heads/{0}..refs/heads/{1}".format(INTEGRATION_BRANCH, branch),
    )
    if not ahead or ahead == "0":
        return ()
    return (
        "{0} has {1} commit(s) not in {2}; the dev Integration Worktree and new Task "
        "Worktrees do not see them. Fast-forward or merge them into {2}: "
        "git -C {3} merge --ff-only {0} (or git -C {3} merge {0} when the branches "
        "have diverged).".format(
            shlex.quote(branch), ahead, INTEGRATION_BRANCH, shlex.quote(str(integration)),
        ),
    )


def _launch_diagnostics(roles: ProjectRoles) -> Tuple[str, ...]:
    """Report the refusal a Claude or Antigravity role's launch would hit, starting nothing."""
    from graftling import AgentsError

    from graphtraj.runtimes.antigravity.child import prepare_role
    from graphtraj.runtimes.claude.adapter import check_role_settings
    from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError

    diagnostics = []
    for reference, preset in roles.presets.items():
        try:
            # A connection role names its Runtime only once it resolves.
            settings = resolve_preset(preset)
            if settings.runtime == "claude":
                check_role_settings(settings)
            if settings.runtime == "antigravity":
                # The same graftling check create and Runner members run; nothing starts.
                prepare_role(settings, Path.cwd())
        except AgentsError as error:
            diagnostics.append("{0}: {1}".format(reference, error.message))
        except RuntimeAdapterError as error:
            diagnostics.append("{0}: {1}".format(reference, error.message))
        except ProjectRolesError as error:
            diagnostics.extend("{0}: {1}".format(reference, item) for item in error.diagnostics)
    return tuple(diagnostics)


def _planned_role_warnings(configuration: ProjectConfiguration) -> Tuple[str, ...]:
    """Warn about active unfinished Tasks planning roles roles.yml lacks.

    Finished and retired Tasks keep the roles they were planned with, so a
    later roles.yml change never flags them. Unreadable Tasks are left to
    the Task Graph reads, which report them.
    """
    from graphtraj.execution.execution_budget import (
        ExecutionBudgetError,
        read_execution_budget,
        unplanned_session_roles,
    )
    from graphtraj.graph.task_graph import _load_state, configured_role_names

    names    = configured_role_names(configuration.harness_root)
    warnings = []
    for path in sorted((configuration.state / "tasks").glob("*/task.yml")):
        try:
            task_id, record = _load_state(path)
            budget          = read_execution_budget(record["body"])
        except (OSError, ValueError, ExecutionBudgetError):
            continue
        if budget is None or not record["active"] or record["status"] == "integrated":
            continue
        unknown = unplanned_session_roles(budget, names)
        if unknown:
            warnings.append(
                "Task {0} plans Sessions for roles roles.yml does not configure: "
                "{1}. Revise its execution_budget.planned_sessions with task_revise "
                "before dispatching those roles.".format(task_id, ", ".join(unknown))
            )
    return tuple(warnings)


def diagnose_project(cwd: Path) -> ProjectDiagnosis:
    """Check configuration and roles without mutation or Skill discovery.

    Invalid roles are returned as diagnostics. A wrong Harness context or
    invalid project configuration raises DoctorError. An initialized project
    whose Source Repository branch is ahead of ``dev`` gets a warning, as does
    each active unfinished Task planning Sessions for a role roles.yml lacks.
    """
    harness_root = _doctor_harness_root(cwd.resolve())
    warnings: Tuple[str, ...] = ()
    if configuration_exists(harness_root):
        try:
            configuration = load_project_configuration(harness_root)
        except ProjectConfigurationError as error:
            raise DoctorError(str(error)) from error
        warnings = _integration_warnings(configuration)
    roles_checked = configuration_exists(harness_root) or roles_exist(harness_root)
    diagnostics = ()
    if roles_checked:
        try:
            diagnostics = _launch_diagnostics(load_project_roles(harness_root))
        except ProjectRolesError as error:
            diagnostics = error.diagnostics
        else:
            if configuration_exists(harness_root):
                warnings += _planned_role_warnings(configuration)
    return ProjectDiagnosis(roles_checked, diagnostics, warnings)
