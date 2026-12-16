"""Controlled optional dev fast-forward push for task_integrate (MCP, Python and CLI)."""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
import subprocess
import sys

from click.testing import CliRunner
import pytest
import yaml

from conftest import run_process
from graphtraj.configuration.project_configuration import load_project_configuration
from graphtraj.graph.delivery_worldline import read_worldline
from graphtraj.interfaces import gateway, tools
from graphtraj.interfaces.cli import delivery, graphtraj
from graphtraj.teams import task_integration
from test_task_integration import accepted_task  # noqa: F401 - pytest fixture


def _init_bare_remote(worktree: Path, remote_dir: Path, remote_name: str = 'origin') -> str:
    """Create a local bare remote seeded with ``worktree``'s current ``dev`` commit."""
    run_process(['git', 'init', '--bare', str(remote_dir)], cwd=remote_dir.parent).check_returncode()
    run_process(['git', 'remote', 'add', remote_name, str(remote_dir)], cwd=worktree).check_returncode()
    run_process(['git', 'push', remote_name, 'refs/heads/dev:refs/heads/dev'], cwd=worktree).check_returncode()
    return run_process(['git', 'rev-parse', 'HEAD'], cwd=worktree).stdout.strip()


def _create_component_dev_worktree(
    harness_root: Path,
    tmp_path: Path,
    name: str = 'component-dev',
    branch: str = 'dev',
) -> tuple[Path, Path, str]:
    """Create an independent Git repo with a linked worktree under ``<Harness>/.graphtraj/core/worktrees/<name>``."""
    repo = tmp_path / f'{name}-primary'
    repo.mkdir()
    for args in (
        ('init', '-b', 'main'),
        ('config', 'user.name', 'Test Author'),
        ('config', 'user.email', 'test@example.invalid'),
    ):
        run_process(['git', *args], cwd=repo).check_returncode()
    (repo / 'README.md').write_text('component\n', encoding='utf-8')
    run_process(['git', 'add', 'README.md'], cwd=repo).check_returncode()
    run_process(['git', 'commit', '-m', 'Initial commit'], cwd=repo).check_returncode()
    run_process(['git', 'branch', 'dev'], cwd=repo).check_returncode()
    if branch != 'dev':
        run_process(['git', 'branch', branch], cwd=repo).check_returncode()

    worktree = harness_root / '.graphtraj' / 'core' / 'worktrees' / name
    worktree.parent.mkdir(parents=True, exist_ok=True)
    run_process(['git', 'worktree', 'add', str(worktree), branch], cwd=repo).check_returncode()

    bare = tmp_path / f'{name}-origin.git'
    run_process(['git', 'init', '--bare', str(bare)], cwd=tmp_path).check_returncode()
    run_process(['git', 'remote', 'add', 'origin', str(bare)], cwd=worktree).check_returncode()
    run_process(['git', 'push', 'origin', 'refs/heads/dev:refs/heads/dev'], cwd=worktree).check_returncode()

    # Add one new commit on component-dev's branch so pushing advances the bare remote.
    (worktree / 'COMPONENT_CHANGE.txt').write_text('integrated change\n', encoding='utf-8')
    run_process(['git', 'add', 'COMPONENT_CHANGE.txt'], cwd=worktree).check_returncode()
    run_process(['git', 'commit', '-m', 'Component change'], cwd=worktree).check_returncode()
    head = run_process(['git', 'rev-parse', 'HEAD'], cwd=worktree).stdout.strip()
    return worktree, bare, head


