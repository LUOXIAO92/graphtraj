"""Read the one general configuration for a GraphTraj project."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

from graphtraj.graph import task_protocol as protocol


CONFIG_DIRECTORY = ".graphtraj"
CONFIG_FILE = "config.yml"
CONFIG_PATH = Path(CONFIG_DIRECTORY) / CONFIG_FILE
DEFAULT_BACKUP_HOST = "github.com"
BACKUP_REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
BACKUP_HOST_PATTERN       = re.compile(r"^[A-Za-z0-9.-]+(?::\d+)?\Z")
# The single-repository default. Its Project Documents live under .graphtraj,
# so the repository's own docs/ stays an ordinary deliverable directory.
DEFAULT_CONFIG_CONTENT = """version: 1

paths:
  project_root: .
  docs: .graphtraj/docs
  agent_worktrees: .graphtraj/.agent-worktrees
  state: .graphtraj/state

agent_runner:
  max_concurrency: 18
"""


# Seconds a Main stays quiet after its turn ends before its completion check.
DEFAULT_QUIET_SECONDS = 600


class ProjectConfigurationError(Exception):
    """A GraphTraj project configuration is missing or invalid."""


@dataclass(frozen=True)
class ProjectConfiguration:
    """The configured project paths, resolved from the Harness Project Root.

    ``stop_instruction`` is the optional text delivered with an enforced stop.
    ``None`` means the setting was omitted, so the generic guidance applies; an
    empty string is an explicit choice to deliver only the stop facts.
    ``exempt_tasks`` names the standing independent Tasks, from
    ``task_graph.exempt_tasks``, that Task Graph changes may leave without
    upstream inputs or a connection to the rest of the graph.
    ``quiet_seconds`` (``main_finalize.quiet_seconds``) is how long, in
    seconds, a Main stays quiet after its turn ends before its completion
    check runs; ``0`` checks at the turn end itself.
    ``require_budget_approval`` (``execution_budget.require_human_approval``)
    controls whether live budget extensions and positive-minute recoveries
    require native human/host approval; defaults to ``False``.
    """

    harness_root: Path
    project_root: Path
    docs: Path
    agent_worktrees: Path
    state: Path
    max_concurrency: int
    codex: Mapping[str, Any] | None = None
    stop_instruction: str | None = None
    exempt_tasks: frozenset[str] = frozenset()
    quiet_seconds: float = DEFAULT_QUIET_SECONDS
    backup_repository: str | None = None
    backup_host: str = DEFAULT_BACKUP_HOST
    backup_overview_issue: bool = True
    require_budget_approval: bool = False

    @property
    def integration_worktree(self) -> Path:
        """Return the fixed dev Integration Worktree path."""

        return self.agent_worktrees / "dev"


def configuration_file(harness_root: Path) -> Path:
    """Return the fixed configuration file location for one project root."""

    return core_directory(harness_root) / CONFIG_FILE


def core_directory(harness_root: Path) -> Path:
    """Select the migrated layout once, without mixing old and new authorities."""
    data = harness_root / CONFIG_DIRECTORY
    return data / 'core' if os.path.lexists(data / 'core' / CONFIG_FILE) else data


def runner_directory(harness_root: Path) -> Path:
    """Locate GraphTraj's Task participation and delivery execution records."""
    return core_directory(harness_root) / 'runner'


def cli_directory(harness_root: Path) -> Path:
    """Locate ephemeral host communication separately from Task records."""
    data = harness_root / CONFIG_DIRECTORY
    return data / 'swarm/live/cli' if core_directory(harness_root) != data else data / 'cli'


def runner_project_root(runner: Path) -> Path:
    """Recover the owning Harness from a selected legacy or core Runner path."""
    return runner.parents[2] if runner.parent.name == 'core' else runner.parents[1]


def default_configuration_content(harness_root: Path, project_root: Path) -> str:
    """Render the accepted defaults for one selected Source Repository."""

    root = harness_root.resolve()
    source = project_root.resolve()
    try:
        configured_project_root = source.relative_to(root).as_posix() or "."
    except ValueError as error:
        raise ProjectConfigurationError("GraphTraj Config is invalid.") from error
    if not _is_supported_project_root(root, source):
        raise ProjectConfigurationError("GraphTraj Config is invalid.")
    if configured_project_root == ".":
        return DEFAULT_CONFIG_CONTENT
    return yaml.safe_dump(
        {
            "version": 1,
            "paths": {
                "project_root": configured_project_root,
                "docs": "docs",
                "agent_worktrees": ".graphtraj/.agent-worktrees",
                "state": ".graphtraj/state",
            },
            "agent_runner": {"max_concurrency": 18},
        },
        sort_keys=False,
    )


