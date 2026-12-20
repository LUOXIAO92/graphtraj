"""Task command parsing and presentation."""

from pathlib import Path

import click
import yaml

from graphtraj.configuration.project_configuration import (
    ProjectConfigurationError,
)
from graphtraj.workspace.git_repository import GitRepositoryError
from graphtraj.execution.runner_models import RunnerError
from graphtraj.interfaces.cli.projection import (
    OperationCommand,
    OperationGroup,
    format_document,
    invoke_tool,
)

_JSON_OPTION_HELP = "Emit structured JSON output instead of YAML."
_FILE_FORMAT_NOTE = "Accepts both .json and .yml/.yaml files."


@click.group(cls=OperationGroup)
def task() -> None:
    """Register Tasks and inspect their current Task Graph."""


@task.command("register", cls=OperationCommand, feature="task_register")
@click.option(
    "--task-file",
    required=True,
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help=f"Task definition or atomic batch file. {_FILE_FORMAT_NOTE}",
)
def register_command(task_file: Path) -> None:
    """Register one accepted Task definition or an atomic batch from a JSON or YAML file."""

    try:
        issue = yaml.safe_load(task_file.read_text(encoding="utf-8"))
        document = invoke_tool("task_register", issue).document
    except (
        OSError,
        UnicodeError,
        ValueError,
        yaml.YAMLError,
        ProjectConfigurationError,
    ) as error:
        raise click.ClickException(str(error)) from error
    if "tasks" in document:
        click.echo(yaml.safe_dump(document, sort_keys=False, allow_unicode=True), nl=False)
    else:
        click.echo(document["task_directory"])


@task.command("revise", cls=OperationCommand, feature="task_revise")
@click.option(
    "--revision-file",
    required=True,
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help=f"Task graph revision file. {_FILE_FORMAT_NOTE}",
)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True, default=False, help=_JSON_OPTION_HELP)
def revise_command(revision_file: Path, dry_run: bool, as_json: bool) -> None:
    """Apply one validated product-preserving Task Graph revision."""

    try:
        revision = yaml.safe_load(revision_file.read_text(encoding="utf-8"))
        if dry_run and isinstance(revision, dict):
            revision["dry_run"] = True
        recorded = invoke_tool("task_revise", revision).document
    except (
        OSError,
        UnicodeError,
        ValueError,
        yaml.YAMLError,
        ProjectConfigurationError,
    ) as error:
        raise click.ClickException(str(error)) from error
    click.echo(format_document(recorded, as_json=as_json), nl=False)


@task.command("graph", cls=OperationCommand, feature="task_graph")
@click.option("--schema", is_flag=True)
@click.option("--view", type=click.Choice(["current", "full"]), default="current")
@click.option("--task-id", default=None)
@click.option("--details", multiple=True)
@click.option("--export-revision", "export_revision", default=None)
@click.option("--json", "as_json", is_flag=True, default=False, help=_JSON_OPTION_HELP)
def graph_command(
    schema: bool,
    view: str,
    task_id: str | None,
    details: tuple[str, ...],
    export_revision: str | None,
    as_json: bool,
) -> None:
    """Generate the current Task DAG and readiness view as YAML or JSON."""

    arguments: dict[str, object] = {"schema": schema, "view": view, "details": list(details)}
    if task_id is not None:
        arguments["task_id"] = task_id
    if export_revision is not None:
        arguments["export_file"] = export_revision
    try:
        graph = invoke_tool("task_graph", arguments).document
    except (
        OSError,
        UnicodeError,
        ValueError,
        yaml.YAMLError,
        ProjectConfigurationError,
    ) as error:
        raise click.ClickException(str(error)) from error
    click.echo(format_document(graph, as_json=as_json), nl=False)


