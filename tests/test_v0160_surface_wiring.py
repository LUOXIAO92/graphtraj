"""Behavior tests for v0.16.0 MCP and CLI surface wiring (setup, register, backup)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from click.testing import CliRunner

from graphtraj.configuration.project_configuration import load_project_configuration
from graphtraj.interfaces import gateway
from graphtraj.interfaces.cli import graphtraj
from test_github_backup import _FAKE_GH, _issues
from test_task_graph import _artifacts, _configure, _write


def _execute(feature: str, arguments: dict[str, Any]) -> Any:
    """Execute one public operation through the shared gateway."""
    return gateway.handle_request({
        "action":    "execute",
        "feature":   feature,
        "arguments": arguments,
    })


def _task_def(
    task_id: str,
    task_name: str,
    *,
    parent_id: str | None = None,
    dependencies: list[str] | None = None,
    body: str = "Deliver this task.\n",
) -> dict[str, Any]:
    """Build one schema-v2 Task definition."""
    deps = list(dependencies or [])
    return {
        "schema_version":       2,
        "task_id":              task_id,
        "task_name":            task_name,
        "source":               f"local:{task_id}",
        "title":                f"Task {task_id}",
        "body":                 body,
        "dependencies":         deps,
        "dependency_artifacts": _artifacts(deps),
        "parent_id":            parent_id,
        "disposition":          "active",
        "replaced_by":          [],
        "retirement_reason":    None,
    }


def _install_fake_gh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Install the fake ``gh`` executable on PATH with empty initial Issues."""
    import sys

    executable = tmp_path / "bin" / "gh"
    executable.parent.mkdir(exist_ok=True)
    executable.write_text(
        f"#!{sys.executable}\n{_FAKE_GH}", encoding="utf-8"
    )
    executable.chmod(0o755)
    state_path = tmp_path / "remote.json"
    state_path.write_text(
        json.dumps({"issues": [], "mode": "online", "requests": []}),
        encoding="utf-8",
    )
    monkeypatch.setenv("FAKE_GH_STATE", str(state_path))
    monkeypatch.setenv("PATH", f"{executable.parent}:/usr/bin:/bin")
    return state_path


