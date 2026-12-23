"""The product command surface."""

from pathlib import Path

import click
import graftling
import yaml

from graphtraj import __version__
from graphtraj.execution.runner_models import RunnerError
from graphtraj.interfaces.cli.projection import (
    OperationCommand,
    OperationGroup,
    format_document,
    invoke_tool,
)

from graphtraj.interfaces.cli.worldline import worldline
from graphtraj.interfaces.cli.project_setup import setup, doctor, runtimes
from graphtraj.interfaces.cli.task import delivery_state, task
from graphtraj.interfaces.cli.delivery import delivery
from graphtraj.interfaces.cli.finalize import bind_command
from graphtraj.interfaces.cli.mcp_adoption import refresh_mcp_command


@click.group(cls=OperationGroup)
@click.version_option(__version__, prog_name="graphtraj",
                      message=f"%(prog)s %(version)s\ngraftling {graftling.__version__}")
def main() -> None:
    """Set up GraphTraj and manage Task, Team, and Project Worldline evidence.

    Configuration lives in .graphtraj; historical Delivery Runs have no
    compatibility reader or migration."""


@click.group("roles", cls=OperationGroup)
def roles() -> None:
    """Read or authorized-change child role presets and dispatch edges."""


@roles.command("organize", cls=OperationCommand, feature="role_organization")
@click.option(
    "--change-file",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help="Role preset and dispatch-edge change file. Accepts both .json and .yml/.yaml files.",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
    help="Emit structured JSON output instead of YAML.",
)
def organize_command(change_file: Path | None, as_json: bool) -> None:
    """Preview the declared roles, or write one change the reviewer approves."""

    arguments: dict = {}
    try:
        if change_file is not None:
            arguments["change"] = yaml.safe_load(change_file.read_text(encoding="utf-8"))
        result = invoke_tool("role_organization", arguments).document
    except (OSError, UnicodeError, ValueError, yaml.YAMLError, RunnerError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(format_document(result, as_json=as_json), nl=False)


@click.group("sessions", cls=OperationGroup)
def sessions() -> None:
    """Inspect or clean attributed native Runtime sessions."""


@sessions.command("clean", cls=OperationCommand, feature="session_cleanup")
@click.option(
    "--apply",
    "apply",
    is_flag=True,
    default=False,
    help="Execute cleanup of attributed historical native sessions (default: dry-run preview).",
)
@click.option(
    "--dry-run",
    "dry_run",
    is_flag=True,
    default=False,
    help="Preview attributed candidates without deleting anything (default).",
)
@click.option(
    "--runtime",
    "runtimes",
    multiple=True,
    type=click.Choice(["antigravity", "codex", "claude", "dsh", "pi"]),
    help="Limit cleanup to one or more Runtimes (repeatable).",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
    help="Emit structured JSON output instead of YAML.",
)
def sessions_clean_command(
    apply: bool,
    dry_run: bool,
    runtimes: tuple[str, ...],
    as_json: bool,
) -> None:
    """Preview or execute fail-closed cleanup of attributed native Runtime sessions."""
    if apply and dry_run:
        raise click.UsageError("Cannot combine --apply and --dry-run.")
    arguments: dict = {"apply": bool(apply)}
    if runtimes:
        arguments["runtimes"] = list(runtimes)
    try:
        outcome = invoke_tool("session_cleanup", arguments)
    except (OSError, UnicodeError, ValueError, yaml.YAMLError, RunnerError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(format_document(outcome.document, as_json=as_json), nl=False)
    if outcome.failed:
        raise click.exceptions.Exit(1)


main.add_command(setup)
main.add_command(doctor)
main.add_command(runtimes)
main.add_command(worldline)
main.add_command(task)
main.add_command(delivery)
main.add_command(delivery_state)
main.add_command(roles)
main.add_command(sessions)

main.add_command(bind_command)
main.add_command(refresh_mcp_command)


@main.command("claude-host")
@click.option(
    "--project",
    type=click.Path(path_type=Path, file_okay=False),
    default=Path("."),
    show_default="current directory",
    help="Project whose Claude Code Main this host serves.",
)
@click.option(
    "--claude",
    multiple=True,
    type=click.Path(path_type=Path, dir_okay=False),
    help="A Claude Code executable the host accepts as its parent; repeat for several. "
         "Without it, every Claude Code CLI and Claude Desktop App binary found on this machine.",
)
@click.option("--write", is_flag=True, help="Write the files. Without --write, only print them.")
def claude_host_command(project: Path, claude: tuple[Path, ...], write: bool) -> None:
    """Preview or write the files that host Claude Code Main in a project.

    The same operation as ``python -m graphtraj.runtimes.claude.host configuration``.
    """
    from graftling.claude import claude_executables
    from graphtraj.runtimes.claude.host import NO_CLAUDE, configure_project

    executables = list(claude) or claude_executables()
    if not executables:
        raise click.UsageError(NO_CLAUDE)
    try:
        configure_project(project, executables, write)
    except (OSError, ValueError) as error:
        raise click.ClickException(str(error)) from error


@main.command("uninstall")
@click.option(
    "--project",
    type=click.Path(path_type=Path),
    help="Clean GraphTraj residue for this project directory (default: current directory; works if deleted).",
)
@click.option(
    "--orphans",
    is_flag=True,
    help="Clean Sidecars, desktop index entries and usage caches for deleted projects.",
)
@click.option(
    "--global",
    "global_mode",
    is_flag=True,
    help="Remove all GraphTraj Sidecars from Antigravity config and delete ~/.graphtraj/.",
)
@click.option(
    "--yes",
    "apply",
    is_flag=True,
    help="Apply the cleanup. Without --yes, only print a read-only preview.",
)
@click.option(
    "--home",
    type=click.Path(path_type=Path),
    help="Override the user home directory (default: $HOME).",
)
@click.option(
    "--gemini-config-dir",
    type=click.Path(path_type=Path),
    help="Override Antigravity's config directory (default: ~/.gemini/config).",
)
def uninstall_command(
    project: Path | None,
    orphans: bool,
    global_mode: bool,
    apply: bool,
    home: Path | None,
    gemini_config_dir: Path | None,
) -> None:
    """Preview or remove GraphTraj project integrations and user-directory residue."""
    from graphtraj.workspace.uninstall import uninstall

    try:
        result = uninstall(
            project=project,
            orphans=orphans,
            global_mode=global_mode,
            apply=apply,
            home=home,
            gemini_config_dir=gemini_config_dir,
        )
    except (OSError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result, sort_keys=False, allow_unicode=True), nl=False)


@main.command("migrate-agents")
@click.option("--preview", is_flag=True, help="List the isolated copy's sources without importing.")
@click.option("--snapshot", type=click.Path(path_type=Path), help="Capture associated project sources in a new isolated directory.")
@click.option("--session", "sessions", multiple=True, help="Limit a sample to an inventoried runtime:native-reference (repeatable).")
@click.option("--partition", is_flag=True, help="Verify and partition an already imported isolated copy into core/swarm; never activate a live Harness.")
@click.option("--verify", is_flag=True, help="Compare imported legacy fields, attachment bytes and captured source hashes without writing.")
@click.option("--main-session", help="Explicit current Main native identity for metadata inventory; never inferred from timestamps.")
@click.option("--against", type=click.Path(path_type=Path, exists=True), help="With --verify, compare retained swarm data to an explicit immutable public snapshot.")
@click.option("--cutover", type=click.Path(path_type=Path), help="Capture to a new external snapshot and install the stopped project's core/swarm layout.")
@click.option("--restore", type=click.Path(path_type=Path, exists=True), help="Restore this project's retained Agent cutover backup.")
@click.option("--writes-stopped", is_flag=True, help="Confirm all writers, including Main hooks, remain stopped during cutover or recovery.")
@click.option("--check-stopped", is_flag=True, help="Read-only: list every cutover stop blocker and accepted owner-exited gap; writes nothing.")
@click.option("--repair-relocated-paths", is_flag=True, help="After an installed cutover, relocate Harness-relative Task/Team paths; with --preview only list them.")
def migrate_agents_command(
    preview: bool,
    snapshot: Path | None,
    sessions: tuple[str, ...],
    partition: bool,
    verify: bool,
    main_session: str | None,
    against: Path | None,
    cutover: Path | None,
    restore: Path | None,
    writes_stopped: bool,
    check_stopped: bool,
    repair_relocated_paths: bool,
) -> None:
    """Capture, verify, cut over or recover retained Agent and Session data."""
    from graphtraj.workspace.agent_migration import migrate_agents
    from graphtraj.workspace.migration_snapshot import snapshot_project

    try:
        if repair_relocated_paths:
            from graphtraj.workspace.agent_production_migration import repair_relocated_paths as repair

            if (any((snapshot, sessions, partition, verify, main_session, against, cutover, restore, check_stopped))
                    or preview == writes_stopped):
                raise ValueError('Use --repair-relocated-paths with exactly one of --preview or --writes-stopped.')
            click.echo(yaml.safe_dump(repair(Path.cwd(), write=writes_stopped), sort_keys=False), nl=False)
            return
        if check_stopped:
            from graphtraj.workspace.agent_production_migration import stop_facts

            if any((preview, snapshot, sessions, partition, verify, main_session, against, cutover, restore, writes_stopped)):
                raise ValueError('--check-stopped is a separate read-only check.')
            click.echo(yaml.safe_dump(stop_facts(Path.cwd().resolve()), sort_keys=False), nl=False)
            return
        if cutover is not None or restore is not None:
            from graphtraj.workspace.agent_production_migration import cutover_project, restore_cutover

            if (cutover is not None and restore is not None) or any((preview, snapshot, sessions, partition, verify, against)) or (restore is not None and main_session):
                raise ValueError('Cutover and recovery are separate full-project operations.')
            result = (cutover_project(Path.cwd(), cutover, writes_stopped=writes_stopped, main_session=main_session) if cutover is not None
                      else restore_cutover(Path.cwd(), restore, writes_stopped=writes_stopped))
            click.echo(yaml.safe_dump(result, sort_keys=False), nl=False)
            return
        if writes_stopped:
            raise ValueError('--writes-stopped applies only to --cutover or --restore.')
        if against is not None and not verify:
            raise ValueError('--against requires the read-only --verify operation.')
        if snapshot is not None and (preview or sessions or partition or verify or main_session):
            raise ValueError('Snapshot capture cannot also select a migration sample or preview.')
        if partition and (preview or sessions):
            raise ValueError('Partition requires a full isolated migration, not a preview or sample.')
        if verify and (preview or partition or sessions):
            raise ValueError('Verification is a separate read-only full-copy operation.')
        if partition and (Path.cwd() / '.graphtraj/core/config.yml').is_file():
            from graphtraj.workspace.agent_cutover import partition_snapshot

            result = {'layout': partition_snapshot(Path.cwd())}
            click.echo(yaml.safe_dump(result, sort_keys=False), nl=False)
            return
        result = (snapshot_project(Path.cwd(), snapshot) if snapshot is not None
                  else migrate_agents(Path.cwd(), preview=preview, sessions=sessions, verify=verify or partition,
                                      main_session=main_session, against=against))
        if partition:
            from graphtraj.workspace.agent_cutover import partition_snapshot

            if not result['verification']['matches']:
                raise ValueError('Full archive verification failed; complete the public import before partitioning.')
            result['layout'] = partition_snapshot(Path.cwd())
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result, sort_keys=False), nl=False)