@task.command("members", cls=OperationCommand, feature="task_members")
@click.option("--summary-task-id", default=None)
@click.option("--json", "as_json", is_flag=True, default=False, help=_JSON_OPTION_HELP)
def members_command(summary_task_id: str | None, as_json: bool) -> None:
    """List member Agents of current summary Tasks or of one chosen summary."""

    arguments = {} if summary_task_id is None else {"summary_task_id": summary_task_id}
    try:
        members = invoke_tool("task_members", arguments).document
    except (OSError, UnicodeError, ValueError, yaml.YAMLError,
            ProjectConfigurationError, RunnerError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(format_document(members, as_json=as_json), nl=False)


@task.command("complete", cls=OperationCommand, feature="task_complete")
@click.option(
    "--completion-file",
    required=True,
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help=f"Task completion payload file. {_FILE_FORMAT_NOTE}",
)
@click.option("--json", "as_json", is_flag=True, default=False, help=_JSON_OPTION_HELP)
def complete_command(completion_file: Path, as_json: bool) -> None:
    """Accept a task's own non-file result after its necessary children finish."""
    try:
        request = yaml.safe_load(completion_file.read_text(encoding="utf-8"))
        result = invoke_tool("task_complete", request).document
    except (OSError, UnicodeError, ValueError, yaml.YAMLError, ProjectConfigurationError, RunnerError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(format_document(result, as_json=as_json), nl=False)


@task.command("update", cls=OperationCommand, feature="task_update")
@click.option(
    "--state-file",
    required=True,
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help=f"Task state transition file. {_FILE_FORMAT_NOTE}",
)
@click.option("--json", "as_json", is_flag=True, default=False, help=_JSON_OPTION_HELP)
def update_command(state_file: Path, as_json: bool) -> None:
    """Apply one evidence-backed current Task state transition."""

    try:
        change = yaml.safe_load(state_file.read_text(encoding="utf-8"))
        recorded = invoke_tool("task_update", change).document
    except (
        OSError,
        UnicodeError,
        ValueError,
        yaml.YAMLError,
        ProjectConfigurationError,
    ) as error:
        raise click.ClickException(str(error)) from error
    click.echo(format_document(recorded, as_json=as_json), nl=False)


@task.command("extend-budget", cls=OperationCommand, feature="task_extend_budget")
@click.option("--task-id", required=True)
@click.option("--additional-minutes", required=True, type=float)
@click.option("--reason", required=True)
@click.option("--caused-by", multiple=True)
@click.option("--resume/--no-resume", default=False)
@click.option("--json", "as_json", is_flag=True, default=False, help=_JSON_OPTION_HELP)
def extend_budget_command(
    task_id: str,
    additional_minutes: float,
    reason: str,
    caused_by: tuple[str, ...],
    resume: bool,
    as_json: bool,
) -> None:
    """Extend a Task's execution budget by a positive increment in minutes."""

    minutes: int | float = (
        int(additional_minutes)
        if additional_minutes.is_integer()
        else additional_minutes
    )
    arguments: dict[str, object] = {
        "task_id":            task_id,
        "additional_minutes": minutes,
        "reason":             reason,
        "resume":             resume,
    }
    if caused_by:
        arguments["caused_by_event_ids"] = list(caused_by)
    try:
        recorded = invoke_tool("task_extend_budget", arguments).document
    except (
        OSError,
        UnicodeError,
        ValueError,
        yaml.YAMLError,
        ProjectConfigurationError,
        RunnerError,
    ) as error:
        raise click.ClickException(str(error)) from error
    click.echo(format_document(recorded, as_json=as_json), nl=False)


@task.command("backup", cls=OperationCommand, feature="task_backup")
@click.option("--task-id", default=None)
@click.option("--repository", default=None)
@click.option("--host", default=None)
@click.option("--confirm-remote", default=None)
@click.option("--all", "sync_all", is_flag=True, default=False)
@click.option("--overview/--no-overview", default=None)
@click.option("--json", "as_json", is_flag=True, default=False, help=_JSON_OPTION_HELP)
def backup_command(
    task_id: str | None,
    repository: str | None,
    host: str | None,
    confirm_remote: str | None,
    sync_all: bool,
    overview: bool | None,
    as_json: bool,
) -> None:
    """Back up one local Task or synchronize the project Task Graph to GitHub Issues."""

    payload: dict[str, object] = {}
    if task_id is not None:
        payload["task_id"] = task_id
    if repository is not None:
        payload["repository"] = repository
    if host is not None:
        payload["host"] = host
    if confirm_remote is not None:
        payload["confirm_remote"] = confirm_remote
    if sync_all:
        payload["all"] = True
    if overview is not None:
        payload["overview"] = overview
    try:
        result = invoke_tool("task_backup", payload)
    except (OSError, ValueError, ProjectConfigurationError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(format_document(result.document, as_json=as_json), nl=False)
    if result.failed:
        raise click.ClickException("Backup was not published; see the reported result")


@click.group("delivery-state", cls=OperationGroup)
def delivery_state() -> None:
    """Apply semantic state requests with their authoritative facts."""


@delivery_state.command("apply", cls=OperationCommand, feature="delivery_state_apply")
@click.option(
    "--request-file",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help=f"Semantic state request file. {_FILE_FORMAT_NOTE}",
)
@click.option(
    "--facts-file",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help=f"Authoritative state facts file. {_FILE_FORMAT_NOTE}",
)
def apply_command(request_file: Path, facts_file: Path) -> None:
    """Validate and atomically apply one semantic state request."""

    try:
        request = yaml.safe_load(request_file.read_text(encoding="utf-8"))
        facts = yaml.safe_load(facts_file.read_text(encoding="utf-8"))
        recorded = invoke_tool("delivery_state_apply",
            {"request": request, "facts": facts}
        ).document
    except (OSError, UnicodeError, ValueError, yaml.YAMLError, RunnerError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(recorded, sort_keys=False, allow_unicode=True), nl=False)


@click.command("integrate", cls=OperationCommand, feature="task_integrate")
@click.option("--task-id")
@click.option("--resolve-conflict", metavar="DIAGNOSIS")
@click.option("--confirm-resolution", "confirmed_commit")
@click.option("--role")
@click.option("--push-remote")
@click.option("--push-worktree")
@click.argument("validation_command", nargs=-1, type=click.UNPROCESSED)
def integrate_command(
    task_id: str,
    resolve_conflict: str | None,
    role: str | None,
    confirmed_commit: str | None,
    push_remote: str | None,
    push_worktree: str | None,
    validation_command: tuple[str, ...],
) -> None:
    """Merge or recover an accepted Task under its actual task authority.

    After escalation, COMMAND (after --) must match the retained validation.
    """

    from graphtraj.interfaces.cli.delivery import _budget_notices, _emit_result

    with _budget_notices():
        try:
            payload = {
                "task_id":            task_id,
                "validation_command": list(validation_command),
                "resolve_conflict":   resolve_conflict,
                "confirmed_commit":   confirmed_commit,
                "role":               yaml.safe_load(role) if role is not None else None,
            }
            if push_remote is not None:
                payload["push_remote"] = push_remote
            if push_worktree is not None:
                payload["push_worktree"] = push_worktree
            result = invoke_tool("task_integrate", payload)
        except (OSError, ValueError, GitRepositoryError, ProjectConfigurationError, yaml.YAMLError, RunnerError) as error:
            _emit_result({"error": str(error)})
            raise click.ClickException(str(error)) from error
        _emit_result(result.document)
    if result.failed:
        raise click.ClickException("Integration failed; see retained evidence")


task.add_command(integrate_command)
