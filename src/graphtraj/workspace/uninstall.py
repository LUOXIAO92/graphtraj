"""Remove GraphTraj-owned project integrations and user-directory residue.

Ownership boundaries:

- Only files and keys written by GraphTraj (``setup``, host wiring,
  ``runtime_connections``, desktop project index and usage cache) are modified
  or deleted, including GraphTraj entries in project-local
  ``<project>/.codex/config.toml`` and ``<project>/.codex/hooks.json`` and
  GraphTraj-managed ``<project>/.agents/skills/graphtraj/``.
- ``<project>/.graphtraj/`` is never touched.
- User-level host configuration files (``~/.codex/*``,
  ``~/.claude/settings.json``) are scanned read-only and reported in
  ``reminders``; they are never modified even with ``--yes``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Callable

from graftling import AgentsError
from graftling.antigravity import default_gemini_config_dir, sidecar_id
from graftling.claude import require_free_channel

from graphtraj.configuration.project_configuration import runner_directory
from graphtraj.execution.runner_heartbeat import any_ownership_held
from graphtraj.runtimes.antigravity.host import CONFIG as ANTIGRAVITY_CONFIG, PLUGIN as ANTIGRAVITY_PLUGIN
from graphtraj.runtimes.claude.finalize import HOOK_MODULE as CLAUDE_STOP_HOOK_MODULE
from graphtraj.runtimes.claude.host import (
    ENTRY_MARKER as CLAUDE_ENTRY_MARKER,
    ENTRY_SKILL as CLAUDE_ENTRY_SKILL,
    OLD_SERVER as CLAUDE_OLD_SERVER,
    managed_entry_skill,
)
from graphtraj.runtimes.claude.mcp import SERVER as CLAUDE_SERVER
from graphtraj.runtimes.codex.codex_project import CodexProjectFiles
from graphtraj.workspace.host_setup import (
    AGENTS_ENTRY_SKILL,
    AGENTS_MANUALS_DIR,
    CODEX_STOP_HOOK_MODULE,
    MANUALS_MARKER,
    has_symlink_component,
    safe_relative_manual_path,
    strip_codex_config_toml,
)


# The product writes graphtraj.runtimes.claude.stop_hook (HOOK_MODULE);
# graphtraj.runtimes.claude.finalize is also matched because the spec names it.
_CLAUDE_STOP_HOOK_MARKERS = (
    CLAUDE_STOP_HOOK_MODULE,
    "graphtraj.runtimes.claude.finalize",
)
_CLAUDE_ENV_KEYS = (
    "GRAFTLING_CLAUDE_HOST_PYTHON",
    "GRAFTLING_CLAUDE_HOST_CONFIG",
)
_CLAUDE_HOST_MODULE     = "graphtraj.runtimes.claude.host"
_CLAUDE_PLUGIN_NAME     = "graphtraj-claude-host"
_USAGE_HISTORY_SUFFIXES = (".json", ".jsonl", ".jsonl.interrupted")
_SIDECAR_PREFIX         = f"{ANTIGRAVITY_PLUGIN}-"
_GRAPHTRAJ_TEXT_PATTERN = re.compile(r"graphtraj", re.IGNORECASE)


@dataclass
class _JsonRewrite:
    """One validated partial update to an existing JSON object file."""

    path: Path
    document: dict[str, Any]
    remove_keys: list[str]
    mode: int | None = None


@dataclass
class _TextRewrite:
    """One validated partial update to an existing UTF-8 text file (such as TOML)."""

    path: Path
    content: str
    remove_keys: list[str]


@dataclass
class _GitExcludeRestore:
    """Planned restoration of a Worktree's ``core.excludesFile`` Git setting."""

    project: Path
    exclude_file: Path
    original_excludes_file: str | None
    has_original_key: bool


@dataclass
class _UninstallPlan:
    """Read-only plan produced before any filesystem write."""

    mode: str
    project: Path | None = None
    delete_paths: list[Path] = field(default_factory=list)
    prune_dirs: list[Path] = field(default_factory=list)
    json_rewrites: list[_JsonRewrite] = field(default_factory=list)
    text_rewrites: list[_TextRewrite] = field(default_factory=list)
    git_restore: _GitExcludeRestore | None = None
    reminders: list[dict[str, str]] = field(default_factory=list)
    live_processes: list[dict[str, str]] = field(default_factory=list)


