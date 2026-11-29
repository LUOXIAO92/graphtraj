"""Public launch and cleanup around Git provisioning before Session registration."""

from __future__ import annotations

from conftest import runner_operation
import shutil
import sys
import time
from pathlib import Path

import pytest
import yaml

from conftest import FakeCodex, InstalledCommands, run_process, wait_for_file
from runner_fixtures import configure_harness
from test_task_recovery import installed_commands
from test_task_graph import _change_status, _register, _task


def _prepare(
    commands: InstalledCommands,
    repository: Path,
    runtime: FakeCodex,
    tmp_path: Path,
) -> tuple[Path, Path, Path, dict[str, str]]:
    """Set up and register an isolated ready Task through public commands."""
    root, worktrees, _, env = configure_harness(commands, repository, runtime, tmp_path)
    roles = root / '.graphtraj/roles.yml'
    document = yaml.safe_load(roles.read_text())
    document['role_tree'] = {'coding-team.engineer': {}}
    roles.write_text(yaml.safe_dump(document))
    _register(commands, root, _task('268', 'failed-start'))
    _change_status(commands, root, '268', 'ready')
    batch = root / 'swarm.yml'
    batch.write_text(yaml.safe_dump({'tasks': [{
        'task_id': '268', 'role': 'coding-team.engineer',
    }]}))
    return root, worktrees / '268-failed-start', batch, env


def _launch(commands: InstalledCommands, root: Path, batch: Path, env: dict[str, str]):
    """Run the unchanged swarm input and expose its native response as evidence."""
    result = run_process([str(commands.runner), '--swarm-input', str(batch)],
                         cwd=root, env=env, timeout=30)
    print(result.stdout, result.stderr)
    return result


def _cleanup(commands: InstalledCommands, root: Path, env: dict[str, str]):
    """Request native cleanup without introducing an alias or changing state."""
    result = run_process([str(commands.runner), 'cleanup', '--task-id', '268'],
                         cwd=root, env=env, timeout=30)
    print(result.stdout, result.stderr)
    return result


