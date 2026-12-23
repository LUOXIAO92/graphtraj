from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable

import pytest

from conftest import FakeCodex, InstalledCommands, run_process


# Operator Skills this test installs as explicit external examples; the
# product neither supplies nor requires them.
OPERATOR_SKILL_NAMES = (
    "setup-project",
    "grill-with-docs",
    "grilling",
    "domain-modeling",
    "to-spec",
    "to-tasks",
    "task-delivery",
    "implement",
    "ponytail",
    "tdd",
    "code-review",
    "resolving-merge-conflicts",
    "task-breakdown",
    "research",
    "retro",
    "wayfinder",
    "prototype",
    "ponytail-review",
)

# Professional methods a task selects when its own work needs them.
CODING_METHOD_SKILL_NAMES = (
    "implement",
    "ponytail",
    "ponytail-review",
    "tdd",
    "code-review",
    "resolving-merge-conflicts",
)


def install_skills(skill_root: Path, names: Iterable[str]) -> None:
    for name in names:
        skill_directory = skill_root / name
        skill_directory.mkdir(parents=True)
        (skill_directory / "SKILL.md").write_text(
            "---\nname: {0}\ndescription: Test Skill.\n---\n".format(name),
            encoding="utf-8",
        )


def install_user_skills(user_home: Path) -> None:
    install_skills(user_home / ".agents" / "skills", OPERATOR_SKILL_NAMES)


def tree_contents(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def setup_environment(user_home: Path, fake_codex: FakeCodex) -> dict[str, str]:
    environment = os.environ.copy()
    environment.update(
        {
            "HOME": str(user_home),
            "PATH": os.pathsep.join(
                (str(fake_codex.executable.parent), environment.get("PATH", ""))
            ),
            "FAKE_CODEX_LOG": str(fake_codex.log_file),
        }
    )
    return environment


def run_setup(
    installed_commands: InstalledCommands,
    *,
    harness_root: Path,
    user_home: Path,
    fake_codex: FakeCodex,
    answers: str,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(installed_commands.product), "setup"],
        cwd=harness_root,
        env=setup_environment(user_home, fake_codex),
        input=answers,
        check=False,
        text=True,
        capture_output=True,
    )


def run_ready_setup(
    installed_commands: InstalledCommands,
    *,
    harness_root: Path,
    user_home: Path,
    fake_codex: FakeCodex,
    answers: str,
) -> subprocess.CompletedProcess[str]:
    return run_setup(
        installed_commands,
        harness_root=harness_root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers=answers,
    )


def git_output(repository: Path, *arguments: str) -> str:
    result = run_process(["git", *arguments], cwd=repository)
    result.check_returncode()
    return result.stdout.strip()


def commit_dev_files_without_leaving_dev_checked_out(
    primary: Path,
    seed_worktree: Path,
    files: dict[str, str],
) -> None:
    run_process(["git", "branch", "dev"], cwd=primary).check_returncode()
    run_process(
        ["git", "worktree", "add", str(seed_worktree), "dev"], cwd=primary
    ).check_returncode()
    for relative_path, content in files.items():
        target = seed_worktree / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    run_process(["git", "add", "."], cwd=seed_worktree).check_returncode()
    run_process(
        ["git", "commit", "-m", "Seed conflicting dev resources"],
        cwd=seed_worktree,
    ).check_returncode()
    run_process(
        ["git", "worktree", "remove", str(seed_worktree)], cwd=primary
    ).check_returncode()


