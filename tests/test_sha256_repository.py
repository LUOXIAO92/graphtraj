"""SHA-256 Git repositories through the commit OID primitive and full delivery."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import run_process
from graphtraj.execution.runner_status import runtime_caller
from graphtraj.interfaces import tools
from graphtraj.workspace.git_repository import (
    SourceRepository,
    is_full_commit_oid,
    repository_object_format,
)
from runner_fixtures import configure_harness, wait_for_task_status
from test_result_submission import result_project
from test_task_graph import _change_status, _register, _task


def git_repository(path: Path, object_format: str) -> str:
    """Create one committed repository in ``object_format``; return its HEAD."""
    path.mkdir(parents=True, exist_ok=True)
    for arguments in (
        ("init", "--initial-branch=main", "--object-format=" + object_format),
        ("config", "user.name", "Harness Test"),
        ("config", "user.email", "harness-test@example.invalid"),
    ):
        run_process(["git", *arguments], cwd=path).check_returncode()
    (path / "result.md").write_text("A versioned result\n")
    run_process(["git", "add", "result.md"], cwd=path).check_returncode()
    run_process(["git", "commit", "-m", "Result"], cwd=path).check_returncode()
    return run_process(["git", "rev-parse", "HEAD"], cwd=path).stdout.strip()


def test_commit_oid_primitive_follows_the_repository_object_format(tmp_path: Path) -> None:
    """Exact lengths bind to a format; detached records accept any supported one."""
    sha1 = git_repository(tmp_path / "sha1", "sha1")
    sha256 = git_repository(tmp_path / "sha256", "sha256")
    assert (len(sha1), len(sha256)) == (40, 64)
    assert repository_object_format(tmp_path / "sha1") == "sha1"
    assert repository_object_format(tmp_path / "sha256") == "sha256"
    assert SourceRepository(primary_worktree=tmp_path / "sha256").object_format == "sha256"
    assert is_full_commit_oid(sha1) and is_full_commit_oid(sha256)
    assert is_full_commit_oid(sha1, object_format="sha1")
    assert is_full_commit_oid(sha256, object_format="sha256")
    assert not is_full_commit_oid(sha256, object_format="sha1")
    assert not is_full_commit_oid(sha1, object_format="sha256")
    for invalid in (None, 40, sha1[:12], sha256[:63], sha256.upper(), "g" * 64, sha256 + "0"):
        assert not is_full_commit_oid(invalid)


@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
def test_result_commit_must_match_the_worktree_object_format(tmp_path: Path, object_format: str) -> None:
    """Each repository refuses the other format's length, abbreviations and non-OIDs."""
    runner, _team, _commit = result_project(tmp_path)
    worktree = tmp_path / "worktrees/research"
    shutil.rmtree(worktree)
    commit = git_repository(worktree, object_format)
    other = "0" * (40 if object_format == "sha256" else 64)
    arguments = {"result_refs": ["result.md"], "completion": "Done"}
    with runtime_caller(runner, "research@x1"):
        for invalid in (other, commit[:12], commit.upper()):
            with pytest.raises(ValueError, match="full Git commit"):
                tools.submit_result({**arguments, "commit": invalid}, cwd=tmp_path)
        submitted = tools.submit_result({**arguments, "commit": commit}, cwd=tmp_path).document
    assert submitted["candidate"] == commit


def test_sha256_repository_delivers_from_setup_through_doctor(
    installed_commands, fake_codex, tmp_path,
):
    """setup, submission, decision, integration, cleanup and doctor accept 64-hex OIDs."""
    repository = tmp_path / "target-project"
    git_repository(repository, "sha256")
    root, worktrees, integration, environment = configure_harness(
        installed_commands, repository, fake_codex, tmp_path
    )
    assert repository_object_format(integration) == "sha256"
    from test_execution_budgets import _budget_body

    definition = _task("83", "integration")
    definition["body"] = _budget_body(total=60)
    _register(installed_commands, root, definition)
    _change_status(installed_commands, root, "83", "ready")
    batch = root / "batch.yml"
    batch.write_text(yaml.safe_dump({"tasks": [
        {"task_id": "83", "task_name": "integration", "role": "coding-team.team-leader"},
    ]}))
    environment.update(
        FAKE_CODEX_LIFECYCLE_ACTION="complete-team-round",
        GRAPHTRAJ_AGENT_RUNNER=str(installed_commands.product),
        FAKE_CODEX_REVIEW_AXES="",
    )
    launched = run_process([*installed_commands.delivery, "--swarm-input", str(batch)], cwd=root, env=environment)
    assert launched.returncode == 0, launched.stdout + launched.stderr
    wait_for_task_status(installed_commands, root, "83", "awaiting-integration")
    record = yaml.safe_load((root / ".graphtraj/state/tasks/83-integration/task.yml").read_text())
    candidate = record["current_candidate"]
    assert is_full_commit_oid(candidate, object_format="sha256")
    assert repository_object_format(worktrees / "83-integration") == "sha256"

    integrated = run_process(
        [str(installed_commands.product), "task", "integrate", "--task-id", "83", "--", sys.executable, "-c", "pass"],
        cwd=root, env=environment,
    )
    assert integrated.returncode == 0, integrated.stdout + integrated.stderr
    output = yaml.safe_load(integrated.stdout)
    assert (output["status"], output["candidate"]) == ("integrated", candidate)
    integrated_head = run_process(["git", "rev-parse", "HEAD"], cwd=integration).stdout.strip()
    assert is_full_commit_oid(integrated_head, object_format="sha256")
    assert run_process(["git", "merge-base", "--is-ancestor", candidate, "HEAD"], cwd=integration).returncode == 0

    cleaned = run_process([*installed_commands.delivery, "cleanup", "--task-id", "83"], cwd=root, env=environment)
    assert cleaned.returncode == 0, cleaned.stdout + cleaned.stderr
    assert not (worktrees / "83-integration").exists()
    doctor = run_process([str(installed_commands.product), "doctor"], cwd=root, env=environment)
    assert doctor.returncode == 0, doctor.stdout + doctor.stderr
    assert subprocess.run(["git", "fsck", "--no-progress"], cwd=repository, capture_output=True).returncode == 0
