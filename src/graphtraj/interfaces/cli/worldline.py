"""Project Worldline command parsing and presentation."""

import json
from pathlib import Path

import click
import yaml

from graphtraj.configuration.project_configuration import ProjectConfigurationError
from graphtraj.interfaces.cli.projection import (
    OperationCommand,
    OperationGroup,
    format_document,
    invoke_tool,
)


@click.group(cls=OperationGroup)
def worldline() -> None:
    """Append, read, and render the configured project's Worldline."""


@worldline.command("append", cls=OperationCommand, feature="worldline_append")
@click.option(
    "--event-file",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help="Durable Worldline event file. Accepts both .json and .yml/.yaml files.",
)
def append_command(
    event_file: Path,
) -> None:
    """Append one explicit durable fact from a JSON or YAML file."""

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


def _read_document(feature: str, start: int | None, stop: int | None) -> dict:
    """Read the selected Worldline slice document through the shared operation.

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
    return document


@worldline.command("read", cls=OperationCommand, feature="worldline_read")
@click.option("--start", type=int, default=None)
@click.option("--stop", type=int, default=None)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
    help="Emit one structured JSON document instead of JSONL.",
)
def read_command(start: int | None, stop: int | None, as_json: bool) -> None:
    """Read Worldline events as chronological JSONL (or JSON with --json); without options, every event."""

    try:
        document = _read_document("worldline_read", start, stop)
    except (
        OSError,
        UnicodeError,
        ValueError,
        json.JSONDecodeError,
        ProjectConfigurationError,
    ) as error:
        raise click.ClickException(str(error)) from error
    if as_json:
        click.echo(format_document(document, as_json=True), nl=False)
        return
    for event in document["events"]:
        click.echo(json.dumps(event, ensure_ascii=False, separators=(",", ":")))


@worldline.command("render", cls=OperationCommand, feature="worldline_render")
@click.option("--start", type=int, default=None)
@click.option("--stop", type=int, default=None)
def render_command(start: int | None, stop: int | None) -> None:
    """Render a ledger-shaped YAML view without persisting it; without options, the whole trajectory."""

    try:
        events = _read_document("worldline_render", start, stop)["events"]
    except (
        OSError,
        UnicodeError,
        ValueError,
        json.JSONDecodeError,
        ProjectConfigurationError,
    ) as error:
        raise click.ClickException(str(error)) from error
    click.echo(yaml.safe_dump({"trajectory": events}, sort_keys=False, allow_unicode=True), nl=False)
