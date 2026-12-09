"""Installation from the built distribution wheel and upgrade of a live project.

Every command here comes from a wheel built from this working tree, which is
the artifact an operator installs. The upgrade check runs a second, freshly
installed environment against a project the earlier installation created.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

import pytest
import yaml

from conftest import InstalledCommands, run_process
from graphtraj.configuration.project_configuration import default_configuration_content
from test_existing_repository_setup import run_setup
from test_mcp_host_tools import TOOL_NAMES, _started_mcp
from test_task_graph import _task, _write


UNBUNDLED_RESOURCE_DIRECTORIES = (
    "graphtraj/resources/roles/",
    "graphtraj/resources/codex/",
    "graphtraj/resources/skills/",
)

GUIDE_DATA_MARKER = ".data/data/share/graphtraj/"

DELIVERED_METHOD_GUIDES = {
    "manuals/concept-clarification/guide.md",
    "manuals/research/guide.md",
    "manuals/setup-project/guide.md",
    "manuals/task-breakdown/guide.md",
    "manuals/task-delivery/guide.md",
    "manuals/task-delivery/references/command-inputs.md",
    "manuals/task-delivery/references/recovery.md",
}


DELIVERED_ENTRY_SKILL = "skills/graphtraj/SKILL.md"


def wheel_guide_assets(built_wheel: Path) -> dict:
    """Return each delivered method guide as text, keyed by its manual reference."""

    with zipfile.ZipFile(built_wheel) as archive:
        return {
            name.split(GUIDE_DATA_MARKER, 1)[1]: archive.read(name).decode("utf-8")
            for name in archive.namelist()
            if GUIDE_DATA_MARKER in name
        }


def installed_provenance(installed_commands: InstalledCommands) -> dict:
    """Return the install source pip recorded inside the installed environment."""

    site_packages = installed_commands.product.parent.parent / "lib"
    recorded = next(
        site_packages.glob(
            "python*/site-packages/graphtraj-*.dist-info/direct_url.json"
        )
    )
    return json.loads(recorded.read_text(encoding="utf-8"))


def test_built_wheel_carries_only_the_commands_and_runtime_policy(
    built_wheel: Path,
) -> None:
    """The artifact an operator installs contains the commands, not Skill bodies."""

    with zipfile.ZipFile(built_wheel) as archive:
        names = archive.namelist()
        entry_points = next(
            archive.read(name).decode("utf-8")
            for name in names
            if name.endswith(".dist-info/entry_points.txt")
        )

    assert "graphtraj/interfaces/cli/graphtraj.py" in names
    assert "graphtraj/interfaces/mcp.py" in names
    assert "graphtraj/interfaces/local_tool.py" in names
    for directory in UNBUNDLED_RESOURCE_DIRECTORIES:
        assert not any(name.startswith(directory) for name in names), directory
    entry_point_names = {
        line.split(" = ")[0]
        for line in entry_points.splitlines()
        if " = " in line
    }
    assert "agent-runner" not in entry_point_names
    assert entry_point_names == {
        "graphtraj", "graphtraj-mcp", "graphtraj-tool", "graphtraj-session",
        # graftling.environment: GraphTraj's own variables, declared by name.
        "GRAPHTRAJ_CLI_CONNECTION", "GRAPHTRAJ_",
    }


def test_installed_commands_come_from_the_built_wheel(
    built_wheel: Path,
    installed_commands: InstalledCommands,
) -> None:
    """The environment under test installed that wheel, not a source directory."""

    provenance = installed_provenance(installed_commands)

    assert provenance["url"] == built_wheel.as_uri()
    assert provenance["archive_info"]["hash"] == "sha256={0}".format(
        hashlib.sha256(built_wheel.read_bytes()).hexdigest()
    )
    assert not installed_commands.product.with_name("agent-runner").exists()


@pytest.mark.parametrize("same_root", (True, False))
def test_installed_wheel_initializes_both_layouts_and_serves_host_tools(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    same_root: bool,
) -> None:
    """A wheel installation sets up, repeats setup and answers host calls."""

    harness_root = (
        temporary_git_repository if same_root else temporary_git_repository.parent
    )
    configuration = harness_root / ".graphtraj" / "config.yml"

    first = run_setup(installed_commands, harness_root)
    assert first.returncode == 0, first.stdout + first.stderr
    configured = configuration.read_bytes()
    help_result = run_process(
        [str(installed_commands.product), "--help"], cwd=harness_root
    )
    assert help_result.returncode == 0, help_result.stderr
    delivery_help = run_process(
        [*installed_commands.delivery, "--help"], cwd=harness_root
    )
    assert delivery_help.returncode == 0, delivery_help.stderr

    second = run_setup(installed_commands, harness_root, answers="")
    assert second.returncode == 0, second.stdout + second.stderr
    assert configuration.read_bytes() == configured
    assert (harness_root / ".graphtraj" / ".agent-worktrees" / "dev").is_dir()

    # Doctor validates the configured reusable roles from the installed wheel.
    doctor = run_process(
        [str(installed_commands.product), "doctor"], cwd=harness_root
    )
    assert doctor.returncode == 0, doctor.stdout + doctor.stderr

    mcp_executable = installed_commands.product.with_name("graphtraj-mcp")
    with _started_mcp(mcp_executable, harness_root) as server:
        discovered = server.request("tools/list")["result"]["tools"]
        call = server.call("task_graph", {})

    assert {tool["name"] for tool in discovered} == TOOL_NAMES
    assert call["result"]["isError"] is False
    assert call["result"]["structuredContent"]["tasks"] == []


def test_upgrading_the_installation_preserves_existing_project_records(
    installed_commands: InstalledCommands,
    mutable_installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    """A newer installation keeps the existing project's configuration and history."""

    repository = temporary_git_repository
    assert run_setup(installed_commands, repository).returncode == 0

    # Operator-owned configuration and selections made before the upgrade.
    user_config = repository / ".codex" / "config.toml"
    user_config.parent.mkdir(exist_ok=True)
    user_config.write_text('model = "operator-model"\n', encoding="utf-8")
    roles = repository / ".graphtraj" / "roles.yml"
    roles.write_bytes(
        roles.read_bytes().replace(
            b"model: gpt-5.6-luna", b"model: operator-selected-model", 1
        )
    )
    operator_skill = repository / ".agents" / "skills" / "implement" / "SKILL.md"
    operator_skill.parent.mkdir(parents=True, exist_ok=True)
    operator_skill.write_text(
        "---\nname: implement\ndescription: Operator copy.\n---\n",
        encoding="utf-8",
    )
    selections = {
        "roles": roles.read_bytes(),
        "skill": operator_skill.read_bytes(),
        "user_config": user_config.read_bytes(),
    }

    # Delivery history recorded through the installed commands.
    registered = run_process(
        [
            str(installed_commands.product),
            "task",
            "register",
            "--task-file",
            str(_write(repository / "issue.yml", _task("119", "runtime-core-install"))),
        ],
        cwd=repository,
    )
    assert registered.returncode == 0, registered.stderr
    (repository / "evidence.md").write_text(
        "Main approved this Task.\n", encoding="utf-8"
    )
    changed = run_process(
        [
            str(installed_commands.product),
            "task",
            "update",
            "--state-file",
            str(
                _write(
                    repository / "state-change.yml",
                    {
                        "task_id":            "119",
                        "status":               "ready",
                        "active_team_ordinal":  None,
                        "worktree":             None,
                        "branch":               None,
                        "current_candidate":    None,
                        "caused_by_event_ids":  [],
                        "evidence_refs":        ["evidence.md"],
                    },
                )
            ),
        ],
        cwd=repository,
    )
    assert changed.returncode == 0, changed.stderr
    history_before = {
        command: run_process(
            [str(installed_commands.product), *command], cwd=repository
        ).stdout
        for command in (("task", "graph"), ("worldline", "read"))
    }
    assert yaml.safe_load(history_before[("task", "graph")])["tasks"][0][
        "status"
    ] == "ready"

    # The upgraded installation continues on the same existing project.
    upgraded = mutable_installed_commands
    repeated = run_setup(upgraded, repository, answers="")
    assert repeated.returncode == 0, repeated.stdout + repeated.stderr

    history_after = {
        command: run_process(
            [str(upgraded.product), *command], cwd=repository
        ).stdout
        for command in (("task", "graph"), ("worldline", "read"))
    }
    assert history_after == history_before
    assert roles.read_bytes() == selections["roles"]
    assert operator_skill.read_bytes() == selections["skill"]
    assert user_config.read_bytes() == selections["user_config"]
    doctor = run_process([str(upgraded.product), "doctor"], cwd=repository)
    assert doctor.returncode == 0, doctor.stdout + doctor.stderr


