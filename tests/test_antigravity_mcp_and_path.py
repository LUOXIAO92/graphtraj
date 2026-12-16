"""Antigravity subagent own_mcp_tools, Main host POSIX PATH normalization and gh fallback."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from graphtraj.graph import github_backup
from graphtraj.runtimes.antigravity import host as antigravity_host
from graphtraj.runtimes.antigravity.managed_session import (
    AntigravityChildExecution,
    AntigravityManagedExecution,
)
from test_antigravity_main_host_658 import StandInAntigravity, execute, graphtraj_project


def test_managed_and_child_antigravity_executions_declare_own_mcp_tools(tmp_path: Path) -> None:
    """Runner members and Task-free children both expose subagents and tasks as their own MCP tools."""
    directory = tmp_path / 'session'
    directory.mkdir()
    runner_request = {
        'harness_root': str(tmp_path),
        'model':        'claude-sonnet-5-5-medium',
        'mode':         'auto',
    }
    member = AntigravityManagedExecution(
        runner_request, 'do work', directory, lambda session, pid: None, None,
    )
    child = AntigravityChildExecution(
        {'model': 'claude-sonnet-5-5-medium', 'mode': 'auto'},
        'explore', directory, lambda session, pid: None, None,
    )
    assert member.own_mcp_tools() == frozenset({'subagents', 'tasks'})
    assert child.own_mcp_tools() == frozenset({'subagents', 'tasks'})


@pytest.mark.skipif(os.name != 'posix', reason='POSIX PATH normalization applies on POSIX only')
def test_configuration_material_writes_idempotent_deduped_posix_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """configuration_material writes env.PATH preserving order, deduplicating and appending existing standard dirs."""
    home      = tmp_path / 'home'
    local_bin = home / '.local' / 'bin'
    local_bin.mkdir(parents=True)
    custom    = tmp_path / 'custom-bin'
    custom.mkdir()
    project   = tmp_path / 'project'
    project.mkdir()

    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('PATH', f'{custom}:/usr/bin:{custom}:/bin:')

    material = antigravity_host.configuration_material(project, sidecar=False)
    server   = material[str(project.resolve() / '.agents' / 'plugins' / 'graphtraj' / 'mcp_config.json')][
        'mcpServers']['graphtraj']
    assert 'env' in server and 'PATH' in server['env']

    entries = server['env']['PATH'].split(os.pathsep)
    # Existing order is preserved and duplicates/empty entries are removed.
    assert entries[:3] == [str(custom), '/usr/bin', '/bin']
    assert len(entries) == len(set(os.path.normpath(entry) for entry in entries))
    # Existing ~/.local/bin is appended after existing entries.
    assert str(local_bin) in entries[3:]
    # Only existing directories from the standard POSIX list are appended.
    for standard in ('/opt/homebrew/bin', '/opt/homebrew/sbin', '/usr/local/bin'):
        assert (standard in entries) == Path(standard).is_dir()

    # Re-normalizing the produced PATH is strictly idempotent.
    monkeypatch.setenv('PATH', server['env']['PATH'])
    again = antigravity_host.configuration_material(project, sidecar=False)
    again_server = again[str(project.resolve() / '.agents' / 'plugins' / 'graphtraj' / 'mcp_config.json')][
        'mcpServers']['graphtraj']
    assert again_server['env']['PATH'] == server['env']['PATH']

    # If ~/.local/bin does not exist, it is NOT injected.
    empty_home = tmp_path / 'empty-home'
    empty_home.mkdir()
    monkeypatch.setenv('HOME', str(empty_home))
    monkeypatch.setenv('PATH', '/usr/bin:/bin')
    without_local = antigravity_host.configuration_material(project, sidecar=False)[
        str(project.resolve() / '.agents' / 'plugins' / 'graphtraj' / 'mcp_config.json')
    ]['mcpServers']['graphtraj']['env']['PATH'].split(os.pathsep)
    assert str(empty_home / '.local' / 'bin') not in without_local


def test_normalize_posix_path_skips_posix_injection_on_non_posix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-POSIX platforms return PATH unchanged without injecting POSIX directories."""
    monkeypatch.setattr(antigravity_host.os, 'name', 'nt')
    original = r'C:\Windows\System32;C:\Tools'
    assert antigravity_host.normalize_posix_path(original) == original


