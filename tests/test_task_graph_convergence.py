"""Multi-scale local Summary rules, atomic batch registration and Option B convergence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from graftling import schema_errors

from graphtraj.graph import task_graph
from graphtraj.graph.delivery_worldline import read_worldline
from graphtraj.graph.task_graph import (
    complete_task, read_graph, register_task, register_tasks, revise_tasks,
)
from graphtraj.graph.task_protocol import REGISTER_SCHEMA, register_input_errors
from test_task_graph import FIXTURE_BUDGET, _artifacts


def _configure(root: Path, task_graph_config: dict[str, Any] | None = None) -> Path:
    """Write a project configuration and return its state directory."""
    document: dict[str, Any] = {
        "version": 1,
        "paths": {
            "project_root":    ".",
            "docs":            "docs",
            "agent_worktrees": ".graphtraj/worktrees",
            "state":           ".graphtraj/state",
        },
        "agent_runner": {"max_concurrency": 2},
    }
    if task_graph_config is not None:
        document["task_graph"] = task_graph_config
    config = root / ".graphtraj" / "config.yml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return root / ".graphtraj" / "state"


def _task(
    task_id: str,
    parent: str | None = None,
    *dependencies: str,
    budget: bool = False,
    **changes: Any,
) -> dict[str, Any]:
    """Build one v2 Task definition with explicit artifacts and optional budget."""
    deps = list(dependencies)
    definition: dict[str, Any] = {
        "schema_version":       2,
        "task_id":              task_id,
        "task_name":            f"task-{task_id}",
        "source":               f"local:requirement-{task_id}",
        "title":                f"Outcome {task_id}",
        "body":                 (FIXTURE_BUDGET if budget else "") + f"Deliver outcome {task_id}.\n",
        "parent_id":            parent,
        "dependencies":         deps,
        "dependency_artifacts": _artifacts(deps),
        "disposition":          "active",
        "replaced_by":          [],
        "retirement_reason":    None,
        **changes,
    }
    return definition


def _retained(state: Path) -> dict[str, bytes]:
    """Snapshot every durable file under ``state`` excluding locks and cache index."""
    if not state.exists():
        return {}
    return {
        path.relative_to(state).as_posix(): path.read_bytes()
        for path in sorted(state.rglob("*"))
        if path.is_file() and path.name not in {".lock", "task-index.json"}
    }


def _complete(
    state: Path,
    root: Path,
    task_id: str,
    cancelled_scope: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Accept one Task through ``complete_task`` with retained evidence."""
    (root / "evidence.md").write_text("Owner verified task acceptance.\n", encoding="utf-8")
    current = read_graph(state, "full", details=[task_id])["details"][task_id]["current_definition"]
    return complete_task(state, root, {
        "task_id":             task_id,
        "current_definition":  current,
        "reason":              f"Accept Task {task_id}.",
        "cancelled_scope":     cancelled_scope or {},
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
    })


def _revision(
    state: Path,
    root: Path,
    *definitions: dict[str, Any],
    **options: Any,
) -> dict[str, Any]:
    """Bind definitions to their current snapshots for ``revise_tasks``."""
    (root / "evidence.md").write_text("Owner verified graph revision.\n", encoding="utf-8")
    existing = {task["task_id"] for task in read_graph(state, "full")["tasks"]}
    known    = [item["task_id"] for item in definitions if item["task_id"] in existing]
    details  = read_graph(state, "full", details=known).get("details", {}) if known else {}
    return {
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks": [
            {**item, "current_definition": details.get(item["task_id"], {}).get("current_definition")}
            for item in definitions
        ],
        **options,
    }


def _refused(state: Path, action: Any, match: str) -> None:
    """Assert that ``action`` raises ``ValueError`` matching ``match`` without writing state."""
    before = _retained(state)
    with pytest.raises(ValueError, match=match):
        action()
    assert _retained(state) == before


# --- §3.1 Multi-task local Summary parent constraints ---


