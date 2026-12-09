"""A Claude Worker's MCP call scope, interpreter read grants and Project Documents protection.

Claude Code may start a member's ``graphtraj.runtimes.claude.mcp`` process in
a directory of its own; the host then uses the Session's recorded Worktree. A
virtual-environment interpreter also needs its base installation readable.
Only the configured ``paths.docs`` and its Worktree view stay read-only.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from graphtraj.execution.runner_heartbeat import hold_ownership
from graphtraj.interfaces.hosted_cli import CONNECTION_ENV, cli_connection
from graphtraj.runtimes.claude.execution import ClaudeExecution
from graphtraj.runtimes.codex.access import private_filesystem
from graphtraj.runtimes.codex.managed_session import native_operation_features
from test_hosted_cli import cli, own_process
from test_result_submission import result_project


def mcp_calls(start: Path, environment: dict[str, str], *calls: tuple[str, dict]) -> list[dict]:
    """Run the member MCP entry from ``start`` and return each call's structured result, in order.

    The process is a child of this test process, which owns the Session, so
    the host verifies it through the kernel-observed process tree.
    """
    lines = [json.dumps({'jsonrpc': '2.0', 'id': index, 'method': 'tools/call',
                         'params': {'name': tool, 'arguments': arguments}})
             for index, (tool, arguments) in enumerate(calls)]
    environment = {**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'src'),
                   **environment}
    environment.pop('GRAFTLING_CONNECTION', None)
    process = subprocess.Popen(
        [sys.executable, '-c', 'from graphtraj.runtimes.claude.mcp import main; main()'],
        cwd=start, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )

    # The server cancels calls still running when its input ends, so the
    # input stays open until every call has answered.
    answers = {}
    try:
        process.stdin.write('\n'.join(lines) + '\n')
        process.stdin.flush()
        while len(answers) < len(calls):
            message = json.loads(process.stdout.readline())
            answers[message['id']] = message['result']['structuredContent']
    finally:
        process.stdin.close()
        process.wait(timeout=60)
    return [answers[index] for index in range(len(calls))]


def error_code(result: dict) -> str | None:
    """Return the refusal code of one call, or None when it succeeded."""
    return result.get('error', {}).get('code')


def test_member_mcp_started_outside_the_worktree_is_bound_to_its_worktree(tmp_path: Path) -> None:
    """With only the channel variable, tasks and subagents calls use the Session's recorded Worktree."""
    runner, _, commit = result_project(tmp_path)
    directory = own_process(runner)
    worktree  = tmp_path / 'worktrees/research'
    start     = tmp_path / 'daemon/mcp-start-folder/1'
    start.mkdir(parents=True)
    (worktree / 'result.json').write_text(json.dumps({
        'commit': commit, 'result_refs': ['result.md'], 'completion': 'Complete'}))
    (worktree / 'report.json').write_text(json.dumps({'name': 'researcher-x1.md', 'text': 'Worktree evidence'}))
    (worktree / 'status.json').write_text('{}')

    with hold_ownership(directory, os.getpid()), cli_connection(
        tmp_path, 'research@x1', native_operation_features(),
    ) as address:
        bound = {CONNECTION_ENV: address}
        tasks, agents, report, status = mcp_calls(
            start, bound,
            ('tasks', {'action': 'discover'}),
            ('subagents', {'action': 'discover'}),
            ('tasks', {'action': 'execute', 'feature': 'submit_report', 'arguments_file': 'report.json'}),
            ('subagents', {'action': 'execute', 'feature': 'status', 'arguments_file': 'status.json'}),
        )
        assert error_code(tasks) is None, tasks
        assert 'submit_result' in {item['feature'] for item in tasks['features']}
        assert error_code(agents) is None, agents
        assert error_code(report) is None, report
        assert report['report'].endswith('researcher-x1.md')
        assert error_code(status) is None, status

        [submission] = mcp_calls(start, bound, ('tasks', {'action': 'execute', 'feature': 'submit_result',
                                                          'arguments_file': 'result.json'}))
        assert error_code(submission) is None, submission
        assert submission['alias'] == 'research@x1'
        assert submission['candidate'] == commit


