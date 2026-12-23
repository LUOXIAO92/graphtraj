"""Plan and apply setup for a GraphTraj project and its Source Repository."""

from __future__ import annotations

from graphtraj.configuration.project_configuration import runner_directory as project_runner_directory

import copy
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Literal, Optional, Sequence, Tuple
from urllib.parse import urlparse

import yaml

from graftling.claude import write_adoption
from graphtraj.runtimes.codex.codex_project import (
    CodexProjectError,
    CodexProjectFiles,
)
from graphtraj.workspace.host_setup import (
    AGENTS_ENTRY_SKILL,
    agents_entry_skill_material,
    configure_hosts,
    sync_agents_manuals,
)
from graphtraj.workspace.project_files import (
    GRAPHTRAJ_IGNORE,
    PREVIOUS_GRAPHTRAJ_IGNORE,
    ProjectFiles,
    WorkspaceProjectError,
    ensure_gitignore_rules,
    host_gitignore_rules,
    ignore_worktree_documents,
    missing_gitignore_rules,
)
from graphtraj.workspace.git_repository import GitRepositoryError, GitTreeEntry, SourceRepository
from graphtraj.configuration.project_configuration import (
    BACKUP_HOST_PATTERN,
    BACKUP_REPOSITORY_PATTERN,
    CONFIG_DIRECTORY,
    DEFAULT_BACKUP_HOST,
    ProjectConfiguration,
    ProjectConfigurationError,
    configuration_exists,
    configuration_file,
    default_configuration_content,
    default_project_configuration,
    links_worktree_documents,
    load_project_configuration,
    render_configuration_content,
    update_configuration_backup,
)
from graphtraj.configuration.project_diagnosis import DoctorError, diagnose_project
from graphtraj.configuration.project_roles import (
    ROLE_REFERENCE,
    ProjectRoles,
    ProjectRolesError,
    _UniqueKeyLoader,
    _roles_from_document,
    default_project_roles,
    default_roles_content,
    load_project_roles,
    roles_exist,
    roles_file,
)


INTEGRATION_BRANCH        = "dev"
SUPPORTED_ROLE_RUNTIMES   = frozenset({"antigravity", "claude", "codex", "dsh", "pi"})
_CONNECTION_REFERENCE     = re.compile(r"^[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+\Z")
_SCP_REMOTE_PATTERN       = re.compile(
    r"^(?:[^@\s/:]+@)?([A-Za-z0-9.-]+):([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?\Z"
)
_INIT_GIT_HINT            = " Pass --init-git (for example `graphtraj setup --init-git --yes`) to initialize a new Git repository and initial commit on main."
_MATERIAL_DISPOSITIONS    = {
    "create":             "CREATE",
    "update":             "UPDATE",
    "already_configured": "ALREADY CONFIGURED",
    "preserved":          "PRESERVE",
}


class ProjectSetupError(Exception):
    """The selected GraphTraj project cannot be initialized as planned."""


def refuse_derived_worktree(harness_root: Path) -> None:
    """Refuse setup in an Agent Worktree derived from an existing project.

    Setup acts on its explicit target and never on an enclosing project, but
    a ``dev`` or Task Worktree (or a directory inside one) belongs to the
    project it was derived from and is never initialized as another one.
    """
    from graphtraj.workspace.runner_project import in_derived_worktree

    if in_derived_worktree(harness_root):
        raise ProjectSetupError(
            "Setup cannot run inside an Agent Worktree derived from a GraphTraj "
            "project; that project already owns it."
        )


def _has_git_entry(directory: Path) -> bool:
    """Report a local Git entry on one candidate directory."""

    return os.path.lexists(str(directory / ".git"))


def existing_source_repository(harness_root: Path) -> Optional[Path]:
    """Return the only Source Repository candidate, or None when ambiguous.

    The Harness Project Root itself wins when it holds a Git entry. Otherwise
    a single Git child directory is the unambiguous candidate; a caller that
    needs a different choice must ask the operator explicitly.
    """

    if _has_git_entry(harness_root):
        return harness_root
    try:
        candidates = tuple(
            child.resolve()
            for child in harness_root.iterdir()
            if child.is_dir() and _has_git_entry(child)
        )
    except OSError as error:
        raise ProjectSetupError(
            "Setup could not inspect the Harness Project Root."
        ) from error
    return candidates[0] if len(candidates) == 1 else None


def require_source_repository(harness_root: Path, candidate: Path) -> Path:
    """Return one explicit choice after checking it is the root or its Git child."""

    root = harness_root.resolve()
    selected = candidate.resolve()
    if (
        (selected != root and selected.parent != root)
        or not _has_git_entry(selected)
    ):
        raise ProjectSetupError(
            "The selected Source Repository must be an existing direct Git "
            "child of the Harness Project Root."
        )
    return selected


@dataclass(frozen=True)
class PlannedSetupAction:
    """One operator-reviewable action and its preflight disposition."""

    disposition: str
    description: str


@dataclass(frozen=True)
class ProjectSetupPreview:
    """The complete conflict-free setup plan shown before mutation."""

    actions: Tuple[PlannedSetupAction, ...]


@dataclass(frozen=True)
class ProjectSetupResult:
    """Completed setup actions and the configured Integration Worktree."""

    integration_worktree: Path
    integration_action: Literal["created", "registered", "reused"]
    completed_actions: Tuple[str, ...]


def _filesystem_entry(path: Path) -> Optional[GitTreeEntry]:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(metadata.st_mode):
        return GitTreeEntry(kind="symlink", content=os.readlink(path).encode())
    if stat.S_ISDIR(metadata.st_mode):
        return GitTreeEntry(kind="directory")
    if stat.S_ISREG(metadata.st_mode):
        return GitTreeEntry(kind="file", content=path.read_bytes())
    return GitTreeEntry(kind="other")


def _entry_kind(path: Path) -> Optional[str]:
    entry = _filesystem_entry(path)
    return entry.kind if entry is not None else None


def _append_conflict(conflicts: List[str], message: str) -> None:
    if message not in conflicts:
        conflicts.append(message)


def _raise_conflicts(conflicts: List[str]) -> None:
    if conflicts:
        raise ProjectSetupError(
            "Setup preflight found conflicts:\n{0}".format(
                "\n".join("- {0}".format(conflict) for conflict in conflicts)
            )
        )


def _directory_action(description: str, path: Path) -> str:
    return "{0}: {1}".format(description, path)


def _preflight_directory(
    path: Path,
    description: str,
    actions: List[PlannedSetupAction],
    conflicts: List[str],
) -> None:
    entry = _entry_kind(path)
    if entry is None:
        actions.append(
            PlannedSetupAction("CREATE", _directory_action(description, path))
        )
    elif entry == "directory":
        actions.append(
            PlannedSetupAction(
                "ALREADY CONFIGURED", _directory_action(description, path)
            )
        )
    else:
        _append_conflict(
            conflicts,
            "{0} conflicts at {1}: existing target is {2}.".format(
                description, path, entry
            ),
        )


def _new_dev_branch_action(base: str) -> str:
    return "Create dev branch from {0}".format(base)


def _existing_dev_branch_action(revision: str) -> str:
    return "dev branch at {0}".format(revision)


def _integration_worktree_action(path: Path) -> str:
    return "Integration Worktree on dev: {0}".format(path)


def _symlink_resolves_to(
    link: Path,
    encoded_target: Optional[bytes],
    expected: Path,
) -> bool:
    if encoded_target is None:
        return False
    try:
        target = Path(encoded_target.decode())
    except UnicodeError:
        return False
    if not target.is_absolute():
        target = link.parent / target
    return target.resolve() == expected.resolve()


