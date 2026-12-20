"""Light Task index freshness and the layered current/full graph views."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

from conftest import current_definition
from test_task_graph import _configure, _task


def _project(tmp_path: Path) -> tuple[Path, Path]:
    """Return a configured project root and its state directory."""
    _configure(tmp_path)
    (tmp_path / "evidence.md").write_text("Main checked the result.\n", encoding="utf-8")
    return tmp_path, tmp_path / ".graphtraj/state"


def _history(root: Path, task_ids: list[str]) -> None:
    """Exempt ``task_ids`` in the project configuration; an empty list withdraws it.

    A view test builds an older project's history, whose unrelated roots and
    sourceless children predate the Task Graph input checks, and then reads it
    with no exemption left, as such a project is read today.
    """
    import yaml

    config   = root / ".graphtraj" / "config.yml"
    document = yaml.safe_load(config.read_text(encoding="utf-8"))
    document.pop("task_graph", None)
    if task_ids:
        document["task_graph"] = {"exempt_tasks": task_ids}
    config.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def _graph(root: Path, **arguments: object) -> dict:
    """Read the graph through the public tool handler."""
    from graphtraj.interfaces.tools import read_current_graph

    return read_current_graph(arguments, cwd=root).document


def _status(state: Path, root: Path, task_id: str, status: str) -> None:
    from graphtraj.graph.task_graph import update_task_state

    update_task_state(state, root, {
        "task_id": task_id, "status": status, "active_team_ordinal": None,
        "worktree": None, "branch": None, "current_candidate": None,
        "caused_by_event_ids": [], "evidence_refs": ["evidence.md"],
    })


def _complete(state: Path, root: Path, task_id: str, cancelled: dict | None = None) -> None:
    from graphtraj.graph.task_graph import complete_task

    complete_task(state, root, {
        "task_id": task_id, "current_definition": current_definition(state, task_id), "reason": "Accepted.",
        "cancelled_scope": cancelled or {}, "caused_by_event_ids": [],
        "evidence_refs": ["evidence.md"],
    })


def _child(task_id: str, parent: str | None, dependencies: list[str] | None = None) -> dict:
    return {**_task(task_id, "task-" + task_id, dependencies=dependencies, budget=False), "parent_id": parent}


def _opened(action) -> list[str]:
    """Run action and return the project files it opened."""
    opened: list[str] = []
    active = [True]
    sys.addaudithook(lambda event, args: opened.append(str(args[0]))
                     if active[0] and event == "open" and isinstance(args[0], (str, Path)) else None)
    try:
        action()
    finally:
        active[0] = False
    return opened


def test_hot_read_uses_the_index_and_native_writes_advance_it(tmp_path: Path) -> None:
    """Reads after the first build open neither definitions nor old Worldline shards."""
    from graphtraj.graph.task_graph import register_task, revise_tasks

    root, state = _project(tmp_path)
    register_task(state, root, _child("1", None))
    register_task(state, root, _child("2", "1"))
    first = _graph(root, view="full")
    assert [task["task_id"] for task in first["tasks"]] == ["1", "2"]
    assert "body" not in first["tasks"][0] and "worktree" not in first["tasks"][0]

    opened = _opened(lambda: _graph(root, view="full"))
    assert not [path for path in opened if path.endswith((".md", "task.yml"))]

    _status(state, root, "2", "blocked")
    revised = {**_child("2", "1"), "title": "Renamed", "current_definition": current_definition(state, "2")}
    revise_tasks(state, root, {"tasks": [revised], "caused_by_event_ids": [],
                               "evidence_refs": ["evidence.md"], "product_preserving": True})
    graphs: list[dict] = []
    after = _opened(lambda: graphs.append(_graph(root, view="full")))
    node = graphs[0]["tasks"][1]
    assert (node["status"], node["title"], node["outcome"]) == ("blocked", "Renamed", "blocked")
    assert graphs[0]["revision"] == first["revision"] + 2
    assert not [path for path in after if path.endswith((".md", "task.yml"))]

    details = _graph(root, view="full", details=["2"])["details"]["2"]
    assert details["body"] == _child("2", "1")["body"]


def test_stale_damaged_or_missing_index_is_rebuilt_not_reported(tmp_path: Path) -> None:
    from graphtraj.graph.task_graph import register_task

    root, state = _project(tmp_path)
    register_task(state, root, _child("1", None))
    _graph(root, view="full")
    index = state / "task-index.json"
    behind = index.read_bytes()

    # An interrupted writer committed its event but not the index.
    _status(state, root, "1", "blocked")
    index.write_bytes(behind)
    assert _graph(root, view="full")["tasks"][0]["status"] == "blocked"

    for damaged in (b"{not json", b"[]", b""):
        index.write_bytes(damaged)
        assert _graph(root, view="full")["tasks"][0]["status"] == "blocked"
    index.unlink()
    assert _graph(root, view="full")["tasks"][0]["status"] == "blocked"


def test_concurrent_writes_and_reads_match_a_rebuild(tmp_path: Path) -> None:
    from graphtraj.graph.task_graph import register_task

    root, state = _project(tmp_path)
    register_task(state, root, _child("1", None))
    for task_id in map(str, range(2, 9)):
        register_task(state, root, _child(task_id, None, ["1"]))
    _graph(root, view="full")
    errors: list[BaseException] = []

    def work(task_id: str) -> None:
        try:
            _status(state, root, task_id, "ready")
            _graph(root, view="full")
            _status(state, root, task_id, "blocked")
        except BaseException as error:  # surfaced below
            errors.append(error)

    threads = [threading.Thread(target=work, args=(str(key),)) for key in range(1, 9)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    incremental = _graph(root, view="full")
    (state / "task-index.json").unlink()
    assert _graph(root, view="full") == incremental
    assert {task["status"] for task in incremental["tasks"]} == {"blocked"}


def test_current_view_expands_scope_and_folds_history(tmp_path: Path) -> None:
    """History folds into summaries while inputs, replacements and roots stay visible."""
    from graphtraj.graph.task_graph import register_task, revise_tasks

    root, state = _project(tmp_path)
    _history(root, list(map(str, range(1, 12))))
    for definition in (
        _child("1", None), _child("2", "1"), _child("3", "1"),      # completed summary
        _child("4", None), _child("5", "4"), _child("6", "4", ["2"]),  # open summary
        _child("7", "4"), _child("8", "4"), _child("9", "4"),
        _child("10", None),                                           # unrelated open root
    ):
        register_task(state, root, definition)
    for task_id in ("2", "3", "1", "5"):
        _complete(state, root, task_id)
    _status(state, root, "7", "blocked")
    cancelled = {**_child("8", "4"), "disposition": "cancelled",
                 "retirement_reason": "Withdrawn.", "current_definition": current_definition(state, "8")}
    replacement = {**_child("11", "4"), "current_definition": None}
    superseded = {**_child("9", "4"), "disposition": "superseded", "replaced_by": ["11"],
                  "retirement_reason": "Merged.", "current_definition": current_definition(state, "9")}
    revise_tasks(state, root, {"tasks": [cancelled, superseded, replacement],
                               "caused_by_event_ids": [], "evidence_refs": ["evidence.md"],
                               "product_preserving": True})
    _history(root, [])

    scoped = _graph(root, task_id="4")
    nodes = {task["task_id"]: task for task in scoped["tasks"]}
    # Open work, its cross-summary input and every top-level Task remain.
    assert set(nodes) == {"1", "2", "4", "6", "7", "10", "11"}
    assert nodes["7"]["outcome"] == "blocked" and nodes["4"]["outcome"] == "pending"
    assert nodes["4"]["folded"] == {"completed": 1, "cancelled": 1, "superseded": 1}
    # Finished root 1 is only context for input 2: a coarse node (Task 661).
    assert nodes["1"] == {"task_id": "1", "title": "Task 1", "status": "integrated", "outcome": "completed",
                          "dependency_artifacts": {}}
    assert scoped["history"]["tasks"] == 0
    edges = {(edge["source"], edge["target"], edge["kind"]) for edge in scoped["edges"]}
    assert ("2", "6", "dependency") in edges and ("4", "11", "replacement") in edges
    assert ("2", "1", "acceptance") in edges and ("3", "1", "acceptance") not in edges

    project = {task["task_id"] for task in _graph(root)["tasks"]}
    assert {"6", "7", "10", "11"} <= project and "3" not in project
    full = _graph(root, view="full")
    assert {task["task_id"] for task in full["tasks"]} == set(map(str, range(1, 12)))
    outcomes = {task["task_id"]: task["outcome"] for task in full["tasks"]}
    assert (outcomes["8"], outcomes["9"], outcomes["3"]) == ("cancelled", "superseded", "completed")
    with pytest.raises(ValueError):
        _graph(root, task_id="99")


def test_current_view_keeps_reached_finished_roots_coarse_and_counts_the_rest(tmp_path: Path) -> None:
    """Finished roots: coarse when open work reaches them, else counted in history."""
    from graphtraj.graph.task_graph import register_task, revise_tasks

    root, state = _project(tmp_path)
    _history(root, list(map(str, range(1, 15))))
    for definition in (
        _child("1", None), _child("2", None, ["1"]),          # completed input of open work
        _child("3", None),                                     # unrelated completed root
        _child("4", None), _child("5", "4"), _child("7", "4"),  # completed summary
        _child("6", None, ["5"]),                              # open work needs child 5
        _child("8", None), _child("13", None, ["8"]),          # cancelled input
        _child("9", None), _child("10", None), _child("14", None, ["9"]),  # superseded input
        _child("11", None), _child("12", None),                # unrelated retired roots
    ):
        register_task(state, root, definition)
    for task_id in ("1", "3", "5", "7", "4"):
        _complete(state, root, task_id)
    _status(state, root, "11", "implementing")
    retired = [
        {**_child("8", None), "disposition": "cancelled", "retirement_reason": "Withdrawn."},
        {**_child("9", None), "disposition": "superseded", "replaced_by": ["10"],
         "retirement_reason": "Merged."},
        {**_child("11", None), "disposition": "cancelled", "retirement_reason": "Withdrawn."},
        {**_child("12", None), "disposition": "superseded", "replaced_by": ["3"],
         "retirement_reason": "Merged."},
    ]
    revise_tasks(state, root, {
        "tasks": [{**task, "current_definition": current_definition(state, task["task_id"])}
                  for task in retired],
        "caused_by_event_ids": [], "evidence_refs": ["evidence.md"], "product_preserving": True,
    })
    _history(root, [])

    graph = _graph(root, details=["3"])
    nodes = {task["task_id"]: task for task in graph["tasks"]}
    assert set(nodes) == {"1", "2", "4", "5", "6", "8", "9", "10", "13", "14"}
    coarse = {"1": "completed", "4": "completed", "8": "cancelled", "9": "superseded"}
    for task_id, outcome in coarse.items():
        assert set(nodes[task_id]) == {"task_id", "title", "status", "outcome", "dependency_artifacts"}
        assert nodes[task_id]["outcome"] == outcome
    # Stored status alone never makes a retired root look open or completed.
    assert nodes["8"]["status"] == "pending"
    # A completed input under a summary stays a full entry.
    assert nodes["5"]["delivery"] and nodes["5"]["folded"] == {} and nodes["5"]["parent_id"] == "4"
    assert all("folded" in nodes[key] for key in ("2", "5", "6", "10", "13", "14"))
    edges = {(edge["source"], edge["target"], edge["kind"]) for edge in graph["edges"]}
    assert {("1", "2", "dependency"), ("5", "6", "dependency"), ("5", "4", "acceptance"),
            ("8", "13", "dependency"), ("9", "14", "dependency"),
            ("9", "10", "replacement")} <= edges
    # Relations reaching history Tasks are dropped, not drawn to a pseudo node.
    assert not {key for edge in edges for key in edge[:2]} - set(nodes)
    assert graph["history"]["tasks"] == 3
    assert graph["history"]["outcomes"] == {"completed": 1, "cancelled": 1, "superseded": 1}
    assert "view full" in graph["history"]["hint"]
    assert graph["details"]["3"]["task_id"] == "3"

    # A finished scope stays a full entry; open roots stay outside the scope.
    scoped = {task["task_id"]: task for task in _graph(root, task_id="4")["tasks"]}
    assert set(scoped) == {"2", "4", "6", "10", "13", "14"}
    assert scoped["4"]["delivery"] and scoped["4"]["progress"] == {"total": 2, "completed": 2}
    assert scoped["4"]["folded"] == {"completed": 2}
    assert _graph(root, task_id="4")["history"]["outcomes"] == {"completed": 2, "cancelled": 2,
                                                               "superseded": 2}

    full = _graph(root, view="full")
    assert [task["task_id"] for task in full["tasks"]] == [str(key) for key in range(1, 15)]
    assert "history" not in full and "edges" not in full
    assert all("delivery" in task and "folded" not in task for task in full["tasks"])
