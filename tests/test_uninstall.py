"""Behavior tests for ``graphtraj uninstall`` through the public CLI."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from click.testing import CliRunner
import pytest
import yaml

from graftling import worker_connection
from graftling.antigravity import sidecar_id, sidecar_material
from graftling.claude import claim_channel, write_adoption
from graphtraj.execution.runner_heartbeat import hold_ownership
from graphtraj.interfaces.cli.graphtraj import main
from graphtraj.runtimes.antigravity.host import configuration_material as antigravity_material
from graphtraj.runtimes.claude.host import adoption_material as claude_material
from graphtraj.workspace.project_files import ignore_worktree_documents


def _snapshot(root: Path) -> dict[str, bytes | None]:
    """Capture every path under ``root`` with each regular file's exact bytes."""
    if not root.exists():
        return {}
    result: dict[str, bytes | None] = {}
    for path in sorted(root.rglob("*")):
        rel = str(path.relative_to(root))
        if path.is_symlink():
            result[rel] = os.readlink(path).encode("utf-8")
        elif path.is_file():
            result[rel] = path.read_bytes()
        else:
            result[rel] = None
    return result


def _write_json(path: Path, data: object) -> None:
    """Create parent directories and write JSON to ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _init_git_repo(directory: Path) -> None:
    """Initialize a minimal Git repository with one commit."""
    directory.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME":     "Tester",
        "GIT_AUTHOR_EMAIL":    "tester@example.com",
        "GIT_COMMITTER_NAME":  "Tester",
        "GIT_COMMITTER_EMAIL": "tester@example.com",
    }
    subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True, env=env)
    (directory / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(directory), "add", "README.md"], check=True, env=env)
    subprocess.run(["git", "-C", str(directory), "commit", "-q", "-m", "init"], check=True, env=env)


def _usage_cache_files(home: Path, project_id: str) -> list[Path]:
    """Create all three desktop usage-history cache files for ``project_id``."""
    digest  = hashlib.sha256(project_id.encode("utf-8")).hexdigest()
    history = home / ".graphtraj" / "usage-history"
    history.mkdir(parents=True, exist_ok=True)
    files   = [
        history / f"{digest}.json",
        history / f"{digest}.jsonl",
        history / f"{digest}.jsonl.interrupted",
    ]
    for path in files:
        path.write_text("{}\n", encoding="utf-8")
    return files


def _invoke(
    *args: str,
    home: Path,
    gemini: Path | None = None,
    cwd: Path | None = None,
) -> tuple[int, str, str]:
    """Invoke ``graphtraj uninstall`` via Click's CliRunner."""
    runner   = CliRunner()
    cli_args = ["uninstall", "--home", str(home)]
    if gemini is not None:
        cli_args += ["--gemini-config-dir", str(gemini)]
    cli_args += list(args)

    previous = Path.cwd()
    try:
        if cwd is not None:
            os.chdir(cwd)
        result = runner.invoke(main, cli_args)
    finally:
        os.chdir(previous)
    return result.exit_code, result.stdout, result.stderr