def _preflight_link(
    entry: Optional[GitTreeEntry],
    link: Path,
    target: Path,
    description: str,
    actions: List[PlannedSetupAction],
    conflicts: List[str],
) -> None:
    if entry is None:
        actions.append(PlannedSetupAction("CREATE", description))
    elif (link.name == "docs" and entry.kind in {"directory", "symlink"}) or (
        link.name == "CONTEXT.md" and entry.kind in {"file", "symlink"}
    ):
        actions.append(PlannedSetupAction("PRESERVE", str(link)))
    elif entry.kind == "symlink" and _symlink_resolves_to(
        link, entry.content, target
    ):
        actions.append(PlannedSetupAction("ALREADY CONFIGURED", description))
    else:
        _append_conflict(
            conflicts,
            "{0} conflicts at {1}.".format(description, link),
        )


def _agents_md_action(path: Path) -> str:
    return "Project Guidance Template: {0}".format(path)


def render_starter_agents_md(
    harness_root: Path,
    docs_directory: Path,
    integration_worktree: Path,
) -> str:
    """Render a concise editable starter ``AGENTS.md`` for a new project."""
    root = harness_root.resolve()
    try:
        docs_rel = docs_directory.resolve().relative_to(root).as_posix()
    except ValueError:
        docs_rel = str(docs_directory)
    try:
        dev_rel = integration_worktree.resolve().relative_to(root).as_posix()
    except ValueError:
        dev_rel = str(integration_worktree)

    return (
        "# Project Guidance (`AGENTS.md`)\n"
        "\n"
        "<!-- Edit this template freely to match your project's domain "
        "(engineering, research, writing, or data work). -->\n"
        "\n"
        "## Project Overview & Goals\n"
        "\n"
        "- **Goal**: _Describe the project's purpose, target deliverables, and constraints._\n"
        "- **Scope**: _Note key directories, data sources, or non-goals._\n"
        "\n"
        "## GraphTraj Workflow & Responsibilities\n"
        "\n"
        "- **Main Agent**: Clarifies requirements, maintains the Task Graph via MCP "
        "`tasks` (grouping multi-task stages under a local Summary Task with explicit "
        "dependencies), dispatches and coordinates child Agents via MCP `subagents`, "
        "reviews/decides submitted results, and integrates accepted work into `dev`.\n"
        "- **Child Agents**: Execute assigned Tasks inside isolated Task Worktrees, "
        "run relevant checks, commit deliverables on their Task branch, and return "
        "evidence via `submit_result` / `submit_report`.\n"
        "- **Method Guides**: Read `.agents/manuals/task-breakdown/guide.md` before "
        "decomposing goals or revising the Task Graph, `.agents/manuals/task-delivery/guide.md` "
        "(plus `.agents/manuals/task-delivery/references/command-inputs.md` and "
        "`.agents/manuals/task-delivery/references/recovery.md`) before dispatching, "
        "deciding results, integrating, recovering, or backing up Tasks, and "
        "`.agents/manuals/setup-project/guide.md`, `.agents/manuals/research/guide.md`, "
        "or `.agents/manuals/concept-clarification/guide.md` when configuring projects, "
        "researching, or clarifying concepts (in child Task Worktrees where "
        "`.agents/manuals/` is absent, read `manual_ref` from MCP `tasks` `describe`).\n"
        "- **One-Shot MCP `describe`**: Call MCP `tasks` `describe` on an executable "
        "feature to obtain its `input_schema`, `examples`, and `manual_ref` in one call "
        "(`schema: true` returns `input_schema` only); do not run CLI `--help` for "
        "routine MCP calls.\n"
        "- **No Polling Timers**: When host notice push is active, end the turn after "
        "dispatching child Agents and await pushed notifications rather than "
        "scheduling background polling timers.\n"
        "- **Inspect Before Extending Budgets**: Before calling `task_extend_budget` "
        "with a positive increment `additional_minutes`, inspect member `status`, "
        "`session_reports`, or recent `session_read` events to confirm genuine "
        "progress; diagnose or replace stuck or looping executions instead of "
        "stacking blind extensions.\n"
        "\n"
        "## Key Project Paths\n"
        "\n"
        "- `.graphtraj/config.yml` — Project paths, concurrency, and optional GitHub backup settings.\n"
        "- `.graphtraj/roles.yml` — Reusable child role presets and `role_tree` dispatch edges.\n"
        "- `.agents/skills/graphtraj/SKILL.md` — Managed GraphTraj entry Skill.\n"
        "- `.agents/manuals/` — Managed project-local method guides "
        "(`task-breakdown/guide.md`, `task-delivery/guide.md`, "
        "`task-delivery/references/command-inputs.md`, `task-delivery/references/recovery.md`, "
        "`setup-project/guide.md`, `research/guide.md`, `concept-clarification/guide.md`).\n"
        f"- `{docs_rel}` — Project Documents directory (specs, decisions, and shared references).\n"
        f"- `{dev_rel}` — `dev` Integration Worktree.\n"
        "\n"
        "## Verification & Conventions\n"
        "\n"
        "- **Checks**: _Document build, test, lint, or validation commands here._\n"
        "- **Conventions**: _Add coding, citation, formatting, or review rules here._\n"
    )


def parse_role_spec(spec: str) -> tuple[str, dict[str, Any]]:
    """Parse one ``--role`` specification into ``(role_ref, preset_mapping)``.

    Supported forms:
    - ``<role_name>=<runtime>/<provider>/<model_key>[@read|@write]``
    - ``<role_name>=<runtime>:<model_id>[@read|@write]``
    """
    if "=" not in spec:
        raise ProjectSetupError(
            f"Invalid --role '{spec}': expected '<role>=<runtime>/<provider>/<model>[@read|@write]' "
            "or '<role>=<runtime>:<model>[@read|@write]'."
        )
    role_ref, raw_target = spec.split("=", 1)
    role_ref   = role_ref.strip()
    raw_target = raw_target.strip()
    if ROLE_REFERENCE.fullmatch(role_ref) is None:
        raise ProjectSetupError(
            f"Invalid role name '{role_ref}' in --role '{spec}': expected lowercase "
            "name or '<group>.<role>'."
        )

    worktree_access = "write"
    target          = raw_target
    if "@" in raw_target:
        target, access = raw_target.rsplit("@", 1)
        if access not in ("read", "write"):
            raise ProjectSetupError(
                f"Invalid access suffix '@{access}' in --role '{spec}': use '@read' or '@write'."
            )
        worktree_access = access

    if _CONNECTION_REFERENCE.fullmatch(target):
        return role_ref, {"connection": target, "worktree_access": worktree_access}

    if ":" in target:
        runtime, model = target.split(":", 1)
        runtime = runtime.strip()
        model   = model.strip()
        if runtime not in SUPPORTED_ROLE_RUNTIMES:
            raise ProjectSetupError(
                f"Unsupported runtime '{runtime}' in --role '{spec}'; choose from: "
                f"{', '.join(sorted(SUPPORTED_ROLE_RUNTIMES))}."
            )
        if not model:
            raise ProjectSetupError(
                f"Missing model identifier in --role '{spec}'."
            )
        return role_ref, {
            "runtime":         runtime,
            "model":           model,
            "worktree_access": worktree_access,
        }

    raise ProjectSetupError(
        f"Invalid --role target '{raw_target}' in --role '{spec}': expected "
        "'<runtime>/<provider>/<model>[@read|@write]' or '<runtime>:<model>[@read|@write]'."
    )


def _is_group_mapping(value: object) -> bool:
    """Return whether a ``roles`` entry represents a role group mapping."""
    return isinstance(value, dict) and bool(value) and all(
        isinstance(item, dict) for item in value.values()
    )


