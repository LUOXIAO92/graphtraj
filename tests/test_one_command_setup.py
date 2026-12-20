"""Behavior tests for one-command project setup, backup config, and 5-host wiring."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tomllib

from click.testing import CliRunner
import pytest
import yaml

from graphtraj.configuration.project_configuration import (
    ProjectConfigurationError,
    default_configuration_content,
    load_project_configuration,
    render_configuration_content,
    update_configuration_backup,
)
from graphtraj.configuration.runtime_probe import probe_runtimes
from graphtraj.interfaces.cli.graphtraj import main as cli_main
from graphtraj.runtimes.dsh import main_entry as dsh_main_entry
from graphtraj.workspace.host_setup import detect_current_host
from graphtraj.workspace.project_initialization import (
    ProjectSetupError,
    execute_project_setup,
    parse_git_remote_repository,
    plan_project_setup,
)
from graphtraj.workspace.uninstall import uninstall


def _git(directory: Path, *arguments: str, env: dict[str, str] | None = None) -> str:
    """Run one Git command in ``directory`` and return stripped stdout."""
    result = subprocess.run(
        ["git", *arguments],
        cwd=directory,
        env=env,
        check=True,
        text=True,
        capture_output=True,
    )
    return result.stdout.strip()


def _init_repo(directory: Path, *, with_commit: bool = True, branch: str = "main") -> Path:
    """Create a local Git repository with local author identity configured."""
    directory.mkdir(parents=True, exist_ok=True)
    _git(directory, "init", "-b", branch)
    _git(directory, "config", "user.name", "Test User")
    _git(directory, "config", "user.email", "test@example.invalid")
    if with_commit:
        (directory / "README.md").write_text("# Demo\n", encoding="utf-8")
        _git(directory, "add", "README.md")
        _git(directory, "commit", "-m", "Initial commit")
    return directory


def _make_executable(path: Path) -> Path:
    """Create a tiny executable stub file at ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


@pytest.fixture
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate HOME and strip host detection env markers for deterministic setup tests."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    for key in list(os.environ):
        if key == "CLAUDECODE" or key.startswith((
            "ANTIGRAVITY_", "CLAUDE_CODE_", "CODEX_", "DSH_", "PI_",
        )):
            monkeypatch.delenv(key, raising=False)
    return home


# ---------------------------------------------------------------------------
# 1. Optional backup configuration in config.yml
# ---------------------------------------------------------------------------

def test_backup_configuration_parsing_defaults_and_validation(tmp_path: Path) -> None:
    """Optional backup section parses cleanly, defaults sensibly, and rejects bad values."""
    root = tmp_path / "proj"
    cfg  = root / ".graphtraj" / "config.yml"
    cfg.parent.mkdir(parents=True)

    # Without backup section: identical to historical defaults.
    cfg.write_text(default_configuration_content(root, root), encoding="utf-8")
    loaded = load_project_configuration(root)
    assert loaded.backup_repository is None
    assert loaded.backup_host == "github.com"
    assert loaded.backup_overview_issue is True

    # Default render_configuration_content matches default_configuration_content byte-for-byte.
    assert render_configuration_content(root, root) == default_configuration_content(root, root)

    # Explicit backup settings round-trip cleanly.
    rendered = render_configuration_content(
        root,
        root,
        backup_repository="example-org/example-repo",
        backup_host="git.example.invalid:8443",
        backup_overview_issue=False,
    )
    cfg.write_text(rendered, encoding="utf-8")
    loaded = load_project_configuration(root)
    assert loaded.backup_repository == "example-org/example-repo"
    assert loaded.backup_host == "git.example.invalid:8443"
    assert loaded.backup_overview_issue is False

    # Idempotent backup update preserves all other top-level config sections.
    rich_doc = {
        "version": 1,
        "paths": {
            "project_root":    ".",
            "docs":            ".graphtraj/docs",
            "agent_worktrees": ".graphtraj/.agent-worktrees",
            "state":           ".graphtraj/state",
        },
        "agent_runner":  {"max_concurrency": 6, "stop_instruction": "keep me"},
        "task_graph":    {"exempt_tasks": ["1"]},
        "main_finalize": {"quiet_seconds": 30},
        "codex":         {"model": "test-model"},
    }
    cfg.write_text(yaml.safe_dump(rich_doc, sort_keys=False), encoding="utf-8")
    assert update_configuration_backup(cfg, root, backup_repository="acme/demo") is True
    assert update_configuration_backup(cfg, root, backup_repository="acme/demo") is False

    merged = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    assert merged["task_graph"] == {"exempt_tasks": ["1"]}
    assert merged["main_finalize"] == {"quiet_seconds": 30}
    assert merged["codex"] == {"model": "test-model"}
    assert merged["agent_runner"]["stop_instruction"] == "keep me"
    assert merged["backup"] == {"repository": "acme/demo"}

    # Invalid backup variations are rejected.
    base = yaml.safe_load(default_configuration_content(root, root))
    for bad_backup in (
        "owner/repo",
        {"repository": "no-slash"},
        {"repository": "a/b/c"},
        {"host": "bad host!"},
        {"host": ""},
        {"overview_issue": "yes"},
        {"repository": "acme/demo", "extra_key": True},
    ):
        cfg.write_text(yaml.safe_dump({**base, "backup": bad_backup}), encoding="utf-8")
        with pytest.raises(ProjectConfigurationError):
            load_project_configuration(root)


