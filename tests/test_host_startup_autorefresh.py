"""Main MCP host startup auto-refresh for managed manuals and entry Skills."""

from __future__ import annotations

import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import sys

import pytest

from graphtraj.configuration.project_configuration import default_configuration_content
from graphtraj.interfaces import mcp
from graphtraj.runtimes.antigravity import host as ag_host
from graphtraj.runtimes.claude import host as claude_host
from graphtraj.workspace.host_setup import (
    AGENTS_ENTRY_SKILL,
    AGENTS_MANUALS_DIR,
    ENTRY_MARKER,
    MANUALS_MARKER,
    sync_agents_manuals,
)


ROOT = Path(__file__).resolve().parents[1]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _init_minimal_project(project: Path) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    cfg_dir = project / ".graphtraj"
    cfg_dir.mkdir(exist_ok=True)
    (cfg_dir / "config.yml").write_text(
        default_configuration_content(project, project), encoding="utf-8",
    )
    (cfg_dir / "roles.yml").write_text("roles: {}\nrole_tree: {}\n", encoding="utf-8")
    return project


def _seed_stale_and_edited_materials(project: Path, *, include_claude_skill: bool = False) -> dict[str, Path]:
    """Create stale managed copies (matching markers) plus one user-edited manual."""
    sync_agents_manuals(project, write=True)

    stale_manual = project / AGENTS_MANUALS_DIR / "task-breakdown" / "guide.md"
    edited_manual = project / AGENTS_MANUALS_DIR / "research" / "guide.md"
    stale_text = "# Stale managed task-breakdown guide\n"
    edited_text = "# User custom research guide\n"

    stale_manual.write_text(stale_text, encoding="utf-8")
    edited_manual.write_text(edited_text, encoding="utf-8")

    marker_path = project / AGENTS_MANUALS_DIR / MANUALS_MARKER
    manifest = json.loads(marker_path.read_text(encoding="utf-8"))
    # Stale file hash matches manifest -> eligible for auto-refresh.
    # Edited file hash differs from manifest -> preserved untouched.
    manifest["files"]["task-breakdown/guide.md"] = _sha256(stale_text)
    marker_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    stale_skill_text = "# Stale managed entry skill\n"
    agents_skill_dir = project / AGENTS_ENTRY_SKILL
    agents_skill_dir.mkdir(parents=True, exist_ok=True)
    agents_skill = agents_skill_dir / "SKILL.md"
    agents_skill.write_text(stale_skill_text, encoding="utf-8")
    (agents_skill_dir / ENTRY_MARKER).write_text(_sha256(stale_skill_text) + "\n", encoding="utf-8")

    paths = {
        "stale_manual":  stale_manual,
        "edited_manual": edited_manual,
        "agents_skill":  agents_skill,
    }
    if include_claude_skill:
        claude_skill_dir = project / claude_host.ENTRY_SKILL
        claude_skill_dir.mkdir(parents=True, exist_ok=True)
        claude_skill = claude_skill_dir / "SKILL.md"
        claude_skill.write_text(stale_skill_text, encoding="utf-8")
        (claude_skill_dir / ENTRY_MARKER).write_text(_sha256(stale_skill_text) + "\n", encoding="utf-8")
        paths["claude_skill"] = claude_skill

    return paths


def test_mcp_serve_refreshes_managed_materials_and_preserves_user_edits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Main mcp.serve refreshes unmodified managed manuals & entry Skill, preserving user edits."""
    project = _init_minimal_project(tmp_path / "project")
    paths = _seed_stale_and_edited_materials(project)

    monkeypatch.delenv("GRAPHTRAJ_CLI_CONNECTION", raising=False)
    monkeypatch.chdir(project)
    mcp.serve(StringIO(""), StringIO())

    assert paths["stale_manual"].read_bytes() == (ROOT / "manuals/task-breakdown/guide.md").read_bytes()
    assert paths["edited_manual"].read_text(encoding="utf-8") == "# User custom research guide\n"
    assert paths["agents_skill"].read_bytes() == (ROOT / "skills/graphtraj/SKILL.md").read_bytes()


def test_mcp_serve_never_creates_materials_without_markers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An uninitialized project without .graphtraj-managed never gets .agents/ files on startup."""
    project = _init_minimal_project(tmp_path / "unmanaged")

    monkeypatch.delenv("GRAPHTRAJ_CLI_CONNECTION", raising=False)
    monkeypatch.chdir(project)
    mcp.serve(StringIO(""), StringIO())

    assert not (project / ".agents").exists()
    assert not (project / ".claude").exists()


