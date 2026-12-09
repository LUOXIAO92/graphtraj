"""Behavior tests for ``graphtraj runtimes`` and MCP ``project_runtimes``."""

from __future__ import annotations

import builtins
import io
import json
import os
from pathlib import Path
import stat
import sys
from typing import Any

from click.testing import CliRunner
import pytest
import yaml

from graftling.claude import write_adoption
from graphtraj.configuration.project_configuration import default_configuration_content
from graphtraj.configuration.runtime_probe import SUPPORTED_RUNTIMES, probe_runtimes
from graphtraj.execution.main_continuity import READ_FEATURES
from graphtraj.interfaces import mcp
from graphtraj.interfaces.cli.graphtraj import main
from graphtraj.runtimes.antigravity import host as antigravity_host
from graphtraj.runtimes.claude import host as claude_host
from graphtraj.runtimes.dsh import main_entry as dsh_main_entry


def _make_executable(path: Path, body: str = "#!/bin/sh\nexit 0\n") -> Path:
    """Create a small fake executable script at ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _snapshot_tree(root: Path) -> list[tuple[str, str, int | None, int | None]]:
    """Capture every path, kind, size, and mtime_ns under ``root``."""
    if not root.exists():
        return []
    entries: list[tuple[str, str, int | None, int | None]] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        st  = path.lstat()
        if stat.S_ISLNK(st.st_mode):
            entries.append((rel, "link", None, st.st_mtime_ns))
        elif stat.S_ISDIR(st.st_mode):
            entries.append((rel, "dir", None, st.st_mtime_ns))
        else:
            entries.append((rel, "file", st.st_size, st.st_mtime_ns))
    return entries


def _mcp_request(method: str, params: dict[str, Any]) -> dict[str, Any]:
    """Send one JSON-RPC request through the public MCP stdio server."""
    output = io.StringIO()
    mcp.serve(
        io.StringIO(
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}) + "\n"
        ),
        output,
    )
    return json.loads(output.getvalue())["result"]


@pytest.fixture(autouse=True)
def isolated_probe_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Redirect HOME and PATH into ``tmp_path`` so tests never touch the real home."""
    fake_home = tmp_path / "home"
    fake_bin  = tmp_path / "bin"
    fake_home.mkdir()
    fake_bin.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.setenv("PATH", str(fake_bin))
    for variable in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "PI_CODING_AGENT_DIR", "DSH_HOME"):
        monkeypatch.delenv(variable, raising=False)
    return {"home": fake_home, "bin": fake_bin}


def _install_fake_runtimes(fake_bin: Path, tmp_path: Path) -> dict[str, Path]:
    """Create fake executables for all 5 Runtimes and Pi/DSH prerequisites."""
    dsh_pkg_root = tmp_path / "dsh-pkg"
    (dsh_pkg_root / "bin").mkdir(parents=True)
    (dsh_pkg_root / "package.json").write_text(
        json.dumps({"name": "dsh", "version": "0.2.0-rc.5"}), encoding="utf-8",
    )
    dsh_real = _make_executable(dsh_pkg_root / "bin" / "dsh")
    dsh_link = fake_bin / "dsh"
    dsh_link.symlink_to(dsh_real)

    return {
        "agy":               _make_executable(fake_bin / "agy"),
        "claude":            _make_executable(fake_bin / "claude"),
        "codex":             _make_executable(fake_bin / "codex"),
        "dsh":               dsh_link,
        "pi":                _make_executable(fake_bin / "pi"),
        "srt":               _make_executable(fake_bin / "srt"),
        "node":              _make_executable(fake_bin / "node"),
        "graphtraj-mcp":     _make_executable(fake_bin / "graphtraj-mcp"),
        "graphtraj-session": _make_executable(fake_bin / "graphtraj-session"),
        "graphtraj":         _make_executable(fake_bin / "graphtraj"),
    }


