"""Fail-closed cleanup for historical GraphTraj-attributed native Runtime sessions.

Matches only native Runtime conversations positively proven to be:
1. ``ephemeral_checker_or_probe``: recorded under ``<runner>/main-sessions/*/checks/*``
   or carrying a recorded workspace/cwd basename starting with
   ``graphtraj-antigravity-checker-`` or ``graftling-agy-models-``; or
2. ``retired_or_cleaned_child``: recorded as a child/member session in this
   project's ``.graphtraj`` state (retired Runner/trace records, retired
   ``swarm/control/agents/*.json`` records, or Worldline member events) where
   the member is retired or its owning Task is ``integrated``/``cancelled``
   with its Task Worktree already cleaned up.

Every Main session, the active caller's own session, every active/standby
member of an unfinished Task or Task whose Worktree still exists, every live
check, and every unattributed user conversation are unconditionally excluded
(``skipped_protected``) and never modified or deleted. GraphTraj traces and
graftling normalized Session v5 archives are never touched.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import unquote, urlsplit

import yaml
from graftling import cleanup_native_session

from graphtraj import file_lock
from graphtraj.configuration.project_configuration import load_project_configuration
from graphtraj.configuration.runtime_probe import SUPPORTED_RUNTIMES
from graphtraj.execution.main_continuity import claims as main_continuity_claims
from graphtraj.execution.runner_connection import current_parent_connection
from graphtraj.execution.runner_heartbeat import ownership_is_held
from graphtraj.execution.runner_models import RunnerError
from graphtraj.execution.runner_status import (
    NativeCaller,
    caller_alias,
    retained_session_directories,
)
from graphtraj.graph.delivery_worldline import read_worldline
from graphtraj.interfaces.agents import swarm_root
from graphtraj.runtimes.runtime_adapter import current_host_connection
from graphtraj.workspace.runner_project import (
    discover_project_root,
    discover_runner_directory,
)

EPHEMERAL_WORKSPACE_PREFIXES = (
    "graphtraj-antigravity-checker-",
    "graftling-agy-models-",
)
_PBTXT_WORKSPACE_LINE = re.compile(
    r"""^\s*(?:workspace|workspace_path|workspace_uri|workspaces|cwd)\s*[:=]\s*(?:"([^"\r\n]+)"|'([^'\r\n]+)')\s*[,;]?\s*$"""
)
_PROTECTION_PRIORITY = {
    "main_session":             0,
    "caller_session":           1,
    "live_check":               2,
    "active_or_standby_member": 3,
}
_UNATTRIBUTED_LIST_LIMIT = 100
_CALLER_ENV_HINTS = (
    ("antigravity", "ANTIGRAVITY_CONVERSATION_ID"),
    ("codex",       "CODEX_THREAD_ID"),
    ("claude",      "CLAUDE_SESSION_ID"),
)


def _valid_session_id(value: object) -> bool:
    """Return whether ``value`` is a safe, non-empty native Session identifier."""
    return (
        isinstance(value, str)
        and bool(value)
        and value not in {".", ".."}
        and not any(ch in value for ch in ("/", "\\", "\x00"))
    )


def _valid_runtime(value: object) -> bool:
    """Return whether ``value`` names a supported Runtime."""
    return isinstance(value, str) and value in SUPPORTED_RUNTIMES


def _select_runtimes(runtimes: Sequence[str] | None) -> tuple[str, ...]:
    """Validate and normalize the selected Runtime list (default: all 5)."""
    if not runtimes:
        return SUPPORTED_RUNTIMES
    selected: list[str] = []
    for item in runtimes:
        if not _valid_runtime(item):
            raise ValueError(
                f"Unsupported runtime {item!r}; choose from {', '.join(SUPPORTED_RUNTIMES)}."
            )
        if item not in selected:
            selected.append(item)
    return tuple(selected)


def _workspace_prefix_match(text: object) -> str | None:
    """Return the matched ephemeral workspace basename for a structured path or ``file://`` URI."""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw:
        return None
    if raw.lower().startswith("file://"):
        raw = unquote(urlsplit(raw).path)
    normalized = raw.rstrip("/\\")
    if not normalized:
        return None
    name = re.split(r"[/\\]", normalized)[-1]
    for prefix in EPHEMERAL_WORKSPACE_PREFIXES:
        if name.startswith(prefix):
            return name
    return None


