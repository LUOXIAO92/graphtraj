"""GraphTraj's Antigravity Main host started without agentapi gets it from a managed Sidecar or a FIFO handshake.

Real ``agy`` starts the plugin's MCP server with no ``ANTIGRAVITY_*`` variable
and no ``agentapi`` on ``PATH``. Stand-ins only: this test process plays
Antigravity (it starts ``serve`` from ``mcp_config.json``, runs the hooks, and
starts the Sidecar and the conversation's ``run_command`` as its own children),
671's stand-in plays ``agentapi`` and a separate Python process plays a Runner
worker queueing Main notices. No test starts Antigravity, ``agy`` or the real
``agentapi``, and none touches the real ``~/.gemini``: ``HOME`` and
``--gemini-config-dir`` point into the test's temporary directory.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import stat
import subprocess
import sys
from uuid import uuid4

import pytest

from graftling.antigravity import handshake_paths, sidecar_id
from graphtraj.configuration.project_configuration import runner_directory
from graphtraj.execution.main_continuity import pending_notices
from test_antigravity_main_host_658 import (HOST, StandInAntigravity, configure, environment, execute, guidance,
                                            guided_command)
from test_antigravity_notice_push_671 import (AGENTAPI, BUDGET, REPORT, RESULT, SERVER, from_runner_worker, headers,
                                              quiet, sent, until)
from test_role_organization import CONFIG, ROLES


TOKEN = 'csrf-stand-in-675-not-a-real-token'
# 671's serve with the test's own directory as the one temporary directory a sandbox could write:
# the stand-in agentapi lives in pytest's temporary directory, which the handshake would otherwise refuse.
SERVER_675 = SERVER.replace('from graphtraj.runtimes.antigravity import host\n', (
    'import graftling.antigravity.push as push_module\n'
    "push_module.temporary_directories = lambda: [where / 'sandbox-tmp']\n"
    'from graphtraj.runtimes.antigravity import host\n'))


@pytest.fixture(autouse=True)
def no_agentapi_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every child starts with no real ``agentapi`` on ``PATH``, as real agy gives its MCP server none.

    A machine with agy installed has one (``~/.gemini/antigravity-cli/bin``) on the inherited ``PATH``;
    each ``PATH`` entry holding an ``agentapi`` is left out, so only the stand-in named by
    ``ANTIGRAVITY_AGENTAPI_EXE`` can push (Task 676 T: the suite on the real Harness).
    """
    entries = os.environ.get('PATH', '').split(os.pathsep)
    monkeypatch.setenv('PATH', os.pathsep.join(entry for entry in entries
                                               if entry and shutil.which('agentapi', path=entry) is None))


@pytest.fixture
def agentapi(tmp_path: Path) -> Path:
    """The stand-in ``agentapi``, recording digests of the values it gets rather than the values."""
    if os.name == 'nt':
        pytest.skip('FIFOs and a #! stand-in agentapi')
    directory  = tmp_path / 'agentapi-bin'
    directory.mkdir()
    executable = directory / 'agentapi'
    executable.write_text(f'#!{sys.executable}\n' + AGENTAPI, encoding='utf-8')
    executable.chmod(0o755)
    (directory / 'digest').touch()
    return directory


def variables(directory: Path) -> dict[str, str]:
    """What Antigravity gives a Sidecar or a conversation's run_command, with the stand-in as agentapi."""
    return {'ANTIGRAVITY_AGENTAPI_EXE': str(directory / 'agentapi'), 'ANTIGRAVITY_LS_ADDRESS': '127.0.0.1:9',
            'ANTIGRAVITY_CSRF_TOKEN': TOKEN}


def digests(directory: Path) -> dict[str, str]:
    """What the stand-in records for the variables a send-message must get."""
    return {name: hashlib.sha256(value.encode()).hexdigest() for name, value in variables(directory).items()}