def _setup_populated_project(
    project: Path,
    home: Path,
    gemini: Path,
    *,
    project_id: str = "proj-1",
    other_project: Path | None = None,
    other_id: str = "proj-2",
    with_git_exclude: bool = True,
) -> dict[str, object]:
    """Populate a project and user directories with GraphTraj and user-owned files."""
    if with_git_exclude:
        _init_git_repo(project)
    else:
        project.mkdir(parents=True, exist_ok=True)

    # GraphTraj project state directory — MUST NEVER be touched by uninstall.
    gt_dir = project / ".graphtraj"
    (gt_dir / "state" / "tasks").mkdir(parents=True, exist_ok=True)
    (gt_dir / "config.yml").write_text("version: 1\n", encoding="utf-8")
    (gt_dir / "state" / "worldline.jsonl").write_text('{"event": "init"}\n', encoding="utf-8")

    # Pre-existing user settings in Antigravity config.json and another Sidecar.
    _write_json(gemini / "config.json", {
        "theme":    "dark",
        "sidecars": {"user-sidecar": {"enabled": True}},
    })
    _write_json(gemini / "sidecars" / "user-sidecar" / "sidecar.json", {"command": "user-tool"})

    # Write Antigravity workspace plugin + managed Sidecar via the real writer.
    write_adoption(antigravity_material(project, gemini_config_dir=gemini, sidecar=True))

    # Write Claude host integration via the real writer, preserving user settings alongside.
    _write_json(project / ".mcp.json", {
        "topKeep":    True,
        "mcpServers": {
            "other-mcp": {"command": "other", "args": ["serve"]},
            "agents":    {"command": "/old/py", "args": ["-m", "graphtraj.runtimes.claude.host", "serve"]},
        },
    })
    _write_json(project / ".claude" / "settings.local.json", {
        "env":         {"USER_KEEP": "1"},
        "permissions": {"allow": ["Bash(ls)"]},
        "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo pre"}]}],
            "Stop":       [{"hooks": [{"type": "command", "command": "echo user-stop"}]}],
        },
    })
    write_adoption(claude_material(project, Path("/usr/local/bin/claude")))

    # Git document exclude (with a pre-existing originalExcludesFile).
    if with_git_exclude:
        (project / "CONTEXT.md").symlink_to(gt_dir / "config.yml")
        orig_ignore = project.parent / "user-git-ignore"
        orig_ignore.write_text("*.tmp\n", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(project), "config", "--local", "core.excludesFile", str(orig_ignore)],
            check=True,
        )
        ignore_worktree_documents(project, ["CONTEXT.md"])

    # Legacy Codex worktree_guard.py.
    guard = project / ".codex" / "hooks" / "worktree_guard.py"
    guard.parent.mkdir(parents=True, exist_ok=True)
    guard.write_text("# obsolete guard\n", encoding="utf-8")

    # Desktop projects.json + usage-history + connections.yml under ~/.graphtraj/.
    projects_entries = [{"id": project_id, "root": str(project.resolve())}]
    other_cache: list[Path] = []
    if other_project is not None:
        other_project.mkdir(parents=True, exist_ok=True)
        projects_entries.append({"id": other_id, "root": str(other_project.resolve())})
        other_cache = _usage_cache_files(home, other_id)
        write_adoption(sidecar_material(
            gemini,
            sidecar_id("graphtraj", other_project.resolve()),
            [sys.executable, "-m", "graphtraj.runtimes.antigravity.host", "sidecar", "--project", str(other_project.resolve())],
        ))

    _write_json(home / ".graphtraj" / "projects.json", {
        "projects":       projects_entries,
        "selected":       project_id,
        "importedLegacy": ["/legacy/path"],
    })
    (home / ".graphtraj" / "connections.yml").write_text("version: 1\n", encoding="utf-8")
    project_cache = _usage_cache_files(home, project_id)

    return {
        "sidecar_id":    sidecar_id("graphtraj", project.resolve()),
        "project_cache": project_cache,
        "other_cache":   other_cache,
    }


def test_modes_are_mutually_exclusive(tmp_path: Path) -> None:
    """Passing more than one mode flag fails without writing anything."""
    home = tmp_path / "home"
    for bad_args in (
        ("--project", str(tmp_path), "--orphans"),
        ("--project", str(tmp_path), "--global"),
        ("--orphans", "--global"),
    ):
        code, _, _ = _invoke(*bad_args, home=home)
        assert code != 0


