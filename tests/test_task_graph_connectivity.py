"""Task Graph changes keep causal inputs and one connected graph."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from graphtraj.configuration.project_configuration import (
    ProjectConfigurationError, load_project_configuration,
)
from graphtraj.graph.task_graph import complete_task, read_graph, register_task, revise_tasks
from test_task_graph import _artifacts
from test_task_node_protocol import PublicProject


def _task(task_id: str, parent: str | None = None, *dependencies: str, **changes: object) -> dict:
    """Build one active Task definition with explicit upstream inputs."""
    definition = {
        "schema_version": 2, "task_id": task_id, "task_name": f"task-{task_id}",
        "source": f"local:requirement-{task_id}", "title": f"Outcome {task_id}",
        "body": f"Accept outcome {task_id}.\n", "parent_id": parent,
        "dependencies": list(dependencies), "disposition": "active",
        "replaced_by": [], "retirement_reason": None, **changes,
    }
    return {"dependency_artifacts": _artifacts(definition["dependencies"]), **definition}


def _configure(root: Path, task_graph: object = None) -> Path:
    """Write a project configuration, with an optional ``task_graph`` section."""
    document = {
        "version": 1,
        "paths": {"project_root": ".", "docs": "docs",
                  "agent_worktrees": ".graphtraj/worktrees", "state": ".graphtraj/state"},
        "agent_runner": {"max_concurrency": 2},
    }
    if task_graph is not None:
        document["task_graph"] = task_graph
    config = root / ".graphtraj" / "config.yml"
    config.parent.mkdir(exist_ok=True)
    config.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return root / ".graphtraj" / "state"


def _retained(state: Path) -> dict[str, bytes]:
    """Capture every durable file so a refused change can be shown to write nothing."""
    return {path.relative_to(state).as_posix(): path.read_bytes()
            for path in state.rglob("*")
            if path.is_file() and path.name not in {".lock", "task-index.json"}}


def _revision(state: Path, root: Path, *definitions: dict, **options: object) -> dict:
    """Bind each definition to the current version read through the public graph."""
    (root / "evidence.md").write_text("The owner checked the graph change.\n", encoding="utf-8")
    graph = read_graph(state, "full", details=[
        item["task_id"] for item in definitions
        if item["task_id"] in {task["task_id"] for task in read_graph(state, "full")["tasks"]}
    ])
    return {"product_preserving": True, "caused_by_event_ids": [], "evidence_refs": ["evidence.md"],
            "tasks": [{**item, "current_definition":
                       graph.get("details", {}).get(item["task_id"], {}).get("current_definition")}
                      for item in definitions], **options}


def _complete(state: Path, root: Path, task_id: str) -> None:
    """Accept one Task without file delivery through the completion operation."""
    (root / "evidence.md").write_text("The owner accepted the outcome.\n", encoding="utf-8")
    current = read_graph(state, "full", details=[task_id])["details"][task_id]["current_definition"]
    complete_task(state, root, {
        "task_id": task_id, "current_definition": current,
        "reason": "The owner accepts this outcome.", "cancelled_scope": {},
        "caused_by_event_ids": [], "evidence_refs": ["evidence.md"],
    })


def _refused(state: Path, call, message: str) -> None:
    """Assert that a change fails naming its Task and reason, leaving no file or event."""
    before = _retained(state)
    with pytest.raises(ValueError, match=message):
        call()
    assert _retained(state) == before


def test_empty_project_admits_only_its_first_start_without_inputs(tmp_path: Path) -> None:
    """The first root and the first child chain under it may omit dependencies; nothing later can."""
    state = tmp_path / "state"
    register_task(state, tmp_path, _task("1"))
    register_task(state, tmp_path, _task("2", "1"))
    register_task(state, tmp_path, _task("3", "2"))

    _refused(state, lambda: register_task(state, tmp_path, _task("4")),
             "Task 4 has no upstream dependencies")
    _refused(state, lambda: register_task(state, tmp_path, _task("4", "1")),
             "Task 4 has no upstream dependencies")
    register_task(state, tmp_path, _task("4", "1", "3"))
    assert sorted(task["task_id"] for task in read_graph(state, "full")["tasks"]) == ["1", "2", "3", "4"]


def test_a_direct_replacement_of_the_start_may_omit_inputs(tmp_path: Path) -> None:
    """Replacing the sourceless start keeps a valid start; another sourceless Task does not."""
    state = tmp_path / "state"
    register_task(state, tmp_path, _task("1"))
    register_task(state, tmp_path, _task("2", None, "1"))
    retired = _task("1", disposition="superseded", replaced_by=["3"], retirement_reason="Split into 3.")

    _refused(state, lambda: revise_tasks(state, tmp_path, _revision(
        state, tmp_path, retired, _task("3"), _task("4"))), "Tasks 3, 4 have no upstream dependencies")
    revise_tasks(state, tmp_path, _revision(state, tmp_path, retired, _task("3")))
    assert read_graph(state, "full", details=["3"])["details"]["3"]["dependencies"] == []


def test_non_empty_project_rejects_sourceless_top_level_summary_and_starting_child(
    tmp_path: Path,
) -> None:
    """Every new Task after the start names the results it consumes."""
    state = tmp_path / "state"
    register_task(state, tmp_path, _task("1"))
    register_task(state, tmp_path, _task("2", None, "1"))

    _refused(state, lambda: register_task(state, tmp_path, _task("3")),
             "Task 3 has no upstream dependencies")
    register_task(state, tmp_path, _task("3", None, "2"))
    _refused(state, lambda: register_task(state, tmp_path, _task("4", "3")),
             "Task 4 has no upstream dependencies")
    _refused(state, lambda: revise_tasks(state, tmp_path, _revision(
        state, tmp_path, _task("5"), _task("6", "5", "2"))), "Task 5 has no upstream dependencies")
    _refused(state, lambda: revise_tasks(state, tmp_path, _revision(
        state, tmp_path, _task("5", None, "2"), _task("6", "5"), _task("7", "5", "6"))),
             "Task 6 has no upstream dependencies")
    assert not any((state / "tasks").glob("[4-7]-*"))

    revise_tasks(state, tmp_path, _revision(
        state, tmp_path, _task("5", None, "2"), _task("6", "5", "3"), _task("7", "5", "6")))
    assert read_graph(state, "full")["revision"]


@pytest.mark.parametrize("dry_run", [False, True])
def test_revision_cannot_add_a_sourceless_task_or_empty_inputs(tmp_path: Path, dry_run: bool) -> None:
    """A revision, even a dry run, keeps every touched Task's upstream inputs."""
    state = tmp_path / "state"
    register_task(state, tmp_path, _task("1"))
    register_task(state, tmp_path, _task("2", None, "1"))
    register_task(state, tmp_path, _task("3", None, "2"))

    _refused(state, lambda: revise_tasks(state, tmp_path, _revision(
        state, tmp_path, _task("4"), dry_run=dry_run)), "Task 4 has no upstream dependencies")
    _refused(state, lambda: revise_tasks(state, tmp_path, _revision(
        state, tmp_path, _task("2"), dry_run=dry_run)), "Task 2 has no upstream dependencies")