def project_in(tmp_path: Path, *flags: str) -> tuple[Path, Path]:
    """A GraphTraj project configured with ``flags``, and the temporary home of its commands."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    (project / '.graphtraj').mkdir(parents=True)
    home.mkdir()
    (project / '.graphtraj' / 'config.yml').write_text(CONFIG, encoding='utf-8')
    (project / '.graphtraj' / 'roles.yml').write_text(ROLES, encoding='utf-8')
    written = configure(project, home, '--write', *flags)
    assert written.returncode == 0, written.stderr
    return project.resolve(), home


def served(tmp_path: Path, project: Path, home: Path) -> StandInAntigravity:
    """The real serve, started as real agy does: no ANTIGRAVITY_* variable and no agentapi on PATH."""
    script = tmp_path / 'serve.py'
    script.write_text(SERVER_675, encoding='utf-8')
    config  = project / '.agents' / 'plugins' / 'graphtraj' / 'mcp_config.json'
    servers = json.loads(config.read_text())
    entry   = servers['mcpServers']['graphtraj']
    entry['args'] = ['-P', str(script), str(tmp_path), *entry['args'][entry['args'].index('serve'):]]
    config.write_text(json.dumps(servers), encoding='utf-8')
    started = environment(home)
    assert not [name for name in started if name.upper().startswith('ANTIGRAVITY_')]
    assert shutil.which('agentapi', path=started.get('PATH')) is None
    return StandInAntigravity(project, home, {})


def event(conversation: str, project: Path) -> dict:
    """A top-level conversation's hook input."""
    return {'conversationId': conversation, 'workspacePaths': [str(project)], 'lastUserInput': 'go'}


def wake_and_drain(
    host: StandInAntigravity,
    tmp_path: Path,
    agentapi: Path,
    conversation: str,
    agent: str,
) -> None:
    """Idle conversation; a report, a result and a budget notice from a worker process and the member's end.

    Each push starts a turn; its Stop lets the next push take what arrived
    meanwhile, until every notice was pushed once and none is pending.
    """
    def pushed() -> list[str]:
        """The notice headers of every push this function caused."""
        return [header for push in sent(agentapi)[already:] for header in headers(push['argv'][2])]

    already = len(sent(agentapi))
    assert host.hook('Stop', event(conversation, host.project)) == {}
    (tmp_path / 'release').touch()
    from_runner_worker(runner_directory(host.project), {'runtime': 'antigravity', 'session': conversation},
                       REPORT, RESULT, BUDGET)
    expected = ['eng@engineer · report-submitted', 'eng@engineer · result-submitted',
                'lead@leader · execution-budget-exceeded', f'{agent} · completed']
    seen = 0
    while len(pushed()) < len(expected):
        until(lambda: len(pushed()) > seen)
        seen = len(pushed())
        assert host.hook('Stop', event(conversation, host.project)) == {}
    quiet()
    assert sorted(pushed()) == sorted(expected)
    assert {push['argv'][1] for push in sent(agentapi)} == {conversation}
    assert all(push['env'] == digests(agentapi) for push in sent(agentapi))
    assert pending_notices(runner_directory(host.project), 'antigravity', conversation)[0] == []


def no_token_anywhere(root: Path) -> None:
    """No regular file below ``root`` (project, home, Gemini configuration, logs) holds the token."""
    for path in root.rglob('*'):
        if path.is_file() and not path.is_symlink():
            assert TOKEN.encode() not in path.read_bytes(), path


def children_without_antigravity(tmp_path: Path) -> None:
    """The child Agent the host started inherited no ANTIGRAVITY_* variable."""
    inherited = json.loads((tmp_path / 'child.env.json').read_text(encoding='utf-8'))
    assert [name for name in inherited if name.upper().startswith('ANTIGRAVITY_')] == []