def test_single_top_level_budgeted_task_allowed_but_multi_top_level_budgeted_refused(
    tmp_path: Path,
) -> None:
    """At most one unfinished standalone top-level budgeted Task may exist at once."""
    state = _configure(tmp_path)
    register_task(state, tmp_path, _task("1", budget=True))

    # A second unfinished top-level budgeted Task is rejected.
    _refused(
        state,
        lambda: register_task(state, tmp_path, _task("2", None, "1", budget=True)),
        "Multi-task work must be grouped under a local Summary Task",
    )

    # Once Task 1 integrates, a new single top-level budgeted Task is allowed.
    _complete(state, tmp_path, "1")
    register_task(state, tmp_path, _task("2", None, "1", budget=True))

    # A batch registering two top-level budgeted Tasks is rejected.
    _complete(state, tmp_path, "2")
    _refused(
        state,
        lambda: register_tasks(state, tmp_path, [
            _task("3", None, "2", budget=True),
            _task("4", None, "3", budget=True),
        ]),
        "Multi-task work must be grouped under a local Summary Task",
    )

    # A top-level budgeted Task cannot depend directly on an unfinished top-level Summary.
    register_task(state, tmp_path, _task("5", None, "2", budget=False))
    _refused(
        state,
        lambda: register_task(state, tmp_path, _task("6", None, "5", budget=True)),
        "Multi-task work must be grouped under a local Summary Task",
    )

    # Multiple budgeted children under a non-budgeted local Summary are allowed.
    registered = register_tasks(state, tmp_path, [
        _task("6", "5", "2", budget=True),
        _task("7", "5", "2", budget=True),
    ])
    assert [item["task_id"] for item in registered] == ["6", "7"]
    assert all(item["has_execution_budget"] for item in registered)


def test_budgeted_parent_cannot_hold_children_and_summary_cannot_gain_budget(
    tmp_path: Path,
) -> None:
    """Summary containers with children must never carry an execution_budget."""
    state = _configure(tmp_path)
    register_task(state, tmp_path, _task("1", budget=True))

    # Attaching a child to a budgeted parent is refused.
    _refused(
        state,
        lambda: register_task(state, tmp_path, _task("2", "1")),
        "Summary Task 1 has children and must not carry an execution_budget",
    )

    # Batch-registering a budgeted parent alongside its child is refused.
    _complete(state, tmp_path, "1")
    _refused(
        state,
        lambda: register_tasks(state, tmp_path, [
            _task("10", None, "1", budget=True),
            _task("11", "10", "1", budget=True),
        ]),
        "Summary Task 10 has children and must not carry an execution_budget",
    )

    # Adding an execution_budget to an existing Summary with children is refused.
    register_tasks(state, tmp_path, [
        _task("10", None, "1", budget=False),
        _task("11", "10", "1", budget=True),
    ])
    budget_with_reason = FIXTURE_BUDGET.replace(
        "  on_exceed:",
        "  revision_reason: Attempt to budget summary.\n  on_exceed:",
    )
    for dry_run in (True, False):
        _refused(
            state,
            lambda dr=dry_run: revise_tasks(
                state,
                tmp_path,
                _revision(
                    state,
                    tmp_path,
                    _task("10", None, "1", body=budget_with_reason + "Summary body.\n"),
                    dry_run=dr,
                ),
            ),
            "Summary Task 10 has children and must not carry an execution_budget",
        )


# --- §3.2 Tightened single genesis entry ---


def test_genesis_summary_allows_only_one_sourceless_entry_chain(tmp_path: Path) -> None:
    """Only the single initial entry chain may omit dependencies outside exempt_tasks."""
    state = _configure(tmp_path)

    # Batch with two sourceless children under the genesis Summary is refused.
    _refused(
        state,
        lambda: register_tasks(state, tmp_path, [
            _task("1"),
            _task("2", "1", budget=True),
            _task("3", "1", budget=True),
        ]),
        "Tasks 2, 3 have no upstream dependencies",
    )

    # Single sourceless entry chain succeeds atomically.
    register_tasks(state, tmp_path, [
        _task("1"),
        _task("2", "1", budget=True),
        _task("3", "1", "2", budget=True),
    ])

    # A second sourceless child or a new sourceless top-level Summary is refused.
    _refused(
        state,
        lambda: register_task(state, tmp_path, _task("4", "1", budget=True)),
        "Task 4 has no upstream dependencies",
    )
    _refused(
        state,
        lambda: register_task(state, tmp_path, _task("5")),
        "Task 5 has no upstream dependencies",
    )


# --- §3.3 Option B convergence: Checkpoint 1 (Summary completion) ---