def test_probe_empty_directory_with_missing_runtimes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty uninitialized directory with no installed Runtimes reports clean setup guides."""
    project = tmp_path / "empty-project"
    project.mkdir()

    monkeypatch.setattr(
        "graphtraj.configuration.runtime_probe.importlib.util.find_spec",
        lambda name: None if name == "agent_sandbox" else object(),
    )

    result = probe_runtimes(project)

    assert result["project"]["path"] == str(project.resolve())
    assert result["project"]["initialized"] is False
    assert result["project"]["config_valid"] is None
    assert result["project"]["configured_runtimes"] == []
    assert result["project"]["setup_command"] is not None
    assert tuple(result["runtimes"]) == SUPPORTED_RUNTIMES

    for name in SUPPORTED_RUNTIMES:
        entry = result["runtimes"][name]
        assert entry["machine"]["installed"] is False
        assert entry["machine"]["executable"] is None
        assert entry["machine"]["capabilities"]["main_host"] is True

    assert result["runtimes"]["antigravity"]["machine"]["login_detected"] == "managed_by_client"
    assert result["runtimes"]["dsh"]["machine"]["login_detected"] == "managed_by_client"
    assert result["runtimes"]["claude"]["machine"]["login_detected"] is False
    assert result["runtimes"]["codex"]["machine"]["login_detected"] is False
    assert result["runtimes"]["pi"]["machine"]["login_detected"] is False
    assert result["runtimes"]["pi"]["machine"]["prerequisites"]["sandbox_ready"] is False
    assert result["runtimes"]["pi"]["machine"]["prerequisites"]["agent_sandbox"] is False

    for name in ("antigravity", "claude", "codex", "dsh"):
        assert result["runtimes"][name]["project_integration"]["integrated"] is False
    pi_int = result["runtimes"]["pi"]["project_integration"]
    assert pi_int["integrated"] == "session_local"
    assert pi_int["extension_exists"] is True
    assert pi_int["extension_path"].endswith("extension.mjs")

    current_py = os.path.abspath(sys.executable)
    resolved_project = str(project.resolve())
    assert current_py in result["runtimes"]["antigravity"]["setup_guide"]["command"]
    assert resolved_project in result["runtimes"]["antigravity"]["setup_guide"]["command"]
    assert "--no-sidecar" in result["runtimes"]["antigravity"]["setup_guide"]["optional_without_sidecar"]
    claude_guide = result["runtimes"]["claude"]["setup_guide"]
    assert "claude-host" in claude_guide["command"] and "--claude" in claude_guide["command"]
    assert resolved_project in claude_guide["command"]
    assert current_py in claude_guide["legacy_command"]
    assert resolved_project in claude_guide["legacy_command"]
    assert "[mcp_servers.graphtraj]" in result["runtimes"]["codex"]["setup_guide"]["config_toml_snippet"]
    assert resolved_project in result["runtimes"]["codex"]["setup_guide"]["config_toml_snippet"]
    assert "bind-finalize" in result["runtimes"]["codex"]["setup_guide"]["bind_finalize_command"]
    assert current_py in result["runtimes"]["dsh"]["setup_guide"]["patch_command"]
    assert resolved_project in result["runtimes"]["dsh"]["setup_guide"]["patch_command"]
    assert pi_int["extension_path"] in result["runtimes"]["pi"]["setup_guide"]["command"]


def test_probe_installed_executables_claude_native_fallback_and_windows_limits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    isolated_probe_environment: dict[str, Path],
) -> None:
    """Installed binaries, Claude's ~/.local/bin fallback, and Windows limits are reported accurately."""
    project   = tmp_path / "proj"
    project.mkdir()
    fake_home = isolated_probe_environment["home"]
    fake_bin  = isolated_probe_environment["bin"]

    installed = _install_fake_runtimes(fake_bin, tmp_path)
    # Remove claude from PATH and put it at ~/.local/bin/claude to verify fallback lookup.
    installed["claude"].unlink()
    native_claude = _make_executable(fake_home / ".local" / "bin" / "claude")

    monkeypatch.setattr(
        "graphtraj.configuration.runtime_probe.importlib.util.find_spec",
        lambda name: object() if name == "agent_sandbox" else None,
    )

    result = probe_runtimes(project)

    assert result["runtimes"]["antigravity"]["machine"]["installed"] is True
    assert result["runtimes"]["antigravity"]["machine"]["executable"] == str(installed["agy"])
    assert result["runtimes"]["claude"]["machine"]["installed"] is True
    assert result["runtimes"]["claude"]["machine"]["executable"] == str(native_claude)
    assert result["runtimes"]["claude"]["machine"]["executables"] == [str(native_claude)]
    assert "--claude" not in result["runtimes"]["claude"]["setup_guide"]["command"]
    assert result["runtimes"]["codex"]["machine"]["installed"] is True
    assert result["runtimes"]["dsh"]["machine"]["installed"] is True
    assert result["runtimes"]["dsh"]["machine"]["prerequisites"]["version_supported"] is True
    assert result["runtimes"]["pi"]["machine"]["installed"] is True
    assert result["runtimes"]["pi"]["machine"]["prerequisites"]["sandbox_ready"] is True

    # Simulate native Windows platform limits without running on Windows.
    monkeypatch.setattr("graphtraj.configuration.runtime_probe._is_windows", lambda: True)
    win_result = probe_runtimes(project)
    assert win_result["runtimes"]["pi"]["machine"]["capabilities"]["child_runtime"] is False
    assert win_result["runtimes"]["pi"]["machine"]["prerequisites"]["sandbox_ready"] is False
    assert win_result["runtimes"]["pi"]["machine"]["prerequisites"]["platform_note"] is not None
    assert win_result["runtimes"]["claude"]["machine"]["capabilities"]["child_runtime"] is False
    assert win_result["runtimes"]["antigravity"]["machine"]["prerequisites"]["sidecar_supported"] is False