def test_preview_writes_nothing_across_all_modes(tmp_path: Path) -> None:
    """Running without --yes returns structured YAML with applied: false and zero filesystem writes."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "proj"
    other   = tmp_path / "other"
    _setup_populated_project(project, home, gemini, other_project=other)

    # Also add an orphan project so --orphans has work to preview.
    gone = tmp_path / "gone"
    gone_id = sidecar_id("graphtraj", gone)
    write_adoption(sidecar_material(
        gemini,
        gone_id,
        [sys.executable, "-m", "graphtraj.runtimes.antigravity.host", "sidecar", "--project", str(gone)],
    ))

    before = _snapshot(tmp_path)

    for args, expected_mode in (
        ((), "project"),
        (("--project", str(project)), "project"),
        (("--orphans",), "orphans"),
        (("--global",), "global"),
    ):
        code, stdout, stderr = _invoke(*args, home=home, gemini=gemini, cwd=project)
        assert code == 0, stderr
        doc = yaml.safe_load(stdout)
        assert doc["mode"] == expected_mode
        assert doc["applied"] is False
        assert doc["blocked"] is False
        assert doc["delete_paths"] or doc["config_updates"]
        assert _snapshot(tmp_path) == before


def test_project_yes_cleans_existing_project_preserves_user_config_and_is_idempotent(tmp_path: Path) -> None:
    """--project --yes removes GraphTraj items, keeps user keys & .graphtraj/, and is idempotent."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "proj"
    other   = tmp_path / "other"
    info    = _setup_populated_project(project, home, gemini, other_project=other)

    gt_before    = _snapshot(project / ".graphtraj")
    other_sid    = sidecar_id("graphtraj", other.resolve())
    target_sid   = info["sidecar_id"]
    other_caches = info["other_cache"]

    code, stdout, stderr = _invoke("--project", str(project), "--yes", home=home, gemini=gemini)
    assert code == 0, stderr
    doc = yaml.safe_load(stdout)
    assert doc["mode"] == "project"
    assert doc["applied"] is True
    assert doc["blocked"] is False

    # 1. Antigravity Sidecar & config.json: target removed, user settings and other Sidecars kept.
    assert not (gemini / "sidecars" / str(target_sid)).exists()
    assert (gemini / "sidecars" / "user-sidecar" / "sidecar.json").is_file()
    assert (gemini / "sidecars" / other_sid / "sidecar.json").is_file()
    gem_cfg = json.loads((gemini / "config.json").read_text(encoding="utf-8"))
    assert gem_cfg == {
        "theme":    "dark",
        "sidecars": {
            "user-sidecar": {"enabled": True},
            other_sid:      {"enabled": True},
        },
    }

    # 2. Desktop projects.json & usage-history: target removed, selected updated, other kept.
    proj_cfg = json.loads((home / ".graphtraj" / "projects.json").read_text(encoding="utf-8"))
    assert proj_cfg == {
        "projects":       [{"id": "proj-2", "root": str(other.resolve())}],
        "selected":       "proj-2",
        "importedLegacy": ["/legacy/path"],
    }
    for cache in info["project_cache"]:
        assert not cache.exists()
    for cache in other_caches:
        assert cache.is_file()
    assert (home / ".graphtraj" / "connections.yml").is_file()

    # 3. Project-local Antigravity plugin & empty parents removed.
    assert not (project / ".agents").exists()

    # 4. Project-local Claude plugin removed; settings.local.json and .mcp.json stripped, user keys kept.
    assert not (project / ".claude" / "skills").exists()
    settings = json.loads((project / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
    assert settings == {
        "env":         {"USER_KEEP": "1"},
        "permissions": {"allow": ["Bash(ls)"]},
        "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo pre"}]}],
            "Stop":       [{"hooks": [{"type": "command", "command": "echo user-stop"}]}],
        },
    }
    mcp = json.loads((project / ".mcp.json").read_text(encoding="utf-8"))
    assert mcp == {
        "topKeep":    True,
        "mcpServers": {"other-mcp": {"command": "other", "args": ["serve"]}},
    }

    # 5. Git document exclude removed and core.excludesFile restored to original.
    git_dir = Path(subprocess.check_output(
        ["git", "-C", str(project), "rev-parse", "--absolute-git-dir"], text=True,
    ).strip())
    assert not (git_dir / "graphtraj-document-exclude").exists()
    restored = subprocess.check_output(
        ["git", "-C", str(project), "config", "--worktree", "--get", "core.excludesFile"], text=True,
    ).strip()
    assert restored == str(project.parent / "user-git-ignore")
    orig_check = subprocess.run(
        ["git", "-C", str(project), "config", "--worktree", "--get", "graphtraj.originalExcludesFile"],
        capture_output=True, text=True,
    )
    assert orig_check.returncode == 1

    # 6. Legacy Codex worktree_guard.py removed.
    assert not (project / ".codex" / "hooks" / "worktree_guard.py").exists()

    # 7. <project>/.graphtraj/ is completely untouched.
    assert _snapshot(project / ".graphtraj") == gt_before

    # 8. Second --yes run is idempotent.
    code2, stdout2, stderr2 = _invoke("--project", str(project), "--yes", home=home, gemini=gemini)
    assert code2 == 0, stderr2
    doc2 = yaml.safe_load(stdout2)
    assert doc2["applied"] is True
    assert doc2["delete_paths"] == []
    assert doc2["config_updates"] == []