def _normalized_role_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Normalize default ``worktree_access`` for idempotent role comparison."""
    normalized = dict(entry)
    normalized.setdefault("worktree_access", "write")
    return normalized


def _load_default_user_roles(warnings: List[str]) -> tuple[ProjectRoles, str] | None:
    """Load ``${HOME}/.graphtraj/default-roles.yml`` when present and valid."""
    default_path = Path.home() / ".graphtraj" / "default-roles.yml"
    if not os.path.lexists(str(default_path)):
        return None
    if default_path.is_symlink() or not default_path.is_file():
        return None
    try:
        text     = default_path.read_text(encoding="utf-8")
        document = yaml.load(text, Loader=_UniqueKeyLoader)
        parsed   = _roles_from_document(document)
    except (OSError, UnicodeError, yaml.YAMLError, ProjectRolesError) as error:
        warnings.append(
            f"Ignored invalid default roles at {default_path}: {error}"
        )
        return None
    return parsed, text


def _prepare_roles_plan(
    root: Path,
    role_specs: Sequence[str],
    warnings: List[str],
) -> tuple[ProjectRoles, str | None, str]:
    """Compute validated roles, optional YAML text to write, and preflight disposition."""
    path = roles_file(root)
    existing_doc: dict[str, Any] | None = None
    existing_roles: ProjectRoles | None = None

    if roles_exist(root):
        existing_roles = load_project_roles(root)
        existing_doc   = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
    else:
        parent_kind = _entry_kind(path.parent)
        if parent_kind not in {None, "directory"}:
            raise ProjectSetupError(
                "GraphTraj Roles is blocked by a non-directory path: {0}".format(
                    path.parent
                )
            )

    if role_specs:
        document = copy.deepcopy(existing_doc) if existing_doc is not None else {"roles": {}}
        roles_map = document.setdefault("roles", {})
        role_tree = document.setdefault("role_tree", {})
        if not isinstance(roles_map, dict) or not isinstance(role_tree, dict):
            raise ProjectSetupError("GraphTraj Roles is invalid.")

        for spec in role_specs:
            role_ref, entry = parse_role_spec(spec)
            if "." in role_ref:
                group_name, member_name = role_ref.split(".", 1)
                current_group = roles_map.get(group_name)
                if current_group is not None and not (
                    current_group == {} or _is_group_mapping(current_group)
                ):
                    raise ProjectSetupError(
                        f"Role '{role_ref}' conflicts with existing flat role '{group_name}' in roles.yml."
                    )
                group_map = roles_map.setdefault(group_name, {})
                if member_name in group_map:
                    if _normalized_role_entry(group_map[member_name]) != _normalized_role_entry(entry):
                        raise ProjectSetupError(
                            f"Role '{role_ref}' already exists in roles.yml with different settings."
                        )
                else:
                    group_map[member_name] = entry
            else:
                if role_ref in roles_map:
                    current_entry = roles_map[role_ref]
                    if _is_group_mapping(current_entry):
                        raise ProjectSetupError(
                            f"Role '{role_ref}' conflicts with existing role group '{role_ref}' in roles.yml."
                        )
                    if _normalized_role_entry(current_entry) != _normalized_role_entry(entry):
                        raise ProjectSetupError(
                            f"Role '{role_ref}' already exists in roles.yml with different settings."
                        )
                else:
                    roles_map[role_ref] = entry

            if role_ref not in role_tree:
                role_tree[role_ref] = {}

        validated = _roles_from_document(document)
        if existing_doc is None:
            return validated, yaml.safe_dump(document, sort_keys=False), "CREATE"
        if document == existing_doc:
            return validated, None, "ALREADY CONFIGURED"
        return validated, yaml.safe_dump(document, sort_keys=False), "UPDATE"

    # No --role flags: check global ~/.graphtraj/default-roles.yml when roles.yml is missing or empty.
    is_empty = existing_doc is None or (
        existing_doc.get("roles") == {} and not existing_doc.get("role_tree")
    )
    if is_empty:
        fallback = _load_default_user_roles(warnings)
        if fallback is not None:
            fallback_roles, fallback_text = fallback
            if fallback_roles.presets or existing_doc is None:
                if existing_doc is None:
                    return fallback_roles, fallback_text, "CREATE"
                fallback_doc = yaml.load(fallback_text, Loader=_UniqueKeyLoader)
                if fallback_doc == existing_doc:
                    return fallback_roles, None, "ALREADY CONFIGURED"
                return fallback_roles, fallback_text, "UPDATE"

    if existing_roles is not None:
        return existing_roles, None, "ALREADY CONFIGURED"
    return default_project_roles(), default_roles_content(), "CREATE"


def parse_git_remote_repository(url: str) -> tuple[str, str] | None:
    """Parse ``(owner/name, host)`` from a standard Git SSH or HTTPS remote URL.

    Returns ``None`` for local filesystem paths or non-standard URLs.
    """
    raw = url.strip()
    if not raw or raw.startswith(("/", ".", "~", "file://")):
        return None

    scp_match = _SCP_REMOTE_PATTERN.fullmatch(raw)
    if scp_match is not None:
        host, repository = scp_match.group(1), scp_match.group(2)
        if (
            BACKUP_HOST_PATTERN.fullmatch(host) is not None
            and BACKUP_REPOSITORY_PATTERN.fullmatch(repository) is not None
        ):
            return repository, host
        return None

    parsed = urlparse(raw)
    if parsed.scheme not in {"https", "http", "ssh", "git"} or not parsed.hostname:
        return None
    host = parsed.hostname
    if parsed.port is not None:
        host = f"{host}:{parsed.port}"
    path = parsed.path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    if (
        BACKUP_HOST_PATTERN.fullmatch(host) is not None
        and BACKUP_REPOSITORY_PATTERN.fullmatch(path) is not None
    ):
        return path, host
    return None


def _resolve_backup_settings(
    source_repo: Path,
    backup_repo: str | None,
    backup_host: str | None,
    warnings: List[str],
) -> tuple[str | None, str | None]:
    """Validate explicit backup settings or auto-detect from ``origin`` remote."""
    if backup_host is not None and BACKUP_HOST_PATTERN.fullmatch(backup_host) is None:
        raise ProjectSetupError(
            f"Invalid --backup-host '{backup_host}': expected hostname with optional :port."
        )
    if backup_repo is None:
        return None, backup_host

    if backup_repo == "auto":
        if not _has_git_entry(source_repo):
            warnings.append(
                "Could not auto-detect backup repository: Git remote 'origin' is not configured."
            )
            return None, backup_host
        result = subprocess.run(
            ["git", "-C", str(source_repo), "remote", "get-url", "origin"],
            check=False,
            text=True,
            capture_output=True,
        )
        if result.returncode != 0:
            warnings.append(
                "Could not auto-detect backup repository: Git remote 'origin' is not configured."
            )
            return None, backup_host
        parsed = parse_git_remote_repository(result.stdout.strip())
        if parsed is None:
            warnings.append(
                f"Could not auto-detect backup repository from origin URL '{result.stdout.strip()}'; "
                "pass --backup-repo owner/name explicitly."
            )
            return None, backup_host
        detected_repo, detected_host = parsed
        return detected_repo, backup_host or detected_host

    if BACKUP_REPOSITORY_PATTERN.fullmatch(backup_repo) is None:
        raise ProjectSetupError(
            f"Invalid --backup-repo '{backup_repo}': expected 'owner/name' or 'auto'."
        )
    return backup_repo, backup_host or DEFAULT_BACKUP_HOST


def _git_has_head_commit(directory: Path) -> bool:
    """Return whether ``directory`` is a Git repository with at least one commit."""
    result = subprocess.run(
        ["git", "-C", str(directory), "rev-parse", "--verify", "--quiet", "HEAD"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def _git_config_value(directory: Path, key: str) -> str:
    """Read one Git config value without failing when unset."""
    cwd = directory if directory.is_dir() else directory.parent
    result = subprocess.run(
        ["git", "-C", str(cwd), "config", "--get", key],
        check=False,
        text=True,
        capture_output=True,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def _require_git_identity(directory: Path) -> None:
    """Raise an actionable ``ProjectSetupError`` if Git author/committer identity is missing."""
    has_name = bool(
        _git_config_value(directory, "user.name")
        or (os.environ.get("GIT_AUTHOR_NAME") and os.environ.get("GIT_COMMITTER_NAME"))
    )
    has_email = bool(
        _git_config_value(directory, "user.email")
        or (os.environ.get("GIT_AUTHOR_EMAIL") and os.environ.get("GIT_COMMITTER_EMAIL"))
    )
    if not (has_name and has_email):
        raise ProjectSetupError(
            "Git user.name and user.email are required for --init-git to create the initial commit. "
            'Configure them with `git config user.name "Your Name"` and '
            '`git config user.email "you@example.com"`, then rerun setup.'
        )


def _sync_dev_to_head(
    repository: SourceRepository,
    integration_worktree: Path,
    *,
    sync_dev: bool,
) -> tuple[str, str | None]:
    """Fast-forward ``dev`` to Source Repository ``HEAD`` when clean and strictly behind."""
    if not sync_dev:
        return "skipped", "disabled"
    if not integration_worktree.is_dir() or not repository.branch_exists(INTEGRATION_BRANCH):
        return "skipped", "dev integration worktree unavailable"

    head_commit = repository.head
    dev_commit  = repository.revision(INTEGRATION_BRANCH)
    if head_commit == dev_commit:
        return "already-up-to-date", None

    ancestor = subprocess.run(
        [
            "git", "-C", str(repository.primary_worktree),
            "merge-base", "--is-ancestor", dev_commit, head_commit,
        ],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if ancestor.returncode != 0:
        return "skipped", "dev has diverged from HEAD"

    merge_head = subprocess.run(
        ["git", "-C", str(integration_worktree), "rev-parse", "--verify", "--quiet", "MERGE_HEAD"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if merge_head.returncode == 0:
        return "skipped", "dev worktree has an active merge"

    dirty = subprocess.run(
        ["git", "-C", str(integration_worktree), "status", "--porcelain", "--untracked-files=no"],
        check=False,
        text=True,
        capture_output=True,
    )
    if dirty.returncode != 0 or dirty.stdout.strip():
        return "skipped", "dev worktree has uncommitted tracked changes"

    merged = subprocess.run(
        ["git", "-C", str(integration_worktree), "merge", "--ff-only", head_commit],
        check=False,
        text=True,
        capture_output=True,
    )
    if merged.returncode != 0:
        reason = merged.stderr.strip() or merged.stdout.strip() or "fast-forward failed"
        return "skipped", reason
    # Refresh worktree-local document ignores if fast-forwarding brought tracked
    # CONTEXT.md/docs into dev where generated symlinks previously stood.
    ignore_worktree_documents(integration_worktree, [])
    return "fast-forwarded", None


@dataclass(frozen=True)
class ProjectSetupPlan:
    """One preflighted setup action with a single explicit mutation step."""

    harness_root: Path
    repository: SourceRepository
    configuration: ProjectConfiguration
    roles: ProjectRoles
    codex_files: CodexProjectFiles | None
    project_files: ProjectFiles
    write_default_configuration: bool
    write_default_roles: bool
    proposed_base: Optional[str]
    integration_revision: str
    write_agents_md: bool = True
    configuration_content: Optional[str] = None
    roles_content: Optional[str] = None
    roles_disposition: Optional[str] = None

    @property
    def configuration_path(self) -> Path:
        return configuration_file(self.harness_root)

    @property
    def roles_path(self) -> Path:
        return roles_file(self.harness_root)

    @property
    def agents_md_path(self) -> Path:
        return self.harness_root / "AGENTS.md"

    @property
    def runtime_store(self) -> Path | None:
        """Return a store only when Codex project support applies."""
        if self.codex_files is None:
            return None
        return self.codex_files.runtime_store(self.harness_root)

    @property
    def runner_store(self) -> Path:
        return project_runner_directory(self.harness_root)

    def preflight(self) -> ProjectSetupPreview:
        """Check every setup target before setup mutates the project."""

        try:
            return self._preflight()
        except ProjectSetupError:
            raise
        except (GitRepositoryError, OSError) as error:
            raise ProjectSetupError(
                "Setup preflight could not be completed: {0}".format(error)
            ) from error

    def _preflight(self) -> ProjectSetupPreview:
        actions: List[PlannedSetupAction] = []
        conflicts: List[str] = []
        if self.write_default_configuration:
            actions.append(
                PlannedSetupAction(
                    "CREATE", "GraphTraj Config: {0}".format(self.configuration_path)
                )
            )
        else:
            actions.append(
                PlannedSetupAction(
                    "ALREADY CONFIGURED",
                    "GraphTraj Config: {0}".format(self.configuration_path),
                )
            )
        if self.roles_disposition is not None:
            actions.append(
                PlannedSetupAction(
                    self.roles_disposition,
                    "GraphTraj Roles: {0}".format(self.roles_path),
                )
            )
        elif self.write_default_roles:
            actions.append(
                PlannedSetupAction(
                    "CREATE", "GraphTraj Roles: {0}".format(self.roles_path)
                )
            )
        else:
            actions.append(
                PlannedSetupAction(
                    "ALREADY CONFIGURED", "GraphTraj Roles: {0}".format(self.roles_path)
                )
            )

        if self.write_agents_md:
            agents_disposition = (
                "ALREADY CONFIGURED"
                if os.path.lexists(str(self.agents_md_path))
                else "CREATE"
            )
            actions.append(
                PlannedSetupAction(
                    agents_disposition, _agents_md_action(self.agents_md_path)
                )
            )

        _preflight_directory(
            self.configuration.agent_worktrees,
            "Agent Worktree Directory",
            actions,
            conflicts,
        )
        _preflight_directory(
            self.configuration.state,
            "Harness State Directory",
            actions,
            conflicts,
        )
        _preflight_directory(
            self.configuration.docs,
            "Project Documents Directory",
            actions,
            conflicts,
        )
        if self.runtime_store is not None:
            _preflight_directory(
                self.runtime_store,
                "Harness Runtime Store",
                actions,
                conflicts,
            )
        _preflight_directory(
            self.runner_store,
            "Harness Runner Directory",
            actions,
            conflicts,
        )
        self._preflight_runtime_resources(actions)

        dev_exists = self.repository.branch_exists(INTEGRATION_BRANCH)
        registered = self.repository.worktree_for_branch(INTEGRATION_BRANCH)
        integration = self.configuration.integration_worktree
        canonical_integration = integration.resolve()
        if self.proposed_base is not None:
            if dev_exists:
                _append_conflict(
                    conflicts,
                    "dev was created after setup planning; rerun setup to review it.",
                )
            if self.repository.head != self.proposed_base:
                _append_conflict(
                    conflicts,
                    "The proposed dev base changed after setup planning.",
                )
            actions.append(
                PlannedSetupAction("CREATE", _new_dev_branch_action(self.proposed_base))
            )
        else:
            if not dev_exists:
                _append_conflict(
                    conflicts,
                    "The preflighted dev branch no longer exists.",
                )
            elif self.repository.revision(INTEGRATION_BRANCH) != self.integration_revision:
                _append_conflict(
                    conflicts,
                    "dev changed after setup planning; rerun setup to review it.",
                )
            actions.append(
                PlannedSetupAction(
                    "ALREADY CONFIGURED",
                    _existing_dev_branch_action(self.integration_revision),
                )
            )

        if registered is not None and registered != canonical_integration:
            _append_conflict(
                conflicts,
                "dev is already checked out at a different Worktree: {0}".format(
                    registered
                ),
            )
        elif registered == canonical_integration:
            if _entry_kind(integration) != "directory":
                _append_conflict(
                    conflicts,
                    "The dev Integration Worktree is registered at {0}, but that "
                    "directory is missing or invalid. Setup made no changes.".format(
                        integration
                    ),
                )
            else:
                actions.append(
                    PlannedSetupAction(
                        "ALREADY CONFIGURED", _integration_worktree_action(integration)
                    )
                )
        elif _entry_kind(integration) is not None:
            _append_conflict(
                conflicts,
                "The Integration Worktree path exists without the expected dev "
                "registration: {0}".format(integration),
            )
        else:
            actions.append(
                PlannedSetupAction("CREATE", _integration_worktree_action(integration))
            )

        materialized = (
            registered == canonical_integration
            and _entry_kind(integration) == "directory"
        )
        self._preflight_integration_links(
            actions,
            conflicts,
            materialized=materialized,
        )
        self._preflight_exclude_registration(actions, conflicts)
        self._preflight_graphtraj_ignore(actions, conflicts)

        _raise_conflicts(conflicts)
        return ProjectSetupPreview(tuple(actions))

    def _preflight_runtime_resources(
        self,
        actions: List[PlannedSetupAction],
    ) -> None:
        if self.codex_files is None or self.runtime_store is None:
            return
        if _entry_kind(self.runtime_store) not in {None, "directory"}:
            return
        if self.codex_files.has_obsolete_guard(self.runtime_store):
            actions.append(
                PlannedSetupAction(
                    "REMOVE",
                    self.codex_files.obsolete_guard_action(self.runtime_store),
                )
            )

    def _preflight_integration_links(
        self,
        actions: List[PlannedSetupAction],
        conflicts: List[str],
        *,
        materialized: bool,
    ) -> None:
        if materialized:
            entry_for = lambda name: _filesystem_entry(
                self.configuration.integration_worktree / name
            )
        else:
            entry_for = lambda name: self.repository.tree_entry(
                self.integration_revision, name
            )
        links = [
            (".state", self.configuration.state),
            ("CONTEXT.md", self.harness_root / "CONTEXT.md"),
        ]
        # Only documents at <harness>/docs are exposed as the Worktree's docs;
        # otherwise the repository's own docs/ belongs to the repository.
        if links_worktree_documents(self.harness_root, self.configuration.docs):
            links.append(("docs", self.configuration.docs))
        for name, target in links:
            description = self.project_files.link_action(
                self.configuration.integration_worktree,
                name,
                target,
            )
            _preflight_link(
                entry_for(name),
                self.configuration.integration_worktree / name,
                target,
                description,
                actions,
                conflicts,
            )

    def _preflight_exclude_registration(
        self,
        actions: List[PlannedSetupAction],
        conflicts: List[str],
    ) -> None:
        common = self.repository.common_directory
        info = _filesystem_entry(common / "info")
        exclude = _filesystem_entry(common / "info" / "exclude")
        description = self.project_files.exclude_action(common)
        if info is not None and info.kind != "directory":
            _append_conflict(
                conflicts,
                "Git exclude registration is blocked at {0}.".format(common / "info"),
            )
        elif exclude is None:
            actions.append(PlannedSetupAction("REGISTER", description))
        elif exclude.kind != "file":
            _append_conflict(
                conflicts,
                "Git exclude registration is blocked at {0}.".format(
                    common / "info" / "exclude"
                ),
            )
        else:
            try:
                lines = (exclude.content or b"").decode().splitlines()
            except UnicodeError:
                _append_conflict(
                    conflicts,
                    "Git exclude registration is not valid text: {0}.".format(
                        common / "info" / "exclude"
                    ),
                )
            else:
                required = ("/.state", "/.scratch")
                disposition = (
                    "ALREADY CONFIGURED"
                    if all(path in lines for path in required)
                    and "/.state\n/.scratch\n/CONTEXT.md\n/docs\n" not in (exclude.content or b"").decode()
                    else "REGISTER"
                )
                actions.append(PlannedSetupAction(disposition, description))

    @property
    def _graphtraj_ignore_directory(self) -> Optional[Path]:
        """GraphTraj's directory when it lies inside the Source Repository."""

        if self.configuration.project_root.resolve() != self.harness_root.resolve():
            return None
        return self.harness_root / CONFIG_DIRECTORY

    def _preflight_graphtraj_ignore(
        self,
        actions: List[PlannedSetupAction],
        conflicts: List[str],
    ) -> None:
        directory = self._graphtraj_ignore_directory
        if directory is None:
            return
        description = self.project_files.graphtraj_ignore_action(directory)
        entry = _filesystem_entry(directory / ".gitignore")
        if entry is None:
            actions.append(PlannedSetupAction("REGISTER", description))
        elif entry.kind == "file" and entry.content == GRAPHTRAJ_IGNORE.encode():
            actions.append(PlannedSetupAction("ALREADY CONFIGURED", description))
        elif entry.kind == "file" and entry.content == PREVIOUS_GRAPHTRAJ_IGNORE.encode():
            # Setup wrote this earlier standard form; it is updated in place.
            actions.append(PlannedSetupAction("UPDATE", description))
        else:
            # Never overwrite a file GraphTraj did not write in this form.
            _append_conflict(
                conflicts,
                "GraphTraj ignore registration is blocked at {0}: it holds other "
                "content. Remove it and rerun setup.".format(directory / ".gitignore"),
            )

    def apply(self) -> ProjectSetupResult:
        """Apply setup and return completed actions, without prompting.

        Calling apply authorizes the planned branch and Worktree creation.
        ProjectSetupError reports preflight conflicts or partial execution.
        """

        preview = self.preflight()
        pending = tuple(
            action.description
            for action in preview.actions
            if action.disposition != "ALREADY CONFIGURED"
        )
        completed: List[str] = []

        def mark_completed(description: str) -> None:
            if description in pending and description not in completed:
                completed.append(description)

        try:
            if self.write_default_configuration:
                self.configuration_path.parent.mkdir(parents=True, exist_ok=True)
                content = (
                    self.configuration_content
                    if self.configuration_content is not None
                    else default_configuration_content(
                        self.harness_root, self.configuration.project_root
                    )
                )
                self.configuration_path.write_text(content, encoding="utf-8")
                mark_completed("GraphTraj Config: {0}".format(self.configuration_path))
            if self.roles_content is not None:
                self.roles_path.parent.mkdir(parents=True, exist_ok=True)
                self.roles_path.write_text(self.roles_content, encoding="utf-8")
                mark_completed("GraphTraj Roles: {0}".format(self.roles_path))
            elif self.write_default_roles:
                self.roles_path.parent.mkdir(parents=True, exist_ok=True)
                self.roles_path.write_text(default_roles_content(), encoding="utf-8")
                mark_completed("GraphTraj Roles: {0}".format(self.roles_path))
            if self.write_agents_md and not os.path.lexists(str(self.agents_md_path)):
                self.agents_md_path.write_text(
                    render_starter_agents_md(
                        self.harness_root,
                        self.configuration.docs,
                        self.configuration.integration_worktree,
                    ),
                    encoding="utf-8",
                )
                mark_completed(_agents_md_action(self.agents_md_path))
            self.configuration.agent_worktrees.mkdir(parents=True, exist_ok=True)
            mark_completed(
                _directory_action(
                    "Agent Worktree Directory", self.configuration.agent_worktrees
                )
            )
            self.configuration.state.mkdir(parents=True, exist_ok=True)
            mark_completed(
                _directory_action("Harness State Directory", self.configuration.state)
            )
            self.configuration.docs.mkdir(parents=True, exist_ok=True)
            mark_completed(
                _directory_action("Project Documents Directory", self.configuration.docs)
            )
            if self.runtime_store is not None:
                self.runtime_store.mkdir(parents=True, exist_ok=True)
                mark_completed(_directory_action("Harness Runtime Store", self.runtime_store))
            self.runner_store.mkdir(parents=True, exist_ok=True)
            mark_completed(
                _directory_action("Harness Runner Directory", self.runner_store)
            )
            if self.proposed_base is not None:
                self.repository.create_branch(INTEGRATION_BRANCH, self.proposed_base)
                mark_completed(_new_dev_branch_action(self.proposed_base))
                self.repository.add_existing_branch_worktree(
                    INTEGRATION_BRANCH, self.configuration.integration_worktree
                )
                mark_completed(
                    _integration_worktree_action(self.configuration.integration_worktree)
                )
                integration_action = "created"
            elif self.repository.worktree_for_branch(INTEGRATION_BRANCH) is None:
                self.repository.add_existing_branch_worktree(
                    INTEGRATION_BRANCH, self.configuration.integration_worktree
                )
                mark_completed(
                    _integration_worktree_action(self.configuration.integration_worktree)
                )
                integration_action = "registered"
            else:
                integration_action = "reused"
            if self.codex_files is not None and self.runtime_store is not None:
                self.codex_files.remove_obsolete_guard(
                    self.runtime_store,
                    mark_completed,
                )
            self.project_files.install_setup_resources(
                harness_root=self.harness_root,
                integration_worktree=self.configuration.integration_worktree,
                state_directory=self.configuration.state,
                documents_directory=self.configuration.docs,
                common_git_directory=self.repository.common_directory,
                on_action_complete=mark_completed,
            )
            ignore_directory = self._graphtraj_ignore_directory
            if ignore_directory is not None and (
                self.project_files.graphtraj_ignore_action(ignore_directory) in pending
            ):
                self.project_files.write_graphtraj_ignore(
                    ignore_directory, mark_completed
                )
        except (
            CodexProjectError,
            WorkspaceProjectError,
            GitRepositoryError,
            OSError,
        ) as error:
            incomplete = tuple(
                description for description in pending if description not in completed
            )
            raise ProjectSetupError(
                "Setup execution stopped: {0}\n"
                "Completed actions were not rolled back.\n"
                "Completed actions:\n{1}\n"
                "Incomplete actions:\n{2}\n"
                "Correct the cause and rerun setup.".format(
                    error,
                    "\n".join("- {0}".format(action) for action in completed or ["none"]),
                    "\n".join("- {0}".format(action) for action in incomplete or ("none",)),
                )
            ) from error
        return ProjectSetupResult(
            self.configuration.integration_worktree, integration_action, tuple(completed)
        )