def test_built_wheel_carries_method_guides_outside_skill_discovery(
    built_wheel: Path,
) -> None:
    """Guides ship as prefix data and never as package or Skill files.

    Beside them the prefix data holds only the thin entry Skill, which
    Claude Host configuration copies into a project.
    """

    guides = wheel_guide_assets(built_wheel)
    assert set(guides) == DELIVERED_METHOD_GUIDES | {DELIVERED_ENTRY_SKILL}
    root = Path(__file__).resolve().parents[1]
    for name, text in guides.items():
        assert text == (root / name).read_text(encoding="utf-8"), name

    with zipfile.ZipFile(built_wheel) as archive:
        names = archive.namelist()
    assert not [name for name in names if name.startswith("graphtraj/manuals/")]
    assert not [name for name in names if name.startswith("graphtraj/resources/")]


def test_installed_claude_host_writes_the_delivered_entry_skill(
    installed_commands: InstalledCommands,
    tmp_path: Path,
) -> None:
    """The installed command reports its version and copies its own entry Skill into a project."""

    product = str(installed_commands.product)
    version = run_process([product, "--version"], cwd=tmp_path)
    assert version.returncode == 0, version.stderr
    assert version.stdout.splitlines()[0] == "graphtraj 0.14.1"
    assert version.stdout.splitlines()[1].startswith("graftling ")

    project = tmp_path / "project"
    project.mkdir()
    written = run_process(
        [product, "claude-host", "--claude", str(tmp_path / "claude"), "--write"], cwd=project
    )
    assert written.returncode == 0, written.stderr
    root = Path(__file__).resolve().parents[1]
    assert (project / ".claude/skills/graphtraj/SKILL.md").read_bytes() == (
        root / DELIVERED_ENTRY_SKILL
    ).read_bytes()
    assert ".gitignore" in written.stderr


