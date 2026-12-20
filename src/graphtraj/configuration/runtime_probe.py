"""Read-only probe of local Agent Runtimes and project integration state.

This module inspects machine availability, project-level host/hook/MCP
integration, stale interpreter paths, and ready-to-run setup instructions
for all five supported GraphTraj Runtimes (``antigravity``, ``claude``,
``codex``, ``dsh``, ``pi``).

Hard guarantees
---------------
- Zero filesystem writes (never creates directories, locks, or files).
- Zero network calls, model sessions, or Runtime subprocess launches.
- Zero credential content reads: native login markers (such as ``auth.json``
  and ``.credentials.json``) are checked with ``Path.is_file()`` only, and
  declared credential environment variables are checked for presence only.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tomllib
from typing import Any, Mapping

import yaml

from graftling.antigravity import default_gemini_config_dir, sidecar_id
from graftling.claude import claude_executables, configured_claude
from graftling.dsh import dsh_version_refusal
from graphtraj.configuration.project_configuration import (
    ProjectConfigurationError,
    configuration_exists,
    configuration_file,
    load_project_configuration,
)
from graphtraj.configuration.project_roles import (
    ProjectRolesError,
    load_project_roles,
    roles_exist,
    roles_file,
)
from graphtraj.configuration.runtime_connections import (
    connections_file,
    read_catalog,
)
from graphtraj.runtimes import pi as pi_runtime
from graphtraj.runtimes.antigravity import finalize as antigravity_finalize
from graphtraj.runtimes.antigravity import host as antigravity_host
from graphtraj.runtimes.claude import finalize as claude_finalize
from graphtraj.runtimes.claude import mcp as claude_mcp
from graphtraj.runtimes.dsh import main_entry as dsh_main_entry


SUPPORTED_RUNTIMES = ("antigravity", "claude", "codex", "dsh", "pi")
CODEX_STOP_HOOK_MODULE = "graphtraj.runtimes.codex.stop_hook"
CLAUDE_HOST_CONFIG     = Path(".graphtraj") / "claude-host" / "config.json"
CLAUDE_PLUGIN_RELATIVE = Path(".claude") / "skills" / "graphtraj-claude-host"
DSH_PATCH_RELATIVE     = Path(".graphtraj") / "dsh-main.patch.yml"


def _is_windows() -> bool:
    """Return whether the probe is running on native Windows."""
    return os.name == "nt"


def _quote_arg(value: str) -> str:
    """Quote one shell argument for the current platform."""
    if _is_windows():
        return subprocess.list2cmdline([value])
    return shlex.quote(value)


def _current_python() -> str:
    """Return the active interpreter path without resolving venv symlinks."""
    # Keep abspath rather than resolve(): a venv's python links to base Python,
    # and only the venv path imports this GraphTraj installation.
    return os.path.abspath(sys.executable)


def _sibling_or_path_command(name: str) -> str | None:
    """Locate an installed GraphTraj script beside ``sys.executable`` or on PATH."""
    candidates = (name + ".exe", name) if _is_windows() else (name,)
    bin_dir    = Path(_current_python()).parent
    for candidate in candidates:
        sibling = bin_dir / candidate
        if sibling.is_file() and os.access(sibling, os.X_OK):
            return str(sibling)
    for candidate in candidates:
        found = shutil.which(candidate)
        if found is not None:
            return found
    return None


def _is_executable_file(path: Path) -> bool:
    """Return whether ``path`` is an existing executable regular file."""
    return path.is_file() and os.access(path, os.X_OK)


def _safe_resolve(value: object) -> Path | None:
    """Resolve a path string without raising on malformed values."""
    if not isinstance(value, str) or not value or "\x00" in value:
        return None
    try:
        return Path(value).resolve()
    except (OSError, ValueError):
        return None


def _check_executable(
    recorded: object,
    expected: str | None,
    *,
    allow_bare_name: bool = False,
) -> dict[str, Any]:
    """Evaluate a recorded executable path against disk and the current environment.

    Parameters
    ----------
    recorded
        Raw command or interpreter string read from a configuration file.
    expected
        Current environment path (for example ``sys.executable`` or
        ``graphtraj-mcp``), or ``None`` when unavailable.
    allow_bare_name
        When ``True``, a bare command name such as ``graphtraj-mcp`` is
        resolved via ``PATH`` instead of being treated as missing.
    """
    if not isinstance(recorded, str) or not recorded.strip():
        return {
            "recorded":        None,
            "exists":          False,
            "matches_current": False,
            "stale":           True,
        }

    path = Path(recorded)
    if path.is_absolute():
        exists   = _is_executable_file(path)
        resolved = os.path.abspath(recorded)
    elif allow_bare_name and len(path.parts) == 1:
        found    = shutil.which(recorded)
        exists   = found is not None
        resolved = os.path.abspath(found) if found is not None else None
    else:
        exists   = False
        resolved = None

    matches = (
        resolved is not None
        and expected is not None
        and resolved == os.path.abspath(expected)
    )
    return {
        "recorded":        recorded,
        "exists":          exists,
        "matches_current": matches,
        "stale":           (not exists) or (expected is not None and not matches),
    }


def _first_command_token(command: object, *, posix: bool | None = None) -> str | None:
    """Extract the leading executable token from a shell command string."""
    if not isinstance(command, str) or not command.strip():
        return None
    use_posix = (not _is_windows()) if posix is None else posix
    try:
        tokens = shlex.split(command, posix=use_posix)
    except ValueError:
        tokens = command.split()
    if not tokens:
        return None
    token = tokens[0]
    if not use_posix and len(token) >= 2 and token[0] == token[-1] and token[0] in {'"', "'"}:
        token = token[1:-1]
    return token


def _read_json_object(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read a JSON object from ``path``, returning ``(data, error_message)``."""
    if not path.is_file():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as error:
        return None, f"{path}: unreadable JSON ({error})"
    if not isinstance(data, dict):
        return None, f"{path}: expected a JSON object"
    return data, None