def _check_is_live(check_dir: Path) -> bool:
    """Return whether a live completion-check process currently owns ``check_dir``."""
    if (check_dir / "execution.yml").exists():
        return False
    if os.name == "nt":
        # Fail-closed on Windows where flock is unavailable: a check without execution.yml stays protected.
        return True
    try:
        descriptor = os.open(check_dir, os.O_RDONLY)
    except OSError:
        return False
    try:
        try:
            file_lock.flock(descriptor, file_lock.LOCK_EX | file_lock.LOCK_NB)
        except OSError:
            return True
        return False
    finally:
        os.close(descriptor)


def _read_mapping(path: Path, loader: Callable[[str], Any]) -> dict[str, Any] | None:
    """Read one non-symlink structured text file via ``loader`` and return its mapping, or ``None``."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        loaded = loader(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, yaml.YAMLError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _read_first_jsonl_object(path: Path, *, max_lines: int = 8) -> dict[str, Any] | None:
    """Read the first JSON object line (up to ``max_lines``) from a JSONL file."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            for _ in range(max_lines):
                line = stream.readline(65536)
                if not line:
                    break
                line = line.strip()
                if not line:
                    continue
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    return parsed
    except (OSError, ValueError):
        return None
    return None


def _scan_antigravity_workspace_prefix(app_data: Path, session_id: str) -> str | None:
    """Inspect only structured workspace/cwd metadata fields in ``annotations/<id>.pbtxt``.

    Never inspects conversation transcript bytes (``conversations/<id>.pb``) or
    artifact contents (``brain/<id>/*``), so user conversations that merely
    mention an ephemeral directory prefix cannot be misattributed.
    """
    annotations_file = app_data / "annotations" / f"{session_id}.pbtxt"
    if not annotations_file.is_file() or annotations_file.is_symlink():
        return None
    try:
        text = annotations_file.read_bytes()[:256 * 1024].decode("utf-8", errors="ignore")
    except OSError:
        return None
    for line in text.splitlines():
        match = _PBTXT_WORKSPACE_LINE.match(line)
        if match is None:
            continue
        value = match.group(1) if match.group(1) is not None else match.group(2)
        matched = _workspace_prefix_match(value)
        if matched is not None:
            return matched
    return None


def _antigravity_homes(
    override: Path | str | Sequence[Path | str] | None,
) -> tuple[list[Path], bool]:
    """Return ``(homes_to_scan, is_explicit_override)`` for Antigravity."""
    if override is not None:
        if isinstance(override, (Path, str)):
            return [Path(override)], True
        return [Path(item) for item in override], True
    gemini = Path.home() / ".gemini"
    return [gemini / "graftling-children", gemini / "antigravity-cli"], False


def _legacy_graftling_children_dirs(homes: Sequence[Path]) -> list[Path]:
    """Return unique candidate legacy ``graftling-children`` directories for scanned Antigravity homes."""
    candidates: list[Path] = []
    seen:       set[Path]  = set()
    for home in homes:
        target = home if home.name == "graftling-children" else home.parent / "graftling-children"
        key    = target if target.is_symlink() else target.resolve(strict=False)
        if key not in seen:
            seen.add(key)
            candidates.append(target)
    return candidates


def _tree_has_file_or_symlink(root: Path) -> bool:
    """Return whether ``root`` holds any file, symlink, or unreadable entry (fail-closed)."""
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(current.iterdir())
        except OSError:
            return True
        for entry in entries:
            if entry.is_symlink() or not entry.is_dir():
                return True
            stack.append(entry)
    return False


def _is_empty_legacy_graftling_children(directory: Path) -> bool:
    """Return whether ``directory`` is a non-symlink ``graftling-children`` dir with zero session files."""
    if directory.is_symlink() or not directory.is_dir():
        return False
    try:
        top_entries = list(directory.iterdir())
    except OSError:
        return False
    if any(entry.is_symlink() for entry in top_entries):
        return False

    for subdir, suffix in (
        ("conversations", ".pb"),
        ("annotations",   ".pbtxt"),
        ("implicit",      ".pb"),
    ):
        folder = directory / subdir
        if folder.is_symlink():
            return False
        if not folder.exists():
            continue
        if not folder.is_dir():
            return False
        try:
            for entry in folder.iterdir():
                if entry.is_symlink() or entry.name.endswith(suffix):
                    return False
        except OSError:
            return False

    brain = directory / "brain"
    if brain.is_symlink():
        return False
    if brain.exists():
        if not brain.is_dir():
            return False
        try:
            for entry in brain.iterdir():
                if entry.is_symlink() or not entry.is_dir():
                    return False
                if _tree_has_file_or_symlink(entry):
                    return False
        except OSError:
            return False
    return True