def test_project_yes_deletes_empty_mcp_and_settings_and_keeps_unrelated_agents(tmp_path: Path) -> None:
    """When only GraphTraj keys exist, .mcp.json and settings.local.json (and empty .claude) are deleted."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "solo"
    project.mkdir()

    # Write pure GraphTraj Claude config (no extra user keys), plus an extra finalize-named hook.
    write_adoption(claude_material(project, Path("/usr/local/bin/claude")))
    settings_path = project / ".claude" / "settings.local.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    settings["hooks"]["Stop"].append(
        {"hooks": [{"type": "command", "command": "/py -m graphtraj.runtimes.claude.finalize"}]}
    )
    _write_json(settings_path, settings)

    # Also test git exclude with NO originalExcludesFile (should unset core.excludesFile).
    _init_git_repo(project)
    git_dir = Path(subprocess.check_output(
        ["git", "-C", str(project), "rev-parse", "--absolute-git-dir"], text=True,
    ).strip())
    exclude = git_dir / "graphtraj-document-exclude"
    exclude.write_text("# GraphTraj generated document links\n/docs\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(project), "config", "extensions.worktreeConfig", "true"], check=True)
    subprocess.run(["git", "-C", str(project), "config", "--worktree", "core.excludesFile", str(exclude)], check=True)

    code, stdout, stderr = _invoke("--project", str(project), "--yes", home=home, gemini=gemini)
    assert code == 0, stderr
    assert not (project / ".mcp.json").exists()
    assert not (project / ".claude").exists()
    assert not exclude.exists()
    unset_check = subprocess.run(
        ["git", "-C", str(project), "config", "--worktree", "--get", "core.excludesFile"],
        capture_output=True, text=True,
    )
    assert unset_check.returncode == 1

    # Unrelated mcpServers.agents (not pointing at graphtraj.runtimes.claude.host) is preserved.
    _write_json(project / ".mcp.json", {
        "mcpServers": {
            "agents": {"command": "npx", "args": ["some-other-agents-server"]},
        },
    })
    code2, stdout2, stderr2 = _invoke("--project", str(project), "--yes", home=home, gemini=gemini)
    assert code2 == 0, stderr2
    assert json.loads((project / ".mcp.json").read_text(encoding="utf-8")) == {
        "mcpServers": {"agents": {"command": "npx", "args": ["some-other-agents-server"]}},
    }


def test_project_yes_cleans_deleted_project_residue(tmp_path: Path) -> None:
    """--project <deleted-dir> --yes removes Sidecar, projects.json entry, and usage caches."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "deleted-proj"
    info    = _setup_populated_project(project, home, gemini, with_git_exclude=False)

    # Delete the project directory from disk before uninstalling.
    shutil.rmtree(project)
    assert not project.exists()

    code, stdout, stderr = _invoke("--project", str(project), "--yes", home=home, gemini=gemini)
    assert code == 0, stderr
    doc = yaml.safe_load(stdout)
    assert doc["applied"] is True
    assert not project.exists()
    assert not (gemini / "sidecars" / str(info["sidecar_id"])).exists()
    gem_cfg = json.loads((gemini / "config.json").read_text(encoding="utf-8"))
    assert str(info["sidecar_id"]) not in gem_cfg["sidecars"]
    assert "user-sidecar" in gem_cfg["sidecars"]

    proj_cfg = json.loads((home / ".graphtraj" / "projects.json").read_text(encoding="utf-8"))
    assert proj_cfg["projects"] == []
    assert proj_cfg["selected"] is None
    for cache in info["project_cache"]:
        assert not cache.exists()

    # Second run is idempotent.
    code2, stdout2, stderr2 = _invoke("--project", str(project), "--yes", home=home, gemini=gemini)
    assert code2 == 0, stderr2
    doc2 = yaml.safe_load(stdout2)
    assert doc2["delete_paths"] == []
    assert doc2["config_updates"] == []


