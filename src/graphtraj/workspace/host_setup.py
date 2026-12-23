"""Unified Main-host wiring for all five supported GraphTraj Runtimes.

Supports deterministic preview (``write=False``) and idempotent application
(``write=True``) for ``claude``, ``antigravity``, ``codex``, ``dsh``, and
``pi``, plus environment-based ``auto`` detection.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from typing import Any, Mapping, Sequence

import yaml

from graftling.claude import claude_executables, write_adoption


SUPPORTED_HOSTS        = ("claude", "antigravity", "codex", "dsh", "pi")
HOST_CHOICES           = ("auto", *SUPPORTED_HOSTS)
AGENTS_MANUALS_DIR     = Path(".agents") / "manuals"
MANUALS_MARKER         = ".graphtraj-managed"
AGENTS_ENTRY_SKILL     = Path(".agents") / "skills" / "graphtraj"
ENTRY_MARKER           = ".graphtraj-managed"
CODEX_STOP_HOOK_MODULE = "graphtraj.runtimes.codex.stop_hook"
DSH_PATCH_RELATIVE     = Path(".graphtraj") / "dsh-main.patch.yml"

_CODEX_MCP_HEADER      = re.compile(r"^\s*\[\s*mcp_servers\.graphtraj\s*\]\s*(?:#.*)?$")
_TOML_TABLE_HEADER     = re.compile(r"^\s*\[")
_CODEX_MANAGED_KEY     = re.compile(r"^\s*(command|args|cwd)\s*=")


def _quote_arg(value: str) -> str:
    """Quote one shell argument for the current platform."""
    if os.name == "nt":
        return subprocess.list2cmdline([value])
    return shlex.quote(value)


def _current_python() -> Path:
    """Return the active interpreter path without resolving venv symlinks."""
    return Path(os.path.abspath(sys.executable))


def _active_graphtraj_mcp() -> str:
    """Locate the active ``graphtraj-mcp`` executable beside Python or on PATH."""
    candidates = ("graphtraj-mcp.exe", "graphtraj-mcp") if os.name == "nt" else ("graphtraj-mcp",)
    bin_dir    = _current_python().parent
    for candidate in candidates:
        sibling = bin_dir / candidate
        if sibling.is_file() and os.access(sibling, os.X_OK):
            return str(sibling)
    for candidate in candidates:
        found = shutil.which(candidate)
        if found is not None:
            return os.path.abspath(found)
    return "graphtraj-mcp"


def _installed_runtimes() -> list[str]:
    """Return sorted names of supported Runtimes currently installed on this machine."""
    found: list[str] = []
    if shutil.which("agy") is not None:
        found.append("antigravity")
    if claude_executables():
        found.append("claude")
    if shutil.which("codex") is not None:
        found.append("codex")
    if shutil.which("dsh") is not None:
        found.append("dsh")
    if shutil.which("pi") is not None:
        found.append("pi")
    return found


def detect_current_host(env: Mapping[str, str] | None = None) -> str | None:
    """Infer the active Main host from process environment markers, or ``None``.

    Detection checks only environment variable names (never reading credentials):
    ``ANTIGRAVITY_*`` -> ``antigravity``; ``CLAUDECODE`` / ``CLAUDE_CODE_*`` ->
    ``claude``; ``CODEX_*`` -> ``codex``; ``DSH_*`` -> ``dsh``; ``PI_*`` -> ``pi``.
    """
    source = os.environ if env is None else env
    keys   = tuple(source.keys())

    if any(key.startswith("ANTIGRAVITY_") for key in keys):
        return "antigravity"
    if "CLAUDECODE" in source or any(key.startswith("CLAUDE_CODE_") for key in keys):
        return "claude"
    if any(key.startswith("CODEX_") for key in keys):
        return "codex"
    if any(key.startswith("DSH_") for key in keys):
        return "dsh"
    if any(key.startswith("PI_") for key in keys):
        return "pi"
    return None


def resolve_requested_hosts(
    hosts: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
) -> tuple[list[str], dict[str, Any] | None]:
    """Validate and expand requested host names, resolving ``auto`` from env.

    Returns ``(resolved_hosts, auto_notice)``. When ``auto`` is requested and
    no host environment marker is present, ``auto_notice`` carries an
    informational dictionary with ``detected: None`` and ``installed_runtimes``
    without raising an error.
    """
    resolved:    list[str]            = []
    auto_notice: dict[str, Any] | None = None

    for raw in hosts:
        name = raw.strip().lower()
        if name not in HOST_CHOICES:
            raise ValueError(
                "Unsupported host '{0}'; choose from: {1}.".format(
                    raw, ", ".join(HOST_CHOICES)
                )
            )
        if name == "auto":
            detected = detect_current_host(env)
            if detected is None:
                installed   = _installed_runtimes()
                auto_notice = {
                    "detected":           None,
                    "installed_runtimes": installed,
                    "message": (
                        "No active host environment detected for --host auto. "
                        "Re-run with an explicit --host <name> "
                        f"(installed runtimes: {', '.join(installed) or 'none'})."
                    ),
                }
            else:
                auto_notice = {"detected": detected}
                if detected not in resolved:
                    resolved.append(detected)
        elif name not in resolved:
            resolved.append(name)

    return resolved, auto_notice


def _manuals_source_root() -> Path | None:
    """Return the installed ``manuals`` directory, falling back to a source checkout."""
    from graphtraj.interfaces.gateway import delivered_manuals_root

    installed = delivered_manuals_root() / "manuals"
    if installed.is_dir():
        return installed
    repo_copy = Path(__file__).resolve().parents[3] / "manuals"
    return repo_copy if repo_copy.is_dir() else None


def _delivered_manuals() -> dict[str, tuple[str, str]]:
    """Return ``{rel_posix: (text, sha256)}`` for all delivered manual files."""
    source_root = _manuals_source_root()
    if source_root is None:
        return {}
    collected: dict[str, tuple[str, str]] = {}
    for path in sorted(source_root.rglob("*.md")):
        if path.is_symlink() or not path.is_file():
            continue
        rel    = path.relative_to(source_root).as_posix()
        text   = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        collected[rel] = (text, digest)
    return collected


def safe_relative_manual_path(manuals_dir: Path, rel: str) -> Path | None:
    """Return ``manuals_dir / rel`` when ``rel`` stays strictly inside ``manuals_dir``."""
    if not isinstance(rel, str) or not rel or "\\" in rel:
        return None
    part_path = Path(rel)
    if part_path.is_absolute() or part_path.drive or any(
        part in ("", ".", "..") for part in part_path.parts
    ):
        return None
    candidate = manuals_dir / part_path
    try:
        candidate.relative_to(manuals_dir)
    except ValueError:
        return None
    return candidate


def has_symlink_component(base: Path, target: Path) -> bool:
    """Return whether ``target`` or any parent up to ``base`` is a symlink."""
    current = target
    while current != base:
        if current.is_symlink():
            return True
        current = current.parent
    return base.is_symlink()


def _has_non_directory_parent(base: Path, target: Path) -> bool:
    """Return whether any existing ancestor from ``base`` to ``target.parent`` is not a directory."""
    current = target.parent
    while True:
        if os.path.lexists(str(current)) and not current.is_dir():
            return True
        if current == base:
            return False
        current = current.parent


def _read_manuals_manifest(marker_path: Path) -> dict[str, str]:
    """Read ``files`` mapping from ``.agents/manuals/.graphtraj-managed``, or ``{}``."""
    if marker_path.is_symlink() or not marker_path.is_file():
        return {}
    try:
        document = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}
    if not isinstance(document, dict) or not isinstance(document.get("files"), dict):
        return {}
    return {
        key: value
        for key, value in document["files"].items()
        if isinstance(key, str) and isinstance(value, str)
    }


def _plan_agents_manuals_sync(
    root: Path,
) -> tuple[dict[str, str], list[Path], dict[str, str], str]:
    """Compute planned writes, stale removals, per-file statuses, and overall status."""
    delivered = _delivered_manuals()
    if not delivered:
        return {}, [], {}, "unavailable"

    manuals_dir    = root.resolve() / AGENTS_MANUALS_DIR
    marker_path    = manuals_dir / MANUALS_MARKER
    marker_exists  = marker_path.is_file() and not marker_path.is_symlink()
    recorded_files = _read_manuals_manifest(marker_path)

    material:      dict[str, str] = {}
    removals:      list[Path]     = []
    file_statuses: dict[str, str] = {}
    new_files:     dict[str, str] = {}

    for rel, (text, new_sha) in delivered.items():
        target = manuals_dir / Path(rel)
        if has_symlink_component(manuals_dir, target):
            file_statuses[rel] = "preserved"
            if rel in recorded_files:
                new_files[rel] = recorded_files[rel]
            continue

        if not os.path.lexists(str(target)):
            if _has_non_directory_parent(manuals_dir, target):
                file_statuses[rel] = "preserved"
                if rel in recorded_files:
                    new_files[rel] = recorded_files[rel]
            else:
                material[target.as_posix()] = text
                new_files[rel]              = new_sha
                file_statuses[rel]          = "create"
            continue

        if target.is_file():
            current_sha = hashlib.sha256(target.read_bytes()).hexdigest()
            if current_sha == new_sha:
                new_files[rel]     = new_sha
                file_statuses[rel] = "already_configured"
            elif recorded_files.get(rel) == current_sha:
                material[target.as_posix()] = text
                new_files[rel]              = new_sha
                file_statuses[rel]          = "update"
            else:
                file_statuses[rel] = "preserved"
                if rel in recorded_files:
                    new_files[rel] = recorded_files[rel]
            continue

        file_statuses[rel] = "preserved"
        if rel in recorded_files:
            new_files[rel] = recorded_files[rel]

    for stale_rel, recorded_sha in sorted(recorded_files.items()):
        if stale_rel in delivered:
            continue
        stale_target = safe_relative_manual_path(manuals_dir, stale_rel)
        if stale_target is None:
            continue
        if has_symlink_component(manuals_dir, stale_target):
            new_files[stale_rel] = recorded_sha
            continue
        if not os.path.lexists(str(stale_target)):
            continue
        if stale_target.is_file():
            current_sha = hashlib.sha256(stale_target.read_bytes()).hexdigest()
            if current_sha == recorded_sha:
                removals.append(stale_target)
            else:
                new_files[stale_rel] = recorded_sha
            continue
        new_files[stale_rel] = recorded_sha

    if new_files or marker_exists:
        manifest_text = (
            json.dumps(
                {"version": 1, "files": dict(sorted(new_files.items()))},
                indent=2,
                ensure_ascii=False,
            )
            + "\n"
        )
        marker_current = (
            marker_path.read_text(encoding="utf-8")
            if marker_exists
            else None
        )
        if (
            marker_current != manifest_text
            and not marker_path.is_symlink()
            and not marker_path.is_dir()
            and not has_symlink_component(manuals_dir, marker_path)
            and not _has_non_directory_parent(manuals_dir, marker_path)
        ):
            material[marker_path.as_posix()] = manifest_text

    statuses = set(file_statuses.values())
    if not material and not removals:
        overall_status = "preserved" if "preserved" in statuses else "already_configured"
    elif not marker_exists and "create" in statuses and "update" not in statuses and not removals:
        overall_status = "create"
    else:
        overall_status = "update"

    return material, removals, file_statuses, overall_status


def agents_manuals_material(root: Path) -> tuple[dict[str, str], str]:
    """Build adoption material for ``<root>/.agents/manuals/`` without mutating disk."""
    material, _, _, status = _plan_agents_manuals_sync(root)
    return material, status


def sync_agents_manuals(root: Path, *, write: bool = False) -> dict[str, Any]:
    """Preview or sync GraphTraj-managed manuals under ``<root>/.agents/manuals/``.

    Preserves pre-existing or user-edited files via per-file SHA-256 tracking
    in ``.agents/manuals/.graphtraj-managed`` and removes unmodified stale
    entries when ``write=True``.
    """
    manuals_dir = root.resolve() / AGENTS_MANUALS_DIR
    material, removals, file_statuses, status = _plan_agents_manuals_sync(root)

    if write:
        if material:
            write_adoption(material)
        for stale_path in removals:
            stale_path.unlink(missing_ok=True)
            parent = stale_path.parent
            while parent != manuals_dir and parent.is_dir() and not parent.is_symlink():
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent

    return {
        "path":   str(manuals_dir),
        "status": status,
        "files":  file_statuses,
    }


def _entry_skill_source() -> Path | None:
    """Return the installed entry ``SKILL.md``, falling back to a source checkout."""
    from graphtraj.runtimes.claude import host as claude_host

    installed = claude_host.installed_entry_skill()
    if installed.is_file():
        return installed
    repo_copy = Path(__file__).resolve().parents[3] / "skills" / "graphtraj" / "SKILL.md"
    return repo_copy if repo_copy.is_file() else None


def _entry_skill_material(root: Path, relative_dir: Path) -> tuple[dict[str, str], str]:
    """Build adoption material for an entry ``SKILL.md`` under ``root / relative_dir``.

    Returns ``(material_map, status)`` where ``status`` is one of
    ``"create"``, ``"update"``, ``"already_configured"``, ``"preserved"``, or
    ``"unavailable"``. A user-edited file without a matching GraphTraj marker
    is never overwritten.
    """
    from graphtraj.runtimes.claude import host as claude_host

    source = _entry_skill_source()
    if source is None:
        return {}, "unavailable"

    text   = source.read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest() + "\n"
    target = root.resolve() / relative_dir
    skill  = target / "SKILL.md"
    marker = target / ENTRY_MARKER

    if os.path.lexists(str(skill)):
        if skill.is_symlink() or not skill.is_file():
            return {}, "preserved"
        if skill.read_bytes() == text.encode("utf-8") and (
            marker.is_file() and not marker.is_symlink() and marker.read_text(encoding="utf-8") == digest
        ):
            return {}, "already_configured"
        if not claude_host.managed_entry_skill(target) and skill.read_bytes() != text.encode("utf-8"):
            return {}, "preserved"
        status = "update"
    else:
        status = "create"

    return {skill.as_posix(): text, marker.as_posix(): digest}, status


def agents_entry_skill_material(root: Path) -> tuple[dict[str, str], str]:
    """Build adoption material for ``<root>/.agents/skills/graphtraj/SKILL.md``."""
    return _entry_skill_material(root, AGENTS_ENTRY_SKILL)


def refresh_managed_project_materials(root: Path) -> None:
    """Best-effort refresh of already-opted-in managed manuals and entry Skills.

    Refreshes ``.agents/manuals/``, ``.agents/skills/graphtraj/SKILL.md``, and
    ``.claude/skills/graphtraj/SKILL.md`` only when their corresponding
    ``.graphtraj-managed`` marker file already exists, preserving user edits
    and never creating unmanaged files in uninitialized repositories.
    """
    try:
        resolved = root.resolve()
    except OSError:
        return

    try:
        manuals_marker = resolved / AGENTS_MANUALS_DIR / MANUALS_MARKER
        if manuals_marker.is_file() and not manuals_marker.is_symlink():
            sync_agents_manuals(resolved, write=True)
    except Exception:
        pass

    from graphtraj.runtimes.claude import host as claude_host

    for relative_dir in (AGENTS_ENTRY_SKILL, claude_host.ENTRY_SKILL):
        try:
            skill_dir = resolved / relative_dir
            marker    = skill_dir / ENTRY_MARKER
            skill     = skill_dir / "SKILL.md"
            if (
                marker.is_file()
                and not marker.is_symlink()
                and not skill.is_symlink()
                and claude_host.managed_entry_skill(skill_dir)
            ):
                material, _ = _entry_skill_material(resolved, relative_dir)
                if material:
                    write_adoption(material)
        except Exception:
            pass


def _codex_mcp_entry_matches(entry: object) -> bool:
    """Return whether one Codex ``mcp_servers`` table launches GraphTraj MCP."""
    if not isinstance(entry, dict):
        return False
    command = entry.get("command")
    args    = entry.get("args")
    if isinstance(command, str) and Path(command).name in {"graphtraj-mcp", "graphtraj-mcp.exe"}:
        return True
    if isinstance(args, list) and "graphtraj.interfaces.mcp" in args:
        return True
    return False


def _render_codex_mcp_lines(command: str, cwd: Path) -> list[str]:
    """Return the canonical ``[mcp_servers.graphtraj]`` TOML lines."""
    return [
        "[mcp_servers.graphtraj]",
        f"command = {json.dumps(command)}",
        "args = []",
        f"cwd = {json.dumps(str(cwd.resolve()))}",
    ]


def merge_codex_config_toml(
    existing_text: str | None,
    *,
    path: Path,
    command: str,
    cwd: Path,
) -> str:
    """Idempotently merge ``[mcp_servers.graphtraj]`` into ``config.toml`` text.

    Preserves unrelated tables, comments, and keys. Validates both input and
    merged output with ``tomllib.loads``.
    """
    rendered = _render_codex_mcp_lines(command, cwd)

    if existing_text is None or not existing_text.strip():
        return "\n".join(rendered) + "\n"

    try:
        parsed = tomllib.loads(existing_text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path}: invalid TOML ({error}); left unchanged.") from None

    lines = existing_text.splitlines()
    start = next(
        (index for index, line in enumerate(lines) if _CODEX_MCP_HEADER.match(line)),
        None,
    )

    if start is not None:
        end = next(
            (
                index
                for index in range(start + 1, len(lines))
                if _TOML_TABLE_HEADER.match(lines[index])
            ),
            len(lines),
        )
        # Preserve any user-added keys or comments inside [mcp_servers.graphtraj]
        # while updating command, args, and cwd to the current environment.
        preserved_extra = [
            line
            for line in lines[start + 1 : end]
            if not _CODEX_MANAGED_KEY.match(line)
        ]
        while preserved_extra and not preserved_extra[-1].strip():
            preserved_extra.pop()

        replacement = list(rendered)
        if preserved_extra:
            replacement.extend(preserved_extra)
        if end < len(lines):
            replacement.append("")

        updated_lines = lines[:start] + replacement + lines[end:]
        updated_text  = "\n".join(updated_lines).rstrip("\n") + "\n"
    else:
        servers = parsed.get("mcp_servers")
        if isinstance(servers, dict) and "graphtraj" in servers:
            raise ValueError(
                f"{path}: mcp_servers.graphtraj is declared in an inline or dotted form "
                "that cannot be merged safely; convert it to a [mcp_servers.graphtraj] table."
            )
        base = existing_text.rstrip("\n")
        updated_text = base + "\n\n" + "\n".join(rendered) + "\n"

    try:
        tomllib.loads(updated_text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path}: merged TOML is invalid ({error}).") from None

    return updated_text


def strip_codex_config_toml(existing_text: str, path: Path) -> tuple[str | None, bool]:
    """Remove GraphTraj's ``[mcp_servers.graphtraj]`` table from ``config.toml``.

    Returns ``(remaining_text_or_none, removed)``. When no content remains,
    returns ``(None, True)`` so the caller can delete the empty file.
    """
    try:
        parsed = tomllib.loads(existing_text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path}: invalid TOML ({error}); left unchanged.") from None

    servers = parsed.get("mcp_servers")
    if not isinstance(servers, dict) or not _codex_mcp_entry_matches(servers.get("graphtraj")):
        return existing_text, False

    lines = existing_text.splitlines()
    start = next(
        (index for index, line in enumerate(lines) if _CODEX_MCP_HEADER.match(line)),
        None,
    )
    if start is None:
        return existing_text, False

    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if _TOML_TABLE_HEADER.match(lines[index])
        ),
        len(lines),
    )

    before = lines[:start]
    after  = lines[end:]
    while before and not before[-1].strip():
        before.pop()
    while after and not after[0].strip():
        after.pop(0)

    if before and after:
        remaining_lines = before + [""] + after
    else:
        remaining_lines = before + after

    if not remaining_lines:
        return None, True

    remaining_text = "\n".join(remaining_lines) + "\n"
    try:
        tomllib.loads(remaining_text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path}: resulting TOML would be invalid ({error}).") from None

    return remaining_text, True


def merge_codex_hooks_json(
    existing_text: str | None,
    *,
    path: Path,
) -> dict[str, Any]:
    """Idempotently merge GraphTraj's ``SessionStart``/``Stop``/``SessionEnd`` hooks.

    Preserves all unrelated keys, hook events, and user-defined hook entries.
    """
    from graphtraj.runtimes.codex import finalize as codex_finalize

    desired_hooks = codex_finalize.hook(Path(), {})["hooks"]

    if existing_text is None:
        document: dict[str, Any] = {}
    else:
        try:
            loaded = json.loads(existing_text)
        except (UnicodeError, ValueError) as error:
            raise ValueError(f"{path}: invalid JSON ({error}); left unchanged.") from None
        if not isinstance(loaded, dict):
            raise ValueError(f"{path}: expected a JSON object; left unchanged.")
        document = dict(loaded)

    existing_hooks = document.get("hooks")
    if existing_hooks is None:
        hooks_map: dict[str, Any] = {}
    elif isinstance(existing_hooks, dict):
        hooks_map = dict(existing_hooks)
    else:
        raise ValueError(f'{path}: "hooks" must be a JSON object; left unchanged.')

    for event_name, canonical_entries in desired_hooks.items():
        canonical_entry = canonical_entries[0]
        canonical_item  = canonical_entry["hooks"][0]
        current_entries = hooks_map.get(event_name)
        if current_entries is None:
            hooks_map[event_name] = [canonical_entry]
            continue
        if not isinstance(current_entries, list):
            raise ValueError(
                f'{path}: "hooks.{event_name}" must be a JSON array; left unchanged.'
            )

        updated_entries: list[Any] = []
        replaced = False
        for entry in current_entries:
            if isinstance(entry, dict) and isinstance(entry.get("hooks"), list):
                new_items: list[Any] = []
                for item in entry["hooks"]:
                    cmd = item.get("command") if isinstance(item, dict) else None
                    if isinstance(cmd, str) and CODEX_STOP_HOOK_MODULE in cmd:
                        if not replaced:
                            new_items.append(dict(canonical_item))
                            replaced = True
                        continue
                    new_items.append(item)
                if new_items:
                    updated_entries.append({**entry, "hooks": new_items})
            else:
                updated_entries.append(entry)

        if not replaced:
            updated_entries.append(canonical_entry)
        hooks_map[event_name] = updated_entries

    document["hooks"] = hooks_map
    return document


def _write_text_if_changed(path: Path, text: str, *, write: bool) -> str:
    """Return disposition (``CREATE``/``UPDATE``/``ALREADY CONFIGURED``) and write if requested."""
    if path.is_file():
        if path.read_text(encoding="utf-8") == text:
            return "ALREADY CONFIGURED"
        if write:
            path.write_text(text, encoding="utf-8")
        return "UPDATE"
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return "CREATE"


def _configure_claude(root: Path, *, write: bool) -> dict[str, Any]:
    """Plan or write Claude Code project wiring via ``runtimes.claude.host``."""
    from graphtraj.runtimes.claude import host as claude_host

    executables = claude_executables()
    if not executables:
        raise ValueError(claude_host.NO_CLAUDE)
    material = claude_host.adoption_material(root, executables)
    claude_skill = (root.resolve() / claude_host.ENTRY_SKILL / "SKILL.md").as_posix()
    if claude_skill not in material:
        fallback_material, _ = _entry_skill_material(root, claude_host.ENTRY_SKILL)
        material = {**material, **fallback_material}
    if write:
        write_adoption(material)
        claude_host.drop_old_entry(root)
    return {
        "host":        "claude",
        "applied":     write,
        "executables": [str(path) for path in executables],
        "files":       sorted(material),
    }


def _configure_antigravity(
    root: Path,
    *,
    write: bool,
    no_sidecar: bool = False,
    gemini_config_dir: Path | None = None,
) -> dict[str, Any]:
    """Plan or write Antigravity plugin/sidecar wiring and ``.agents`` entry Skill."""
    from graphtraj.runtimes.antigravity import host as antigravity_host

    effective_sidecar = (not no_sidecar) and (os.name != "nt")
    material = antigravity_host.configuration_material(
        root,
        gemini_config_dir=gemini_config_dir,
        sidecar=effective_sidecar,
    )
    skill_material, skill_status = agents_entry_skill_material(root)
    combined = {**material, **skill_material}
    if write:
        write_adoption(combined)
    return {
        "host":         "antigravity",
        "applied":      write,
        "sidecar":      effective_sidecar,
        "entry_skill":  skill_status,
        "files":        sorted(combined),
    }


def _configure_codex(root: Path, *, write: bool) -> dict[str, Any]:
    """Plan or write project ``.codex/config.toml``, ``.codex/hooks.json``, and entry Skill."""
    codex_dir    = root / ".codex"
    config_path  = codex_dir / "config.toml"
    hooks_path   = codex_dir / "hooks.json"
    mcp_command  = _active_graphtraj_mcp()

    existing_toml = config_path.read_text(encoding="utf-8") if config_path.is_file() else None
    merged_toml   = merge_codex_config_toml(
        existing_toml, path=config_path, command=mcp_command, cwd=root,
    )
    config_disp = _write_text_if_changed(config_path, merged_toml, write=write)

    existing_hooks = hooks_path.read_text(encoding="utf-8") if hooks_path.is_file() else None
    merged_hooks   = merge_codex_hooks_json(existing_hooks, path=hooks_path)
    hooks_text     = json.dumps(merged_hooks, indent=2, ensure_ascii=False) + "\n"
    hooks_disp     = _write_text_if_changed(hooks_path, hooks_text, write=write)

    skill_material, skill_status = agents_entry_skill_material(root)
    if write and skill_material:
        write_adoption(skill_material)

    files = sorted({str(config_path), str(hooks_path), *skill_material})
    return {
        "host":               "codex",
        "applied":            write,
        "mcp_command":        mcp_command,
        "config_disposition": config_disp,
        "hooks_disposition":  hooks_disp,
        "entry_skill":        skill_status,
        "files":              files,
    }


def _configure_dsh(
    root: Path,
    *,
    write: bool,
    finish_check: bool = True,
) -> dict[str, Any]:
    """Plan or write ``.graphtraj/dsh-main.patch.yml`` and ``.agents`` entry Skill."""
    from graphtraj.runtimes.dsh import main_entry as dsh_main_entry

    patch_path  = root / DSH_PATCH_RELATIVE
    patch_data  = dsh_main_entry.main_patch(_current_python(), finish_check=finish_check)
    patch_text  = yaml.safe_dump(patch_data, sort_keys=False)
    patch_disp  = _write_text_if_changed(patch_path, patch_text, write=write)

    skill_material, skill_status = agents_entry_skill_material(root)
    if write and skill_material:
        write_adoption(skill_material)

    files = sorted({str(patch_path), *skill_material})
    return {
        "host":              "dsh",
        "applied":           write,
        "patch_path":        str(patch_path),
        "finish_check":      finish_check,
        "patch_disposition": patch_disp,
        "entry_skill":       skill_status,
        "launch_command":    "dsh --profile <profile> --patch .graphtraj/dsh-main.patch.yml",
        "files":             files,
    }


def _configure_pi(root: Path, *, write: bool) -> dict[str, Any]:
    """Plan or write ``.agents`` entry Skill and return the Pi launch command."""
    from graphtraj.runtimes import pi as pi_runtime

    extension_path = Path(pi_runtime.__file__).with_name("extension.mjs")
    launch_command = f"pi -e {_quote_arg(str(extension_path))} --graphtraj-finish-check"

    skill_material, skill_status = agents_entry_skill_material(root)
    if write and skill_material:
        write_adoption(skill_material)

    return {
        "host":           "pi",
        "applied":        write,
        "extension_path": str(extension_path),
        "launch_command": launch_command,
        "entry_skill":    skill_status,
        "files":          sorted(skill_material),
    }


def configure_hosts(
    harness_root: Path,
    hosts: Sequence[str],
    *,
    write: bool = False,
    no_sidecar: bool = False,
    dsh_finish_check: bool = True,
    env: Mapping[str, str] | None = None,
    gemini_config_dir: Path | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Plan or apply unified Main-host wiring for all requested ``hosts``.

    Parameters
    ----------
    harness_root
        Resolved Harness Project Root directory.
    hosts
        Requested host identifiers from ``auto|claude|antigravity|codex|dsh|pi``.
    write
        When ``False``, validate inputs and return the planned host details
        without mutating the filesystem. When ``True``, write all host files.
    no_sidecar
        Passed to Antigravity wiring to skip managed Sidecar registration.
    dsh_finish_check
        Controls ``config.finishCheck`` in DSH's generated patch (defaults to
        ``True`` during setup).

    Returns
    -------
    tuple[list[str], dict[str, Any]]
        ``(resolved_hosts, host_results)`` where ``resolved_hosts`` contains the
        concrete host names applied/planned and ``host_results`` holds per-host
        structured results (plus ``"auto"`` metadata when ``auto`` was requested).
    """
    root = harness_root.resolve()
    resolved, auto_notice = resolve_requested_hosts(hosts, env=env)
    results: dict[str, Any] = {}
    if auto_notice is not None:
        results["auto"] = auto_notice

    for name in resolved:
        if name == "claude":
            results["claude"] = _configure_claude(root, write=write)
        elif name == "antigravity":
            results["antigravity"] = _configure_antigravity(
                root,
                write=write,
                no_sidecar=no_sidecar,
                gemini_config_dir=gemini_config_dir,
            )
        elif name == "codex":
            results["codex"] = _configure_codex(root, write=write)
        elif name == "dsh":
            results["dsh"] = _configure_dsh(
                root, write=write, finish_check=dsh_finish_check,
            )
        elif name == "pi":
            results["pi"] = _configure_pi(root, write=write)

    return resolved, results