# ---------------------------------------------------------------------------
# 2. Starter AGENTS.md template & roles.yml scaffolding
# ---------------------------------------------------------------------------

def test_starter_agents_md_creation_preservation_and_opt_out(
    tmp_path: Path, isolated_home: Path,
) -> None:
    """AGENTS.md template is created when absent, preserved when present, and skippable."""
    # Opt-out skips AGENTS.md creation.
    repo_skip = _init_repo(tmp_path / "skip")
    res_skip  = execute_project_setup(repo_skip, apply=True, create_dev=True, write_agents_md=False)
    assert res_skip["agents_md"]["status"] == "skipped"
    assert not (repo_skip / "AGENTS.md").exists()

    # Default creates editable starter template.
    repo_new = _init_repo(tmp_path / "new")
    preview  = execute_project_setup(repo_new, apply=False)
    assert any(
        item["disposition"] == "CREATE" and "Project Guidance Template" in item["description"]
        for item in preview["actions"]
    )
    assert not (repo_new / "AGENTS.md").exists()

    applied = execute_project_setup(repo_new, apply=True, create_dev=True)
    assert applied["agents_md"]["status"] == "created"
    agents_text = (repo_new / "AGENTS.md").read_text(encoding="utf-8")
    assert ".graphtraj/config.yml" in agents_text
    assert ".graphtraj/roles.yml" in agents_text
    assert ".graphtraj/docs" in agents_text
    assert "tasks" in agents_text and "subagents" in agents_text

    # Re-running never overwrites an existing file or symlink.
    custom = "# Custom guidance\nDo not touch.\n"
    (repo_new / "AGENTS.md").write_text(custom, encoding="utf-8")
    rerun_preview = execute_project_setup(repo_new, apply=False)
    assert any(
        item["disposition"] == "ALREADY CONFIGURED" and "Project Guidance Template" in item["description"]
        for item in rerun_preview["actions"]
    )
    rerun = execute_project_setup(repo_new, apply=True, create_dev=True)
    assert rerun["agents_md"]["status"] == "preserved"
    assert (repo_new / "AGENTS.md").read_text(encoding="utf-8") == custom

    # Symlinked AGENTS.md is also preserved untouched.
    repo_link = _init_repo(tmp_path / "linked")
    target = tmp_path / "shared-agents.md"
    target.write_text("# Shared symlinked guidance\n", encoding="utf-8")
    (repo_link / "AGENTS.md").symlink_to(target)
    res_link = execute_project_setup(repo_link, apply=True, create_dev=True)
    assert res_link["agents_md"]["status"] == "preserved"
    assert (repo_link / "AGENTS.md").is_symlink()
    assert target.read_text(encoding="utf-8") == "# Shared symlinked guidance\n"


