"""A whole-project status view scans the retained Session records once, not once per Session."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from graphtraj.execution import runner_status


@pytest.fixture
def scans(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Retain six Sessions in Task Traces and count the configuration loads that start each scan."""
    import graphtraj.configuration.project_configuration as configuration
    import graphtraj.workspace.runner_project as runner_project

    for index in range(6):
        retained = tmp_path / f'state/tasks/{index}-task/teams/1/traces/{index}-task-handover0-engineer@engineer_{index}/runner'
        retained.mkdir(parents=True)
        (retained / 'session.yml').write_text('retirement: {}\n')
    (tmp_path / 'runner/sessions/live').mkdir(parents=True)
    loads: list[Path] = []
    monkeypatch.setattr(configuration, 'load_project_configuration',
                        lambda root: loads.append(root) or SimpleNamespace(state=tmp_path / 'state'))
    monkeypatch.setattr(runner_project, 'discover_project_root', lambda cwd: tmp_path)
    return loads


def test_one_enumeration_scans_retained_records_once(tmp_path: Path, scans: list[Path]) -> None:
    records, failures = runner_status._recorded_sessions(tmp_path / 'runner')
    assert {alias for alias, _ in failures} == {'live', *(f'{index}-task-handover0-engineer@engineer_{index}' for index in range(6))}
    assert len(scans) == 1


def test_the_member_default_tree_scans_once(
    tmp_path: Path, scans: list[Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_status, 'discover_runner_directory', lambda cwd: tmp_path / 'runner')
    monkeypatch.setattr(runner_status, 'caller_alias', lambda runner: 'live')
    runner_status.status_tree(tmp_path)
    assert len(scans) == 1


def test_the_shared_scan_ends_with_its_call(tmp_path: Path, scans: list[Path]) -> None:
    """A later call sees records retired after the earlier one."""
    runner_status._recorded_sessions(tmp_path / 'runner')
    runner_status._recorded_sessions(tmp_path / 'runner')
    assert len(scans) == 2
    assert runner_status._retained_scan.get() is None


def _session_mapping(alias: str, task_id: str, worktree: Path, parent: str | None = None) -> dict:
    """Return a valid current execution mapping for retained-scan regression tests."""
    return {
        "alias":               alias,
        "runtime":             "codex",
        "session":             f"session-{alias}",
        "task_id":             task_id,
        "team_generation":     1,
        "role":                "engineer",
        "parent":              parent,
        "retained_batch_file": str(worktree / "batch.yml"),
        "worktree_path":       str(worktree),
        "trace_file":          str(worktree / f"{alias}.jsonl"),
        "worker_pid":          999999,
        "runtime_pid":         999998,
    }


def _seed_retired_sessions(state: Path, worktree: Path, count: int) -> None:
    """Populate ``count`` retired historical sessions across distinct tasks."""
    import yaml

    for index in range(count):
        tid = str(100 + index)
        alias = f"{tid}-history-handover0-engineer@engineer_{index}"
        retained = state / "tasks" / f"{tid}-history" / "teams" / "1" / "traces" / alias / "runner"
        retained.mkdir(parents=True)
        mapping = _session_mapping(alias, tid, worktree)
        (retained / "session.yml").write_text(
            yaml.safe_dump({"retirement": {"mapping": mapping}}), encoding="utf-8",
        )
        (retained / "execution.yml").write_text(
            yaml.safe_dump({"outcome": "completed"}), encoding="utf-8",
        )


def test_require_stopped_subtree_scans_retained_sessions_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """require_stopped_subtree performs at most one retained glob regardless of retired count."""
    import yaml
    import graphtraj.configuration.project_configuration as configuration
    import graphtraj.workspace.runner_project as runner_project

    runner = tmp_path / "runner"
    state = tmp_path / "state"
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    _seed_retired_sessions(state, worktree, count=25)

    leader = "50-active-handover0-leader@lead"
    engineer = "50-active-handover0-engineer@eng"
    for alias, parent in ((leader, None), (engineer, leader)):
        session_dir = runner / "sessions" / alias
        session_dir.mkdir(parents=True)
        (session_dir / "mapping.yml").write_text(
            yaml.safe_dump(_session_mapping(alias, "50", worktree, parent=parent)),
            encoding="utf-8",
        )
        (session_dir / "execution.yml").write_text(
            yaml.safe_dump({"outcome": "completed"}), encoding="utf-8",
        )

    glob_calls: list[str] = []
    real_glob = Path.glob

    def counting_glob(self: Path, pattern: str, *args, **kwargs):
        if pattern == "*/teams/*/traces/*/runner":
            glob_calls.append(str(self))
        return real_glob(self, pattern, *args, **kwargs)

    monkeypatch.setattr(Path, "glob", counting_glob)
    monkeypatch.setattr(configuration, "load_project_configuration",
                        lambda root: SimpleNamespace(state=state))
    monkeypatch.setattr(runner_project, "discover_project_root", lambda cwd: tmp_path)

    runner_status.require_stopped_subtree(runner, leader)

    assert len(glob_calls) == 1
    assert runner_status._retained_scan.get() is None


def test_cleanup_task_mappings_scans_retained_sessions_once_across_members(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """cleanup_task / _task_mappings scans retained traces once even with multiple worktree members."""
    import yaml
    import graphtraj.configuration.project_configuration as configuration
    from graphtraj.execution import runner_cleanup
    import graphtraj.workspace.runner_project as runner_project

    runner = tmp_path / "runner"
    state = tmp_path / "state"
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    _seed_retired_sessions(state, worktree, count=20)

    # Seed 3 stopped active members sharing the same worktree.
    leader = "60-demo-handover0-leader@lead"
    members = [
        (leader, None),
        ("60-demo-handover0-engineer@eng1", leader),
        ("60-demo-handover0-engineer@eng2", leader),
    ]
    for alias, parent in members:
        session_dir = runner / "sessions" / alias
        session_dir.mkdir(parents=True)
        (session_dir / "mapping.yml").write_text(
            yaml.safe_dump(_session_mapping(alias, "60", worktree, parent=parent)),
            encoding="utf-8",
        )
        (session_dir / "execution.yml").write_text(
            yaml.safe_dump({"outcome": "completed"}), encoding="utf-8",
        )

    glob_calls: list[str] = []
    real_glob = Path.glob

    def counting_glob(self: Path, pattern: str, *args, **kwargs):
        if pattern == "*/teams/*/traces/*/runner":
            glob_calls.append(str(self))
        return real_glob(self, pattern, *args, **kwargs)

    monkeypatch.setattr(Path, "glob", counting_glob)
    monkeypatch.setattr(configuration, "load_project_configuration",
                        lambda root: SimpleNamespace(state=state))
    monkeypatch.setattr(runner_project, "discover_project_root", lambda cwd: tmp_path)
    monkeypatch.setattr(runner_cleanup, "_process_alive", lambda pid: False)

    target = runner_cleanup.CleanupTarget(
        project=SimpleNamespace(runner_directory=runner, state_directory=state, harness_root=tmp_path),
        task_id="60",
        task_name="demo",
        task_directory=state / "tasks" / "60-demo",
        worktree=worktree,
        branch="agent/60-demo",
        status="integrated",
        candidate="deadbeef",
    )

    mappings, errors, busy = runner_cleanup._task_mappings(target)

    assert len(mappings) == 3
    assert errors == []
    assert busy == []
    assert len(glob_calls) == 1
    assert runner_status._retained_scan.get() is None
