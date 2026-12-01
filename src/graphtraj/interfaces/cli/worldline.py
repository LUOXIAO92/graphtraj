"""Project Worldline command parsing and presentation."""

import json
from pathlib import Path

import click
import yaml

from graphtraj.configuration.project_configuration import ProjectConfigurationError
from graphtraj.interfaces.cli.projection import OperationCommand, OperationGroup, invoke_tool


@click.group(cls=OperationGroup)
def worldline() -> None:
    """Append, read, and render the configured project's Worldline."""


@worldline.command("append", cls=OperationCommand, feature="worldline_append")
@click.option(
    "--event-file",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
)
def append_command(
    event_file: Path,
) -> None:
    """Append one explicit durable fact from a YAML file."""

    try:
        event = yaml.safe_load(event_file.read_text(encoding="utf-8"))
        recorded = invoke_tool("worldline_append", {"event": event}).document
    except (
        OSError,
        UnicodeError,
        ValueError,
        yaml.YAMLError,
        ProjectConfigurationError,
    ) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump(recorded, sort_keys=False, allow_unicode=True), nl=False)


def _slice_arguments(start: int | None, stop: int | None) -> dict[str, int]:
    """Return only the slice options the caller supplied."""
    return {name: value for name, value in (("start", start), ("stop", stop)) if value is not None}


def _read_events(feature: str, start: int | None, stop: int | None) -> list[dict]:
    """Read the selected events through the shared operation.

    Printing never reaches an MCP frame, so the CLI asks for the unbounded
    form: without options it prints every event, as it always has. A command
    forwarded from inside an Agent Session reaches the host as an ordinary tool
    call and receives that call's bounds; ``invoke_tool`` reports its refusal,
    and a no-option read that did not return every event fails here instead of
    printing a partial Worldline.
    """
    document = invoke_tool(feature, _slice_arguments(start, stop), bounded=False).document
    if start is None and stop is None and (document["start"], document["stop"]) != (0, document["total"]):
        raise click.ClickException(
            f"This CLI is forwarded through a host channel that returns bounded slices; it returned "
            f"events [{document['start']}, {document['stop']}) of {document['total']}. Page with "
            "--start/--stop to read the whole Worldline."
        )
    return document["events"]


@worldline.command("read", cls=OperationCommand, feature="worldline_read")
@click.option("--start", type=int, default=None)
@click.option("--stop", type=int, default=None)
def read_command(start: int | None, stop: int | None) -> None:
    """Read Worldline events as chronological JSONL; without options, every event."""

    try:
        events = _read_events("worldline_read", start, stop)
    except (
        OSError,
        UnicodeError,
        ValueError,
        json.JSONDecodeError,
        ProjectConfigurationError,
    ) as error:
        raise click.ClickException(str(error)) from error
    for event in events:
        click.echo(json.dumps(event, ensure_ascii=False, separators=(",", ":")))


@worldline.command("render", cls=OperationCommand, feature="worldline_render")
@click.option("--start", type=int, default=None)
@click.option("--stop", type=int, default=None)
def render_command(start: int | None, stop: int | None) -> None:
    """Render a ledger-shaped YAML view without persisting it; without options, the whole trajectory."""

    try:
        events = _read_events("worldline_render", start, stop)
    except (
        OSError,
        UnicodeError,
        ValueError,
        json.JSONDecodeError,
        ProjectConfigurationError,
    ) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump({"trajectory": events}, sort_keys=False, allow_unicode=True), nl=False)