@main.command("migrate-tickets")
@click.option("--preview", is_flag=True, help="List project sources and gaps without changing state.")
@click.option("--restore", type=click.Path(path_type=Path), help="Restore a complete local pre-cutover backup.")
@click.option("--snapshot", type=click.Path(path_type=Path), help="Copy project migration data and associated source bytes to a new isolated directory.")
def migrate_tickets_command(preview: bool, restore: Path | None, snapshot: Path | None) -> None:
    """Convert this project's retained Ticket state to the Task format once.

    Stop all Agents first. The previous state and Runner records are copied
    to .graphtraj/backups and restored automatically if conversion fails."""
    from graphtraj.workspace.task_migration import migrate_project, restore_project

    try:
        if sum((preview, restore is not None, snapshot is not None)) > 1:
            raise ValueError("Choose only one of preview, snapshot or restore.")
        if snapshot is not None:
            from graphtraj.workspace.migration_snapshot import snapshot_project

            result = snapshot_project(Path.cwd(), snapshot)
        else:
            result = (restore_project(Path.cwd(), restore) if restore
                      else migrate_project(Path.cwd(), preview=preview))
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result, sort_keys=False, allow_unicode=True), nl=False)


@main.command("migrate-task-definitions")
@click.option("--preview", is_flag=True, help="List the planned renames without changing state.")
def migrate_task_definitions_command(preview: bool) -> None:
    """Rename each Task's unversioned task.md to definitions/<event_id>.md.

    The name is the Worldline event that created the Task. Stop project
    writers first. Changed files and the Worldline are copied to
    .graphtraj/backups before writing; running again after success changes
    nothing. An unsupported Task layout is reported before any change."""
    from graphtraj.workspace.definition_migration import migrate_task_definitions

    try:
        result = migrate_task_definitions(Path.cwd(), preview=preview)
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result, sort_keys=False, allow_unicode=True), nl=False)