def test_summary_allows_parallel_frontier_during_exploration_and_requires_convergence_on_complete(
    tmp_path: Path,
) -> None:
    """Parallel open children are allowed until complete_task, which requires convergence."""
    state = _configure(tmp_path)
    register_tasks(state, tmp_path, [
        _task("10"),
        _task("11", "10", budget=True),
        _task("12", "10", "11", budget=True),
        _task("13", "10", "11", budget=True),
    ])

    # Parallel frontier children 12 and 13 may stay unconsumed while Summary 10 is open.
    for child in ("11", "12", "13"):
        _complete(state, tmp_path, child)

    # Checkpoint 1: completing Summary 10 with multiple unconsumed active children fails.
    _refused(
        state,
        lambda: _complete(state, tmp_path, "10"),
        r"Summary Task 10 cannot complete with multiple unconsumed active terminal children \(12, 13\)",
    )

    # Converging into one non-budgeted synthesis child allows Summary 10 to complete.
    register_task(state, tmp_path, _task("14", "10", "12", "13", budget=False))
    _complete(state, tmp_path, "14")
    event = _complete(state, tmp_path, "10")
    assert event["event"] == "task-completed"
    assert read_graph(state, "full", details=["10"])["details"]["10"]["status"] == "integrated"


def test_summary_completion_accepts_cancelled_branch_and_nested_terminal_consumption(
    tmp_path: Path,
) -> None:
    """Cancelling withdrawn branches or consuming a sub-Summary's terminal child satisfies convergence."""
    state = _configure(tmp_path)
    register_tasks(state, tmp_path, [
        _task("10"),
        _task("11", "10"),
        _task("12", "11", budget=True),
        _task("13", "11", "12", budget=True),
        _task("14", "10", "12", budget=True),  # consumes intermediate 12, NOT terminal 13
        _task("15", "10", "12", budget=True),
    ])
    for task_id in ("12", "13", "11", "14"):
        _complete(state, tmp_path, task_id)

    # Cancel branch 15 so only 11 and 14 remain active.
    revise_tasks(state, tmp_path, _revision(
        state,
        tmp_path,
        _task(
            "15", "10", "12", budget=True,
            disposition="cancelled", retirement_reason="Withdrawn exploration branch.",
        ),
    ))
    cancelled_scope = {"15": "Withdrawn exploration branch confirmed."}

    # Child 14 only consumed 12 (non-terminal inside sub-Summary 11), so 11 and 14 are both unconsumed.
    _refused(
        state,
        lambda: _complete(state, tmp_path, "10", cancelled_scope=cancelled_scope),
        r"Summary Task 10 cannot complete with multiple unconsumed active terminal children \(11, 14\)",
    )

    # Adding a convergence child consuming sub-Summary 11's terminal descendant 13 and 14 passes.
    register_task(state, tmp_path, _task("16", "10", "13", "14", budget=True))
    _complete(state, tmp_path, "16")
    event = _complete(state, tmp_path, "10", cancelled_scope=cancelled_scope)
    assert event["event"] == "task-completed"


def test_exempt_summary_task_skips_completion_convergence_check(tmp_path: Path) -> None:
    """A Summary Task listed in task_graph.exempt_tasks is exempt from Checkpoint 1."""
    state = _configure(tmp_path, {"exempt_tasks": ["10"]})
    register_tasks(state, tmp_path, [
        _task("10"),
        _task("11", "10"),
        _task("12", "10", "11"),
        _task("13", "10", "11"),
    ])
    for task_id in ("11", "12", "13"):
        _complete(state, tmp_path, task_id)

    event = _complete(state, tmp_path, "10")
    assert event["event"] == "task-completed"


# --- §3.3 Option B convergence: Checkpoint 2 (Cross-stage advancement) ---


def test_cross_stage_advancement_forbids_bypassing_completed_frontier(tmp_path: Path) -> None:
    """A new top-level stage cannot branch behind a completed unconsumed frontier."""
    state = _configure(tmp_path)
    register_task(state, tmp_path, _task("1"))
    _complete(state, tmp_path, "1")

    register_tasks(state, tmp_path, [
        _task("10", None, "1"),
        _task("11", "10", "1", budget=True),
        _task("12", "10", "11", budget=True),
    ])
    for task_id in ("11", "12", "10"):
        _complete(state, tmp_path, task_id)

    # Branching from 1 behind completed unconsumed Summary 10 (terminal sink 12) is refused.
    _refused(
        state,
        lambda: register_task(state, tmp_path, _task("20", None, "1")),
        r"Task 20 branches from 1 behind completed unconsumed frontier 10 \(active terminal sink: 12\)",
    )
    _refused(
        state,
        lambda: revise_tasks(state, tmp_path, _revision(state, tmp_path, _task("20", None, "1"), dry_run=True)),
        r"Task 20 branches from 1 behind completed unconsumed frontier 10 \(active terminal sink: 12\)",
    )

    # Advancing from the completed frontier (via its terminal sink 12 or Summary 10) succeeds,
    # even when also citing an older node alongside the current frontier.
    register_task(state, tmp_path, _task("20", None, "1", "12"))
    assert "20" in {task["task_id"] for task in read_graph(state, "full")["tasks"]}

    # Adding a child under an open Summary never triggers Checkpoint 2.
    register_task(state, tmp_path, _task("21", "20", "1", budget=True))
    assert "21" in {task["task_id"] for task in read_graph(state, "full")["tasks"]}


