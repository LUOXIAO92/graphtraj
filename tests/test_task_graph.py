from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from conftest import InstalledCommands, current_definition, initial_definition, run_process


def _configure(project: Path) -> Path:
    state = project / ".graphtraj" / "state"
    config = project / ".graphtraj" / "config.yml"
    config.parent.mkdir()
    config.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "paths": {
                    "project_root": ".",
                    "docs": "docs",
                    "agent_worktrees": ".graphtraj/worktrees",
                    "state": ".graphtraj/state",
                },
                "agent_runner": {"dispatch_depth": 1, "max_concurrency": 2},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return state


def _write(path: Path, value: object) -> Path:
    path.write_text(yaml.safe_dump(value, sort_keys=False), encoding="utf-8")
    return path


# Agents are dispatched only onto a budgeted Task. This budget plans no role
# and is generous enough that no fixture run reaches a threshold.
FIXTURE_BUDGET = (
    "---\n"
    "difficulty: low\n"
    "difficulty_reason: Test fixture\n"
    "execution_budget:\n"
    "  estimated_minutes:\n"
    "    total: 600\n"
    "  planned_sessions: {}\n"
    "  correction_rounds: 99\n"
    "  estimation_note: Generous fixture budget\n"
    "  on_exceed: Report to the parent\n"
    "---\n\n"
)


def _artifacts(dependencies: list[str]) -> dict[str, str]:
    """Name one consumed deliverable for each dependency."""
    return {key: f"delivered module of Task {key}" for key in dependencies}


def _strip_dependency_artifacts(state: Path, legacy: dict[str, object] | None = None) -> None:
    """Rewrite stored Tasks as written before ``dependency_artifacts`` existed.

    Each current definition loses the field, or gets ``legacy[task_id]`` in
    its place, and the stored index returns to its earlier schema without it.
    """
    for record_path in sorted((state / "tasks").glob("*/task.yml")):
        record = yaml.safe_load(record_path.read_text(encoding="utf-8"))
        path   = record_path.parent / record["current_definition"]
        _, metadata, body = path.read_text(encoding="utf-8").split("---\n", 2)
        task = yaml.safe_load(metadata)["task"]
        del task["dependency_artifacts"]
        if legacy is not None and record["task_id"] in legacy:
            task["dependency_artifacts"] = legacy[record["task_id"]]
        path.chmod(0o644)
        path.write_text("---\n" + yaml.safe_dump({"task": task}, sort_keys=False, allow_unicode=True)
                        + "---\n" + body, encoding="utf-8")
        path.chmod(0o444)

    index = state / "task-index.json"
    if index.is_file():
        stored = json.loads(index.read_text(encoding="utf-8"))
        stored["schema_version"] = 2
        for node in stored["tasks"].values():
            node.pop("dependency_artifacts", None)
        index.write_text(json.dumps(stored), encoding="utf-8")


def _task(
    task_id: str,
    name: str,
    *,
    dependencies: list[str] | None = None,
    budget: bool = True,
) -> dict[str, object]:
    """Return one Task definition, budgeted unless ``budget`` is False."""
    return {
        "task_id":           task_id,
        "task_name":         name,
        "source":            f"https://github.com/example/project/issues/{task_id}",
        "title":             name.replace("-", " ").title(),
        "body":              (FIXTURE_BUDGET if budget else "") + f"Deliver {name}.",
        "dependencies":      dependencies or [],
        "dependency_artifacts": _artifacts(dependencies or []),
        "schema_version":    2,
        "parent_id":         None,
        "disposition":       "active",
        "replaced_by":       [],
        "retirement_reason": None,
    }


def _revised(
    task: dict[str, object],
    observed: str | None,
    **facts: object,
) -> dict[str, object]:
    """Return one revision entry based on the observed current definition.

    Changed ``dependencies`` bring matching artifacts unless supplied.
    """
    if "dependencies" in facts:
        facts = {"dependency_artifacts": _artifacts(facts["dependencies"]), **facts}
    return {**task, **facts, "current_definition": observed}