@pytest.mark.parametrize("dry_run", [False, True])
def test_revision_cannot_split_connected_tasks_into_an_island(tmp_path: Path, dry_run: bool) -> None:
    """Dropping the only edge to an older part of the graph leaves it isolated and is refused."""
    state = _configure(tmp_path, {"exempt_tasks": ["2"]})
    register_task(state, tmp_path, _task("1"))
    register_task(state, tmp_path, _task("2"))
    _refused(state, lambda: register_task(state, tmp_path, _task("3", None, "2")),
             "Task 3 is not connected to the existing Task Graph")
    revise_tasks(state, tmp_path, _revision(
        state, tmp_path, _task("3", None, "2"), _task("4", None, "1", "3")))
    # Task 2 stays from before its exemption was withdrawn.
    _configure(tmp_path)

    _refused(state, lambda: revise_tasks(state, tmp_path, _revision(
        state, tmp_path, _task("4", None, "1"), dry_run=dry_run)),
             "Task 2 would be disconnected from Task 1")
    preview = revise_tasks(state, tmp_path, _revision(
        state, tmp_path, _task("4", None, "1", "3", body="Also cite outcome 3.\n"), dry_run=True))
    assert preview["affected_task_ids"] == ["4"]


def test_untouched_historical_sourceless_task_stays_usable_and_can_gain_inputs(tmp_path: Path) -> None:
    """An older completed root without inputs blocks nothing until revised, then needs inputs."""
    state = _configure(tmp_path, {"exempt_tasks": ["2"]})
    register_task(state, tmp_path, _task("1"))
    register_task(state, tmp_path, _task("2"))
    _complete(state, tmp_path, "1")
    _complete(state, tmp_path, "2")
    _configure(tmp_path)

    register_task(state, tmp_path, _task("3", None, "1"))
    _complete(state, tmp_path, "3")
    graph = read_graph(state, "full")
    assert {task["task_id"]: task["status"] for task in graph["tasks"]} == {
        "1": "integrated", "2": "integrated", "3": "integrated"}

    reason = {"2": "The accepted outcome already consumed result 1."}
    _refused(state, lambda: revise_tasks(state, tmp_path, _revision(
        state, tmp_path, _task("2", body="Accept outcome 2 as recorded.\n"), reopen_task_ids=["2"])),
             "Task 2 has no upstream dependencies")
    revise_tasks(state, tmp_path, _revision(
        state, tmp_path, _task("2", None, "1"), completed_input_corrections=reason))
    details = read_graph(state, "full", details=["2"])["details"]["2"]
    assert details["dependencies"] == ["1"] and details["status"] == "integrated"


