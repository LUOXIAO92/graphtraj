"""Workspace-first manual_ref resolution and one-shot describe behavior."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner

from graphtraj.configuration.project_configuration import default_configuration_content
from graphtraj.interfaces import gateway, tools
from graphtraj.interfaces.cli import graphtraj


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def _write_text(path: Path, content: str) -> Path:
    """Create parent directories and write UTF-8 text to ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _configure_project(root: Path) -> None:
    """Write a minimal valid GraphTraj project configuration under ``root``."""
    _write_text(
        root / ".graphtraj" / "config.yml",
        default_configuration_content(root, root),
    )


def test_workspace_first_manual_ref_prefers_cwd_agents_manuals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct ``<cwd>/.agents/manuals/<subpath>`` overrides delivered manuals for both tool kinds."""
    delivered = tmp_path / "delivered"
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    _write_text(delivered / "manuals" / "task-breakdown" / "guide.md", "Delivered breakdown")
    _write_text(delivered / "manuals" / "task-delivery" / "guide.md", "Delivered delivery")
    local_breakdown = _write_text(
        workspace / ".agents" / "manuals" / "task-breakdown" / "guide.md",
        "Workspace breakdown",
    )
    local_delivery = _write_text(
        workspace / ".agents" / "manuals" / "task-delivery" / "guide.md",
        "Workspace delivery",
    )

    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: delivered)
    monkeypatch.delenv("GRAPHTRAJ_CLI_CONNECTION", raising=False)

    executable = gateway.handle_request(
        {"action": "describe", "feature": "task_graph"}, cwd=workspace,
    )
    method_only = gateway.handle_request(
        {"action": "describe", "feature": "task-delivery"}, cwd=workspace,
    )

    assert not executable.failed
    assert Path(executable.document["manual_ref"]) == local_breakdown.resolve()
    assert Path(executable.document["manual_ref"]).read_text(encoding="utf-8") == "Workspace breakdown"

    assert not method_only.failed
    assert Path(method_only.document["manual_ref"]) == local_delivery.resolve()
    assert Path(method_only.document["manual_ref"]).read_text(encoding="utf-8") == "Workspace delivery"


def test_workspace_first_manual_ref_discovers_project_root_outside_child_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Main or user callers in a nested project directory resolve the project root's ``.agents/manuals``."""
    delivered = tmp_path / "delivered"
    project   = tmp_path / "project"
    nested    = project / "src" / "module"
    nested.mkdir(parents=True)
    _configure_project(project)

    _write_text(delivered / "manuals" / "task-delivery" / "guide.md", "Delivered delivery")
    project_manual = _write_text(
        project / ".agents" / "manuals" / "task-delivery" / "guide.md",
        "Project root delivery",
    )

    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: delivered)
    monkeypatch.delenv("GRAPHTRAJ_CLI_CONNECTION", raising=False)

    described = gateway.handle_request(
        {"action": "describe", "feature": "task-delivery"}, cwd=nested,
    )

    assert not described.failed
    assert Path(described.document["manual_ref"]) == project_manual.resolve()


def test_managed_child_worktree_without_local_manuals_falls_back_to_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With ``GRAPHTRAJ_CLI_CONNECTION`` set, a child Worktree never crosses to outer project ``.agents/manuals``."""
    delivered = tmp_path / "delivered"
    project   = tmp_path / "project"
    worktree  = project / ".graphtraj" / "core" / "worktrees" / "sample-task"
    worktree.mkdir(parents=True)
    _configure_project(project)

    delivered_manual = _write_text(
        delivered / "manuals" / "task-delivery" / "guide.md",
        "Delivered delivery",
    )
    _write_text(
        project / ".agents" / "manuals" / "task-delivery" / "guide.md",
        "Outer project delivery",
    )

    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: delivered)
    monkeypatch.setenv("GRAPHTRAJ_CLI_CONNECTION", "hosted-child-connection")

    described = gateway.handle_request(
        {"action": "describe", "feature": "task-delivery"}, cwd=worktree,
    )

    assert not described.failed
    assert Path(described.document["manual_ref"]) == delivered_manual.resolve()
    assert Path(described.document["manual_ref"]).read_text(encoding="utf-8") == "Delivered delivery"


def test_managed_child_worktree_uses_own_local_manuals_when_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With ``GRAPHTRAJ_CLI_CONNECTION`` set, a regular manual inside ``cwd`` itself is still used."""
    delivered = tmp_path / "delivered"
    worktree  = tmp_path / "worktree"
    worktree.mkdir()

    _write_text(delivered / "manuals" / "task-delivery" / "guide.md", "Delivered delivery")
    own_manual = _write_text(
        worktree / ".agents" / "manuals" / "task-delivery" / "guide.md",
        "Worktree local delivery",
    )

    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: delivered)
    monkeypatch.setenv("GRAPHTRAJ_CLI_CONNECTION", "hosted-child-connection")

    described = gateway.handle_request(
        {"action": "describe", "feature": "task-delivery"}, cwd=worktree,
    )

    assert not described.failed
    assert Path(described.document["manual_ref"]) == own_manual.resolve()