def test_mcp_project_setup_delegates_one_command_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MCP project_setup supports init_git, hosts, roles, backup_repo, AGENTS.md and sync_dev."""
    home = tmp_path / "home"
    home.mkdir()
    gitconfig = home / "gitconfig"
    gitconfig.write_text(
        "[user]\n\tname = Setup Tester\n\temail = setup@example.invalid\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))

    project = tmp_path / "empty-project"
    project.mkdir()
    monkeypatch.chdir(project)

    preview = _execute("project_setup", {
        "init_git":         True,
        "hosts":            ["dsh", "pi"],
        "dsh_finish_check": False,
        "roles":            ["researcher=codex:model-a@read"],
        "backup_repo":      "example-org/sample-repo",
        "backup_host":      "github.example.invalid",
        "write_agents_md":  True,
        "apply":            False,
    })
    assert not preview.failed, preview.document
    assert preview.document["applied"] is False
    assert preview.document["proposed_base"] == "main"
    assert not (project / ".git").exists()

    applied = _execute("project_setup", {
        "init_git":         True,
        "hosts":            ["dsh", "pi"],
        "dsh_finish_check": False,
        "roles":            ["researcher=codex:model-a@read"],
        "backup_repo":      "example-org/sample-repo",
        "backup_host":      "github.example.invalid",
        "write_agents_md":  True,
        "sync_dev":         True,
        "apply":            True,
        "create_dev":       True,
    })
    assert not applied.failed, applied.document
    doc = applied.document
    assert doc["applied"] is True
    assert doc["git_initialized"] is True
    assert doc["agents_md"]["status"] == "created"
    assert doc["backup"] == {
        "repository":     "example-org/sample-repo",
        "host":           "github.example.invalid",
        "overview_issue": True,
    }
    assert "dsh" in doc["host_results"]
    assert "pi" in doc["host_results"]
    assert doc["doctor"]["roles_checked"] is True
    assert doc["doctor"]["role_diagnostics"] == []

    cfg = load_project_configuration(project)
    assert cfg.backup_repository == "example-org/sample-repo"
    assert cfg.backup_host == "github.example.invalid"
    dsh_patch = yaml.safe_load(
        (project / ".graphtraj" / "dsh-main.patch.yml").read_text(encoding="utf-8")
    )
    assert "finishCheck" not in dsh_patch[0]["insert"][0]["config"]
    assert (project / "AGENTS.md").is_file()


def test_mcp_and_cli_task_register_single_and_batch_atomic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """task_register accepts both single Tasks and atomic batches via MCP and CLI."""
    mcp_root = tmp_path / "mcp-proj"
    mcp_root.mkdir()
    _configure(mcp_root)
    monkeypatch.chdir(mcp_root)

    # Batch validation rejects duplicate task_id via register_input_errors.
    dup = _execute("task_register", {
        "tasks": [
            _task_def("1", "summary-one"),
            _task_def("1", "duplicate-id"),
        ],
    })
    assert dup.failed
    assert "duplicate task_id 1" in json.dumps(dup.document)

    # Valid atomic batch: Summary 1 + two children 2 and 3.
    batch = _execute("task_register", {
        "tasks": [
            _task_def("1", "stage-summary"),
            _task_def("2", "child-a", parent_id="1"),
            _task_def("3", "child-b", parent_id="1", dependencies=["2"]),
        ],
    })
    assert not batch.failed, batch.document
    assert [row["task_id"] for row in batch.document["tasks"]] == ["1", "2", "3"]
    assert all(row["has_execution_budget"] is False for row in batch.document["tasks"])

    # CLI batch register emits YAML with all registered tasks; single task emits directory.
    cli_root = tmp_path / "cli-proj"
    cli_root.mkdir()
    _configure(cli_root)
    monkeypatch.chdir(cli_root)
    runner = CliRunner()

    batch_file = _write(cli_root / "batch.yml", {
        "tasks": [
            _task_def("10", "cli-summary"),
            _task_def("11", "cli-child", parent_id="10"),
        ],
    })
    batch_res = runner.invoke(
        graphtraj.main, ["task", "register", "--task-file", str(batch_file)]
    )
    assert batch_res.exit_code == 0, batch_res.output
    parsed_batch = yaml.safe_load(batch_res.stdout)
    assert [row["task_id"] for row in parsed_batch["tasks"]] == ["10", "11"]

    single_file = _write(
        cli_root / "single.yml",
        _task_def("12", "cli-single", parent_id="10", dependencies=["11"]),
    )
    single_res = runner.invoke(
        graphtraj.main, ["task", "register", "--task-file", str(single_file)]
    )
    assert single_res.exit_code == 0, single_res.output
    assert single_res.stdout.strip().endswith("12-cli-single")


def test_mcp_and_cli_task_backup_default_repo_batch_cascade_and_conflicts(
    temporary_git_repository: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """task_backup supports default config repo, zero-arg batch sync, single cascade and conflict checks."""
    remote = _install_fake_gh(tmp_path, monkeypatch)
    project = temporary_git_repository
    config = project / ".graphtraj" / "config.yml"
    config.parent.mkdir(exist_ok=True)
    config.write_text(yaml.safe_dump({
        "version": 1,
        "paths": {
            "project_root":    ".",
            "docs":            "docs",
            "agent_worktrees": ".graphtraj/worktrees",
            "state":           ".graphtraj/state",
        },
        "agent_runner": {"dispatch_depth": 1, "max_concurrency": 2},
        "backup": {
            "repository":     "owner/repo",
            "host":           "github.com",
            "overview_issue": True,
        },
    }, sort_keys=False), encoding="utf-8")
    monkeypatch.chdir(project)

    reg = _execute("task_register", {
        "tasks": [
            _task_def("1", "summary-root"),
            _task_def("2", "leaf-a", parent_id="1"),
            _task_def("3", "leaf-b", parent_id="1", dependencies=["2"]),
        ],
    })
    assert not reg.failed, reg.document

    # Conflicting argument combinations are rejected cleanly before calling gh.
    for bad_args, snippet in (
        ({"task_id": "2", "all": True}, "all=true"),
        ({"task_id": "2", "task_ids": ["2"]}, "task_ids"),
        ({"all": True, "task_ids": ["2"]}, "task_ids"),
        ({"confirm_remote": "abc123"}, "single task_id"),
    ):
        rejected = _execute("task_backup", bad_args)
        assert rejected.failed
        assert snippet in json.dumps(rejected.document)

    # Zero-arg MCP batch backup uses backup.repository and creates all Issues + Overview.
    batch = _execute("task_backup", {})
    assert not batch.failed, batch.document
    assert batch.document["outcome"] == "completed"
    assert batch.document["repository"] == "owner/repo"
    assert batch.document["summary"]["created"] == 3
    assert batch.document["overview"]["outcome"] == "created"
    assert any(
        issue["title"] == "[GraphTraj] Project Task Graph Overview"
        for issue in _issues(remote).values()
    )

    # CLI zero-arg backup with --no-overview skips overview refresh and stays unchanged.
    runner = CliRunner()
    cli_batch = runner.invoke(
        graphtraj.main, ["task", "backup", "--all", "--no-overview"]
    )
    assert cli_batch.exit_code == 0, cli_batch.output
    cli_doc = yaml.safe_load(cli_batch.stdout)
    assert cli_doc["outcome"] == "completed"
    assert cli_doc["summary"]["unchanged"] == 3
    assert cli_doc["overview"] is None

    # CLI single-task backup without --repository uses config.yml backup.repository.
    cli_single = runner.invoke(
        graphtraj.main, ["task", "backup", "--task-id", "2", "--no-overview"]
    )
    assert cli_single.exit_code == 0, cli_single.output
    single_doc = yaml.safe_load(cli_single.stdout)
    assert single_doc["outcome"] == "unchanged"
    assert "overview" not in single_doc
