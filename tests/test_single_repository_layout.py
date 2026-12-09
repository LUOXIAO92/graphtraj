"""Single-repository projects: root discovery, document ownership and correction rounds."""

from __future__ import annotations

import json
import os
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

import test_task_graph
from graphtraj.configuration.project_configuration import default_configuration_content
from graphtraj.configuration.project_roles import default_roles_content
from graphtraj.execution.runner_status import runtime_caller
from graphtraj.graph.task_graph import UnknownTask
from graphtraj.interfaces import tools
from graphtraj.workspace.project_files import GRAPHTRAJ_IGNORE, PREVIOUS_GRAPHTRAJ_IGNORE
from graphtraj.workspace.project_initialization import plan_project_setup
from graphtraj.workspace.runner_project import discover_project, discover_project_root


def _git(directory: Path, *arguments: str) -> str:
    """Run one Git command in ``directory`` and return its stripped output."""
    return subprocess.run(['git', *arguments], cwd=directory, check=True,
                          capture_output=True, text=True).stdout.strip()


def _committed_single_repository(
    root: Path, ignore: str = GRAPHTRAJ_IGNORE, *, tracked_docs: bool = False,
) -> Path:
    """Create a repository that commits its default configuration, then set it up."""
    root.mkdir()
    _git(root, 'init', '--initial-branch=main')
    _git(root, 'config', 'user.email', 'test@example.com')
    _git(root, 'config', 'user.name', 'Test')
    (root / 'README.md').write_text('# Project\n')
    if tracked_docs:
        (root / 'docs').mkdir()
        (root / 'docs/guide.md').write_text('Guide\n')
    data = root / '.graphtraj'
    data.mkdir()
    (data / 'config.yml').write_text(default_configuration_content(root, root))
    (data / 'roles.yml').write_text(default_roles_content())
    (data / '.gitignore').write_text(ignore)
    _git(root, 'add', '.')
    _git(root, 'commit', '-m', 'Commit GraphTraj configuration')
    plan_project_setup(root, root).apply()
    return root


def _task_worktree(project: Any) -> Path:
    """Provision one Task Worktree as a Team launch does."""
    from graphtraj.teams.team_round import prepare_task_worktree

    return prepare_task_worktree(project, SimpleNamespace(task_id='1', task_name='demo'))


def test_derived_worktrees_resolve_to_the_single_repository(tmp_path: Path) -> None:
    """A Task Worktree checks out the configuration but resolves to its repository."""
    repository = _committed_single_repository(tmp_path / 'repo', tracked_docs=True)
    project = discover_project(repository)
    worktree = _task_worktree(project)
    integration = repository / '.graphtraj/.agent-worktrees/dev'

    assert (worktree / '.graphtraj/config.yml').is_file()
    (worktree / 'src').mkdir()
    for directory in (repository, integration, worktree, worktree / 'src'):
        assert discover_project_root(directory) == repository.resolve()

    # An independent project nested in another project's directory stays its own.
    nested = _committed_single_repository(repository / 'vendor-project')
    assert discover_project_root(nested) == nested.resolve()


def test_unknown_task_message_is_not_quoted() -> None:
    """The refusal reads as its message, as other refused Task states do."""
    assert str(UnknownTask('Task 2 is not registered')) == 'Task 2 is not registered'