def test_role_scaffolding_merging_conflicts_and_default_roles_fallback(
    tmp_path: Path, isolated_home: Path,
) -> None:
    """--role supports connection/inline syntax, groups, idempotent merges, and default-roles.yml."""
    repo = _init_repo(tmp_path / "roles-repo")

    result = execute_project_setup(
        repo,
        apply=True,
        create_dev=True,
        roles=(
            "reviewer=codex/primary/fast@read",
            "engineer=claude:model-a@write",
            "research.analyst=pi:model-b",
        ),
    )
    roles_doc = yaml.safe_load((repo / ".graphtraj" / "roles.yml").read_text(encoding="utf-8"))
    assert roles_doc == {
        "roles": {
            "reviewer": {"connection": "codex/primary/fast", "worktree_access": "read"},
            "engineer": {"runtime": "claude", "model": "model-a", "worktree_access": "write"},
            "research": {
                "analyst": {"runtime": "pi", "model": "model-b", "worktree_access": "write"},
            },
        },
        "role_tree": {
            "reviewer":         {},
            "engineer":         {},
            "research.analyst": {},
        },
    }
    assert result["doctor"]["roles_checked"] is True

    # Identical --role specs are idempotent.
    before = (repo / ".graphtraj" / "roles.yml").read_bytes()
    execute_project_setup(
        repo,
        apply=True,
        create_dev=True,
        roles=("engineer=claude:model-a@write",),
    )
    assert (repo / ".graphtraj" / "roles.yml").read_bytes() == before

    # Conflicting --role raises ProjectSetupError without modifying roles.yml.
    with pytest.raises(ProjectSetupError, match="different settings"):
        execute_project_setup(
            repo,
            apply=True,
            create_dev=True,
            roles=("engineer=codex:model-other",),
        )
    assert (repo / ".graphtraj" / "roles.yml").read_bytes() == before

    # Invalid role specs are rejected.
    for bad_spec in ("missing-equals", "BadName=codex:m", "worker=unknown:m", "worker=codex:m@admin"):
        with pytest.raises(ProjectSetupError):
            execute_project_setup(repo, apply=False, roles=(bad_spec,))

    # Global ~/.graphtraj/default-roles.yml fallback when no --role is supplied.
    default_file = isolated_home / ".graphtraj" / "default-roles.yml"
    default_file.parent.mkdir(parents=True)
    default_content = (
        "roles:\n"
        "  worker:\n"
        "    runtime: codex\n"
        "    model: starter-model\n"
        "role_tree:\n"
        "  worker: {}\n"
    )
    default_file.write_text(default_content, encoding="utf-8")

    repo_fallback = _init_repo(tmp_path / "fallback-repo")
    execute_project_setup(repo_fallback, apply=True, create_dev=True)
    assert (repo_fallback / ".graphtraj" / "roles.yml").read_text(encoding="utf-8") == default_content


# ---------------------------------------------------------------------------
# 3. Git bootstrap (--init-git), backup auto-detect, and main -> dev sync
# ---------------------------------------------------------------------------