def test_member_mcp_binding_refuses_escaping_files_unowned_processes_and_outside_cli(tmp_path: Path) -> None:
    """The host bounds the file to the Worktree; ownership and the CLI directory check still apply."""
    runner, _, _ = result_project(tmp_path)
    directory = own_process(runner)
    worktree  = tmp_path / 'worktrees/research'
    start     = tmp_path / 'daemon/mcp-start-folder/1'
    start.mkdir(parents=True)
    (start / 'escape.json').write_text('{}')
    (worktree / 'linked.json').symlink_to(start / 'escape.json')
    (worktree / '.graphtraj').mkdir()
    (worktree / '.graphtraj/private.json').write_text('{}')
    discover = ('tasks', {'action': 'discover'})

    with hold_ownership(directory, os.getpid()), cli_connection(
        tmp_path, 'research@x1', native_operation_features(),
    ) as address:
        for named in ('../../daemon/mcp-start-folder/1/escape.json', 'linked.json', '.graphtraj/private.json'):
            refused = mcp_calls(start, {CONNECTION_ENV: address},
                                ('tasks', {'action': 'execute', 'feature': 'task_graph', 'arguments_file': named}),
                                ('subagents', {'action': 'execute', 'feature': 'status', 'arguments_file': named}))
            for result in refused:
                assert error_code(result) == 'invalid-input', (named, result)
                assert [item['path'] for item in result['error']['errors']] == ['request.arguments_file']

        # A Shell CLI caller still names its directory; outside the project it is refused.
        outside = cli(start, address, 'reports', 'research@x1')
        assert outside.returncode == 1
        assert yaml.safe_load(outside.stdout)['error']['code'] == 'invalid-config'
        assert cli(worktree, address, 'reports', 'research@x1').returncode == 0

    # A process the Session does not own is refused.
    with cli_connection(tmp_path, 'research@x1', native_operation_features()) as address:
        [unowned] = mcp_calls(start, {CONNECTION_ENV: address}, discover)
        assert error_code(unowned) == 'authority-denied'


def write_configuration(root: Path, project_root: str, docs: str) -> None:
    """Write one project configuration with the given project root and ``paths.docs``."""
    (root / '.graphtraj').mkdir(parents=True, exist_ok=True)
    (root / '.graphtraj/config.yml').write_text(yaml.safe_dump({'version': 1, 'paths': {
        'project_root': project_root, 'docs': docs,
        'agent_worktrees': '.graphtraj/.agent-worktrees', 'state': '.graphtraj/state',
    }, 'agent_runner': {'max_concurrency': 2}}))


def member_settings(root: Path, worktree: Path, docs: Path) -> tuple[dict, dict]:
    """Return a Runner member's native settings and MCP configuration for one Worktree."""
    directory = root / '.graphtraj/runner/sessions/research@x1'
    directory.mkdir(parents=True, exist_ok=True)
    request = {
        'harness_root': str(root), 'worktree_path': str(worktree), 'runtime_home': str(root / 'claude-home'),
        'resources': [], 'state_directory': str(root / '.graphtraj/state'), 'docs_directory': str(docs),
        'git_common_directory': str(root / '.git'), 'worktree_access': 'write',
    }
    turn = ClaudeExecution(request, 'x', directory, lambda *_: None, lambda *_: None, root / 'trace', None)
    return turn.native_settings(str(root / 'channel'))


def read_only(settings: dict, path: Path) -> bool:
    """Whether native edits and sandboxed writes to ``path`` are both denied."""
    return (str(path) in settings['sandbox']['filesystem']['denyWrite']
            and f'Edit(/{path}/**)' in settings['permissions']['deny'])


def mentioned(settings: dict, path: Path) -> bool:
    """Whether ``path`` appears in any read grant or write denial."""
    filesystem = settings['sandbox']['filesystem']
    return (str(path) in [*filesystem['denyWrite'], *filesystem['allowRead'],
                          *settings['permissions']['additionalDirectories']]
            or any(f'/{path})' in rule or f'/{path}/**)' in rule
                   for rule in settings['permissions']['allow'] + settings['permissions']['deny']))


@pytest.mark.parametrize('repository_docs', ['directory', 'missing'])
def test_single_repository_graphtraj_docs_leaves_worktree_docs_writable(
    tmp_path: Path, repository_docs: str,
) -> None:
    """``paths.docs: .graphtraj/docs`` protects that directory and its checkout, not ``docs``."""
    root     = tmp_path.resolve() / 'repo'
    docs     = root / '.graphtraj/docs'
    worktree = root / '.graphtraj/.agent-worktrees/one'
    write_configuration(root, '.', '.graphtraj/docs')
    docs.mkdir()
    (worktree / '.graphtraj/docs').mkdir(parents=True)
    if repository_docs == 'directory':
        (worktree / 'docs').mkdir()

    settings, _ = member_settings(root, worktree, docs)

    assert not mentioned(settings, worktree / 'docs')
    assert read_only(settings, docs)
    assert str(docs) in settings['sandbox']['filesystem']['allowRead']
    assert str(docs) in settings['permissions']['additionalDirectories']
    assert read_only(settings, worktree / '.graphtraj/docs')


