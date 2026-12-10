"""Interactive Click adapter for Harness Project initialization."""

from __future__ import annotations

from pathlib import Path

import click
import yaml

from graphtraj.workspace.project_initialization import (
    ProjectSetupError,
    existing_source_repository,
    refuse_derived_worktree,
    require_source_repository,
)
from graphtraj.configuration.project_diagnosis import DoctorError
from graphtraj.configuration.project_roles import ProjectRolesError
from graphtraj.configuration.project_configuration import configuration_exists
from graphtraj.interfaces.cli.projection import OperationCommand, invoke_tool


def _select_source_repository(harness_root: Path) -> Path:
    """Select the existing repository, asking when the default is ambiguous."""
    selected = existing_source_repository(harness_root)
    if selected is not None:
        return selected
    return require_source_repository(harness_root, click.prompt(
        "Source Repository directory",
        type=click.Path(
            exists=True,
            file_okay=False,
            dir_okay=True,
            readable=True,
            resolve_path=True,
            path_type=Path,
        ),
    ))


@click.command(cls=OperationCommand, feature="project_setup")
def setup() -> None:
    """Initialize GraphTraj in the current existing Git repository."""

    try:
        harness_root = Path.cwd().resolve()
        refuse_derived_worktree(harness_root)
        source_repository = (
            None
            if configuration_exists(harness_root)
            else _select_source_repository(harness_root)
        )
        arguments = {
            "source_repository": (
                None if source_repository is None else str(source_repository)
            ),
            "apply": False,
        }
        preview = invoke_tool("project_setup", arguments).document
    except (ProjectSetupError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    click.echo("Setup plan:")
    for action in preview["actions"]:
        click.echo("- {0}: {1}".format(action["disposition"], action["description"]))

    if preview["proposed_base"] is not None:
        click.echo("Proposed dev base: {0}".format(preview["proposed_base"]))
        if not click.confirm(
            "Create dev from {0}?".format(preview["proposed_base"]),
            default=False,
        ):
            raise click.Abort()

    try:
        result = invoke_tool("project_setup",
            {**arguments, "apply": True, "create_dev": True}
        ).document
    except (ProjectSetupError, ValueError) as error:
        raise click.ClickException(str(error)) from error

    click.echo({
        "created": "Created Integration Worktree on dev.",
        "registered": "Registered Integration Worktree on existing dev.",
        "reused": "Using registered Integration Worktree on dev.",
    }[result["integration_action"]])
    click.echo("GraphTraj project setup complete.")


@click.command(cls=OperationCommand, feature="project_doctor")
def doctor() -> None:
    """Report configuration and roles from the active Harness Project context."""
    try:
        result = invoke_tool("project_doctor", {})
    except DoctorError as error:
        raise click.UsageError(str(error)) from error
    if result.document["role_diagnostics"]:
        click.echo(str(ProjectRolesError(tuple(result.document["role_diagnostics"]))))
    elif result.document["roles_checked"]:
        click.echo("roles: OK")
    for warning in result.document.get("warnings", ()):
        click.echo("warning: " + warning)
    if result.failed:
        raise click.exceptions.Exit(1)


@click.command("runtimes", cls=OperationCommand, feature="project_runtimes")
@click.option(
    "--project",
    default=None,
    help="Project directory to probe (default: current working directory).",
)
def runtimes(project: str | None) -> None:
    """Probe local Agent Runtimes and this project's integration status."""
    arguments = {"project": project} if project is not None else {}
    try:
        result = invoke_tool("project_runtimes", arguments, allow_outside_cwd=True)
    except (OSError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result.document, sort_keys=False, allow_unicode=True), nl=False)