def _sweep_empty_legacy_graftling_children(homes: Sequence[Path]) -> None:
    """Best-effort remove empty legacy ``graftling-children`` directories after applying Antigravity cleanup."""
    for target in _legacy_graftling_children_dirs(homes):
        if _is_empty_legacy_graftling_children(target):
            try:
                shutil.rmtree(target)
            except OSError:
                pass


def _scan_antigravity(
    homes: Sequence[Path],
) -> dict[str, dict[str, Any]]:
    """Discover on-disk Antigravity native sessions and any ephemeral workspace prefix."""
    found: dict[str, dict[str, Any]] = {}

    def record(session_id: str, home: Path) -> None:
        if not _valid_session_id(session_id):
            return
        entry = found.setdefault(session_id, {"homes": [], "workspace_prefix": None})
        if home not in entry["homes"]:
            entry["homes"].append(home)
        if entry["workspace_prefix"] is None:
            entry["workspace_prefix"] = _scan_antigravity_workspace_prefix(home, session_id)

    for home in homes:
        if not home.is_dir():
            continue
        for subdir, suffix in (
            ("brain",         None),
            ("conversations", ".pb"),
            ("annotations",   ".pbtxt"),
            ("implicit",      ".pb"),
        ):
            folder = home / subdir
            if not folder.is_dir():
                continue
            try:
                for entry in sorted(folder.iterdir()):
                    if suffix is None:
                        if entry.is_dir() or entry.is_symlink():
                            record(entry.name, home)
                    elif entry.name.endswith(suffix):
                        record(entry.name[: -len(suffix)], home)
            except OSError:
                continue
    return found


def _scan_codex(home: Path) -> dict[str, dict[str, Any]]:
    """Discover on-disk Codex native sessions (rollout JSONL and read-only SQLite threads)."""
    found: dict[str, dict[str, Any]] = {}
    if not home.is_dir():
        return found

    for folder in (home / "sessions", home / "archived_sessions"):
        if not folder.is_dir():
            continue
        try:
            for path in sorted(folder.rglob("*.jsonl")):
                if not path.is_file() or path.is_symlink():
                    continue
                meta = _read_first_jsonl_object(path, max_lines=4)
                payload = meta.get("payload") if isinstance(meta, dict) and isinstance(meta.get("payload"), dict) else {}
                session_id = payload.get("id") or (meta.get("id") if isinstance(meta, dict) else None)
                if not _valid_session_id(session_id):
                    # Rollout filenames typically end with -<uuid>.jsonl or equal <id>.jsonl.
                    stem = path.stem
                    session_id = stem
                if not _valid_session_id(session_id):
                    continue
                cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
                entry = found.setdefault(session_id, {"homes": [home], "workspace_prefix": None})
                if entry["workspace_prefix"] is None:
                    entry["workspace_prefix"] = _workspace_prefix_match(cwd)
        except OSError:
            continue

    for db_path in sorted(home.glob("state_*.sqlite")):
        if db_path.is_symlink() or not db_path.is_file():
            continue
        connection = None
        try:
            connection = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=2.0)
            try:
                rows = connection.execute(
                    "SELECT id, cwd FROM threads WHERE COALESCE(archived, 0) = 0"
                ).fetchall()
            except sqlite3.OperationalError:
                try:
                    rows = connection.execute("SELECT id, cwd FROM threads").fetchall()
                except sqlite3.OperationalError:
                    rows = [(row[0], None) for row in connection.execute("SELECT id FROM threads").fetchall()]
            for session_id, cwd in rows:
                if not _valid_session_id(session_id):
                    continue
                entry = found.setdefault(session_id, {"homes": [home], "workspace_prefix": None})
                if entry["workspace_prefix"] is None:
                    entry["workspace_prefix"] = _workspace_prefix_match(cwd)
        except sqlite3.Error:
            continue
        finally:
            if connection is not None:
                connection.close()
    return found