def test_repository_docs_belong_to_the_worker(tmp_path: Path) -> None:
    """Setup keeps documents in .graphtraj/docs and leaves the repository's docs/ alone."""
    repository = _committed_single_repository(tmp_path / 'repo', ignore=PREVIOUS_GRAPHTRAJ_IGNORE)
    project = discover_project(repository)
    worktree = _task_worktree(project)

    # The earlier standard ignore file is updated rather than refused.
    assert (repository / '.graphtraj/.gitignore').read_text() == GRAPHTRAJ_IGNORE
    assert project.documents_directory == (repository / '.graphtraj/docs').resolve()
    assert project.documents_directory.is_dir()
    for checkout in (repository / '.graphtraj/.agent-worktrees/dev', worktree):
        assert not os.path.lexists(checkout / 'docs')
        exclude = Path(_git(checkout, 'rev-parse', '--absolute-git-dir')) / 'graphtraj-document-exclude'
        assert '/docs' not in (exclude.read_text().splitlines() if exclude.exists() else [])

    # A Worker creates and commits the repository's own docs/.
    (worktree / 'docs').mkdir()
    (worktree / 'docs/guide.md').write_text('Guide\n')
    assert _git(worktree, 'status', '--porcelain') == '?? docs/'
    # Main's documents under .graphtraj/docs are visible to Git, not private records.
    (repository / '.graphtraj/docs/spec.md').write_text('Spec\n')
    assert '.graphtraj/docs/' in _git(repository, 'status', '--porcelain', '--untracked-files=normal')


def _codex_workspace_roots(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, harness: Path,
                           worktree: Path) -> dict[str, str]:
    """Return the native workspace roots of one Codex Engineer launch."""
    from graphtraj.runtimes.codex.codex_adapter import preflight_runtime_context
    from test_harness_root_runtime import _engineer_role, _runtime_executable

    home = tmp_path / 'runtime-user'
    home.mkdir(exist_ok=True)
    monkeypatch.setenv('HOME', str(home))
    for directory in (tmp_path / 'evidence', tmp_path / 'git-common'):
        directory.mkdir(exist_ok=True)
    context = preflight_runtime_context(
        runtime_store=harness / '.codex', executable=_runtime_executable(tmp_path),
        worktree=worktree, evidence=tmp_path / 'evidence',
        git_common_directory=tmp_path / 'git-common',
        role=_engineer_role(), requested_skills=(),
    ).finalize()
    arguments = context.launch_document()['adapter_request']['arguments']
    settings = {}
    for index, argument in enumerate(arguments[:-1]):
        if argument == '-c':
            settings.update(tomllib.loads(arguments[index + 1]))
    return settings['permissions'][settings['default_permissions']]['filesystem'][':workspace_roots']


