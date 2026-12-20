"""Dependency artifacts: write-time checks, legacy reads and graph edge projection."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import current_definition
from graphtraj.interfaces import gateway
from test_task_graph import _configure, _strip_dependency_artifacts, _task
from test_task_index import _child, _complete, _graph, _history, _status


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project where Task 2 consumes Task 1, both registered through the public entry."""
    _configure(tmp_path)
    (tmp_path / "evidence.md").write_text("Main checked the result.\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    _execute("task_register", _task("1", "foundation", budget=False))
    _execute("task_register", _task("2", "feature", dependencies=["1"], budget=False))
    return tmp_path


def _execute(feature: str, arguments: dict, *, success: bool = True) -> dict:
    """Execute one public Task operation and return its document."""
    result = gateway.handle_request({"action": "execute", "feature": feature, "arguments": arguments})
    assert result.failed is not success, result.document
    return result.document


def _retained(root: Path) -> dict[Path, bytes]:
    """Every durable state file; the rebuildable index and lock are left out."""
    return {path: path.read_bytes() for path in (root / ".graphtraj/state").rglob("*")
            if path.is_file() and path.name not in {".lock", "task-index.json"}}


def _revision(root: Path, *definitions: dict) -> dict:
    """A product-preserving revision of existing Tasks from their current definitions."""
    state = root / ".graphtraj/state"
    return {
        "product_preserving": True, "caused_by_event_ids": [], "evidence_refs": ["evidence.md"],
        "tasks": [{**definition, "current_definition": current_definition(state, definition["task_id"])}
                  for definition in definitions],
    }


def _refused_paths(document: dict) -> dict[str, str]:
    """Map each refused field path of an invalid-input answer to its reason."""
    error = document["error"]
    assert error["code"] == "invalid-input"
    return {item["path"]: item["reason"] for item in error["errors"]}


_INVALID = [
    pytest.param("", "has 0 characters", id="empty"),
    pytest.param("   ", "has 0 characters", id="blank"),
    pytest.param("a.p", "has 3 characters", id="too-short"),
    pytest.param("x" * 81, "has 81 characters", id="too-long"),
    pytest.param("parser.py\nlexer.py", "line break", id="newline"),
    pytest.param("parser.py\rlexer", "line break", id="carriage-return"),
    pytest.param("parser\tmodule", "control character", id="tab"),
    pytest.param("1234 - 5678", "no letter", id="digits"),
    pytest.param("...!!!", "no letter", id="punctuation"),
    *(pytest.param(text, "placeholder", id="placeholder-" + text.strip())
      for text in ("none", "NULL", "todo", "temp", "Placeholder", "artifact", "Dependency",
                   "output", "RESULT", "依赖产物")),
    # Shorter placeholders and excuses are already refused by their length.
    *(pytest.param(text, f"has {len(text.strip())} characters", id="short-" + text.strip())
      for text in (" N/A ", "Na", "nil", "TBD", "无", "空", "待定", "无产物", "防冲突")),
    pytest.param("#1234", "no letter", id="task-#1234"),
    *(pytest.param(text, "bare Task reference", id="task-" + text)
      for text in ("Task 1234", "task1234", "#task 1234")),
    *(pytest.param(text, "ordering excuse", id=text)
      for text in ("Run after 1", "execute before the release", "Finish first",
                   "complete after task 1 merges", "WAIT FIRST", "avoid conflicts",
                   "Avoid merge conflict with design", "顺序执行", "先后顺序", "按序执行",
                   "等待前置完成", "避免冲突", "避免合并冲突")),
]


@pytest.mark.parametrize(("artifact", "reason"), _INVALID)
def test_register_and_revise_refuse_an_artifact_that_names_no_deliverable(
    project: Path, artifact: str, reason: str,
) -> None:
    """Each refused value names its field and asks for the consumed deliverable; nothing is written."""
    before = _retained(project)
    refused = _refused_paths(_execute("task_register", {
        **_task("3", "report", dependencies=["1"]), "dependency_artifacts": {"1": artifact}},
        success=False))
    assert list(refused) == ["arguments.dependency_artifacts.1"]
    assert reason in refused["arguments.dependency_artifacts.1"]
    assert "concrete deliverable consumed from Task 1" in refused["arguments.dependency_artifacts.1"]

    revised = _revision(project, {**_task("2", "feature", dependencies=["1"], budget=False),
                                  "dependency_artifacts": {"1": artifact}})
    assert list(_refused_paths(_execute("task_revise", revised, success=False))) == [
        "arguments.tasks[0].dependency_artifacts.1"]
    assert _retained(project) == before


def test_artifact_keys_must_equal_the_dependencies(project: Path) -> None:
    """Missing and extra keys are refused per key; a Task without dependencies records {}."""
    before = _retained(project)
    refused = _refused_paths(_execute("task_register", {
        **_task("3", "report", dependencies=["1", "2"]),
        "dependency_artifacts": {"2": "feature.py render()", "9": "unrelated module"}}, success=False))
    assert set(refused) == {"arguments.dependency_artifacts.1", "arguments.dependency_artifacts.9"}
    assert refused["arguments.dependency_artifacts.1"].startswith("is missing")
    assert refused["arguments.dependency_artifacts.9"].startswith("is not a dependency")

    refused = _refused_paths(_execute("task_revise", _revision(project, {
        **_task("1", "foundation", budget=False), "dependency_artifacts": {"2": "feature.py render()"}}), success=False))
    assert list(refused) == ["arguments.tasks[0].dependency_artifacts.2"]

    # The field itself is required; the schema names it.
    missing = {key: value for key, value in _task("3", "report").items() if key != "dependency_artifacts"}
    assert "dependency_artifacts" in _execute("task_register", missing, success=False)["error"]["message"]
    assert _retained(project) == before

    # The direct registration entry applies the same check.
    from graphtraj.graph.task_graph import register_task

    with pytest.raises(ValueError, match="dependency_artifacts.1 is missing"):
        register_task(project / ".graphtraj/state", project,
                      {**_task("3", "report", dependencies=["1"]), "dependency_artifacts": {}})
    assert _retained(project) == before


def test_accepted_artifacts_are_stored_and_projected_on_nodes_details_and_edges(project: Path) -> None:
    """Boundary lengths and ideographs are accepted and shown wherever the Task is read."""
    shortest, longest = "a.py", "y" * 79 + "z"
    _execute("task_register", {**_task("3", "report", dependencies=["1", "2"], budget=False),
                               "dependency_artifacts": {"1": f"  {shortest}  ", "2": longest}})
    _execute("task_register", {**_task("4", "notes", dependencies=["3"], budget=False),
                               "dependency_artifacts": {"3": "协议校验"}})

    full = {task["task_id"]: task for task in _graph(project, view="full", details=["3"])["tasks"]}
    assert full["1"]["dependency_artifacts"] == {}
    assert full["3"]["dependency_artifacts"] == {"1": f"  {shortest}  ", "2": longest}
    assert full["4"]["dependency_artifacts"] == {"3": "协议校验"}
    assert _graph(project, details=["4"])["details"]["4"]["dependency_artifacts"] == {"3": "协议校验"}

    edges = {(edge["source"], edge["target"]): edge["artifact"] for edge in _graph(project)["edges"]}
    assert edges == {("1", "2"): "delivered module of Task 1", ("1", "3"): f"  {shortest}  ",
                     ("2", "3"): longest, ("3", "4"): "协议校验"}

    # A revision may change only what an edge carries.
    _execute("task_revise", _revision(project, {**_task("4", "notes", dependencies=["3"], budget=False),
                                                "dependency_artifacts": {"3": "report.md summary"}}))
    assert {(edge["source"], edge["target"]): edge["artifact"]
            for edge in _graph(project)["edges"]}[("3", "4")] == "report.md summary"


def test_folded_edges_join_distinct_artifacts_and_legacy_tasks_stay_usable(tmp_path: Path) -> None:
    """Folded edges join their artifacts in ID order; Tasks stored without them read and advance."""
    from graphtraj.graph.task_graph import register_task, revise_tasks

    _configure(tmp_path)
    (tmp_path / "evidence.md").write_text("Main checked the result.\n", encoding="utf-8")
    root, state = tmp_path, tmp_path / ".graphtraj/state"
    _history(root, list(map(str, range(1, 11))))

    def consuming(task_id: str, parent: str | None, artifacts: dict[str, str]) -> dict:
        return {**_child(task_id, parent, list(artifacts)), "dependency_artifacts": artifacts}

    for definition in (
        _child("1", None), _child("2", "1"), _child("3", "1", ["2"]),           # open summary
        _child("4", None),                                                       # open summary
        consuming("5", "4", {"2": "schema.py loader"}),
        consuming("6", "4", {"3": "schema.py loader"}),
        consuming("7", "4", {"2": "cli entry point", "3": "schema.py loader"}),
        consuming("8", None, {"1": "summary report"}),                           # direct edge
        _child("9", None), consuming("10", "9", {"3": "fixture data set"}),      # open summary
    ):
        register_task(state, root, definition)
    for task_id in ("2", "3", "5", "6", "7", "10"):
        _complete(state, root, task_id)
    _history(root, [])

    def edges() -> dict[tuple[str, str], str | None]:
        return {(edge["source"], edge["target"]): edge["artifact"] for edge in _graph(root)["edges"]
                if edge["kind"] == "dependency"}

    assert edges() == {("1", "4"): "schema.py loader · cli entry point",
                       ("1", "8"): "summary report", ("1", "9"): "fixture data set"}

    # Stored before artifacts existed: 6 and 10 lack the field, 7 kept one entry and a null.
    # Reading first stores a current index for the helper to return to the older schema.
    _graph(root)
    _strip_dependency_artifacts(state, {
        "5": {"2": "schema.py loader"}, "7": {"2": None, "3": "schema.py loader"},
        "8": {"1": "summary report"}, "10": None,
    })
    assert edges() == {("1", "4"): "schema.py loader", ("1", "8"): "summary report", ("1", "9"): None}
    full = {task["task_id"]: task for task in _graph(root, view="full", details=["7"])["tasks"]}
    assert (full["6"]["dependency_artifacts"], full["7"]["dependency_artifacts"],
            full["10"]["dependency_artifacts"]) == ({}, {"3": "schema.py loader"}, {})
    assert _graph(root, details=["6"])["details"]["6"]["dependency_artifacts"] == {}

    # Unrevised legacy Tasks advance and complete; a new Task may consume them.
    _status(state, root, "4", "blocked")
    _complete(state, root, "1")
    register_task(state, root, {**_task("11", "follow-up", dependencies=["6"]), "parent_id": "4"})
    assert _graph(root, view="full")["tasks"][0]["status"] == "integrated"

    # Revising a legacy Task writes it, so its artifacts must then be complete.
    legacy = {**_child("6", "4", ["3"]), "dependency_artifacts": {},
              "current_definition": current_definition(state, "6")}
    with pytest.raises(ValueError, match="is missing: name the concrete deliverable consumed from Task 3"):
        revise_tasks(state, root, {"product_preserving": True, "caused_by_event_ids": [],
                                   "evidence_refs": ["evidence.md"], "tasks": [legacy]})