def _configured_role_runtimes(parsed_roles: ProjectRoles) -> list[str]:
    """Return runtime names for configured presets without failing on unresolved connections."""
    runtimes: list[str] = []
    for reference, preset in parsed_roles.presets.items():
        if preset.runtime:
            runtimes.append(preset.runtime)
        elif preset.connection:
            try:
                runtimes.append(parsed_roles.preset(reference).runtime)
            except ProjectRolesError:
                entry_name = preset.connection.split("/", 1)[0]
                if entry_name in SUPPORTED_ROLE_RUNTIMES:
                    runtimes.append(entry_name)
    return runtimes


def plan_project_setup(
    harness_root: Path,
    source_repository: Path | None = None,
    *,
    write_agents_md: bool = True,
    roles: Sequence[str] = (),
    backup_repository: str | None = None,
    backup_host: str = DEFAULT_BACKUP_HOST,
    warnings: Optional[List[str]] = None,
) -> ProjectSetupPlan:
    """Plan setup for one selected Source Repository without mutation."""

    root = harness_root.resolve()
    collected_warnings = warnings if warnings is not None else []
    try:
        config_path = configuration_file(root)
        configuration_content: str | None = None
        if configuration_exists(root):
            configuration = load_project_configuration(root)
            write_default_configuration = False
        else:
            parent_kind = _entry_kind(config_path.parent)
            if parent_kind not in {None, "directory"}:
                raise ProjectSetupError(
                    "GraphTraj Config is blocked by a non-directory path: {0}".format(
                        config_path.parent
                    )
                )
            if source_repository is None:
                raise ProjectSetupError(
                    "Setup could not select a Source Repository." + _INIT_GIT_HINT
                )
            configuration_content = render_configuration_content(
                root,
                source_repository,
                backup_repository=backup_repository,
                backup_host=backup_host,
            )
            configuration = default_project_configuration(root, source_repository)
            write_default_configuration = True
        parsed_roles, roles_content, roles_disposition = _prepare_roles_plan(
            root, roles, collected_warnings
        )
        write_default_roles = roles_disposition == "CREATE"
        repository = SourceRepository.from_root(configuration.project_root)
        if not _git_has_head_commit(configuration.project_root):
            raise ProjectSetupError(
                "The Source Repository has no commits yet." + _INIT_GIT_HINT
            )
        if configuration.project_root == root:
            repository.require_main()
        dev_exists = repository.branch_exists(INTEGRATION_BRANCH)
        proposed_base = None if dev_exists else repository.head
        integration_revision = (
            repository.revision(INTEGRATION_BRANCH)
            if dev_exists
            else proposed_base
        )
        codex_files = CodexProjectFiles.for_project(
            root, _configured_role_runtimes(parsed_roles),
        )
        project_files = ProjectFiles.load()
    except (
        CodexProjectError,
        WorkspaceProjectError,
        GitRepositoryError,
        OSError,
        ProjectConfigurationError,
        ProjectRolesError,
    ) as error:
        raise ProjectSetupError(str(error)) from error
    return ProjectSetupPlan(
        harness_root=root,
        repository=repository,
        configuration=configuration,
        roles=parsed_roles,
        codex_files=codex_files,
        project_files=project_files,
        write_default_configuration=write_default_configuration,
        write_default_roles=write_default_roles,
        proposed_base=proposed_base,
        integration_revision=integration_revision,
        write_agents_md=write_agents_md,
        configuration_content=configuration_content,
        roles_content=roles_content,
        roles_disposition=roles_disposition,
    )