def test_codex_protects_only_the_configured_documents(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """Codex keeps .graphtraj/docs read-only and lets a Worker write docs/."""
    repository = _committed_single_repository(tmp_path / 'repo')
    worktree = _task_worktree(discover_project(repository))

    roots = _codex_workspace_roots(monkeypatch, tmp_path, repository, worktree)

    assert roots['.'] == 'write'
    assert roots['.graphtraj/docs'] == 'read'
    assert 'docs' not in roots

    # An older project that keeps paths.docs: docs still protects that view.
    config = repository / '.graphtraj/config.yml'
    document = yaml.safe_load(config.read_text())
    document['paths']['docs'] = 'docs'
    config.write_text(yaml.safe_dump(document))
    assert _codex_workspace_roots(monkeypatch, tmp_path, repository, worktree)['docs'] == 'read'


def test_pi_protects_only_the_configured_documents(tmp_path: Path) -> None:
    """Pi denies writes to .graphtraj/docs and its link, never to the repository's docs/."""
    from graphtraj.runtimes.pi.pi_adapter import member_policy

    root = tmp_path / 'repo'
    (root / '.graphtraj').mkdir(parents=True)
    config = root / '.graphtraj/config.yml'
    config.write_text(default_configuration_content(root, root))
    worktree = root / '.graphtraj/.agent-worktrees/1-demo'
    for directory in (root / '.graphtraj/docs', worktree / 'docs', worktree / '.graphtraj/docs'):
        directory.mkdir(parents=True)
    request = {
        'harness_root': str(root), 'worktree_path': str(worktree),
        'docs_directory': str(root / '.graphtraj/docs'), 'resources': [], 'reports': [],
        'state_directory': str(root / '.graphtraj/state'),
    }

    denied = member_policy(request)['deny_write']

    assert str((worktree / '.graphtraj/docs').resolve()) in denied
    assert str((worktree / 'docs').resolve()) not in denied

    # Documents at <harness>/docs keep the Worktree's docs view read-only.
    document = yaml.safe_load(config.read_text())
    document['paths']['docs'] = 'docs'
    config.write_text(yaml.safe_dump(document))
    (root / 'docs').mkdir()
    denied = member_policy({**request, 'docs_directory': str(root / 'docs')})['deny_write']
    assert str((worktree / 'docs').resolve()) in denied


def _usage(tmp_path: Path) -> dict:
    """Return Task 148's retained execution budget usage."""
    return yaml.safe_load(next((tmp_path / 'state/tasks').glob('148-*/execution-budget.yml')).read_text())


@pytest.mark.parametrize('parent', ['research@x3', None])
def test_rejections_count_correction_rounds_and_notify_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, parent: str | None,
) -> None:
    """Each newly recorded rejection counts once; exceeding the limit notifies the parent once.

    ``research@x3`` stands for a Team Leader parent; None is a Worker that Main
    dispatched directly, whose notices reach Main's caller channel.
    """
    from graphtraj.execution import runner_control
    from graphtraj.execution.execution_budget import budget_notice_output
    from test_result_submission import result_project

    monkeypatch.setattr(test_task_graph, 'FIXTURE_BUDGET', test_task_graph.FIXTURE_BUDGET.replace(
        'correction_rounds: 99', 'correction_rounds: 1'))
    runner, _, commit = result_project(tmp_path)
    mapping = runner / 'sessions/research@x1/mapping.yml'
    mapping.write_text(yaml.safe_dump({**yaml.safe_load(mapping.read_text()), 'parent': parent}))
    received = []

    def notify(directory: Path, message: str, identity: dict, **_: object) -> dict:
        """Stand in for the parent's transport and keep the budget notices it receives."""
        if identity.get('type') == 'execution-budget-exceeded':
            received.append((directory.name, message, identity))
        return {'delivery': 'received'}

    monkeypatch.setattr(runner_control, 'notify_direct_parent', notify)
    decider = parent
    worktree = tmp_path / 'worktrees/research'
    read, write = os.pipe()

    def submit_and_reject(candidate: str, text: str) -> dict:
        with runtime_caller(runner, 'research@x1'):
            submission = tools.submit_result({
                'commit': candidate, 'result_refs': ['result.md'],
                'evidence_refs': ['result.md'], 'completion': text,
            }, cwd=tmp_path).document
        decision = {'submission_id': submission['event_id'], 'commit': candidate,
                    'decision': 'rejected', 'reason': 'Needs ' + text,
                    'evidence_refs': submission['evidence_refs']}
        with runtime_caller(runner, decider), budget_notice_output(write):
            tools.decide_result(decision, cwd=tmp_path)
            # A retry after a lost receipt returns the recorded decision only.
            tools.decide_result(decision, cwd=tmp_path)
        return submission

    try:
        submit_and_reject(commit, 'a first conclusion')
        assert _usage(tmp_path)['corrections'] == 1
        assert not received and not _usage(tmp_path)['parent_notices']

        (worktree / 'result.md').write_text('Corrected result\n')
        _git(worktree, 'commit', '-am', 'Correct the result')
        submit_and_reject(_git(worktree, 'rev-parse', 'HEAD'), 'a second conclusion')
    finally:
        os.close(write)
    with os.fdopen(read) as stream:
        emitted = [json.loads(line) for line in stream.read().splitlines()]

    usage = _usage(tmp_path)
    assert usage['corrections'] == 2
    notices = [notice for notice in usage['parent_notices'] if notice['key'].startswith('correction_rounds:')]
    assert [notice['key'] for notice in notices] == ['correction_rounds:1']
    assert notices[0]['observer'] == 'research@x1'
    assert notices[0]['event']['responsible_role'] == 'researcher'
    if parent is None:
        assert not received
        assert [event['threshold'] for event in emitted] == [{'kind': 'correction_rounds', 'limit': 1}]
        assert notices[0]['channel_written']
    else:
        assert [(name, identity['key']) for name, _, identity in received] == [
            ('research@x1', 'correction_rounds:1')]
        assert 'correction_rounds' in received[0][1]
        assert notices[0]['delivered'] and not emitted