@pytest.mark.parametrize('worktree_docs', ['link', 'missing'])
def test_outer_harness_docs_keeps_worktree_docs_read_only(tmp_path: Path, worktree_docs: str) -> None:
    """The default ``<harness>/docs`` stays read-only, as does ``<worktree>/docs`` that shows it."""
    root     = tmp_path.resolve() / 'harness'
    docs     = root / 'docs'
    worktree = root / '.graphtraj/.agent-worktrees/one'
    (root / 'graphtraj').mkdir(parents=True)
    write_configuration(root, 'graphtraj', 'docs')
    docs.mkdir()
    worktree.mkdir(parents=True)
    if worktree_docs == 'link':
        (worktree / 'docs').symlink_to(docs, target_is_directory=True)

    settings, _ = member_settings(root, worktree, docs)

    assert read_only(settings, docs)
    assert read_only(settings, worktree / 'docs')
    assert str(docs) in settings['sandbox']['filesystem']['allowRead']


def test_worktree_docs_linked_to_other_project_documents_stays_read_only(tmp_path: Path) -> None:
    """A ``<worktree>/docs`` link to a ``specs`` Project Documents directory is protected with it."""
    root     = tmp_path.resolve() / 'repo'
    docs     = root / 'specs'
    worktree = root / '.graphtraj/.agent-worktrees/one'
    write_configuration(root, '.', 'specs')
    docs.mkdir()
    worktree.mkdir(parents=True)
    (worktree / 'docs').symlink_to(docs, target_is_directory=True)

    settings, _ = member_settings(root, worktree, docs)

    assert read_only(settings, docs)
    assert read_only(settings, worktree / 'docs')
    assert read_only(settings, worktree / 'specs')


def test_member_mcp_configuration_passes_only_the_channel(tmp_path: Path) -> None:
    """The generated MCP server receives its channel and no caller directory."""
    root     = tmp_path.resolve() / 'repo'
    worktree = root / '.graphtraj/.agent-worktrees/one'
    write_configuration(root, '.', '.graphtraj/docs')
    worktree.mkdir(parents=True)

    _, mcp = member_settings(root, worktree, root / '.graphtraj/docs')

    assert mcp['mcpServers']['graphtraj']['env'] == {CONNECTION_ENV: str(root / 'channel')}


@pytest.fixture()
def interpreter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Simulate a virtual environment whose base installation is a separate directory."""
    prefixes = {name: tmp_path.resolve() / name for name in ('venv', 'base', 'legacy')}
    for path in prefixes.values():
        path.mkdir()
    monkeypatch.setattr(sys, 'prefix', str(prefixes['venv']))
    monkeypatch.setattr(sys, 'base_prefix', str(prefixes['base']))
    monkeypatch.setattr(sys, 'real_prefix', str(prefixes['legacy']), raising=False)
    return prefixes


def test_claude_sandbox_reads_every_interpreter_prefix_once(
    tmp_path: Path, interpreter: dict[str, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``sys.prefix``, ``sys.base_prefix`` and ``sys.real_prefix`` are readable, each once and in order."""
    root     = tmp_path.resolve() / 'repo'
    worktree = root / '.graphtraj/.agent-worktrees/one'
    write_configuration(root, '.', '.graphtraj/docs')
    worktree.mkdir(parents=True)

    allowed = member_settings(root, worktree, root / '.graphtraj/docs')[0]['sandbox']['filesystem']['allowRead']
    expected = [str(interpreter[name]) for name in ('venv', 'base', 'legacy')]
    assert [path for path in allowed if path in expected] == expected

    # A base installation equal to the prefix is granted once.
    monkeypatch.setattr(sys, 'base_prefix', sys.prefix)
    monkeypatch.delattr(sys, 'real_prefix')
    allowed = member_settings(root, worktree, root / '.graphtraj/docs')[0]['sandbox']['filesystem']['allowRead']
    assert allowed.count(str(interpreter['venv'])) == 1
    assert str(interpreter['base']) not in allowed


def test_codex_filesystem_reads_every_interpreter_prefix(
    tmp_path: Path, interpreter: dict[str, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Codex Sessions receive the same read grants for the base installation."""
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / 'codex-home'))

    filesystem = private_filesystem(tmp_path / 'store')

    for path in interpreter.values():
        assert filesystem[str(path)] == 'read'