def _metadata(snapshot: str) -> dict[str, object]:
    """Read the Task metadata stored ahead of a definition's exact body."""
    return yaml.safe_load(snapshot.split("---\n", 2)[1])["task"]


def _non_coding_task(
    task_id: str,
    name: str,
    *,
    task_type: str,
) -> dict[str, object]:
    return {
        **_task(task_id, name),
        "body": (
            "---\n"
            "task_type: {0}\n"
            "---\n\n"
            "Investigate {1}."
        ).format(task_type, name),
    }


def _run(
    commands: InstalledCommands, project: Path, *arguments: str
):
    return run_process([str(commands.product), "task", *arguments], cwd=project)


def _register(
    commands: InstalledCommands,
    project: Path,
    task: dict[str, object],
) -> None:
    path = _write(project / "register.yml", task)
    result = _run(commands, project, "register", "--task-file", str(path))
    assert result.returncode == 0, result.stderr


def _complete(
    commands: InstalledCommands,
    project: Path,
    task_id: str,
) -> None:
    """Accept one Task without file delivery through the installed command."""
    (project / "completion-evidence.md").write_text("The owner accepted the result.\n", encoding="utf-8")
    completion = _write(project / "completion.yml", {
        "task_id": task_id, "current_definition": current_definition(project, task_id),
        "reason": "The owner accepts this result.", "cancelled_scope": {},
        "caused_by_event_ids": [], "evidence_refs": ["completion-evidence.md"],
    })
    result = _run(commands, project, "complete", "--completion-file", str(completion))
    assert result.returncode == 0, result.stderr


def _change_status(
    commands: InstalledCommands,
    project: Path,
    task_id: str,
    status: str,
) -> None:
    evidence = project / "delivery-evidence.md"
    evidence.write_text("Main validated the current delivery fact.\n", encoding="utf-8")
    change = _write(
        project / "state-change.yml",
        {
            "task_id": task_id,
            "status": status,
            "active_team_ordinal": None,
            "worktree": None,
            "branch": None,
            "current_candidate": None,
            "caused_by_event_ids": [],
            "evidence_refs": ["delivery-evidence.md"],
        },
    )
    result = _run(commands, project, "update", "--state-file", str(change))
    assert result.returncode == 0, result.stderr