def _select_bootstrap_repository(
    root: Path,
    source_repository: str | Path | None,
) -> Path:
    """Select the target repository path for ``init_git=True`` without requiring ``.git``."""
    if configuration_exists(root):
        return load_project_configuration(root).project_root
    if source_repository is not None:
        candidate = Path(source_repository)
        if not candidate.is_absolute():
            candidate = root / candidate
        selected = candidate.resolve()
        if selected != root and selected.parent != root:
            raise ProjectSetupError(
                "The selected Source Repository must be the Harness Project Root "
                "or a direct child of it."
            )
        return selected
    existing = existing_source_repository(root)
    return existing if existing is not None else root


def _bootstrap_git_repository(
    root: Path,
    target_repo: Path,
    *,
    config_content: str,
    roles_content: str | None,
    write_agents_md: bool,
    resolved_hosts: Sequence[str],
) -> tuple[bool, list[str]]:
    """Initialize Git on ``main``, write pre-branch files, and create the initial commit."""
    _require_git_identity(target_repo if target_repo.is_dir() else root)
    target_repo.mkdir(parents=True, exist_ok=True)
    had_git = _has_git_entry(target_repo)

    if not had_git:
        init = subprocess.run(
            ["git", "init", "-b", "main", str(target_repo)],
            check=False,
            text=True,
            capture_output=True,
        )
        if init.returncode != 0:
            raise ProjectSetupError(
                f"git init failed in {target_repo}: {init.stderr.strip() or init.stdout.strip()}"
            )
    else:
        branch_res = subprocess.run(
            ["git", "-C", str(target_repo), "symbolic-ref", "--short", "HEAD"],
            check=False,
            text=True,
            capture_output=True,
        )
        if branch_res.returncode == 0 and branch_res.stdout.strip() != "main":
            sym = subprocess.run(
                ["git", "-C", str(target_repo), "symbolic-ref", "HEAD", "refs/heads/main"],
                check=False,
                text=True,
                capture_output=True,
            )
            if sym.returncode != 0:
                raise ProjectSetupError(
                    f"Failed to set unborn branch to main in {target_repo}: {sym.stderr.strip()}"
                )

    config_path = configuration_file(root)
    if not configuration_exists(root):
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(config_content, encoding="utf-8")

    if roles_content is not None:
        r_path = roles_file(root)
        r_path.parent.mkdir(parents=True, exist_ok=True)
        r_path.write_text(roles_content, encoding="utf-8")

    if target_repo.resolve() == root.resolve():
        ProjectFiles.write_graphtraj_ignore(root / CONFIG_DIRECTORY)

    agents_path = root / "AGENTS.md"
    if write_agents_md and not os.path.lexists(str(agents_path)):
        default_cfg = load_project_configuration(root)
        agents_path.write_text(
            render_starter_agents_md(root, default_cfg.docs, default_cfg.integration_worktree),
            encoding="utf-8",
        )

    rules           = host_gitignore_rules(resolved_hosts)
    gitignore_added = ensure_gitignore_rules(target_repo / ".gitignore", rules)

    add = subprocess.run(
        ["git", "-C", str(target_repo), "add", "-A"],
        check=False,
        text=True,
        capture_output=True,
    )
    if add.returncode != 0:
        raise ProjectSetupError(
            f"git add failed in {target_repo}: {add.stderr.strip() or add.stdout.strip()}"
        )

    staged = subprocess.run(
        ["git", "-C", str(target_repo), "diff", "--cached", "--quiet"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    commit_cmd = ["git", "-C", str(target_repo), "commit", "-m", "Initialize GraphTraj project"]
    if staged.returncode == 0:
        commit_cmd.insert(4, "--allow-empty")
    commit = subprocess.run(commit_cmd, check=False, text=True, capture_output=True)
    if commit.returncode != 0:
        raise ProjectSetupError(
            f"Initial Git commit failed in {target_repo}: {commit.stderr.strip() or commit.stdout.strip()}"
        )
    return True, gitignore_added


def execute_project_setup(
    harness_root: Path,
    *,
    source_repository: str | Path | None = None,
    apply: bool = False,
    create_dev: bool = False,
    init_git: bool = False,
    hosts: Sequence[str] = (),
    no_sidecar: bool = False,
    dsh_finish_check: bool = True,
    roles: Sequence[str] = (),
    backup_repo: str | None = None,
    backup_host: str | None = None,
    write_agents_md: bool = True,
    sync_dev: bool = True,
) -> dict[str, Any]:
    """Preview or apply unified one-command GraphTraj project setup.

    Parameters
    ----------
    harness_root
        Target Harness Project Root directory.
    source_repository
        Optional explicit Source Repository directory (root or direct child).
    apply
        When ``False``, validate and return a read-only preview without
        mutating the filesystem. When ``True``, execute all planned actions.
    create_dev
        Must be ``True`` alongside ``apply=True`` when creating a new ``dev``
        branch.
    init_git
        When ``True``, initialize Git on ``main`` and create an initial commit
        when the target directory has no ``.git`` or no commits yet.
    hosts
        Zero or more host names from ``auto|claude|antigravity|codex|dsh|pi``.
    no_sidecar
        Passed to Antigravity host wiring to skip managed Sidecar registration.
    dsh_finish_check
        Sets ``config.finishCheck`` in DSH's generated patch (default ``True``).
    roles
        Repeatable ``--role`` specs to scaffold/merge into ``roles.yml``.
    backup_repo
        Optional ``owner/name`` or ``"auto"`` (parsed from ``origin`` remote).
    backup_host
        Optional GitHub host override (default ``github.com``).
    write_agents_md
        When ``True`` (default), write starter ``<harness_root>/AGENTS.md`` if
        absent; never overwrites an existing file or symlink.
    sync_dev
        When ``True`` (default), fast-forward a clean ``dev`` Integration
        Worktree that is strictly behind Source Repository ``HEAD``.

    Returns
    -------
    dict[str, Any]
        Structured setup preview or completion report (including ``doctor``
        summary on ``apply=True``).
    """
    root = harness_root.resolve()
    refuse_derived_worktree(root)

    warnings: list[str] = []
    agents_existed_before = os.path.lexists(str(root / "AGENTS.md"))
    manuals_preview       = sync_agents_manuals(root, write=False)
    entry_skill_path      = root / AGENTS_ENTRY_SKILL / "SKILL.md"
    entry_skill_material, entry_skill_status = agents_entry_skill_material(root)

    try:
        resolved_hosts, host_preview = configure_hosts(
            root,
            hosts,
            write=False,
            no_sidecar=no_sidecar,
            dsh_finish_check=dsh_finish_check,
        )
    except ValueError as error:
        raise ProjectSetupError(str(error)) from error

    # Resolve target repository directory (allowing uninitialized directories when init_git=True).
    if init_git:
        try:
            selected_repo = _select_bootstrap_repository(root, source_repository)
        except ProjectConfigurationError as error:
            raise ProjectSetupError(str(error)) from error
        needs_bootstrap = (
            not _has_git_entry(selected_repo) or not _git_has_head_commit(selected_repo)
        )
    else:
        needs_bootstrap = False
        if configuration_exists(root):
            try:
                selected_repo = load_project_configuration(root).project_root
            except ProjectConfigurationError as error:
                raise ProjectSetupError(str(error)) from error
        else:
            if source_repository is not None:
                candidate = Path(source_repository)
                if not candidate.is_absolute():
                    candidate = root / candidate
                selected_repo = require_source_repository(root, candidate)
            else:
                existing = existing_source_repository(root)
                if existing is None:
                    raise ProjectSetupError(
                        "Setup could not select a Source Repository." + _INIT_GIT_HINT
                    )
                selected_repo = existing

    resolved_backup_repo, resolved_backup_host = _resolve_backup_settings(
        selected_repo, backup_repo, backup_host, warnings
    )
    effective_backup_host = resolved_backup_host or DEFAULT_BACKUP_HOST

    if needs_bootstrap:
        try:
            config_content = render_configuration_content(
                root,
                selected_repo,
                backup_repository=resolved_backup_repo,
                backup_host=effective_backup_host,
            )
            default_cfg = default_project_configuration(root, selected_repo)
            _, roles_content, roles_disp = _prepare_roles_plan(root, roles, warnings)
        except (ProjectConfigurationError, ProjectRolesError) as error:
            raise ProjectSetupError(str(error)) from error

        _require_git_identity(selected_repo if selected_repo.is_dir() else root)

        planned_actions: list[dict[str, str]] = []
        if not _has_git_entry(selected_repo):
            planned_actions.append({
                "disposition": "CREATE",
                "description": f"Initialize Git repository on main: {selected_repo}",
            })
        planned_actions.append({
            "disposition": "ALREADY CONFIGURED" if configuration_exists(root) else "CREATE",
            "description": f"GraphTraj Config: {configuration_file(root)}",
        })
        planned_actions.append({
            "disposition": roles_disp,
            "description": f"GraphTraj Roles: {roles_file(root)}",
        })
        if write_agents_md:
            planned_actions.append({
                "disposition": "ALREADY CONFIGURED" if agents_existed_before else "CREATE",
                "description": _agents_md_action(root / "AGENTS.md"),
            })
        if selected_repo.resolve() == root.resolve():
            planned_actions.append({
                "disposition": "REGISTER",
                "description": ProjectFiles.graphtraj_ignore_action(root / CONFIG_DIRECTORY),
            })
        if manuals_preview["status"] in _MATERIAL_DISPOSITIONS:
            planned_actions.append({
                "disposition": _MATERIAL_DISPOSITIONS[manuals_preview["status"]],
                "description": f"GraphTraj Managed Manuals: {manuals_preview['path']}",
            })
        if entry_skill_status in _MATERIAL_DISPOSITIONS:
            planned_actions.append({
                "disposition": _MATERIAL_DISPOSITIONS[entry_skill_status],
                "description": f"GraphTraj Entry Skill: {entry_skill_path}",
            })
        missing_rules = missing_gitignore_rules(
            selected_repo / ".gitignore",
            host_gitignore_rules(resolved_hosts),
        )
        if missing_rules:
            planned_actions.append({
                "disposition": "UPDATE",
                "description": f"Update root .gitignore rules: {selected_repo / '.gitignore'}",
            })
        planned_actions.extend([
            {"disposition": "CREATE", "description": f"Initial commit on main: {selected_repo}"},
            {"disposition": "CREATE", "description": "Create dev branch from initial main commit"},
            {"disposition": "CREATE", "description": _integration_worktree_action(default_cfg.integration_worktree)},
        ])
        for host_name in resolved_hosts:
            planned_actions.append({
                "disposition": "CONFIGURE",
                "description": f"Configure Main host: {host_name}",
            })

        if not apply:
            return {
                "actions":       planned_actions,
                "proposed_base": "main",
                "applied":       False,
                "manuals":       manuals_preview,
                "entry_skill":   {"path": str(entry_skill_path), "status": entry_skill_status},
                "warnings":      warnings,
                "host_results":  host_preview,
            }

        if not create_dev:
            raise ProjectSetupError(
                "Applying setup must explicitly confirm creating dev from main."
            )

        git_initialized, bootstrap_gitignore_added = _bootstrap_git_repository(
            root,
            selected_repo,
            config_content=config_content,
            roles_content=roles_content,
            write_agents_md=write_agents_md,
            resolved_hosts=resolved_hosts,
        )
    else:
        git_initialized           = False
        bootstrap_gitignore_added = []

    plan    = plan_project_setup(
        root,
        None if configuration_exists(root) else selected_repo,
        write_agents_md=write_agents_md,
        roles=() if git_initialized else roles,
        backup_repository=resolved_backup_repo,
        backup_host=effective_backup_host,
        warnings=warnings,
    )
    preview = plan.preflight()

    actions = [
        {"disposition": action.disposition, "description": action.description}
        for action in preview.actions
    ]
    if (
        not plan.write_default_configuration
        and (resolved_backup_repo is not None or resolved_backup_host is not None)
    ):
        actions.append({
            "disposition": "UPDATE",
            "description": f"Update GraphTraj Config backup settings: {plan.configuration_path}",
        })
    if manuals_preview["status"] in _MATERIAL_DISPOSITIONS:
        actions.append({
            "disposition": _MATERIAL_DISPOSITIONS[manuals_preview["status"]],
            "description": f"GraphTraj Managed Manuals: {manuals_preview['path']}",
        })
    if entry_skill_status in _MATERIAL_DISPOSITIONS:
        actions.append({
            "disposition": _MATERIAL_DISPOSITIONS[entry_skill_status],
            "description": f"GraphTraj Entry Skill: {entry_skill_path}",
        })
    for host_name in resolved_hosts:
        actions.append({
            "disposition": "CONFIGURE",
            "description": f"Configure Main host: {host_name}",
        })
    missing_rules = missing_gitignore_rules(
        plan.configuration.project_root / ".gitignore",
        host_gitignore_rules(resolved_hosts),
    )
    if missing_rules:
        actions.append({
            "disposition": "UPDATE",
            "description": f"Update root .gitignore rules: {plan.configuration.project_root / '.gitignore'}",
        })

    if not apply:
        return {
            "actions":       actions,
            "proposed_base": plan.proposed_base,
            "applied":       False,
            "manuals":       manuals_preview,
            "entry_skill":   {"path": str(entry_skill_path), "status": entry_skill_status},
            "warnings":      warnings,
            "host_results":  host_preview,
        }

    if plan.proposed_base is not None and not create_dev:
        raise ProjectSetupError(
            "Applying setup must explicitly confirm creating dev from {0}.".format(
                plan.proposed_base
            )
        )

    result = plan.apply()
    completed = list(result.completed_actions)

    # Update backup section in an already-existing config.yml idempotently.
    if (
        not plan.write_default_configuration
        and (resolved_backup_repo is not None or resolved_backup_host is not None)
    ):
        try:
            changed = update_configuration_backup(
                plan.configuration_path,
                root,
                backup_repository=resolved_backup_repo,
                backup_host=resolved_backup_host,
            )
        except ProjectConfigurationError as error:
            raise ProjectSetupError(str(error)) from error
        if changed:
            completed.append(f"Update GraphTraj Config backup settings: {plan.configuration_path}")

    # Apply requested Main-host wiring, managed manuals, default entry Skill,
    # and idempotent root .gitignore rules.
    try:
        applied_hosts, host_results = configure_hosts(
            root,
            hosts,
            write=True,
            no_sidecar=no_sidecar,
            dsh_finish_check=dsh_finish_check,
        )
    except ValueError as error:
        raise ProjectSetupError(str(error)) from error
    for host_name in applied_hosts:
        completed.append(f"Configure Main host: {host_name}")

    manuals_result = sync_agents_manuals(root, write=True)
    if manuals_result["status"] in {"create", "update"}:
        completed.append(f"GraphTraj Managed Manuals: {manuals_result['path']}")

    if entry_skill_material:
        remaining_skill, _ = agents_entry_skill_material(root)
        if remaining_skill:
            write_adoption(remaining_skill)
        if entry_skill_status in {"create", "update"}:
            completed.append(f"GraphTraj Entry Skill: {entry_skill_path}")

    gitignore_added = list(bootstrap_gitignore_added)
    newly_added     = ensure_gitignore_rules(
        plan.configuration.project_root / ".gitignore",
        host_gitignore_rules(applied_hosts),
    )
    for rule in newly_added:
        if rule not in gitignore_added:
            gitignore_added.append(rule)
    if newly_added:
        completed.append(
            f"Update root .gitignore rules: {plan.configuration.project_root / '.gitignore'}"
        )

    dev_sync, dev_sync_reason = _sync_dev_to_head(
        plan.repository,
        result.integration_worktree,
        sync_dev=sync_dev,
    )
    if dev_sync == "fast-forwarded":
        completed.append(f"Fast-forward dev Integration Worktree: {result.integration_worktree}")

    final_config = load_project_configuration(root)

    try:
        diagnosis = diagnose_project(root)
        doctor_summary = {
            "roles_checked":    diagnosis.roles_checked,
            "role_diagnostics": list(diagnosis.role_diagnostics),
            "warnings":         list(diagnosis.warnings),
        }
    except DoctorError as error:
        doctor_summary = {
            "roles_checked":    False,
            "role_diagnostics": [str(error)],
            "warnings":         [],
        }

    if not write_agents_md:
        agents_status = "skipped"
    elif agents_existed_before:
        agents_status = "preserved"
    else:
        agents_status = "created"

    document: dict[str, Any] = {
        "actions":              actions,
        "proposed_base":        plan.proposed_base,
        "applied":              True,
        "integration_worktree": str(result.integration_worktree),
        "integration_action":   result.integration_action,
        "completed_actions":    completed,
        "git_initialized":      git_initialized,
        "agents_md":            {"path": str(root / "AGENTS.md"), "status": agents_status},
        "manuals":              manuals_result,
        "entry_skill":          {"path": str(entry_skill_path), "status": entry_skill_status},
        "backup":               {
            "repository":     final_config.backup_repository,
            "host":           final_config.backup_host,
            "overview_issue": final_config.backup_overview_issue,
        },
        "host_results":         host_results,
        "gitignore_added":      gitignore_added,
        "dev_sync":             dev_sync,
        "warnings":             warnings,
        "doctor":               doctor_summary,
    }
    if dev_sync_reason is not None:
        document["dev_sync_reason"] = dev_sync_reason
    return document
