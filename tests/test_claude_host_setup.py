"""Claude Code Main setup: the claude-host command, found executables, the entry Skill and --version."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from click.testing import CliRunner
import graftling
from graftling import process_executable
import pytest

from graphtraj import __version__
from graphtraj.interfaces.cli.graphtraj import main
from graphtraj.runtimes.claude import host


ROOT        = Path(__file__).resolve().parents[1]
ENTRY_SKILL = ROOT / 'skills' / 'graphtraj' / 'SKILL.md'
SLOTS       = Path('Library') / 'Application Support' / 'Claude' / 'claude-code-fixed'
BINARY      = Path('claude.app') / 'Contents' / 'MacOS' / 'claude'


def executable(path: Path) -> Path:
    """Create an executable file at ``path`` and return it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\n', encoding='utf-8')
    path.chmod(0o755)
    return path


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty HOME and PATH, and an installation carrying the repository's entry Skill."""
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('PATH', str(tmp_path / 'bin'))
    monkeypatch.setattr(host, 'installed_entry_skill', lambda: ENTRY_SKILL)
    return home


def claude_host(*arguments: str) -> tuple[int, str, str]:
    """Run ``graphtraj claude-host`` and return its exit code, stdout and stderr."""
    result = CliRunner().invoke(main, ['claude-host', *arguments])
    return result.exit_code, result.stdout, result.stderr


def recorded_claude(project: Path) -> object:
    """The ``claude`` value of the project's written host configuration."""
    config = project / '.graphtraj' / 'claude-host' / 'config.json'
    return json.loads(config.read_text(encoding='utf-8'))['claude']


def test_version_names_graphtraj_and_graftling() -> None:
    """``graphtraj --version`` prints both installed versions."""
    result = CliRunner().invoke(main, ['--version'])
    assert result.exit_code == 0
    assert result.stdout.splitlines() == [f'graphtraj {__version__}', f'graftling {graftling.__version__}']


def test_without_claude_every_found_executable_is_recorded(tmp_path: Path, machine: Path) -> None:
    """The CLI on PATH, ~/.local/bin/claude and each Desktop App slot, in that order."""
    found = [executable(tmp_path / 'bin' / 'claude'), executable(machine / '.local' / 'bin' / 'claude'),
             executable(machine / SLOTS / 'a' / BINARY), executable(machine / SLOTS / 'b' / BINARY)]
    project = tmp_path / 'project'
    project.mkdir()

    code, out, err = claude_host('--project', str(project), '--write')

    assert code == 0, err
    assert recorded_claude(project) == [str(path) for path in found]
    assert str(project.resolve() / '.claude/skills/graphtraj/SKILL.md') in json.loads(out)
    assert (project / '.claude/skills/graphtraj/SKILL.md').read_bytes() == ENTRY_SKILL.read_bytes()
    # The plugin is graftling's tool.run module.
    hook = (project / '.claude/skills/graphtraj-claude-host/hooks/host_context.mjs').read_text(encoding='utf-8')
    assert "on('tool.run'" in hook
    for generated in ('.mcp.json', '.claude/settings.local.json', '.claude/skills/graphtraj-claude-host/',
                      '.claude/skills/graphtraj/', '.graphtraj/claude-host/'):
        assert f'  {generated}\n' in err
    assert '.gitignore' in err and 'fully quit and reopen the Claude Desktop App' in err