def test_unrelated_absent_worktree_does_not_block_launch(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """Real prunable metadata stays untouched while the canonical launch succeeds."""
    root, worktree, batch, env = _prepare(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    absent = worktree.parent / '000-absent'
    foreign = worktree.parent / '001-foreign'
    for path in (absent, foreign):
        run_process(['git', 'worktree', 'add', '-b', path.name, str(path)],
                    cwd=temporary_git_repository).check_returncode()
    shutil.rmtree(absent)
    (foreign / 'unfinished.txt').write_text('Keep this foreign work.\n')
    before = run_process(['git', 'worktree', 'list', '--porcelain'],
                         cwd=temporary_git_repository).stdout
    assert 'prunable' in before
    launched = _launch(installed_commands, root, batch, env)
    assert launched.returncode == 0, launched.stdout + launched.stderr
    alias = yaml.safe_load(launched.stdout)['tasks'][0]['alias']
    wait_for_file(root / '.graphtraj/runner/sessions' / alias / 'execution.yml')
    after = run_process(['git', 'worktree', 'list', '--porcelain'],
                        cwd=temporary_git_repository).stdout
    assert str(absent) in after and 'prunable' in after
    assert (foreign / 'unfinished.txt').read_text() == 'Keep this foreign work.\n'


@pytest.mark.parametrize('recovery', ['retry', 'cleanup', 'dirty'])
def test_pre_registration_git_failure_retains_native_recovery(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
    recovery: str,
) -> None:
    """A Git failure after add retains ownership, safe diagnostics and original Batch."""
    root, worktree, batch, env = _prepare(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    real_git = shutil.which('git')
    wrapper = fake_codex.executable.with_name('git')
    marker = tmp_path / 'git-failed-once'
    wrapper.write_text(
        '#!' + sys.executable + '\nimport os, sys\nfrom pathlib import Path\n'
        + f'marker = Path({str(marker)!r})\n'
        + f'if Path.cwd() == Path({str(worktree)!r}) and '
          "sys.argv[1:] == ['rev-parse', '--git-common-dir'] and not marker.exists():\n"
          "    marker.touch()\n"
          "    print('https://operator:secret-token@example.invalid authorization=secret-token', file=sys.stderr)\n"
          "    raise SystemExit(73)\n"
        + f'os.execv({real_git!r}, [{real_git!r}, *sys.argv[1:]])\n'
    )
    wrapper.chmod(0o755)
    failed = _launch(installed_commands, root, batch, env)
    assert failed.returncode == 1
    response = yaml.safe_load(failed.stdout)
    assert 'rev-parse' in response['tasks'][0]['error']['message']
    assert '73' in response['tasks'][0]['error']['message']
    assert 'secret-token' not in failed.stdout + failed.stderr
    retained = Path(response['retained_batch_file'])
    original = retained.read_bytes()
    input_before = batch.read_bytes()
    assert yaml.safe_load(original)['tasks'][0]['task_id'] == '268'
    sessions = root / '.graphtraj/runner/sessions'
    assert not sessions.exists() or not list(sessions.iterdir())
    task = root / '.graphtraj/state/tasks/268-failed-start/task.yml'
    before = task.read_bytes()
    state = yaml.safe_load(before)
    assert state['active_team_ordinal'] is None

    if recovery == 'dirty':
        (worktree / 'unfinished.txt').write_text('Keep my changes.\n')
        rejected = _cleanup(installed_commands, root, env)
        assert rejected.returncode == 1
        assert yaml.safe_load(rejected.stdout)['cleanup_status'] == 'refused'
        retried = _launch(installed_commands, root, batch, env)
        assert retried.returncode == 1
        assert yaml.safe_load(retried.stdout)['tasks'][0]['error']['code'] == 'worktree-conflict'
        assert (worktree / 'unfinished.txt').read_text() == 'Keep my changes.\n'
    else:
        env.update(FAKE_CODEX_LIFECYCLE_ACTION='complete-team-round',
                   GRAPHTRAJ_AGENT_RUNNER=str(installed_commands.runner))
        retried = _launch(installed_commands, root, batch, env)
        assert retried.returncode == 0, retried.stdout + retried.stderr
        alias = yaml.safe_load(retried.stdout)['tasks'][0]['alias']
        wait_for_file(sessions / alias / 'execution.yml')
        if recovery == 'cleanup':
            reported = run_process([str(installed_commands.runner), 'reports', alias],
                                   cwd=root, env=env)
            submission = yaml.safe_load(reported.stdout)['submissions'][-1]
            accepted = run_process([
                str(installed_commands.runner), 'decide-result',
                '--submission-id', submission['event_id'], '--commit', submission['candidate'],
                '--decision', 'accepted', '--reason', 'Fixture completed after native retry',
                '--evidence-ref', submission['evidence_refs'][0],
            ], cwd=root, env=env)
            assert accepted.returncode == 0, accepted.stdout + accepted.stderr
            integrated = run_process([
                str(installed_commands.product), 'task', 'integrate', '--task-id', '268',
                '--', sys.executable, '-c', 'pass',
            ], cwd=root, env=env, timeout=30)
            assert integrated.returncode == 0, integrated.stdout + integrated.stderr
            cleaned = _cleanup(installed_commands, root, env)
            assert cleaned.returncode == 0, cleaned.stdout + cleaned.stderr
            assert yaml.safe_load(cleaned.stdout)['cleanup_status'] == 'cleaned'
            assert not worktree.exists()
    assert retained.read_bytes() == original
    assert batch.read_bytes() == input_before


def test_foreign_canonical_worktree_is_not_retried_or_cleaned(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """A matching branch/path alone cannot establish failed-launch ownership."""
    root, worktree, batch, env = _prepare(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    run_process(['git', 'worktree', 'add', '-b', 'agent/268-failed-start', str(worktree)],
                cwd=temporary_git_repository).check_returncode()
    failed = _launch(installed_commands, root, batch, env)
    assert failed.returncode == 1
    assert yaml.safe_load(failed.stdout)['tasks'][0]['error']['code'] == 'worktree-conflict'
    refused = _cleanup(installed_commands, root, env)
    assert yaml.safe_load(refused.stdout)['error']['code'] == 'cleanup-ownership-mismatch'
    assert worktree.is_dir()


@pytest.mark.parametrize('transport', ['cli', 'tool'])
def test_cleaned_task_reopens_with_fresh_member_and_preserved_history(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
    transport: str,
) -> None:
    """Public cleanup/revise/swarm restores resources without reviving an identity."""
    import json
    import subprocess

    root, worktree, batch, env = _prepare(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    env.update(FAKE_CODEX_LIFECYCLE_ACTION='complete-team-round',
               GRAPHTRAJ_AGENT_RUNNER=str(installed_commands.runner))
    launched = _launch(installed_commands, root, batch, env)
    assert launched.returncode == 0, launched.stdout + launched.stderr
    old_alias = yaml.safe_load(launched.stdout)['tasks'][0]['alias']
    sessions = root / '.graphtraj/runner/sessions'
    wait_for_file(sessions / old_alias / 'execution.yml')
    reports = run_process([str(installed_commands.runner), 'reports', old_alias], cwd=root, env=env)
    submission = yaml.safe_load(reports.stdout)['submissions'][-1]
    accepted = run_process([
        str(installed_commands.runner), 'decide-result', '--submission-id', submission['event_id'],
        '--commit', submission['candidate'], '--decision', 'accepted', '--reason', 'Fixture delivered',
        '--evidence-ref', submission['evidence_refs'][0],
    ], cwd=root, env=env)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    integrated = run_process([
        str(installed_commands.product), 'task', 'integrate', '--task-id', '268',
        '--', sys.executable, '-c', 'pass',
    ], cwd=root, env=env, timeout=30)
    assert integrated.returncode == 0, integrated.stdout + integrated.stderr
    cleaned = _cleanup(installed_commands, root, env)
    assert cleaned.returncode == 0, cleaned.stdout + cleaned.stderr
    assert not worktree.exists()
    evidence = root / '.graphtraj/state/tasks/268-failed-start'
    retained = {path: path.read_bytes() for path in (evidence / 'teams/1').rglob('*') if path.is_file()}
    original_batch = batch.read_bytes()
    graph = run_process([str(installed_commands.product), 'task', 'graph', '--view', 'full'], cwd=root, env=env)
    previous = yaml.safe_load(graph.stdout)['tasks'][0]
    definition = {**_task('268', 'failed-start'), 'schema_version': 2, 'parent_id': None,
                  'disposition': 'active', 'replaced_by': [], 'retirement_reason': None,
                  'current_definition': previous['current_definition']}
    revision = root / 'reopen.yml'
    revision.write_text(yaml.safe_dump({
        'product_preserving': True, 'caused_by_event_ids': [], 'evidence_refs': ['swarm.yml'],
        'tasks': [definition], 'reopen_task_ids': ['268'],
    }))
    revised = run_process([str(installed_commands.product), 'task', 'revise',
                           '--revision-file', str(revision)], cwd=root, env=env)
    assert revised.returncode == 0, revised.stdout + revised.stderr
    env.update(FAKE_CODEX_LIFECYCLE_ACTION='deliver-document',
               FAKE_CODEX_RESULT_FILE='CORRECTION.txt')
    # Each real thread/start returns a fresh native identity. The existing peer
    # uses an Agent-derived ID by default, so select another for this lifecycle.
    fake_codex.executable.write_text(
        fake_codex.executable.read_text().replace(
            "os.environ.get('GRAPHTRAJ_PARENT_ALIAS', 'fake-thread')", "'reopened-thread'",
        ),
    )

    # A foreign leftover must fail before allocating any apparent member, even
    # on repeated requests. Removing only this fixture directory permits retry.
    worktree.mkdir()
    for _ in range(2):
        failed = _launch(installed_commands, root, batch, env)
        assert failed.returncode == 1
        assert yaml.safe_load(failed.stdout)['tasks'][0]['error']['code'] == 'worktree-conflict'
        # Only the completed member remains, as a standby Agent.
        assert list(sessions.iterdir()) == [sessions / old_alias]
    worktree.rmdir()
    if transport == 'cli':
        retried = _launch(installed_commands, root, batch, env)
        assert retried.returncode == 0, retried.stdout + retried.stderr
        result = yaml.safe_load(retried.stdout)
    else:
        retried = subprocess.run(
            [str(installed_commands.product.with_name('graphtraj-tool'))],
            input=json.dumps({'action': 'execute', 'feature': 'swarm',
                              'arguments': yaml.safe_load(original_batch)}) + '\n',
            cwd=root, env=env, text=True, capture_output=True, timeout=30,
        )
        assert retried.returncode == 0, retried.stdout + retried.stderr
        response = json.loads(retried.stdout)
        assert not response.get('failed', False), response
        result = response['result']
    member = result['tasks'][0]
    assert member['launch_status'] == 'launched', result
    assert member['alias'] != old_alias
    assert member['session'] != yaml.safe_load(launched.stdout)['tasks'][0]['session']
    wait_for_file(sessions / member['alias'] / 'execution.yml')
    assert Path(member['worktree_path']) == worktree and (worktree / '.git').is_file()
    mapping = yaml.safe_load((sessions / member['alias'] / 'mapping.yml').read_text())
    assert mapping['parent'] is None and mapping['team_generation'] == 1
    team = yaml.safe_load((evidence / 'teams/1/team.yml').read_text())
    # The completed member keeps its seat as a standby Agent; the fresh one joins.
    assert team['members']['engineer']['session_ref'] == old_alias
    assert team['members'][member['alias']]['session_ref'] == member['alias']
    reports = run_process([str(installed_commands.runner), 'reports', member['alias']], cwd=root, env=env)
    correction = yaml.safe_load(reports.stdout)['submissions'][-1]
    assert correction['round'] == 2 and correction['candidate'] != submission['candidate']
    assert team['current_round'] == 2
    assert (sessions / old_alias / 'mapping.yml').is_file()
    assert batch.read_bytes() == original_batch
    for path, content in retained.items():
        if path.name != 'team.yml':
            assert path.read_bytes() == content, path


@pytest.mark.parametrize('other_executing', [False, True])
def test_cleaned_task_member_answers_a_follow_up_in_its_native_session(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
    other_executing: bool,
) -> None:
    """A standby member of a cleaned Task resumes its same native Session.

    The continuation-only cwd stays while another member's execution on the
    same path has not ended; the last continuation removes it.
    """
    import json

    root, worktree, batch, env = _prepare(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    env.update(FAKE_CODEX_LIFECYCLE_ACTION='complete-team-round',
               GRAPHTRAJ_AGENT_RUNNER=str(installed_commands.runner))
    launched = _launch(installed_commands, root, batch, env)
    assert launched.returncode == 0, launched.stdout + launched.stderr
    alias = yaml.safe_load(launched.stdout)['tasks'][0]['alias']
    sessions = root / '.graphtraj/runner/sessions'
    wait_for_file(sessions / alias / 'execution.yml')
    reports = run_process([str(installed_commands.runner), 'reports', alias], cwd=root, env=env)
    submission = yaml.safe_load(reports.stdout)['submissions'][-1]
    accepted = run_process([
        str(installed_commands.runner), 'decide-result', '--submission-id', submission['event_id'],
        '--commit', submission['candidate'], '--decision', 'accepted', '--reason', 'Fixture delivered',
        '--evidence-ref', submission['evidence_refs'][0],
    ], cwd=root, env=env)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    integrated = run_process([
        str(installed_commands.product), 'task', 'integrate', '--task-id', '268',
        '--', sys.executable, '-c', 'pass',
    ], cwd=root, env=env, timeout=30)
    assert integrated.returncode == 0, integrated.stdout + integrated.stderr
    assert _cleanup(installed_commands, root, env).returncode == 0
    assert not worktree.exists()
    session = yaml.safe_load((sessions / alias / 'mapping.yml').read_text())['session']
    execution = sessions / alias / 'execution.yml'
    graph_before = run_process([str(installed_commands.product), 'task', 'graph'], cwd=root, env=env).stdout

    other = sessions / (alias + '_concurrent')
    if other_executing:
        # Another member of the same Task whose follow-up has not ended yet.
        other.mkdir()
        mapping = yaml.safe_load((sessions / alias / 'mapping.yml').read_text())
        (other / 'mapping.yml').write_text(yaml.safe_dump({**mapping, 'alias': other.name}))
        (other / 'launch.yml').write_text('operation: launch\n')

    env.pop('FAKE_CODEX_LIFECYCLE_ACTION')
    worldline = run_process([str(installed_commands.product), 'worldline', 'read'], cwd=root, env=env)
    cause = json.loads(worldline.stdout.splitlines()[-1])['event_id']
    sent = run_process(runner_operation(
        installed_commands,
        'send',
        alias,
        '--instruction',
        'What did you deliver?',
        '--caused-by-event-id',
        cause,
    ), cwd=root, env=env, timeout=30)

    assert sent.returncode == 0, sent.stdout + sent.stderr
    assert yaml.safe_load(sent.stdout)['session'] == session
    if other_executing:
        deadline = time.monotonic() + 15
        while yaml.safe_load(execution.read_text() if execution.is_file() else '{}').get(
                'execution_id') != yaml.safe_load(sent.stdout)['execution_id'] and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(1)
        assert worktree.is_dir() and not any(worktree.iterdir())
        # Once the other execution has ended, the next continuation to end removes it.
        (other / 'execution.yml').write_text('outcome: completed\n')
        sent = run_process(runner_operation(
            installed_commands,
            'send',
            alias,
            '--instruction',
            'Anything else?',
            '--caused-by-event-id',
            cause,
        ), cwd=root, env=env, timeout=30)
        assert sent.returncode == 0, sent.stdout + sent.stderr
    # The Worker removes the continuation-only cwd after its terminal record,
    # so a later reopen still provisions the Worktree.
    deadline = time.monotonic() + 15
    while worktree.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not worktree.exists()
    assert yaml.safe_load(execution.read_text())['outcome'] == 'completed'
    mapping = yaml.safe_load((sessions / alias / 'mapping.yml').read_text())
    assert mapping['session'] == session
    assert run_process([str(installed_commands.product), 'task', 'graph'],
                       cwd=root, env=env).stdout == graph_before

    # The dispatch and every continuation are executions of one core Agent.
    from graftling import AgentControl, Binding, Caller

    status = AgentControl(root / '.graphtraj/swarm', {}).operate(
        'status', {'agent': mapping['agent']}, Binding(Caller('graphtraj-tasks', None)),
    )
    assert status.session == session and status.result['state'] == 'standby'
    assert status.result['name'] == alias and status.result['parent'] is None
    # A follow-up member adds its own report; retained reports and the closed
    # Round stay unchanged, and a new result stays refused.
    reports = root / '.graphtraj/state/tasks/268-failed-start/teams/1/rounds'
    retained = {path: path.read_bytes() for path in reports.rglob('*') if path.is_file()}
    modes = {path: path.stat().st_mode for path in reports.iterdir()}
    env['FAKE_CODEX_LIFECYCLE_ACTION'] = 'follow-up-report'
    sent = run_process(runner_operation(
        installed_commands,
        'send',
        alias,
        '--instruction',
        'Record the check.',
        '--caused-by-event-id',
        cause,
    ), cwd=root, env=env, timeout=30)
    assert sent.returncode == 0, sent.stdout + sent.stderr
    deadline = time.monotonic() + 15
    while worktree.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    outcome = json.loads(yaml.safe_load(execution.read_text())['last_agent_message'])
    assert outcome['result'] == 1, outcome
    assert 'not accepting result submissions' in outcome['result_output']
    assert outcome['report'] == 0, outcome
    added = [path for path in reports.rglob('*') if path.is_file() and path not in retained]
    assert [(path.name, path.read_text()) for path in added] == [
        (Path(outcome['report_name']).stem + '-2.md', 'Follow-up verified.')]
    assert all(path.read_bytes() == content for path, content in retained.items())
    assert {path: path.stat().st_mode for path in reports.iterdir()} == modes
    assert run_process([str(installed_commands.product), 'task', 'graph'],
                       cwd=root, env=env).stdout == graph_before

    # The last core execution is the follow-up's own native result.
    status = AgentControl(root / '.graphtraj/swarm', {}).operate(
        'status', {'agent': mapping['agent']}, Binding(Caller('graphtraj-tasks', None)),
    )
    assert status.result['last_result']['outcome'] == 'completed'
    assert status.result['last_result']['last_message'] == (
        yaml.safe_load(execution.read_text()).get('last_agent_message'))
    # The member's public status carries the core's Agent and two-state view.
    observed = run_process(runner_operation(installed_commands, 'status', alias), cwd=root, env=env)
    assert observed.returncode == 0, observed.stdout + observed.stderr
    member = yaml.safe_load(observed.stdout)['aliases'][0]
    assert member['agent'] == mapping['agent'] and member['state'] == 'standby', member