def test_orphans_yes_cleans_only_missing_projects_and_ignores_live_hosts(tmp_path: Path) -> None:
    """--orphans cleans missing projects' Sidecars, dangling keys, index entries, and caches only."""
    home  = tmp_path / "home"
    gemini = home / ".gemini" / "config"
    alive = tmp_path / "alive"
    gone  = tmp_path / "gone"

    alive.mkdir()
    gone.mkdir()
    alive_sid = sidecar_id("graphtraj", alive.resolve())
    gone_sid  = sidecar_id("graphtraj", gone.resolve())

    _write_json(gemini / "config.json", {
        "theme":    "light",
        "sidecars": {
            "user-sidecar":              {"enabled": True},
            "graphtraj-0000000000000000": {"enabled": True},  # dangling key with no sidecar.json
        },
    })
    write_adoption(sidecar_material(
        gemini, alive_sid,
        [sys.executable, "-m", "graphtraj.runtimes.antigravity.host", "sidecar", "--project", str(alive.resolve())],
    ))
    write_adoption(sidecar_material(
        gemini, gone_sid,
        [sys.executable, "-m", "graphtraj.runtimes.antigravity.host", "sidecar", "--project", str(gone.resolve())],
    ))

    _write_json(home / ".graphtraj" / "projects.json", {
        "projects": [
            {"id": "gone-id",  "root": str(gone.resolve())},
            {"id": "alive-id", "root": str(alive.resolve())},
        ],
        "selected": "gone-id",
    })
    gone_caches  = _usage_cache_files(home, "gone-id")
    alive_caches = _usage_cache_files(home, "alive-id")

    shutil.rmtree(gone)

    # Start a live host channel on the surviving project — --orphans must NOT be blocked by it!
    channel_dir  = alive / ".graphtraj" / "antigravity-host" / "live"
    channel_file = channel_dir / "channel.json"
    channel_dir.mkdir(parents=True)
    with worker_connection(channel_dir, lambda req: req) as address:
        claim_channel(channel_file, {"host": "antigravity", "parent": os.getpid(), "address": address})

        code, stdout, stderr = _invoke("--orphans", "--yes", home=home, gemini=gemini)
        assert code == 0, stderr
        doc = yaml.safe_load(stdout)
        assert doc["mode"] == "orphans"
        assert doc["applied"] is True
        assert doc["blocked"] is False

    # Gone Sidecar and dangling key removed; alive Sidecar and user Sidecar preserved.
    assert not (gemini / "sidecars" / gone_sid).exists()
    assert (gemini / "sidecars" / alive_sid / "sidecar.json").is_file()
    gem_cfg = json.loads((gemini / "config.json").read_text(encoding="utf-8"))
    assert gem_cfg == {
        "theme":    "light",
        "sidecars": {"user-sidecar": {"enabled": True}, alive_sid: {"enabled": True}},
    }

    # Gone project entry and caches removed; alive project entry and caches preserved.
    proj_cfg = json.loads((home / ".graphtraj" / "projects.json").read_text(encoding="utf-8"))
    assert proj_cfg == {
        "projects": [{"id": "alive-id", "root": str(alive.resolve())}],
        "selected": "alive-id",
    }
    for cache in gone_caches:
        assert not cache.exists()
    for cache in alive_caches:
        assert cache.is_file()

    # Idempotent on second run.
    code2, stdout2, stderr2 = _invoke("--orphans", "--yes", home=home, gemini=gemini)
    assert code2 == 0, stderr2
    doc2 = yaml.safe_load(stdout2)
    assert doc2["delete_paths"] == []
    assert doc2["config_updates"] == []