def test_the_project_defaults_to_the_current_directory(tmp_path: Path, machine: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """Without --project, the current directory; without --write, nothing is written."""
    claude = executable(tmp_path / 'bin' / 'claude')
    monkeypatch.chdir(tmp_path)

    code, out, err = claude_host()

    assert code == 0, err
    config = str(tmp_path.resolve() / '.graphtraj/claude-host/config.json')
    assert json.loads(out)[config]['claude'] == str(claude)
    assert not (tmp_path / '.graphtraj').exists() and '.gitignore' not in err


def test_named_executables_are_recorded_as_given(tmp_path: Path, machine: Path) -> None:
    """--claude repeats; one stays a string, as configurations before 0.14.1 hold it."""
    executable(tmp_path / 'bin' / 'claude')  # found, but not named
    first, second = tmp_path / 'one' / 'claude', tmp_path / 'two' / 'claude'

    assert claude_host('--project', str(tmp_path), '--claude', str(first), '--claude', str(second),
                       '--write')[0] == 0
    assert recorded_claude(tmp_path) == [str(first), str(second)]
    assert claude_host('--project', str(tmp_path), '--claude', str(first), '--write')[0] == 0
    assert recorded_claude(tmp_path) == str(first)


def test_no_executable_found_asks_for_claude(tmp_path: Path, machine: Path,
                                            monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    """Both entries refuse with a usage error naming --claude and write nothing."""
    code, _, err = claude_host('--project', str(tmp_path), '--write')
    assert code == 2 and '--claude' in err

    monkeypatch.setattr('sys.argv', ['host', 'configuration', '--project', str(tmp_path), '--write'])
    with pytest.raises(SystemExit) as exited:
        host.main()
    assert exited.value.code == 2 and '--claude' in capsys.readouterr().err
    assert not (tmp_path / '.graphtraj').exists()


def test_the_module_configuration_is_the_same_operation(tmp_path: Path, machine: Path,
                                                         monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    """``python -m graphtraj.runtimes.claude.host configuration`` writes the same files."""
    claude = tmp_path / 'claude'
    monkeypatch.setattr('sys.argv', ['host', 'configuration', '--project', str(tmp_path), '--claude', str(claude),
                                     '--write'])
    host.main()
    written = capsys.readouterr()
    assert recorded_claude(tmp_path) == str(claude)
    assert str(tmp_path.resolve() / '.claude/skills/graphtraj/SKILL.md') in json.loads(written.out)
    assert 'Restart the Claude Code CLI' in written.err


def test_the_entry_skill_is_kept_unless_graphtraj_wrote_it(tmp_path: Path, machine: Path,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """GraphTraj updates its own copy and keeps a user's file, saying so."""
    skill = tmp_path / '.claude' / 'skills' / 'graphtraj' / 'SKILL.md'
    claude = str(tmp_path / 'claude')
    assert claude_host('--project', str(tmp_path), '--claude', claude, '--write')[0] == 0

    # A newer installation replaces the copy it wrote.
    newer = tmp_path / 'newer' / 'SKILL.md'
    newer.parent.mkdir()
    newer.write_text('---\nname: graphtraj\ndescription: newer\n---\n', encoding='utf-8')
    monkeypatch.setattr(host, 'installed_entry_skill', lambda: newer)
    assert claude_host('--project', str(tmp_path), '--claude', claude, '--write')[0] == 0
    assert skill.read_bytes() == newer.read_bytes()

    # An edited copy is the user's now.
    skill.write_text('---\nname: graphtraj\ndescription: mine\n---\n', encoding='utf-8')
    monkeypatch.setattr(host, 'installed_entry_skill', lambda: ENTRY_SKILL)
    code, out, err = claude_host('--project', str(tmp_path), '--claude', claude, '--write')
    assert code == 0 and f'Kept {skill.resolve()}' in err
    assert str(skill.resolve()) not in json.loads(out)
    assert 'description: mine' in skill.read_text(encoding='utf-8')


def test_uninstall_removes_only_the_entry_skill_graphtraj_wrote(tmp_path: Path, machine: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """The written entry Skill goes; a user's file beside it and an edited copy stay."""
    project, edited = tmp_path / 'project', tmp_path / 'edited'
    for directory in (project, edited):
        directory.mkdir()
        assert claude_host('--project', str(directory), '--claude', str(tmp_path / 'claude'), '--write')[0] == 0
    notes = project / '.claude' / 'skills' / 'graphtraj' / 'notes.md'
    notes.write_text('mine\n', encoding='utf-8')
    (edited / '.claude/skills/graphtraj/SKILL.md').write_text('changed\n', encoding='utf-8')

    monkeypatch.setenv('PATH', os.defpath)  # uninstall runs git
    for directory in (project, edited):
        result = CliRunner().invoke(main, ['uninstall', '--home', str(machine), '--project', str(directory),
                                           '--yes'])
        assert result.exit_code == 0, result.output

    assert sorted(path.name for path in notes.parent.iterdir()) == ['notes.md']
    assert not (project / '.claude' / 'skills' / 'graphtraj-claude-host').exists()
    assert (edited / '.claude/skills/graphtraj/SKILL.md').read_text(encoding='utf-8') == 'changed\n'


# Variables that mark a bound child, which serve refuses before its cwd check.
BOUND = ('GRAFTLING_CONNECTION', 'GRAPHTRAJ_CLI_CONNECTION', 'GRAFTLING_MEMBER_RUN')


def serve_refusal(config: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Start ``serve`` with ``config`` and return why it refused."""
    path = tmp_path / 'config.json'
    path.write_text(json.dumps(config), encoding='utf-8')
    refused = []
    for name in BOUND:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(host, 'refuse', lambda error, log: refused.append(str(error)))
    monkeypatch.setattr('sys.argv', ['host', 'serve', '--config', str(path)])
    host.main()
    return refused[0]


@pytest.mark.parametrize('listed', [False, True])
def test_serve_accepts_a_configured_parent_in_either_form(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                         listed: bool) -> None:
    """One path (as before 0.14.1) or a list: the real parent passes, then the cwd check refuses."""
    parent = str(process_executable(os.getppid()))
    claude = [str(tmp_path / 'other'), parent] if listed else parent
    message = serve_refusal({'root': str(tmp_path), 'cwd': str(tmp_path / 'elsewhere'), 'claude': claude,
                             'channel_file': str(tmp_path / 'live' / 'channel.json')}, tmp_path, monkeypatch)
    assert message.startswith('Claude Code was started in')


def test_serve_refusal_names_the_parent_the_allowed_and_the_fix(tmp_path: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """The message starts with what started the host and what it accepts, then how to change it."""
    allowed = [str(tmp_path / 'one' / 'claude'), str(tmp_path / 'two' / 'claude')]
    message = serve_refusal({'root': str(tmp_path), 'cwd': str(tmp_path), 'claude': allowed,
                             'channel_file': str(tmp_path / 'live' / 'channel.json')}, tmp_path, monkeypatch)
    assert message.startswith(f'This host was started by {process_executable(os.getppid())}')
    assert f"Claude Code executables: {', '.join(allowed)}." in message
    assert f'Run graphtraj claude-host --project {tmp_path} --write' in message


SERVE = '''
import json, sys
from graphtraj.runtimes.claude import host
host.refuse = lambda error, log: print(json.dumps(str(error)))
sys.argv = ['host', 'serve', '--config', sys.argv[1]]
host.main()
'''


@pytest.mark.skipif(not Path('/bin/bash').is_file(), reason='needs /bin/bash to play the Desktop App binary')
def test_a_desktop_app_parent_in_a_new_slot_is_accepted(tmp_path: Path) -> None:
    """A recorded slot binary allows the same binary in another slot of that directory only."""
    slots = tmp_path / 'Claude' / 'claude-code-fixed'
    running = slots / 'new' / BINARY
    running.parent.mkdir(parents=True)
    shutil.copy('/bin/bash', running)
    if sys.platform == 'darwin':
        # macOS kills a copied system binary until it carries its own (ad-hoc) signature.
        if shutil.which('codesign') is None:
            pytest.skip('needs codesign to run a copied binary on macOS')
        subprocess.run(['codesign', '--force', '-s', '-', str(running)], check=True, capture_output=True)
    script = tmp_path / 'serve.py'
    script.write_text(SERVE, encoding='utf-8')

    def refusal(recorded: Path) -> str:
        """Start serve from the copied binary with ``recorded`` configured; return the refusal."""
        config = tmp_path / 'config.json'
        config.write_text(json.dumps({'root': str(tmp_path), 'cwd': str(tmp_path / 'elsewhere'),
                                      'claude': str(recorded),
                                      'channel_file': str(tmp_path / 'live' / 'channel.json')}), encoding='utf-8')
        # The trailing command keeps bash the direct parent instead of exec-ing Python.
        result = subprocess.run([str(running), '-c', '"$0" "$1" "$2"; exit $?', sys.executable, str(script),
                                 str(config)], capture_output=True, text=True, timeout=60, cwd=tmp_path,
                                env={name: value for name, value in os.environ.items() if name not in BOUND})
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    assert refusal(slots / 'old' / BINARY).startswith('Claude Code was started in')
    other = tmp_path / 'Other' / 'claude-code-fixed' / 'old' / BINARY
    assert refusal(other).startswith(f'This host was started by {running.resolve()}')