def test_task_integrate_schema_and_cli_project_push_options(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MCP schema and CLI project optional push_remote and push_worktree cleanly."""
    schema = tools.TOOLS['task_integrate'].input_schema
    assert 'push_remote' in schema['properties']
    assert 'push_worktree' in schema['properties']
    assert 'push_remote' not in schema['required']
    assert 'push_worktree' not in schema['required']
    assert schema['properties']['push_remote']['type'] == ['string', 'null']
    assert schema['properties']['push_worktree']['type'] == ['string', 'null']

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(delivery, '_budget_notices', nullcontext)
    calls: list[dict] = []

    def handler(arguments: dict) -> tools.ToolResult:
        calls.append(arguments)
        return tools.ToolResult({'status': 'integrated'})

    monkeypatch.setitem(tools.TOOLS, 'task_integrate', replace(tools.TOOLS['task_integrate'], handler=handler))
    result = CliRunner().invoke(graphtraj.main, [
        'task', 'integrate', '--task-id', '83',
        '--push-remote', 'origin',
        '--push-worktree', '.graphtraj/core/worktrees/component-dev',
        '--', 'true',
    ])
    assert result.exit_code == 0, result.output
    assert calls == [{
        'task_id':            '83',
        'validation_command': ['true'],
        'resolve_conflict':   None,
        'confirmed_commit':   None,
        'role':               None,
        'push_remote':        'origin',
        'push_worktree':      '.graphtraj/core/worktrees/component-dev',
    }]


def test_default_task_integrate_does_not_push_even_when_origin_exists(
    accepted_task: tuple[Path, Path, Path, str],
    tmp_path: Path,
) -> None:
    """Omitting push_remote keeps 100% unchanged local-only integration behavior."""
    root, worktrees, _, _ = accepted_task
    dev    = worktrees / 'dev'
    bare   = tmp_path / 'origin.git'
    before = _init_bare_remote(dev, bare)

    result = gateway.handle_request({
        'action':    'execute',
        'feature':   'task_integrate',
        'arguments': {'task_id': '83', 'validation_command': [sys.executable, '-c', 'pass']},
    }, cwd=root)
    assert not result.failed, result.document
    assert result.document['status'] == 'integrated'
    assert 'push' not in result.document
    remote_dev = run_process(['git', 'rev-parse', 'refs/heads/dev'], cwd=bare).stdout.strip()
    assert remote_dev == before


@pytest.mark.parametrize('via', ['mcp', 'cli'])
def test_push_remote_fast_forwards_dev_on_bare_remote_after_integrated(
    installed_commands,
    accepted_task: tuple[Path, Path, Path, str],
    tmp_path: Path,
    via: str,
) -> None:
    """push_remote fast-forwards refs/heads/dev:refs/heads/dev after integrated and reports push.outcome == 'pushed'."""
    root, worktrees, _, _ = accepted_task
    dev  = worktrees / 'dev'
    bare = tmp_path / 'origin.git'
    _init_bare_remote(dev, bare)
    # Create a local tag to confirm it is never pushed.
    run_process(['git', 'tag', 'v0.0.1-unpushed'], cwd=dev).check_returncode()

    if via == 'mcp':
        res = gateway.handle_request({
            'action':    'execute',
            'feature':   'task_integrate',
            'arguments': {
                'task_id':            '83',
                'validation_command': [sys.executable, '-c', 'pass'],
                'push_remote':        'origin',
            },
        }, cwd=root)
        assert not res.failed, res.document
        document = res.document
    else:
        completed = run_process(
            [str(installed_commands.product), 'task', 'integrate', '--task-id', '83',
             '--push-remote', 'origin', '--', sys.executable, '-c', 'pass'],
            cwd=root,
        )
        assert completed.returncode == 0, completed.stdout + completed.stderr
        document = yaml.safe_load(completed.stdout)

    head = run_process(['git', 'rev-parse', 'HEAD'], cwd=dev).stdout.strip()
    assert document['status'] == 'integrated'
    assert document['push'] == {
        'outcome':  'pushed',
        'remote':   'origin',
        'branch':   'dev',
        'worktree': dev.relative_to(root).as_posix(),
        'commit':   head,
    }
    assert run_process(['git', 'rev-parse', 'refs/heads/dev'], cwd=bare).stdout.strip() == head
    assert run_process(['git', 'tag', '-l'], cwd=bare).stdout.strip() == ''
    assert run_process(['git', 'show-ref', '--verify', 'refs/heads/main'], cwd=bare).returncode != 0


@pytest.mark.parametrize('path_form', ['relative', 'absolute'])
def test_push_worktree_pushes_clean_component_dev_worktree_under_core_worktrees(
    accepted_task: tuple[Path, Path, Path, str],
    tmp_path: Path,
    path_form: str,
) -> None:
    """push_worktree accepts a clean dev worktree under <Harness>/.graphtraj/core/worktrees/."""
    root, worktrees, _, _ = accepted_task
    component_wt, component_bare, component_head = _create_component_dev_worktree(root, tmp_path, 'graftling-dev')
    supplied = (
        '.graphtraj/core/worktrees/graftling-dev'
        if path_form == 'relative'
        else str(component_wt)
    )

    res = gateway.handle_request({
        'action':    'execute',
        'feature':   'task_integrate',
        'arguments': {
            'task_id':            '83',
            'validation_command': [sys.executable, '-c', 'pass'],
            'push_remote':        'origin',
            'push_worktree':      supplied,
        },
    }, cwd=root)
    assert not res.failed, res.document
    assert res.document['status'] == 'integrated'
    assert res.document['push'] == {
        'outcome':  'pushed',
        'remote':   'origin',
        'branch':   'dev',
        'worktree': '.graphtraj/core/worktrees/graftling-dev',
        'commit':   component_head,
    }
    assert run_process(['git', 'rev-parse', 'refs/heads/dev'], cwd=component_bare).stdout.strip() == component_head


def test_invalid_or_missing_push_remote_rejected_before_mutation(
    accepted_task: tuple[Path, Path, Path, str],
    tmp_path: Path,
) -> None:
    """Malformed or unconfigured push_remote is rejected before merging or writing Worldline events."""
    root, worktrees, state, _ = accepted_task
    dev       = worktrees / 'dev'
    bare      = tmp_path / 'origin.git'
    before_wt = _init_bare_remote(dev, bare)
    worldline_before = read_worldline(state, root)
    configuration    = load_project_configuration(root)

    for bad_remote in (
        '',
        '-origin',
        '--upload-pack=sh',
        'origin dev',
        'origin\ndev',
        'origin/dev',
        'origin\\dev',
        'https://example.invalid/repo.git',
        'missing-remote',
    ):
        with pytest.raises(ValueError):
            task_integration.integrate_task(
                configuration, '83', (sys.executable, '-c', 'pass'), push_remote=bad_remote,
            )

    assert yaml.safe_load((state / 'tasks/83-integration/task.yml').read_text())['status'] == 'awaiting-integration'
    assert read_worldline(state, root) == worldline_before
    assert run_process(['git', 'rev-parse', 'HEAD'], cwd=dev).stdout.strip() == before_wt
    assert run_process(['git', 'rev-parse', 'refs/heads/dev'], cwd=bare).stdout.strip() == before_wt


def test_push_worktree_without_push_remote_rejected_as_invalid_input(
    accepted_task: tuple[Path, Path, Path, str],
    tmp_path: Path,
) -> None:
    """Supplying push_worktree without push_remote is rejected before any mutation."""
    root, _, state, _ = accepted_task
    _create_component_dev_worktree(root, tmp_path, 'graftling-dev')
    worldline_before = read_worldline(state, root)

    res = gateway.handle_request({
        'action':    'execute',
        'feature':   'task_integrate',
        'arguments': {
            'task_id':            '83',
            'validation_command': [sys.executable, '-c', 'pass'],
            'push_worktree':      '.graphtraj/core/worktrees/graftling-dev',
        },
    }, cwd=root)
    assert res.failed is True
    assert res.document['error']['code'] == 'invalid-input'
    assert read_worldline(state, root) == worldline_before
    assert yaml.safe_load((state / 'tasks/83-integration/task.yml').read_text())['status'] == 'awaiting-integration'


def test_invalid_push_worktree_rejected_before_mutation(
    accepted_task: tuple[Path, Path, Path, str],
    tmp_path: Path,
) -> None:
    """push_worktree outside core/worktrees, on non-dev, dirty, with MERGE_HEAD or non-worktree is refused."""
    root, _, state, _ = accepted_task
    core_wt_dir = root / '.graphtraj' / 'core' / 'worktrees'
    core_wt_dir.mkdir(parents=True, exist_ok=True)
    worldline_before = read_worldline(state, root)
    configuration    = load_project_configuration(root)

    outside = tmp_path / 'outside-dev'
    outside.mkdir()
    symlink_target = tmp_path / 'symlink-target'
    symlink_target.mkdir()
    escape_link = core_wt_dir / 'escape-link'
    escape_link.symlink_to(symlink_target)
    plain = core_wt_dir / 'not-a-git-worktree'
    plain.mkdir()
    nested_wt, _, _ = _create_component_dev_worktree(root, tmp_path, 'comp-nested')
    nested = nested_wt / 'subdir'
    nested.mkdir()
    feature_wt, _, _ = _create_component_dev_worktree(root, tmp_path, 'comp-feature', branch='feature')
    dirty_wt, _, _   = _create_component_dev_worktree(root, tmp_path, 'comp-dirty')
    (dirty_wt / 'UNTRACKED.txt').write_text('dirty\n', encoding='utf-8')
    merge_wt, _, _   = _create_component_dev_worktree(root, tmp_path, 'comp-merge')
    merge_head = merge_wt / run_process(['git', 'rev-parse', '--git-path', 'MERGE_HEAD'], cwd=merge_wt).stdout.strip()
    merge_head.write_text('0' * 40 + '\n', encoding='utf-8')

    for target in (
        str(outside),
        str(core_wt_dir),
        str(escape_link),
        str(plain),
        str(nested),
        str(feature_wt),
        str(dirty_wt),
        str(merge_wt),
    ):
        with pytest.raises(ValueError):
            task_integration.integrate_task(
                configuration,
                '83',
                (sys.executable, '-c', 'pass'),
                push_remote='origin',
                push_worktree=target,
            )

    assert read_worldline(state, root) == worldline_before
    assert yaml.safe_load((state / 'tasks/83-integration/task.yml').read_text())['status'] == 'awaiting-integration'


@pytest.mark.parametrize('failure', ['merge-conflict', 'validation-failed'])
def test_push_never_runs_when_merge_or_validation_fails(
    accepted_task: tuple[Path, Path, Path, str],
    tmp_path: Path,
    failure: str,
) -> None:
    """Merge conflict or validation failure never triggers git push."""
    root, worktrees, _, _ = accepted_task
    dev  = worktrees / 'dev'
    bare = tmp_path / 'origin.git'
    if failure == 'merge-conflict':
        (dev / 'TEAM_ROUND_DELIVERED.txt').write_text('conflicting dev work\n', encoding='utf-8')
        run_process(['git', 'add', 'TEAM_ROUND_DELIVERED.txt'], cwd=dev).check_returncode()
        run_process(['git', 'commit', '-m', 'Conflict on dev'], cwd=dev).check_returncode()
    before_remote = _init_bare_remote(dev, bare)

    cmd = [sys.executable, '-c', 'raise SystemExit(1)' if failure == 'validation-failed' else 'pass']
    res = gateway.handle_request({
        'action':    'execute',
        'feature':   'task_integrate',
        'arguments': {'task_id': '83', 'validation_command': cmd, 'push_remote': 'origin'},
    }, cwd=root)
    assert res.failed is True
    assert res.document['status'] == 'integrating'
    assert 'push' not in res.document
    assert run_process(['git', 'rev-parse', 'refs/heads/dev'], cwd=bare).stdout.strip() == before_remote


def test_non_fast_forward_push_failure_preserves_integrated_state_and_reports_failed_push(
    installed_commands,
    accepted_task: tuple[Path, Path, Path, str],
    tmp_path: Path,
) -> None:
    """When git push fails (non-fast-forward), local integration stays integrated and push.outcome == 'failed'."""
    root, worktrees, state, _ = accepted_task
    dev  = worktrees / 'dev'
    bare = tmp_path / 'origin.git'
    _init_bare_remote(dev, bare)

    # Advance bare remote's dev from a separate clone so our local dev push is non-fast-forward.
    other = tmp_path / 'other-clone'
    run_process(['git', 'clone', str(bare), str(other)], cwd=tmp_path).check_returncode()
    for args in (
        ('checkout', 'dev'),
        ('config', 'user.name', 'Other Author'),
        ('config', 'user.email', 'other@example.invalid'),
    ):
        run_process(['git', *args], cwd=other).check_returncode()
    (other / 'REMOTE_ONLY.txt').write_text('diverged remote commit\n', encoding='utf-8')
    run_process(['git', 'add', 'REMOTE_ONLY.txt'], cwd=other).check_returncode()
    run_process(['git', 'commit', '-m', 'Remote diverged commit'], cwd=other).check_returncode()
    run_process(['git', 'push', 'origin', 'refs/heads/dev:refs/heads/dev'], cwd=other).check_returncode()
    remote_head_before = run_process(['git', 'rev-parse', 'refs/heads/dev'], cwd=bare).stdout.strip()

    completed = run_process(
        [str(installed_commands.product), 'task', 'integrate', '--task-id', '83',
         '--push-remote', 'origin', '--', sys.executable, '-c', 'pass'],
        cwd=root,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    document = yaml.safe_load(completed.stdout)
    local_head = run_process(['git', 'rev-parse', 'HEAD'], cwd=dev).stdout.strip()

    assert document['status'] == 'integrated'
    assert set(document['unlocked_task_ids']) == {'84', '85'}
    assert document['push']['outcome'] == 'failed'
    assert document['push']['remote'] == 'origin'
    assert document['push']['branch'] == 'dev'
    assert document['push']['worktree'] == dev.relative_to(root).as_posix()
    assert document['push']['commit'] == local_head
    assert document['push']['error']

    # Local Task state and Worldline retain integrated status; remote was NOT force-pushed.
    assert yaml.safe_load((state / 'tasks/83-integration/task.yml').read_text())['status'] == 'integrated'
    events = read_worldline(state, root)
    assert any(event['event'] == 'task-integrated' and event.get('task_id') == '83' for event in events)
    assert run_process(['git', 'rev-parse', 'refs/heads/dev'], cwd=bare).stdout.strip() == remote_head_before


def test_push_timeout_preserves_integrated_state_and_reports_failed_push(
    accepted_task: tuple[Path, Path, Path, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A subprocess.TimeoutExpired during git push never rolls back local task-integrated state."""
    root, worktrees, state, _ = accepted_task
    dev  = worktrees / 'dev'
    bare = tmp_path / 'origin.git'
    _init_bare_remote(dev, bare)

    real_run = task_integration.subprocess.run

    def timeout_on_push(command, *args, **kwargs):
        if tuple(command[:2]) == ('git', 'push'):
            raise subprocess.TimeoutExpired(command, 120)
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(task_integration.subprocess, 'run', timeout_on_push)
    res = gateway.handle_request({
        'action':    'execute',
        'feature':   'task_integrate',
        'arguments': {
            'task_id':            '83',
            'validation_command': [sys.executable, '-c', 'pass'],
            'push_remote':        'origin',
        },
    }, cwd=root)
    assert not res.failed, res.document
    assert res.document['status'] == 'integrated'
    assert res.document['push']['outcome'] == 'failed'
    assert 'timed out' in res.document['push']['error'].lower()
    assert yaml.safe_load((state / 'tasks/83-integration/task.yml').read_text())['status'] == 'integrated'