def _read_toml_object(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read a TOML table from ``path``, returning ``(data, error_message)``."""
    if not path.is_file():
        return None, None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        return None, f"{path}: unreadable TOML ({error})"
    if not isinstance(data, dict):
        return None, f"{path}: expected a TOML table"
    return data, None


def _read_connections_safely() -> tuple[dict[str, Any], bool, str | None]:
    """Read ``~/.graphtraj/connections.yml`` without creating files or raising."""
    path   = connections_file()
    exists = path.is_file()
    if not exists:
        return {"version": 1, "runtimes": {}}, False, None
    try:
        catalog, _ = read_catalog()
        return catalog, True, None
    except (OSError, ValueError, yaml.YAMLError) as error:
        return {"version": 1, "runtimes": {}}, True, f"{path}: {error}"


def _connections_for_runtime(
    catalog: Mapping[str, Any],
    runtime_name: str,
) -> dict[str, Mapping[str, Any]]:
    """Return configured ``connections.yml`` entries whose ``runtime`` matches."""
    entries = catalog.get("runtimes")
    if not isinstance(entries, Mapping):
        return {}
    return {
        name: entry
        for name, entry in entries.items()
        if isinstance(entry, Mapping) and entry.get("runtime") == runtime_name
    }


def _connection_has_env_key(entries: Mapping[str, Mapping[str, Any]]) -> bool:
    """Return whether any configured connection names a currently set env variable.

    Checks presence in ``os.environ`` as a boolean only; never returns or logs values.
    """
    for entry in entries.values():
        providers = entry.get("providers")
        if not isinstance(providers, Mapping):
            continue
        for provider in providers.values():
            if not isinstance(provider, Mapping):
                continue
            env_name = provider.get("api_key_env")
            if isinstance(env_name, str) and bool(os.environ.get(env_name)):
                return True
    return False


def _connection_homes(entries: Mapping[str, Mapping[str, Any]]) -> list[Path]:
    """Return configured absolute ``home`` directories from connection entries."""
    homes: list[Path] = []
    for entry in entries.values():
        home = entry.get("home")
        if isinstance(home, str) and home:
            homes.append(Path(home))
    return homes


DESKTOP_SLOTS_DIRECTORY = "claude-code-fixed"
DESKTOP_BINARY          = ("claude.app", "Contents", "MacOS", "claude")


def _desktop_slots_roots(path: Path) -> set[str]:
    """Return the ``claude-code-fixed`` directory of a Desktop App slot binary, as written and resolved.

    The macOS Claude Desktop App keeps its Claude Code at
    ``<dir>/claude-code-fixed/<slot>/claude.app/Contents/MacOS/claude``, and an
    App update can move it to another ``<slot>``. Each form of ``path`` (as
    written, and resolved) in that layout contributes the real path of its
    ``<dir>/claude-code-fixed``; any other path contributes nothing.
    """
    roots = set()
    for form in (path, _safe_resolve(str(path))):
        if form is None:
            continue
        parts = Path(os.path.normpath(form)).parts
        size  = len(DESKTOP_BINARY)
        if (
            len(parts) >= size + 3
            and parts[-size:] == DESKTOP_BINARY
            and parts[-size - 2] == DESKTOP_SLOTS_DIRECTORY
            and parts[-size - 1] not in (".", "..")
        ):
            roots.add(os.path.realpath(Path(*parts[:-size - 1])))
    return roots


def _check_claude_binding(value: object, discovered: list[Path]) -> dict[str, Any] | None:
    """Evaluate a host configuration's ``claude`` value against the Claude Code executables found.

    ``value`` is one absolute path or a list of them (``configured_claude``).
    Each recorded path is checked on disk and against ``discovered`` (the CLI
    and Desktop App executables ``claude_executables`` finds). A recorded path
    matches when it exists and is the same real file as one found, or when it
    is a Desktop App slot binary and one found is the same binary in a slot of
    the same ``claude-code-fixed`` directory: the host accepts that parent
    after an App update moves it, so the entry names it in ``current_slot``
    even though its own recorded file is gone. The binding is current when
    any entry matches; with nothing discovered, when any recorded file exists.
    Returns ``None`` for a malformed value.
    """
    try:
        recorded = configured_claude(value)
    except ValueError:
        return None
    found   = {_safe_resolve(str(path)) for path in discovered}
    entries = []
    for path in recorded:
        exists  = _is_executable_file(path)
        entry   = {"path": str(path), "exists": exists, "matches_current": None}
        if discovered:
            roots = _desktop_slots_roots(path)
            slot  = next(
                (other for other in discovered if roots & _desktop_slots_roots(other)), None,
            )
            same_file = exists and _safe_resolve(str(path)) in found
            entry["matches_current"] = same_file or slot is not None
            if slot is not None and not same_file:
                entry["current_slot"] = str(slot)
        entries.append(entry)
    exists  = any(entry["exists"] for entry in entries)
    matches = any(entry["matches_current"] for entry in entries) if discovered else None
    return {
        "recorded":        value,
        "exists":          exists,
        "matches_current": matches,
        "stale":           not matches if discovered else not exists,
        "executables":     entries,
    }


def _probe_project_status(
    project: Path,
    catalog: Mapping[str, Any],
    connections_warning: str | None,
    graphtraj_cmd: str,
) -> dict[str, Any]:
    """Summarize ``.graphtraj`` setup and ``roles.yml`` configuration for ``project``."""
    cfg_path   = configuration_file(project)
    cfg_exists = configuration_exists(project)
    cfg_valid: bool | None = None
    warnings: list[str]    = []

    if connections_warning is not None:
        warnings.append(connections_warning)

    if cfg_exists:
        try:
            load_project_configuration(project)
            cfg_valid = True
        except ProjectConfigurationError as error:
            cfg_valid = False
            warnings.append(str(error))

    r_path   = roles_file(project)
    r_exists = roles_exist(project)
    configured_roles: dict[str, str] = {}
    runtime_set: set[str]            = set()

    if r_exists:
        try:
            project_roles = load_project_roles(project)
        except ProjectRolesError as error:
            warnings.append(str(error))
        else:
            catalog_runtimes = catalog.get("runtimes")
            catalog_map      = catalog_runtimes if isinstance(catalog_runtimes, Mapping) else {}
            for role_ref, preset in sorted(project_roles.presets.items()):
                if preset.runtime:
                    runtime_name = preset.runtime
                elif preset.connection:
                    entry_name   = preset.connection.split("/", 1)[0]
                    entry        = catalog_map.get(entry_name)
                    runtime_name = (
                        entry.get("runtime")
                        if isinstance(entry, Mapping) and isinstance(entry.get("runtime"), str)
                        else "unresolved"
                    )
                    if runtime_name == "unresolved":
                        warnings.append(
                            f"Role '{role_ref}' references connection '{preset.connection}', "
                            "which is not present in ~/.graphtraj/connections.yml."
                        )
                else:
                    runtime_name = "unknown"
                configured_roles[role_ref] = runtime_name
                if runtime_name in SUPPORTED_RUNTIMES:
                    runtime_set.add(runtime_name)

    return {
        "path":                str(project),
        "initialized":         cfg_exists,
        "config_path":         str(cfg_path),
        "config_valid":        cfg_valid,
        "roles_path":          str(r_path),
        "roles_exists":        r_exists,
        "configured_runtimes": sorted(runtime_set),
        "configured_roles":    configured_roles,
        "setup_command":       (
            f"cd {_quote_arg(str(project))} && {_quote_arg(graphtraj_cmd)} setup"
            if not cfg_exists
            else None
        ),
        "warnings":            warnings,
    }


def _probe_antigravity(
    project: Path,
    current_python: str,
    catalog: Mapping[str, Any],
) -> dict[str, Any]:
    """Probe local availability and project integration for Google Antigravity."""
    executable  = shutil.which("agy")
    connections = _connections_for_runtime(catalog, "antigravity")

    windows     = _is_windows()
    machine = {
        "installed":              executable is not None,
        "executable":             executable,
        "prerequisites":          {
            "sidecar_supported": not windows,
            "platform_note": (
                "Antigravity managed Sidecar and agentapi handshake are unavailable on Windows."
                if windows
                else None
            ),
        },
        # agy manages its own login; GraphTraj never inspects or reads it.
        "login_detected":         "managed_by_client",
        "configured_connections": sorted(connections),
        "capabilities":           {"main_host": True, "child_runtime": True},
    }

    plugin_dir    = antigravity_host.plugin_directory(project)
    plugin_path   = plugin_dir / "plugin.json"
    mcp_path      = plugin_dir / "mcp_config.json"
    hooks_path    = plugin_dir / "hooks.json"
    config_path   = project / antigravity_host.CONFIG
    gemini_dir    = default_gemini_config_dir()
    sid           = sidecar_id(antigravity_host.PLUGIN, project)
    sidecar_path  = gemini_dir / "sidecars" / sid / "sidecar.json"
    gemini_config = gemini_dir / "config.json"
    warnings: list[str] = []

    plugin_doc, plugin_err = _read_json_object(plugin_path)
    if plugin_err:
        warnings.append(plugin_err)
    plugin_valid = (
        plugin_doc.get("name") == antigravity_host.PLUGIN
        if plugin_doc is not None
        else None
    )

    mcp_doc, mcp_err = _read_json_object(mcp_path)
    if mcp_err:
        warnings.append(mcp_err)
    mcp_servers = mcp_doc.get("mcpServers") if isinstance(mcp_doc, dict) else None
    gt_server   = (
        mcp_servers.get(claude_mcp.SERVER["name"])
        if isinstance(mcp_servers, dict)
        else None
    )
    has_mcp_server = isinstance(gt_server, dict)
    mcp_python     = (
        _check_executable(gt_server.get("command"), current_python)
        if has_mcp_server
        else None
    )
    if mcp_python is not None and mcp_python["stale"]:
        warnings.append(
            f"Antigravity mcp_config.json interpreter is stale or missing: {mcp_python['recorded']}"
        )

    hooks_doc, hooks_err = _read_json_object(hooks_path)
    if hooks_err:
        warnings.append(hooks_err)
    hook_group   = hooks_doc.get(antigravity_host.PLUGIN) if isinstance(hooks_doc, dict) else None
    stop_entries = hook_group.get("Stop") if isinstance(hook_group, dict) else None
    stop_command = None
    if isinstance(stop_entries, list):
        for entry in stop_entries:
            if (
                isinstance(entry, dict)
                and isinstance(entry.get("command"), str)
                and antigravity_finalize.HOOK_MODULE in entry["command"]
            ):
                stop_command = entry["command"]
                break
    has_stop_hook    = stop_command is not None
    stop_hook_python = (
        _check_executable(_first_command_token(stop_command), current_python)
        if has_stop_hook
        else None
    )
    if stop_hook_python is not None and stop_hook_python["stale"]:
        warnings.append(
            f"Antigravity hooks.json Stop hook interpreter is stale or missing: {stop_hook_python['recorded']}"
        )

    cfg_doc, cfg_err = _read_json_object(config_path)
    if cfg_err:
        warnings.append(cfg_err)
    cfg_valid   = None
    cwd_matches = None
    if cfg_doc is not None:
        cfg_valid = (
            set(cfg_doc) - {"checker"} == antigravity_host.CONFIG_KEYS
            and all(isinstance(cfg_doc[k], str) and os.path.isabs(cfg_doc[k]) for k in antigravity_host.CONFIG_KEYS)
        )
        if cfg_valid:
            cwd_matches = _safe_resolve(cfg_doc["cwd"]) == project
            if not cwd_matches:
                warnings.append(
                    f"Antigravity host config cwd ({cfg_doc['cwd']}) does not match project ({project})."
                )
        else:
            warnings.append(f"{config_path}: invalid Antigravity host configuration structure.")

    sidecar_doc, sidecar_err = _read_json_object(sidecar_path)
    if sidecar_err:
        warnings.append(sidecar_err)
    sidecar_python = (
        _check_executable(sidecar_doc.get("command"), current_python)
        if sidecar_doc is not None
        else None
    )
    if sidecar_python is not None and sidecar_python["stale"]:
        warnings.append(
            f"Antigravity sidecar.json interpreter is stale or missing: {sidecar_python['recorded']}"
        )

    gemini_doc, gemini_err = _read_json_object(gemini_config)
    if gemini_err:
        warnings.append(gemini_err)
    sidecars_map    = gemini_doc.get("sidecars") if isinstance(gemini_doc, dict) else None
    sidecar_entry   = sidecars_map.get(sid) if isinstance(sidecars_map, dict) else None
    sidecar_enabled = isinstance(sidecar_entry, dict) and sidecar_entry.get("enabled") is True

    integrated = bool(
        plugin_valid
        and has_mcp_server
        and has_stop_hook
        and cfg_valid
        and cwd_matches
        and mcp_python is not None
        and mcp_python["exists"]
        and stop_hook_python is not None
        and stop_hook_python["exists"]
    )

    project_integration = {
        "integrated": integrated,
        "plugin_dir": str(plugin_dir),
        "files":      {
            "plugin_json": {
                "path":   str(plugin_path),
                "exists": plugin_path.is_file(),
                "valid":  plugin_valid,
            },
            "mcp_config_json": {
                "path":                 str(mcp_path),
                "exists":               mcp_path.is_file(),
                "has_graphtraj_server": has_mcp_server,
                "python":               mcp_python,
            },
            "hooks_json": {
                "path":             str(hooks_path),
                "exists":           hooks_path.is_file(),
                "has_stop_hook":    has_stop_hook,
                "stop_hook_python": stop_hook_python,
            },
            "host_config_json": {
                "path":        str(config_path),
                "exists":      config_path.is_file(),
                "valid":       cfg_valid,
                "cwd_matches": cwd_matches,
            },
        },
        "sidecar": {
            "id":                    sid,
            "gemini_config_dir":     str(gemini_dir),
            "sidecar_json_path":     str(sidecar_path),
            "sidecar_json_exists":   sidecar_path.is_file(),
            "enabled_in_config":     sidecar_enabled,
            "python":                sidecar_python,
            "supported_on_platform": not windows,
        },
        "warnings": warnings,
    }

    py_arg      = _quote_arg(current_python)
    project_arg = _quote_arg(str(project))
    setup_guide = {
        "command": (
            f"{py_arg} -m {antigravity_host.HOST_MODULE} configuration "
            f"--project {project_arg} --write"
        ),
        "optional_without_sidecar": (
            f"{py_arg} -m {antigravity_host.HOST_MODULE} configuration "
            f"--project {project_arg} --no-sidecar --write"
        ),
        "first_open_steps": [
            f"Open {project} in Antigravity (e.g. run `agy` in {project}) and trust the workspace.",
            "Run `/plugin` and enable the `graphtraj` plugin.",
            "Run `/mcp` to load the `graphtraj` MCP tools (`subagents` and `tasks`).",
        ],
    }

    return {
        "machine":             machine,
        "project_integration": project_integration,
        "setup_guide":         setup_guide,
    }


def _claude_login_markers_exist(home: Path, explicit: bool) -> bool:
    """Return whether Claude native login marker files exist without reading them."""
    markers = (
        (home / ".credentials.json", home / ".claude.json")
        if explicit
        else (home / ".credentials.json", Path.home() / ".claude.json")
    )
    return any(marker.is_file() for marker in markers)


def _probe_claude(
    project: Path,
    current_python: str,
    graphtraj_cmd: str,
    catalog: Mapping[str, Any],
) -> dict[str, Any]:
    """Probe local availability and project integration for Claude Code.

    ``machine.executables`` lists every Claude Code CLI and macOS Desktop App
    executable found; ``machine.executable`` is the first of them.
    """
    discovered  = claude_executables()
    executable  = str(discovered[0]) if discovered else None
    connections = _connections_for_runtime(catalog, "claude")

    explicit_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    native_home  = Path(explicit_dir) if explicit_dir else Path.home() / ".claude"
    login_found  = (
        _claude_login_markers_exist(native_home, bool(explicit_dir))
        or _connection_has_env_key(connections)
        or any(_claude_login_markers_exist(home, True) for home in _connection_homes(connections))
    )

    windows = _is_windows()
    machine = {
        "installed":              executable is not None,
        "executable":             executable,
        "executables":            [str(path) for path in discovered],
        "prerequisites":          {
            "child_sandbox_supported": not windows,
            "platform_note": (
                "Claude Code children are unsupported on native Windows (no OS sandbox); "
                "use configuration --write for the Main host."
                if windows
                else None
            ),
        },
        "login_detected":         login_found,
        "configured_connections": sorted(connections),
        "capabilities":           {"main_host": True, "child_runtime": not windows},
    }

    mcp_path      = project / ".mcp.json"
    plugin_dir    = project / CLAUDE_PLUGIN_RELATIVE
    settings_path = project / ".claude" / "settings.local.json"
    config_path   = project / CLAUDE_HOST_CONFIG
    warnings: list[str] = []

    mcp_doc, mcp_err = _read_json_object(mcp_path)
    if mcp_err:
        warnings.append(mcp_err)
    mcp_servers    = mcp_doc.get("mcpServers") if isinstance(mcp_doc, dict) else None
    gt_server      = (
        mcp_servers.get(claude_mcp.SERVER["name"])
        if isinstance(mcp_servers, dict)
        else None
    )
    has_mcp_server = isinstance(gt_server, dict)
    mcp_python     = (
        _check_executable(gt_server.get("command"), current_python)
        if has_mcp_server
        else None
    )
    if mcp_python is not None and mcp_python["stale"]:
        warnings.append(
            f"Claude .mcp.json interpreter is stale or missing: {mcp_python['recorded']}"
        )

    plugin_complete = all(
        (plugin_dir / rel).is_file()
        for rel in (
            Path(".claude-plugin") / "plugin.json",
            Path("hooks") / "hooks.json",
            Path("hooks") / "host_context.mjs",
        )
    )

    settings_doc, settings_err = _read_json_object(settings_path)
    if settings_err:
        warnings.append(settings_err)
    env_map      = settings_doc.get("env") if isinstance(settings_doc, dict) else None
    has_host_env = (
        isinstance(env_map, dict)
        and isinstance(env_map.get("GRAFTLING_CLAUDE_HOST_PYTHON"), str)
        and isinstance(env_map.get("GRAFTLING_CLAUDE_HOST_CONFIG"), str)
    )
    env_python = (
        _check_executable(env_map.get("GRAFTLING_CLAUDE_HOST_PYTHON"), current_python)
        if isinstance(env_map, dict) and "GRAFTLING_CLAUDE_HOST_PYTHON" in env_map
        else None
    )
    if env_python is not None and env_python["stale"]:
        warnings.append(
            "Claude settings.local.json GRAFTLING_CLAUDE_HOST_PYTHON is stale or missing: "
            f"{env_python['recorded']}"
        )

    hooks_map    = settings_doc.get("hooks") if isinstance(settings_doc, dict) else None
    stop_entries = hooks_map.get("Stop") if isinstance(hooks_map, dict) else None
    stop_command = None
    if isinstance(stop_entries, list):
        for entry in stop_entries:
            if claude_finalize.is_hook_entry(entry):
                for item in entry.get("hooks", []):
                    if (
                        isinstance(item, dict)
                        and isinstance(item.get("command"), str)
                        and claude_finalize.HOOK_MODULE in item["command"]
                    ):
                        stop_command = item["command"]
                        break
            if stop_command is not None:
                break
    has_stop_hook = stop_command is not None
    # Claude hook commands always use POSIX-style quoting (even under Windows Bash).
    stop_hook_python = (
        _check_executable(_first_command_token(stop_command, posix=True), current_python)
        if has_stop_hook
        else None
    )
    if stop_hook_python is not None and stop_hook_python["stale"]:
        warnings.append(
            "Claude settings.local.json Stop hook interpreter is stale or missing: "
            f"{stop_hook_python['recorded']}"
        )

    cfg_doc, cfg_err = _read_json_object(config_path)
    if cfg_err:
        warnings.append(cfg_err)
    cfg_valid      = None
    cwd_matches    = None
    claude_checked = None
    if cfg_doc is not None:
        path_keys = ("root", "cwd", "channel_file")
        if (
            set(cfg_doc) == {*path_keys, "claude"}
            and all(isinstance(cfg_doc[k], str) and os.path.isabs(cfg_doc[k]) for k in path_keys)
        ):
            claude_checked = _check_claude_binding(cfg_doc["claude"], discovered)
        cfg_valid = claude_checked is not None
        if cfg_valid:
            cwd_matches = _safe_resolve(cfg_doc["cwd"]) == project
            if not cwd_matches:
                warnings.append(
                    f"Claude host config cwd ({cfg_doc['cwd']}) does not match project ({project})."
                )
            if claude_checked["stale"]:
                warnings.append(
                    "Claude host config executable is stale or missing: "
                    f"{cfg_doc['claude']} (Claude Code executables found: "
                    f"{', '.join(map(str, discovered)) or 'none'})"
                )
        else:
            warnings.append(f"{config_path}: invalid Claude host configuration structure.")

    integrated = bool(
        has_mcp_server
        and plugin_complete
        and has_host_env
        and has_stop_hook
        and cfg_valid
        and cwd_matches
        and mcp_python is not None
        and mcp_python["exists"]
        and env_python is not None
        and env_python["exists"]
        and stop_hook_python is not None
        and stop_hook_python["exists"]
        and claude_checked is not None
        # A rotated Desktop App slot is gone from disk but still accepted by the host.
        and (claude_checked["exists"] or claude_checked["matches_current"])
    )

    project_integration = {
        "integrated": integrated,
        "files":      {
            "mcp_json": {
                "path":                 str(mcp_path),
                "exists":               mcp_path.is_file(),
                "has_graphtraj_server": has_mcp_server,
                "python":               mcp_python,
            },
            "plugin_dir": {
                "path":     str(plugin_dir),
                "exists":   plugin_dir.is_dir(),
                "complete": plugin_complete,
            },
            "settings_local_json": {
                "path":             str(settings_path),
                "exists":           settings_path.is_file(),
                "has_host_env":     has_host_env,
                "has_stop_hook":    has_stop_hook,
                "env_python":       env_python,
                "stop_hook_python": stop_hook_python,
            },
            "host_config_json": {
                "path":              str(config_path),
                "exists":            config_path.is_file(),
                "valid":             cfg_valid,
                "cwd_matches":       cwd_matches,
                "claude_executable": claude_checked,
            },
        },
        "warnings": warnings,
    }

    py_arg      = _quote_arg(current_python)
    project_arg = _quote_arg(str(project))
    # Without --claude the command records every executable found; name one only when none is.
    claude_arg  = "" if discovered else " --claude <claude_path>"
    setup_guide = {
        "command": (
            f"{_quote_arg(graphtraj_cmd)} claude-host --project {project_arg}{claude_arg} --write"
        ),
        "legacy_command": (
            f"{py_arg} -m graphtraj.runtimes.claude.host configuration "
            f"--project {project_arg}{claude_arg} --write"
        ),
        "legacy_note": "The module entry remains compatible and runs the same configuration.",
        "first_open_steps": [
            "Restart the Claude Code CLI process, or quit and reopen the Claude Desktop App, "
            "so it loads `.mcp.json` and the plugin hooks; a new session tab is not enough.",
            f"Start `claude` (or open the project in the Claude Desktop App) from {project}.",
            f"Confirm Claude Code's folder trust prompt for {project}.",
            "Approve the project's `.mcp.json` `graphtraj` MCP server when prompted.",
        ],
    }

    return {
        "machine":             machine,
        "project_integration": project_integration,
        "setup_guide":         setup_guide,
    }


def _codex_mcp_entry_matches(entry: Mapping[str, Any]) -> bool:
    """Return whether one Codex ``mcp_servers`` table launches GraphTraj MCP."""
    command = entry.get("command")
    args    = entry.get("args")
    if isinstance(command, str) and Path(command).name in {"graphtraj-mcp", "graphtraj-mcp.exe"}:
        return True
    if isinstance(args, list) and "graphtraj.interfaces.mcp" in args:
        return True
    return False


def _inspect_codex_mcp_server(
    entry: Mapping[str, Any],
    current_python: str,
    current_mcp: str | None,
) -> dict[str, Any]:
    """Evaluate the command recorded in a Codex ``[mcp_servers.<name>]`` entry."""
    command = entry.get("command")
    args    = entry.get("args")
    if isinstance(args, list) and "graphtraj.interfaces.mcp" in args:
        return _check_executable(command, current_python, allow_bare_name=True)
    return _check_executable(command, current_mcp, allow_bare_name=True)


def _inspect_codex_hooks(
    hooks_path: Path,
    current_python: str,
) -> tuple[dict[str, Any], list[str]]:
    """Inspect a Codex ``hooks.json`` file for GraphTraj stop hooks."""
    warnings: list[str] = []
    doc, err = _read_json_object(hooks_path)
    if err:
        warnings.append(err)

    events_found: list[str] = []
    stop_command = None
    hooks_map    = doc.get("hooks") if isinstance(doc, dict) else None
    if isinstance(hooks_map, dict):
        for event_name in ("SessionStart", "Stop", "SessionEnd"):
            entries = hooks_map.get(event_name)
            if not isinstance(entries, list):
                continue
            for entry in entries:
                items = entry.get("hooks") if isinstance(entry, dict) else None
                if not isinstance(items, list):
                    continue
                for item in items:
                    cmd = item.get("command") if isinstance(item, dict) else None
                    if isinstance(cmd, str) and CODEX_STOP_HOOK_MODULE in cmd:
                        events_found.append(event_name)
                        if event_name == "Stop" or stop_command is None:
                            stop_command = cmd
                        break
                if event_name in events_found:
                    break

    has_stop_hook = "Stop" in events_found
    python_check  = (
        _check_executable(_first_command_token(stop_command), current_python)
        if stop_command is not None
        else None
    )
    if python_check is not None and python_check["stale"]:
        warnings.append(
            f"Codex {hooks_path} stop_hook interpreter is stale or missing: {python_check['recorded']}"
        )

    return {
        "path":          str(hooks_path),
        "exists":        hooks_path.is_file(),
        "has_stop_hook": has_stop_hook,
        "hook_events":   events_found,
        "python":        python_check,
    }, warnings


def _probe_codex(
    project: Path,
    current_python: str,
    current_mcp: str | None,
    graphtraj_cmd: str,
    catalog: Mapping[str, Any],
) -> dict[str, Any]:
    """Probe local availability and project integration for Codex."""
    executable  = shutil.which("codex")
    connections = _connections_for_runtime(catalog, "codex")
    codex_home  = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))

    # Existence check only; never open auth.json.
    login_found = (
        (codex_home / "auth.json").is_file()
        or _connection_has_env_key(connections)
        or any((home / "auth.json").is_file() for home in _connection_homes(connections))
    )

    machine = {
        "installed":              executable is not None,
        "executable":             executable,
        "prerequisites":          {},
        "login_detected":         login_found,
        "configured_connections": sorted(connections),
        "capabilities":           {"main_host": True, "child_runtime": True},
    }

    proj_config_path = project / ".codex" / "config.toml"
    proj_hooks_path  = project / ".codex" / "hooks.json"
    user_config_path = codex_home / "config.toml"
    user_hooks_path  = codex_home / "hooks.json"
    warnings: list[str] = []

    proj_toml, proj_err = _read_toml_object(proj_config_path)
    if proj_err:
        warnings.append(proj_err)
    proj_mcp_found   = False
    proj_mcp_command = None
    proj_cwd_matches = None
    if proj_toml is not None:
        servers = proj_toml.get("mcp_servers")
        if isinstance(servers, dict):
            candidates = (
                [servers["graphtraj"]]
                if isinstance(servers.get("graphtraj"), dict)
                else [item for item in servers.values() if isinstance(item, dict)]
            )
            for entry in candidates:
                if _codex_mcp_entry_matches(entry):
                    proj_mcp_found   = True
                    proj_mcp_command = _inspect_codex_mcp_server(entry, current_python, current_mcp)
                    recorded_cwd     = entry.get("cwd")
                    if isinstance(recorded_cwd, str) and recorded_cwd:
                        proj_cwd_matches = _safe_resolve(recorded_cwd) == project
                        if not proj_cwd_matches:
                            warnings.append(
                                f"Codex .codex/config.toml graphtraj cwd ({recorded_cwd}) "
                                f"does not match project ({project})."
                            )
                    else:
                        proj_cwd_matches = True
                    if proj_mcp_command["stale"]:
                        warnings.append(
                            "Codex .codex/config.toml graphtraj-mcp command is stale or missing: "
                            f"{proj_mcp_command['recorded']}"
                        )
                    break

    proj_hooks_info, proj_hooks_warnings = _inspect_codex_hooks(proj_hooks_path, current_python)
    warnings.extend(proj_hooks_warnings)

    # Read only user config.toml and hooks.json under CODEX_HOME; never touch auth.json or state DBs.
    user_toml, user_err = _read_toml_object(user_config_path)
    if user_err:
        warnings.append(user_err)
    user_project_entry = False
    user_mcp_for_proj  = False
    user_mcp_command   = None
    if user_toml is not None:
        projects_table = user_toml.get("projects")
        if isinstance(projects_table, dict):
            for key in projects_table:
                if _safe_resolve(key) == project:
                    user_project_entry = True
                    break
        servers = user_toml.get("mcp_servers")
        if isinstance(servers, dict):
            for entry in servers.values():
                if not isinstance(entry, dict) or not _codex_mcp_entry_matches(entry):
                    continue
                recorded_cwd = entry.get("cwd")
                if _safe_resolve(recorded_cwd) == project:
                    user_mcp_for_proj = True
                    user_mcp_command  = _inspect_codex_mcp_server(entry, current_python, current_mcp)
                    if user_mcp_command["stale"]:
                        warnings.append(
                            f"Codex user config.toml graphtraj-mcp command for {project} is stale or missing: "
                            f"{user_mcp_command['recorded']}"
                        )
                    break

    user_hooks_info, user_hooks_warnings = _inspect_codex_hooks(user_hooks_path, current_python)
    warnings.extend(user_hooks_warnings)

    mcp_ready = (
        (proj_mcp_found and proj_cwd_matches is not False and proj_mcp_command is not None and proj_mcp_command["exists"])
        or (user_mcp_for_proj and user_mcp_command is not None and user_mcp_command["exists"])
    )
    has_any_stop_hook = proj_hooks_info["has_stop_hook"] or user_hooks_info["has_stop_hook"]

    project_integration = {
        "integrated": mcp_ready,
        "project_config": {
            "path":              str(proj_config_path),
            "exists":            proj_config_path.is_file(),
            "has_graphtraj_mcp": proj_mcp_found,
            "cwd_matches":       proj_cwd_matches,
            "command":           proj_mcp_command,
        },
        "project_hooks": proj_hooks_info,
        "user_config": {
            "path":                          str(user_config_path),
            "exists":                        user_config_path.is_file(),
            "has_project_entry":             user_project_entry,
            "has_graphtraj_mcp_for_project": user_mcp_for_proj,
            "command":                       user_mcp_command,
        },
        "user_hooks":    user_hooks_info,
        "has_stop_hook": has_any_stop_hook,
        "warnings":      warnings,
    }

    mcp_cmd_text = current_mcp or "graphtraj-mcp"
    snippet      = (
        "[mcp_servers.graphtraj]\n"
        f"command = {json.dumps(mcp_cmd_text)}\n"
        "args = []\n"
        f"cwd = {json.dumps(str(project))}\n"
    )
    setup_guide = {
        "command":             (
            f"{_quote_arg(graphtraj_cmd)} setup --project {_quote_arg(str(project))} --host codex --yes"
        ),
        "config_toml_path":    str(proj_config_path),
        "config_toml_snippet": snippet,
        "bind_finalize_command": (
            f"{_quote_arg(graphtraj_cmd)} bind-finalize --summary-issue <reference>"
        ),
        "note": (
            "Run `graphtraj setup --host codex --yes` to idempotently merge "
            "[mcp_servers.graphtraj] into project .codex/config.toml and lifecycle "
            "hooks into project .codex/hooks.json; user-level ~/.codex/ is never "
            "modified automatically."
        ),
        "first_open_steps": [
            f"Run `graphtraj setup --project {project} --host codex --yes` (or review and add `[mcp_servers.graphtraj]` to {proj_config_path}).",
            f"Start `codex` in {project} and trust the project directory so Codex loads `.codex/config.toml` and `.codex/hooks.json`.",
            "Optionally run `graphtraj bind-finalize --summary-issue <reference>` to inspect or print standalone hook definitions.",
        ],
    }

    return {
        "machine":             machine,
        "project_integration": project_integration,
        "setup_guide":         setup_guide,
    }


def _probe_dsh(
    project: Path,
    current_python: str,
    catalog: Mapping[str, Any],
) -> dict[str, Any]:
    """Probe local availability and project integration for DeepSeek Harness (DSH)."""
    executable        = shutil.which("dsh")
    graphtraj_session = _sibling_or_path_command("graphtraj-session")
    connections       = _connections_for_runtime(catalog, "dsh")

    version_refusal = None
    if executable is not None:
        package_json    = Path(executable).resolve().parent.parent / "package.json"
        version_refusal = dsh_version_refusal(package_json)

    # DSH's own login files are managed by the client; only a configured api_key_env
    # in connections.yml can be checked statically without reading credentials.
    login_detected: bool | str = (
        True if _connection_has_env_key(connections) else "managed_by_client"
    )

    machine = {
        "installed":              executable is not None,
        "executable":             executable,
        "prerequisites":          {
            "graphtraj_session": graphtraj_session,
            "version_supported": executable is not None and version_refusal is None,
            "version_refusal":   version_refusal,
        },
        "login_detected":         login_detected,
        "configured_connections": sorted(connections),
        "capabilities":           {"main_host": True, "child_runtime": True},
    }

    patch_path       = project / DSH_PATCH_RELATIVE
    current_tool_mjs = str(Path(dsh_main_entry.__file__).with_name("tool.mjs"))
    warnings: list[str] = []

    patch_valid: bool | None        = None
    patch_python: dict[str, Any] | None = None
    patch_plugin: dict[str, Any] | None = None
    if patch_path.is_file():
        try:
            document = yaml.safe_load(patch_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError) as error:
            patch_valid = False
            warnings.append(f"{patch_path}: unreadable YAML ({error})")
        else:
            row = None
            if isinstance(document, list):
                for item in document:
                    inserts = item.get("insert") if isinstance(item, dict) else None
                    if not isinstance(inserts, list):
                        continue
                    for candidate in inserts:
                        if isinstance(candidate, dict) and candidate.get("id") == "graphtraj-main":
                            row = candidate
                            break
                    if row is not None:
                        break
            if row is None:
                patch_valid = False
                warnings.append(f"{patch_path}: missing graphtraj-main insert row.")
            else:
                patch_valid   = True
                config_section = row.get("config") if isinstance(row.get("config"), dict) else {}
                patch_python  = _check_executable(config_section.get("python"), current_python)
                if patch_python["stale"]:
                    warnings.append(
                        f"DSH patch python interpreter is stale or missing: {patch_python['recorded']}"
                    )
                recorded_plugin = row.get("name")
                plugin_exists   = isinstance(recorded_plugin, str) and Path(recorded_plugin).is_file()
                plugin_matches  = (
                    plugin_exists
                    and Path(recorded_plugin).resolve() == Path(current_tool_mjs).resolve()
                )
                patch_plugin = {
                    "recorded":        recorded_plugin if isinstance(recorded_plugin, str) else None,
                    "exists":          plugin_exists,
                    "matches_current": plugin_matches,
                    "stale":           (not plugin_exists) or (not plugin_matches),
                }
                if patch_plugin["stale"]:
                    warnings.append(
                        f"DSH patch plugin path is stale or missing: {patch_plugin['recorded']}"
                    )

    integrated = bool(
        patch_valid
        and patch_python is not None
        and patch_python["exists"]
        and patch_plugin is not None
        and patch_plugin["exists"]
    )

    project_integration = {
        "integrated":   integrated,
        "patch_path":   str(patch_path),
        "patch_exists": patch_path.is_file(),
        "valid":        patch_valid,
        "python":       patch_python,
        "plugin":       patch_plugin,
        "warnings":     warnings,
    }

    py_arg      = _quote_arg(current_python)
    project_arg = _quote_arg(str(project))
    patch_arg   = _quote_arg(str(patch_path))
    setup_guide = {
        "patch_command": (
            f"{py_arg} -m graphtraj.runtimes.dsh.main_entry patch --write {patch_arg}"
        ),
        "launch_command": (
            f"cd {project_arg} && dsh --profile <profile> --patch .graphtraj/dsh-main.patch.yml"
        ),
        "first_open_steps": [
            f"Generate {patch_path} with the patch command.",
            "Ensure `GRAFTLING_DSH_CONFIG` is unset and the selected DSH profile does not include `graftling-dsh`.",
            f"Start DSH from {project} with `--patch .graphtraj/dsh-main.patch.yml`.",
        ],
    }

    return {
        "machine":             machine,
        "project_integration": project_integration,
        "setup_guide":         setup_guide,
    }


def _probe_pi(
    project: Path,
    catalog: Mapping[str, Any],
) -> dict[str, Any]:
    """Probe local availability and session-local extension path for Pi."""
    windows       = _is_windows()
    executable    = shutil.which("pi")
    srt_path      = shutil.which("srt")
    node_path     = shutil.which("node")
    has_sandbox   = importlib.util.find_spec("agent_sandbox") is not None
    sandbox_ready = (not windows) and srt_path is not None and node_path is not None and has_sandbox
    connections   = _connections_for_runtime(catalog, "pi")

    pi_agent_dir = Path(os.environ.get("PI_CODING_AGENT_DIR") or (Path.home() / ".pi" / "agent"))
    # Existence check only; never open auth.json.
    login_found = (
        (pi_agent_dir / "auth.json").is_file()
        or _connection_has_env_key(connections)
        or any((home / "auth.json").is_file() for home in _connection_homes(connections))
    )

    machine = {
        "installed":              executable is not None,
        "executable":             executable,
        "prerequisites":          {
            "srt":           srt_path,
            "node":          node_path,
            "agent_sandbox": has_sandbox,
            "sandbox_ready": sandbox_ready,
            "platform_note": (
                "Pi children are unsupported on Windows (POSIX srt and agent_sandbox required)."
                if windows
                else None
            ),
        },
        "login_detected":         login_found,
        "configured_connections": sorted(connections),
        "capabilities":           {"main_host": True, "child_runtime": not windows},
    }

    extension_path   = Path(pi_runtime.__file__).with_name("extension.mjs")
    extension_exists = extension_path.is_file()
    warnings         = [] if extension_exists else [f"Pi extension not found at {extension_path}."]

    project_integration = {
        "integrated":       "session_local" if extension_exists else False,
        "extension_path":   str(extension_path),
        "extension_exists": extension_exists,
        "note": (
            "Pi uses session-local extension loading (`pi -e <extension.mjs>`) and writes no project files."
        ),
        "warnings":         warnings,
    }

    project_arg   = _quote_arg(str(project))
    extension_arg = _quote_arg(str(extension_path))
    setup_guide   = {
        "extension_path": str(extension_path),
        "command":        f"pi -e {extension_arg}",
        "launch_command": f"cd {project_arg} && pi -e {extension_arg}",
        "first_open_steps": [
            "Ensure neither `--agents-config` nor `GRAFTLING_CONNECTION` is set.",
            f"Launch Pi from {project} with `pi -e {extension_arg}`; loading the extension is Pi's native trust step.",
        ],
    }

    return {
        "machine":             machine,
        "project_integration": project_integration,
        "setup_guide":         setup_guide,
    }


def probe_runtimes(project: Path | None = None) -> dict[str, Any]:
    """Return a read-only structured probe of all supported Agent Runtimes.

    Parameters
    ----------
    project
        Target project directory; defaults to the current working directory.
        Need not be a Git repository or initialized with ``graphtraj setup``.

    Returns
    -------
    dict[str, Any]
        Structured mapping containing ``project``, ``environment``, and
        per-Runtime ``runtimes`` entries (``antigravity``, ``claude``,
        ``codex``, ``dsh``, ``pi``), each with ``machine``,
        ``project_integration``, and ``setup_guide``.
    """
    target = (project or Path.cwd()).resolve()
    if not target.is_dir():
        raise ValueError(f"Project directory does not exist: {target}")

    current_python = _current_python()
    current_mcp    = _sibling_or_path_command("graphtraj-mcp")
    graphtraj_cmd  = _sibling_or_path_command("graphtraj") or "graphtraj"

    catalog, conn_exists, conn_warning = _read_connections_safely()

    return {
        "project": _probe_project_status(target, catalog, conn_warning, graphtraj_cmd),
        "environment": {
            "python":             current_python,
            "graphtraj_mcp":      current_mcp,
            "platform":           sys.platform,
            "os_name":            os.name,
            "connections_path":   str(connections_file()),
            "connections_exists": conn_exists,
        },
        "runtimes": {
            "antigravity": _probe_antigravity(target, current_python, catalog),
            "claude":      _probe_claude(target, current_python, graphtraj_cmd, catalog),
            "codex":       _probe_codex(target, current_python, current_mcp, graphtraj_cmd, catalog),
            "dsh":         _probe_dsh(target, current_python, catalog),
            "pi":          _probe_pi(target, catalog),
        },
    }
