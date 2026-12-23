"""Behavior tests for project-local managed manuals, default entry Skill, and symmetric uninstall."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess

import pytest

from graphtraj.interfaces import gateway
from graphtraj.runtimes.claude import host as claude_host
from graphtraj.workspace.host_setup import (
    AGENTS_ENTRY_SKILL,
    AGENTS_MANUALS_DIR,
    ENTRY_MARKER,
    MANUALS_MARKER,
    agents_manuals_material,
    refresh_managed_project_materials,
    sync_agents_manuals,
)
from graphtraj.workspace.project_files import (
    DEFAULT_SETUP_GITIGNORE_RULES,
    host_gitignore_rules,
)
from graphtraj.workspace.project_initialization import (
    execute_project_setup,
    render_starter_agents_md,
)
from graphtraj.workspace.uninstall import uninstall


EXPECTED_MANUAL_PATHS = (
    "concept-clarification/guide.md",
    "research/guide.md",
    "setup-project/guide.md",
    "task-breakdown/guide.md",
    "task-delivery/guide.md",
    "task-delivery/references/command-inputs.md",
    "task-delivery/references/recovery.md",
)


def _git(directory: Path, *arguments: str) -> str:
    """Run one Git command in ``directory`` and return stripped stdout."""
    result = subprocess.run(
        ["git", *arguments],
        cwd=directory,
        check=True,
        text=True,
        capture_output=True,
    )
    return result.stdout.strip()


def _init_repo(directory: Path) -> Path:
    """Create a minimal Git repository on ``main`` with one commit."""
    directory.mkdir(parents=True, exist_ok=True)
    _git(directory, "init", "-b", "main")
    _git(directory, "config", "user.name", "Test User")
    _git(directory, "config", "user.email", "test@example.invalid")
    (directory / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(directory, "add", "README.md")
    _git(directory, "commit", "-m", "Initial commit")
    return directory


def _sha256(text: str) -> str:
    """Return the hex SHA-256 digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_fake_delivery(
    root: Path,
    manuals: dict[str, str],
    skill_text: str | None = None,
) -> Path:
    """Populate a fake ``share/graphtraj`` tree with ``manuals/`` and optional entry ``SKILL.md``."""
    for rel, content in manuals.items():
        target = root / "manuals" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    if skill_text is not None:
        skill = root / "skills" / "graphtraj" / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(skill_text, encoding="utf-8")
    return root


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate HOME, Git identity, and strip all host-detection environment markers."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    gitconfig = home / "gitconfig"
    gitconfig.write_text(
        "[user]\n\tname = Setup Tester\n\temail = setup@example.invalid\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    for key in list(os.environ):
        if key == "CLAUDECODE" or key.startswith((
            "ANTIGRAVITY_", "CLAUDE_CODE_", "CODEX_", "DSH_", "PI_",
        )):
            monkeypatch.delenv(key, raising=False)
    return home


# ---------------------------------------------------------------------------
# 1. Default setup without --host (plain repo & --init-git) and --host dedup
# ---------------------------------------------------------------------------

def test_default_setup_without_host_materializes_manuals_entry_skill_and_gitignore(
    tmp_path: Path, isolated_env: Path,
) -> None:
    """Plain ``execute_project_setup`` (no hosts, no host env) writes 7 manuals, 1 Skill, AGENTS.md, and .gitignore."""
    assert DEFAULT_SETUP_GITIGNORE_RULES == (".agents/manuals/", ".agents/skills/graphtraj/")
    assert host_gitignore_rules(()) == DEFAULT_SETUP_GITIGNORE_RULES
    assert host_gitignore_rules(("codex", "pi")).count(".agents/skills/graphtraj/") == 1

    repo = _init_repo(tmp_path / "plain-repo")

    # Preview makes zero filesystem mutations and reports manuals + entry_skill.
    preview = execute_project_setup(repo, apply=False)
    assert preview["applied"] is False
    assert not (repo / ".agents").exists()
    assert not (repo / ".gitignore").exists()
    assert preview["manuals"]["status"] == "create"
    assert sorted(preview["manuals"]["files"]) == sorted(EXPECTED_MANUAL_PATHS)
    assert all(value == "create" for value in preview["manuals"]["files"].values())
    assert preview["entry_skill"]["status"] == "create"

    # Apply creates all 7 manuals, .graphtraj-managed, single entry Skill, AGENTS.md, and .gitignore.
    applied = execute_project_setup(repo, apply=True, create_dev=True)
    assert applied["applied"] is True
    assert applied["manuals"]["status"] == "create"
    assert applied["entry_skill"] == {
        "path":   str((repo / AGENTS_ENTRY_SKILL / "SKILL.md").resolve()),
        "status": "create",
    }

    manuals_dir = repo / AGENTS_MANUALS_DIR
    manifest    = json.loads((manuals_dir / MANUALS_MARKER).read_text(encoding="utf-8"))
    assert manifest["version"] == 1
    assert sorted(manifest["files"]) == sorted(EXPECTED_MANUAL_PATHS)
    for rel in EXPECTED_MANUAL_PATHS:
        manual_file = manuals_dir / rel
        assert manual_file.is_file()
        assert manifest["files"][rel] == hashlib.sha256(manual_file.read_bytes()).hexdigest()

    # Only the single /graphtraj entry Skill exists under .agents/skills/ (zero extra Skill dirs).
    skills_root = repo / ".agents" / "skills"
    assert sorted(child.name for child in skills_root.iterdir()) == ["graphtraj"]
    assert (skills_root / "graphtraj" / "SKILL.md").is_file()
    assert (skills_root / "graphtraj" / ENTRY_MARKER).is_file()

    # Root .gitignore contains both default rules without duplicates, keeping .agents/ untracked & ignored.
    gitignore_lines = (repo / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".agents/manuals/" in gitignore_lines
    assert ".agents/skills/graphtraj/" in gitignore_lines
    assert applied["gitignore_added"] == [".agents/manuals/", ".agents/skills/graphtraj/"]
    status_lines = _git(repo, "status", "--porcelain", "--untracked-files=all").splitlines()
    assert not any(".agents/" in line for line in status_lines)

    # Re-running setup is completely idempotent.
    rerun = execute_project_setup(repo, apply=True, create_dev=True)
    assert rerun["manuals"]["status"] == "already_configured"
    assert rerun["entry_skill"]["status"] == "already_configured"
    assert rerun["gitignore_added"] == []


def test_init_git_bootstrap_without_host_keeps_agents_files_gitignored(
    tmp_path: Path, isolated_env: Path,
) -> None:
    """``--init-git`` without ``--host`` commits default .gitignore rules and leaves ``git status`` clean."""
    empty = tmp_path / "fresh-dir"
    empty.mkdir()

    preview = execute_project_setup(empty, apply=False, init_git=True)
    assert preview["applied"] is False
    assert preview["manuals"]["status"] == "create"
    assert preview["entry_skill"]["status"] == "create"
    assert not (empty / ".git").exists()
    assert not (empty / ".agents").exists()

    applied = execute_project_setup(empty, apply=True, create_dev=True, init_git=True)
    assert applied["git_initialized"] is True
    assert applied["manuals"]["status"] == "create"
    assert applied["entry_skill"]["status"] == "create"
    assert (empty / AGENTS_MANUALS_DIR / MANUALS_MARKER).is_file()
    assert (empty / AGENTS_ENTRY_SKILL / "SKILL.md").is_file()
    assert ".agents/manuals/" in (empty / ".gitignore").read_text(encoding="utf-8")
    assert ".agents/skills/graphtraj/" in (empty / ".gitignore").read_text(encoding="utf-8")
    assert _git(empty, "status", "--porcelain") == ""


def test_explicit_host_deduplicates_entry_skill_and_gitignore_rules(
    tmp_path: Path, isolated_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit ``--host codex`` and ``--host claude`` deduplicate entry Skill and .gitignore entries cleanly."""
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    for name in ("claude", "graphtraj-mcp"):
        stub = fake_bin / name
        stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", os.pathsep.join((str(fake_bin), os.environ.get("PATH", ""))))

    repo = _init_repo(tmp_path / "with-hosts")
    result = execute_project_setup(
        repo,
        apply=True,
        create_dev=True,
        hosts=("claude", "codex"),
    )
    assert result["manuals"]["status"] == "create"
    assert result["entry_skill"]["status"] == "create"
    assert sorted(p.name for p in (repo / ".agents" / "skills").iterdir()) == ["graphtraj"]
    assert sorted(p.name for p in (repo / ".claude" / "skills").iterdir()) == [
        "graphtraj",
        "graphtraj-claude-host",
    ]
    gitignore_lines = (repo / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert gitignore_lines.count(".agents/manuals/") == 1
    assert gitignore_lines.count(".agents/skills/graphtraj/") == 1
    assert gitignore_lines.count(".claude/skills/graphtraj/") == 1


# ---------------------------------------------------------------------------
# 2. Entry SKILL.md and starter AGENTS.md pointers
# ---------------------------------------------------------------------------

def test_entry_skill_and_starter_agents_md_point_to_local_manuals_and_one_shot_describe(
    tmp_path: Path,
) -> None:
    """Both ``skills/graphtraj/SKILL.md`` and ``render_starter_agents_md`` list local manuals and MCP describe."""
    root = tmp_path / "proj"
    agents_md = render_starter_agents_md(
        root, root / ".graphtraj" / "docs", root / ".graphtraj" / ".agent-worktrees" / "dev",
    )
    skill_md = (
        Path(__file__).resolve().parents[1] / "skills" / "graphtraj" / "SKILL.md"
    ).read_text(encoding="utf-8")

    for text in (agents_md, skill_md):
        for rel in EXPECTED_MANUAL_PATHS:
            assert rel in text
        assert ".agents/manuals/" in text
        assert "manual_ref" in text
        assert "describe" in text
        assert "input_schema" in text
        assert "examples" in text
        assert "--help" in text
        # Preserve existing guardrails.
        assert "polling timer" in text.lower()
        assert "task_extend_budget" in text
        assert "additional_minutes" in text
        assert "session_reports" in text
        assert "session_read" in text

    assert ".agents/skills/graphtraj/SKILL.md" in agents_md


# ---------------------------------------------------------------------------
# 3. SHA-256 user-edit preservation, upgrade sync, stale cleanup & refresh API
# ---------------------------------------------------------------------------

def test_sync_agents_manuals_upgrade_preservation_stale_cleanup_and_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``sync_agents_manuals`` upgrades unmodified files, preserves user edits/symlinks, and prunes stale entries."""
    v1_share = _write_fake_delivery(
        tmp_path / "share-v1",
        {
            "task-breakdown/guide.md":                    "breakdown v1\n",
            "research/guide.md":                          "research v1\n",
            "legacy/old-unmodified.md":                   "old unmodified\n",
            "legacy/old-edited.md":                       "old edited v1\n",
            "task-delivery/references/command-inputs.md": "inputs v1\n",
        },
    )
    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: v1_share)

    project     = tmp_path / "project"
    project.mkdir()
    manuals_dir = project / AGENTS_MANUALS_DIR

    # Pre-seed a user-owned file and a broken symlink before first sync.
    preexisting = manuals_dir / "research" / "guide.md"
    preexisting.parent.mkdir(parents=True)
    preexisting.write_text("user pre-existing research guide\n", encoding="utf-8")

    broken_link = manuals_dir / "task-delivery" / "references" / "command-inputs.md"
    broken_link.parent.mkdir(parents=True)
    broken_link.symlink_to(tmp_path / "does-not-exist.md")

    # Preview (write=False) mutates nothing.
    planned_material, planned_status = agents_manuals_material(project)
    assert planned_status == "create"
    assert planned_material
    assert not (manuals_dir / MANUALS_MARKER).exists()
    assert not (manuals_dir / "task-breakdown" / "guide.md").exists()

    # Apply v1 sync.
    res_v1 = sync_agents_manuals(project, write=True)
    assert res_v1["status"] == "create"
    assert res_v1["files"]["task-breakdown/guide.md"] == "create"
    assert res_v1["files"]["research/guide.md"] == "preserved"
    assert res_v1["files"]["task-delivery/references/command-inputs.md"] == "preserved"
    assert preexisting.read_text(encoding="utf-8") == "user pre-existing research guide\n"
    assert broken_link.is_symlink()

    manifest_v1 = json.loads((manuals_dir / MANUALS_MARKER).read_text(encoding="utf-8"))
    assert "research/guide.md" not in manifest_v1["files"]
    assert "task-delivery/references/command-inputs.md" not in manifest_v1["files"]
    assert manifest_v1["files"]["task-breakdown/guide.md"] == _sha256("breakdown v1\n")

    # User edits one stale file; leaves task-breakdown/guide.md and legacy/old-unmodified.md untouched.
    (manuals_dir / "legacy" / "old-edited.md").write_text("user customized stale\n", encoding="utf-8")

    # Upgrade installed manuals to v2 (drops legacy/*, updates task-breakdown, adds setup-project).
    v2_share = _write_fake_delivery(
        tmp_path / "share-v2",
        {
            "task-breakdown/guide.md":                    "breakdown v2\n",
            "research/guide.md":                          "research v2\n",
            "setup-project/guide.md":                     "setup v2\n",
            "task-delivery/references/command-inputs.md": "inputs v2\n",
        },
    )
    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: v2_share)

    res_v2 = sync_agents_manuals(project, write=True)
    assert res_v2["status"] == "update"
    assert res_v2["files"]["task-breakdown/guide.md"] == "update"
    assert res_v2["files"]["setup-project/guide.md"] == "create"
    assert res_v2["files"]["research/guide.md"] == "preserved"
    assert res_v2["files"]["task-delivery/references/command-inputs.md"] == "preserved"

    assert (manuals_dir / "task-breakdown" / "guide.md").read_text(encoding="utf-8") == "breakdown v2\n"
    assert (manuals_dir / "setup-project" / "guide.md").read_text(encoding="utf-8") == "setup v2\n"
    assert preexisting.read_text(encoding="utf-8") == "user pre-existing research guide\n"
    assert broken_link.is_symlink()
    # Unmodified stale file removed; user-edited stale file preserved!
    assert not (manuals_dir / "legacy" / "old-unmodified.md").exists()
    assert (manuals_dir / "legacy" / "old-edited.md").read_text(encoding="utf-8") == "user customized stale\n"

    manifest_v2 = json.loads((manuals_dir / MANUALS_MARKER).read_text(encoding="utf-8"))
    assert "legacy/old-unmodified.md" not in manifest_v2["files"]
    assert manifest_v2["files"]["legacy/old-edited.md"] == _sha256("old edited v1\n")
    assert manifest_v2["files"]["task-breakdown/guide.md"] == _sha256("breakdown v2\n")


def test_refresh_managed_project_materials_opt_in_only_preserves_edits_and_tolerates_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``refresh_managed_project_materials`` never creates files without markers and silently tolerates OS errors."""
    v1_share = _write_fake_delivery(
        tmp_path / "share-v1",
        {
            "task-breakdown/guide.md": "breakdown v1\n",
            "research/guide.md":       "research v1\n",
        },
        skill_text="# Skill v1\n",
    )
    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: v1_share)
    monkeypatch.setattr(claude_host, "delivered_manuals_root", lambda: v1_share)

    # 1. Uninitialized repo without markers -> refresh creates NOTHING.
    uninitialized = tmp_path / "no-setup"
    uninitialized.mkdir()
    refresh_managed_project_materials(uninitialized)
    assert list(uninitialized.iterdir()) == []

    # 2. Opted-in project with .agents/manuals, .agents/skills/graphtraj, and .claude/skills/graphtraj.
    project = tmp_path / "opted-in"
    project.mkdir()
    sync_agents_manuals(project, write=True)

    agents_skill_dir = project / AGENTS_ENTRY_SKILL
    agents_skill_dir.mkdir(parents=True)
    (agents_skill_dir / "SKILL.md").write_text("# Skill v1\n", encoding="utf-8")
    (agents_skill_dir / ENTRY_MARKER).write_text(_sha256("# Skill v1\n") + "\n", encoding="utf-8")

    claude_skill_dir = project / claude_host.ENTRY_SKILL
    claude_skill_dir.mkdir(parents=True)
    (claude_skill_dir / "SKILL.md").write_text("# Skill v1\n", encoding="utf-8")
    (claude_skill_dir / ENTRY_MARKER).write_text(_sha256("# Skill v1\n") + "\n", encoding="utf-8")

    # User edits research/guide.md while leaving task-breakdown/guide.md unmodified.
    (project / AGENTS_MANUALS_DIR / "research" / "guide.md").write_text(
        "user custom research\n", encoding="utf-8"
    )

    # Upgrade to v2 and run refresh_managed_project_materials.
    v2_share = _write_fake_delivery(
        tmp_path / "share-v2",
        {
            "task-breakdown/guide.md": "breakdown v2\n",
            "research/guide.md":       "research v2\n",
            "setup-project/guide.md":  "setup v2\n",
        },
        skill_text="# Skill v2\n",
    )
    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: v2_share)
    monkeypatch.setattr(claude_host, "delivered_manuals_root", lambda: v2_share)

    refresh_managed_project_materials(project)

    # Unmodified manuals and both unmodified entry Skills refreshed to v2; user edits kept!
    assert (project / AGENTS_MANUALS_DIR / "task-breakdown" / "guide.md").read_text(encoding="utf-8") == "breakdown v2\n"
    assert (project / AGENTS_MANUALS_DIR / "setup-project" / "guide.md").read_text(encoding="utf-8") == "setup v2\n"
    assert (project / AGENTS_MANUALS_DIR / "research" / "guide.md").read_text(encoding="utf-8") == "user custom research\n"
    assert (agents_skill_dir / "SKILL.md").read_text(encoding="utf-8") == "# Skill v2\n"
    assert (claude_skill_dir / "SKILL.md").read_text(encoding="utf-8") == "# Skill v2\n"

    # Now user edits .claude/skills/graphtraj/SKILL.md and upgrades to v2b -> user edit preserved.
    (claude_skill_dir / "SKILL.md").write_text("# User edited Claude skill\n", encoding="utf-8")
    v2b_share = _write_fake_delivery(
        tmp_path / "share-v2b",
        {"task-breakdown/guide.md": "breakdown v2\n"},
        skill_text="# Skill v2b\n",
    )
    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: v2b_share)
    monkeypatch.setattr(claude_host, "delivered_manuals_root", lambda: v2b_share)
    refresh_managed_project_materials(project)
    assert (agents_skill_dir / "SKILL.md").read_text(encoding="utf-8") == "# Skill v2b\n"
    assert (claude_skill_dir / "SKILL.md").read_text(encoding="utf-8") == "# User edited Claude skill\n"

    # 3. Read-only / OSError is tolerated silently without raising.
    from graphtraj.workspace import host_setup

    def fail_write(_material: object) -> None:
        raise PermissionError("read-only filesystem")

    v3_share = _write_fake_delivery(
        tmp_path / "share-v3",
        {"task-breakdown/guide.md": "breakdown v3\n"},
        skill_text="# Skill v3\n",
    )
    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: v3_share)
    monkeypatch.setattr(claude_host, "delivered_manuals_root", lambda: v3_share)
    monkeypatch.setattr(host_setup, "write_adoption", fail_write)
    refresh_managed_project_materials(project)  # Must not raise.


# ---------------------------------------------------------------------------
# 4. Symmetric graphtraj uninstall cleanup
# ---------------------------------------------------------------------------

def test_uninstall_removes_unmodified_manuals_preserves_edits_and_ignores_unmanaged(
    tmp_path: Path, isolated_env: Path,
) -> None:
    """``uninstall`` symmetrically cleans managed manuals, preserves edited/untracked files, and ignores unmanaged dirs."""
    # Case A: Clean uninstall removes all 7 manuals, .graphtraj-managed, entry Skill, and prunes .agents/.
    repo_clean = _init_repo(tmp_path / "clean-uninstall")
    execute_project_setup(repo_clean, apply=True, create_dev=True)
    assert (repo_clean / AGENTS_MANUALS_DIR / MANUALS_MARKER).is_file()

    preview = uninstall(project=repo_clean, apply=False, home=isolated_env)
    assert preview["applied"] is False
    for rel in EXPECTED_MANUAL_PATHS:
        assert str((repo_clean / AGENTS_MANUALS_DIR / rel).resolve()) in preview["delete_paths"]
    assert str((repo_clean / AGENTS_MANUALS_DIR / MANUALS_MARKER).resolve()) in preview["delete_paths"]
    assert (repo_clean / AGENTS_MANUALS_DIR / "task-breakdown" / "guide.md").is_file()

    applied = uninstall(project=repo_clean, apply=True, home=isolated_env)
    assert applied["applied"] is True
    assert not (repo_clean / ".agents").exists()

    # Case B: User edits one manual + adds an untracked custom manual -> unmodified ones deleted, edits kept + reminder.
    repo_edited = _init_repo(tmp_path / "edited-uninstall")
    execute_project_setup(repo_edited, apply=True, create_dev=True)
    edited_manual = repo_edited / AGENTS_MANUALS_DIR / "research" / "guide.md"
    edited_manual.write_text("# My customized research guide\n", encoding="utf-8")
    untracked_note = repo_edited / AGENTS_MANUALS_DIR / "my-custom.md"
    untracked_note.write_text("# Custom note\n", encoding="utf-8")

    res_edited = uninstall(project=repo_edited, apply=True, home=isolated_env)
    assert res_edited["applied"] is True
    assert edited_manual.read_text(encoding="utf-8") == "# My customized research guide\n"
    assert untracked_note.read_text(encoding="utf-8") == "# Custom note\n"
    assert (repo_edited / AGENTS_MANUALS_DIR / MANUALS_MARKER).is_file()
    assert not (repo_edited / AGENTS_MANUALS_DIR / "task-breakdown").exists()
    assert not (repo_edited / AGENTS_MANUALS_DIR / "task-delivery").exists()
    assert not (repo_edited / ".agents" / "skills").exists()
    assert any(item["path"] == str(edited_manual.resolve()) for item in res_edited["reminders"])

    # Second uninstall is idempotent: deletes nothing more and keeps the reminder.
    res_again = uninstall(project=repo_edited, apply=True, home=isolated_env)
    assert res_again["delete_paths"] == []
    assert any(item["path"] == str(edited_manual.resolve()) for item in res_again["reminders"])

    # Case C: Unmanaged .agents/manuals/ (without .graphtraj-managed) is completely untouched.
    repo_unmanaged = _init_repo(tmp_path / "unmanaged-manuals")
    user_manual    = repo_unmanaged / AGENTS_MANUALS_DIR / "task-breakdown" / "guide.md"
    user_manual.parent.mkdir(parents=True)
    user_manual.write_text("# Hand-written manual\n", encoding="utf-8")

    res_unmanaged = uninstall(project=repo_unmanaged, apply=True, home=isolated_env)
    assert res_unmanaged["delete_paths"] == []
    assert user_manual.read_text(encoding="utf-8") == "# Hand-written manual\n"