@main.command("connections", cls=OperationCommand, feature="runtime_connections")
@click.option("--action", type=click.Choice(["read", "preview", "save", "discover"]), default="read")
@click.option(
    "--catalog-file",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help="Complete connections catalog file. Accepts both .json and .yml/.yaml files.",
)
@click.option(
    "--changes-file",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help="Partial runtimes changes file to apply at --expected-revision. Accepts both .json and .yml/.yaml files.",
)
@click.option("--expected-revision")
@click.option("--runtime")
@click.option("--provider", help="Discovery only: list this provider of the --runtime entry.")
def connections_command(
    action: str,
    catalog_file: Path | None,
    changes_file: Path | None,
    expected_revision: str | None,
    runtime: str | None,
    provider: str | None,
) -> None:
    """Manage the user's Runtime connections independently of the desktop."""
    arguments = {"action": action}
    if expected_revision is not None:
        arguments["expected_revision"] = expected_revision
    if runtime is not None:
        arguments["runtime"] = runtime
    if provider is not None:
        arguments["provider"] = provider
    try:
        if catalog_file is not None:
            arguments["catalog"] = yaml.safe_load(catalog_file.read_text(encoding="utf-8"))
        if changes_file is not None:
            arguments["changes"] = yaml.safe_load(changes_file.read_text(encoding="utf-8"))
        result = invoke_tool("runtime_connections", arguments).document
    except (OSError, ValueError, yaml.YAMLError, RunnerError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result, sort_keys=False, allow_unicode=True), nl=False)