def test_global_yes_cleans_all_graphtraj_user_data_and_leaves_projects_untouched(tmp_path: Path) -> None:
    """--global --yes strips all graphtraj-* Sidecars, removes ~/.graphtraj/, and leaves projects intact."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "proj"
    other   = tmp_path / "other"
    _setup_populated_project(project, home, gemini, other_project=other)

    # Third-party CLI data that must NEVER be touched.
    third_party_files = [
        home / ".claude" / "credentials.json",
        home / ".gemini" / "antigravity-cli" / "history.jsonl",
        home / ".codex" / "auth.json",
        home / ".pi" / "agent" / "sessions.json",
        home / ".dsh" / "state.json",
    ]
    for path in third_party_files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("keep-me\n", encoding="utf-8")

    project_before = _snapshot(project)
    other_before   = _snapshot(other)

    code, stdout, stderr = _invoke("--global", "--yes", home=home, gemini=gemini)
    assert code == 0, stderr
    doc = yaml.safe_load(stdout)
    assert doc["mode"] == "global"
    assert doc["applied"] is True

    # ~/.graphtraj/ is completely gone; all graphtraj-* Sidecars removed; other Sidecars kept.
    assert not (home / ".graphtraj").exists()
    assert not any(p.name.startswith("graphtraj-") for p in (gemini / "sidecars").iterdir())
    assert (gemini / "sidecars" / "user-sidecar" / "sidecar.json").is_file()
    assert json.loads((gemini / "config.json").read_text(encoding="utf-8")) == {
        "theme":    "dark",
        "sidecars": {"user-sidecar": {"enabled": True}},
    }

    # Project directories and third-party CLI directories are untouched.
    assert _snapshot(project) == project_before
    assert _snapshot(other) == other_before
    for path in third_party_files:
        assert path.read_text(encoding="utf-8") == "keep-me\n"

    # Idempotent on second run.
    code2, stdout2, stderr2 = _invoke("--global", "--yes", home=home, gemini=gemini)
    assert code2 == 0, stderr2
    doc2 = yaml.safe_load(stdout2)
    assert doc2["delete_paths"] == []
    assert doc2["config_updates"] == []


def test_user_maintained_files_are_reminders_only_never_modified(tmp_path: Path) -> None:
    """User-level ~/.codex and ~/.claude config files stay reminders-only while project .codex entries are cleaned."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "proj"
    project.mkdir()

    user_files = {
        home / ".codex" / "config.toml":    f'[mcp_servers.graphtraj]\ncommand = "graphtraj-mcp"\ncwd = "{project}"\n',
        home / ".codex" / "hooks.json":     '{"Stop": [{"command": "python -m graphtraj.runtimes.codex.stop_hook"}]}\n',
        home / ".claude" / "settings.json": '{"hooks": {"Stop": [{"command": "graphtraj stop_hook"}]}}\n',
    }
    for path, content in user_files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    # Project-local .codex files hold GraphTraj entries alongside user entries.
    proj_toml = project / ".codex" / "config.toml"
    proj_toml.parent.mkdir(parents=True, exist_ok=True)
    proj_toml.write_text(
        'model = "keep"\n\n[mcp_servers.graphtraj]\ncommand = "graphtraj-mcp"\n',
        encoding="utf-8",
    )
    proj_hooks = project / ".codex" / "hooks.json"
    proj_hooks.write_text(
        json.dumps({
            "hooks": {
                "Stop": [{"hooks": [
                    {"type": "command", "command": "echo keep-user"},
                    {"type": "command", "command": "python -m graphtraj.runtimes.codex.stop_hook"},
                ]}],
            },
        }),
        encoding="utf-8",
    )

    # --project --yes reports the 3 user-level files as reminders and modifies none of them,
    # while stripping GraphTraj entries from project-local .codex/config.toml and hooks.json.
    code, stdout, stderr = _invoke("--project", str(project), "--yes", home=home, gemini=gemini)
    assert code == 0, stderr
    doc = yaml.safe_load(stdout)
    reminded_paths = {item["path"] for item in doc["reminders"]}
    expected_user_reminders = {
        str(home / ".codex" / "config.toml"),
        str(home / ".codex" / "hooks.json"),
        str(home / ".claude" / "settings.json"),
    }
    assert reminded_paths == expected_user_reminders
    for path, content in user_files.items():
        assert path.read_text(encoding="utf-8") == content
    assert "[mcp_servers.graphtraj]" not in proj_toml.read_text(encoding="utf-8")
    assert 'model = "keep"' in proj_toml.read_text(encoding="utf-8")
    assert json.loads(proj_hooks.read_text(encoding="utf-8")) == {
        "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo keep-user"}]}]},
    }

    # --global --yes reports the 3 global user files and modifies none of them.
    code2, stdout2, stderr2 = _invoke("--global", "--yes", home=home, gemini=gemini)
    assert code2 == 0, stderr2
    doc2 = yaml.safe_load(stdout2)
    assert {item["path"] for item in doc2["reminders"]} == expected_user_reminders
    for path, content in user_files.items():
        assert path.read_text(encoding="utf-8") == content