def render_configuration_content(
    harness_root: Path,
    project_root: Path,
    *,
    backup_repository: str | None = None,
    backup_host: str = DEFAULT_BACKUP_HOST,
    backup_overview_issue: bool = True,
    require_budget_approval: bool | None = None,
) -> str:
    """Render project configuration YAML with optional ``backup`` and ``execution_budget`` settings.

    When ``backup_repository`` is ``None``, ``backup_host`` is the default
    ``github.com``, ``backup_overview_issue`` is ``True``, and
    ``require_budget_approval`` is ``None``, the rendered text matches
    :func:`default_configuration_content` byte-for-byte.
    """
    repository, host, overview_issue = _validate_backup_values(
        backup_repository, backup_host, backup_overview_issue,
    )
    if require_budget_approval is not None and not isinstance(require_budget_approval, bool):
        raise ProjectConfigurationError(
            "GraphTraj Config execution_budget.require_human_approval must be a boolean."
        )
    base_content = default_configuration_content(harness_root, project_root)
    has_backup = (
        repository is not None
        or host != DEFAULT_BACKUP_HOST
        or overview_issue is not True
    )
    if not has_backup and require_budget_approval is None:
        return base_content

    document = yaml.safe_load(base_content)
    if has_backup:
        backup: dict[str, Any] = {}
        if repository is not None:
            backup["repository"] = repository
        if host != DEFAULT_BACKUP_HOST:
            backup["host"] = host
        if not overview_issue:
            backup["overview_issue"] = False
        document["backup"] = backup
    if require_budget_approval is not None:
        document["execution_budget"] = {
            "require_human_approval": require_budget_approval,
        }
    return yaml.safe_dump(document, sort_keys=False)


def update_configuration_backup(
    config_path: Path,
    harness_root: Path,
    *,
    backup_repository: str | None = None,
    backup_host: str | None = None,
    backup_overview_issue: bool | None = None,
) -> bool:
    """Idempotently update the ``backup`` section in an existing ``config.yml``.

    Preserves all existing top-level sections (``paths``, ``agent_runner``,
    ``task_graph``, ``main_finalize``, ``codex``, ``execution_budget``) and any
    unchanged ``backup`` fields. Validates the updated document before writing.

    Returns
    -------
    bool
        ``True`` if ``config_path`` was modified, ``False`` when already up to date.
    """
    try:
        document = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise ProjectConfigurationError(
            "GraphTraj Config is not readable valid YAML."
        ) from error
    if not isinstance(document, dict):
        raise ProjectConfigurationError("GraphTraj Config is invalid.")

    # Validate the existing document first so invalid files are never rewritten.
    current = _configuration_from_document(harness_root, document)
    existing_backup = document.get("backup")
    updated_backup  = dict(existing_backup) if isinstance(existing_backup, dict) else {}

    if backup_repository is not None:
        updated_backup["repository"] = backup_repository
    if backup_host is not None:
        if backup_host == DEFAULT_BACKUP_HOST and "host" not in updated_backup:
            pass
        else:
            updated_backup["host"] = backup_host
    if backup_overview_issue is not None:
        updated_backup["overview_issue"] = backup_overview_issue

    if not updated_backup:
        return False

    updated_document = {**document, "backup": updated_backup}
    validated = _configuration_from_document(harness_root, updated_document)
    if (
        validated.backup_repository == current.backup_repository
        and validated.backup_host == current.backup_host
        and validated.backup_overview_issue == current.backup_overview_issue
        and existing_backup == updated_backup
    ):
        return False

    config_path.write_text(
        yaml.safe_dump(updated_document, sort_keys=False),
        encoding="utf-8",
    )
    return True


def links_worktree_documents(harness_root: Path, documents: Path) -> bool:
    """Return whether Worktrees expose the Project Documents as ``docs``.

    Only a configuration whose documents are ``<harness>/docs`` gets the
    ``<worktree>/docs`` view. Any other location, such as the single-repository
    default ``.graphtraj/docs``, leaves the repository's ``docs/`` to its owner.
    """
    return documents.resolve() == (harness_root / "docs").resolve()


