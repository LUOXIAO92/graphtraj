"""Project-scoped CLI calls from derived Agent Worktrees and subdirectories reach their project."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

import test_task_graph
from graphtraj.interfaces import tools
from graphtraj.interfaces.cli.graphtraj import main
from graphtraj.interfaces.hosted_cli import CONNECTION_ENV
from graphtraj.workspace.project_initialization import plan_project_setup
from graphtraj.workspace.runner_project import discover_project
from test_single_repository_layout import _committed_single_repository, _task_worktree

COMMANDS = (
    ('task', 'graph', '--view', 'full'),
    ('worldline', 'read'),
    ('doctor',),
)


@pytest.fixture(autouse=True)
def outside_agent_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run as a person's own terminal: no host channel and a private home."""
    monkeypatch.delenv(CONNECTION_ENV, raising=False)
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))


def _git(directory: Path, *arguments: str) -> None:
    subprocess.run(['git', *arguments], cwd=directory, check=True, capture_output=True)


def _external_harness(root: Path) -> Path:
    """Set up an external Harness whose Source Repository commits no configuration."""
    source = root / 'source'
    source.mkdir(parents=True)
    _git(source, 'init', '--initial-branch=main')
    _git(source, 'config', 'user.email', 'test@example.com')
    _git(source, 'config', 'user.name', 'Test')
    (source / 'README.md').write_text('# Source\n')
    _git(source, 'add', '.')
    _git(source, 'commit', '-m', 'Initial')
    plan_project_setup(root, source).apply()
    return root


def _record_facts(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """Register one Task and one Worldline fact from the project root."""
    monkeypatch.chdir(root)
    tools.register_current_task(test_task_graph._task('1', 'demo'))
    tools.append_worldline_event({'event': {
        'event': 'fixture-fact', 'caused_by_event_ids': [], 'evidence_refs': [],
    }}, cwd=root)


def _run(monkeypatch: pytest.MonkeyPatch, directory: Path, *arguments: str):
    """Invoke the CLI in-process from ``directory``."""
    monkeypatch.chdir(directory)
    return CliRunner().invoke(main, list(arguments))


def _assert_same_project(monkeypatch: pytest.MonkeyPatch, root: Path, directories: list[Path]) -> None:
    """Every command from each directory reports exactly what it reports at the root."""
    expected = {command: _run(monkeypatch, root, *command) for command in COMMANDS}
    for command, result in expected.items():
        assert result.exit_code == 0, (command, result.output)
    assert 'Demo' in expected[('task', 'graph', '--view', 'full')].output
    assert 'fixture-fact' in expected[('worldline', 'read')].output
    for directory in directories:
        for command in COMMANDS:
            result = _run(monkeypatch, directory, *command)
            assert (result.exit_code, result.output) == (0, expected[command].output), (directory, command)
        probe = yaml.safe_load(_run(monkeypatch, directory, 'runtimes').output)['project']
        assert (probe['path'], probe['initialized']) == (str(root.resolve()), True)
        # An explicit --project naming a derived directory resolves the same way.
        explicit = _run(monkeypatch, root.parent, 'runtimes', '--project', str(directory))
        assert yaml.safe_load(explicit.output)['project']['path'] == str(root.resolve())


def test_single_repository_derived_worktrees_and_subdirectories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """dev, a Task Worktree and its src/ read the repository's own Task graph and Worldline."""
    repository = _committed_single_repository(tmp_path / 'repo')
    worktree = _task_worktree(discover_project(repository))
    (worktree / 'src').mkdir()
    (repository / 'src').mkdir()
    _record_facts(monkeypatch, repository)

    _assert_same_project(monkeypatch, repository, [
        repository / '.graphtraj/.agent-worktrees/dev', worktree, worktree / 'src', repository / 'src',
    ])


def test_external_harness_derived_worktrees_and_subdirectories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same holds beneath an external Harness and its derived Worktrees."""
    harness = _external_harness(tmp_path / 'harness')
    project = discover_project(harness)
    worktree = _task_worktree(project)
    (worktree / 'src').mkdir()
    _record_facts(monkeypatch, harness)

    _assert_same_project(monkeypatch, harness, [
        harness / 'source', project.integration_worktree, worktree, worktree / 'src',
    ])


def test_directories_outside_projects_keep_their_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An uninitialized or broken directory reports its own configuration problem."""
    empty = tmp_path / 'empty'
    empty.mkdir()
    result = _run(monkeypatch, empty, 'task', 'graph')
    assert result.exit_code != 0
    assert 'GraphTraj Config was not found at {0}'.format(empty / '.graphtraj/config.yml') in result.output
    assert yaml.safe_load(_run(monkeypatch, empty, 'runtimes').output)['project']['initialized'] is False

    broken = tmp_path / 'broken'
    (broken / '.graphtraj').mkdir(parents=True)
    for content, message in (('version: 1\n', 'GraphTraj Config is invalid.'),
                             ('version: [\n', 'GraphTraj Config is not readable valid YAML.')):
        (broken / '.graphtraj/config.yml').write_text(content)
        for command in (('task', 'graph'), ('worldline', 'read')):
            result = _run(monkeypatch, broken, *command)
            assert result.exit_code != 0
            assert message in result.output


def test_setup_allows_nested_repositories_but_not_derived_worktrees(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Setup acts on its own directory and refuses a derived Worktree of a project."""
    repository = _committed_single_repository(tmp_path / 'repo')
    worktree = _task_worktree(discover_project(repository))
    harness = _external_harness(tmp_path / 'harness')
    external = _task_worktree(discover_project(harness))
    (external / 'src').mkdir()

    for directory in (repository / '.graphtraj/.agent-worktrees/dev', worktree, external, external / 'src'):
        with pytest.raises(ValueError, match='derived from a GraphTraj project'):
            tools.preview_or_apply_project_setup({}, cwd=directory)
        result = _run(monkeypatch, directory, 'setup')
        assert result.exit_code != 0
        assert 'derived from a GraphTraj project' in result.output
    assert not (external / '.graphtraj').exists()

    # An independent repository nested inside a project is set up as its own project.
    nested = _committed_single_repository(repository / 'vendor-project')
    assert discover_project(nested).harness_root == nested.resolve()