@pytest.mark.parametrize("layout", ("same", "separated"))
def test_setup_and_doctor_need_no_bundled_skills(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
    layout: str,
) -> None:
    """Setup prepares either layout without bundled Skills and without asking."""
    root = temporary_git_repository if layout == "same" else temporary_git_repository.parent
    user_home = tmp_path / "operator-home"
    user_home.mkdir()
    user_before = tree_contents(user_home)

    result = run_setup(
        installed_commands,
        harness_root=root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="y\n",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Skills" not in result.stdout
    assert (root / ".agents" / "manuals" / ".graphtraj-managed").is_file()
    assert sorted(path.name for path in (root / ".agents" / "skills").iterdir()) == ["graphtraj"]
    assert tree_contents(user_home) == user_before
    assert (root / ".graphtraj" / ".agent-worktrees" / "dev").is_dir()

    diagnosed = run_process(
        [str(installed_commands.product), "doctor"],
        cwd=root,
        env=setup_environment(user_home, fake_codex),
    )
    assert diagnosed.returncode == 0, diagnosed.stdout + diagnosed.stderr
    assert diagnosed.stdout.splitlines() == ["roles: OK"]


def test_doctor_warns_while_main_has_commits_dev_does_not_contain(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """A main commit made after setup is a non-blocking warning until dev contains it.

    The project path contains a space, so the printed command must be quoted to
    work when pasted into a shell.
    """
    root      = temporary_git_repository.rename(tmp_path / "target project")
    user_home = tmp_path / "operator-home"
    user_home.mkdir()
    setup = run_setup(
        installed_commands,
        harness_root=root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="y\n",
    )
    assert setup.returncode == 0, setup.stdout + setup.stderr
    dev = root / ".graphtraj" / ".agent-worktrees" / "dev"

    (root / "DESIGN.md").write_text("# Design\n", encoding="utf-8")
    run_process(["git", "add", "DESIGN.md"], cwd=root).check_returncode()
    run_process(["git", "commit", "-m", "Add design after setup"], cwd=root).check_returncode()

    def doctor() -> subprocess.CompletedProcess[str]:
        """Run the installed ``graphtraj doctor`` from the Harness Project Root."""
        return run_process(
            [str(installed_commands.product), "doctor"],
            cwd=root,
            env=setup_environment(user_home, fake_codex),
        )

    behind = doctor()
    assert behind.returncode == 0, behind.stdout + behind.stderr
    lines = behind.stdout.splitlines()
    assert lines[0] == "roles: OK"
    assert len(lines) == 2 and lines[1].startswith("warning: ")
    command = "git -C {0} merge --ff-only main".format(shlex.quote(str(dev)))
    assert command in lines[1]

    subprocess.run(command, shell=True, check=True, capture_output=True)
    caught_up = doctor()
    assert caught_up.returncode == 0, caught_up.stdout + caught_up.stderr
    assert caught_up.stdout.splitlines() == ["roles: OK"]


@pytest.mark.parametrize("separated", (False, True))
def test_setup_leaves_existing_operator_skills_byte_identical(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
    separated: bool,
) -> None:
    """Setup never creates, replaces or rewrites operator Skills in either scope."""
    harness_root = temporary_git_repository.parent if separated else temporary_git_repository
    harness_skills = harness_root / ".agents" / "skills"
    install_skills(harness_skills, ("grilling", "task-delivery", "operator-method"))
    (harness_skills / "task-delivery" / "SKILL.md").write_bytes(b"User task delivery\x00\xff\n")
    existing_grilling = harness_skills / "grilling" / "SKILL.md"
    existing_grilling.write_text(
        "---\nname: grilling\ndescription: Operator Skill.\n---\n",
        encoding="utf-8",
    )
    harness_before = tree_contents(harness_skills)
    user_home = tmp_path / "operator-home"
    install_skills(user_home / ".agents" / "skills", ("tdd",))
    user_before = tree_contents(user_home)

    result = run_setup(
        installed_commands,
        harness_root=harness_root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="y\n",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    diagnosed = run_process(
        [str(installed_commands.product), "doctor"],
        cwd=harness_root,
        env=setup_environment(user_home, fake_codex),
    )
    assert diagnosed.returncode == 0, diagnosed.stdout + diagnosed.stderr
    for rel, data in harness_before.items():
        assert (harness_skills / rel).read_bytes() == data
    assert sorted(path.name for path in harness_skills.iterdir()) == [
        "graphtraj", "grilling", "operator-method", "task-delivery",
    ]
    assert tree_contents(user_home) == user_before
    assert not (harness_root / ".graphtraj" / "runner" / "config.yml").exists()


def test_setup_leaves_a_redirected_harness_skill_target_untouched(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """A Skill path outside the Harness root is irrelevant to setup."""
    harness_root = temporary_git_repository.parent
    redirected_target = tmp_path / "outside-harness"
    redirected_target.mkdir()
    (redirected_target / "operator-note.txt").write_text(
        "leave this alone\n", encoding="utf-8"
    )
    harness_skills = harness_root / ".agents" / "skills"
    harness_skills.mkdir(parents=True)
    (harness_skills / "implement").symlink_to(
        redirected_target,
        target_is_directory=True,
    )
    user_home = tmp_path / "operator-home"
    user_home.mkdir()
    outside_before = tree_contents(redirected_target)

    result = run_setup(
        installed_commands,
        harness_root=harness_root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="y\n",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert (harness_skills / "implement").is_symlink()
    assert tree_contents(redirected_target) == outside_before
    assert not (harness_root / ".codex" / "config.toml").exists()


def test_setup_reuses_tracked_source_documents(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness_root = temporary_git_repository.parent
    integration = harness_root / ".graphtraj" / ".agent-worktrees" / "dev"
    user_home = tmp_path / "operator-home"
    install_user_skills(user_home)
    commit_dev_files_without_leaving_dev_checked_out(
        temporary_git_repository,
        tmp_path / "seed-dev",
        {
            "CONTEXT.md": "Repository-owned context.\n",
            "docs/decision.md": "Repository-owned documentation.\n",
        },
    )
    result = run_setup(
        installed_commands,
        harness_root=harness_root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert not (integration / "CONTEXT.md").is_symlink()
    assert not (integration / "docs").is_symlink()
    assert (integration / "CONTEXT.md").read_text() == "Repository-owned context.\n"
    assert (integration / "docs/decision.md").read_text() == "Repository-owned documentation.\n"
    assert git_output(integration, "ls-files", "CONTEXT.md", "docs") == "CONTEXT.md\ndocs/decision.md"
    repeated = run_setup(installed_commands, harness_root=harness_root,
                         user_home=user_home, fake_codex=fake_codex, answers="")
    assert repeated.returncode == 0, repeated.stdout + repeated.stderr
    assert not (integration / "docs").is_symlink()


def test_same_root_setup_reuses_tracked_documents(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    repository = temporary_git_repository
    context = repository / "CONTEXT.md"
    documents = repository / "docs" / "decision.md"
    context.write_text("Repository-owned context.\n", encoding="utf-8")
    documents.parent.mkdir()
    documents.write_text("Repository-owned documentation.\n", encoding="utf-8")
    run_process(["git", "add", "CONTEXT.md", "docs"], cwd=repository).check_returncode()
    run_process(
        ["git", "commit", "-m", "Add repository documents"], cwd=repository
    ).check_returncode()
    documents_before = {context: context.read_bytes(), documents: documents.read_bytes()}
    user_home = tmp_path / "operator-home"
    install_user_skills(user_home)

    result = run_setup(
        installed_commands,
        harness_root=repository,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="y\n",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    integration = repository / ".graphtraj/.agent-worktrees/dev"
    for name in ("CONTEXT.md", "docs/decision.md"):
        assert (integration / name).read_bytes() == (repository / name).read_bytes()
    assert not (integration / "CONTEXT.md").is_symlink()
    assert not (integration / "docs").is_symlink()
    assert {path: path.read_bytes() for path in documents_before} == documents_before
    assert git_output(repository, "ls-files", "CONTEXT.md", "docs") == "CONTEXT.md\ndocs/decision.md"
    repeated = run_setup(installed_commands, harness_root=repository,
                         user_home=user_home, fake_codex=fake_codex, answers="")
    assert repeated.returncode == 0, repeated.stdout + repeated.stderr
    assert not (integration / "CONTEXT.md").is_symlink()


def test_same_root_setup_reuses_primary_documents_when_dev_is_older(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    repository = temporary_git_repository
    run_process(["git", "branch", "dev"], cwd=repository).check_returncode()
    context = repository / "CONTEXT.md"
    documents = repository / "docs" / "decision.md"
    context.write_text("Repository-owned context.\n", encoding="utf-8")
    documents.parent.mkdir()
    documents.write_text("Repository-owned documentation.\n", encoding="utf-8")
    run_process(["git", "add", "CONTEXT.md", "docs"], cwd=repository).check_returncode()
    run_process(
        ["git", "commit", "-m", "Add repository documents after dev"],
        cwd=repository,
    ).check_returncode()
    assert git_output(repository, "rev-parse", "dev") != git_output(
        repository, "rev-parse", "HEAD"
    )
    documents_before = {context: context.read_bytes(), documents: documents.read_bytes()}
    user_home = tmp_path / "operator-home"
    install_user_skills(user_home)

    result = subprocess.run(
        [str(installed_commands.product), "setup", "--no-sync-dev"],
        cwd=repository,
        env=setup_environment(user_home, fake_codex),
        input="",
        check=False,
        text=True,
        capture_output=True,
    )

    integration = repository / ".graphtraj" / ".agent-worktrees" / "dev"
    assert result.returncode == 0, result.stdout + result.stderr
    assert (integration / "CONTEXT.md").resolve() == context
    # The single-repository documents directory is .graphtraj/docs; the
    # repository's own docs/ is never replaced by a link in the dev Worktree.
    assert (repository / ".graphtraj/docs").is_dir()
    assert not os.path.lexists(integration / "docs")
    assert {path: path.read_bytes() for path in documents_before} == documents_before
    assert git_output(repository, "ls-files", "CONTEXT.md", "docs") == "CONTEXT.md\ndocs/decision.md"

    # Default setup (--sync-dev) fast-forwards clean dev to match main cleanly.
    synced = run_setup(
        installed_commands,
        harness_root=repository,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="",
    )
    assert synced.returncode == 0, synced.stdout + synced.stderr
    assert git_output(repository, "rev-parse", "dev") == git_output(repository, "rev-parse", "HEAD")
    assert (integration / "CONTEXT.md").read_bytes() == documents_before[context]
    assert (integration / "docs" / "decision.md").read_bytes() == documents_before[documents]



@pytest.mark.parametrize("layout", ("same", "separated"))
def test_setup_reuses_repository_document_symlinks(
    installed_commands, temporary_git_repository, fake_codex, tmp_path, layout,
):
    repository = temporary_git_repository
    (repository / "project-context.md").write_text("Existing context.\n")
    (repository / "documentation").mkdir()
    (repository / "documentation/decision.md").write_text("Existing decision.\n")
    (repository / "CONTEXT.md").symlink_to("project-context.md")
    (repository / "docs").symlink_to("documentation", target_is_directory=True)
    run_process(["git", "add", "."], cwd=repository).check_returncode()
    run_process(["git", "commit", "-m", "Existing document links"], cwd=repository).check_returncode()
    root = repository if layout == "same" else repository.parent
    user_home = tmp_path / "operator-home"
    install_user_skills(user_home)
    result = run_setup(installed_commands, harness_root=root, user_home=user_home,
                       fake_codex=fake_codex, answers="y\n")
    assert result.returncode == 0, result.stdout + result.stderr
    worktree = root / ".graphtraj/.agent-worktrees/dev"
    for name in ("CONTEXT.md", "docs"):
        assert (worktree / name).readlink() == (repository / name).readlink()
    assert (worktree / "CONTEXT.md").read_text() == "Existing context.\n"
    assert (worktree / "docs/decision.md").read_text() == "Existing decision.\n"

def test_same_root_setup_leaves_tracked_repository_skills_byte_identical(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """Repository-owned Skills are Source content setup never rewrites."""
    repository = temporary_git_repository
    source_skill = repository / ".agents" / "skills" / "implement" / "SKILL.md"
    source_skill.parent.mkdir(parents=True)
    source_skill.write_text(
        "---\nname: implement\ndescription: Repository Skill.\n---\n",
        encoding="utf-8",
    )
    run_process(["git", "add", ".agents"], cwd=repository).check_returncode()
    run_process(
        ["git", "commit", "-m", "Add repository implement Skill"], cwd=repository
    ).check_returncode()
    source_before = source_skill.read_bytes()
    user_home = tmp_path / "operator-home"
    user_home.mkdir()
    user_before = tree_contents(user_home)

    result = run_setup(
        installed_commands,
        harness_root=repository,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="y\n",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert source_skill.read_bytes() == source_before
    assert sorted(
        path.name for path in (repository / ".agents" / "skills").iterdir()
    ) == ["graphtraj", "implement"]
    assert tree_contents(user_home) == user_before
    assert (repository / ".graphtraj" / ".agent-worktrees" / "dev").is_dir()


def test_setup_preflights_a_dev_checkout_owned_elsewhere(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness_root = temporary_git_repository.parent
    user_home = tmp_path / "operator-home"
    install_user_skills(user_home)
    foreign_dev = tmp_path / "operator-dev-worktree"
    run_process(["git", "branch", "dev"], cwd=temporary_git_repository).check_returncode()
    run_process(
        ["git", "worktree", "add", str(foreign_dev), "dev"],
        cwd=temporary_git_repository,
    ).check_returncode()
    before = git_output(temporary_git_repository, "worktree", "list", "--porcelain")

    result = run_setup(
        installed_commands,
        harness_root=harness_root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="{0}\n".format(temporary_git_repository.name),
    )

    assert result.returncode == 1
    assert "dev is already checked out at a different Worktree" in result.stderr
    assert str(foreign_dev) in result.stderr
    assert not (harness_root / ".graphtraj").exists()
    assert git_output(temporary_git_repository, "worktree", "list", "--porcelain") == before


def test_setup_removes_the_obsolete_guard_and_preserves_user_runtime_files(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness_root = temporary_git_repository.parent
    user_home = tmp_path / "operator-home"
    install_user_skills(user_home)
    runtime_store = harness_root / ".codex"
    (runtime_store / "hooks").mkdir(parents=True)
    guard = runtime_store / "hooks" / "worktree_guard.py"
    guard.write_text("obsolete GraphTraj Guard\n", encoding="utf-8")
    user_hook = runtime_store / "hooks" / "operator.py"
    user_hook.write_text("operator hook\n", encoding="utf-8")
    config = runtime_store / "config.toml"
    config.write_text('model = "operator-model"\n', encoding="utf-8")
    user_hook_before = user_hook.read_bytes()
    config_before = config.read_bytes()

    result = run_setup(
        installed_commands,
        harness_root=harness_root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="y\n",
    )

    assert result.returncode == 0, result.stderr
    assert not guard.exists()
    assert user_hook.read_bytes() == user_hook_before
    assert config.read_bytes() == config_before
    assert (harness_root / ".graphtraj" / ".agent-worktrees" / "dev").is_dir()


def test_setup_reports_partial_execution_and_rerun_recovers(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness_root = temporary_git_repository.parent
    real_git = shutil.which("git")
    assert real_git is not None
    failure_marker = tmp_path / "git-worktree-add-failed-once"
    git_wrapper = fake_codex.executable.parent / "git"
    git_wrapper.write_text(
        "#!{0}\n".format(sys.executable)
        + (
            "import os\n"
            "import sys\n"
            "from pathlib import Path\n"
            "real_git = {0!r}\n"
            "marker = Path({1!r})\n"
            "arguments = sys.argv[1:]\n"
            "if arguments[:2] == ['worktree', 'add'] and not marker.exists():\n"
            "    marker.write_text('failed once\\n', encoding='utf-8')\n"
            "    print('injected git worktree failure', file=sys.stderr)\n"
            "    raise SystemExit(73)\n"
            "os.execv(real_git, [real_git, *arguments])\n"
        ).format(real_git, str(failure_marker)),
        encoding="utf-8",
    )
    git_wrapper.chmod(0o755)
    user_home = tmp_path / "operator-home"
    install_user_skills(user_home)

    failed = run_setup(
        installed_commands,
        harness_root=harness_root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="y\n",
    )

    worktree_root = harness_root / ".graphtraj" / ".agent-worktrees"
    assert failed.returncode == 1
    assert "injected git worktree failure" in failed.stderr
    assert (harness_root / ".graphtraj" / "config.yml").is_file()
    assert worktree_root.is_dir()
    assert (harness_root / ".graphtraj" / "state").is_dir()
    assert not (worktree_root / "dev").exists()
    assert run_process(
        ["git", "show-ref", "--verify", "--quiet", "refs/heads/dev"],
        cwd=temporary_git_repository,
    ).returncode == 0
    assert not (harness_root / ".graphtraj" / "runner" / "config.yml").exists()

    rerun = run_setup(
        installed_commands,
        harness_root=harness_root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="",
    )

    assert rerun.returncode == 0, rerun.stderr
    assert (worktree_root / "dev").is_dir()
    assert git_output(worktree_root / "dev", "branch", "--show-current") == "dev"
    assert (harness_root / ".graphtraj" / "runner").is_dir()
    assert not (harness_root / ".graphtraj" / "runner" / "config.yml").exists()


def test_setup_registers_an_existing_dev_at_the_configured_location(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness_root = temporary_git_repository.parent
    user_home = tmp_path / "operator-home"
    install_user_skills(user_home)
    run_process(["git", "branch", "dev"], cwd=temporary_git_repository).check_returncode()

    result = run_setup(
        installed_commands,
        harness_root=harness_root,
        user_home=user_home,
        fake_codex=fake_codex,
        answers="",
    )

    integration = harness_root / ".graphtraj" / ".agent-worktrees" / "dev"
    assert result.returncode == 0, result.stderr
    assert integration.is_dir()
    assert git_output(integration, "branch", "--show-current") == "dev"
    assert (integration / ".state").resolve() == (
        harness_root / ".graphtraj" / "state"
    ).resolve()


@pytest.mark.parametrize("layout", ("same", "separated"))
@pytest.mark.parametrize("tracked_documents", (False, True))
@pytest.mark.parametrize("legacy_rules", (False, True))
def test_setup_scopes_document_ignores_to_generated_links(
    installed_commands, temporary_git_repository, fake_codex, tmp_path,
    layout, tracked_documents, legacy_rules,
):
    repository = temporary_git_repository
    root = repository if layout == "same" else repository.parent
    (repository / "docs").mkdir()
    (repository / "docs/decision.md").write_text("Existing decision.\n")
    (repository / "CONTEXT.md").write_text("Existing context.\n")
    if tracked_documents:
        run_process(["git", "add", "docs", "CONTEXT.md"], cwd=repository).check_returncode()
        run_process(["git", "commit", "-m", "Existing documents"], cwd=repository).check_returncode()
    user_home = tmp_path / "operator-home"
    install_user_skills(user_home)
    user_ignore = tmp_path / "user-ignore"
    user_ignore.write_text("*.local\n")
    run_process(["git", "config", "core.excludesFile", str(user_ignore)], cwd=repository).check_returncode()
    shared_exclude = repository / ".git/info/exclude"
    user_rules = "# User rules\n/user-only\n"
    shared_exclude.write_text(user_rules + (
        "/.state\n/.scratch\n/CONTEXT.md\n/docs\n" if legacy_rules else ""
    ))
    for answers in ("y\n", ""):
        result = run_setup(installed_commands, harness_root=root,
                           user_home=user_home, fake_codex=fake_codex, answers=answers)
        assert result.returncode == 0, result.stdout + result.stderr
    integration = root / ".graphtraj/.agent-worktrees/dev"

    def ignored(worktree, path):
        result = run_process(["git", "check-ignore", "--no-index", "-q", path], cwd=worktree)
        assert result.returncode in (0, 1), result.stderr
        return result.returncode == 0

    (repository / "docs/new.md").write_text("New document.\n")
    assert not ignored(repository, "docs/new.md")
    assert not ignored(repository, "CONTEXT.md")
    # A single repository keeps its documents in .graphtraj/docs, so its own
    # docs/ is never linked or ignored; a separated Harness links <harness>/docs.
    linked = {"docs": layout == "separated", "CONTEXT.md": True}
    for name in ("docs", "CONTEXT.md"):
        assert ignored(integration, name) is (linked[name] and not tracked_documents)
    if tracked_documents:
        (integration / "docs/new.md").write_text("New document.\n")
        assert not ignored(integration, "docs/new.md")
        assert "docs/new.md" in git_output(integration, "ls-files", "--others", "--exclude-standard")
    for worktree in (repository, integration):
        assert ignored(worktree, "secret.local")
        assert ignored(worktree, "user-only")
    assert user_ignore.read_text() == "*.local\n"
    assert shared_exclude.read_text() == user_rules + "/.state\n/.scratch\n"
    # Git's local registration must not alter the repository's tracked files.
    assert not git_output(repository, "diff", "--name-only")
    assert not git_output(integration, "diff", "--name-only")


def test_setup_preserves_user_document_ignore_rules(
    installed_commands, temporary_git_repository, fake_codex, tmp_path,
):
    repository = temporary_git_repository
    user_home = tmp_path / "operator-home"
    install_user_skills(user_home)
    exclude = repository / ".git/info/exclude"
    user_rules = "/CONTEXT.md\n/docs/private/\n"
    exclude.write_text(user_rules)
    result = run_setup(installed_commands, harness_root=repository,
                       user_home=user_home, fake_codex=fake_codex, answers="y\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert exclude.read_text() == user_rules + "/.state\n/.scratch\n"
    assert run_process(["git", "check-ignore", "-q", "CONTEXT.md"], cwd=repository).returncode == 0
    assert run_process(["git", "check-ignore", "-q", "docs/private/secret.md"], cwd=repository).returncode == 0
    assert run_process(["git", "check-ignore", "-q", "docs/public.md"], cwd=repository).returncode == 1


@pytest.mark.parametrize("runtime", [None, "test-runtime", "codex"])
def test_setup_runtime_layout_selection(
    temporary_git_repository: Path,
    monkeypatch: pytest.MonkeyPatch,
    runtime: str | None,
) -> None:
    """Generic setup, doctor and graph work without a native Runtime binary."""
    import yaml
    from click.testing import CliRunner
    from graphtraj.configuration.project_diagnosis import diagnose_project
    from graphtraj.interfaces.cli.graphtraj import main
    from graphtraj.workspace.project_initialization import plan_project_setup

    root = temporary_git_repository.parent
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    roles = root / ".graphtraj/roles.yml"
    roles.parent.mkdir()
    roles.write_text(yaml.safe_dump({"roles": {} if runtime is None else {
        "author": {"runtime": runtime, "model": "operator-model"},
    }}))
    before = roles.read_bytes()
    plan_project_setup(root, temporary_git_repository).apply()
    plan_project_setup(root).apply()
    assert diagnose_project(root).succeeded
    monkeypatch.chdir(root)
    runner = CliRunner()
    for arguments in (["--help"], ["task", "graph"]):
        result = runner.invoke(main, arguments)
        assert result.exit_code == 0, result.output
    assert (root / ".codex").exists() == (runtime == "codex")
    assert roles.read_bytes() == before
