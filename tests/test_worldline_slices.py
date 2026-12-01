"""Worldline tool calls return bounded slices; the CLI keeps complete output."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from graphtraj.interfaces import gateway, tools
from test_delivery_worldline import _configure_project


@pytest.fixture
def events(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Configure a project whose Worldline reads as 50 small synthetic events."""

    project = tmp_path / "project"
    project.mkdir()
    _configure_project(project)
    monkeypatch.chdir(project)
    recorded = [{"event_id": f"e{index}", "event": "user-decision"} for index in range(50)]
    monkeypatch.setattr(tools, "read_worldline", lambda state, root: list(recorded))
    return recorded


def _execute(feature: str, arguments: dict) -> tools.ToolResult:
    """Run one feature through the shared gateway, as every MCP host does."""
    return gateway.handle_request(
        {"action": "execute", "feature": feature, "arguments": arguments}, cwd=Path.cwd(),
    )


@pytest.mark.parametrize("feature", ["worldline_read", "worldline_render"])
def test_default_call_returns_the_latest_bounded_tail(events: list[dict], feature: str) -> None:
    """Without a slice a tool call returns the latest 20 events and their position."""

    document = _execute(feature, {}).document

    assert document == {"total": 50, "start": 30, "stop": 50, "events": events[30:]}


@pytest.mark.parametrize(("arguments", "start", "stop"), [
    ({"start": 0, "stop": 5},    0,  5),
    ({"start": -25, "stop": -20}, 25, 30),
    ({"stop": 30},               0,  30),
    ({"start": 45},              45, 50),
    ({"start": 60},              50, 50),
    ({"start": 10, "stop": 5},   10, 10),
])
def test_slices_follow_python_semantics(
    events: list[dict], arguments: dict, start: int, stop: int,
) -> None:
    """Positive and negative slices resolve to the returned non-negative bounds."""

    document = _execute("worldline_read", arguments).document

    assert (document["total"], document["start"], document["stop"]) == (50, start, stop)
    assert document["events"] == events[arguments.get("start"):arguments.get("stop")]


def test_paging_back_from_the_tail_covers_every_event(events: list[dict]) -> None:
    """Passing the returned start as the next stop walks back to the first event."""

    document = _execute("worldline_read", {}).document
    pages    = [document["events"]]
    while document["start"] > 0:
        document = _execute("worldline_read", {"start": max(0, document["start"] - 20),
                                               "stop":  document["start"]}).document
        pages.insert(0, document["events"])

    assert [event for page in pages for event in page] == events


def test_oversize_slice_is_refused_and_default_tail_shrinks(
    events: list[dict], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit slice over the limit fails; the default tail drops older events."""

    monkeypatch.setattr(tools, "WORLDLINE_DOCUMENT_LIMIT", 600)

    refused = _execute("worldline_read", {"start": 0, "stop": 50})
    assert refused.failed
    assert refused.document["error"]["code"] == "invalid-input"
    assert "narrow [start, stop)" in refused.document["error"]["message"]
    assert "events" not in refused.document

    tail = _execute("worldline_read", {})
    assert not tail.failed
    assert 0 < len(tail.document["events"]) < 20
    assert tail.document["stop"] == 50
    assert tail.document["events"] == events[tail.document["start"]:]
    assert len(json.dumps(tail.document, ensure_ascii=False).encode()) <= 600


def test_oversize_event_is_refused(events: list[dict]) -> None:
    """A latest event that alone exceeds the limit is refused, never returned."""

    events[-1]["decision"] = "x" * (tools.WORLDLINE_DOCUMENT_LIMIT + 1)

    for arguments in ({}, {"start": -1}):
        result = _execute("worldline_read", arguments)
        assert result.failed
        assert result.document["error"]["code"] == "invalid-input"
        assert (result.document["start"], result.document["stop"]) == (49, 50)


def test_cli_without_options_prints_every_event(events: list[dict]) -> None:
    """The CLI keeps its complete output even past the tool's size limit."""
    from graphtraj.interfaces.cli.graphtraj import main

    events[0]["decision"] = "x" * (tools.WORLDLINE_DOCUMENT_LIMIT + 1)
    runner = CliRunner()

    read = runner.invoke(main, ["worldline", "read"])
    assert read.exit_code == 0, read.output
    assert [json.loads(line) for line in read.stdout.splitlines()] == events

    render = runner.invoke(main, ["worldline", "render"])
    assert render.exit_code == 0, render.output
    assert yaml.safe_load(render.stdout) == {"trajectory": events}


def test_cli_start_and_stop_select_a_slice(events: list[dict]) -> None:
    """--start and --stop slice the CLI output like the tool arguments."""
    from graphtraj.interfaces.cli.graphtraj import main

    runner = CliRunner()

    read = runner.invoke(main, ["worldline", "read", "--start", "-3"])
    assert read.exit_code == 0, read.output
    assert [json.loads(line) for line in read.stdout.splitlines()] == events[-3:]

    render = runner.invoke(main, ["worldline", "render", "--start", "5", "--stop=-40"])
    assert render.exit_code == 0, render.output
    assert yaml.safe_load(render.stdout) == {"trajectory": events[5:10]}


@pytest.mark.parametrize("command", ["read", "render"])
def test_forwarded_cli_refuses_a_partial_worldline(
    events: list[dict], monkeypatch: pytest.MonkeyPatch, command: str,
) -> None:
    """A no-option CLI forwarded to a bounded host fails rather than truncating."""
    from graphtraj.interfaces import hosted_cli
    from graphtraj.interfaces.cli.graphtraj import main

    monkeypatch.setattr(hosted_cli, "forward_cli", lambda feature, arguments, cwd: _execute(feature, arguments))

    result = CliRunner().invoke(main, ["worldline", command])

    assert result.exit_code != 0
    assert "forwarded through a host channel that returns bounded slices" in result.output
    assert "[30, 50) of 50" in result.output
    assert "--start/--stop" in result.output
    assert "e30" not in result.stdout