@pytest.mark.parametrize("live_kind", ["antigravity", "claude", "runner"])
def test_live_host_or_runner_blocks_project_and_global_yes(tmp_path: Path, live_kind: str) -> None:
    """Preview flags active hosts/Runners; --yes refuses before writing anything."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "live-proj"
    _setup_populated_project(project, home, gemini, with_git_exclude=False)

    def check_blocked() -> None:
        """Verify preview flags active processes and --yes refuses with zero writes."""
        before = _snapshot(tmp_path)

        # Preview succeeds and reports blocked: true.
        code_p, out_p, err_p = _invoke("--project", str(project), home=home, gemini=gemini)
        assert code_p == 0, err_p
        doc_p = yaml.safe_load(out_p)
        assert doc_p["applied"] is False
        assert doc_p["blocked"] is True
        assert doc_p["live_processes"]
        assert _snapshot(tmp_path) == before

        # --project --yes refuses and mutates nothing.
        code_y, _, _ = _invoke("--project", str(project), "--yes", home=home, gemini=gemini)
        assert code_y != 0
        assert _snapshot(tmp_path) == before

        # --global --yes also refuses because the project is indexed in projects.json.
        code_g, _, _ = _invoke("--global", "--yes", home=home, gemini=gemini)
        assert code_g != 0
        assert _snapshot(tmp_path) == before

    if live_kind in ("antigravity", "claude"):
        sub          = "antigravity-host" if live_kind == "antigravity" else "claude-host"
        channel_dir  = project / ".graphtraj" / sub / "live"
        channel_file = channel_dir / "channel.json"
        channel_dir.mkdir(parents=True, exist_ok=True)
        with worker_connection(channel_dir, lambda req: req) as address:
            claim_channel(channel_file, {"host": live_kind, "parent": os.getpid(), "address": address})
            check_blocked()
    else:
        session_dir = project / ".graphtraj" / "runner" / "sessions" / "task-1@e1"
        session_dir.mkdir(parents=True, exist_ok=True)
        lock_stream = hold_ownership(session_dir, os.getpid())
        try:
            check_blocked()
        finally:
            lock_stream.close()

    # Once the live channel / lock is released, --project --yes succeeds cleanly.
    code_ok, out_ok, err_ok = _invoke("--project", str(project), "--yes", home=home, gemini=gemini)
    assert code_ok == 0, err_ok
    assert yaml.safe_load(out_ok)["applied"] is True


@pytest.mark.parametrize("bad_content", ["{not valid json", "[1, 2, 3]", '"just a string"'])
@pytest.mark.parametrize("target_kind", ["gemini_config", "projects_json", "mcp_json", "settings_local"])
def test_malformed_json_is_refused_with_path_and_nothing_is_written(
    tmp_path: Path,
    target_kind: str,
    bad_content: str,
) -> None:
    """Any corrupt target JSON file fails naming its path and leaves every file untouched."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "proj"
    _setup_populated_project(project, home, gemini, with_git_exclude=False)

    targets = {
        "gemini_config":  gemini / "config.json",
        "projects_json":  home / ".graphtraj" / "projects.json",
        "mcp_json":       project / ".mcp.json",
        "settings_local": project / ".claude" / "settings.local.json",
    }
    bad_file = targets[target_kind]
    bad_file.write_text(bad_content, encoding="utf-8")

    before = _snapshot(tmp_path)
    code, _, stderr = _invoke("--project", str(project), "--yes", home=home, gemini=gemini)
    assert code != 0
    assert str(bad_file) in stderr
    assert bad_file.read_text(encoding="utf-8") == bad_content
    assert _snapshot(tmp_path) == before


