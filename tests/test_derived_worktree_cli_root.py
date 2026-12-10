"""Project-scoped CLI calls from derived Agent Worktrees and subdirectories reach their project."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

import test_task_graph
from graphtraj.interfaces import tools
from graphtraj.interfaces.cli.graphtraj import main
from graphtraj.interfaces.hosted_cli import CONNECTION_ENV
from graphtraj.workspace.project_initialization import plan_project_setup
from graphtraj.workspace.runner_project import discover_project, discover_project_root
from test_single_repository_layout import _committed_single_repository, _git, _task_worktree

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


def _fresh_repository(directory: Path) -> Path:
    """Create one Git repository with its own ``.git`` directory and one commit."""
    directory.mkdir(parents=True)
    _git(directory, 'init', '--initial-branch=main')
    _git(directory, 'config', 'user.email', 'test@example.com')
    _git(directory, 'config', 'user.name', 'Test')
    (directory / 'README.md').write_text('# Source\n')
    _git(directory, 'add', '.')
    _git(directory, 'commit', '-m', 'Initial')
    return directory


def _external_harness(root: Path) -> Path:
    """Set up an external Harness whose Source Repository commits no configuration."""
    plan_project_setup(root, _fresh_repository(root / 'source')).apply()
    return root


def _record_facts(root: Path) -> None:
    """Register one Task and one Worldline fact through the project root."""
    tools.register_current_task(test_task_graph._task('1', 'demo'), cwd=root)
    tools.append_worldline_event({'event': {
        'event': 'fixture-fact', 'caused_by_event_ids': [], 'evidence_refs': [],
    }}, cwd=root)


def _run(
    monkeypatch: pytest.MonkeyPatch, directory: Path, *arguments: str, input: str | None = None,
):
    """Invoke the CLI in-process from ``directory``."""
    monkeypatch.chdir(directory)
    return CliRunner().invoke(main, list(arguments), input=input)


def _assert_same_project(
    monkeypatch: pytest.MonkeyPatch, root: Path, directories: list[Path],
) -> None:
    """Every command from each directory reports exactly what it reports at the root."""
    expected = {command: _run(monkeypatch, root, *command) for command in COMMANDS}
    for command, result in expected.items():
        assert result.exit_code == 0, (command, result.output)
    assert 'Demo' in expected[('task', 'graph', '--view', 'full')].output
    assert 'fixture-fact' in expected[('worldline', 'read')].output
    for directory in directories:
        for command in COMMANDS:
            result = _run(monkeypatch, directory, *command)
            assert (result.exit_code, result.output) == (0, expected[command].output), (
                directory, command)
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
    _record_facts(repository)

    _assert_same_project(monkeypatch, repository, [
        repository / '.graphtraj/.agent-worktrees/dev', worktree, worktree / 'src',
        repository / 'src',
    ])


def test_external_harness_derived_worktrees_and_subdirectories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same holds beneath an external Harness and its derived Worktrees."""
    harness = _external_harness(tmp_path / 'harness')
    project = discover_project(harness)
    worktree = _task_worktree(project)
    (worktree / 'src').mkdir()
    _record_facts(harness)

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
    missing = 'GraphTraj Config was not found at {0}'.format(empty / '.graphtraj/config.yml')
    assert missing in result.output
    probe = yaml.safe_load(_run(monkeypatch, empty, 'runtimes').output)
    assert probe['project']['initialized'] is False

    broken = tmp_path / 'broken'
    (broken / '.graphtraj').mkdir(parents=True)
    for content, message in (('version: 1\n', 'GraphTraj Config is invalid.'),
                             ('version: [\n', 'GraphTraj Config is not readable valid YAML.')):
        (broken / '.graphtraj/config.yml').write_text(content)
        for command in (('task', 'graph'), ('worldline', 'read')):
            result = _run(monkeypatch, broken, *command)
            assert result.exit_code != 0
            assert message in result.output


def test_setup_refuses_derived_worktrees(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Setup refuses every derived Worktree of both layouts and leaves it unchanged."""
    repository = _committed_single_repository(tmp_path / 'repo')
    worktree = _task_worktree(discover_project(repository))
    (worktree / 'src').mkdir()
    harness = _external_harness(tmp_path / 'harness')
    external_project = discover_project(harness)
    external = _task_worktree(external_project)
    (external / 'src').mkdir()

    for directory in (
        repository / '.graphtraj/.agent-worktrees/dev', worktree, worktree / 'src',
        external_project.integration_worktree, external, external / 'src',
    ):
        with pytest.raises(ValueError, match='derived from a GraphTraj project'):
            tools.preview_or_apply_project_setup({}, cwd=directory)
        result = _run(monkeypatch, directory, 'setup')
        assert result.exit_code != 0
        assert 'derived from a GraphTraj project' in result.output, directory
    assert not (external / '.graphtraj').exists()
    assert not (external_project.integration_worktree / '.graphtraj').exists()


def test_setup_initializes_a_nested_independent_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The setup tool and command set up a fresh repository nested in a project as its own."""
    repository = _committed_single_repository(tmp_path / 'repo')
    _task_worktree(discover_project(repository))
    config = repository / '.graphtraj/config.yml'
    config_before = config.read_bytes()
    worktrees_before = _git(repository, 'worktree', 'list', '--porcelain')

    through_tool = _fresh_repository(repository / 'vendor-project')
    preview = tools.preview_or_apply_project_setup({}, cwd=through_tool)
    assert not preview.failed and preview.document['applied'] is False
    applied = tools.preview_or_apply_project_setup(
        {'apply': True, 'create_dev': True}, cwd=through_tool,
    )
    assert applied.document['applied'] is True

    through_command = _fresh_repository(repository / 'packages/vendor-command')
    result = _run(monkeypatch, through_command, 'setup', input='y\n')
    assert result.exit_code == 0, result.output
    assert 'GraphTraj project setup complete.' in result.output

    for nested in (through_tool, through_command):
        assert (nested / '.graphtraj/config.yml').is_file()
        assert discover_project_root(nested) == nested.resolve()
        assert discover_project(nested).harness_root == nested.resolve()
    # The enclosing project is untouched and still its own.
    assert config.read_bytes() == config_before
    assert _git(repository, 'worktree', 'list', '--porcelain') == worktrees_before
    assert discover_project_root(repository) == repository.resolve()