def worktree_document_paths(
    worktree: Path,
    documents: Path,
    harness_root: Path,
    project_root: Path | None,
) -> tuple[Path, ...]:
    """Return the paths in one Worktree that hold the configured Project Documents.

    Parameters
    ----------
    worktree
        A Worktree of the Source Repository.
    documents
        The configured ``paths.docs`` directory.
    harness_root, project_root
        The configured roots; ``project_root`` may be None when unknown.

    Returns
    -------
    tuple of Path
        Distinct Worktree paths, which need not exist: ``docs`` when the
        configuration exposes the documents there, the documents' own location
        inside the Source Repository (for example ``.graphtraj/docs`` in a
        single repository), and a ``docs`` link that resolves to them.
        A Runtime keeps exactly these read-only; every other Worktree path,
        including an unrelated repository ``docs/``, remains the Worker's.
    """
    paths = []
    if links_worktree_documents(harness_root, documents):
        paths.append(worktree / "docs")
    if project_root is not None and documents.is_relative_to(project_root):
        paths.append(worktree / documents.relative_to(project_root))
    link = worktree / "docs"
    if link.is_symlink() and link.resolve() == documents.resolve():
        paths.append(link)
    return tuple(dict.fromkeys(path for path in paths if path != worktree))


def default_project_configuration(
    harness_root: Path,
    project_root: Path,
) -> ProjectConfiguration:
    """Return the accepted setup defaults for one selected Source Repository."""

    return _configuration_from_document(
        harness_root,
        yaml.safe_load(default_configuration_content(harness_root, project_root)),
    )


def load_project_configuration(harness_root: Path) -> ProjectConfiguration:
    """Load the fixed configuration without detecting a project layout."""

    path = configuration_file(harness_root)
    try:
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError(path)
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ProjectConfigurationError(
            "GraphTraj Config was not found at {0}.".format(path)
        ) from error
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise ProjectConfigurationError(
            "GraphTraj Config is not readable valid YAML."
        ) from error
    return _configuration_from_document(harness_root, document)


def configuration_exists(harness_root: Path) -> bool:
    """Return whether the fixed configuration target exists, including links."""

    return os.path.lexists(str(configuration_file(harness_root)))


def _validate_backup_values(
    repository: object,
    host: object,
    overview_issue: object,
) -> tuple[str | None, str, bool]:
    """Validate normalized ``backup`` fields and return ``(repository, host, overview_issue)``."""
    if repository is not None and (
        not isinstance(repository, str)
        or BACKUP_REPOSITORY_PATTERN.fullmatch(repository) is None
    ):
        raise ProjectConfigurationError(
            "GraphTraj Config backup.repository must match owner/name."
        )
    if not isinstance(host, str) or BACKUP_HOST_PATTERN.fullmatch(host) is None:
        raise ProjectConfigurationError(
            "GraphTraj Config backup.host must be a valid hostname (optional :port)."
        )
    if not isinstance(overview_issue, bool):
        raise ProjectConfigurationError(
            "GraphTraj Config backup.overview_issue must be a boolean."
        )
    return repository, host, overview_issue


def _parse_backup_section(document: Mapping[str, Any]) -> tuple[str | None, str, bool]:
    """Validate and extract the optional top-level ``backup`` mapping."""
    if "backup" not in document:
        return None, DEFAULT_BACKUP_HOST, True
    raw = document["backup"]
    if not isinstance(raw, dict):
        raise ProjectConfigurationError("GraphTraj Config backup must be a mapping.")
    unknown = set(raw) - {"repository", "host", "overview_issue"}
    if unknown:
        raise ProjectConfigurationError(
            "GraphTraj Config backup contains unsupported keys: {0}.".format(
                ", ".join(sorted(unknown))
            )
        )
    repository     = raw.get("repository", None)
    host           = raw["host"] if "host" in raw else DEFAULT_BACKUP_HOST
    overview_issue = raw["overview_issue"] if "overview_issue" in raw else True
    return _validate_backup_values(repository, host, overview_issue)


def _parse_execution_budget_section(document: Mapping[str, Any]) -> bool:
    """Validate and extract ``execution_budget.require_human_approval`` (default ``False``)."""
    if "execution_budget" not in document:
        return False
    raw = document["execution_budget"]
    if not isinstance(raw, dict):
        raise ProjectConfigurationError(
            "GraphTraj Config execution_budget must be a mapping."
        )
    unknown = set(raw) - {"require_human_approval"}
    if unknown:
        raise ProjectConfigurationError(
            "GraphTraj Config execution_budget contains unsupported keys: {0}.".format(
                ", ".join(sorted(unknown))
            )
        )
    require_approval = raw["require_human_approval"] if "require_human_approval" in raw else False
    if not isinstance(require_approval, bool):
        raise ProjectConfigurationError(
            "GraphTraj Config execution_budget.require_human_approval must be a boolean."
        )
    return require_approval