@main.command("migration-prefix")
@click.option("--session", required=True, help="Exact associated Main native Session ID.")
@click.option("--expect-prefix", type=(str, int, int), required=True, metavar="THREAD ORDINAL BYTES",
              help="Refuse any different source ID or exclusive ordinal/byte boundary before querying it.")
@click.option("--capture", type=click.Path(path_type=Path), help="Capture only its declared inherited prefix in a new directory.")
@click.option("--diagnose", is_flag=True, help="Return only requested/actual reference metadata; do not read its file.")
@click.option("--chain", is_flag=True, help="Capture only the verified decreasing chain declared by source headers.")
def migration_prefix_command(
    session: str,
    expect_prefix: tuple[str, int, int],
    capture: Path | None,
    diagnose: bool,
    chain: bool,
) -> None:
    """Read declared inheritance metadata through Main's existing native host."""
    from graphtraj.workspace.migration_prefix import inspect_prefix

    try:
        if chain:
            if capture is None or diagnose:
                raise ValueError('Chain capture requires --capture and cannot be combined with --diagnose.')
            from graphtraj.workspace.migration_prefix import capture_prefix_chain

            result = capture_prefix_chain(Path.cwd(), session, expect_prefix, capture)
        else:
            result = inspect_prefix(Path.cwd(), session, expect_prefix, capture=capture, diagnose=diagnose)
    except (OSError, ValueError, yaml.YAMLError, RunnerError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result, sort_keys=False, allow_unicode=True), nl=False)
    if chain and not result['complete']:
        raise click.exceptions.Exit(1)