def test_the_managed_sidecar_registers_and_the_idle_conversation_is_woken(tmp_path: Path, agentapi: Path) -> None:
    """configuration writes the Sidecar; started as Antigravity would, it registers; hooks stay quiet; pushes wake."""
    gemini = tmp_path / 'gemini'
    project, home = project_in(tmp_path, '--gemini-config-dir', str(gemini))
    assert not (home / '.gemini').exists()
    identifier = sidecar_id('graphtraj', project)
    declared   = json.loads((gemini / 'sidecars' / identifier / 'sidecar.json').read_text())
    assert json.loads((gemini / 'config.json').read_text()) == {'sidecars': {identifier: {'enabled': True}}}
    assert set(declared) <= {'command', 'args', 'restart_policy', 'description'}
    assert declared['restart_policy'] == 'on-failure'
    assert declared['args'][declared['args'].index('--project') + 1] == str(project)

    host    = served(tmp_path, project, home)
    log     = tmp_path / 'sidecar.log'
    channel = project / '.graphtraj' / 'antigravity-host' / 'live' / 'channel.json'
    try:
        until(lambda: all(path.exists() for path in handshake_paths(channel)))
        assert {stat.S_IMODE(os.lstat(path).st_mode) for path in handshake_paths(channel)} == {0o600}

        # Antigravity runs a Sidecar in the folder holding its sidecar.json, with its own variables.
        with log.open('ab') as stream:
            sidecar = subprocess.Popen([declared['command'], *declared['args']], cwd=gemini / 'sidecars' / identifier,
                                       env=environment(home, **variables(agentapi)), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=stream)
        until(lambda: 'subagents-notice agentapi registered' in host.log())

        conversation = str(uuid4())
        assert host.hook('SessionStart', event(conversation, project)) == {}
        assert host.hook('PreInvocation', event(conversation, project)) == {}
        _, created = host.call(conversation, 'subagents', execute('create', runtime='claude', instruction='work'))
        assert not created['isError'], created
        wake_and_drain(host, tmp_path, agentapi, conversation, created['structuredContent']['agent'])
        assert host.hook('PreInvocation', event(conversation, project)) == {}
        children_without_antigravity(tmp_path)

        sidecar.send_signal(signal.SIGTERM)
        assert sidecar.wait(timeout=30) == 0
    finally:
        returncode = host.end()
    assert returncode == 0, host.log()
    assert 'Traceback' not in host.log() + log.read_text()
    assert not any(path.exists() for path in handshake_paths(channel))
    no_token_anywhere(tmp_path)


@pytest.mark.parametrize('registration', ['plugin script', 'register-agentapi'])
def test_without_a_sidecar_the_conversation_is_guided_once_and_registers_through_the_fifo(
    tmp_path: Path, agentapi: Path, registration: str,
) -> None:
    """--no-sidecar: one guidance, a registration from the conversation's shell, then the pending notice is pushed."""
    project, home = project_in(tmp_path, '--no-sidecar')
    assert not (home / '.gemini').exists()
    if registration == 'plugin script':
        command = guided_command(project)
    else:
        # Without the plugin's script (uninstall removes it) the guidance names the host's own command.
        removed = subprocess.run([*HOST, 'uninstall', '--project', str(project), '--no-sidecar'],
                                 capture_output=True, text=True, timeout=60, env=environment(home))
        assert removed.returncode == 0, removed.stderr
        command = shlex.join([*HOST[:1], '-P', *HOST[1:], 'register-agentapi', '--project', str(project)])
    host = served(tmp_path, project, home)
    try:
        conversation = str(uuid4())
        assert command in guidance(host.hook('SessionStart', event(conversation, project)))
        assert host.hook('PreInvocation', event(conversation, project)) == {}
        _, created = host.call(conversation, 'subagents', execute('create', runtime='claude', instruction='work'))
        assert not created['isError'], created

        # A notice reaching the idle conversation before any registration waits in the queue.
        assert host.hook('Stop', event(conversation, project)) == {}
        from_runner_worker(runner_directory(project), {'runtime': 'antigravity', 'session': conversation}, REPORT)
        quiet()
        assert sent(agentapi) == []

        # The conversation's run_command of the guided command: a child of Antigravity with its variables.
        shell = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=60,
                               env=environment(home, **variables(agentapi), ANTIGRAVITY_CONVERSATION_ID=conversation))
        assert shell.returncode == 0, shell.stderr
        assert TOKEN not in shell.stdout + shell.stderr
        until(lambda: sent(agentapi))
        assert headers(sent(agentapi)[0]['argv'][2]) == ['eng@engineer · report-submitted']

        # The pushed turn; later notices wake the conversation too, and it is not guided again.
        assert host.hook('PreInvocation', event(conversation, project)) == {}
        assert host.hook('SessionStart', event(conversation, project)) == {}
        wake_and_drain(host, tmp_path, agentapi, conversation, created['structuredContent']['agent'])
        children_without_antigravity(tmp_path)
    finally:
        returncode = host.end()
    assert returncode == 0, host.log()
    assert 'Traceback' not in host.log()
    no_token_anywhere(tmp_path)