def _scan_claude(home: Path) -> dict[str, dict[str, Any]]:
    """Discover on-disk Claude Code native sessions under ``projects/``."""
    found: dict[str, dict[str, Any]] = {}
    projects = home / "projects"
    if not projects.is_dir():
        return found

    def inspect_jsonl(path: Path) -> None:
        if path.is_symlink() or not path.is_file() or path.suffix != ".jsonl":
            return
        session_id = path.stem
        if not _valid_session_id(session_id):
            return
        entry = found.setdefault(session_id, {"homes": [home], "workspace_prefix": None})
        if entry["workspace_prefix"] is None:
            first = _read_first_jsonl_object(path, max_lines=6)
            cwd = first.get("cwd") if isinstance(first, dict) else None
            entry["workspace_prefix"] = _workspace_prefix_match(cwd)

    try:
        for item in sorted(projects.iterdir()):
            if item.is_file() and item.suffix == ".jsonl":
                inspect_jsonl(item)
            elif item.is_dir() and not item.is_symlink():
                for child in sorted(item.iterdir()):
                    if child.is_file() and child.suffix == ".jsonl":
                        inspect_jsonl(child)
    except OSError:
        pass
    return found


def _scan_dsh(home: Path) -> dict[str, dict[str, Any]]:
    """Discover on-disk DSH native sessions without reading credentials or user config."""
    found: dict[str, dict[str, Any]] = {}
    if not home.is_dir():
        return found

    for folder in (home / "sessions", home / "data" / "sessions", home / "dsh-native"):
        if not folder.is_dir():
            continue
        try:
            for item in sorted(folder.iterdir()):
                if item.is_symlink():
                    continue
                if item.is_dir():
                    session_id = item.name
                    cwd = None
                elif item.name.endswith(".jsonl.gz"):
                    session_id = item.name[: -len(".jsonl.gz")]
                    cwd = None
                elif item.suffix in {".jsonl", ".json"}:
                    session_id = item.stem
                    first = _read_first_jsonl_object(item, max_lines=4)
                    cwd = first.get("cwd") if isinstance(first, dict) else None
                else:
                    continue
                if not _valid_session_id(session_id):
                    continue
                entry = found.setdefault(session_id, {"homes": [home], "workspace_prefix": None})
                if entry["workspace_prefix"] is None:
                    entry["workspace_prefix"] = _workspace_prefix_match(cwd)
        except OSError:
            continue
    return found


def _scan_pi(home: Path) -> dict[str, dict[str, Any]]:
    """Discover on-disk Pi native sessions under ``sessions/``."""
    found: dict[str, dict[str, Any]] = {}
    sessions_dir = home / "sessions"
    if not sessions_dir.is_dir():
        return found

    try:
        for path in sorted(sessions_dir.rglob("*.jsonl")):
            if path.is_symlink() or not path.is_file():
                continue
            header = _read_first_jsonl_object(path, max_lines=2)
            session_id = None
            cwd = None
            if isinstance(header, dict) and header.get("type") == "session":
                session_id = header.get("id")
                cwd = header.get("cwd")
            if not _valid_session_id(session_id):
                stem = path.stem
                session_id = stem.rsplit("_", 1)[-1] if "_" in stem else stem
            if not _valid_session_id(session_id):
                continue
            entry = found.setdefault(session_id, {"homes": [home], "workspace_prefix": None})
            if entry["workspace_prefix"] is None:
                entry["workspace_prefix"] = _workspace_prefix_match(cwd)
    except OSError:
        pass
    return found