def test_symlinked_workspace_manual_is_rejected_and_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Symlinked manual files or escaping manual directories fall back to delivered manuals."""
    delivered = tmp_path / "delivered"
    external  = _write_text(tmp_path / "outside" / "guide.md", "External target")
    delivered_manual = _write_text(
        delivered / "manuals" / "task-delivery" / "guide.md",
        "Delivered delivery",
    )

    # Direct file symlink inside .agents/manuals/.
    file_link_project = tmp_path / "file-link-project"
    _configure_project(file_link_project)
    file_link = file_link_project / ".agents" / "manuals" / "task-delivery" / "guide.md"
    file_link.parent.mkdir(parents=True)
    file_link.symlink_to(external)

    # Escaping directory symlink for .agents/manuals/task-delivery.
    dir_link_project = tmp_path / "dir-link-project"
    _configure_project(dir_link_project)
    dir_link = dir_link_project / ".agents" / "manuals" / "task-delivery"
    dir_link.parent.mkdir(parents=True)
    dir_link.symlink_to(external.parent, target_is_directory=True)

    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: delivered)
    monkeypatch.delenv("GRAPHTRAJ_CLI_CONNECTION", raising=False)

    for project in (file_link_project, dir_link_project):
        described = gateway.handle_request(
            {"action": "describe", "feature": "task-delivery"}, cwd=project,
        )
        assert not described.failed
        assert Path(described.document["manual_ref"]) == delivered_manual.resolve()


def test_manual_ref_fallbacks_for_uninitialized_custom_and_absolute_references(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Uninitialized dirs, projects without local manuals, non-manuals refs and absolute paths work."""
    delivered = tmp_path / "delivered"
    delivered_guide  = _write_text(delivered / "manuals" / "task-delivery" / "guide.md", "Delivered")
    delivered_custom = _write_text(delivered / "custom.md", "Delivered custom")
    absolute_manual  = _write_text(tmp_path / "absolute.md", "Absolute manual")

    plain_dir = tmp_path / "uninitialized"
    plain_dir.mkdir()

    project_without_local = tmp_path / "old-project"
    project_without_local.mkdir()
    _configure_project(project_without_local)

    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: delivered)
    monkeypatch.delenv("GRAPHTRAJ_CLI_CONNECTION", raising=False)

    # Uninitialized directory: discover_project_root failure never propagates.
    uninitialized = gateway.handle_request(
        {"action": "describe", "feature": "task-delivery"}, cwd=plain_dir,
    )
    assert not uninitialized.failed
    assert Path(uninitialized.document["manual_ref"]) == delivered_guide.resolve()

    # Configured project without .agents/manuals/: falls back to delivered.
    old_project = gateway.handle_request(
        {"action": "describe", "feature": "task-delivery"}, cwd=project_without_local,
    )
    assert not old_project.failed
    assert Path(old_project.document["manual_ref"]) == delivered_guide.resolve()

    # Non-"manuals/" relative reference ignores .agents/manuals/.
    _write_text(plain_dir / ".agents" / "manuals" / "custom.md", "Wrong local custom")
    monkeypatch.setitem(
        tools.TOOLS,
        "custom_ref_fixture",
        replace(tools.TOOLS["task_graph"], name="custom_ref_fixture", manual_ref="custom.md"),
    )
    custom = gateway.handle_request(
        {"action": "describe", "feature": "custom_ref_fixture"}, cwd=plain_dir,
    )
    assert not custom.failed
    assert Path(custom.document["manual_ref"]) == delivered_custom.resolve()

    # Traversal reference below manuals/ does not resolve via .agents/manuals/.
    _write_text(plain_dir / ".agents" / "escaped.md", "Escaped local file")
    delivered_escaped = _write_text(delivered / "escaped.md", "Delivered escaped")
    monkeypatch.setitem(
        tools.TOOLS,
        "traversal_ref_fixture",
        replace(tools.TOOLS["task_graph"], name="traversal_ref_fixture", manual_ref="manuals/../escaped.md"),
    )
    traversal = gateway.handle_request(
        {"action": "describe", "feature": "traversal_ref_fixture"}, cwd=plain_dir,
    )
    assert not traversal.failed
    assert Path(traversal.document["manual_ref"]) == delivered_escaped.resolve()

    # Absolute reference is used as given even when workspace .agents/manuals exists.
    monkeypatch.setitem(
        tools.TOOLS,
        "absolute_ref_fixture",
        replace(tools.TOOLS["task_graph"], name="absolute_ref_fixture", manual_ref=str(absolute_manual)),
    )
    absolute = gateway.handle_request(
        {"action": "describe", "feature": "absolute_ref_fixture"}, cwd=plain_dir,
    )
    assert not absolute.failed
    assert Path(absolute.document["manual_ref"]) == absolute_manual.resolve()