def _configuration_from_document(
    harness_root: Path,
    document: Any,
) -> ProjectConfiguration:
    invalid = "GraphTraj Config is invalid."
    if not isinstance(document, dict) or set(document) - {
        "codex", "task_graph", "main_finalize", "backup", "execution_budget",
    } != {
        "version",
        "paths",
        "agent_runner",
    }:
        raise ProjectConfigurationError(invalid)
    if "codex" in document and not isinstance(document["codex"], dict):
        raise ProjectConfigurationError("GraphTraj Config codex must be a mapping.")
    paths = document.get("paths")
    limits = document.get("agent_runner")
    if (
        document.get("version") != 1
        or not isinstance(paths, dict)
        or set(paths) != {"project_root", "docs", "agent_worktrees", "state"}
        or not isinstance(limits, dict)
        or set(limits) - {"stop_instruction", "dispatch_depth"} != {"max_concurrency"}
    ):
        raise ProjectConfigurationError(invalid)
    # The role_tree alone bounds dispatch depth. A retired dispatch_depth left
    # in an existing project's configuration is accepted and has no effect.

    # An omitted instruction keeps the generic stop guidance; an empty string is
    # a deliberate request to deliver only the stop facts, so the two stay apart.
    stop_instruction = limits.get("stop_instruction")
    if stop_instruction is not None and not isinstance(stop_instruction, str):
        raise ProjectConfigurationError(invalid)

    # Only the project configuration may exempt a Task from the Task Graph
    # input and connection checks; tool arguments cannot.
    task_graph   = document.get("task_graph", {})
    exempt_tasks = task_graph.get("exempt_tasks", []) if isinstance(task_graph, dict) else None
    if (
        not isinstance(task_graph, dict)
        or set(task_graph) - {"exempt_tasks"}
        or not isinstance(exempt_tasks, list)
        or any(not isinstance(item, str) or protocol.TASK_ID.fullmatch(item) is None
               for item in exempt_tasks)
        or len(exempt_tasks) != len(set(exempt_tasks))
    ):
        raise ProjectConfigurationError(invalid)

    # Omitted, the default quiet delay applies; 0 checks at the turn end.
    main_finalize = document.get("main_finalize", {})
    quiet_seconds = (main_finalize.get("quiet_seconds", DEFAULT_QUIET_SECONDS)
                     if isinstance(main_finalize, dict) else None)
    if (
        not isinstance(main_finalize, dict)
        or set(main_finalize) - {"quiet_seconds"}
        or isinstance(quiet_seconds, bool)
        or not isinstance(quiet_seconds, (int, float))
        or not 0 <= quiet_seconds < float("inf")
    ):
        raise ProjectConfigurationError(
            "GraphTraj Config main_finalize.quiet_seconds must be a non-negative number of seconds."
        )

    backup_repository, backup_host, backup_overview_issue = _parse_backup_section(
        document
    )
    require_budget_approval = _parse_execution_budget_section(document)

    try:
        project_root = _resolve_configured_path(
            harness_root, paths["project_root"]
        )
        docs = _resolve_configured_path(harness_root, paths["docs"])
        agent_worktrees = _resolve_configured_path(
            harness_root, paths["agent_worktrees"]
        )
        state = _resolve_configured_path(harness_root, paths["state"])
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise ProjectConfigurationError(invalid) from error
    root = harness_root.resolve()
    if not _is_supported_project_root(root, project_root):
        raise ProjectConfigurationError(invalid)

    max_concurrency = limits["max_concurrency"]
    if (
        isinstance(max_concurrency, bool)
        or not isinstance(max_concurrency, int)
        or max_concurrency < 1
    ):
        raise ProjectConfigurationError(invalid)
    if _paths_overlap(agent_worktrees, state):
        raise ProjectConfigurationError(invalid)
    return ProjectConfiguration(
        harness_root=root,
        project_root=project_root,
        docs=docs,
        agent_worktrees=agent_worktrees,
        state=state,
        max_concurrency=max_concurrency,
        codex=document.get("codex"),
        stop_instruction=stop_instruction,
        exempt_tasks=frozenset(exempt_tasks),
        quiet_seconds=quiet_seconds,
        backup_repository=backup_repository,
        backup_host=backup_host,
        backup_overview_issue=backup_overview_issue,
        require_budget_approval=require_budget_approval,
    )


def _resolve_configured_path(harness_root: Path, value: object) -> Path:
    if not isinstance(value, str) or not value:
        raise ValueError("Configured paths must be non-empty strings.")
    root = harness_root.resolve()
    path = Path(value)
    if path.is_absolute():
        raise ValueError("Configured paths must be relative to the Harness Project Root.")
    resolved = (root / path).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise ValueError("Configured path escapes the Harness Project Root.") from error
    return resolved


def _is_supported_project_root(harness_root: Path, project_root: Path) -> bool:
    return project_root == harness_root or project_root.parent == harness_root


def _paths_overlap(first: Path, second: Path) -> bool:
    try:
        first.relative_to(second)
        return True
    except ValueError:
        pass
    try:
        second.relative_to(first)
        return True
    except ValueError:
        return False