def test_configuration_keeps_custom_hooks_and_other_sidecars_and_uninstall_removes_only_its_own(
    tmp_path: Path,
) -> None:
    """A re-run keeps third-party hook groups and Antigravity's other settings; uninstall takes back only its own."""
    gemini, other = tmp_path / 'gemini', {'theme': 'dark', 'sidecars': {'other': {'enabled': True}}}
    (gemini / 'sidecars' / 'other').mkdir(parents=True)
    (gemini / 'sidecars' / 'other' / 'sidecar.json').write_text('{"command": "other"}')
    (gemini / 'config.json').write_text(json.dumps(other))
    project, home = project_in(tmp_path, '--gemini-config-dir', str(gemini))
    plugin     = project / '.agents' / 'plugins' / 'graphtraj'
    identifier = sidecar_id('graphtraj', project)
    assert json.loads((gemini / 'config.json').read_text()) == {
        'theme': 'dark', 'sidecars': {'other': {'enabled': True}, identifier: {'enabled': True}}}

    # A third-party hook group in the plugin's hooks.json survives a re-run.
    hooks = json.loads((plugin / 'hooks.json').read_text())
    hooks['mine'] = {'PreInvocation': [{'type': 'command', 'command': 'true'}],
                     'PreToolUse': [{'matcher': 'x', 'hooks': [{'type': 'command', 'command': 'true'}]}]}
    (plugin / 'hooks.json').write_text(json.dumps(hooks))
    again = configure(project, home, '--write', '--gemini-config-dir', str(gemini))
    assert again.returncode == 0, again.stderr
    assert json.loads((plugin / 'hooks.json').read_text()) == hooks

    def uninstall(*flags: str) -> list[str]:
        """Run ``uninstall --project`` and return the paths it printed."""
        done = subprocess.run([*HOST, 'uninstall', '--project', str(project), *flags], capture_output=True,
                              text=True, timeout=60, env=environment(home))
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    # --no-sidecar leaves Antigravity's configuration alone; the script goes.
    assert uninstall('--no-sidecar') == [str(plugin / 'register_agentapi.py')]
    assert (gemini / 'sidecars' / identifier / 'sidecar.json').is_file()

    assert sorted(uninstall('--gemini-config-dir', str(gemini))) == sorted([
        str(gemini / 'config.json'), str(gemini / 'sidecars' / identifier / 'sidecar.json')])
    assert json.loads((gemini / 'config.json').read_text()) == other
    assert sorted(path.name for path in (gemini / 'sidecars').iterdir()) == ['other']
    assert sorted(path.name for path in plugin.iterdir()) == ['hooks.json', 'mcp_config.json', 'plugin.json']
    assert json.loads((plugin / 'hooks.json').read_text()) == hooks
    assert uninstall('--gemini-config-dir', str(gemini)) == []
    assert not (home / '.gemini').exists()