@pytest.mark.parametrize(
    "feature",
    ["task_register", "task_revise", "task_extend_budget", "task_graph", "swarm"],
)
def test_one_shot_describe_returns_schema_and_examples_for_executable_features(
    monkeypatch: pytest.MonkeyPatch, feature: str,
) -> None:
    """Default describe returns input_schema and examples inline; schema=True stays schema-only."""
    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: REPOSITORY_ROOT)
    tool = tools.TOOLS[feature]
    assert tool.handler is not None

    described = gateway.handle_request({"action": "describe", "feature": feature})
    assert not described.failed
    assert set(described.document) == {
        "feature",
        "description",
        "manual_ref",
        "arguments_file",
        "input_schema",
        "examples",
    }
    assert described.document["input_schema"] == tool.input_schema
    assert isinstance(described.document["examples"], list)
    assert described.document["examples"] == list(tool.examples)

    explicit_false = gateway.handle_request(
        {"action": "describe", "feature": feature, "schema": False},
    )
    assert explicit_false.document == described.document

    schema_only = gateway.handle_request(
        {"action": "describe", "feature": feature, "schema": True},
    )
    assert not schema_only.failed
    assert schema_only.document == {"input_schema": tool.input_schema}


@pytest.mark.parametrize("feature", tools.METHOD_FEATURE_NAMES)
def test_method_only_describe_keeps_four_field_contract(
    monkeypatch: pytest.MonkeyPatch, feature: str,
) -> None:
    """Method-only guides keep exactly the four existing fields without schema or examples."""
    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: REPOSITORY_ROOT)
    assert tools.TOOLS[feature].handler is None

    described = gateway.handle_request({"action": "describe", "feature": feature})
    assert not described.failed
    assert set(described.document) == {
        "feature",
        "description",
        "manual_ref",
        "arguments_file",
    }


@pytest.mark.parametrize(
    "argv, expected_feature",
    [
        (["task", "graph", "--help"], "task_graph"),
        (["task", "register", "--help"], "task_register"),
    ],
)
def test_cli_help_remains_compatible_with_one_shot_describe(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], expected_feature: str,
) -> None:
    """CLI ``--help`` continues rendering description, manual text and schema cleanly."""
    monkeypatch.setattr(gateway, "delivered_manuals_root", lambda: REPOSITORY_ROOT)
    tool = tools.TOOLS[expected_feature]

    result = CliRunner().invoke(graphtraj.main, argv)
    assert result.exit_code == 0, result.output
    normalized = " ".join(result.output.split())
    assert " ".join(tool.description.split()) in normalized
    assert "Parameters:" in result.output
    for prop in tool.input_schema.get("properties", {}):
        assert prop in result.output
