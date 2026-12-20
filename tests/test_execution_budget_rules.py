"""Agent-executed Tasks carry a well-formed budget whose roles count as configured."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from graphtraj.configuration.project_diagnosis import diagnose_project
from graphtraj.execution import execution_budget as budgets
from graphtraj.interfaces import gateway
from test_task_graph import FIXTURE_BUDGET, _task


def _budget(planned_sessions: str) -> str:
    """Return budget front matter planning ``planned_sessions`` (inline YAML)."""
    return FIXTURE_BUDGET.replace("planned_sessions: {}", "planned_sessions: " + planned_sessions)


def _operate(feature: str, arguments: dict[str, Any]) -> Any:
    """Execute one local public operation."""
    return gateway.handle_request({"action": "execute", "feature": feature, "arguments": arguments})


def _roles(root: Path, *names: str) -> None:
    """Configure exactly the roles ``names`` for the project."""
    (root / ".graphtraj" / "roles.yml").write_text(yaml.safe_dump({
        "roles":     {name: {"runtime": "codex", "model": "selected"} for name in names},
        "role_tree": {name: {} for name in names},
    }), encoding="utf-8")


@pytest.fixture
def project(temporary_git_repository: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Configure a project whose roles.yml declares team-leader and engineer."""
    project = temporary_git_repository
    config  = project / ".graphtraj" / "config.yml"
    config.parent.mkdir()
    config.write_text(yaml.safe_dump({
        "version": 1,
        "paths": {"project_root": ".", "docs": "docs",
                  "agent_worktrees": ".graphtraj/worktrees", "state": ".graphtraj/state"},
        "agent_runner": {"dispatch_depth": 1, "max_concurrency": 2},
    }), encoding="utf-8")
    _roles(project, "team-leader", "engineer")
    monkeypatch.chdir(project)
    return project


@pytest.mark.parametrize("front_matter", [
    "task_type: research\n",
    "difficulty: medium\n",
    "difficulty: medium\ndifficulty_reason: Small\nexecution-budget: {}\n",
    "- a list\n",
])
def test_front_matter_that_is_not_a_complete_budget_is_refused(front_matter: str) -> None:
    with pytest.raises(budgets.ExecutionBudgetError):
        budgets.read_execution_budget("---\n" + front_matter + "---\nBody.")


def test_a_body_without_front_matter_has_no_budget() -> None:
    assert budgets.read_execution_budget("Deliver it.\n\n---\n\nMore.") is None
    assert budgets.read_execution_budget(FIXTURE_BUDGET + "Deliver it.") is not None


def test_one_role_spelt_twice_in_planned_sessions_is_refused() -> None:
    with pytest.raises(budgets.ExecutionBudgetError, match="more than once"):
        budgets.read_execution_budget(_budget("{claude-worker: 1, claude_worker: 1}"))


def test_hyphenated_and_grouped_planned_roles_count_and_notify(tmp_path: Path) -> None:
    """Planned keys and actual role references meet as the same accounting key."""
    directory = tmp_path / "task"
    directory.mkdir()
    (directory / "task.yml").write_text("current_definition: task.md\n")
    (directory / "task.md").write_text(_budget(
        "{claude-worker: 1, team-leader: 1, opus_coding_team.engineer: 1}"))
    monitor = budgets.execution_budget_monitor(directory, "9", "planned")
    for role in ("claude_worker", "team-leader", "engineer"):
        monitor.record_session(role, role)
    usage = yaml.safe_load((directory / "execution-budget.yml").read_text())
    assert usage["sessions"] == {"claude_worker": 1, "team_leader": 1, "engineer": 1}
    assert not usage["notifications"]

    for role in ("claude-worker", "team_leader", "opus_coding_team.engineer"):
        monitor.record_session(role, role)
    usage = yaml.safe_load((directory / "execution-budget.yml").read_text())
    assert usage["sessions"] == {"claude_worker": 2, "team_leader": 2, "engineer": 2}
    assert sorted(usage["notifications"]) == [
        "planned_sessions.claude-worker:1",
        "planned_sessions.opus_coding_team.engineer:1",
        "planned_sessions.team-leader:1",
    ]