def test_git_bootstrap_empty_dir_and_unborn_repo_and_identity_error(
    tmp_path: Path, isolated_home: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--init-git bootstraps empty or unborn dirs on main + dev, and fails cleanly without Git identity."""
    # Without --init-git, empty dir fails with actionable --init-git hint.
    empty = tmp_path / "empty-dir"
    empty.mkdir()
    with pytest.raises(ProjectSetupError, match="graphtraj setup --init-git --yes"):
        execute_project_setup(empty, apply=False)

    # Without Git user.name/user.email, --init-git fails cleanly before creating .git.
    no_id = tmp_path / "no-identity"
    no_id.mkdir()
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(isolated_home / "empty-gitconfig"))
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ProjectSetupError, match="user.name"):
        execute_project_setup(no_id, apply=True, create_dev=True, init_git=True)
    assert not (no_id / ".git").exists()

    # Configure global identity in isolated_home and test preview + apply on empty directory.
    (isolated_home / "empty-gitconfig").write_text(
        "[user]\n\tname = Setup Tester\n\temail = setup@example.invalid\n",
        encoding="utf-8",
    )
    preview = execute_project_setup(
        empty, apply=False, init_git=True, hosts=("dsh",), roles=("worker=codex:demo-model",),
    )
    assert preview["applied"] is False
    assert preview["proposed_base"] == "main"
    assert not (empty / ".git").exists()
    assert not (empty / ".graphtraj").exists()

    applied = execute_project_setup(
        empty,
        apply=True,
        create_dev=True,
        init_git=True,
        hosts=("dsh",),
        roles=("worker=codex:demo-model",),
    )
    assert applied["applied"] is True
    assert applied["git_initialized"] is True
    assert applied["integration_action"] == "created"
    assert applied["dev_sync"] == "already-up-to-date"
    assert applied["doctor"]["roles_checked"] is True
    assert applied["doctor"]["role_diagnostics"] == []
    assert _git(empty, "branch", "--show-current") == "main"
    assert _git(empty, "log", "-1", "--pretty=%s") == "Initialize GraphTraj project"
    assert _git(empty, "rev-parse", "main") == _git(empty, "rev-parse", "dev")
    assert (empty / "AGENTS.md").is_file()
    assert (empty / ".graphtraj" / "dsh-main.patch.yml").is_file()
    assert ".agents/skills/graphtraj/" in (empty / ".gitignore").read_text(encoding="utf-8")

    # Unborn repository on a non-main branch switches unborn HEAD to main and commits cleanly.
    unborn = _init_repo(tmp_path / "unborn", with_commit=False, branch="master")
    with pytest.raises(ProjectSetupError, match="graphtraj setup --init-git --yes"):
        execute_project_setup(unborn, apply=False)

    res_unborn = execute_project_setup(unborn, apply=True, create_dev=True, init_git=True)
    assert res_unborn["git_initialized"] is True
    assert _git(unborn, "branch", "--show-current") == "main"
    assert _git(unborn, "rev-parse", "main") == _git(unborn, "rev-parse", "dev")


def test_backup_remote_parsing_and_auto_detection(tmp_path: Path, isolated_home: Path) -> None:
    """--backup-repo auto parses SSH/HTTPS remotes and warns gracefully when unavailable."""
    assert parse_git_remote_repository("git@github.com:org/repo.git") == ("org/repo", "github.com")
    assert parse_git_remote_repository("https://github.com/org/repo.git") == ("org/repo", "github.com")
    assert parse_git_remote_repository("ssh://git@git.example.invalid:2222/org/repo.git") == (
        "org/repo",
        "git.example.invalid:2222",
    )
    assert parse_git_remote_repository("/local/path/repo.git") is None
    assert parse_git_remote_repository("../relative/repo") is None

    # No origin remote -> non-fatal warning, backup unset.
    no_remote = _init_repo(tmp_path / "no-remote")
    res_warn  = execute_project_setup(no_remote, apply=True, create_dev=True, backup_repo="auto")
    assert res_warn["backup"]["repository"] is None
    assert any("origin" in warning for warning in res_warn["warnings"])

    # Standard SSH remote on custom host -> auto-detected repository + host.
    with_remote = _init_repo(tmp_path / "with-remote")
    _git(with_remote, "remote", "add", "origin", "git@ghe.example.invalid:team/product.git")
    res_auto = execute_project_setup(with_remote, apply=True, create_dev=True, backup_repo="auto")
    assert res_auto["backup"] == {
        "repository":     "team/product",
        "host":           "ghe.example.invalid",
        "overview_issue": True,
    }
    cfg = load_project_configuration(with_remote)
    assert cfg.backup_repository == "team/product"
    assert cfg.backup_host == "ghe.example.invalid"


def test_dev_sync_fast_forward_disabled_diverged_and_dirty(
    tmp_path: Path, isolated_home: Path,
) -> None:
    """main -> dev fast-forward syncs clean ancestors and skips when disabled, diverged, or dirty."""
    repo = _init_repo(tmp_path / "sync-repo")
    execute_project_setup(repo, apply=True, create_dev=True)
    dev_wt = repo / ".graphtraj" / ".agent-worktrees" / "dev"

    # Commit on main -> dev is strictly behind.
    (repo / "notes.md").write_text("v1\n", encoding="utf-8")
    _git(repo, "add", "notes.md")
    _git(repo, "commit", "-m", "Advance main")
    assert _git(repo, "rev-parse", "dev") != _git(repo, "rev-parse", "HEAD")

    # --no-sync-dev leaves dev untouched.
    skipped = execute_project_setup(repo, apply=True, create_dev=True, sync_dev=False)
    assert skipped["dev_sync"] == "skipped"
    assert _git(repo, "rev-parse", "dev") != _git(repo, "rev-parse", "HEAD")

    # Dirty dev worktree skips safely.
    (dev_wt / "README.md").write_text("dirty\n", encoding="utf-8")
    dirty_res = execute_project_setup(repo, apply=True, create_dev=True, sync_dev=True)
    assert dirty_res["dev_sync"] == "skipped"
    assert "uncommitted" in dirty_res["dev_sync_reason"]
    _git(dev_wt, "checkout", "--", "README.md")

    # Clean dev worktree fast-forwards to match HEAD.
    ff_res = execute_project_setup(repo, apply=True, create_dev=True, sync_dev=True)
    assert ff_res["dev_sync"] == "fast-forwarded"
    assert _git(repo, "rev-parse", "dev") == _git(repo, "rev-parse", "HEAD")
    assert ff_res["doctor"]["warnings"] == []

    # Diverged dev skips safely.
    (dev_wt / "dev-only.txt").write_text("dev\n", encoding="utf-8")
    _git(dev_wt, "add", "dev-only.txt")
    _git(dev_wt, "commit", "-m", "Commit on dev")
    (repo / "main-only.txt").write_text("main\n", encoding="utf-8")
    _git(repo, "add", "main-only.txt")
    _git(repo, "commit", "-m", "Commit on main")
    div_res = execute_project_setup(repo, apply=True, create_dev=True, sync_dev=True)
    assert div_res["dev_sync"] == "skipped"
    assert "diverged" in div_res["dev_sync_reason"]


# ---------------------------------------------------------------------------
# 4. Five-host wiring, auto detection, .gitignore idempotency, and uninstall
# ---------------------------------------------------------------------------

def test_auto_host_detection_from_environment(tmp_path: Path, isolated_home: Path) -> None:
    """detect_current_host maps all five host env markers and returns None when absent."""
    assert detect_current_host({}) is None
    assert detect_current_host({"ANTIGRAVITY_SESSION": "1"}) == "antigravity"
    assert detect_current_host({"CLAUDECODE": "1"}) == "claude"
    assert detect_current_host({"CLAUDE_CODE_ENTRYPOINT": "cli"}) == "claude"
    assert detect_current_host({"CODEX_THREAD_ID": "abc"}) == "codex"
    assert detect_current_host({"DSH_SESSION_ID": "abc"}) == "dsh"
    assert detect_current_host({"PI_SESSION_ID": "abc"}) == "pi"

    # Plain terminal --host auto succeeds with informational notice (detected: None).
    repo = _init_repo(tmp_path / "auto-none")
    res  = execute_project_setup(repo, apply=True, create_dev=True, hosts=("auto",))
    assert res["host_results"]["auto"]["detected"] is None
    assert isinstance(res["host_results"]["auto"]["installed_runtimes"], list)


def test_five_host_wiring_gitignore_idempotency_and_uninstall(
    tmp_path: Path,
    isolated_home: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All five hosts wire cleanly, merge .gitignore idempotently, and uninstall symmetrically."""
    fake_bin = tmp_path / "fake-bin"
    _make_executable(fake_bin / "claude")
    _make_executable(fake_bin / "graphtraj-mcp")
    monkeypatch.setenv("PATH", os.pathsep.join((str(fake_bin), os.environ.get("PATH", ""))))

    repo = _init_repo(tmp_path / "all-hosts")
    # Pre-seed user .gitignore, .codex/config.toml, and .codex/hooks.json.
    (repo / ".gitignore").write_text("# User ignores\n*.log\n.mcp.json\n", encoding="utf-8")
    codex_dir = repo / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text(
        '# User Codex comment\nmodel = "user-model"\n\n[mcp_servers.other]\ncommand = "other-mcp"\n',
        encoding="utf-8",
    )
    (codex_dir / "hooks.json").write_text(
        json.dumps({
            "hooks": {
                "Stop": [{"hooks": [{"type": "command", "command": "echo user-stop"}]}],
            }
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    # Also seed user-global ~/.codex/config.toml which MUST NEVER be modified.
    user_codex_cfg = isolated_home / ".codex" / "config.toml"
    user_codex_cfg.parent.mkdir(parents=True)
    user_codex_text = '[mcp_servers.graphtraj]\ncommand = "graphtraj-mcp"\n'
    user_codex_cfg.write_text(user_codex_text, encoding="utf-8")

    # Apply all 5 hosts in one call (antigravity with --no-sidecar).
    result = execute_project_setup(
        repo,
        apply=True,
        create_dev=True,
        hosts=("claude", "antigravity", "codex", "dsh", "pi"),
        no_sidecar=True,
        dsh_finish_check=True,
    )

    # Claude files created.
    assert (repo / ".mcp.json").is_file()
    assert (repo / ".claude" / "settings.local.json").is_file()
    assert (repo / ".claude" / "skills" / "graphtraj" / "SKILL.md").is_file()
    assert (repo / ".graphtraj" / "claude-host" / "config.json").is_file()

    # Antigravity files created without Sidecar + .agents entry Skill copied.
    assert (repo / ".agents" / "plugins" / "graphtraj" / "plugin.json").is_file()
    assert (repo / ".agents" / "skills" / "graphtraj" / "SKILL.md").is_file()
    assert not (isolated_home / ".gemini" / "config" / "sidecars").exists()

    # Codex config.toml merged preserving comment & other table; hooks.json merged preserving user hook.
    toml_text = (codex_dir / "config.toml").read_text(encoding="utf-8")
    assert "# User Codex comment" in toml_text
    parsed_toml = tomllib.loads(toml_text)
    assert parsed_toml["model"] == "user-model"
    assert parsed_toml["mcp_servers"]["other"] == {"command": "other-mcp"}
    assert parsed_toml["mcp_servers"]["graphtraj"]["cwd"] == str(repo.resolve())

    parsed_hooks = json.loads((codex_dir / "hooks.json").read_text(encoding="utf-8"))
    for event_name in ("SessionStart", "Stop", "SessionEnd"):
        assert event_name in parsed_hooks["hooks"]
    stop_cmds = [
        item["command"]
        for entry in parsed_hooks["hooks"]["Stop"]
        for item in entry.get("hooks", [])
    ]
    assert "echo user-stop" in stop_cmds
    assert any("graphtraj.runtimes.codex.stop_hook" in cmd for cmd in stop_cmds)

    # DSH patch written with finishCheck: true.
    dsh_patch = yaml.safe_load((repo / ".graphtraj" / "dsh-main.patch.yml").read_text(encoding="utf-8"))
    assert dsh_patch[0]["insert"][0]["config"]["finishCheck"] is True

    # Pi launch command includes extension.mjs and --graphtraj-finish-check.
    pi_cmd = result["host_results"]["pi"]["launch_command"]
    assert "extension.mjs" in pi_cmd and "--graphtraj-finish-check" in pi_cmd

    # Probe sees Codex, Claude, Antigravity, DSH integrated cleanly!
    probed = probe_runtimes(repo)
    assert probed["runtimes"]["codex"]["project_integration"]["integrated"] is True
    assert probed["runtimes"]["codex"]["project_integration"]["has_stop_hook"] is True
    assert "graphtraj setup" in probed["runtimes"]["codex"]["setup_guide"]["note"]

    # Root .gitignore has all rules with no duplicates and user lines preserved.
    gitignore_lines = (repo / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert gitignore_lines[:3] == ["# User ignores", "*.log", ".mcp.json"]
    assert gitignore_lines.count(".mcp.json") == 1
    assert gitignore_lines.count(".agents/skills/graphtraj/") == 1
    assert ".codex/config.toml" in gitignore_lines
    assert ".codex/hooks.json" in gitignore_lines
    assert ".agents/plugins/graphtraj/" in gitignore_lines

    # Re-running is completely idempotent (zero duplicate hooks, TOML tables, or gitignore lines).
    gitignore_before = (repo / ".gitignore").read_bytes()
    toml_before      = (codex_dir / "config.toml").read_bytes()
    hooks_before     = (codex_dir / "hooks.json").read_bytes()
    rerun = execute_project_setup(
        repo,
        apply=True,
        create_dev=True,
        hosts=("claude", "antigravity", "codex", "dsh", "pi"),
        no_sidecar=True,
        dsh_finish_check=True,
    )
    assert rerun["gitignore_added"] == []
    assert (repo / ".gitignore").read_bytes() == gitignore_before
    assert (codex_dir / "config.toml").read_bytes() == toml_before
    assert (codex_dir / "hooks.json").read_bytes() == hooks_before

    # Uninstall cleans .agents/skills/graphtraj/ and strips GraphTraj from project .codex/*
    # while keeping user tables/hooks and NEVER touching ~/.codex/*.
    uninstalled = uninstall(project=repo, apply=True, home=isolated_home)
    assert uninstalled["applied"] is True
    assert not (repo / ".agents").exists()
    remaining_toml = tomllib.loads((codex_dir / "config.toml").read_text(encoding="utf-8"))
    assert remaining_toml == {"model": "user-model", "mcp_servers": {"other": {"command": "other-mcp"}}}
    remaining_hooks = json.loads((codex_dir / "hooks.json").read_text(encoding="utf-8"))
    assert remaining_hooks == {
        "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo user-stop"}]}]}
    }
    assert user_codex_cfg.read_text(encoding="utf-8") == user_codex_text
    assert any(item["path"] == str(user_codex_cfg) for item in uninstalled["reminders"])