def test_subprocess_cli_honors_home_env(tmp_path: Path) -> None:
    """Public ``graphtraj uninstall`` subprocess honors a scratch ``HOME`` environment variable."""
    home    = tmp_path / "env-home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "env-proj"
    _setup_populated_project(project, home, gemini, with_git_exclude=False)

    cli = Path(sys.executable).with_name("graphtraj")
    env = {**os.environ, "HOME": str(home)}

    preview = subprocess.run(
        [str(cli), "uninstall", "--project", str(project)],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert preview.returncode == 0, preview.stderr
    assert yaml.safe_load(preview.stdout)["applied"] is False

    applied = subprocess.run(
        [str(cli), "uninstall", "--project", str(project), "--yes"],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert applied.returncode == 0, applied.stderr
    assert yaml.safe_load(applied.stdout)["applied"] is True
    assert not (project / ".agents").exists()
    assert not (gemini / "sidecars" / sidecar_id("graphtraj", project.resolve())).exists()
    assert (project / ".graphtraj" / "config.yml").is_file()


def test_symlink_project_stale_channel_and_sibling_files_preserved(tmp_path: Path) -> None:
    """Symlinked project paths match; stale channels do not block; non-empty sibling dirs stay."""
    home      = tmp_path / "home"
    gemini    = home / ".gemini" / "config"
    real_proj = tmp_path / "real-proj"
    link_proj = tmp_path / "link-proj"
    _setup_populated_project(real_proj, home, gemini, with_git_exclude=False)
    link_proj.symlink_to(real_proj, target_is_directory=True)

    # Sibling user files in .agents/, .claude/skills/, and .codex/hooks/ must survive.
    user_skill   = real_proj / ".agents" / "skills" / "mine" / "SKILL.md"
    claude_skill = real_proj / ".claude" / "skills" / "mine" / "SKILL.md"
    codex_hook   = real_proj / ".codex" / "hooks" / "my_hook.py"
    for path in (user_skill, claude_skill, codex_hook):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("keep\n", encoding="utf-8")

    # Shared Stop matcher block holding both a user hook and a GraphTraj hook.
    settings_path = real_proj / ".claude" / "settings.local.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    settings["hooks"]["Stop"] = [{
        "hooks": [
            {"type": "command", "command": "echo keep-shared"},
            {"type": "command", "command": "/py -m graphtraj.runtimes.claude.stop_hook"},
        ],
    }]
    _write_json(settings_path, settings)

    # Stale channel file pointing to a dead control directory must not block --yes.
    stale_channel = real_proj / ".graphtraj" / "antigravity-host" / "live" / "channel.json"
    _write_json(stale_channel, {
        "host":    "antigravity",
        "parent":  999999,
        "address": str(tmp_path / "nonexistent-control-dir"),
    })

    code, stdout, stderr = _invoke("--project", str(link_proj), "--yes", home=home, gemini=gemini)
    assert code == 0, stderr
    doc = yaml.safe_load(stdout)
    assert doc["applied"] is True
    assert doc["blocked"] is False

    # GraphTraj plugin removed; empty .agents/plugins pruned; sibling .agents/skills kept.
    assert not (real_proj / ".agents" / "plugins").exists()
    assert user_skill.read_text(encoding="utf-8") == "keep\n"
    assert not (real_proj / ".claude" / "skills" / "graphtraj-claude-host").exists()
    assert claude_skill.read_text(encoding="utf-8") == "keep\n"
    assert not (real_proj / ".codex" / "hooks" / "worktree_guard.py").exists()
    assert codex_hook.read_text(encoding="utf-8") == "keep\n"

    # Shared Stop matcher keeps only the user hook.
    updated_settings = json.loads(settings_path.read_text(encoding="utf-8"))
    assert updated_settings["hooks"]["Stop"] == [{"hooks": [{"type": "command", "command": "echo keep-shared"}]}]


@pytest.mark.parametrize("mode_flag", ["--orphans", "--global"])
@pytest.mark.parametrize("bad_target", ["gemini_config", "projects_json"])
def test_malformed_json_refused_in_orphans_and_global_modes(
    tmp_path: Path,
    mode_flag: str,
    bad_target: str,
) -> None:
    """Corrupt config.json or projects.json blocks --orphans and --global before any write."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "proj"
    _setup_populated_project(project, home, gemini, with_git_exclude=False)

    bad_file = gemini / "config.json" if bad_target == "gemini_config" else home / ".graphtraj" / "projects.json"
    bad_file.write_text("{corrupt", encoding="utf-8")
    before = _snapshot(tmp_path)

    code, _, stderr = _invoke(mode_flag, "--yes", home=home, gemini=gemini)
    assert code != 0
    assert str(bad_file) in stderr
    assert _snapshot(tmp_path) == before


def test_malformed_json_refused_in_preview_without_writes(tmp_path: Path) -> None:
    """Preview (no --yes) also refuses a malformed target JSON file, naming its path with zero writes."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "proj"
    _setup_populated_project(project, home, gemini, with_git_exclude=False)

    bad_file = project / ".mcp.json"
    bad_file.write_text("{corrupt", encoding="utf-8")
    before = _snapshot(tmp_path)

    code, _, stderr = _invoke("--project", str(project), home=home, gemini=gemini)
    assert code != 0
    assert str(bad_file) in stderr
    assert _snapshot(tmp_path) == before


def test_deleted_project_preview_writes_nothing(tmp_path: Path) -> None:
    """Preview for an already-deleted --project path lists planned removals and writes nothing."""
    home    = tmp_path / "home"
    gemini  = home / ".gemini" / "config"
    project = tmp_path / "deleted-preview"
    _setup_populated_project(project, home, gemini, with_git_exclude=False)
    shutil.rmtree(project)

    before = _snapshot(tmp_path)
    code, stdout, stderr = _invoke("--project", str(project), home=home, gemini=gemini)
    assert code == 0, stderr
    doc = yaml.safe_load(stdout)
    assert doc["mode"] == "project"
    assert doc["applied"] is False
    assert doc["delete_paths"] or doc["config_updates"]
    assert _snapshot(tmp_path) == before