def test_registration_reports_whether_a_task_has_a_budget(project: Path) -> None:
    """Unbudgeted Tasks stay valid for work that dispatches no Agent."""
    assessed = _operate("task_register", {**_task("1", "assisted", budget=False)})
    assert not assessed.failed, assessed.document
    assert assessed.document["has_execution_budget"] is False
    budgeted = _operate("task_register", {**_task("2", "dispatched"), "parent_id": "1"})
    assert budgeted.document["has_execution_budget"] is True

    graph = _operate("task_graph", {"view": "full"}).document
    assert {task["task_id"]: task["has_execution_budget"] for task in graph["tasks"]} == {
        "1": False, "2": True,
    }


def test_planned_roles_must_name_configured_roles(project: Path) -> None:
    """Registration and a budget-changing revision check roles.yml; other revisions do not."""
    with pytest.raises(ValueError, match="reviewer; configured roles: engineer, team-leader"):
        _operate("task_register", {
            **_task("1", "planned"),
            "body": _budget("{team_leader: 1, reviewer: 1}") + "Deliver planned.",
        })

    accepted = _operate("task_register", {
        **_task("1", "planned"),
        "body": _budget("{team_leader: 1, default.engineer: 1}") + "Deliver planned.",
    })
    assert not accepted.failed, accepted.document
    (project / "evidence.md").write_text("Scope evidence.\n")

    def revise(body: str) -> Any:
        node    = next(task for task in _operate("task_graph", {"view": "full"}).document["tasks"]
                       if task["task_id"] == "1")
        return _operate("task_revise", {
            "product_preserving": True, "caused_by_event_ids": [], "evidence_refs": ["evidence.md"],
            "tasks": [{**_task("1", "planned"), "body": body,
                       "current_definition": node["current_definition"]}],
        })

    with pytest.raises(ValueError, match="does not configure: reviewer"):
        revise(_budget("{reviewer: 1}").replace(
            "  on_exceed:", "  revision_reason: Review added.\n  on_exceed:") + "Deliver planned.")

    # Removing a role from roles.yml never blocks unrelated revisions.
    _roles(project, "team-leader")
    unchanged = revise(_budget("{team_leader: 1, default.engineer: 1}") + "Deliver planned again.")
    assert not unchanged.failed, unchanged.document


def test_doctor_warns_only_about_active_unfinished_tasks_planning_missing_roles(
    project: Path,
) -> None:
    summary = _operate("task_register", _task("10", "stage-summary", budget=False))
    assert not summary.failed, summary.document
    for task_id, name in (("1", "open"), ("2", "retired")):
        result = _operate("task_register", {
            **_task(task_id, name, dependencies=["1"] if task_id == "2" else []),
            "parent_id": "10",
            "body": _budget("{engineer: 1}") + "Deliver it.",
        })
        assert not result.failed, result.document
    (project / "evidence.md").write_text("Retirement evidence.\n")
    node = next(task for task in _operate("task_graph", {"view": "full"}).document["tasks"]
                if task["task_id"] == "2")
    retired = _operate("task_revise", {
        "product_preserving": True, "caused_by_event_ids": [], "evidence_refs": ["evidence.md"],
        "tasks": [{**_task("2", "retired", dependencies=["1"]),
                   "parent_id": "10",
                   "body": _budget("{engineer: 1}") + "Deliver it.",
                   "disposition": "cancelled", "retirement_reason": "Not needed.",
                   "current_definition": node["current_definition"]}],
    })
    assert not retired.failed, retired.document
    assert not [line for line in diagnose_project(project).warnings if "roles.yml" in line]

    _roles(project, "team-leader")
    diagnosis = diagnose_project(project)
    assert diagnosis.succeeded
    assert [line for line in diagnosis.warnings if "roles.yml" in line] == [
        "Task 1 plans Sessions for roles roles.yml does not configure: engineer. Revise its "
        "execution_budget.planned_sessions with task_revise before dispatching those roles.",
    ]