def test_cross_stage_advancement_forbids_stranding_parallel_completed_frontier(
    tmp_path: Path,
) -> None:
    """Advancing from one of two parallel completed sibling frontiers must consume both."""
    state = _configure(tmp_path)
    register_task(state, tmp_path, _task("10"))
    _complete(state, tmp_path, "10")

    # Two parallel top-level stages forked from frontier 10.
    register_tasks(state, tmp_path, [
        _task("11", None, "10"),
        _task("111", "11", "10", budget=True),
        _task("12", None, "10"),
        _task("121", "12", "10", budget=True),
    ])
    for task_id in ("111", "11", "121", "12"):
        _complete(state, tmp_path, task_id)

    # Consuming only 11 strands parallel completed frontier 12 (sink 121).
    _refused(
        state,
        lambda: register_task(state, tmp_path, _task("13", None, "11")),
        r"Task 13 advances from completed frontier 11 while leaving parallel completed frontier 12 \(active terminal sink: 121\) unconsumed",
    )

    # Consuming both 11 and 12 (even split across Summary and batch child) succeeds.
    registered = register_tasks(state, tmp_path, [
        _task("13", None, "111"),
        _task("131", "13", "111", "121", budget=True),
    ])
    assert [item["task_id"] for item in registered] == ["13", "131"]


def test_historical_legacy_orphan_leaves_do_not_block_current_frontier_advancement(
    tmp_path: Path,
) -> None:
    """Pre-existing ancient unconsumed completed leaves never cause false positives."""
    # Seed a legacy graph with ancient orphan leaves (2, 50) using temporary exemptions.
    state = _configure(tmp_path, {"exempt_tasks": ["1", "2", "3", "50", "100", "101", "728"]})
    register_tasks(state, tmp_path, [
        _task("1"),
        _task("2", None, "1"),                   # ancient legacy orphan leaf
        _task("3", None, "1"),
        _task("50", None, "3"),                  # older side-branch orphan leaf
        _task("100", None, "3"),                 # older completed Summary
        _task("101", "100", "3", budget=True),
        _task("728", None, "101", budget=True),  # current frontier
    ])
    for task_id in ("1", "2", "3", "50", "101", "100", "728"):
        _complete(state, tmp_path, task_id)

    # Withdraw exemptions so the graph behaves like an ordinary historical repository.
    _configure(tmp_path)

    # Advancing a new Summary stage from current frontier 728 succeeds despite legacy leaves 2 & 50.
    registered = register_tasks(state, tmp_path, [
        _task("729", None, "728"),
        _task("730", "729", "728", budget=True),
        _task("731", "729", "728", budget=True),
        _task("732", "729", "730", "731", budget=True),
    ])
    assert [item["task_id"] for item in registered] == ["729", "730", "731", "732"]


# --- §3.4 REGISTER_SCHEMA, register_input_errors and atomic register_tasks ---


def test_register_schema_and_input_errors_support_single_and_batch_payloads() -> None:
    """REGISTER_SCHEMA accepts single or batch payloads and register_input_errors reports all issues."""
    single = _task("1")
    batch  = {"tasks": [_task("1"), _task("2", "1", budget=True)]}

    assert schema_errors(single, REGISTER_SCHEMA, "arguments") == []
    assert schema_errors(batch, REGISTER_SCHEMA, "arguments") == []
    assert register_input_errors(single) == []
    assert register_input_errors(batch) == []

    # Empty batch, mixed payload and extra keys fail schema validation.
    assert schema_errors({"tasks": []}, REGISTER_SCHEMA, "arguments")
    assert schema_errors({**single, "tasks": [single]}, REGISTER_SCHEMA, "arguments")
    assert schema_errors({**single, "extra": True}, REGISTER_SCHEMA, "arguments")

    # Per-item semantic errors and duplicate task_id are reported together; missing-field items are skipped.
    bad_batch = {
        "tasks": [
            _task("1", task_name="Bad Name"),
            _task("1", source=" "),
            {"task_id": "3"},  # missing fields left to schema_errors
        ],
    }
    errors = register_input_errors(bad_batch)
    paths  = {(item["path"], item["reason"]) for item in errors}
    assert ("arguments.tasks[0].task_name", "must be a lowercase hyphenated Task name") in paths
    assert ("arguments.tasks[1].source", "must be nonempty text") in paths
    assert any(
        path == "arguments.tasks[1].task_id" and "duplicate task_id 1" in reason
        for path, reason in paths
    )
    assert not any(path.startswith("arguments.tasks[2]") for path, _ in paths)