def test_probe_integrated_project_and_stale_interpreter_detection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    isolated_probe_environment: dict[str, Path],
) -> None:
    """Integrated host files report clean; stale/missing interpreter paths trigger warnings."""
    project   = tmp_path / "integrated-project"
    project.mkdir()
    fake_home = isolated_probe_environment["home"]
    fake_bin  = isolated_probe_environment["bin"]

    installed  = _install_fake_runtimes(fake_bin, tmp_path)
    current_py = os.path.abspath(sys.executable)

    # 1. Initialize .graphtraj config.yml + roles.yml (inline + connection-backed roles).
    gt_dir = project / ".graphtraj"
    gt_dir.mkdir()
    (gt_dir / "config.yml").write_text(
        default_configuration_content(project, project), encoding="utf-8",
    )
    (gt_dir / "roles.yml").write_text(
        yaml.safe_dump({
            "roles": {
                "coder":    {"runtime": "codex", "model": "gpt-5"},
                "explorer": {"connection": "my-pi/deepseek/chat"},
            },
        }),
        encoding="utf-8",
    )
    conn_path = fake_home / ".graphtraj" / "connections.yml"
    conn_path.parent.mkdir(parents=True)
    conn_path.write_text(
        yaml.safe_dump({
            "version": 1,
            "runtimes": {
                "my-pi": {
                    "runtime": "pi",
                    "providers": {
                        "deepseek": {
                            "api_key_env": "TEST_PROBE_PI_KEY",
                            "models": {"chat": {"id": "deepseek-chat", "source": "manual"}},
                        },
                    },
                },
            },
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("TEST_PROBE_PI_KEY", "super-secret-token-never-leaked")

    # 2. Generate real Antigravity, Claude, and DSH host integration files.
    write_adoption(antigravity_host.configuration_material(project))
    write_adoption(claude_host.adoption_material(project, installed["claude"]))

    dsh_patch = project / ".graphtraj" / "dsh-main.patch.yml"
    dsh_patch.write_text(
        yaml.safe_dump(dsh_main_entry.main_patch(Path(current_py)), sort_keys=False),
        encoding="utf-8",
    )

    # 3. Write Codex project config.toml using the probe's own setup_guide snippet so it
    # matches whether graphtraj-mcp sits beside sys.executable or only on PATH, plus
    # hooks.json and user ~/.codex/config.toml project entry.
    codex_dir = project / ".codex"
    codex_dir.mkdir()
    codex_snippet = probe_runtimes(project)["runtimes"]["codex"]["setup_guide"]["config_toml_snippet"]
    (codex_dir / "config.toml").write_text(codex_snippet, encoding="utf-8")
    (codex_dir / "hooks.json").write_text(
        json.dumps({
            "hooks": {
                "SessionStart": [{"hooks": [{"type": "command", "command": f"{current_py} -m graphtraj.runtimes.codex.stop_hook"}]}],
                "Stop": [{"hooks": [{"type": "command", "command": f"{current_py} -m graphtraj.runtimes.codex.stop_hook"}]}],
            }
        }),
        encoding="utf-8",
    )
    user_codex = fake_home / ".codex"
    user_codex.mkdir()
    (user_codex / "config.toml").write_text(
        f"[projects.{json.dumps(str(project.resolve()))}]\ntrust_level = \"trusted\"\n",
        encoding="utf-8",
    )

    # Probe the clean integrated project.
    clean = probe_runtimes(project)

    assert clean["project"]["initialized"] is True
    assert clean["project"]["config_valid"] is True
    assert clean["project"]["configured_runtimes"] == ["codex", "pi"]
    assert clean["project"]["configured_roles"] == {"coder": "codex", "explorer": "pi"}
    assert clean["project"]["setup_command"] is None
    assert clean["project"]["warnings"] == []

    # Secret env value must never appear anywhere in output, while login_detected is True.
    assert clean["runtimes"]["pi"]["machine"]["login_detected"] is True
    assert "super-secret-token-never-leaked" not in yaml.safe_dump(clean)

    for name in ("antigravity", "claude", "codex", "dsh"):
        integration = clean["runtimes"][name]["project_integration"]
        assert integration["integrated"] is True, (name, integration)
        assert integration["warnings"] == [], (name, integration)

    assert clean["runtimes"]["antigravity"]["project_integration"]["sidecar"]["enabled_in_config"] is True
    assert clean["runtimes"]["codex"]["project_integration"]["has_stop_hook"] is True
    assert clean["runtimes"]["codex"]["project_integration"]["user_config"]["has_project_entry"] is True

    # Now corrupt recorded interpreter paths across all 4 file-based Runtimes to stale/missing paths.
    missing_py     = "/nonexistent-old-venv/bin/python"
    other_existing = _make_executable(tmp_path / "other-venv" / "bin" / "python")

    agy_mcp_path = antigravity_host.plugin_directory(project) / "mcp_config.json"
    agy_mcp      = json.loads(agy_mcp_path.read_text(encoding="utf-8"))
    agy_mcp["mcpServers"]["graphtraj"]["command"] = missing_py
    agy_mcp_path.write_text(json.dumps(agy_mcp), encoding="utf-8")

    claude_mcp_path = project / ".mcp.json"
    claude_mcp_doc  = json.loads(claude_mcp_path.read_text(encoding="utf-8"))
    claude_mcp_doc["mcpServers"]["graphtraj"]["command"] = str(other_existing)
    claude_mcp_path.write_text(json.dumps(claude_mcp_doc), encoding="utf-8")

    claude_cfg_path = project / ".graphtraj" / "claude-host" / "config.json"
    claude_cfg_doc  = json.loads(claude_cfg_path.read_text(encoding="utf-8"))
    claude_cfg_doc["claude"] = "/nonexistent/bin/claude"
    claude_cfg_path.write_text(json.dumps(claude_cfg_doc), encoding="utf-8")

    (codex_dir / "config.toml").write_text(
        "[mcp_servers.graphtraj]\n"
        'command = "/nonexistent-old-venv/bin/graphtraj-mcp"\n'
        "args = []\n"
        f"cwd = {json.dumps(str(project.resolve()))}\n",
        encoding="utf-8",
    )
    (codex_dir / "hooks.json").write_text(
        json.dumps({
            "hooks": {
                "Stop": [{"hooks": [{"type": "command", "command": f"{missing_py} -m graphtraj.runtimes.codex.stop_hook"}]}],
            }
        }),
        encoding="utf-8",
    )

    dsh_patch.write_text(
        yaml.safe_dump(dsh_main_entry.main_patch(Path(missing_py)), sort_keys=False),
        encoding="utf-8",
    )

    stale = probe_runtimes(project)

    agy_int = stale["runtimes"]["antigravity"]["project_integration"]
    assert agy_int["integrated"] is False
    assert agy_int["files"]["mcp_config_json"]["python"]["stale"] is True
    assert agy_int["files"]["mcp_config_json"]["python"]["exists"] is False
    assert agy_int["warnings"]

    claude_int = stale["runtimes"]["claude"]["project_integration"]
    assert claude_int["integrated"] is False
    assert claude_int["files"]["mcp_json"]["python"]["exists"] is True
    assert claude_int["files"]["mcp_json"]["python"]["matches_current"] is False
    assert claude_int["files"]["mcp_json"]["python"]["stale"] is True
    assert claude_int["files"]["host_config_json"]["claude_executable"]["stale"] is True
    assert len(claude_int["warnings"]) >= 2

    codex_int = stale["runtimes"]["codex"]["project_integration"]
    assert codex_int["integrated"] is False
    assert codex_int["project_config"]["command"]["stale"] is True
    assert codex_int["project_hooks"]["python"]["stale"] is True
    assert len(codex_int["warnings"]) >= 2

    dsh_int = stale["runtimes"]["dsh"]["project_integration"]
    assert dsh_int["integrated"] is False
    assert dsh_int["python"]["stale"] is True
    assert dsh_int["warnings"]


def _desktop_claude(home: Path, slot: str) -> Path:
    """Create a fake macOS Claude Desktop App binary in ``slot`` under ``home``."""
    return _make_executable(
        home / "Library" / "Application Support" / "Claude" / "claude-code-fixed" / slot
        / "claude.app" / "Contents" / "MacOS" / "claude"
    )


@pytest.mark.parametrize("binding", ("desktop", "cli-and-desktop"))
def test_probe_accepts_desktop_app_and_several_claude_executables(
    tmp_path: Path,
    isolated_probe_environment: dict[str, Path],
    binding: str,
) -> None:
    """A host configuration naming found Desktop App or CLI+Desktop executables is current."""
    project  = tmp_path / "claude-project"
    project.mkdir()
    cli      = _make_executable(isolated_probe_environment["bin"] / "claude")
    desktop  = _desktop_claude(isolated_probe_environment["home"], "2.1.0")
    recorded = [desktop] if binding == "desktop" else [cli, desktop]
    write_adoption(claude_host.adoption_material(project, recorded))

    claude = probe_runtimes(project)["runtimes"]["claude"]

    assert claude["machine"]["executables"] == [str(cli), str(desktop)]
    integration = claude["project_integration"]
    checked     = integration["files"]["host_config_json"]["claude_executable"]
    assert integration["files"]["host_config_json"]["valid"] is True
    assert checked["exists"] is True
    assert checked["stale"] is False
    assert checked["matches_current"] is True
    assert [entry["path"] for entry in checked["executables"]] == [str(path) for path in recorded]
    assert integration["warnings"] == []
    assert integration["integrated"] is True
    assert "--claude" not in claude["setup_guide"]["command"]


def test_probe_accepts_a_desktop_app_binding_after_its_slot_rotates(
    tmp_path: Path,
    isolated_probe_environment: dict[str, Path],
) -> None:
    """A recorded Desktop App slot replaced by another slot of the same App is still current."""
    project  = tmp_path / "claude-project"
    project.mkdir()
    old_slot = _desktop_claude(isolated_probe_environment["home"], "old")
    write_adoption(claude_host.adoption_material(project, [old_slot]))
    old_slot.unlink()
    current  = _desktop_claude(isolated_probe_environment["home"], "new")

    claude = probe_runtimes(project)["runtimes"]["claude"]

    assert claude["machine"]["executables"] == [str(current)]
    integration = claude["project_integration"]
    checked     = integration["files"]["host_config_json"]["claude_executable"]
    assert checked["stale"] is False
    assert checked["matches_current"] is True
    assert checked["executables"][0]["exists"] is False
    assert checked["executables"][0]["current_slot"] == str(current)
    assert integration["warnings"] == []
    assert integration["integrated"] is True


@pytest.mark.parametrize("cli_installed", (False, True))
def test_probe_warns_when_no_recorded_claude_executable_remains(
    tmp_path: Path,
    isolated_probe_environment: dict[str, Path],
    cli_installed: bool,
) -> None:
    """A Desktop App binding with no slot left is stale and named in a warning, a CLI notwithstanding."""
    project  = tmp_path / "claude-project"
    project.mkdir()
    old_slot = _desktop_claude(isolated_probe_environment["home"], "old")
    write_adoption(claude_host.adoption_material(project, [old_slot]))
    old_slot.unlink()
    if cli_installed:
        _make_executable(isolated_probe_environment["bin"] / "claude")

    claude = probe_runtimes(project)["runtimes"]["claude"]

    integration = claude["project_integration"]
    checked     = integration["files"]["host_config_json"]["claude_executable"]
    assert checked["exists"] is False
    assert checked["stale"] is True
    assert integration["integrated"] is False
    assert any(str(old_slot) in warning for warning in integration["warnings"])


def test_cli_and_mcp_project_runtimes_parity_and_workspace_boundary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI ``graphtraj runtimes`` and MCP ``project_runtimes`` return the same document."""
    workspace = tmp_path / "workspace"
    subproj   = workspace / "sub"
    outside   = tmp_path / "outside"
    subproj.mkdir(parents=True)
    outside.mkdir()

    assert "project_runtimes" in READ_FEATURES

    monkeypatch.chdir(workspace)

    # MCP discovery and description include project_runtimes.
    discovered = _mcp_request("tools/call", {
        "name":      "tasks",
        "arguments": {"action": "discover"},
    })["structuredContent"]["features"]
    assert "project_runtimes" in {item["feature"] for item in discovered}

    schema_reply = _mcp_request("tools/call", {
        "name":      "tasks",
        "arguments": {"action": "describe", "feature": "project_runtimes", "schema": True},
    })["structuredContent"]
    assert set(schema_reply["input_schema"]["properties"]) == {"project"}

    # Default directory: CLI and MCP agree exactly.
    mcp_default = _mcp_request("tools/call", {
        "name":      "tasks",
        "arguments": {"action": "execute", "feature": "project_runtimes", "arguments": {}},
    })
    assert mcp_default["isError"] is False

    cli_default = CliRunner().invoke(main, ["runtimes"])
    assert cli_default.exit_code == 0, cli_default.stderr
    assert yaml.safe_load(cli_default.stdout) == mcp_default["structuredContent"]

    # Subdirectory inside workspace: allowed by both MCP and CLI.
    mcp_sub = _mcp_request("tools/call", {
        "name":      "tasks",
        "arguments": {"action": "execute", "feature": "project_runtimes", "arguments": {"project": "sub"}},
    })
    assert mcp_sub["isError"] is False
    assert mcp_sub["structuredContent"]["project"]["path"] == str(subproj.resolve())

    cli_sub = CliRunner().invoke(main, ["runtimes", "--project", str(subproj)])
    assert cli_sub.exit_code == 0, cli_sub.stderr
    assert yaml.safe_load(cli_sub.stdout) == mcp_sub["structuredContent"]

    # Directory outside server cwd: MCP refuses, while CLI --project allows it.
    mcp_outside = _mcp_request("tools/call", {
        "name":      "tasks",
        "arguments": {"action": "execute", "feature": "project_runtimes", "arguments": {"project": str(outside)}},
    })
    assert mcp_outside["isError"] is True

    cli_outside = CliRunner().invoke(main, ["runtimes", "--project", str(outside)])
    assert cli_outside.exit_code == 0, cli_outside.stderr
    assert yaml.safe_load(cli_outside.stdout)["project"]["path"] == str(outside.resolve())


def test_probe_zero_writes_and_zero_credential_reads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    isolated_probe_environment: dict[str, Path],
) -> None:
    """Probing writes zero files and never opens or reads credential marker files."""
    project   = tmp_path / "readonly-project"
    project.mkdir()
    fake_home = isolated_probe_environment["home"]

    credential_files = [
        fake_home / ".codex" / "auth.json",
        fake_home / ".claude" / ".credentials.json",
        fake_home / ".claude.json",
        fake_home / ".pi" / "agent" / "auth.json",
        fake_home / ".dsh" / ".credentials.yaml",
    ]
    secret_payload = "TOP_SECRET_CREDENTIAL_CONTENT_DO_NOT_READ"
    for path in credential_files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secret_payload, encoding="utf-8")

    protected = {path.resolve() for path in credential_files}
    opened_credentials: list[str] = []

    real_builtin_open = builtins.open
    real_path_open    = Path.open
    real_read_text    = Path.read_text
    real_read_bytes   = Path.read_bytes

    def _guard_path(candidate: Any) -> None:
        if isinstance(candidate, (str, os.PathLike)):
            try:
                resolved = Path(candidate).resolve()
            except (OSError, ValueError):
                return
            if resolved in protected:
                opened_credentials.append(str(resolved))
                raise AssertionError(f"Credential file was opened or read: {resolved}")

    def guarded_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        _guard_path(file)
        return real_builtin_open(file, *args, **kwargs)

    def guarded_path_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        _guard_path(self)
        return real_path_open(self, *args, **kwargs)

    def guarded_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        _guard_path(self)
        return real_read_text(self, *args, **kwargs)

    def guarded_read_bytes(self: Path, *args: Any, **kwargs: Any) -> bytes:
        _guard_path(self)
        return real_read_bytes(self, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(Path, "open", guarded_path_open)
    monkeypatch.setattr(Path, "read_text", guarded_read_text)
    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)

    project_before = _snapshot_tree(project)
    home_before    = _snapshot_tree(fake_home)

    monkeypatch.chdir(project)
    cli_res = CliRunner().invoke(main, ["runtimes"])
    assert cli_res.exit_code == 0, cli_res.stderr
    cli_doc = yaml.safe_load(cli_res.stdout)

    mcp_res = _mcp_request("tools/call", {
        "name":      "tasks",
        "arguments": {"action": "execute", "feature": "project_runtimes", "arguments": {}},
    })
    assert mcp_res["isError"] is False

    # Zero writes to both project and fake HOME.
    assert _snapshot_tree(project) == project_before
    assert _snapshot_tree(fake_home) == home_before

    # Zero credential opens or content leaks, while login existence is detected.
    assert opened_credentials == []
    assert secret_payload not in cli_res.stdout
    assert cli_doc["runtimes"]["codex"]["machine"]["login_detected"] is True
    assert cli_doc["runtimes"]["claude"]["machine"]["login_detected"] is True
    assert cli_doc["runtimes"]["pi"]["machine"]["login_detected"] is True
    assert cli_doc["runtimes"]["antigravity"]["machine"]["login_detected"] == "managed_by_client"
    assert cli_doc["runtimes"]["dsh"]["machine"]["login_detected"] == "managed_by_client"


def test_probe_handles_unreadable_credentials_core_layout_and_missing_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    isolated_probe_environment: dict[str, Path],
) -> None:
    """Mode-000 credential markers still detect via stat; core layout and missing dirs work."""
    project   = tmp_path / "core-project"
    core_dir  = project / ".graphtraj" / "core"
    core_dir.mkdir(parents=True)
    (core_dir / "config.yml").write_text(
        default_configuration_content(project, project), encoding="utf-8",
    )
    (core_dir / "roles.yml").write_text(
        yaml.safe_dump({"roles": {"lead": {"runtime": "antigravity", "model": "example-model"}}}),
        encoding="utf-8",
    )

    fake_home  = isolated_probe_environment["home"]
    codex_auth = fake_home / ".codex" / "auth.json"
    codex_auth.parent.mkdir(parents=True, exist_ok=True)
    codex_auth.write_text("unreadable-secret", encoding="utf-8")
    if os.name != "nt":
        codex_auth.chmod(0o000)

    try:
        result = probe_runtimes(project)
    finally:
        if os.name != "nt":
            codex_auth.chmod(0o600)

    assert result["project"]["initialized"] is True
    assert result["project"]["config_path"].endswith(".graphtraj/core/config.yml")
    assert result["project"]["roles_path"].endswith(".graphtraj/core/roles.yml")
    assert result["project"]["configured_runtimes"] == ["antigravity"]
    assert result["runtimes"]["codex"]["machine"]["login_detected"] is True

    missing_dir = tmp_path / "does-not-exist"
    cli_missing = CliRunner().invoke(main, ["runtimes", "--project", str(missing_dir)])
    assert cli_missing.exit_code == 1
    assert "does not exist" in cli_missing.stderr

    monkeypatch.chdir(tmp_path)
    mcp_missing = _mcp_request("tools/call", {
        "name":      "tasks",
        "arguments": {"action": "execute", "feature": "project_runtimes", "arguments": {"project": "does-not-exist"}},
    })
    assert mcp_missing["isError"] is True
