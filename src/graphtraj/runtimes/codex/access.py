"""Native file restrictions for Runtime tools; Runner callbacks retain host access."""

from __future__ import annotations

from graphtraj.configuration.project_configuration import (
    cli_directory as project_cli_directory,
    configuration_file as project_configuration_file,
    core_directory as project_core_directory,
    runner_directory as project_runner_directory,
)

import os
import sys
from pathlib import Path

import yaml

from graphtraj.configuration.project_configuration import configuration_exists, load_project_configuration


def interpreter_prefixes() -> list[str]:
    """Return this Python's resolved installation prefixes, in order and without repeats.

    A virtual environment (``venv`` or a ``uv tool``) keeps its standard
    library under ``sys.base_prefix`` (or a legacy ``sys.real_prefix``), so a
    sandboxed child needs that prefix as well as ``sys.prefix`` to start the
    same interpreter and the GraphTraj CLI.
    """
    prefixes = (sys.prefix, sys.base_prefix, getattr(sys, 'real_prefix', None))
    return list(dict.fromkeys(str(Path(prefix).resolve()) for prefix in prefixes if prefix))


def private_filesystem(runtime_store: Path, runtime_home: str | None = None,
                       *, history: bool = True) -> dict[str, str]:
    """Allow project development reads while protecting credentials and control channels.

    ``history=False`` omits exact associated JSONL grants, as for members.
    Exact Worktree, Skill and owned-report grants are added by the caller. No
    account or Runtime configuration is rewritten; these are per-Session native
    filesystem entries. The host-side Runner remains outside the tool sandbox.
    """
    root = runtime_store.parent
    original_home = Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')).resolve()
    native_home = Path(runtime_home).resolve() if runtime_home else original_home
    filesystem = {
        str(root / '.graphtraj'): 'none',
        str(runtime_store): 'none',
        str(original_home): 'none',
        str(original_home / 'skills'): 'read',
        str(native_home): 'none',
        str(native_home / 'skills'): 'read',
        **{prefix: 'read' for prefix in interpreter_prefixes()},
        str(Path(__file__).resolve().parents[2]): 'read',
    }
    filesystem.update(project_development_reads(root, history=history))
    # Public configuration is readable, but an Agent cannot change its own
    # control or launch policy through a native file tool.
    for path in (project_configuration_file(root), project_core_directory(root) / 'roles.yml'):
        filesystem[str(path)] = 'read'
    return filesystem


def project_development_reads(root: Path, *, history: bool = True) -> dict[str, str]:
    """Return project-owned read grants shared by fresh and resumed native Sessions.

    Main keeps one exact grant per associated native history file. Members
    pass ``history=False`` and read those Sessions through ``session_read``,
    so their profile does not grow with the number of associated Sessions.
    """
    if not configuration_exists(root):
        return {}
    configuration = load_project_configuration(root)
    filesystem = {str(path): 'read' for path in (
        configuration.state, configuration.docs, configuration.agent_worktrees,
        project_runner_directory(root),
    )}
    if history:
        filesystem.update({str(path): 'read' for path in project_history_files(root)})
    return filesystem


def member_project_reads(root: Path) -> dict[str, str]:
    """Return read-only project record grants for one delegated Codex member.

    Codex announces every ``none`` entry as a non-escalatable denied read, even
    when a more specific grant covers the member's own Worktree beneath it, so
    ``.graphtraj`` itself is read-only rather than denied. Write isolation comes
    from the workspace-write sandbox: only the Worktree and the exact control
    and Git grants added by the caller are writable, never state or Runner
    records. Other Sessions' control channels and the Claude host channel stay
    denied, as for Claude and Pi members; Runtime homes stay denied by
    :func:`private_filesystem`. Codex Main does not use these grants.
    """
    private    = root / '.graphtraj'
    filesystem = {
        str(private): 'read',
        str(project_cli_directory(root)): 'none',
        str(private / 'claude-host'): 'none',
    }
    filesystem.update(project_development_reads(root, history=False))
    return filesystem


def project_history_files(root: Path) -> set[Path]:
    """Select exact native JSONL files from this project's retained associations.

    Read only association metadata, never a Runtime home's directory or history
    contents. A file grant cannot expose unrelated Sessions or credential files
    alongside it. Missing associations remain missing rather than being guessed.
    """
    from graftling import native_session_files
    from graphtraj.execution.runner_status import retained_session_directories
    from graphtraj.interfaces.agents import swarm_root

    runner = project_runner_directory(root)
    records = [
        *(runner / 'sessions').glob('*/session.yml'),
        *(directory / 'session.yml' for directory in retained_session_directories(runner)),
        *(runner / 'main-sessions').glob('*/session.yml'),
    ]
    files = set()
    for path in records:
        try:
            record = yaml.safe_load(path.read_text(encoding='utf-8'))
            if not isinstance(record, dict) or not record.get('session'):
                continue
            source = record.get('rollout_path') or record.get('activity', {}).get('trace_file')
            if isinstance(source, str):
                native = Path(source)
                if native.is_absolute() and native.suffix == '.jsonl' and native.is_file():
                    files.add(native.resolve())
        except (OSError, ValueError, yaml.YAMLError):
            continue
    return files | set(native_session_files(swarm_root(root)))
