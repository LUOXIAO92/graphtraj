"""Click adapter for Harness Project initialization, diagnosis, and Runtime probing."""

from __future__ import annotations

from pathlib import Path
from typing import Tuple

import click

from graphtraj.configuration.project_configuration import configuration_exists
from graphtraj.configuration.project_diagnosis import DoctorError
from graphtraj.configuration.project_roles import ProjectRolesError
from graphtraj.interfaces.cli.projection import (
    OperationCommand,
    format_document,
    invoke_tool,
)
from graphtraj.workspace.host_setup import HOST_CHOICES
from graphtraj.workspace.project_initialization import (
    ProjectSetupError,
    execute_project_setup,
    existing_source_repository,
    refuse_derived_worktree,
    require_source_repository,
)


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
@click.option(
    "--project",
    default=None,
    type=str,
    help="Target Harness Project Root directory (default: current working directory).",
)
@click.option(
    "--source-repository",
    default=None,
    type=str,
    help="Source Repository directory (Harness root or direct Git child).",
)
@click.option(
    "--yes",
    "-y",
    is_flag=True,
    default=False,
    help="Apply setup non-interactively without confirmation prompts.",
)
@click.option(
    "--init-git",
    is_flag=True,
    default=False,
    help="Initialize a Git repository on main and create an initial commit when absent.",
)
@click.option(
    "--host",
    "hosts",
    multiple=True,
    type=click.Choice(HOST_CHOICES, case_sensitive=False),
    help="Configure one or more Main hosts (repeatable: auto, claude, antigravity, codex, dsh, pi).",
)
@click.option(
    "--no-sidecar",
    is_flag=True,
    default=False,
    help="Skip Antigravity managed Sidecar registration when configuring --host antigravity.",
)
@click.option(
    "--dsh-finish-check/--no-dsh-finish-check",
    default=True,
    help="Enable or disable config.finishCheck in generated DSH Main patch.",
)
@click.option(
    "--role",
    "roles",
    multiple=True,
    type=str,
    help="Declare or merge a child role preset (repeatable: <name>=<runtime>/<provider>/<model>[@read|@write] or <name>=<runtime>:<model>[@read|@write]).",
)
@click.option(
    "--backup-repo",
    default=None,
    type=str,
    help="Set config.yml backup.repository to owner/name or 'auto' (detected from origin remote).",
)
@click.option(
    "--backup-host",
    default=None,
    type=str,
    help="Optional GitHub host for backup.host (default: github.com).",
)
@click.option(
    "--agents-md/--no-agents-md",
    "write_agents_md",
    default=True,
    help="Write starter AGENTS.md template when absent (never overwrites existing file).",
)
@click.option(
    "--sync-dev/--no-sync-dev",
    default=True,
    help="Fast-forward clean dev Integration Worktree when strictly behind HEAD.",
)
def setup(
    project: str | None,
    source_repository: str | None,
    yes: bool,
    init_git: bool,
    hosts: Tuple[str, ...],
    no_sidecar: bool,
    dsh_finish_check: bool,
    roles: Tuple[str, ...],
    backup_repo: str | None,
    backup_host: str | None,
    write_agents_md: bool,
    sync_dev: bool,
) -> None:
    """Initialize GraphTraj in a project directory, optionally wiring Main hosts."""

    try:
        harness_root = (Path(project) if project is not None else Path.cwd()).resolve()
        if not harness_root.is_dir():
            raise ProjectSetupError(f"Project directory does not exist: {harness_root}")
        refuse_derived_worktree(harness_root)

        resolved_source: str | Path | None = source_repository
        if (
            resolved_source is None
            and not configuration_exists(harness_root)
            and not init_git
        ):
            existing = existing_source_repository(harness_root)
            if existing is not None:
                resolved_source = existing
            elif not yes:
                resolved_source = _select_source_repository(harness_root)

        common_kwargs = {
            "source_repository": resolved_source,
            "init_git":          init_git,
            "hosts":             hosts,
            "no_sidecar":        no_sidecar,
            "dsh_finish_check":  dsh_finish_check,
            "roles":             roles,
            "backup_repo":       backup_repo,
            "backup_host":       backup_host,
            "write_agents_md":   write_agents_md,
            "sync_dev":          sync_dev,
        }
        preview = execute_project_setup(harness_root, apply=False, **common_kwargs)
    except (ProjectSetupError, ValueError) as error:
        raise click.ClickException(str(error)) from error

    click.echo("Setup plan:")
    for action in preview["actions"]:
        click.echo("- {0}: {1}".format(action["disposition"], action["description"]))

    if not yes and preview["proposed_base"] is not None:
        click.echo("Proposed dev base: {0}".format(preview["proposed_base"]))
        if not click.confirm(
            "Create dev from {0}?".format(preview["proposed_base"]),
            default=False,
        ):
            raise click.Abort()

    try:
        result = execute_project_setup(
            harness_root,
            apply=True,
            create_dev=True,
            **common_kwargs,
        )
    except (ProjectSetupError, ValueError) as error:
        raise click.ClickException(str(error)) from error

    click.echo({
        "created":    "Created Integration Worktree on dev.",
        "registered": "Registered Integration Worktree on existing dev.",
        "reused":     "Using registered Integration Worktree on dev.",
    }[result["integration_action"]])

    if result.get("dev_sync") == "fast-forwarded":
        click.echo("Fast-forwarded dev Integration Worktree to match HEAD.")

    host_results = result.get("host_results") or {}
    if "auto" in host_results and host_results["auto"].get("detected") is None:
        click.echo(host_results["auto"]["message"])
    if "pi" in host_results:
        click.echo("Pi launch command: {0}".format(host_results["pi"]["launch_command"]))
    if "dsh" in host_results:
        click.echo("DSH launch command: {0}".format(host_results["dsh"]["launch_command"]))

    for warning in result.get("warnings", ()):
        click.echo("warning: " + warning)

    doctor_info = result.get("doctor") or {}
    if doctor_info.get("role_diagnostics"):
        click.echo(str(ProjectRolesError(tuple(doctor_info["role_diagnostics"]))))
    elif doctor_info.get("roles_checked"):
        click.echo("Doctor: roles OK")
    for warning in doctor_info.get("warnings", ()):
        click.echo("doctor warning: " + warning)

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
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
    help="Emit structured JSON output instead of YAML.",
)
def runtimes(project: str | None, as_json: bool) -> None:
    """Probe local Agent Runtimes and this project's integration status."""
    arguments = {"project": project} if project is not None else {}
    try:
        result = invoke_tool("project_runtimes", arguments, allow_outside_cwd=True)
    except (OSError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(format_document(result.document, as_json=as_json), nl=False)