def test_register_tasks_orders_internal_references_and_returns_input_order(tmp_path: Path) -> None:
    """Out-of-order batch with internal parent/dependency links commits cleanly in input order."""
    state = _configure(tmp_path)
    issues = [
        _task("3", "1", "2", budget=True),
        _task("2", "1", budget=True),
        _task("1", budget=False),
    ]

    registered = register_tasks(state, tmp_path, issues)
    assert [item["task_id"] for item in registered] == ["3", "2", "1"]
    assert [item["has_execution_budget"] for item in registered] == [True, True, False]

    graph  = {task["task_id"]: task for task in read_graph(state, "full")["tasks"]}
    events = read_worldline(state, tmp_path)
    assert set(graph) == {"1", "2", "3"}
    assert graph["2"]["parent_id"] == "1" and graph["3"]["dependencies"] == ["2"]
    assert [event["task_id"] for event in events] == ["1", "2", "3"]


def test_register_tasks_rolls_back_all_directories_worldline_and_index_on_mid_batch_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure after earlier batch items wrote leaves zero directory, Worldline or index residue."""
    state = _configure(tmp_path)
    register_task(state, tmp_path, _task("1"))
    _complete(state, tmp_path, "1")
    # Build the index before the failing batch so index restoration is exercised too.
    before_graph     = read_graph(state, "full")
    before_events    = read_worldline(state, tmp_path)
    before_retained  = _retained(state)
    before_index     = (state / "task-index.json").read_bytes()

    original_create = task_graph._create_task_directory
    calls           = {"count": 0}

    def fail_on_second(directory: Path, definition: str, state_record: dict[str, Any]) -> None:
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("simulated disk write failure")
        original_create(directory, definition, state_record)

    monkeypatch.setattr(task_graph, "_create_task_directory", fail_on_second)
    with pytest.raises(OSError, match="simulated disk write failure"):
        register_tasks(state, tmp_path, [
            _task("10", None, "1"),
            _task("11", "10", "1", budget=True),
            _task("12", "10", "11", budget=True),
        ])
    monkeypatch.undo()

    assert _retained(state) == before_retained
    assert read_worldline(state, tmp_path) == before_events
    assert read_graph(state, "full") == before_graph
    assert (state / "task-index.json").read_bytes() == before_index
    assert not any((state / "tasks").glob("1[0-2]-*"))

    # Retrying after the transient failure succeeds cleanly.
    registered = register_tasks(state, tmp_path, [
        _task("10", None, "1"),
        _task("11", "10", "1", budget=True),
        _task("12", "10", "11", budget=True),
    ])
    assert [item["task_id"] for item in registered] == ["10", "11", "12"]


def test_register_tasks_rolls_back_fresh_worldline_shard_and_validates_batch_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mid-batch failure on an empty project unlinks newly created shards; invalid batches write nothing."""
    state = _configure(tmp_path)

    with pytest.raises(ValueError, match="non-empty list"):
        register_tasks(state, tmp_path, [])
    with pytest.raises(ValueError, match="repeated in the registration batch"):
        register_tasks(state, tmp_path, [_task("1"), _task("1")])
    assert not state.exists()

    original_create = task_graph._create_task_directory
    calls           = {"count": 0}

    def fail_on_second(directory: Path, definition: str, state_record: dict[str, Any]) -> None:
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("simulated fresh shard failure")
        original_create(directory, definition, state_record)

    monkeypatch.setattr(task_graph, "_create_task_directory", fail_on_second)
    with pytest.raises(OSError, match="simulated fresh shard failure"):
        register_tasks(state, tmp_path, [_task("1"), _task("2", "1", budget=True)])
    monkeypatch.undo()

    assert read_worldline(state, tmp_path) == []
    assert read_graph(state, "full")["tasks"] == []
    assert not list((state / "worldline").glob("*.jsonl"))
    assert not list((state / "tasks").glob("[12]-*"))