def test_configured_exempt_task_may_stand_alone_while_others_may_not(tmp_path: Path) -> None:
    """Only the project configuration exempts a standing independent Task."""
    state = _configure(tmp_path, {"exempt_tasks": ["516"]})
    register_task(state, tmp_path, _task("1"))
    register_task(state, tmp_path, _task("516"))
    _refused(state, lambda: register_task(state, tmp_path, _task("517")),
             "Task 517 has no upstream dependencies")
    _refused(state, lambda: register_task(state, tmp_path, _task("517", None, "516")),
             "Task 517 is not connected to the existing Task Graph")

    revise_tasks(state, tmp_path, _revision(state, tmp_path, _task("516", body="A standing ledger.\n")))
    register_task(state, tmp_path, _task("517", None, "1"))
    assert load_project_configuration(tmp_path).exempt_tasks == frozenset({"516"})


@pytest.mark.parametrize("task_graph", [
    [], {"exempt_tasks": "516"}, {"exempt_tasks": [516]}, {"exempt_tasks": ["516", "516"]},
    {"exempt_tasks": ["0516"]}, {"exempt_tasks": [""]}, {"exempt_tasks": None},
    {"exempt_tasks": ["516"], "skip": True},
])
def test_invalid_task_graph_configuration_is_refused(tmp_path: Path, task_graph: object) -> None:
    """A malformed exemption list invalidates the configuration and any Task Graph change."""
    state = _configure(tmp_path, task_graph)

    with pytest.raises(ProjectConfigurationError, match="GraphTraj Config is invalid."):
        load_project_configuration(tmp_path)
    with pytest.raises(ProjectConfigurationError):
        register_task(state, tmp_path, _task("1"))
    assert not state.exists()


def test_omitted_task_graph_configuration_exempts_nothing(tmp_path: Path) -> None:
    """Projects without the section keep their configuration and exempt no Task."""
    _configure(tmp_path)
    assert load_project_configuration(tmp_path).exempt_tasks == frozenset()
    _configure(tmp_path, {})
    assert load_project_configuration(tmp_path).exempt_tasks == frozenset()


def test_public_tasks_tool_returns_structured_refusals(
    temporary_git_repository: Path, installed_commands,
) -> None:
    """The MCP ``tasks`` entry refuses sourceless changes and offers no bypass argument."""
    api = PublicProject(temporary_git_repository, installed_commands, "mcp")
    api.call("task_register", _task("1"))
    api.call("task_register", _task("2", None, "1"))
    before = api.retained()

    refused = api.call("task_register", _task("3"), success=False)
    assert "Task 3 has no upstream dependencies" in str(refused)
    assert "task_graph.exempt_tasks" in str(refused)
    api.call("task_register", {**_task("3"), "exempt_tasks": ["3"]}, success=False)
    for dry_run in (False, True):
        refused = api.call("task_revise", {**api.revision([_task("3")]), "dry_run": dry_run}, success=False)
        assert "Task 3 has no upstream dependencies" in str(refused)
        refused = api.call("task_revise", {**api.revision([_task("2")]), "dry_run": dry_run}, success=False)
        assert "Task 2 has no upstream dependencies" in str(refused)
    api.call("task_revise", {**api.revision([_task("3")]), "exempt_tasks": ["3"]}, success=False)
    assert api.retained() == before
    assert not list((api.state / "tasks").glob("3-*"))