def test_installed_tool_reads_the_delivered_guide_from_another_directory(
    installed_commands: InstalledCommands,
    tmp_path: Path,
) -> None:
    """An installed tool describes the real guide and executes with no local manuals."""

    project = tmp_path / "project"
    configuration = project / ".graphtraj" / "config.yml"
    configuration.parent.mkdir(parents=True)
    configuration.write_text(
        default_configuration_content(project, project), encoding="utf-8"
    )
    # The same reference with different text, beside the project. The installed
    # tool must read its delivered file, not a process-directory guess.
    decoy = project / "manuals" / "task-breakdown" / "guide.md"
    decoy.parent.mkdir(parents=True)
    decoy.write_text("Decoy guide beside the project.", encoding="utf-8")

    requests = "".join(
        json.dumps(request) + "\n"
        for request in [
            {"action": "discover", "query": "task-breakdown"},
            {"action": "describe", "feature": "task-breakdown"},
            {"action": "describe", "feature": "task_graph"},
            {"action": "execute", "feature": "task_graph", "arguments": {}},
        ]
    )
    completed = subprocess.run(
        [str(installed_commands.product.with_name("graphtraj-tool"))],
        cwd=project,
        input=requests,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    replies = [json.loads(line) for line in completed.stdout.splitlines()]

    assert [entry["feature"] for entry in replies[0]["result"]["features"]] == [
        "task-breakdown"
    ]
    described = replies[1]["result"]
    assert set(described) == {"feature", "description", "manual_ref", "arguments_file"}
    assert Path(described["manual_ref"]).read_text(encoding="utf-8") == (
        Path(__file__).resolve().parents[1] / "manuals/task-breakdown/guide.md"
    ).read_text(encoding="utf-8")
    assert Path(described["manual_ref"]).is_absolute()
    assert replies[2]["result"]["manual_ref"] == described["manual_ref"]
    assert replies[3]["result"]["tasks"] == []