def test_mcp_serve_child_connection_never_refreshes_project_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A child worker with GRAPHTRAJ_CLI_CONNECTION set skips project-root auto-refresh."""
    project = _init_minimal_project(tmp_path / "child-project")
    paths = _seed_stale_and_edited_materials(project)

    monkeypatch.setenv("GRAPHTRAJ_CLI_CONNECTION", str(tmp_path / "dummy.sock"))
    monkeypatch.chdir(project)
    mcp.serve(StringIO(""), StringIO())

    assert paths["stale_manual"].read_text(encoding="utf-8") == "# Stale managed task-breakdown guide\n"
    assert paths["agents_skill"].read_text(encoding="utf-8") == "# Stale managed entry skill\n"


def test_claude_host_startup_refreshes_managed_materials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Claude Main host startup refreshes managed manuals and .claude/.agents entry Skills."""
    project = _init_minimal_project(tmp_path / "claude-project")
    paths = _seed_stale_and_edited_materials(project, include_claude_skill=True)

    config_file = project / ".graphtraj" / "claude-host" / "config.json"
    config_file.parent.mkdir(parents=True, exist_ok=True)
    channel_file = config_file.parent / "live" / "channel.json"
    config_file.write_text(
        json.dumps({
            "root":         str(project.resolve()),
            "cwd":          str(project.resolve()),
            "claude":       sys.executable,
            "channel_file": str(channel_file.resolve()),
        }),
        encoding="utf-8",
    )

    monkeypatch.delenv("GRAPHTRAJ_CLI_CONNECTION", raising=False)
    monkeypatch.delenv("GRAFTLING_CONNECTION", raising=False)
    monkeypatch.delenv("GRAFTLING_MEMBER_RUN", raising=False)
    monkeypatch.chdir(project)
    monkeypatch.setattr(sys, "argv", ["claude-host", "serve", "--config", str(config_file)])
    monkeypatch.setattr(claude_host, "claude_parent", lambda allowed, hint="": (os.getppid(), Path(sys.executable)))
    monkeypatch.setattr(claude_host, "isolate_stdio", lambda log: (StringIO(""), StringIO()))
    monkeypatch.setattr(claude_host, "serve", lambda *args, **kwargs: None)
    monkeypatch.setattr(claude_host, "stop_owned", lambda control: [])

    claude_host.main()

    assert paths["stale_manual"].read_bytes() == (ROOT / "manuals/task-breakdown/guide.md").read_bytes()
    assert paths["edited_manual"].read_text(encoding="utf-8") == "# User custom research guide\n"
    assert paths["agents_skill"].read_bytes() == (ROOT / "skills/graphtraj/SKILL.md").read_bytes()
    assert paths["claude_skill"].read_bytes() == (ROOT / "skills/graphtraj/SKILL.md").read_bytes()


def test_antigravity_host_serve_refreshes_managed_materials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Antigravity Main host serve() refreshes managed manuals and entry Skill, preserving user edits."""
    project = _init_minimal_project(tmp_path / "ag-project")
    paths = _seed_stale_and_edited_materials(project)

    config_file = project / ".graphtraj" / "antigravity-host" / "config.json"
    config_file.parent.mkdir(parents=True, exist_ok=True)
    channel_file = config_file.parent / "live" / "channel.json"
    config_file.write_text(
        json.dumps({
            "root":         str(project.resolve()),
            "cwd":          str(project.resolve()),
            "channel_file": str(channel_file.resolve()),
        }),
        encoding="utf-8",
    )

    monkeypatch.delenv("GRAPHTRAJ_CLI_CONNECTION", raising=False)
    monkeypatch.delenv("GRAFTLING_CONNECTION", raising=False)
    monkeypatch.delenv("GRAFTLING_MEMBER_RUN", raising=False)
    monkeypatch.chdir(project)
    monkeypatch.setattr(ag_host, "isolate_stdio", lambda log: (StringIO(""), StringIO()))
    monkeypatch.setattr(ag_host, "serve_mcp", lambda *args, **kwargs: None)
    monkeypatch.setattr(ag_host, "start_handshake", lambda *args, **kwargs: None)
    monkeypatch.setattr(ag_host, "notice_push", lambda *args, **kwargs: (lambda: None))
    monkeypatch.setattr(ag_host, "stop_owned", lambda control: [])

    ag_host.serve(config_file)

    assert paths["stale_manual"].read_bytes() == (ROOT / "manuals/task-breakdown/guide.md").read_bytes()
    assert paths["edited_manual"].read_text(encoding="utf-8") == "# User custom research guide\n"
    assert paths["agents_skill"].read_bytes() == (ROOT / "skills/graphtraj/SKILL.md").read_bytes()