def _default_runtime_home(runtime: str) -> Path:
    """Return the default single native home directory for non-Antigravity runtimes."""
    if runtime == "codex":
        return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if runtime == "claude":
        return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    if runtime == "dsh":
        return Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh")
    return Path(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent")


def _extract_swarm_sessions(record: Mapping[str, Any]) -> list[str]:
    """Return every unique native session ID recorded in a ``swarm/control/agents/*.json`` file."""
    found: list[str] = []

    def add(value: object) -> None:
        if _valid_session_id(value) and value not in found:
            found.append(str(value))

    add(record.get("session"))
    for entry in record.get("sessions") or ():
        if isinstance(entry, str):
            add(entry)
        elif isinstance(entry, Mapping):
            add(entry.get("session") or entry.get("id"))
    for execution in record.get("executions") or ():
        if isinstance(execution, Mapping):
            add(execution.get("session"))
    return found


def clean_native_sessions(
    cwd: Path | str,
    *,
    apply: bool = False,
    runtimes: Sequence[str] | None = None,
    runtime_homes: Mapping[str, Path | str | Sequence[Path | str]] | None = None,
    caller_sessions: Sequence[tuple[str, str]] = (),
) -> dict[str, Any]:
    """Preview (``apply=False``) or execute (``apply=True``) fail-closed native session cleanup.

    Parameters
    ----------
    cwd
        Working directory inside the GraphTraj project (or Harness Project Root).
    apply
        When ``False`` (default), performs a read-only dry-run preview without
        modifying or deleting any native Runtime session. When ``True``, invokes
        ``graftling.cleanup_native_session`` on positively attributed eligible
        candidates only.
    runtimes
        Optional subset of ``("antigravity", "claude", "codex", "dsh", "pi")``.
        Omit or pass ``None`` to inspect all five runtimes.
    runtime_homes
        Optional test/rehearsal override mapping Runtime names to isolated home
        directory path(s). Never exposed as an MCP or CLI argument.
    caller_sessions
        Optional explicit ``(runtime, session_id)`` pairs to mark as active
        caller sessions in addition to automatic host/caller detection.

    Returns
    -------
    dict
        Structured report containing ``mode``, ``project``, ``runtimes``,
        ``summary``, ``candidates``, and ``skipped_protected``.
    """
    selected_runtimes = _select_runtimes(runtimes)
    project_root      = discover_project_root(Path(cwd))
    configuration     = load_project_configuration(project_root)
    runner_directory  = discover_runner_directory(project_root)

    # Managed child subagents cannot clean project native sessions; Main and plain user CLI may.
    caller = caller_alias(runner_directory)
    if caller is not None and not isinstance(caller, NativeCaller):
        raise RunnerError(
            "authority-denied",
            "Only Main or the user may run native session cleanup.",
        )

    protected: dict[tuple[str, str], str] = {}
    eligible:  dict[tuple[str, str], tuple[str, str]] = {}

    def mark_protected(runtime: object, session_id: object, reason: str) -> None:
        if not _valid_runtime(runtime) or not _valid_session_id(session_id):
            return
        key = (str(runtime), str(session_id))
        existing = protected.get(key)
        if existing is None or _PROTECTION_PRIORITY[reason] < _PROTECTION_PRIORITY[existing]:
            protected[key] = reason

    def mark_eligible(runtime: object, session_id: object, category: str, provenance: str) -> None:
        if not _valid_runtime(runtime) or not _valid_session_id(session_id):
            return
        key = (str(runtime), str(session_id))
        # Prefer ephemeral_checker_or_probe when both apply, otherwise keep first provenance.
        if key not in eligible or (
            category == "ephemeral_checker_or_probe"
            and eligible[key][0] != "ephemeral_checker_or_probe"
        ):
            eligible[key] = (category, provenance)

    # 1. Protect active caller's own session(s).
    if isinstance(caller, NativeCaller):
        mark_protected(caller.connection.get("runtime"), str(caller), "caller_session")
    for connection in (current_host_connection(), current_parent_connection()):
        if isinstance(connection, Mapping):
            mark_protected(connection.get("runtime"), connection.get("session"), "caller_session")
    for env_runtime, env_name in _CALLER_ENV_HINTS:
        value = os.environ.get(env_name)
        if value:
            mark_protected(env_runtime, value, "caller_session")
    for rt, sid in caller_sessions:
        mark_protected(rt, sid, "caller_session")

    # 2. Protect every Main session recorded in main-sessions/*/session.yml and continuity.jsonl,
    #    and collect completed ephemeral completion-checker sessions from main-sessions/*/checks/*.
    main_sessions_root = runner_directory / "main-sessions"
    if main_sessions_root.is_dir() and not main_sessions_root.is_symlink():
        for claim in main_continuity_claims(runner_directory):
            if isinstance(claim, Mapping):
                mark_protected(claim.get("runtime"), claim.get("session"), "main_session")
        for main_dir in sorted(main_sessions_root.iterdir()):
            if not main_dir.is_dir() or main_dir.is_symlink():
                continue
            main_record = _read_mapping(main_dir / "session.yml", yaml.safe_load)
            if main_record is not None:
                mark_protected(main_record.get("runtime"), main_record.get("session"), "main_session")
            checks_dir = main_dir / "checks"
            if not checks_dir.is_dir() or checks_dir.is_symlink():
                continue
            for check_dir in sorted(checks_dir.iterdir()):
                if not check_dir.is_dir() or check_dir.is_symlink():
                    continue
                check_record = _read_mapping(check_dir / "session.yml", yaml.safe_load)
                if check_record is None:
                    continue
                if _check_is_live(check_dir):
                    mark_protected(check_record.get("runtime"), check_record.get("session"), "live_check")
                else:
                    mark_eligible(
                        check_record.get("runtime"),
                        check_record.get("session"),
                        "ephemeral_checker_or_probe",
                        f"main-sessions check record ({check_dir.name})",
                    )

    # 3. Load Task states per directory (fail-closed per Task so one irregular record
    #    never blinds cleanup of other Tasks or marks an unreadable Task as cleaned).
    tasks_dir   = configuration.state / "tasks"
    task_states: dict[str, dict[str, Any]] = {}
    if tasks_dir.is_dir() and not tasks_dir.is_symlink():
        for entry in sorted(tasks_dir.iterdir()):
            if not entry.is_dir() or entry.is_symlink():
                continue
            state = _read_mapping(entry / "task.yml", yaml.safe_load)
            if state is None:
                continue
            tid = state.get("task_id")
            if isinstance(tid, str) and tid:
                task_states[tid] = state

    def task_cleaned_terminal_label(task_id: object) -> str | None:
        """Return 'integrated' or 'cancelled' only when the Task is terminal AND its Worktree is gone."""
        if not isinstance(task_id, str) or task_id not in task_states:
            return None
        state       = task_states[task_id]
        status      = state.get("status")
        disposition = state.get("disposition")
        if status == "integrated":
            label = "integrated"
        elif disposition == "cancelled":
            label = "cancelled"
        else:
            return None

        # Verify both the recorded relative worktree path and canonical worktree path are gone.
        recorded_worktree = state.get("worktree")
        if isinstance(recorded_worktree, str) and recorded_worktree:
            if os.path.lexists(str(configuration.harness_root / recorded_worktree)):
                return None
        task_name = state.get("task_name")
        if isinstance(task_name, str) and task_name:
            canonical = configuration.agent_worktrees / f"{task_id}-{task_name}"
            if os.path.lexists(str(canonical)):
                return None
        return label

    # 4. Scan Runner session records (active, standby, retired in place) and relocated trace records.
    alias_runtime:    dict[str, str] = {}
    retired_aliases:  set[str]       = set()
    cleaned_aliases:  set[str]       = set()

    def record_retired_session(alias: str, session_file: Path, provenance_prefix: str) -> None:
        session_data = _read_mapping(session_file, yaml.safe_load)
        retirement   = session_data.get("retirement") if isinstance(session_data, dict) else None
        retired_map  = retirement.get("mapping") if isinstance(retirement, dict) else None
        if not isinstance(retired_map, dict):
            return
        rt  = retired_map.get("runtime")
        sid = retired_map.get("session")
        if _valid_runtime(rt):
            alias_runtime[alias] = str(rt)
        if retired_map.get("purpose") == "main":
            mark_protected(rt, sid, "main_session")
        else:
            retired_aliases.add(alias)
            mark_eligible(rt, sid, "retired_or_cleaned_child", f"{provenance_prefix} {alias}")

    sessions_root = runner_directory / "sessions"
    if sessions_root.is_dir() and not sessions_root.is_symlink():
        for entry in sorted(sessions_root.iterdir()):
            if not entry.is_dir() or entry.is_symlink():
                continue
            alias        = entry.name
            mapping_path = entry / "mapping.yml"
            if os.path.lexists(str(mapping_path)):
                mapping_data = _read_mapping(mapping_path, yaml.safe_load)
                if mapping_data is None:
                    # Symlinked or unreadable mapping.yml must fail closed and never fall through as retired.
                    continue
                rt      = mapping_data.get("runtime")
                sid     = mapping_data.get("session")
                task_id = mapping_data.get("task_id")
                if _valid_runtime(rt):
                    alias_runtime[alias] = str(rt)
                if mapping_data.get("purpose") == "main":
                    mark_protected(rt, sid, "main_session")
                    continue
                worker_pid = mapping_data.get("worker_pid")
                running = (
                    isinstance(worker_pid, int)
                    and not isinstance(worker_pid, bool)
                    and worker_pid > 0
                    and ownership_is_held(entry, worker_pid)
                )
                terminal_label = task_cleaned_terminal_label(task_id)
                if running or terminal_label is None:
                    mark_protected(rt, sid, "active_or_standby_member")
                else:
                    cleaned_aliases.add(alias)
                    mark_eligible(
                        rt,
                        sid,
                        "retired_or_cleaned_child",
                        f"cleaned {terminal_label} task {task_id} member {alias}",
                    )
                continue

            record_retired_session(alias, entry / "session.yml", "retired member")

    for trace_runner in retained_session_directories(runner_directory):
        record_retired_session(
            trace_runner.parent.name, trace_runner / "session.yml", "retired trace member",
        )

    # 5. Scan swarm/control/agents/*.json records (retired vs active/standby).
    agents_dir = swarm_root(project_root) / "control" / "agents"
    if agents_dir.is_dir() and not agents_dir.is_symlink():
        for agent_file in sorted(agents_dir.glob("*.json")):
            record = _read_mapping(agent_file, json.loads)
            if record is None:
                continue
            rt        = record.get("runtime")
            agent_id  = str(record.get("agent") or agent_file.stem)
            retired   = bool(isinstance(record.get("retired_at"), str) and record["retired_at"].strip())
            is_mirror = record.get("host") == "graphtraj-tasks"
            mirror_alias = (
                record.get("settings", {}).get("alias")
                if is_mirror and isinstance(record.get("settings"), Mapping)
                else None
            )
            for sid in _extract_swarm_sessions(record):
                if retired:
                    mark_eligible(
                        rt,
                        sid,
                        "retired_or_cleaned_child",
                        f"retired swarm agent {agent_id}",
                    )
                elif is_mirror and isinstance(mirror_alias, str) and (
                    mirror_alias in retired_aliases or mirror_alias in cleaned_aliases
                ):
                    mark_eligible(
                        rt,
                        sid,
                        "retired_or_cleaned_child",
                        f"retired/cleaned task mirror {agent_id}",
                    )
                else:
                    mark_protected(rt, sid, "active_or_standby_member")

    # 6. Scan Project Worldline member events for attributed retired / cleaned-task child sessions.
    try:
        worldline_events = read_worldline(configuration.state, configuration.harness_root)
    except (OSError, UnicodeError, ValueError):
        worldline_events = []

    for event in worldline_events:
        if not isinstance(event, Mapping):
            continue
        sid = event.get("session")
        if not _valid_session_id(sid):
            continue
        alias   = event.get("alias") or event.get("session_ref")
        task_id = event.get("task_id")
        rt      = event.get("runtime")
        if not _valid_runtime(rt) and isinstance(alias, str):
            rt = alias_runtime.get(alias)
        if not _valid_runtime(rt):
            continue
        terminal_label = task_cleaned_terminal_label(task_id)
        if isinstance(alias, str) and alias in retired_aliases:
            mark_eligible(
                rt,
                sid,
                "retired_or_cleaned_child",
                f"worldline retired member {alias}",
            )
        elif terminal_label is not None:
            mark_eligible(
                rt,
                sid,
                "retired_or_cleaned_child",
                f"worldline cleaned {terminal_label} task {task_id} member",
            )
        elif isinstance(task_id, str):
            mark_protected(rt, sid, "active_or_standby_member")

    # 7. Scan native Runtime stores on disk and classify strictly fail-closed.
    overrides      = dict(runtime_homes or {})
    disk_by_runtime: dict[str, dict[str, dict[str, Any]]] = {}
    explicit_home_for_cleanup: dict[str, bool] = {}
    antigravity_homes: list[Path] = []

    for rt in selected_runtimes:
        if rt == "antigravity":
            antigravity_homes, is_override = _antigravity_homes(overrides.get("antigravity"))
            disk_by_runtime[rt] = _scan_antigravity(antigravity_homes)
            explicit_home_for_cleanup[rt] = is_override
        else:
            raw_override = overrides.get(rt)
            is_override  = raw_override is not None
            home         = Path(raw_override) if isinstance(raw_override, (Path, str)) else _default_runtime_home(rt)
            explicit_home_for_cleanup[rt] = is_override
            if rt == "codex":
                disk_by_runtime[rt] = _scan_codex(home)
            elif rt == "claude":
                disk_by_runtime[rt] = _scan_claude(home)
            elif rt == "dsh":
                disk_by_runtime[rt] = _scan_dsh(home)
            else:
                disk_by_runtime[rt] = _scan_pi(home)

        for sid, info in disk_by_runtime[rt].items():
            prefix = info.get("workspace_prefix")
            if prefix is not None:
                mark_eligible(
                    rt,
                    sid,
                    "ephemeral_checker_or_probe",
                    f"ephemeral workspace prefix {prefix}",
                )

    candidates: list[dict[str, Any]] = []
    skipped_attributed: list[dict[str, Any]] = []
    skipped_unattributed: list[dict[str, Any]] = []
    cleaned_count = 0
    already_absent_count = 0
    error_count = 0
    already_absent_attributed = 0
    unattributed_total = 0

    # Record attributed protected entries for selected runtimes first (always preserved).
    for (rt, sid), reason in sorted(protected.items()):
        if rt not in selected_runtimes:
            continue
        skipped_attributed.append({
            "runtime":         rt,
            "session_id":      sid,
            "reason":          reason,
            "present_on_disk": sid in disk_by_runtime[rt],
        })

    # Count attributed eligible sessions whose native files are already absent on disk.
    for (rt, sid) in sorted(eligible):
        if rt not in selected_runtimes or (rt, sid) in protected:
            continue
        if sid not in disk_by_runtime[rt]:
            already_absent_attributed += 1

    # Classify every native session found on disk across selected runtimes.
    for rt in selected_runtimes:
        for sid in sorted(disk_by_runtime[rt]):
            key = (rt, sid)
            if key in protected:
                continue  # Already listed in skipped_attributed; never touched.
            if key not in eligible:
                unattributed_total += 1
                if len(skipped_unattributed) < _UNATTRIBUTED_LIST_LIMIT:
                    skipped_unattributed.append({
                        "runtime":         rt,
                        "session_id":      sid,
                        "reason":          "unattributed_user_session",
                        "present_on_disk": True,
                    })
                continue

            category, provenance = eligible[key]
            item: dict[str, Any] = {
                "runtime":         rt,
                "session_id":      sid,
                "category":        category,
                "provenance":      provenance,
                "present_on_disk": True,
            }
            if not apply:
                item["action"] = "would_clean"
                candidates.append(item)
                continue

            # Execute cleanup through graftling's public cleanup_native_session API.
            homes_for_sid = disk_by_runtime[rt][sid].get("homes") or []
            target_homes: Sequence[Path | None] = (
                homes_for_sid if (explicit_home_for_cleanup[rt] and homes_for_sid) else (None,)
            )
            extra_cleanup_kwargs: dict[str, Any] = {}
            if rt == "antigravity":
                from graphtraj.runtimes.antigravity.host import (
                    active_conversation_service,
                    cleanup_endpoint_kwargs,
                )

                extra_cleanup_kwargs = cleanup_endpoint_kwargs(
                    cleanup_native_session,
                    active_conversation_service(project_root),
                )
            combined_removed: list[str] = []
            combined_methods: list[str] = []
            combined_errors:  list[str] = []
            last_status = "already_absent"
            for target_home in target_homes:
                receipt = cleanup_native_session(
                    rt,
                    sid,
                    runtime_home=target_home,
                    cwd=project_root,
                    **extra_cleanup_kwargs,
                )
                combined_removed.extend(receipt.get("removed") or [])
                if receipt.get("method") and receipt["method"] != "none":
                    combined_methods.append(str(receipt["method"]))
                if receipt.get("error"):
                    combined_errors.append(str(receipt["error"]))
                if receipt.get("status") == "cleaned":
                    last_status = "cleaned"
                elif receipt.get("status") == "error" and last_status != "cleaned":
                    last_status = "error"

            status  = "cleaned" if combined_removed else ("error" if combined_errors else last_status)
            method  = "+".join(dict.fromkeys(combined_methods)) or "none"
            removed = combined_removed
            error   = "; ".join(combined_errors) if status == "error" else None

            item["action"]  = status
            item["method"]  = method
            item["removed"] = removed
            item["error"]   = error
            if status == "cleaned":
                cleaned_count += 1
            elif status == "already_absent":
                already_absent_count += 1
            else:
                error_count += 1
            candidates.append(item)

    if apply and "antigravity" in selected_runtimes:
        _sweep_empty_legacy_graftling_children(antigravity_homes)

    skipped_protected = skipped_attributed + skipped_unattributed
    summary: dict[str, Any] = {
        "matched":                   len(candidates),
        "cleaned":                   cleaned_count,
        "already_absent":            already_absent_count,
        "already_absent_attributed": already_absent_attributed,
        "errors":                    error_count,
        "skipped_protected":         len(skipped_attributed) + unattributed_total,
        "unattributed_protected":    unattributed_total,
    }
    if unattributed_total > len(skipped_unattributed):
        summary["unattributed_omitted"] = unattributed_total - len(skipped_unattributed)

    return {
        "mode":              "apply" if apply else "dry_run",
        "project":           str(project_root),
        "runtimes":          list(selected_runtimes),
        "summary":           summary,
        "candidates":        candidates,
        "skipped_protected": skipped_protected,
    }