def test_installed_command_registers_an_accepted_issue_as_a_task(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure(project)
    issue = _write(project / "issue.yml", _task("73", "task-readiness", budget=False))

    result = _run(
        installed_commands, project, "register", "--task-file", str(issue)
    )

    assert result.returncode == 0, result.stderr
    directory = state / "tasks" / "73-task-readiness"
    assert directory.is_dir()
    events = [
        json.loads(line)
        for path in (state / "worldline").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(events) == 1
    # The initial text is named by its registration event; no task.md exists.
    initial = f"definitions/{events[0]['event_id']}.md"
    assert sorted(path.relative_to(directory).as_posix() for path in directory.rglob("*.md")) == [initial]
    assert (directory / initial).stat().st_mode & 0o777 == 0o444
    snapshot = (directory / initial).read_text(encoding="utf-8")
    assert "  task_id: '73'\n" in snapshot
    assert "  source: https://github.com/example/project/issues/73\n" in snapshot
    assert snapshot.endswith("---\nDeliver task-readiness.")
    assert yaml.safe_load((directory / "task.yml").read_text(encoding="utf-8")) == {
        "task_id": "73",
        "task_name": "task-readiness",
        "current_definition": initial,
        "status": "pending",
        "active_team_ordinal": None,
        "worktree": None,
        "branch": None,
        "current_candidate": None,
        "schema_version": 2,
    }
    assert events[0]["event"] == "task-registered"
    assert events[0]["task_id"] == "73"
    assert events[0]["evidence_refs"] == [
        ".graphtraj/state/tasks/73-task-readiness/" + initial
    ]


def test_installed_command_registers_an_accepted_task_without_an_engineer_tier(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    """Registration keeps difficulty and its budget without an Engineer tier."""
    project = temporary_git_repository
    state = _configure(project)
    definition = {
        **_task("77", "unified-engineer"),
        "body": (
            "---\n"
            "difficulty: medium\n"
            "difficulty_reason: One role source spans setup and dispatch\n"
            "execution_budget:\n"
            "  estimated_minutes:\n"
            "    implementation: 10\n"
            "    validation: 10\n"
            "    review: 5\n"
            "    total: 30\n"
            "  planned_sessions:\n"
            "    team_leader: 1\n"
            "    engineer: 1\n"
            "    standards_reviewer: 1\n"
            "    spec_reviewer: 1\n"
            "    delivery_state: 1\n"
            "  correction_rounds: 1\n"
            "  estimation_note: The accepted budget selects no Engineer role\n"
            "  on_exceed: Notify the caller and preserve the running Session\n"
            "---\n"
            "\n"
            "Deliver unified-engineer.\n"
        ),
    }
    issue = _write(project / "issue.yml", definition)

    result = _run(
        installed_commands, project, "register", "--task-file", str(issue)
    )

    assert result.returncode == 0, result.stderr
    snapshot = initial_definition(state / "tasks" / "77-unified-engineer").read_text(
        encoding="utf-8"
    )
    assert snapshot.endswith("---\n" + definition["body"])
    assert "engineer_tier" not in snapshot


@pytest.mark.parametrize("front_matter", [
    "task_type: research\n",
    "difficulty: medium\n",
    "difficulty: medium\ndifficulty_reason: Small\nexecution-budget:\n  correction_rounds: 1\n",
    "- not a mapping\n",
])
def test_installed_command_refuses_front_matter_that_is_not_a_budget(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    front_matter: str,
) -> None:
    project = temporary_git_repository
    state = _configure(project)
    issue = _write(
        project / "research-task.yml",
        {**_task("74", "research-task"),
         "body": "---\n" + front_matter + "---\n\nInvestigate research-task."},
    )

    result = _run(
        installed_commands, project, "register", "--task-file", str(issue)
    )

    assert result.returncode != 0
    assert "execution budget" in result.stderr
    assert not (state / "tasks" / "74-research-task").exists()


def test_installed_command_refuses_a_misspelt_budget_in_a_revision(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure(project)
    _register(installed_commands, project, _task("74", "research-task"))
    evidence = project / "research-revision.md"
    evidence.write_text("Research scope changed.\n", encoding="utf-8")
    revision = _write(
        project / "research-revision.yml",
        {
            "product_preserving": True,
            "caused_by_event_ids": [],
            "evidence_refs": ["research-revision.md"],
            "tasks": [
                _revised(_non_coding_task("74", "research-task", task_type="analysis"),
                         current_definition(state, "74"))
            ],
        },
    )

    result = _run(
        installed_commands, project, "revise", "--revision-file", str(revision)
    )

    assert result.returncode != 0
    assert "execution budget" in result.stderr


def test_installed_command_revises_task_whose_body_names_a_source(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure(project)
    task = {
        **_non_coding_task("74", "research-task", task_type="research"),
        "body": "Source: field-notes\n\nInvestigate research-task.",
    }
    _register(installed_commands, project, task)
    directory = state / "tasks" / "74-research-task"
    initial_path = initial_definition(directory)
    initial_snapshot = initial_path.read_text(encoding="utf-8")
    assert initial_snapshot.endswith("---\n" + task["body"])
    assert _metadata(initial_snapshot)["source"] == "https://github.com/example/project/issues/74"

    evidence = project / "source-revision.md"
    evidence.write_text("Research notes were extended.\n", encoding="utf-8")
    revision = _write(
        project / "source-revision.yml",
        {
            "product_preserving": True,
            "caused_by_event_ids": [],
            "evidence_refs": ["source-revision.md"],
            "tasks": [
                _revised({**task, "body": task["body"] + "\n\nPreserve field notes."},
                         current_definition(state, "74"))
            ],
        },
    )

    result = _run(
        installed_commands, project, "revise", "--revision-file", str(revision)
    )

    assert result.returncode == 0, result.stderr
    state_record = yaml.safe_load((directory / "task.yml").read_text(encoding="utf-8"))
    revised_snapshot = (directory / state_record["current_definition"]).read_text(
        encoding="utf-8"
    )
    assert state_record["current_definition"].startswith("definitions/")
    # Both versions remain; the newer revision sorts after the initial text.
    assert sorted(directory.glob("definitions/*.md")) == [
        initial_path, directory / state_record["current_definition"]
    ]
    assert initial_path.read_text(encoding="utf-8") == initial_snapshot
    assert revised_snapshot.endswith("---\n" + task["body"] + "\n\nPreserve field notes.")
    assert _metadata(revised_snapshot)["source"] == "https://github.com/example/project/issues/74"


def test_installed_command_corrects_a_dependency_and_generates_current_readiness(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure(project)
    _register(installed_commands, project, _task("10", "stage-summary", budget=False))
    _register(installed_commands, project, {**_task("1", "foundation"), "parent_id": "10"})
    _register(installed_commands, project, {**_task("2", "design", dependencies=["1"]), "parent_id": "10"})
    _register(
        installed_commands,
        project,
        {**_task("3", "feature", dependencies=["1", "2"]), "parent_id": "10"},
    )
    _complete(installed_commands, project, "1")
    evidence = project / "validation.md"
    evidence.write_text("The feature needs only the foundation.\n", encoding="utf-8")
    revision = _write(
        project / "revision.yml",
        {
            "product_preserving": True,
            "caused_by_event_ids": [],
            "evidence_refs": ["validation.md"],
            "tasks": [
                _revised(
                    {**_task("3", "feature", dependencies=["1"]), "parent_id": "10"},
                    current_definition(state, "3"),
                )
            ],
        },
    )

    result = _run(
        installed_commands, project, "revise", "--revision-file", str(revision)
    )

    assert result.returncode == 0, result.stderr
    event = yaml.safe_load(result.stdout)
    task_directory = state / "tasks" / "3-feature"
    task_state = yaml.safe_load(
        (task_directory / "task.yml").read_text(encoding="utf-8")
    )
    assert _metadata((task_directory / task_state["current_definition"]).read_text(
        encoding="utf-8"))["dependencies"] == ["1"]
    assert task_state["current_definition"] == (
        f"definitions/{event['event_id']}.md"
    )
    assert (task_directory / task_state["current_definition"]).is_file()
    initial_snapshot = initial_definition(task_directory).read_text(encoding="utf-8")
    assert _metadata(initial_snapshot)["dependencies"] == ["1", "2"]
    assert initial_snapshot.endswith("---\n" + FIXTURE_BUDGET + "Deliver feature.")
    graph = _run(installed_commands, project, "graph", "--view", "full")
    assert graph.returncode == 0, graph.stderr
    projection = yaml.safe_load(graph.stdout)
    expected = {
        "tasks": [
            {
                "task_id": "1",
                "task_name": "foundation",
                "title": "Foundation",
                "status": "integrated",
                "active": True,
                "ready": False,
                "dependencies": [],
                "replaced_by": [],
            },
            {
                "task_id": "2",
                "task_name": "design",
                "title": "Design",
                "status": "pending",
                "active": True,
                "ready": True,
                "dependencies": ["1"],
                "replaced_by": [],
            },
            {
                "task_id": "3",
                "task_name": "feature",
                "title": "Feature",
                "status": "pending",
                "active": True,
                "ready": True,
                "dependencies": ["1"],
                "replaced_by": [],
            },
            {
                "task_id": "10",
                "task_name": "stage-summary",
                "title": "Stage Summary",
                "status": "pending",
                "active": True,
                "ready": True,
                "dependencies": [],
                "replaced_by": [],
            },
        ]
    }
    for actual, wanted in zip(projection["tasks"], expected["tasks"], strict=True):
        assert {key: actual[key] for key in wanted} == wanted
    assert not (state / "dag.md").exists()
    assert not (state / "task-map.yml").exists()


def test_installed_command_merges_two_tasks_into_one_new_task_atomically(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure(project)
    _register(installed_commands, project, _task("1", "first-half", budget=False))
    _register(installed_commands, project, _task("2", "second-half", dependencies=["1"], budget=False))
    evidence = project / "merge-validation.md"
    evidence.write_text(
        "The halves are not independently deliverable.\n", encoding="utf-8"
    )
    revision = _write(
        project / "merge.yml",
        {
            "product_preserving": True,
            "caused_by_event_ids": [],
            "evidence_refs": ["merge-validation.md"],
            "tasks": [
                _revised(_task("1", "first-half", budget=False), current_definition(state, "1"), disposition="superseded",
                         replaced_by=["3"], retirement_reason="Merged into Task 3."),
                _revised(_task("2", "second-half", dependencies=["1"], budget=False), current_definition(state, "2"),
                         disposition="superseded", replaced_by=["3"], retirement_reason="Merged into Task 3."),
                _revised(_task("3", "combined-task", budget=False), None),
            ],
        },
    )

    result = _run(
        installed_commands, project, "revise", "--revision-file", str(revision)
    )

    assert result.returncode == 0, result.stderr
    event = yaml.safe_load(result.stdout)
    assert event["affected_task_ids"] == ["1", "2", "3"]
    graph = yaml.safe_load(_run(installed_commands, project, "graph", "--view", "full").stdout)
    tasks = {task["task_id"]: task for task in graph["tasks"]}
    for task_id in ("1", "2"):
        assert tasks[task_id]["active"] is False
        assert tasks[task_id]["disposition"] == "superseded"
        assert tasks[task_id]["replaced_by"] == ["3"]
    assert tasks["3"]["active"] is True
    assert tasks["3"]["current_definition"] == f"definitions/{event['event_id']}.md"
    assert (state / "tasks/3-combined-task" / tasks["3"]["current_definition"]).is_file()
    assert not (state / "tasks/3-combined-task/task.md").exists()
    assert [task["task_id"] for task in graph["tasks"] if task["ready"]] == [
        "3"
    ]


def test_revision_keeps_created_task_evidence_unique_and_worldline_readable(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure(project)
    _register(installed_commands, project, _task("1", "first-half", budget=False))
    _register(installed_commands, project, _task("2", "second-half", dependencies=["1"], budget=False))
    (project / "merge-validation.md").write_text("Merge the halves.\n", encoding="utf-8")
    revision = _write(
        project / "merge-with-created-evidence.yml",
        {
            "product_preserving": True,
            "caused_by_event_ids": [],
            "evidence_refs": ["merge-validation.md"],
            "tasks": [
                _revised(_task("1", "first-half", budget=False), current_definition(state, "1"), disposition="superseded",
                         replaced_by=["3"], retirement_reason="Merged into Task 3."),
                _revised(_task("2", "second-half", dependencies=["1"], budget=False), current_definition(state, "2"),
                         disposition="superseded", replaced_by=["3"], retirement_reason="Merged into Task 3."),
                _revised(_task("3", "combined-task", budget=False), None),
            ],
        },
    )

    revision_result = _run(
        installed_commands, project, "revise", "--revision-file", str(revision)
    )
    worldline_result = run_process(
        [str(installed_commands.product), "worldline", "read"], cwd=project
    )

    assert revision_result.returncode == 0, revision_result.stderr
    assert worldline_result.returncode == 0, worldline_result.stderr
    event = json.loads(worldline_result.stdout.splitlines()[-1])
    # The created Task's initial text is named by this revision event.
    created_evidence = ".graphtraj/state/tasks/3-combined-task/definitions/{0}.md".format(
        event["event_id"]
    )
    assert event["definition_refs"]["3"] == created_evidence
    assert event["evidence_refs"].count(created_evidence) == 1


def test_revision_rejects_a_dependency_on_an_unregistered_task_without_changes(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure(project)
    _register(installed_commands, project, _task("1", "foundation", budget=False))
    _register(
        installed_commands,
        project,
        _task("2", "feature", dependencies=["1"], budget=False),
    )
    task_states = {
        path: path.read_bytes()
        for path in (state / "tasks").glob("*/task.yml")
    }
    worldline = {
        path: path.read_bytes() for path in (state / "worldline").glob("*.jsonl")
    }
    evidence = project / "invalid-validation.md"
    evidence.write_text("This correction is incomplete.\n", encoding="utf-8")
    revision = _write(
        project / "invalid-revision.yml",
        {
            "product_preserving": True,
            "caused_by_event_ids": [],
            "evidence_refs": ["invalid-validation.md"],
            "tasks": [
                _revised(_task("2", "feature", dependencies=["9"], budget=False), current_definition(state, "2"))
            ],
        },
    )

    result = _run(
        installed_commands, project, "revise", "--revision-file", str(revision)
    )

    assert result.returncode == 1
    assert "dangling" in result.stderr
    assert {path: path.read_bytes() for path in task_states} == task_states
    assert {path: path.read_bytes() for path in worldline} == worldline
    assert tuple((state / "tasks" / "2-feature").glob("definitions/*")) == (
        initial_definition(state / "tasks" / "2-feature"),
    )


def test_revision_with_missing_evidence_rolls_back_task_and_worldline(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure(project)
    _register(installed_commands, project, _task("1", "foundation"))
    state_path = state / "tasks" / "1-foundation" / "task.yml"
    before_state = state_path.read_bytes()
    shard = next((state / "worldline").glob("*.jsonl"))
    before_worldline = shard.read_bytes()
    revision = _write(
        project / "missing-evidence.yml",
        {
            "product_preserving": True,
            "caused_by_event_ids": [],
            "evidence_refs": ["missing.md"],
            "tasks": [
                _revised({**_task("1", "foundation"), "title": "Corrected Foundation"},
                         current_definition(state, "1"))
            ],
        },
    )

    result = _run(
        installed_commands, project, "revise", "--revision-file", str(revision)
    )

    assert result.returncode == 1
    assert state_path.read_bytes() == before_state
    assert shard.read_bytes() == before_worldline
    assert tuple((state_path.parent / "definitions").glob("*.md")) == (
        initial_definition(state_path.parent),
    )


def test_installed_command_records_a_validated_task_state_change(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure(project)
    _register(installed_commands, project, _task("1", "foundation"))
    evidence = project / "readiness.md"
    evidence.write_text("Main confirmed dispatch readiness.\n", encoding="utf-8")
    change = _write(
        project / "state-change.yml",
        {
            "task_id": "1",
            "status": "ready",
            "active_team_ordinal": None,
            "worktree": None,
            "branch": None,
            "current_candidate": None,
            "caused_by_event_ids": [],
            "evidence_refs": ["readiness.md"],
        },
    )

    result = _run(
        installed_commands, project, "update", "--state-file", str(change)
    )

    assert result.returncode == 0, result.stderr
    event = yaml.safe_load(result.stdout)
    assert event["event"] == "task-state-changed"
    assert event["from_status"] == "pending"
    assert event["to_status"] == "ready"
    assert event["active_team_ordinal"] is None
    assert event["current_candidate"] is None
    assert set(event) == {
        "event_id",
        "captured_at",
        "event",
        "caused_by_event_ids",
        "evidence_refs",
        "task_id",
        "from_status",
        "to_status",
        "active_team_ordinal",
        "worktree",
        "branch",
        "current_candidate",
    }
    current = yaml.safe_load(
        (state / "tasks" / "1-foundation" / "task.yml").read_text(
            encoding="utf-8"
        )
    )
    assert current["status"] == "ready"
    assert current["active_team_ordinal"] is None
    assert current["current_candidate"] is None


def test_generic_task_updates_cannot_unlock_dependents_without_integration(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    _configure(project)
    _register(installed_commands, project, _task("1", "foundation", budget=False))
    _register(
        installed_commands,
        project,
        _task("2", "feature", dependencies=["1"], budget=False),
    )

    before = yaml.safe_load(_run(installed_commands, project, "graph").stdout)
    assert next(item for item in before["tasks"] if item["task_id"] == "2")[
        "ready"
    ] is False

    for status in (
        "ready",
        "implementing",
        "reviewing",
        "awaiting-integration",
    ):
        _change_status(installed_commands, project, "1", status)

    after = yaml.safe_load(_run(installed_commands, project, "graph").stdout)
    assert next(item for item in after["tasks"] if item["task_id"] == "2")[
        "ready"
    ] is False


def test_hidden_runtime_marker_beside_tasks_is_not_a_task(tmp_path: Path) -> None:
    """A Runtime's hidden write marker (``.claude/.cc-writes``) never breaks Task operations."""
    from graphtraj.graph.task_graph import read_graph, register_task

    state = tmp_path / "state"
    register_task(state, tmp_path, _task("1", "first", budget=False))
    (state / "tasks/.claude/.cc-writes").mkdir(parents=True)
    register_task(state, tmp_path, _task("2", "second", dependencies=["1"], budget=False))
    graph = read_graph(state)
    assert ".claude" not in str(graph)
    assert (state / "tasks/.claude/.cc-writes").is_dir()


def test_one_task_load_ignores_unrelated_half_written_task(tmp_path: Path) -> None:
    """Reading one Task skips unrelated damage that the full view still reports."""
    import pytest

    from graphtraj.graph.task_graph import (
        UnknownTask, _load_states, _load_task_state, register_task,
    )

    state = tmp_path / "state"
    tasks = state / "tasks"
    register_task(state, tmp_path, _task("1", "first", budget=False))
    register_task(state, tmp_path, _task("12", "twelfth", dependencies=["1"], budget=False))
    (tasks / "2-half-written").mkdir()

    directory, record = _load_task_state(tasks, "1")
    assert directory == tasks / "1-first" and record["task_name"] == "first"
    with pytest.raises(ValueError, match="Task state is invalid"):
        _load_states(tasks)
    with pytest.raises(ValueError, match="Task state is invalid"):
        _load_task_state(tasks, "2")
    with pytest.raises(UnknownTask):
        _load_task_state(tasks, "3")

    own = tasks / "1-first" / "task.yml"
    _write(own, {**yaml.safe_load(own.read_text(encoding="utf-8")), "status": "unknown"})
    with pytest.raises(ValueError, match="Task state is invalid"):
        _load_task_state(tasks, "1")


def test_registration_never_shows_a_task_directory_without_its_state(
    tmp_path: Path, monkeypatch
) -> None:
    """A reader without the Task lock sees each new Task only once complete."""
    from graphtraj.graph import task_graph

    state = tmp_path / "state"
    task_graph.register_task(state, tmp_path, _task("1", "first", budget=False))
    write = task_graph._write_yaml
    observed = []

    def read_while_writing(path: Path, value: dict) -> None:
        observed.append(sorted(task_graph._load_states(state / "tasks")))
        write(path, value)

    monkeypatch.setattr(task_graph, "_write_yaml", read_while_writing)
    task_graph.register_task(state, tmp_path, _task("2", "second", dependencies=["1"], budget=False))
    (tmp_path / "revision.md").write_text("Add a Task.\n", encoding="utf-8")
    task_graph.revise_tasks(state, tmp_path, {
        "product_preserving": True,
        "caused_by_event_ids": [],
        "evidence_refs": ["revision.md"],
        "tasks": [_revised(_task("3", "third", dependencies=["2"], budget=False), None)],
    })
    monkeypatch.undo()

    assert observed
    assert sorted(task_graph._load_states(state / "tasks")) == ["1", "2", "3"]
    assert not any(path.name.startswith(".staging-") for path in (state / "tasks").iterdir())