def resolve_user_paths(
    home: Path | None = None,
    gemini_config_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Resolve the effective user home and Antigravity config directories.

    Explicit ``home`` and ``gemini_config_dir`` overrides take precedence over
    ``Path.home()`` and ``default_gemini_config_dir()``. When ``home`` is given
    without ``gemini_config_dir``, Antigravity config defaults to
    ``<home>/.gemini/config``.
    """
    effective_home = Path(os.path.abspath(home)) if home is not None else Path.home()

    if gemini_config_dir is not None:
        effective_gemini = Path(os.path.abspath(gemini_config_dir))
    elif home is not None:
        effective_gemini = effective_home / ".gemini" / "config"
    else:
        effective_gemini = default_gemini_config_dir()

    return effective_home, effective_gemini


def uninstall(
    *,
    project: Path | None = None,
    orphans: bool = False,
    global_mode: bool = False,
    apply: bool = False,
    home: Path | None = None,
    gemini_config_dir: Path | None = None,
) -> dict[str, Any]:
    """Preview or apply GraphTraj residue cleanup.

    Parameters
    ----------
    project
        Target project directory for single-project mode (may already be
        deleted). Mutually exclusive with ``orphans`` and ``global_mode``;
        when all three are omitted, defaults to the current working directory.
    orphans
        Clean user-directory Sidecar and desktop index/cache entries whose
        project directories no longer exist on disk.
    global_mode
        Clean all GraphTraj Sidecars from Antigravity's config directory and
        remove ``~/.graphtraj/`` without touching any project directory.
    apply
        When ``False`` (default), inspect only and make zero writes. When
        ``True``, refuse if any blocking live host or Runner process exists,
        then apply all planned removals and updates.
    home, gemini_config_dir
        Optional path overrides for isolated testing.

    Returns
    -------
    dict[str, Any]
        Structured summary suitable for YAML output.
    """
    selected_modes = sum((project is not None, bool(orphans), bool(global_mode)))
    if selected_modes > 1:
        raise ValueError("Choose at most one of --project, --orphans, or --global.")

    effective_home, effective_gemini = resolve_user_paths(home, gemini_config_dir)

    if global_mode:
        plan = _plan_global(effective_home, effective_gemini)
    elif orphans:
        plan = _plan_orphans(effective_home, effective_gemini)
    else:
        target = Path.cwd() if project is None else project
        plan = _plan_project(target, effective_home, effective_gemini)

    if apply:
        if plan.live_processes:
            details = "; ".join(
                f"{item['kind']} in {item['project']} ({item['detail']})"
                for item in plan.live_processes
            )
            raise ValueError(
                f"Refusing to uninstall while GraphTraj host or Runner processes are active: {details}. "
                "Stop the active host/Runner processes and retry."
            )
        _apply_plan(plan)

    return _format_plan(plan, applied=apply)


def _format_plan(plan: _UninstallPlan, *, applied: bool) -> dict[str, Any]:
    """Render an uninstall plan as the public YAML-serializable dictionary."""
    delete_paths = sorted({str(path) for path in plan.delete_paths})
    config_updates: list[dict[str, Any]] = []

    for rewrite in sorted(plan.json_rewrites, key=lambda item: str(item.path)):
        config_updates.append({
            "path":        str(rewrite.path),
            "remove_keys": list(rewrite.remove_keys),
        })

    for rewrite in sorted(plan.text_rewrites, key=lambda item: str(item.path)):
        config_updates.append({
            "path":        str(rewrite.path),
            "remove_keys": list(rewrite.remove_keys),
        })

    if plan.git_restore is not None:
        entry: dict[str, Any] = {
            "path":        str(plan.git_restore.exclude_file.parent / "config.worktree"),
            "remove_keys": ["core.excludesFile"] + (
                ["graphtraj.originalExcludesFile"] if plan.git_restore.has_original_key else []
            ),
        }
        if plan.git_restore.original_excludes_file:
            entry["restore"] = {"core.excludesFile": plan.git_restore.original_excludes_file}
        config_updates.append(entry)

    result: dict[str, Any] = {"mode": plan.mode}
    if plan.project is not None:
        result["project"] = str(plan.project)
    result["applied"]        = applied
    result["blocked"]        = bool(plan.live_processes)
    result["live_processes"] = list(plan.live_processes)
    result["delete_paths"]   = delete_paths
    result["config_updates"] = config_updates
    result["reminders"]      = list(plan.reminders)
    return result


def _plan_project(target: Path, home: Path, gemini_dir: Path) -> _UninstallPlan:
    """Build the read-only cleanup plan for ``--project <target>``."""
    abspath   = Path(os.path.abspath(target))
    resolved  = abspath.resolve()
    canonical = resolved if abspath.exists() else abspath
    plan      = _UninstallPlan(mode="project", project=canonical)

    candidates = _project_path_candidates(abspath)

    # 1. Antigravity managed Sidecars for this project (works even when deleted).
    _plan_project_sidecars(plan, gemini_dir, candidates)

    # 2. Desktop project index and usage cache under ~/.graphtraj/.
    _plan_projects_index_removal(
        plan,
        home / ".graphtraj",
        predicate=lambda entry: _entry_matches_paths(entry, candidates),
    )

    # 3. Inside-project host integrations and setup helpers (only when directory exists).
    if abspath.is_dir():
        plan.live_processes.extend(_detect_live_processes(resolved))
        _plan_antigravity_plugin(plan, resolved)
        _plan_agents_entry_skill(plan, resolved)
        _plan_agents_manuals(plan, resolved)
        _plan_claude_host(plan, resolved)
        _plan_project_codex(plan, resolved)
        _plan_git_document_exclude(plan, resolved)
        _plan_legacy_codex_guard(plan, resolved)

    # 4. Read-only reminders for user-maintained host configuration files.
    _collect_reminders(plan, home, project=resolved if abspath.is_dir() else None, candidates=candidates)

    return plan


def _plan_orphans(home: Path, gemini_dir: Path) -> _UninstallPlan:
    """Build the read-only cleanup plan for ``--orphans``."""
    plan = _UninstallPlan(mode="orphans")

    # 1. Orphan Sidecars whose --project target no longer exists, and dangling config.json keys.
    _plan_orphan_sidecars(plan, gemini_dir)

    # 2. Desktop projects.json entries whose root no longer exists, plus their usage-history files.
    _plan_projects_index_removal(
        plan,
        home / ".graphtraj",
        predicate=lambda entry: (
            isinstance(entry, dict)
            and isinstance(entry.get("root"), str)
            and not Path(entry["root"]).exists()
        ),
    )

    return plan


def _plan_global(home: Path, gemini_dir: Path) -> _UninstallPlan:
    """Build the read-only cleanup plan for ``--global``."""
    plan           = _UninstallPlan(mode="global")
    graphtraj_home = home / ".graphtraj"
    indexed_roots: list[Path] = []

    # Validate projects.json if present and gather indexed project roots for liveness checks.
    projects_file = graphtraj_home / "projects.json"
    if projects_file.exists() or projects_file.is_symlink():
        _, projects = _load_projects_index(projects_file)
        for entry in projects:
            if isinstance(entry, dict) and isinstance(entry.get("root"), str):
                indexed_roots.append(Path(entry["root"]))

    # 1. Remove every graphtraj-* Sidecar and its config.json key, keeping everything else.
    sidecar_projects = _plan_all_sidecars(plan, gemini_dir)

    # 2. Remove ~/.graphtraj/ as a whole when present.
    if os.path.lexists(graphtraj_home):
        plan.delete_paths.append(graphtraj_home)

    # 3. Check live host/Runner processes across indexed (and Sidecar-referenced) existing projects.
    checked: set[Path] = set()
    for root in (*indexed_roots, *sidecar_projects):
        if root.is_dir():
            real_root = root.resolve()
            if real_root not in checked:
                checked.add(real_root)
                plan.live_processes.extend(_detect_live_processes(real_root))

    # 4. Read-only reminders for global user-maintained host config files.
    _collect_reminders(plan, home, project=None, candidates=set())

    return plan


def _project_path_candidates(abspath: Path) -> set[str]:
    """Return normalized absolute and resolved path forms for matching."""
    resolved = abspath.resolve()
    return {str(abspath), str(resolved)}


def _entry_matches_paths(entry: object, candidates: set[str]) -> bool:
    """Return whether a ``projects.json`` entry's ``root`` matches any candidate path."""
    if not isinstance(entry, dict) or not isinstance(entry.get("root"), str):
        return False
    root_path = Path(os.path.abspath(entry["root"]))
    forms     = {str(root_path), str(root_path.resolve())}
    return bool(forms & candidates)


def _load_json_object(path: Path) -> dict[str, Any]:
    """Parse ``path`` as a JSON object; raise ``ValueError`` naming ``path`` otherwise."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as error:
        raise ValueError(f"{path}: invalid JSON ({error}); left unchanged.") from None
    if not isinstance(document, dict):
        raise ValueError(f"{path}: expected a JSON object; left unchanged.")
    return document


def _load_gemini_config(gemini_dir: Path) -> tuple[Path, dict[str, Any] | None]:
    """Read and validate ``<gemini_dir>/config.json`` when it exists."""
    config_file = gemini_dir / "config.json"
    if not config_file.exists() and not config_file.is_symlink():
        return config_file, None
    document = _load_json_object(config_file)
    if "sidecars" in document and not isinstance(document["sidecars"], dict):
        raise ValueError(f'{config_file}: "sidecars" is not a JSON object; left unchanged.')
    return config_file, document


def _sidecar_project_arg(sidecar_json: Path) -> str | None:
    """Extract the ``--project <path>`` argument from one ``sidecar.json``, or ``None``."""
    try:
        document = json.loads(sidecar_json.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(document, dict) or not isinstance(document.get("args"), list):
        return None
    args = document["args"]
    for index, token in enumerate(args):
        if token == "--project" and index + 1 < len(args) and isinstance(args[index + 1], str):
            return args[index + 1]
    return None


def _plan_project_sidecars(plan: _UninstallPlan, gemini_dir: Path, candidates: set[str]) -> None:
    """Queue removal of managed Sidecars and ``config.json`` keys matching ``candidates``."""
    config_file, document = _load_gemini_config(gemini_dir)
    matched_ids = {sidecar_id(ANTIGRAVITY_PLUGIN, Path(path)) for path in candidates}

    sidecars_root = gemini_dir / "sidecars"
    if sidecars_root.is_dir():
        for folder in sorted(sidecars_root.iterdir()):
            if not folder.name.startswith(_SIDECAR_PREFIX) or not folder.is_dir():
                continue
            sidecar_file = folder / "sidecar.json"
            if not sidecar_file.is_file():
                continue
            project_arg = _sidecar_project_arg(sidecar_file)
            if project_arg is not None:
                arg_path = Path(os.path.abspath(project_arg))
                if {str(arg_path), str(arg_path.resolve())} & candidates:
                    matched_ids.add(folder.name)

    _queue_sidecar_removals(plan, gemini_dir, config_file, document, sorted(matched_ids))


def _plan_orphan_sidecars(plan: _UninstallPlan, gemini_dir: Path) -> None:
    """Queue removal of orphan ``graphtraj-*`` Sidecars and dangling ``config.json`` keys."""
    config_file, document = _load_gemini_config(gemini_dir)
    orphan_ids: set[str] = set()
    sidecars_root = gemini_dir / "sidecars"

    if sidecars_root.is_dir():
        for folder in sorted(sidecars_root.iterdir()):
            if not folder.name.startswith(_SIDECAR_PREFIX) or not folder.is_dir():
                continue
            sidecar_file = folder / "sidecar.json"
            if not sidecar_file.is_file():
                continue
            project_arg = _sidecar_project_arg(sidecar_file)
            if project_arg is not None and not Path(project_arg).exists():
                orphan_ids.add(folder.name)

    if document is not None and isinstance(document.get("sidecars"), dict):
        for name in document["sidecars"]:
            if not isinstance(name, str) or not name.startswith(_SIDECAR_PREFIX):
                continue
            if not (sidecars_root / name / "sidecar.json").is_file():
                orphan_ids.add(name)

    _queue_sidecar_removals(plan, gemini_dir, config_file, document, sorted(orphan_ids))


def _plan_all_sidecars(plan: _UninstallPlan, gemini_dir: Path) -> list[Path]:
    """Queue removal of all ``graphtraj-*`` Sidecars; return referenced project paths."""
    config_file, document = _load_gemini_config(gemini_dir)
    target_ids: set[str]  = set()
    projects: list[Path]  = []
    sidecars_root         = gemini_dir / "sidecars"

    if sidecars_root.is_dir():
        for folder in sorted(sidecars_root.iterdir()):
            if not folder.name.startswith(_SIDECAR_PREFIX) or not folder.is_dir():
                continue
            sidecar_file = folder / "sidecar.json"
            if sidecar_file.is_file():
                target_ids.add(folder.name)
                project_arg = _sidecar_project_arg(sidecar_file)
                if project_arg is not None:
                    projects.append(Path(project_arg))

    if document is not None and isinstance(document.get("sidecars"), dict):
        for name in document["sidecars"]:
            if isinstance(name, str) and name.startswith(_SIDECAR_PREFIX):
                target_ids.add(name)

    _queue_sidecar_removals(plan, gemini_dir, config_file, document, sorted(target_ids))
    return projects


def _queue_sidecar_removals(
    plan: _UninstallPlan,
    gemini_dir: Path,
    config_file: Path,
    document: dict[str, Any] | None,
    identifiers: list[str],
) -> None:
    """Add Sidecar file deletions and ``config.json`` key removals to ``plan``."""
    removed_keys: list[str] = []

    if document is not None and isinstance(document.get("sidecars"), dict):
        updated_sidecars = dict(document["sidecars"])
        for identifier in identifiers:
            if identifier in updated_sidecars:
                del updated_sidecars[identifier]
                removed_keys.append(f"sidecars.{identifier}")
        if removed_keys:
            updated_doc = {**document, "sidecars": updated_sidecars}
            plan.json_rewrites.append(_JsonRewrite(
                path=config_file,
                document=updated_doc,
                remove_keys=removed_keys,
            ))

    for identifier in identifiers:
        folder       = gemini_dir / "sidecars" / identifier
        sidecar_file = folder / "sidecar.json"
        if sidecar_file.is_file() or sidecar_file.is_symlink():
            plan.delete_paths.append(sidecar_file)
            plan.prune_dirs.append(folder)


def _load_projects_index(projects_file: Path) -> tuple[dict[str, Any], list[Any]]:
    """Read ``projects.json`` and verify its ``projects`` field is a JSON list."""
    document = _load_json_object(projects_file)
    projects = document.get("projects")
    if not isinstance(projects, list):
        raise ValueError(f'{projects_file}: "projects" is not a JSON list; left unchanged.')
    return document, projects


def _plan_projects_index_removal(
    plan: _UninstallPlan,
    graphtraj_home: Path,
    *,
    predicate: Callable[[object], bool],
) -> None:
    """Queue removal of matching ``projects.json`` entries and their usage caches."""
    projects_file = graphtraj_home / "projects.json"
    if not projects_file.exists() and not projects_file.is_symlink():
        return

    document, projects = _load_projects_index(projects_file)

    kept: list[Any]         = []
    removed_ids: list[str]  = []
    removed_keys: list[str] = []

    for entry in projects:
        if predicate(entry):
            entry_id = entry.get("id") if isinstance(entry, dict) else None
            if isinstance(entry_id, str):
                removed_ids.append(entry_id)
                removed_keys.append(f"projects[{entry_id}]")
            else:
                removed_keys.append(f"projects[{entry.get('root', '?')}]")
        else:
            kept.append(entry)

    if not removed_keys:
        return

    selected = document.get("selected")
    if selected in removed_ids:
        next_selected = next(
            (item["id"] for item in kept if isinstance(item, dict) and isinstance(item.get("id"), str)),
            None,
        )
        selected = next_selected
        removed_keys.append("selected")

    updated = {**document, "projects": kept, "selected": selected}
    plan.json_rewrites.append(_JsonRewrite(
        path=projects_file,
        document=updated,
        remove_keys=removed_keys,
        mode=0o600,
    ))

    # Delete desktop usage-history caches keyed by sha256(project.id).
    history_dir = graphtraj_home / "usage-history"
    for project_id in removed_ids:
        digest = hashlib.sha256(project_id.encode("utf-8")).hexdigest()
        for suffix in _USAGE_HISTORY_SUFFIXES:
            cache_file = history_dir / f"{digest}{suffix}"
            if cache_file.exists() or cache_file.is_symlink():
                plan.delete_paths.append(cache_file)


def _plan_antigravity_plugin(plan: _UninstallPlan, project: Path) -> None:
    """Queue removal of ``<project>/.agents/plugins/graphtraj`` and empty parents."""
    plugin_dir = project / ".agents" / "plugins" / ANTIGRAVITY_PLUGIN
    if os.path.lexists(plugin_dir):
        plan.delete_paths.append(plugin_dir)
        plan.prune_dirs.extend([plugin_dir.parent, plugin_dir.parent.parent])


def _plan_agents_entry_skill(plan: _UninstallPlan, project: Path) -> None:
    """Queue removal of GraphTraj-managed ``<project>/.agents/skills/graphtraj/``."""
    skill_dir = project / AGENTS_ENTRY_SKILL
    if managed_entry_skill(skill_dir):
        plan.delete_paths.extend([skill_dir / "SKILL.md", skill_dir / CLAUDE_ENTRY_MARKER])
        plan.prune_dirs.extend([skill_dir, skill_dir.parent, project / ".agents"])
    elif (skill_dir / CLAUDE_ENTRY_MARKER).is_file():
        plan.reminders.append({
            "path":   str(skill_dir / "SKILL.md"),
            "reason": "Entry Skill changed after GraphTraj wrote it; kept—remove it manually if desired.",
        })


def _plan_agents_manuals(plan: _UninstallPlan, project: Path) -> None:
    """Queue removal of unmodified GraphTraj-managed files under ``<project>/.agents/manuals/``."""
    manuals_dir = project / AGENTS_MANUALS_DIR
    marker      = manuals_dir / MANUALS_MARKER
    if not os.path.lexists(str(marker)) or marker.is_symlink() or not marker.is_file():
        return

    document = _load_json_object(marker)
    files    = document.get("files")
    if not isinstance(files, dict):
        raise ValueError(f'{marker}: "files" is not a JSON object; left unchanged.')

    has_preserved_tracked = False
    for rel, recorded_sha in sorted(files.items()):
        if not isinstance(rel, str) or not isinstance(recorded_sha, str):
            continue
        target = safe_relative_manual_path(manuals_dir, rel)
        if target is None:
            continue
        if has_symlink_component(manuals_dir, target):
            has_preserved_tracked = True
            plan.reminders.append({
                "path":   str(target),
                "reason": "Managed manual changed after GraphTraj wrote it; kept—remove it manually if desired.",
            })
            continue
        if not os.path.lexists(str(target)):
            continue
        if target.is_file():
            current_sha = hashlib.sha256(target.read_bytes()).hexdigest()
            if current_sha == recorded_sha:
                plan.delete_paths.append(target)
                parent = target.parent
                while parent != manuals_dir and parent != project:
                    plan.prune_dirs.append(parent)
                    parent = parent.parent
                continue
        has_preserved_tracked = True
        plan.reminders.append({
            "path":   str(target),
            "reason": "Managed manual changed after GraphTraj wrote it; kept—remove it manually if desired.",
        })

    if not has_preserved_tracked:
        plan.delete_paths.append(marker)
        plan.prune_dirs.extend([manuals_dir, project / ".agents"])


def _plan_project_codex(plan: _UninstallPlan, project: Path) -> None:
    """Strip GraphTraj entries from project-local ``.codex/config.toml`` and ``.codex/hooks.json``."""
    codex_dir   = project / ".codex"
    config_file = codex_dir / "config.toml"
    if config_file.exists() or config_file.is_symlink():
        try:
            text = config_file.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            raise ValueError(f"{config_file}: unreadable TOML ({error}); left unchanged.") from None
        remaining, removed = strip_codex_config_toml(text, config_file)
        if removed:
            if remaining is None:
                plan.delete_paths.append(config_file)
                plan.prune_dirs.append(codex_dir)
            else:
                plan.text_rewrites.append(_TextRewrite(
                    path=config_file,
                    content=remaining,
                    remove_keys=["mcp_servers.graphtraj"],
                ))

    hooks_file = codex_dir / "hooks.json"
    if hooks_file.exists() or hooks_file.is_symlink():
        _plan_project_codex_hooks(plan, hooks_file, codex_dir)


def _is_codex_graphtraj_hook(hook: object) -> bool:
    """Return whether one Codex hook command runs GraphTraj's stop_hook module."""
    return (
        isinstance(hook, dict)
        and isinstance(hook.get("command"), str)
        and CODEX_STOP_HOOK_MODULE in hook["command"]
    )


def _plan_project_codex_hooks(plan: _UninstallPlan, hooks_file: Path, codex_dir: Path) -> None:
    """Strip GraphTraj ``stop_hook`` entries from project ``.codex/hooks.json``."""
    document = _load_json_object(hooks_file)
    hooks    = document.get("hooks")
    if not isinstance(hooks, dict):
        return

    updated      = dict(document)
    new_hooks    = dict(hooks)
    removed_keys: list[str] = []

    for event in ("SessionStart", "Stop", "SessionEnd"):
        entries = new_hooks.get(event)
        if not isinstance(entries, list):
            continue
        kept_entries: list[Any] = []
        removed = False
        for entry in entries:
            if isinstance(entry, dict) and isinstance(entry.get("hooks"), list):
                kept_items = [item for item in entry["hooks"] if not _is_codex_graphtraj_hook(item)]
                if len(kept_items) != len(entry["hooks"]):
                    removed = True
                    if kept_items:
                        kept_entries.append({**entry, "hooks": kept_items})
                    continue
            kept_entries.append(entry)

        if removed:
            removed_keys.append(f"hooks.{event}[graphtraj]")
            if kept_entries:
                new_hooks[event] = kept_entries
            else:
                del new_hooks[event]

    if not removed_keys:
        return

    if new_hooks:
        updated["hooks"] = new_hooks
    else:
        del updated["hooks"]

    if not updated:
        plan.delete_paths.append(hooks_file)
        plan.prune_dirs.append(codex_dir)
    else:
        plan.json_rewrites.append(_JsonRewrite(
            path=hooks_file,
            document=updated,
            remove_keys=removed_keys,
        ))


def _plan_claude_host(plan: _UninstallPlan, project: Path) -> None:
    """Queue removal of GraphTraj's Claude Code plugin, entry Skill, settings keys, and MCP entry."""
    claude_dir = project / ".claude"

    # 1. Plugin directory under .claude/skills/graphtraj-claude-host/
    plugin_dir = claude_dir / "skills" / _CLAUDE_PLUGIN_NAME
    if os.path.lexists(plugin_dir):
        plan.delete_paths.append(plugin_dir)
        plan.prune_dirs.extend([plugin_dir.parent, claude_dir])

    # The entry Skill configuration copied, only while it is the text GraphTraj
    # wrote; other files in its directory stay, and so does a user's edit.
    skill_dir = project / CLAUDE_ENTRY_SKILL
    if managed_entry_skill(skill_dir):
        plan.delete_paths.extend([skill_dir / "SKILL.md", skill_dir / CLAUDE_ENTRY_MARKER])
        plan.prune_dirs.extend([skill_dir, skill_dir.parent, claude_dir])
    elif (skill_dir / CLAUDE_ENTRY_MARKER).is_file():
        plan.reminders.append({
            "path": str(skill_dir / "SKILL.md"),
            "reason": "Entry Skill changed after GraphTraj wrote it; kept—remove it manually if desired.",
        })

    # 2. .claude/settings.local.json (GraphTraj env vars and Stop hook only)
    settings_file = claude_dir / "settings.local.json"
    if settings_file.exists() or settings_file.is_symlink():
        _plan_claude_settings(plan, settings_file, claude_dir)

    # 3. .mcp.json (mcpServers.graphtraj and legacy mcpServers.agents pointing at GraphTraj)
    mcp_file = project / ".mcp.json"
    if mcp_file.exists() or mcp_file.is_symlink():
        _plan_claude_mcp(plan, mcp_file)


def _is_graphtraj_stop_hook(hook: object) -> bool:
    """Return whether a single hook definition belongs to GraphTraj's Claude Stop check."""
    if not isinstance(hook, dict) or not isinstance(hook.get("command"), str):
        return False
    command = hook["command"]
    return any(marker in command for marker in _CLAUDE_STOP_HOOK_MARKERS)


def _plan_claude_settings(plan: _UninstallPlan, settings_file: Path, claude_dir: Path) -> None:
    """Strip GraphTraj keys from ``.claude/settings.local.json``, deleting if empty."""
    document     = _load_json_object(settings_file)
    updated      = dict(document)
    removed_keys: list[str] = []

    env = updated.get("env")
    if isinstance(env, dict):
        new_env = dict(env)
        for key in _CLAUDE_ENV_KEYS:
            if key in new_env:
                del new_env[key]
                removed_keys.append(f"env.{key}")
        if new_env:
            updated["env"] = new_env
        elif "env" in updated and removed_keys:
            del updated["env"]

    # The completion check writes a Stop hook and a SessionEnd hook.
    for event in ("Stop", "SessionEnd"):
        hooks = updated.get("hooks")
        if not (isinstance(hooks, dict) and isinstance(hooks.get(event), list)):
            continue
        new_entries: list[Any] = []
        removed = False

        for entry in hooks[event]:
            if isinstance(entry, dict) and isinstance(entry.get("hooks"), list):
                kept_hooks = [item for item in entry["hooks"] if not _is_graphtraj_stop_hook(item)]
                if len(kept_hooks) != len(entry["hooks"]):
                    removed = True
                    if kept_hooks:
                        new_entries.append({**entry, "hooks": kept_hooks})
                    continue
            new_entries.append(entry)

        if removed:
            removed_keys.append(f"hooks.{event}[graphtraj]")
            new_hooks = dict(hooks)
            if new_entries:
                new_hooks[event] = new_entries
            else:
                del new_hooks[event]
            if new_hooks:
                updated["hooks"] = new_hooks
            else:
                del updated["hooks"]

    if not removed_keys:
        return

    if not updated:
        plan.delete_paths.append(settings_file)
        plan.prune_dirs.append(claude_dir)
    else:
        plan.json_rewrites.append(_JsonRewrite(
            path=settings_file,
            document=updated,
            remove_keys=removed_keys,
        ))


def _is_graphtraj_mcp_server(entry: object) -> bool:
    """Return whether an ``.mcp.json`` server entry launches GraphTraj's Claude host."""
    if not isinstance(entry, dict) or not isinstance(entry.get("args"), list):
        return False
    return any(isinstance(arg, str) and _CLAUDE_HOST_MODULE in arg for arg in entry["args"])


def _plan_claude_mcp(plan: _UninstallPlan, mcp_file: Path) -> None:
    """Strip GraphTraj MCP server entries from ``.mcp.json``, deleting if empty."""
    document = _load_json_object(mcp_file)
    if "mcpServers" not in document:
        return
    servers = document["mcpServers"]
    if not isinstance(servers, dict):
        raise ValueError(f'{mcp_file}: "mcpServers" is not a JSON object; left unchanged.')

    updated_servers         = dict(servers)
    removed_keys: list[str] = []

    for key in (CLAUDE_SERVER["name"], CLAUDE_OLD_SERVER):
        if key in updated_servers and _is_graphtraj_mcp_server(updated_servers[key]):
            del updated_servers[key]
            removed_keys.append(f"mcpServers.{key}")

    if not removed_keys:
        return

    updated = {**document, "mcpServers": updated_servers}
    if not updated_servers and set(updated) == {"mcpServers"}:
        plan.delete_paths.append(mcp_file)
    else:
        plan.json_rewrites.append(_JsonRewrite(
            path=mcp_file,
            document=updated,
            remove_keys=removed_keys,
        ))


def _plan_git_document_exclude(plan: _UninstallPlan, project: Path) -> None:
    """Queue removal of ``<git-dir>/graphtraj-document-exclude`` and config restoration."""
    result = subprocess.run(
        ["git", "-C", str(project), "rev-parse", "--absolute-git-dir"],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        return

    git_dir = Path(result.stdout.strip())
    exclude = git_dir / "graphtraj-document-exclude"
    if not exclude.exists() and not exclude.is_symlink():
        return

    current_res = subprocess.run(
        ["git", "-C", str(project), "config", "--worktree", "--path", "--get", "core.excludesFile"],
        text=True,
        capture_output=True,
    )
    current = current_res.stdout.strip() if current_res.returncode == 0 else ""

    points_to_exclude = bool(current) and (
        os.path.abspath(current) == os.path.abspath(exclude)
        or Path(current).resolve() == exclude.resolve()
    )

    if not points_to_exclude:
        return

    plan.delete_paths.append(exclude)
    orig_res = subprocess.run(
        ["git", "-C", str(project), "config", "--worktree", "--get", "graphtraj.originalExcludesFile"],
        text=True,
        capture_output=True,
    )
    has_original = orig_res.returncode == 0
    original     = orig_res.stdout.strip() if has_original else None
    plan.git_restore = _GitExcludeRestore(
        project=project,
        exclude_file=exclude,
        original_excludes_file=original or None,
        has_original_key=has_original,
    )


def _plan_legacy_codex_guard(plan: _UninstallPlan, project: Path) -> None:
    """Queue removal of the obsolete ``<project>/.codex/hooks/worktree_guard.py``."""
    store = CodexProjectFiles.runtime_store(project)
    if CodexProjectFiles.has_obsolete_guard(store):
        guard = CodexProjectFiles.obsolete_guard(store)
        plan.delete_paths.append(guard)
        plan.prune_dirs.extend([guard.parent, store])


def _collect_reminders(
    plan: _UninstallPlan,
    home: Path,
    *,
    project: Path | None,
    candidates: set[str],
) -> None:
    """Scan user-maintained config files read-only for GraphTraj references."""
    user_files = [
        home / ".codex" / "config.toml",
        home / ".codex" / "hooks.json",
        home / ".claude" / "settings.json",
    ]

    for path in user_files:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not _GRAPHTRAJ_TEXT_PATTERN.search(text):
            continue

        if candidates and any(candidate in text for candidate in candidates):
            reason = (
                "User-managed file references GraphTraj for this project; "
                "never modified automatically—review and edit manually if desired."
            )
        else:
            reason = (
                "User-managed file contains GraphTraj references (e.g. graphtraj-mcp or stop_hook); "
                "never modified automatically—review and edit manually if desired."
            )
        plan.reminders.append({"path": str(path), "reason": reason})


def _detect_live_processes(project: Path) -> list[dict[str, str]]:
    """Return active GraphTraj host channels or Runner workers serving ``project``."""
    live: list[dict[str, str]] = []

    host_specs = (
        (
            "antigravity-host",
            project / ANTIGRAVITY_CONFIG,
            project / ".graphtraj" / "antigravity-host" / "live" / "channel.json",
        ),
        (
            "claude-host",
            project / ".graphtraj" / "claude-host" / "config.json",
            project / ".graphtraj" / "claude-host" / "live" / "channel.json",
        ),
    )

    for kind, config_path, default_channel in host_specs:
        channel_candidates = [default_channel]
        if config_path.is_file():
            try:
                config = json.loads(config_path.read_text(encoding="utf-8"))
                configured = config.get("channel_file") if isinstance(config, dict) else None
                if isinstance(configured, str) and configured:
                    configured_path = Path(configured)
                    if configured_path not in channel_candidates:
                        channel_candidates.append(configured_path)
            except (OSError, UnicodeError, ValueError):
                pass

        for channel_file in channel_candidates:
            if not channel_file.exists():
                continue
            try:
                require_free_channel(channel_file)
            except AgentsError as error:
                if error.code == "host-busy":
                    live.append({
                        "project": str(project),
                        "kind":    kind,
                        "detail":  error.message,
                    })

    # Active Runner Worker sessions under the project's Runner directory.
    sessions_root = runner_directory(project) / "sessions"
    if sessions_root.is_dir() and not sessions_root.is_symlink():
        for entry in sorted(sessions_root.iterdir()):
            if entry.is_dir() and not entry.is_symlink() and any_ownership_held(entry):
                live.append({
                    "project": str(project),
                    "kind":    "runner-worker",
                    "detail":  f"Active Runner session '{entry.name}' holds an ownership lock.",
                })

    return live


def _write_text_atomically(path: Path, content: str, *, mode: int | None = None) -> None:
    """Write UTF-8 text to ``path`` via an atomic temp-file replace."""
    existing_mode: int | None = mode
    if existing_mode is None:
        try:
            existing_mode = path.stat().st_mode & 0o777
        except OSError:
            existing_mode = None

    descriptor, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if existing_mode is not None:
            os.chmod(tmp_path, existing_mode)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _write_json_atomically(path: Path, document: dict[str, Any], *, mode: int | None = None) -> None:
    """Write ``document`` as UTF-8 JSON to ``path`` via an atomic temp-file replace."""
    _write_text_atomically(
        path,
        json.dumps(document, indent=2, ensure_ascii=False) + "\n",
        mode=mode,
    )


def _remove_path(path: Path) -> None:
    """Delete one file, symlink, or directory tree without following symlinks."""
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path)


def _apply_plan(plan: _UninstallPlan) -> None:
    """Apply every planned rewrite, Git config restoration, deletion, and empty-dir prune."""
    # 1. Partial JSON and text rewrites first.
    for rewrite in plan.json_rewrites:
        _write_json_atomically(rewrite.path, rewrite.document, mode=rewrite.mode)
    for rewrite in plan.text_rewrites:
        _write_text_atomically(rewrite.path, rewrite.content)

    # 2. Restore Git worktree core.excludesFile before removing the exclude file.
    if plan.git_restore is not None:
        restore = plan.git_restore
        if restore.original_excludes_file:
            subprocess.run(
                ["git", "-C", str(restore.project), "config", "--worktree",
                 "core.excludesFile", restore.original_excludes_file],
                check=True,
                text=True,
                capture_output=True,
            )
        else:
            subprocess.run(
                ["git", "-C", str(restore.project), "config", "--worktree",
                 "--unset", "core.excludesFile"],
                text=True,
                capture_output=True,
            )
        if restore.has_original_key:
            subprocess.run(
                ["git", "-C", str(restore.project), "config", "--worktree",
                 "--unset", "graphtraj.originalExcludesFile"],
                text=True,
                capture_output=True,
            )

    # 3. Delete files and directories.
    for path in plan.delete_paths:
        _remove_path(path)

    # 4. Prune now-empty parent directories (deepest first).
    pruned_order = sorted(
        {directory for directory in plan.prune_dirs},
        key=lambda path: len(path.parts),
        reverse=True,
    )
    for directory in pruned_order:
        if directory.is_dir() and not directory.is_symlink():
            try:
                directory.rmdir()
            except OSError:
                pass