@main.command("migration-mappings")
@click.option("--file", "source", type=click.Path(path_type=Path, exists=True, dir_okay=False), required=True)
@click.option("--evidence-ref", required=True)
@click.option("--preview", is_flag=True)
def migration_mappings_command(source: Path, evidence_ref: str, preview: bool) -> None:
    """Adopt explicitly confirmed remote identities after Task-format migration."""
    from graphtraj.workspace.migration_mappings import adopt_mappings

    try:
        result = adopt_mappings(Path.cwd(), source, evidence_ref, preview=preview)
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result, sort_keys=False, allow_unicode=True), nl=False)


@main.command("migration-prefix-adopt")
@click.option("--session", required=True)
@click.option("--manifest", type=click.Path(path_type=Path, exists=True, dir_okay=False), required=True)
def migration_prefix_adopt_command(session: str, manifest: Path) -> None:
    """Restore one pending Main from a complete locally captured declared chain."""
    from graphtraj.workspace.migration_prefix import adopt_prefix_chain

    try:
        result = adopt_prefix_chain(Path.cwd(), session, manifest)
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result, sort_keys=False, allow_unicode=True), nl=False)


@main.command("migration-prefix-next")
@click.option("--session", required=True)
@click.option("--manifest", type=click.Path(path_type=Path, exists=True, dir_okay=False), required=True)
def migration_prefix_next_command(session: str, manifest: Path) -> None:
    """Diagnose the next exact edge of a retained partial capture, without source reads."""
    from graphtraj.workspace.migration_prefix import diagnose_next_prefix

    try:
        result = diagnose_next_prefix(Path.cwd(), session, manifest)
    except (OSError, ValueError, yaml.YAMLError, RunnerError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result, sort_keys=False, allow_unicode=True), nl=False)


@main.command("migration-prefix-continue")
@click.option("--session", required=True)
@click.option("--manifest", type=click.Path(path_type=Path, exists=True, dir_okay=False), required=True)
@click.option("--capture", type=click.Path(path_type=Path), required=True)
def migration_prefix_continue_command(session: str, manifest: Path, capture: Path) -> None:
    """Continue a verified capture by exact physical names in the owning sessions directory."""
    from graphtraj.workspace.migration_prefix import capture_prefix_chain

    try:
        chain = yaml.safe_load(manifest.read_text(encoding='utf-8'))
        base = chain['history_base']
        expected = (base['thread_id'], base['end_ordinal_exclusive'], base['end_byte_offset'])
        result = capture_prefix_chain(Path.cwd(), session, expected, capture, retained=manifest)
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError, RunnerError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(result, sort_keys=False, allow_unicode=True), nl=False)
    if not result['complete']:
        raise click.exceptions.Exit(1)