def test_uninstall_deletes_empty_project_codex_files(tmp_path: Path, isolated_home: Path) -> None:
    """When project .codex/config.toml and hooks.json hold only GraphTraj entries, uninstall deletes them."""
    repo = _init_repo(tmp_path / "codex-only")
    execute_project_setup(repo, apply=True, create_dev=True, hosts=("codex",))
    assert (repo / ".codex" / "config.toml").is_file()
    assert (repo / ".codex" / "hooks.json").is_file()

    uninstall(project=repo, apply=True, home=isolated_home)
    assert not (repo / ".codex").exists()
    assert not (repo / ".agents").exists()


def test_dsh_main_entry_finish_check_cli_flag(tmp_path: Path) -> None:
    """dsh.main_entry defaults finish_check=False on module CLI and honors --finish-check."""
    default_patch = dsh_main_entry.main_patch(Path(sys.executable))
    assert "finishCheck" not in default_patch[0]["insert"][0]["config"]

    enabled_patch = dsh_main_entry.main_patch(Path(sys.executable), finish_check=True)
    assert enabled_patch[0]["insert"][0]["config"]["finishCheck"] is True

    target = tmp_path / "dsh-patch.yml"
    proc = subprocess.run(
        [sys.executable, "-m", "graphtraj.runtimes.dsh.main_entry", "patch", "--finish-check", "--write", str(target)],
        check=True,
        text=True,
        capture_output=True,
    )
    assert proc.stdout.strip() == str(target)
    doc = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert doc[0]["insert"][0]["config"]["finishCheck"] is True


