from __future__ import annotations

import os
from pathlib import Path

from conftest import InstalledCommands, run_process


def test_fresh_install_exposes_graphtraj_and_delivery_subcommands(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    environment = os.environ.copy()

    product_help = run_process(
        [str(installed_commands.product), "--help"],
        cwd=temporary_git_repository,
        env=environment,
    )
    delivery_help = run_process(
        [*installed_commands.delivery, "--help"],
        cwd=temporary_git_repository,
        env=environment,
    )

    assert product_help.returncode == 0, product_help.stderr
    assert "setup" in product_help.stdout
    assert "doctor" in product_help.stdout
    assert "worldline" in product_help.stdout
    assert "task" in product_help.stdout
    assert "delivery" in product_help.stdout
    assert "agent-runner" not in product_help.stdout
    assert not installed_commands.product.with_name("agent-runner").exists()
    assert not installed_commands.product.with_name(
        "you-are-a-product-architect"
    ).exists()
    assert delivery_help.returncode == 0, delivery_help.stderr
    assert "--swarm-input" in delivery_help.stdout
    for command in (
        "cleanup",
        "continue",
        "decide-result",
        "main",
        "parent-status",
        "recover",
        "replace",
        "reports",
        "retain-evidence",
        "submit-report",
        "submit-result",
    ):
        assert command in delivery_help.stdout
    # Task 344 moved status/send/interrupt control to the agents interface.
    for command in ("status", "send", "interrupt"):
        assert "\n  {0} ".format(command) not in delivery_help.stdout


def test_installed_commands_load_the_cli_package(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    result = run_process(
        [
            str(installed_commands.product.parent / "python"),
            "-c",
            (
                "from graphtraj.interfaces.cli.delivery import delivery\n"
                "from graphtraj.interfaces.cli.graphtraj import main as graphtraj_main\n"
            ),
        ],
        cwd=temporary_git_repository,
    )

    assert result.returncode == 0, result.stderr