@pytest.mark.skipif(os.name != 'posix', reason='POSIX PATH normalization applies on POSIX only')
def test_serve_normalizes_process_path_even_under_trimmed_parent_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Antigravity host serve normalizes os.environ['PATH'] at startup even when started with /usr/bin:/bin."""
    project, home = graphtraj_project(tmp_path)
    local_bin     = home / '.local' / 'bin'
    local_bin.mkdir(parents=True)
    # Write a fake executable in ~/.local/bin to prove the served host can resolve it from normalized PATH.
    probe_out = tmp_path / 'observed-path.txt'
    wrapper   = tmp_path / 'serve_probe.py'
    wrapper.write_text(
        'import os, sys\n'
        'from pathlib import Path\n'
        'from graphtraj.runtimes.antigravity import host\n'
        'real_serve_mcp = host.serve_mcp\n'
        'def capture_serve_mcp(*args, **kwargs):\n'
        f'    Path({str(probe_out)!r}).write_text(os.environ.get("PATH", ""), encoding="utf-8")\n'
        '    return real_serve_mcp(*args, **kwargs)\n'
        'host.serve_mcp = capture_serve_mcp\n'
        'sys.argv = ["host", *sys.argv[1:]]\n'
        'host.main()\n',
        encoding='utf-8',
    )
    config_path = project / '.agents' / 'plugins' / 'graphtraj' / 'mcp_config.json'
    mcp_doc     = json.loads(config_path.read_text(encoding='utf-8'))
    entry       = mcp_doc['mcpServers']['graphtraj']
    entry['args'] = ['-P', str(wrapper), *entry['args'][entry['args'].index('serve'):]]
    config_path.write_text(json.dumps(mcp_doc), encoding='utf-8')

    host = StandInAntigravity(project, home, {}, PATH='/usr/bin:/bin')
    try:
        assert probe_out.is_file()
        served_entries = probe_out.read_text(encoding='utf-8').split(os.pathsep)
        assert served_entries[:2] == ['/usr/bin', '/bin']
        assert str(local_bin) in served_entries[2:]
    finally:
        host.end()


@pytest.mark.skipif(os.name != 'posix', reason='POSIX gh fallback applies on POSIX only')
def test_gh_api_falls_back_to_standard_posix_bin_dirs_when_path_is_trimmed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When PATH is trimmed to /usr/bin:/bin, gh_api finds executable gh in ~/.local/bin and standard POSIX dirs."""
    home      = tmp_path / 'home'
    local_bin = home / '.local' / 'bin'
    local_bin.mkdir(parents=True)
    fake_gh   = local_bin / 'gh'
    fake_gh.write_text(
        f'#!{sys.executable}\n'
        'import json, sys\n'
        'print(json.dumps({"ok": True, "argv": sys.argv[1:]}))\n',
        encoding='utf-8',
    )
    fake_gh.chmod(0o755)

    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('PATH', '/usr/bin:/bin')

    response = github_backup.gh_api('github.com', 'GET', 'repos/owner/repo/issues/1')
    assert response == {'ok': True, 'argv': ['api', '--hostname', 'github.com', '--method', 'GET',
                                             'repos/owner/repo/issues/1']}


def test_gh_api_raises_remote_error_when_gh_is_missing_everywhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When neither PATH nor standard POSIX directories hold gh, gh_api still raises RemoteError."""
    monkeypatch.setenv('PATH', '')
    monkeypatch.setattr(github_backup.shutil, 'which', lambda *args, **kwargs: None)

    def missing(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(2, 'No such file or directory', 'gh')

    monkeypatch.setattr(github_backup.subprocess, 'run', missing)
    with pytest.raises(github_backup.RemoteError, match='gh api GET repos/owner/repo/issues/1 failed'):
        github_backup.gh_api('github.com', 'GET', 'repos/owner/repo/issues/1')