# ---------------------------------------------------------------------------
# 5. CLI one-command non-interactive vs interactive flow
# ---------------------------------------------------------------------------

def test_cli_one_command_setup_and_interactive_confirmation(
    tmp_path: Path, isolated_home: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """graphtraj setup supports --project --yes --init-git --host --role --backup-repo and keeps interactive prompt."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    gitconfig = isolated_home / "gitconfig"
    gitconfig.write_text("[user]\n\tname = CLI Tester\n\temail = cli@example.invalid\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))

    runner = CliRunner()

    # Non-interactive one-command setup targeting --project outside cwd.
    target = tmp_path / "cli-empty"
    target.mkdir()
    monkeypatch.chdir(tmp_path)
    res = runner.invoke(cli_main, [
        "setup",
        "--project", str(target),
        "--yes",
        "--init-git",
        "--host", "pi",
        "--host", "dsh",
        "--no-dsh-finish-check",
        "--role", "builder=codex:model-z@write",
        "--backup-repo", "example-org/cli-proj",
    ])
    assert res.exit_code == 0, res.output
    assert "Created Integration Worktree on dev." in res.output
    assert "Pi launch command:" in res.output
    assert "DSH launch command:" in res.output
    assert "Doctor: roles OK" in res.output
    assert "GraphTraj project setup complete." in res.output

    cfg = load_project_configuration(target)
    assert cfg.backup_repository == "example-org/cli-proj"
    dsh_doc = yaml.safe_load((target / ".graphtraj" / "dsh-main.patch.yml").read_text(encoding="utf-8"))
    assert "finishCheck" not in dsh_doc[0]["insert"][0]["config"]

    # Interactive mode without --yes aborts cleanly when user declines dev creation.
    repo_interactive = _init_repo(tmp_path / "interactive")
    monkeypatch.chdir(repo_interactive)
    aborted = runner.invoke(cli_main, ["setup"], input="n\n")
    assert aborted.exit_code != 0
    assert "Create dev from" in aborted.output
    assert not (repo_interactive / ".graphtraj" / "config.yml").exists()

    # Backward compatibility of plan_project_setup(root, source).
    plan = plan_project_setup(repo_interactive, repo_interactive)
    assert plan.proposed_base is not None
