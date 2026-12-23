"""Install the workspace links and Git ignore rules shared by setup and Worktrees."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable, Optional, Sequence

from graphtraj.configuration.project_configuration import links_worktree_documents


# Project-local managed manuals and default entry Skill always materialized by
# graphtraj setup, independent of --host selection.
DEFAULT_SETUP_GITIGNORE_RULES: tuple[str, ...] = (
    ".agents/manuals/",
    ".agents/skills/graphtraj/",
)

# Project-local host integration paths that hold absolute machine paths or
# generated Skill copies and belong in the repository's root .gitignore.
HOST_GITIGNORE_RULES: dict[str, tuple[str, ...]] = {
    "claude": (
        ".mcp.json",
        ".claude/settings.local.json",
        ".claude/skills/graphtraj-claude-host/",
        ".claude/skills/graphtraj/",
        ".graphtraj/claude-host/",
    ),
    "antigravity": (
        ".agents/plugins/graphtraj/",
        ".agents/skills/graphtraj/",
        ".graphtraj/antigravity-host/",
    ),
    "codex": (
        ".codex/config.toml",
        ".codex/hooks.json",
        ".agents/skills/graphtraj/",
    ),
    "dsh": (
        ".agents/skills/graphtraj/",
    ),
    "pi": (
        ".agents/skills/graphtraj/",
    ),
}


# When the Harness Project Root is itself the Source Repository, .graphtraj/
# sits inside the repository. Everything in it is GraphTraj's (or its swarm's)
# private record except the two files the operator edits and the default
# Project Documents directory, which stay visible.
GRAPHTRAJ_IGNORE = """\
# Written by graphtraj setup: GraphTraj's private runtime files stay out of Git.
/*
!/config.yml
!/roles.yml
!/docs/
!/core/
/core/*
!/core/config.yml
!/core/roles.yml
"""
# The earlier standard content; setup replaces it rather than reporting a conflict.
PREVIOUS_GRAPHTRAJ_IGNORE = GRAPHTRAJ_IGNORE.replace("!/docs/\n", "")


class WorkspaceProjectError(Exception):
    """Workspace link or ignore resources could not be installed."""


class ProjectFiles:
    """Install the .state, CONTEXT.md and docs links and their ignore rules."""

    @staticmethod
    def link_action(
        integration_worktree: Path,
        name: str,
        target: Path,
    ) -> str:
        """Describe one Integration Worktree symlink mutation."""

        return "Integration {0} link: {1} -> {2}".format(
            name.removeprefix("."),
            integration_worktree / name,
            target,
        )

    @staticmethod
    def exclude_action(common_git_directory: Path) -> str:
        """Describe the machine-local Git exclude registration."""

        return "Ignore Worktree views in {0}".format(
            common_git_directory / "info" / "exclude"
        )

    @staticmethod
    def graphtraj_ignore_action(graphtraj_directory: Path) -> str:
        """Describe the ignore file that keeps GraphTraj's own records out of Git."""

        return "Ignore GraphTraj runtime files in {0}".format(
            graphtraj_directory / ".gitignore"
        )

    @staticmethod
    def write_graphtraj_ignore(
        graphtraj_directory: Path,
        on_action_complete: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Write the self-contained ignore file inside GraphTraj's own directory."""

        graphtraj_directory.mkdir(parents=True, exist_ok=True)
        (graphtraj_directory / ".gitignore").write_text(
            GRAPHTRAJ_IGNORE, encoding="utf-8"
        )
        if on_action_complete is not None:
            on_action_complete(
                ProjectFiles.graphtraj_ignore_action(graphtraj_directory)
            )

    @classmethod
    def load(cls) -> "ProjectFiles":
        return cls()

    def install_setup_resources(
        self,
        *,
        harness_root: Path,
        integration_worktree: Path,
        state_directory: Path,
        documents_directory: Path,
        common_git_directory: Path,
        on_action_complete: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Install workspace links and ignore rules without touching the Runtime store."""

        self._ensure_link(
            integration_worktree,
            ".state",
            state_directory,
            on_action_complete,
        )
        created_documents = []
        if self._ensure_link(
            integration_worktree,
            "CONTEXT.md",
            harness_root / "CONTEXT.md",
            on_action_complete,
        ):
            created_documents.append("CONTEXT.md")
        # Any other documents location leaves the repository's docs/ alone.
        if links_worktree_documents(harness_root, documents_directory) and self._ensure_link(
            integration_worktree,
            "docs",
            documents_directory,
            on_action_complete,
        ):
            created_documents.append("docs")
        self._ensure_links_are_ignored(
            common_git_directory, on_action_complete,
            integration_worktree, created_documents,
        )

    @staticmethod
    def link_text(
        integration_worktree: Path,
        target: Path,
    ) -> str:
        """Return the stable repository-local link text setup will install."""

        return os.path.relpath(target, integration_worktree)

    @staticmethod
    def _ensure_link(
        integration_worktree: Path,
        name: str,
        target: Path,
        on_action_complete: Optional[Callable[[str], None]],
    ) -> bool:
        link = integration_worktree / name
        if os.path.lexists(str(link)):
            if (name == "docs" and (link.is_dir() or link.is_symlink())) or (
                name == "CONTEXT.md" and (link.is_file() or link.is_symlink())
            ):
                return False
            if link.is_symlink() and link.resolve() == target.resolve():
                return False
            raise WorkspaceProjectError(
                "Integration {0} does not resolve to its Harness Directory.".format(
                    name
                )
            )
        link.symlink_to(
            ProjectFiles.link_text(
                integration_worktree,
                target,
            ),
            target_is_directory=target.is_dir(),
        )
        if on_action_complete is not None:
            on_action_complete(
                ProjectFiles.link_action(
                    integration_worktree,
                    name,
                    target,
                )
            )
        if link.resolve() != target.resolve():
            raise WorkspaceProjectError(
                "Integration {0} does not resolve to its Harness Directory.".format(
                    name
                )
            )

        return True

    @staticmethod
    def _ensure_links_are_ignored(
        common_git_directory: Path,
        on_action_complete: Optional[Callable[[str], None]],
        worktree: Path,
        created_documents: list[str],
    ) -> None:
        exclude_file = common_git_directory / "info" / "exclude"
        exclude_file.parent.mkdir(parents=True, exist_ok=True)
        existing = (
            exclude_file.read_text(encoding="utf-8")
            if exclude_file.exists()
            else ""
        )
        # The old installer emitted this complete sequence without a marker.
        # Leave isolated matching rules alone: they may belong to the user.
        legacy = "/.state\n/.scratch\n/CONTEXT.md\n/docs\n"
        updated = ("\n" + existing).replace(
            "\n" + legacy, "\n/.state\n/.scratch\n"
        )[1:]
        migrated = updated != existing
        if migrated:
            exclude_file.write_text(updated, encoding="utf-8")
            existing = updated
            for name in ("CONTEXT.md", "docs"):
                if (worktree / name).is_symlink() and name not in created_documents:
                    created_documents.append(name)
        ignore_worktree_documents(worktree, created_documents)
        missing = [
            path
            for path in ("/.state", "/.scratch")
            if path not in existing.splitlines()
        ]
        if not missing:
            return
        separator = "" if not existing or existing.endswith("\n") else "\n"
        with exclude_file.open("a", encoding="utf-8") as stream:
            stream.write("{0}{1}\n".format(separator, "\n".join(missing)))
        if on_action_complete is not None:
            on_action_complete(
                ProjectFiles.exclude_action(common_git_directory)
            )


def ignore_worktree_documents(worktree: Path, created: list[str]) -> None:
    """Keep generated document links out of this Worktree's status only."""
    def git(*arguments: str) -> str:
        result = subprocess.run(
            ["git", "-C", str(worktree), *arguments],
            text=True, capture_output=True,
        )
        if result.returncode and not (arguments[0] == "config" and result.returncode == 1):
            raise WorkspaceProjectError(result.stderr.strip())
        return result.stdout.strip()

    git_directory = Path(git("rev-parse", "--absolute-git-dir"))
    exclude = git_directory / "graphtraj-document-exclude"
    marker = "# GraphTraj generated document links\n"
    previous = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    previous_rules = previous.partition(marker)[2].splitlines()
    names = [name for name in ("CONTEXT.md", "docs")
             if (name in created or "/" + name in previous_rules)
             and (worktree / name).is_symlink()
             and not git("ls-files", "--", name)]
    if not names and not previous:
        return
    current = git("config", "--path", "--get", "core.excludesFile")
    if current != str(exclude):
        # Retain the effective user ignore file as the base of our local copy.
        original = current or str(Path(os.environ.get(
            "XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "git/ignore")
        if git("config", "--bool", "--get", "extensions.worktreeConfig") != "true":
            git("config", "extensions.worktreeConfig", "true")
        git("config", "--worktree", "graphtraj.originalExcludesFile", original)
    else:
        original = git("config", "--worktree", "--path", "--get", "graphtraj.originalExcludesFile")
    source = Path(original)
    if not source.is_absolute():
        source = worktree / source
    base = source.read_text(encoding="utf-8") if source.is_file() else ""
    content = base + ("\n" if base and not base.endswith("\n") else "")
    content += marker + "".join("/" + name + "\n" for name in names)
    if content != previous:
        exclude.write_text(content, encoding="utf-8")
    git("config", "--worktree", "core.excludesFile", str(exclude))


def host_gitignore_rules(hosts: Sequence[str]) -> tuple[str, ...]:
    """Return deduplicated repository-root ``.gitignore`` rules for setup and ``hosts``."""
    ordered: list[str] = list(DEFAULT_SETUP_GITIGNORE_RULES)
    for host in hosts:
        for rule in HOST_GITIGNORE_RULES.get(host, ()):
            if rule not in ordered:
                ordered.append(rule)
    return tuple(ordered)


def missing_gitignore_rules(gitignore_path: Path, rules: Sequence[str]) -> list[str]:
    """Return ordered deduplicated rules not already present in ``gitignore_path``."""
    existing_lines: set[str] = set()
    if gitignore_path.is_file():
        existing_lines = {
            line.strip()
            for line in gitignore_path.read_text(encoding="utf-8").splitlines()
        }
    missing: list[str] = []
    for rule in rules:
        normalized = rule.strip()
        if normalized and normalized not in existing_lines and normalized not in missing:
            missing.append(normalized)
    return missing


def ensure_gitignore_rules(gitignore_path: Path, rules: Sequence[str]) -> list[str]:
    """Idempotently append missing ``rules`` to ``gitignore_path``.

    Existing lines and user comments are preserved untouched. Returns the exact
    list of rules appended (empty when already present).
    """
    missing = missing_gitignore_rules(gitignore_path, rules)
    if not missing:
        return []
    existing = (
        gitignore_path.read_text(encoding="utf-8")
        if gitignore_path.is_file()
        else ""
    )
    separator = "" if not existing or existing.endswith("\n") else "\n"
    gitignore_path.parent.mkdir(parents=True, exist_ok=True)
    with gitignore_path.open("a", encoding="utf-8") as stream:
        stream.write("{0}{1}\n".format(separator, "\n".join(missing)))
    return missing
